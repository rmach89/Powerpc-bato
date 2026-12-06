#!/usr/bin/env python3
"""Small classic-Mac disk image tool for the SheepShaver add-on.

  macimage.py kind <image>                  print: udif, hfs, hfsplus or unknown
  macimage.py convert <in.dmg> <out.img>    UDIF .dmg -> raw image (zlib/bzip2/ADC/raw/lzma)
  macimage.py extract-rom <image> <out>     copy the "Mac OS ROM" file out of a Mac OS CD/disk
  macimage.py has-system <image>            exit 0 if the disk has an installed System Folder
  macimage.py blank <template> <out>        write a blank disk from a sparse template

Reads raw volumes, Apple Partition Map images (.iso/.toast/.cdr hybrids) and
HFS volumes with an embedded HFS+ volume. Standard library only.
"""
import base64
import bz2
import lzma
import os
import plistlib
import struct
import sys
import zlib

SECTOR = 512
ROM_NAMES = ("Mac OS ROM",)
SYSTEM_FOLDER = "System Folder"


class ImageError(Exception):
    pass


# ---------------------------------------------------------------- UDIF (.dmg)

def is_udif(f):
    f.seek(0, os.SEEK_END)
    size = f.tell()
    if size < 512:
        return False
    f.seek(size - 512)
    return f.read(4) == b"koly"


def adc_decompress(data, out_len):
    out = bytearray()
    i = 0
    n_data = len(data)
    while i < n_data and len(out) < out_len:
        b = data[i]
        if b & 0x80:                      # literal run
            n = (b & 0x7F) + 1
            out += data[i + 1:i + 1 + n]
            i += 1 + n
            continue
        if b & 0x40:                      # 3-byte copy
            n = (b & 0x3F) + 4
            off = (data[i + 1] << 8) | data[i + 2]
            i += 3
        else:                             # 2-byte copy
            n = ((b & 0x3F) >> 2) + 3
            off = ((b & 0x03) << 8) | data[i + 1]
            i += 2
        start = len(out) - off - 1
        if start < 0:
            raise ImageError("bad ADC data")
        for k in range(n):
            out.append(out[start + k])
    return bytes(out[:out_len])


def convert_udif(src, dst):
    with open(src, "rb") as f:
        if not is_udif(f):
            raise ImageError("not a UDIF .dmg image")
        f.seek(-512, os.SEEK_END)
        koly = f.read(512)
        data_fork_offset = struct.unpack(">Q", koly[24:32])[0]
        xml_offset, xml_length = struct.unpack(">QQ", koly[216:232])
        if not xml_length:
            raise ImageError("old-style .dmg without a property list is not supported")
        f.seek(xml_offset)
        plist = plistlib.loads(f.read(xml_length))
        blkx = plist.get("resource-fork", {}).get("blkx", [])
        if not blkx:
            raise ImageError("no partitions found in the .dmg")

        tables = []
        total = 0
        for entry in blkx:
            mish = entry["Data"]
            if isinstance(mish, str):
                mish = base64.b64decode(mish)
            if mish[:4] != b"mish":
                continue
            first_sector, sector_count, data_offset = struct.unpack(">QQQ", mish[8:32])
            count = struct.unpack(">I", mish[200:204])[0]
            chunks = [struct.unpack(">IIQQQQ", mish[204 + 40 * k:244 + 40 * k]) for k in range(count)]
            tables.append((first_sector, data_offset, chunks))
            total = max(total, (first_sector + sector_count) * SECTOR)

        tmp = dst + ".part"
        with open(tmp, "wb") as out:
            out.truncate(total)
            for first_sector, data_offset, chunks in tables:
                for kind, _comment, sector, count, c_off, c_len in chunks:
                    if kind in (0xFFFFFFFF, 0x7FFFFFFE, 0x00000000, 0x00000002):
                        continue          # end, comment, zero fill, ignored
                    length = count * SECTOR
                    f.seek(data_fork_offset + data_offset + c_off)
                    raw = f.read(c_len)
                    if kind == 0x00000001:
                        block = raw
                    elif kind == 0x80000005:
                        block = zlib.decompress(raw)
                    elif kind == 0x80000006:
                        block = bz2.decompress(raw)
                    elif kind == 0x80000004:
                        block = adc_decompress(raw, length)
                    elif kind == 0x80000008:
                        block = lzma.decompress(raw)
                    elif kind == 0x80000007:
                        raise ImageError("this .dmg uses LZFSE compression, which is not supported; "
                                         "re-save it as an uncompressed or zlib .dmg, or use an .iso")
                    else:
                        raise ImageError("unknown .dmg chunk type 0x%08x" % kind)
                    out.seek((first_sector + sector) * SECTOR)
                    out.write(block[:length])
        os.replace(tmp, dst)


# ---------------------------------------------------------------- volumes

def find_volumes(f):
    """Yield (offset, kind) for each HFS/HFS+ volume in a raw or APM image."""
    seen = set()

    def probe(base):
        if base in seen:
            return None
        seen.add(base)
        f.seek(base + 1024)
        sig = f.read(2)
        if sig in (b"H+", b"HX"):
            return (base, "hfsplus")
        if sig == b"BD":
            f.seek(base + 1024)
            mdb = f.read(162)
            if mdb[124:126] == b"H+":     # HFS wrapper around HFS+
                al_blk_size = struct.unpack(">I", mdb[20:24])[0]
                al_bl_st = struct.unpack(">H", mdb[28:30])[0]
                start = struct.unpack(">H", mdb[126:128])[0]
                inner = base + al_bl_st * SECTOR + start * al_blk_size
                f.seek(inner + 1024)
                if f.read(2) in (b"H+", b"HX"):
                    return (inner, "hfsplus")
            return (base, "hfs")
        return None

    found = []
    v = probe(0)
    if v:
        found.append(v)
    f.seek(0)
    block0 = f.read(SECTOR)
    if block0[:2] == b"ER":
        bsize = struct.unpack(">H", block0[2:4])[0] or SECTOR
        for stride in sorted({SECTOR, bsize}):
            for i in range(1, 64):
                f.seek(i * stride)
                pm = f.read(SECTOR)
                if pm[:2] != b"PM":
                    break
                start = struct.unpack(">I", pm[8:12])[0]
                ptype = pm[48:80].split(b"\0")[0]
                if not ptype.startswith(b"Apple_HFS"):   # Apple_HFS, Apple_HFSX
                    continue
                for unit in sorted({SECTOR, bsize}):
                    v = probe(start * unit)
                    if v:
                        found.append(v)
                        break
    return found


class Fork:
    def __init__(self, f, base, block_size, size, extents):
        self.f, self.base, self.bs, self.size, self.extents = f, base, block_size, size, extents

    def read_all(self):
        out = bytearray()
        for start, count in self.extents:
            if not count:
                continue
            self.f.seek(self.base + start * self.bs)
            out += self.f.read(count * self.bs)
            if len(out) >= self.size:
                break
        if len(out) < self.size:
            raise ImageError("file is fragmented beyond what this tool reads")
        return bytes(out[:self.size])


def btree_leaf_records(fork_bytes):
    """Yield raw leaf records of a catalog B-tree."""
    header = fork_bytes[14:14 + 106]
    first_leaf = struct.unpack(">I", header[10:14])[0]
    node_size = struct.unpack(">H", header[18:20])[0]
    node = first_leaf
    visited = set()
    while node and node not in visited:
        visited.add(node)
        data = fork_bytes[node * node_size:(node + 1) * node_size]
        if len(data) < node_size:
            break
        flink = struct.unpack(">I", data[0:4])[0]
        kind = struct.unpack(">b", data[8:9])[0]
        nrec = struct.unpack(">H", data[10:12])[0]
        if kind == -1:
            offsets = [struct.unpack(">H", data[node_size - 2 * (k + 1):node_size - 2 * k])[0]
                       for k in range(nrec + 1)]
            for k in range(nrec):
                yield data[offsets[k]:offsets[k + 1]]
        node = flink


def hfsplus_catalog(f, base):
    f.seek(base + 1024)
    vh = f.read(512)
    block_size = struct.unpack(">I", vh[40:44])[0]

    def fork(off):
        size = struct.unpack(">Q", vh[off:off + 8])[0]
        ext = [struct.unpack(">II", vh[off + 16 + 8 * k:off + 24 + 8 * k]) for k in range(8)]
        return size, ext

    cat_size, cat_ext = fork(272)
    catalog = Fork(f, base, block_size, cat_size, cat_ext).read_all()
    folders, files = {}, []
    for rec in btree_leaf_records(catalog):
        key_len = struct.unpack(">H", rec[0:2])[0]
        parent = struct.unpack(">I", rec[2:6])[0]
        name_len = struct.unpack(">H", rec[6:8])[0]
        name = rec[8:8 + 2 * name_len].decode("utf-16-be", "replace")
        body = rec[2 + key_len:]
        rtype = struct.unpack(">h", body[0:2])[0]
        if rtype == 1:
            folders[struct.unpack(">I", body[8:12])[0]] = (name, parent)
        elif rtype == 2:
            size = struct.unpack(">Q", body[88:96])[0]
            ext = [struct.unpack(">II", body[104 + 8 * k:112 + 8 * k]) for k in range(8)]
            files.append((parent, name, Fork(f, base, block_size, size, ext)))
    return folders, files


def hfs_catalog(f, base):
    f.seek(base + 1024)
    mdb = f.read(162)
    al_blk_size = struct.unpack(">I", mdb[20:24])[0]
    al_bl_st = struct.unpack(">H", mdb[28:30])[0]
    blocks_base = base + al_bl_st * SECTOR
    cat_size = struct.unpack(">I", mdb[146:150])[0]
    cat_ext = [struct.unpack(">HH", mdb[150 + 4 * k:154 + 4 * k]) for k in range(3)]
    catalog = Fork(f, blocks_base, al_blk_size, cat_size, cat_ext).read_all()
    folders, files = {}, []
    for rec in btree_leaf_records(catalog):
        key_len = rec[0]
        parent = struct.unpack(">I", rec[2:6])[0]
        name = rec[7:7 + rec[6]].decode("mac_roman", "replace")
        start = key_len + 1
        start += start & 1
        body = rec[start:]
        rtype = struct.unpack(">b", body[0:1])[0]
        if rtype == 1:
            folders[struct.unpack(">I", body[6:10])[0]] = (name, parent)
        elif rtype == 2:
            size = struct.unpack(">I", body[26:30])[0]
            ext = [struct.unpack(">HH", body[74 + 4 * k:78 + 4 * k]) for k in range(3)]
            files.append((parent, name, Fork(f, blocks_base, al_blk_size, size, ext)))
    return folders, files


def catalogs(f):
    for base, kind in find_volumes(f):
        try:
            yield hfsplus_catalog(f, base) if kind == "hfsplus" else hfs_catalog(f, base)
        except (ImageError, struct.error, IndexError):
            continue


def system_folder_ids(folders):
    return {fid for fid, (name, _p) in folders.items() if name == SYSTEM_FOLDER}


def extract_rom(src, dst):
    with open(src, "rb") as f:
        if is_udif(f):
            raise ImageError("convert the .dmg first")
        best = None
        for folders, files in catalogs(f):
            sys_ids = system_folder_ids(folders)
            for parent, name, fork in files:
                if name in ROM_NAMES and fork.size > 1024 * 1024:
                    if parent in sys_ids:
                        best = fork
                        break
                    best = best or fork
            if best:
                break
        if not best:
            raise ImageError('no "Mac OS ROM" file found in this image')
        data = best.read_all()
    with open(dst + ".part", "wb") as out:
        out.write(data)
    os.replace(dst + ".part", dst)


def has_system(path):
    with open(path, "rb") as f:
        for folders, files in catalogs(f):
            sys_ids = system_folder_ids(folders)
            if any(parent in sys_ids and name in ("System", "Finder") for parent, name, _ in files):
                return True
    return False


def kind_of(path):
    with open(path, "rb") as f:
        if is_udif(f):
            return "udif"
        vols = find_volumes(f)
        return vols[0][1] if vols else "unknown"


# ---------------------------------------------------------------- blank disk

def write_blank(template, dst):
    """Template: b'SSBLANK1', u64 size, then (u64 offset, u32 len, data)* blocks."""
    with lzma.open(template, "rb") if template.endswith(".xz") else open(template, "rb") as t:
        if t.read(8) != b"SSBLANK1":
            raise ImageError("bad blank disk template")
        size = struct.unpack(">Q", t.read(8))[0]
        tmp = dst + ".part"
        with open(tmp, "wb") as out:
            out.truncate(size)
            while True:
                head = t.read(12)
                if len(head) < 12:
                    break
                off, n = struct.unpack(">QI", head)
                out.seek(off)
                out.write(t.read(n))
    os.replace(tmp, dst)


def make_template(src, dst, block=4096):
    """Build a template from a formatted blank image (used when packaging)."""
    size = os.path.getsize(src)
    with open(src, "rb") as f, lzma.open(dst, "wb") as out:
        out.write(b"SSBLANK1" + struct.pack(">Q", size))
        off = 0
        while True:
            data = f.read(block)
            if not data:
                break
            if data.strip(b"\0"):
                out.write(struct.pack(">QI", off, len(data)) + data)
            off += len(data)


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    cmd = argv[1]
    try:
        if cmd == "kind":
            print(kind_of(argv[2]))
        elif cmd == "convert":
            convert_udif(argv[2], argv[3])
        elif cmd == "extract-rom":
            extract_rom(argv[2], argv[3])
        elif cmd == "has-system":
            return 0 if has_system(argv[2]) else 1
        elif cmd == "blank":
            write_blank(argv[2], argv[3])
        elif cmd == "make-template":
            make_template(argv[2], argv[3])
        else:
            print(__doc__)
            return 2
    except (ImageError, OSError, ValueError, struct.error, zlib.error, lzma.LZMAError) as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
