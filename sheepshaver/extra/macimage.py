#!/usr/bin/env python3
"""Classic-Mac disk image tool for the SheepShaver add-on (standard library only).

  macimage.py info <image>                      describe the image (for troubleshooting)
  macimage.py kind <image>                      udif, hfs, hfsplus or unknown
  macimage.py convert <in.dmg> <out>            UDIF .dmg -> raw image (zlib/bzip2/ADC/raw/lzma)
  macimage.py extract-rom <image> <out>         copy the "Mac OS ROM" file out of a Mac OS CD/disk
  macimage.py check-rom <file>                  exit 0 if SheepShaver supports this ROM file
  macimage.py has-system <image>                exit 0 if the disk has an installed System Folder
  macimage.py add-file <disk> <file> [Vol:Folder]  copy a Mac file (BinHex, MacBinary or plain) onto a Mac disk (HFS or HFS+)
  macimage.py remove-file <disk> <Vol:Path>     delete a file from a Mac disk
  macimage.py unlock <image>                    clear the volumes' locked flags (read-only images)
  macimage.py images <disk>                     list disk images (.img, Disk Copy) on a Mac disk
  macimage.py extract-image <disk> <Vol:Path> <out>  write one of them as a plain disk image
  macimage.py unpack-image <file> <out>         the same for a BinHex/MacBinary disk image file
  macimage.py boot-check <image>                say why SheepShaver might not start up from a disk
  macimage.py fix-boot <image>                  bless the System Folder and add missing boot blocks
  macimage.py volname <image>                   print the volume name
  macimage.py apps <image> [--games]            list programs: "Volume:Folder:App" per line, best first
                                                (--games: leave out installers, updaters, read-mes;
                                                 --installers: only installers)
  macimage.py blank <template> <out> [name]     write a blank formatted disk, named <name>
  macimage.py is-macbinary <file>               exit 0 if the file is MacBinary
  macimage.py autostart <system.dsk> <image|-> [Volume:Path:App]
                                                make Mac OS open that program at startup ("-": none)
  macimage.py autostart-remove <system.dsk>     remove the startup item again

Reads raw volumes, Apple Partition Map images (.iso/.toast/.cdr hybrids) and
HFS volumes with an embedded HFS+ volume. Writes to HFS and HFS+ system disks,
logging the original bytes first so a failed change is rolled back.
"""
import base64
import gzip
import os
import plistlib
import re
import struct
import sys
import time
import zlib

# Batocera's Python may be built without bz2 / lzma: only some .dmg files need them
try:
    import bz2
except ImportError:
    bz2 = None
try:
    import lzma
except ImportError:
    lzma = None

SECTOR = 512
ROM_NAMES = ("Mac OS ROM",)
SYSTEM_FOLDER_NAMES = ("System Folder",)
STARTUP_ITEMS_NAMES = ("Startup Items", "Startobjekte", "Ouverture", "Elementos de arranque",
                       "Elementi di avvio", "Opstartonderdelen")
AUTOSTART_NAME = "SheepShaver Autostart"
HFS_EPOCH_OFFSET = 2082844800        # seconds from 1904-01-01 to 1970-01-01
NOT_GAMES = re.compile(r"install|uninstall|updater|update|read ?me|register|registration|setup|"
                       r"remove|patch|installer|demo launcher|acrobat|quicktime|simpletext|"
                       r"stuffit|configur|tune|uninst|readme", re.I)


INSTALLER = re.compile(r"(?<!un)install", re.I)


class ImageError(Exception):
    pass


def hfs_now():
    return int(time.time()) + HFS_EPOCH_OFFSET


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
    while i < len(data) and len(out) < out_len:
        b = data[i]
        if b & 0x80:
            n = (b & 0x7F) + 1
            out += data[i + 1:i + 1 + n]
            i += 1 + n
            continue
        if b & 0x40:
            n = (b & 0x3F) + 4
            off = (data[i + 1] << 8) | data[i + 2]
            i += 3
        else:
            n = ((b & 0x3F) >> 2) + 3
            off = ((b & 0x03) << 8) | data[i + 1]
            i += 2
        start = len(out) - off - 1
        if start < 0:
            raise ImageError("bad ADC data")
        for k in range(n):
            out.append(out[start + k])
    return bytes(out[:out_len])


# ---------------------------------------------------------------- bzip2 without the bz2 module

def _bunzip2_external(raw):
    import shutil
    import subprocess
    for cmd in (["bzip2", "-dc"], ["bunzip2", "-c"], ["busybox", "bunzip2", "-c"]):
        if shutil.which(cmd[0]):
            try:
                r = subprocess.run(cmd, input=raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
                return r.stdout
            except (OSError, subprocess.CalledProcessError):
                continue
    return None


class _Bits:
    def __init__(self, data):
        self.data, self.pos = data, 0      # pos in bits

    def get(self, n):
        v = 0
        for _ in range(n):
            byte = self.data[self.pos >> 3]
            v = (v << 1) | ((byte >> (7 - (self.pos & 7))) & 1)
            self.pos += 1
        return v


def bunzip2_py(data):
    """Plain-Python bzip2 decoder (slow; only used when nothing else is there)."""
    out = bytearray()
    b = _Bits(data)
    while b.pos + 32 <= len(data) * 8:
        if b.get(24) != 0x425A68:                 # "BZh"
            break
        level = b.get(8) - 0x30
        maxlen = level * 100000
        while True:
            magic = b.get(48)
            b.get(32)                              # CRC
            if magic == 0x177245385090:            # end of stream
                b.pos = (b.pos + 7) & ~7
                break
            if magic != 0x314159265359:
                raise ImageError("bad bzip2 data")
            if b.get(1):
                raise ImageError("randomised bzip2 blocks are not supported")
            orig = b.get(24)
            used = []
            groups = b.get(16)
            for i in range(16):
                if groups & (0x8000 >> i):
                    bits = b.get(16)
                    for j in range(16):
                        if bits & (0x8000 >> j):
                            used.append(i * 16 + j)
            ntrees, nsel = b.get(3), b.get(15)
            mtf = list(range(ntrees))
            selectors = []
            for _ in range(nsel):
                j = 0
                while b.get(1):
                    j += 1
                v = mtf.pop(j)
                mtf.insert(0, v)
                selectors.append(v)
            nsym = len(used) + 2
            tables = []
            for _ in range(ntrees):
                lengths, cur = [], b.get(5)
                for _ in range(nsym):
                    while b.get(1):
                        cur += -1 if b.get(1) else 1
                    lengths.append(cur)
                # canonical Huffman: (length, code) -> symbol
                codes, code = {}, 0
                for ln in range(1, 21):
                    for sym in range(nsym):
                        if lengths[sym] == ln:
                            codes[(ln, code)] = sym
                            code += 1
                    code <<= 1
                tables.append((codes, min(lengths), max(lengths)))
            # symbols
            eob = nsym - 1
            mtf_syms = list(range(len(used)))
            tt, run, run_bit, gi, left = [], 0, 1, 0, 0
            counts = [0] * 256
            codes = minl = maxl = None
            while True:
                if left == 0:
                    codes, minl, maxl = tables[selectors[gi]]
                    gi += 1
                    left = 50
                left -= 1
                ln, code = minl, b.get(minl)
                while (ln, code) not in codes:
                    ln += 1
                    if ln > maxl:
                        raise ImageError("bad bzip2 Huffman code")
                    code = (code << 1) | b.get(1)
                sym = codes[(ln, code)]
                if sym <= 1:                       # RUNA / RUNB
                    run += run_bit << sym
                    run_bit <<= 1
                    continue
                if run:
                    v = used[mtf_syms[0]]
                    tt.extend([v] * run)
                    counts[v] += run
                    run, run_bit = 0, 1
                if sym == eob:
                    break
                k = mtf_syms.pop(sym - 1)
                mtf_syms.insert(0, k)
                v = used[k]
                tt.append(v)
                counts[v] += 1
            if len(tt) > maxlen:
                raise ImageError("bad bzip2 block size")
            # inverse BWT
            starts, total = [0] * 256, 0
            for i in range(256):
                starts[i] = total
                total += counts[i]
            nxt = [0] * len(tt)
            for i, c in enumerate(tt):
                nxt[starts[c]] = i
                starts[c] += 1
            block = bytearray()
            pos = nxt[orig] if tt else 0
            for _ in range(len(tt)):
                block.append(tt[pos])
                pos = nxt[pos]
            # undo the initial run-length encoding (4 equal bytes + count)
            i, n, last, same = 0, len(block), -1, 0
            while i < n:
                c = block[i]
                i += 1
                if same == 4:
                    out += bytes([last]) * c
                    same = 0
                    last = -1
                    continue
                out.append(c)
                same = same + 1 if c == last else 1
                last = c
    return bytes(out)


def bunzip2(raw):
    if bz2 is not None:
        return bz2.decompress(raw)
    got = _bunzip2_external(raw)
    return got if got is not None else bunzip2_py(raw)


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
        blkx = plistlib.loads(f.read(xml_length)).get("resource-fork", {}).get("blkx", [])
        if not blkx:
            raise ImageError("no partitions found in the .dmg")
        tables, total = [], 0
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
                        continue
                    length = count * SECTOR
                    f.seek(data_fork_offset + data_offset + c_off)
                    raw = f.read(c_len)
                    if kind == 0x00000001:
                        block = raw
                    elif kind == 0x80000005:
                        block = zlib.decompress(raw)
                    elif kind == 0x80000006:
                        block = bunzip2(raw)
                    elif kind == 0x80000004:
                        block = adc_decompress(raw, length)
                    elif kind == 0x80000008:
                        if lzma is None:
                            raise ImageError("this .dmg uses LZMA compression, which this Python lacks; "
                                             "use an .iso, .toast or zlib-compressed .dmg instead")
                        block = lzma.decompress(raw)
                    elif kind == 0x80000007:
                        raise ImageError("this .dmg uses LZFSE compression, which is not supported; "
                                         "re-save it as an uncompressed or zlib .dmg, or use an .iso")
                    else:
                        raise ImageError("unknown .dmg chunk type 0x%08x" % kind)
                    out.seek((first_sector + sector) * SECTOR)
                    out.write(block[:length])
        os.replace(tmp, dst)


# ---------------------------------------------------------------- MacBinary

def is_macbinary(path):
    with open(path, "rb") as f:
        h = f.read(128)
    if len(h) < 128 or h[0] != 0 or h[74] != 0 or h[82] != 0:
        return False
    if not 1 <= h[1] <= 63:
        return False
    if h[102:106] == b"mBIN":
        return True
    data_len, rsrc_len = struct.unpack(">II", h[83:91])
    return data_len < 0x7FFFFFFF and rsrc_len < 0x7FFFFFFF and h[65:69] != b"\0\0\0\0"


# ---------------------------------------------------------------- volumes

def find_volumes(f):
    """[(offset, kind)] of the HFS/HFS+ volumes in a raw or APM image."""
    seen, found = set(), []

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
            if mdb[124:126] == b"H+":
                al_blk_size = struct.unpack(">I", mdb[20:24])[0]
                al_bl_st = struct.unpack(">H", mdb[28:30])[0]
                start = struct.unpack(">H", mdb[126:128])[0]
                inner = base + al_bl_st * SECTOR + start * al_blk_size
                f.seek(inner + 1024)
                if f.read(2) in (b"H+", b"HX"):
                    return (inner, "hfsplus")
            return (base, "hfs")
        return None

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
                if not pm[48:80].split(b"\0")[0].startswith(b"Apple_HFS"):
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


class Entry:
    """A file or folder in a catalog."""
    def __init__(self, **kw):
        self.__dict__.update(kw)


class Catalog:
    """Read-only view of an HFS or HFS+ volume's catalog."""
    def __init__(self, f, base, kind):
        self.f, self.base, self.kind = f, base, kind
        self.folders, self.files = {}, []
        (self._read_hfsplus if kind == "hfsplus" else self._read_hfs)()
        root = self.folders.get(2)
        self.volume_name = root.name if root else ""

    def _leaf_records(self, catalog):
        header = catalog[14:14 + 106]
        first_leaf = struct.unpack(">I", header[10:14])[0]
        node_size = struct.unpack(">H", header[18:20])[0]
        node, visited = first_leaf, set()
        while node and node not in visited:
            visited.add(node)
            data = catalog[node * node_size:(node + 1) * node_size]
            if len(data) < node_size:
                break
            flink = struct.unpack(">I", data[0:4])[0]
            if struct.unpack(">b", data[8:9])[0] == -1:
                nrec = struct.unpack(">H", data[10:12])[0]
                offs = [struct.unpack(">H", data[node_size - 2 * (k + 1):node_size - 2 * k])[0]
                        for k in range(nrec + 1)]
                for k in range(nrec):
                    yield data[offs[k]:offs[k + 1]]
            node = flink

    def _read_hfsplus(self):
        f, base = self.f, self.base
        f.seek(base + 1024)
        vh = f.read(512)
        self.block_size = struct.unpack(">I", vh[40:44])[0]
        self.create_date = struct.unpack(">I", vh[16:20])[0]
        self.blessed = struct.unpack(">I", vh[80:84])[0]
        size = struct.unpack(">Q", vh[272:280])[0]
        ext = [struct.unpack(">II", vh[288 + 8 * k:296 + 8 * k]) for k in range(8)]
        catalog = Fork(f, base, self.block_size, size, ext).read_all()
        for rec in self._leaf_records(catalog):
            key_len = struct.unpack(">H", rec[0:2])[0]
            parent = struct.unpack(">I", rec[2:6])[0]
            name_len = struct.unpack(">H", rec[6:8])[0]
            name = rec[8:8 + 2 * name_len].decode("utf-16-be", "replace")
            body = rec[2 + key_len:]
            rtype = struct.unpack(">h", body[0:2])[0]
            if rtype == 1:
                cnid = struct.unpack(">I", body[8:12])[0]
                self.folders[cnid] = Entry(name=name, parent=parent, cnid=cnid)
            elif rtype == 2:
                dsize = struct.unpack(">Q", body[88:96])[0]
                dext = [struct.unpack(">II", body[104 + 8 * k:112 + 8 * k]) for k in range(8)]
                rsize = struct.unpack(">Q", body[168:176])[0]
                self.files.append(Entry(
                    name=name, parent=parent, cnid=struct.unpack(">I", body[8:12])[0],
                    created=struct.unpack(">I", body[12:16])[0],
                    ftype=body[48:52], creator=body[52:56], size=dsize + rsize,
                    data=Fork(f, base, self.block_size, dsize, dext),
                    rsrc=Fork(f, base, self.block_size, rsize,
                              [struct.unpack(">II", body[184 + 8 * k:192 + 8 * k]) for k in range(8)])))

    def _read_hfs(self):
        f, base = self.f, self.base
        f.seek(base + 1024)
        mdb = f.read(162)
        self.create_date = struct.unpack(">I", mdb[2:6])[0]
        al_blk_size = struct.unpack(">I", mdb[20:24])[0]
        blocks_base = base + struct.unpack(">H", mdb[28:30])[0] * SECTOR
        self.blessed = struct.unpack(">I", mdb[92:96])[0]
        size = struct.unpack(">I", mdb[146:150])[0]
        ext = [struct.unpack(">HH", mdb[150 + 4 * k:154 + 4 * k]) for k in range(3)]
        catalog = Fork(f, blocks_base, al_blk_size, size, ext).read_all()
        for rec in self._leaf_records(catalog):
            key_len = rec[0]
            parent = struct.unpack(">I", rec[2:6])[0]
            name = rec[7:7 + rec[6]].decode("mac_roman", "replace")
            start = key_len + 1
            start += start & 1
            body = rec[start:]
            rtype = struct.unpack(">b", body[0:1])[0]
            if rtype == 1:
                cnid = struct.unpack(">I", body[6:10])[0]
                self.folders[cnid] = Entry(name=name, parent=parent, cnid=cnid)
            elif rtype == 2:
                dsize = struct.unpack(">I", body[26:30])[0]
                rsize = struct.unpack(">I", body[36:40])[0]
                dext = [struct.unpack(">HH", body[74 + 4 * k:78 + 4 * k]) for k in range(3)]
                self.files.append(Entry(
                    name=name, parent=parent, cnid=struct.unpack(">I", body[20:24])[0],
                    created=struct.unpack(">I", body[44:48])[0],
                    ftype=body[4:8], creator=body[8:12], size=dsize + rsize,
                    data=Fork(f, blocks_base, al_blk_size, dsize, dext),
                    rsrc=Fork(f, blocks_base, al_blk_size, rsize,
                              [struct.unpack(">HH", body[86 + 4 * k:90 + 4 * k]) for k in range(3)])))

    def path_of(self, entry):
        parts, parent, guard = [entry.name], entry.parent, 0
        while parent in self.folders and parent != 1 and guard < 100:
            folder = self.folders[parent]
            parts.append(folder.name)
            parent, guard = folder.parent, guard + 1
        return ":".join(reversed(parts))

    def find(self, path):
        for entry in self.files:
            if self.path_of(entry).lower() == path.lower():
                return entry
        return None

    def system_folder_ids(self):
        ids = {cnid for cnid, e in self.folders.items() if e.name in SYSTEM_FOLDER_NAMES}
        if self.blessed:
            ids.add(self.blessed)
        return ids

    def applications(self):
        apps = [e for e in self.files if e.ftype == b"APPL"]
        sys_ids = self.system_folder_ids()

        def inside_system(e):
            p, guard = e.parent, 0
            while p in self.folders and guard < 100:
                if p in sys_ids:
                    return True
                p, guard = self.folders[p].parent, guard + 1
            return False

        apps = [e for e in apps if not inside_system(e)]
        vol = self.volume_name.lower()

        def score(e):
            s = e.size
            if NOT_GAMES.search(e.name):
                s -= 10 ** 12
            if vol and (vol in e.name.lower() or e.name.lower() in vol):
                s += 10 ** 10
            return s

        return sorted(apps, key=score, reverse=True)


def catalogs(f):
    for base, kind in find_volumes(f):
        try:
            yield Catalog(f, base, kind)
        except (ImageError, struct.error, IndexError):
            continue


def first_catalog(path):
    f = open(path, "rb")
    for cat in catalogs(f):
        return cat
    raise ImageError("no Mac volume found in %s" % os.path.basename(path))


# ---------------------------------------------------------------- ROM check

ROM_SIZE = 4 * 1024 * 1024
SUPPORTED_ROMS = (b"Boot TNT", b"Boot Alchemy", b"Boot Zanzibar", b"Boot Gazelle",
                  b"Boot Gossamer", b"NewWorld")
ROM_ADVICE = ('SheepShaver needs an older "Mac OS ROM": the one from a Mac OS 8.6 CD, '
              'the Mac OS 8.6 Update, or Apple\'s "Mac OS ROM Update 1.0". Put that file in '
              '/userdata/bios/sheepshaver as "Mac OS ROM" (your Mac OS 9.0.4 CD still installs fine with it).')


def decode_lzss(src, out_size=ROM_SIZE):
    """Port of SheepShaver's decode_lzss (rom_patches.cpp)."""
    dest = bytearray()
    dictionary = bytearray(0x1000)
    dict_idx = 0xFEE
    run_mask = 0
    i, n = 0, len(src)
    while i < n and len(dest) < out_size:
        if run_mask < 0x100:
            run_mask = src[i] | 0xFF00
            i += 1
            if i >= n:
                break
        bit = run_mask & 1
        run_mask >>= 1
        if bit:
            c = src[i]
            i += 1
            dictionary[dict_idx] = c
            dict_idx = (dict_idx + 1) & 0xFFF
            dest.append(c)
        else:
            if i + 1 >= n:
                break
            idx = src[i] | ((src[i + 1] << 4) & 0xF00)
            cnt = (src[i + 1] & 0x0F) + 3
            i += 2
            for _ in range(cnt):
                c = dictionary[idx]
                dictionary[dict_idx] = c
                dict_idx = (dict_idx + 1) & 0xFFF
                idx = (idx + 1) & 0xFFF
                dest.append(c)
    return bytes(dest)


def decode_rom(data):
    """The 4 MB ROM inside a ROM file, as SheepShaver's DecodeROM does; None if not a ROM."""
    if len(data) == ROM_SIZE:
        return data
    if not data.startswith(b"<CHRP-BOOT>"):
        return None
    head = data[:0x10000]

    def hexbefore(key):
        k = head.find(key)
        if k < 7:
            return None
        try:
            return int(head[k - 7:k - 1], 16)
        except ValueError:
            return None

    off, size = hexbefore(b"constant lzss-offset"), hexbefore(b"constant lzss-size")
    if off is None:
        off, size = hexbefore(b"constant parcels-offset"), hexbefore(b"constant parcels-size")
    if off is None or size is None:
        return None
    if data[off:off + 4] == b"prcl":
        parcels, out, poff = data[off:off + size], bytearray(), 0x14
        guard = 0
        while poff and guard < 1000:
            guard += 1
            nxt, ptype = struct.unpack(">II", parcels[poff:poff + 8])
            if ptype == 0x726F6D20:              # 'rom '
                lzss_off = struct.unpack(">I", parcels[poff + 8:poff + 12])[0]
                out += decode_lzss(parcels[poff + lzss_off:nxt])
            poff = nxt
        return bytes(out)
    return decode_lzss(data[off:off + size])


def rom_type(data):
    """(supported, name) for a ROM file's contents."""
    rom = decode_rom(data)
    if rom is None or len(rom) < 0x30D064 + 16:
        return False, "not a Mac ROM"
    ident = rom[0x30D064:0x30D064 + 16].split(b"\0")[0]
    for known in SUPPORTED_ROMS:
        if ident.startswith(known):
            return True, known.decode()
    return False, ident.decode("mac_roman", "replace").strip() or "unknown"


def check_rom(path):
    with open(path, "rb") as f:
        return rom_type(f.read())


def extract_rom(src, dst):
    """Copy a ROM SheepShaver supports out of a Mac OS CD/disk; try every candidate."""
    with open(src, "rb") as f:
        if is_udif(f):
            raise ImageError("convert the .dmg first")
        candidates = []
        for cat in catalogs(f):
            sys_ids = cat.system_folder_ids()
            for e in cat.files:
                if (e.name in ROM_NAMES or "rom" in e.name.lower()) and e.size > 1024 * 1024:
                    candidates.append((0 if e.parent in sys_ids else 1, cat.path_of(e), e))
        if not candidates:
            raise ImageError('no "Mac OS ROM" file found in this image')
        rejected = []
        for _rank, path, e in sorted(candidates, key=lambda c: c[0]):
            try:
                data = e.data.read_all()
            except ImageError:
                continue
            ok, kind = rom_type(data)
            if ok:
                with open(dst + ".part", "wb") as out:
                    out.write(data)
                os.replace(dst + ".part", dst)
                return path, kind
            rejected.append("%s (%s)" % (path, kind))
    raise ImageError("the ROM on this disc is too new for SheepShaver: %s. %s" % ("; ".join(rejected), ROM_ADVICE))


def extract_roms(src, out_dir):
    """Write every ROM-looking file on a Mac CD/disk into out_dir; print their paths."""
    os.makedirs(out_dir, exist_ok=True)
    written = []
    with open(src, "rb") as f:
        if is_udif(f):
            raise ImageError("convert the .dmg first")
        for cat in catalogs(f):
            for e in cat.files:
                if (e.name in ROM_NAMES or "rom" in e.name.lower()) and e.size > 1024 * 1024:
                    try:
                        data = e.data.read_all()
                    except ImageError:
                        continue
                    if decode_rom(data) is None:
                        continue
                    dest = os.path.join(out_dir, "rom-%d" % (len(written) + 1))
                    with open(dest, "wb") as out:
                        out.write(data)
                    written.append((dest, cat.path_of(e)))
    return written


def has_system(path):
    with open(path, "rb") as f:
        for cat in catalogs(f):
            sys_ids = cat.system_folder_ids()
            if any(e.parent in sys_ids and e.name in ("System", "Finder") for e in cat.files):
                return True
    return False


def info(path):
    """Describe an image: partitions, volumes, and files that look like the ROM."""
    size = os.path.getsize(path)
    print("file: %s (%d bytes)" % (path, size))
    with open(path, "rb") as f:
        print("udif .dmg: %s" % is_udif(f))
        f.seek(0)
        b0 = f.read(512)
        print("block 0: %r" % b0[:8])
        f.seek(0x8001)
        print("ISO 9660: %s" % (f.read(5) == b"CD001"))
        f.seek(1024)
        print("signature at 1024: %r" % f.read(2))
        if b0[:2] == b"ER":
            bsize = struct.unpack(">H", b0[2:4])[0]
            print("Apple partition map, block size %d" % bsize)
            for stride in sorted({SECTOR, bsize or SECTOR}):
                for i in range(1, 64):
                    f.seek(i * stride)
                    pm = f.read(SECTOR)
                    if pm[:2] != b"PM":
                        break
                    start, count = struct.unpack(">II", pm[8:16])
                    print("  [stride %d] #%d %-24s %-24s start %d count %d" % (
                        stride, i, pm[16:48].split(b"\0")[0].decode("mac_roman"),
                        pm[48:80].split(b"\0")[0].decode("mac_roman"), start, count))
        vols = find_volumes(f)
        print("volumes found: %s" % vols)
        print("SheepShaver looks for the volume at offset %d" % sheepshaver_volume_offset(f))
        for base, kind in vols:
            try:
                cat = Catalog(f, base, kind)
            except Exception as e:  # noqa: BLE001 - this is a diagnostic
                print("  %s at %d: catalog error: %s" % (kind, base, e))
                continue
            print("  %s at %d: \"%s\", %d files, %d folders, blessed %s" % (
                kind, base, cat.volume_name, len(cat.files), len(cat.folders), cat.blessed))
            for e in cat.files:
                if "rom" in e.name.lower() or e.name in ("System", "Finder"):
                    print("    %s  (%d bytes, type %r)" % (cat.path_of(e), e.size, e.ftype))
    print("startup check:")
    try:
        problems, notes = boot_check(path)
    except (ImageError, struct.error, IndexError, StopIteration) as e:
        problems, notes = ["check failed: %s" % e], []
    for n in notes:
        print("  " + n)
    for p in problems:
        print("  PROBLEM: " + p)
    if not problems:
        print("  looks bootable")


# ---------------------------------------------------------------- startup disk check

def sheepshaver_volume_offset(f):
    """Where SheepShaver itself looks for the volume (disk.cpp find_hfs_partition):
    the first partition map entry whose type is exactly "Apple_HFS", else byte 0."""
    for i in range(64):
        f.seek(i * SECTOR)
        pm = f.read(SECTOR)
        if len(pm) < SECTOR:
            break
        if pm[:2] == b"PM" and pm[48:80].split(b"\0")[0] == b"Apple_HFS":
            return struct.unpack(">I", pm[8:12])[0] << 9
    return 0


def get_resource(fork_data, rtype, rid):
    if len(fork_data) < 16:
        return None
    data_off, map_off = struct.unpack(">II", fork_data[0:8])
    m = fork_data[map_off:]
    type_list = struct.unpack(">H", m[24:26])[0]
    tl = m[type_list:]
    ntypes = struct.unpack(">h", tl[0:2])[0] + 1
    for t in range(ntypes):
        ty, n, ref = struct.unpack(">4shH", tl[2 + 8 * t:10 + 8 * t])
        if ty != rtype:
            continue
        for r in range(n + 1):
            ent = tl[ref + 12 * r:ref + 12 * (r + 1)]
            if struct.unpack(">h", ent[0:2])[0] == rid:
                off = struct.unpack(">I", b"\0" + ent[5:8])[0]
                start = data_off + off
                ln = struct.unpack(">I", fork_data[start:start + 4])[0]
                return fork_data[start + 4:start + 4 + ln]
    return None


def boot_check(path, fix=False):
    """Check what SheepShaver will try to start up from. Returns a list of problems
    left over (empty = should boot). With fix=True, bless the System Folder and
    write missing boot blocks (copied from the disk's own System file)."""
    problems, notes = [], []
    with open(path, "r+b" if fix else "rb") as f:
        base = sheepshaver_volume_offset(f)
        f.seek(base + 1024)
        sig = f.read(2)
        if sig not in (b"BD", b"H+", b"HX"):
            vols = find_volumes(f)
            problems.append("SheepShaver finds no Mac volume where it looks (offset %d)%s" % (
                base, "; a volume exists at %s - the partition type may not be exactly Apple_HFS" % vols if vols else ""))
            return problems, notes
        if sig == b"HX":
            problems.append("the volume is case-sensitive HFSX, which Mac OS 9 cannot start from")
            return problems, notes
        # the inner HFS+ volume of a wrapper, or the volume itself
        inner = [v for v in find_volumes(f) if v[0] >= base]
        if not inner:
            problems.append("could not read the volume")
            return problems, notes
        cbase, kind = inner[0]
        cat = Catalog(f, cbase, kind)
        if sig == b"H+":
            notes.append("WARNING: Mac OS Extended without the HFS wrapper Mac OS itself adds; "
                         "older Mac ROMs cannot start up from this")
        notes.append('volume "%s" (%s%s)' % (cat.volume_name, kind, ", HFS wrapper" if cbase != base else ""))
        sys_folder = None
        for cnid, folder in cat.folders.items():
            names = {e.name for e in cat.files if e.parent == cnid}
            if "System" in names and "Finder" in names:
                if sys_folder is None or cnid == cat.blessed:
                    sys_folder = cnid
        if sys_folder is None:
            problems.append("no folder holds both a System file and a Finder")
            return problems, notes
        notes.append("System Folder: %s (folder id %d)" % (cat.folders[sys_folder].name, sys_folder))
        system = next(e for e in cat.files if e.parent == sys_folder and e.name == "System")

        if cat.blessed != sys_folder:
            if fix:
                if kind == "hfsplus":
                    f.seek(cbase + 1024)
                    vh = bytearray(f.read(512))
                    struct.pack_into(">I", vh, 80, sys_folder)
                    total = struct.unpack(">I", vh[44:48])[0] * struct.unpack(">I", vh[40:44])[0]
                    f.seek(cbase + 1024)
                    f.write(vh)
                    f.seek(cbase + total - 1024)
                    if f.read(2) in (b"H+", b"HX"):
                        f.seek(cbase + total - 1024)
                        f.write(vh)
                if cbase != base or kind == "hfs":
                    # the HFS (wrapper) MDB carries the blessed folder too for HFS
                    if kind == "hfs":
                        f.seek(base + 1024)
                        mdb = bytearray(f.read(512))
                        struct.pack_into(">I", mdb, 92, sys_folder)
                        f.seek(base + 1024)
                        f.write(mdb)
                        # alternate MDB, second-to-last sector of the volume
                        nblk = struct.unpack(">H", mdb[18:20])[0]
                        ablk = struct.unpack(">I", mdb[20:24])[0]
                        alst = struct.unpack(">H", mdb[28:30])[0]
                        alt = base + alst * SECTOR + nblk * ablk
                        for off in (alt, alt + SECTOR):
                            f.seek(off)
                            if f.read(2) == b"BD":
                                f.seek(off)
                                f.write(mdb)
                                break
                notes.append("fixed: System Folder was not blessed (was %d, now %d)" % (cat.blessed, sys_folder))
            else:
                problems.append("the System Folder is not blessed (blessed id %d, System Folder id %d)" % (cat.blessed, sys_folder))

        f.seek(base)
        if f.read(2) != b"LK":
            boot = None
            try:
                boot = get_resource(system.rsrc.read_all(), b"boot", 1)
            except (ImageError, struct.error, IndexError):
                boot = None
            if fix and boot and len(boot) >= 1024 and boot[:2] == b"LK":
                f.seek(base)
                f.write(boot[:1024])
                if cbase != base:
                    f.seek(cbase)
                    if f.read(2) != b"LK":
                        f.seek(cbase)
                        f.write(boot[:1024])
                notes.append("fixed: wrote the boot blocks from the System file")
            else:
                problems.append("the disk has no boot blocks%s" % (
                    "" if boot else " (and the System file has no boot resource to copy them from)"))
    return problems, notes


def volume_format(path):
    """hfs, hfsplus-wrapped, hfsplus-bare (no HFS wrapper), hfsx or none: what
    SheepShaver sees where it looks for the startup volume."""
    with open(path, "rb") as f:
        base = sheepshaver_volume_offset(f)
        f.seek(base + 1024)
        sig = f.read(2)
        if sig == b"H+":
            return "hfsplus-bare"
        if sig == b"HX":
            return "hfsx"
        if sig == b"BD":
            f.seek(base + 1024 + 124)
            return "hfsplus-wrapped" if f.read(2) == b"H+" else "hfs"
    return "none"


def unlock(path):
    """Clear the "locked" flags of every volume on a disk image, so a game
    copied from a read-only Disk Copy image or CD can write to its own disk.
    Returns how many volumes were changed."""
    changed = 0
    with open(path, "r+b") as f:
        for base, kind in find_volumes(f):
            f.seek(base + 1024)
            hdr = bytearray(f.read(512))
            if kind == "hfsplus":
                attr = struct.unpack(">I", hdr[4:8])[0]
                new = attr & ~((1 << 15) | (1 << 7))
                if new != attr:
                    struct.pack_into(">I", hdr, 4, new)
                    f.seek(base + 1024)
                    f.write(hdr)
                    changed += 1
            else:
                attr = struct.unpack(">H", hdr[10:12])[0]
                new = attr & ~((1 << 15) | (1 << 7))
                if new != attr:
                    struct.pack_into(">H", hdr, 10, new)
                    f.seek(base + 1024)
                    f.write(hdr)
                    changed += 1
    return changed


def kind_of(path):
    with open(path, "rb") as f:
        if is_udif(f):
            return "udif"
        vols = find_volumes(f)
        return vols[0][1] if vols else "unknown"


# ---------------------------------------------------------------- HFS+ writing

def fold(name):
    return name.casefold()


class HFSPlusWriter:
    """Small, careful HFS+ catalog editor. All writes are staged, logged to an
    undo file, then applied; commit() verifies and rolls back on failure."""

    def __init__(self, path):
        self.path = path
        self.f = open(path, "r+b")
        vols = [v for v in find_volumes(self.f) if v[1] == "hfsplus"]
        if not vols:
            raise ImageError("not an HFS+ disk")
        self.base = vols[0][0]
        self.f.seek(self.base + 1024)
        self.vh = bytearray(self.f.read(512))
        self.bs = struct.unpack(">I", self.vh[40:44])[0]
        self.total_blocks = struct.unpack(">I", self.vh[44:48])[0]
        self.cat_ext = [struct.unpack(">II", self.vh[288 + 8 * k:296 + 8 * k]) for k in range(8)]
        self.alloc_ext = [struct.unpack(">II", self.vh[128 + 8 * k:136 + 8 * k]) for k in range(8)]
        self.writes = {}
        first = self._read(self._fork_offset(self.cat_ext, 0), 512)
        self.node_size = struct.unpack(">H", first[32:34])[0]
        self.root = struct.unpack(">I", first[16:20])[0]
        self.depth = struct.unpack(">H", first[14:16])[0]

    # -- raw access with staging
    def _read(self, off, n):
        buf = bytearray(n)
        self.f.seek(off)
        got = self.f.read(n)
        buf[:len(got)] = got
        for woff, data in self.writes.items():
            lo, hi = max(off, woff), min(off + n, woff + len(data))
            if lo < hi:
                buf[lo - off:hi - off] = data[lo - woff:hi - woff]
        return buf

    def _write(self, off, data):
        self.writes[off] = bytes(data)

    def _fork_offset(self, extents, pos):
        for start, count in extents:
            span = count * self.bs
            if pos < span:
                return self.base + start * self.bs + pos
            pos -= span
        raise ImageError("catalog is fragmented beyond what this tool edits")

    def read_node(self, n):
        return self._read(self._fork_offset(self.cat_ext, n * self.node_size), self.node_size)

    def write_node(self, n, data):
        assert len(data) == self.node_size
        self._write(self._fork_offset(self.cat_ext, n * self.node_size), data)

    # -- node parsing
    def records(self, node):
        nrec = struct.unpack(">H", node[10:12])[0]
        ns = self.node_size
        offs = [struct.unpack(">H", node[ns - 2 * (k + 1):ns - 2 * k])[0] for k in range(nrec + 1)]
        return [bytes(node[offs[k]:offs[k + 1]]) for k in range(nrec)]

    def build_node(self, node, recs):
        ns = self.node_size
        out = bytearray(ns)
        out[0:14] = node[0:14]
        struct.pack_into(">H", out, 10, len(recs))
        pos = 14
        offs = []
        for r in recs:
            offs.append(pos)
            out[pos:pos + len(r)] = r
            pos += len(r)
        offs.append(pos)
        if pos + 2 * len(offs) > ns:
            raise ImageError("no room in catalog node")
        for k, o in enumerate(offs):
            struct.pack_into(">H", out, ns - 2 * (k + 1), o)
        return out

    def keysize(self, rec):
        """Bytes of the key, with its length field (the record data follows)."""
        return 2 + struct.unpack(">H", rec[0:2])[0]

    def ptr(self, rec):
        k = self.keysize(rec)
        return struct.unpack(">I", rec[k:k + 4])[0]

    @staticmethod
    def rec_key(rec):
        parent = struct.unpack(">I", rec[2:6])[0]
        nlen = struct.unpack(">H", rec[6:8])[0]
        return parent, rec[8:8 + 2 * nlen].decode("utf-16-be", "replace")

    @staticmethod
    def key_lt(a, b):
        return (a[0], fold(a[1])) < (b[0], fold(b[1]))

    def find_leaf(self, key):
        node_no = self.root
        for _ in range(16):
            node = self.read_node(node_no)
            kind = struct.unpack(">b", node[8:9])[0]
            if kind == -1:
                return node_no, node
            if kind != 0:
                raise ImageError("unexpected catalog node type")
            child = None
            for rec in self.records(node):
                rkey = self.rec_key(rec)
                if child is None or not self.key_lt(key, rkey):
                    child = self.ptr(rec)
                else:
                    break
            node_no = child
        raise ImageError("catalog too deep")

    def lookup(self, key):
        node_no, node = self.find_leaf(key)
        for i, rec in enumerate(self.records(node)):
            k = self.rec_key(rec)
            if k[0] == key[0] and fold(k[1]) == fold(key[1]):
                return node_no, node, i, rec
        return None

    def children(self, parent_id):
        """[(name, record)] of a folder, by walking from its thread record."""
        out = []
        node_no, node = self.find_leaf((parent_id, ""))
        visited = set()
        while node_no and node_no not in visited:
            visited.add(node_no)
            for rec in self.records(node):
                k = self.rec_key(rec)
                if k[0] == parent_id and k[1]:
                    out.append((k[1], rec))
                elif k[0] > parent_id:
                    return out
            node_no = struct.unpack(">I", node[0:4])[0]
            node = self.read_node(node_no) if node_no else None
        return out

    # -- B-tree edits, splitting full nodes as needed
    def _header(self):
        return self.read_node(0)

    def _find_path(self, key):
        """Node numbers from the root down to the leaf where key belongs."""
        path, node_no = [], self.root
        for _ in range(16):
            path.append(node_no)
            node = self.read_node(node_no)
            kind = struct.unpack(">b", node[8:9])[0]
            if kind == -1:
                return path
            if kind != 0:
                raise ImageError("unexpected catalog node type")
            child = None
            for rec in self.records(node):
                if child is None or not self.key_lt(key, self.rec_key(rec)):
                    child = self.ptr(rec)
                else:
                    break
            node_no = child
        raise ImageError("catalog too deep")

    def _alloc_node(self):
        header = bytearray(self._header())
        recs = self.records(header)
        if len(recs) < 3:
            raise ImageError("catalog has no node map")
        nrec = struct.unpack(">H", header[10:12])[0]
        ns = self.node_size
        map_off = struct.unpack(">H", header[ns - 2 * 3:ns - 2 * 2])[0]
        map_end = struct.unpack(">H", header[ns - 2 * (nrec + 1):ns - 2 * nrec])[0]
        total = struct.unpack(">I", header[14 + 22:14 + 26])[0]
        for i in range(map_off, map_end):
            byte = header[i]
            if byte == 0xFF:
                continue
            for bit in range(8):
                n = (i - map_off) * 8 + bit
                if n >= total:
                    raise ImageError("the catalog file is full")
                if not byte & (0x80 >> bit):
                    header[i] = byte | (0x80 >> bit)
                    free = struct.unpack(">I", header[14 + 26:14 + 30])[0]
                    struct.pack_into(">I", header, 14 + 26, free - 1)
                    self.write_node(0, header)
                    return n
        raise ImageError("the catalog file is full")

    def _set_header_field(self, off, fmt, value):
        header = bytearray(self._header())
        struct.pack_into(fmt, header, 14 + off, value)
        self.write_node(0, header)

    def _key_bytes(self, rec):
        """The key of a record, as an index node record starts."""
        return rec[:self.keysize(rec)]

    def _insert_at(self, path, idx, rec):
        key = self.rec_key(rec)
        node_no = path[idx]
        node = self.read_node(node_no)
        leaf = struct.unpack(">b", node[8:9])[0] == -1
        recs = self.records(node)
        pos = len(recs)
        for i, r in enumerate(recs):
            rk = self.rec_key(r)
            if leaf and (rk[0], fold(rk[1])) == (key[0], fold(key[1])):
                raise ImageError("record already exists")
            if self.key_lt(key, rk):
                pos = i
                break
        recs.insert(pos, rec)
        try:
            self.write_node(node_no, self.build_node(node, recs))
            if pos == 0 and idx > 0:
                self._fix_parent_key(path, idx, recs[0])
            return
        except ImageError as e:
            if "no room" not in str(e):
                raise
        # split: about half the bytes to a new node on the right
        total = sum(len(r) for r in recs)
        m, acc = 1, 0
        for i, r in enumerate(recs):
            acc += len(r)
            if acc >= total // 2:
                m = max(1, min(len(recs) - 1, i + 1))
                break
        left, right = recs[:m], recs[m:]
        new_no = self._alloc_node()
        node = bytearray(self.read_node(node_no))
        old_flink = struct.unpack(">I", node[0:4])[0]
        rnode = bytearray(self.node_size)
        rnode[0:14] = node[0:14]
        struct.pack_into(">II", rnode, 0, old_flink, node_no)
        struct.pack_into(">I", node, 0, new_no)
        self.write_node(node_no, self.build_node(node, left))
        self.write_node(new_no, self.build_node(rnode, right))
        if old_flink:
            nxt = bytearray(self.read_node(old_flink))
            struct.pack_into(">I", nxt, 4, new_no)
            self.write_node(old_flink, nxt)
        elif leaf:
            self._set_header_field(14, ">I", new_no)          # lastLeafNode
        if pos == 0 and idx > 0:
            self._fix_parent_key(path, idx, left[0])
        index_rec = self._key_bytes(right[0]) + struct.pack(">I", new_no)
        if idx == 0:
            root_no = self._alloc_node()
            height = node[9]
            root = bytearray(self.node_size)
            struct.pack_into(">IIbBH", root, 0, 0, 0, 0, height + 1, 0)
            first = self._key_bytes(left[0]) + struct.pack(">I", node_no)
            self.write_node(root_no, self.build_node(root, [first, index_rec]))
            self.depth += 1
            self.root = root_no
            self._set_header_field(0, ">H", self.depth)
            self._set_header_field(2, ">I", root_no)
        else:
            self._insert_at(path, idx - 1, index_rec)

    def _fix_parent_key(self, path, idx, first_rec):
        parent_no = path[idx - 1]
        parent = self.read_node(parent_no)
        recs = self.records(parent)
        for i, r in enumerate(recs):
            if self.ptr(r) == path[idx]:
                recs[i] = self._key_bytes(first_rec) + struct.pack(">I", path[idx])
                self.write_node(parent_no, self.build_node(parent, recs))
                if i == 0 and idx - 1 > 0:
                    self._fix_parent_key(path, idx - 1, recs[0])
                return

    def insert(self, rec):
        path = self._find_path(self.rec_key(rec))
        self._insert_at(path, len(path) - 1, rec)
        self._bump_leaf_records(+1)

    def delete(self, key):
        found = self.lookup(key)
        if not found:
            return False
        node_no, node, i, _ = found
        recs = self.records(node)
        if i == 0 and len(recs) == 1:
            raise ImageError("record is alone in its catalog node; not supported")
        del recs[i]
        self.write_node(node_no, self.build_node(node, recs))
        if i == 0:
            path = self._find_path(key)
            if len(path) > 1 and path[-1] == node_no:
                self._fix_parent_key(path, len(path) - 1, recs[0])
        self._bump_leaf_records(-1)
        return True

    def replace(self, key, new_rec):
        node_no, node, i, rec = self.lookup(key)
        assert len(new_rec) == len(rec)
        recs = self.records(node)
        recs[i] = new_rec
        self.write_node(node_no, self.build_node(node, recs))

    def _bump_leaf_records(self, delta):
        header = self.read_node(0)
        n = struct.unpack(">I", header[20:24])[0]
        struct.pack_into(">I", header, 20, n + delta)
        self.write_node(0, header)

    # -- allocation bitmap
    def _bitmap(self):
        nbytes = (self.total_blocks + 7) // 8
        out = bytearray()
        for start, count in self.alloc_ext:
            if count and len(out) < nbytes:
                out += self._read(self.base + start * self.bs, count * self.bs)
        return out[:nbytes]

    def _bitmap_offset(self, i):
        return self._fork_offset(self.alloc_ext, i)

    def alloc_block(self):
        bitmap = self._bitmap()
        middle = len(bitmap) // 2               # away from the catalog and system files
        for lo, hi in ((middle, len(bitmap)), (0, middle)):
            for i in range(lo, hi):
                byte = bitmap[i]
                if byte == 0xFF:
                    continue
                for bit in range(8):
                    blk = i * 8 + bit
                    if blk < self.total_blocks and not byte & (0x80 >> bit):
                        off = self._bitmap_offset(i)
                        self._write(off, bytes([byte | (0x80 >> bit)]))
                        return blk
        raise ImageError("disk is full")

    def free_block(self, blk):
        off = self._bitmap_offset(blk // 8)
        byte = self._read(off, 1)[0]
        self._write(off, bytes([byte & ~(0x80 >> (blk % 8)) & 0xFF]))

    def alloc_extents(self, nblocks, max_extents=8):
        """Mark nblocks free blocks used, in as few runs as possible (at most
        max_extents). Returns [(start, count)]."""
        if nblocks == 0:
            return []
        bitmap = bytearray(self._bitmap())
        total = self.total_blocks

        def used(b):
            return bitmap[b >> 3] & (0x80 >> (b & 7))

        runs, b = [], 0
        while b < total:
            if bitmap[b >> 3] == 0xFF and not b & 7:
                b += 8
                continue
            if used(b):
                b += 1
                continue
            start = b
            while b < total and not used(b):
                b += 1
            runs.append((start, b - start))
        fit = [r for r in runs if r[1] >= nblocks]
        if fit:
            chosen = [(min(fit, key=lambda r: r[1])[0], nblocks)]
        else:
            chosen, left = [], nblocks
            for start, count in sorted(runs, key=lambda r: -r[1])[:max_extents]:
                take = min(count, left)
                chosen.append((start, take))
                left -= take
                if not left:
                    break
            if left:
                raise ImageError("not enough free space on the disk")
        touched = set()
        for start, count in chosen:
            for blk in range(start, start + count):
                bitmap[blk >> 3] |= 0x80 >> (blk & 7)
                touched.add(blk >> 3)
        for i in sorted(touched):
            self._write(self._bitmap_offset(i), bytes([bitmap[i]]))
        return chosen

    def write_extents(self, extents, data):
        """Write data straight to newly allocated blocks (not referenced by the
        catalog until commit, so no undo is needed)."""
        pos = 0
        for start, count in extents:
            chunk = data[pos:pos + count * self.bs]
            self.f.seek(self.base + start * self.bs)
            self.f.write(chunk.ljust(count * self.bs, b"\0"))
            pos += count * self.bs

    # -- volume header
    def update_header(self, files=0, free=0, next_id=0, parent=None):
        vh = self.vh
        for off, delta in ((32, files), (48, free), (64, next_id), (68, 1)):
            struct.pack_into(">I", vh, off, struct.unpack(">I", vh[off:off + 4])[0] + delta)
        struct.pack_into(">I", vh, 20, hfs_now())
        self._write(self.base + 1024, vh)
        alt = self.base + self.total_blocks * self.bs - 1024
        self._write(alt, vh)

    # -- catalog records, in this volume's format
    max_extents = 8

    def next_cnid(self):
        return struct.unpack(">I", self.vh[64:68])[0]

    def key(self, parent, name):
        return cat_key(parent, name)

    def file_record(self, parent, name, cnid, ftype, creator, fdflags, dsize, dext, rsize, rext):
        now = hfs_now()
        body = bytearray(248)
        struct.pack_into(">hHII", body, 0, 2, 0x0002, 0, cnid)
        struct.pack_into(">IIIII", body, 12, now, now, now, now, 0)
        body[48:52], body[52:56] = ftype[:4].ljust(4), creator[:4].ljust(4)
        struct.pack_into(">H", body, 56, fdflags)
        struct.pack_into(">QII", body, 88, dsize, 0, sum(c for _, c in dext))
        for k, (st, ct) in enumerate(dext):
            struct.pack_into(">II", body, 104 + 8 * k, st, ct)
        struct.pack_into(">QII", body, 168, rsize, 0, sum(c for _, c in rext))
        for k, (st, ct) in enumerate(rext):
            struct.pack_into(">II", body, 184 + 8 * k, st, ct)
        return self.key(parent, name) + bytes(body)

    def file_thread(self, cnid, parent, name):
        return self.key(cnid, "") + struct.pack(">hhI", 4, 0, parent) + utf16_name(name)

    def file_forks(self, rec):
        """((data size, extents), (resource size, extents)) of a file record."""
        b = rec[self.keysize(rec):]
        def fork(at):
            size = struct.unpack(">Q", b[at:at + 8])[0]
            ext = [struct.unpack(">II", b[at + 16 + 8 * k:at + 24 + 8 * k]) for k in range(8)]
            return size, [e for e in ext if e[1]]
        return fork(88), fork(168)

    def set_file_info(self, rec, ftype, creator, fdflags, rsize=None):
        k = self.keysize(rec)
        b = bytearray(rec[k:])
        b[48:52], b[52:56] = ftype, creator
        struct.pack_into(">H", b, 56, fdflags)
        if rsize is not None:
            struct.pack_into(">Q", b, 168, rsize)
        return rec[:k] + bytes(b)

    def bump_valence_rec(self, rec, delta):
        k = self.keysize(rec)
        rec = bytearray(rec)
        struct.pack_into(">I", rec, k + 4, max(0, struct.unpack(">I", rec[k + 4:k + 8])[0] + delta))
        return bytes(rec)

    # -- commit with undo log
    def commit(self, verify=None):
        undo = self.path + ".undo"
        with open(undo, "wb") as u:
            for off, data in sorted(self.writes.items()):
                self.f.seek(off)
                old = self.f.read(len(data))
                u.write(struct.pack(">QI", off, len(old)) + old)
            u.flush()
            os.fsync(u.fileno())
        try:
            for off, data in sorted(self.writes.items()):
                self.f.seek(off)
                self.f.write(data)
            self.f.flush()
            os.fsync(self.f.fileno())
            if verify and not verify():
                raise ImageError("verification failed")
        except Exception:
            rollback(self.path)
            raise
        os.remove(undo)
        self.writes = {}


class HFSWriter(HFSPlusWriter):
    """The same editor for a Mac OS Standard (HFS) volume: 512-byte catalog
    nodes, Mac Roman names, fixed-size index keys, a Master Directory Block."""
    max_extents = 3

    def __init__(self, path):
        self.path = path
        self.f = open(path, "r+b")
        vols = [v for v in find_volumes(self.f) if v[1] == "hfs"]
        if not vols:
            raise ImageError("not an HFS disk")
        self.vol = vols[0][0]
        self.f.seek(self.vol + 1024)
        self.mdb = bytearray(self.f.read(512))
        m = self.mdb
        self.bitmap_start = self.vol + struct.unpack(">H", m[14:16])[0] * SECTOR
        self.total_blocks = struct.unpack(">H", m[18:20])[0]
        self.bs = struct.unpack(">I", m[20:24])[0]
        self.base = self.vol + struct.unpack(">H", m[28:30])[0] * SECTOR
        self.cat_ext = [struct.unpack(">HH", m[150 + 4 * k:154 + 4 * k]) for k in range(3)]
        self.alloc_ext = []
        self.writes = {}
        first = self._read(self._fork_offset(self.cat_ext, 0), 512)
        self.node_size = struct.unpack(">H", first[32:34])[0]
        self.root = struct.unpack(">I", first[16:20])[0]
        self.depth = struct.unpack(">H", first[14:16])[0]
        self.max_key = struct.unpack(">H", first[34:36])[0] or 37

    # keys: length byte, reserved byte, parent id, Pascal name; data starts even
    def keysize(self, rec):
        n = 1 + rec[0]
        return n + (n & 1)

    def rec_key(self, rec):
        parent = struct.unpack(">I", rec[2:6])[0]
        return parent, rec[7:7 + rec[6]].decode("mac_roman", "replace")

    def key(self, parent, name):
        raw = name.encode("mac_roman", "replace")[:31]
        k = bytes([6 + len(raw), 0]) + struct.pack(">I", parent) + bytes([len(raw)]) + raw
        return k + (b"\0" if len(k) & 1 else b"")

    def _key_bytes(self, rec):
        # index keys are always max_key long
        k = rec[:1 + rec[0]]
        return bytes([self.max_key]) + k[1:].ljust(self.max_key, b"\0")

    def _bitmap(self):
        nbytes = (self.total_blocks + 7) // 8
        return self._read(self.bitmap_start, nbytes)

    def _bitmap_offset(self, i):
        return self.bitmap_start + i

    def next_cnid(self):
        return struct.unpack(">I", self.mdb[30:34])[0]

    def update_header(self, files=0, free=0, next_id=0, parent=None):
        m = self.mdb
        struct.pack_into(">I", m, 30, struct.unpack(">I", m[30:34])[0] + next_id)
        struct.pack_into(">H", m, 34, struct.unpack(">H", m[34:36])[0] + free)
        struct.pack_into(">I", m, 84, struct.unpack(">I", m[84:88])[0] + files)
        if parent == 2:
            struct.pack_into(">H", m, 12, struct.unpack(">H", m[12:14])[0] + files)
        struct.pack_into(">I", m, 70, struct.unpack(">I", m[70:74])[0] + 1)   # write count
        struct.pack_into(">I", m, 6, hfs_now())                               # modified
        self._write(self.vol + 1024, m)
        nblk = self.total_blocks
        alt = self.base + nblk * self.bs
        for off in (alt, alt + SECTOR, self.vol + os.fstat(self.f.fileno()).st_size - self.vol - 1024):
            self.f.seek(off)
            if self.f.read(2) == b"BD":
                self._write(off, m)
                break

    def file_record(self, parent, name, cnid, ftype, creator, fdflags, dsize, dext, rsize, rext):
        now = hfs_now()
        b = bytearray(102)
        b[0] = 2
        b[4:8], b[8:12] = ftype[:4].ljust(4), creator[:4].ljust(4)
        struct.pack_into(">H", b, 12, fdflags)
        struct.pack_into(">I", b, 20, cnid)
        struct.pack_into(">II", b, 26, dsize, sum(c for _, c in dext) * self.bs)
        struct.pack_into(">II", b, 36, rsize, sum(c for _, c in rext) * self.bs)
        struct.pack_into(">III", b, 44, now, now, 0)
        for k, (st, ct) in enumerate(dext):
            struct.pack_into(">HH", b, 74 + 4 * k, st, ct)
        for k, (st, ct) in enumerate(rext):
            struct.pack_into(">HH", b, 86 + 4 * k, st, ct)
        return self.key(parent, name) + bytes(b)

    def file_thread(self, cnid, parent, name):
        return None      # Mac OS doesn't keep file threads on HFS

    def file_forks(self, rec):
        b = rec[self.keysize(rec):]
        def fork(size_at, ext_at):
            ext = [struct.unpack(">HH", b[ext_at + 4 * k:ext_at + 4 + 4 * k]) for k in range(3)]
            return struct.unpack(">I", b[size_at:size_at + 4])[0], [e for e in ext if e[1]]
        return fork(26, 74), fork(36, 86)

    def set_file_info(self, rec, ftype, creator, fdflags, rsize=None):
        k = self.keysize(rec)
        b = bytearray(rec[k:])
        b[4:8], b[8:12] = ftype, creator
        struct.pack_into(">H", b, 12, fdflags)
        if rsize is not None:
            struct.pack_into(">I", b, 36, rsize)
        return rec[:k] + bytes(b)

    def bump_valence_rec(self, rec, delta):
        k = self.keysize(rec)
        rec = bytearray(rec)
        struct.pack_into(">H", rec, k + 4, max(0, struct.unpack(">H", rec[k + 4:k + 6])[0] + delta))
        return bytes(rec)

    def key_lt(self, a, b):
        return (a[0], hfs_order(a[1])) < (b[0], hfs_order(b[1]))


def hfs_order(name):
    """Sort key close to the HFS catalog's case- and accent-insensitive order."""
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", name.upper()) if not unicodedata.combining(c))


def open_writer(path):
    """The catalog editor that fits the first Mac volume on a disk."""
    with open(path, "rb") as f:
        vols = find_volumes(f)
    if not vols:
        raise ImageError("no Mac volume on %s" % os.path.basename(path))
    return HFSPlusWriter(path) if vols[0][1] == "hfsplus" else HFSWriter(path)


def rollback(path):
    undo = path + ".undo"
    if not os.path.exists(undo):
        return False
    with open(undo, "rb") as u, open(path, "r+b") as f:
        while True:
            head = u.read(12)
            if len(head) < 12:
                break
            off, n = struct.unpack(">QI", head)
            f.seek(off)
            f.write(u.read(n))
    os.remove(undo)
    return True


def utf16_name(name):
    raw = name.encode("utf-16-be")
    return struct.pack(">H", len(raw) // 2) + raw


def cat_key(parent, name):
    body = struct.pack(">I", parent) + utf16_name(name)
    return struct.pack(">H", len(body)) + body


# ---------------------------------------------------------------- alias + resource fork

def pstr(s, size):
    raw = s.encode("mac_roman", "replace")[:size - 1]
    return (bytes([len(raw)]) + raw).ljust(size, b"\0")


def build_alias(vol_name, vol_date, fs_type, disk_type, parent_id, name, cnid, created,
                ftype, creator, path, parent_name):
    rec = bytearray()
    rec += struct.pack(">h", 0)                       # kind: file
    rec += pstr(vol_name, 28)
    rec += struct.pack(">I", vol_date)
    rec += fs_type
    rec += struct.pack(">h", disk_type)
    rec += struct.pack(">I", parent_id)
    rec += pstr(name, 64)
    rec += struct.pack(">II", cnid, created)
    rec += ftype + creator
    rec += struct.pack(">hhIH", -1, -1, 0, 0)
    rec += b"\0" * 10

    def tag(t, data):
        out = struct.pack(">hH", t, len(data)) + data
        return out + (b"\0" if len(data) & 1 else b"")

    rec += tag(0, parent_name.encode("mac_roman", "replace"))
    rec += tag(2, path.encode("mac_roman", "replace"))
    rec += struct.pack(">hH", -1, 0)
    head = b"\0\0\0\0" + struct.pack(">HH", 8 + len(rec), 2)
    return head + bytes(rec)


def build_resource_fork(rtype, rid, data):
    data_off = 256
    body = struct.pack(">I", len(data)) + data
    map_off = data_off + len(body)
    type_list = struct.pack(">H", 0) + rtype + struct.pack(">HH", 0, 2 + 8)
    ref_list = struct.pack(">hhI", rid, -1, 0) + struct.pack(">I", 0)
    rmap = bytearray(16 + 4 + 2 + 2 + 2 + 2)
    rmap += type_list + ref_list
    map_len = len(rmap)
    header = struct.pack(">IIII", data_off, map_off, len(body), map_len)
    rmap[0:16] = header
    struct.pack_into(">HH", rmap, 24, 28, map_len)   # type list / name list offsets
    out = bytearray(header.ljust(256, b"\0")) + body + rmap
    return bytes(out)


def alias_for(image_path, app_path):
    """Alias bytes for the program at app_path ("Vol:Folder:App") in image_path."""
    cat = first_catalog(image_path)
    entry = cat.find(app_path)
    if not entry:
        raise ImageError('"%s" was not found on %s' % (app_path, os.path.basename(image_path)))
    parent = cat.folders.get(entry.parent)
    return build_alias(cat.volume_name, cat.create_date, b"H+" if cat.kind == "hfsplus" else b"BD",
                       0 if image_path.lower().endswith((".dsk", ".hfv", ".hda")) else 5,
                       entry.parent, entry.name, entry.cnid, entry.created, entry.ftype,
                       entry.creator, app_path, parent.name if parent else "")


def set_autostart(system_disk, image, app_path):
    """Point (creating it once) the Startup Items alias at a program, or at the
    Finder when image is "-" (which just brings the desktop forward)."""
    rollback(system_disk)
    sys_cat = first_catalog(system_disk)
    sys_ids = sys_cat.system_folder_ids()
    sys_folder = sys_cat.blessed if sys_cat.blessed in sys_cat.folders else next(iter(sys_ids), None)
    if not sys_folder:
        raise ImageError("Mac OS is not installed on the system disk")
    startup = [c for c, e in sys_cat.folders.items() if e.parent == sys_folder and e.name in STARTUP_ITEMS_NAMES]
    if not startup:
        raise ImageError("no Startup Items folder in the System Folder")
    startup = startup[0]

    if image == "-":
        finder = next((e for e in sys_cat.files if e.parent == sys_folder and e.name == "Finder"), None)
        if not finder:
            raise ImageError("Finder not found")
        target = finder
        alias = alias_for(system_disk, sys_cat.path_of(finder))
    else:
        target = first_catalog(image).find(app_path)
        alias = alias_for(image, app_path)
    # The Finder opens an alias by its type: 'adrp' for a program, and the
    # document's own type and creator for a document (an archive, say).
    if target is not None and target.ftype == b"APPL":
        alias_type, alias_creator = b"adrp", target.creator
    elif target is not None:
        alias_type, alias_creator = target.ftype, target.creator
    else:
        alias_type, alias_creator = b"adrp", b"MACS"
    rsrc = build_resource_fork(b"alis", 0, alias)

    w = open_writer(system_disk)
    found = w.lookup((startup, AUTOSTART_NAME))
    nblk = (len(rsrc) + w.bs - 1) // w.bs
    if not found:
        ext = w.alloc_extents(nblk, w.max_extents)
        file_id = w.next_cnid()
        w.insert(w.file_record(startup, AUTOSTART_NAME, file_id, alias_type, alias_creator,
                               0x8000, 0, [], len(rsrc), ext))          # kIsAlias
        thread = w.file_thread(file_id, startup, AUTOSTART_NAME)
        if thread:
            w.insert(thread)
        folder = sys_cat.folders[startup]
        fkey = (folder.parent, folder.name)
        w.replace(fkey, w.bump_valence_rec(w.lookup(fkey)[3], +1))
        w.update_header(files=1, free=-nblk, next_id=1, parent=startup)
        w.write_extents(ext, rsrc)
    else:
        rec = found[3]
        (_ds, _de), (_rs, rext) = w.file_forks(rec)
        room = sum(c for _, c in rext) * w.bs
        if len(rsrc) > room:
            raise ImageError("autostart alias has no room")
        w.replace((startup, AUTOSTART_NAME), w.set_file_info(rec, alias_type, alias_creator, 0x8000, len(rsrc)))
        pos = 0
        for st, ct in rext:
            w._write(w.base + st * w.bs, rsrc[pos:pos + ct * w.bs].ljust(ct * w.bs, b"\0"))
            pos += ct * w.bs

    def verify():
        cat = first_catalog(system_disk)
        return any(e.parent == startup and e.name == AUTOSTART_NAME for e in cat.files)

    w.commit(verify)


def remove_autostart(system_disk):
    rollback(system_disk)
    sys_cat = first_catalog(system_disk)
    item = next((e for e in sys_cat.files if e.name == AUTOSTART_NAME), None)
    if item:
        _remove_entry(system_disk, sys_cat, item)


def _remove_entry(disk, cat, item):
    w = open_writer(disk)
    rec = w.lookup((item.parent, item.name))[3]
    (_ds, dext), (_rs, rext) = w.file_forks(rec)
    freed = 0
    for st, ct in dext + rext:
        for blk in range(st, st + ct):
            w.free_block(blk)
        freed += ct
    w.delete((item.parent, item.name))
    if w.lookup((item.cnid, "")):
        w.delete((item.cnid, ""))
    _bump_valence(w, cat, item.parent, -1)
    w.update_header(files=-1, free=freed, parent=item.parent)
    w.commit(lambda: not any(e.parent == item.parent and e.name == item.name
                             for e in first_catalog(disk).files))


# ---------------------------------------------------------------- Mac files in, out

HQX_CHARS = b"!\"#$%&'()*+,-012345689@ABCDEFGHIJKLMNPQRSTUVXYZ[`abcdefhijklmpqr"


def decode_binhex(raw):
    """(name, type, creator, flags, data, rsrc) from a BinHex 4.0 file."""
    start = raw.find(b"(This file must be converted with BinHex")
    colon = raw.find(b":", start if start >= 0 else 0)
    if colon < 0:
        raise ImageError("not a BinHex file")
    table = {c: i for i, c in enumerate(HQX_CHARS)}
    bits, nbits, out = 0, 0, bytearray()
    for c in raw[colon + 1:]:
        if c == 0x3A:   # ':'
            break
        if c not in table:
            continue
        bits = (bits << 6) | table[c]
        nbits += 6
        if nbits >= 8:
            nbits -= 8
            out.append((bits >> nbits) & 0xFF)
    # run-length decoding: 0x90 n repeats the previous byte n-1 more times
    dec, i = bytearray(), 0
    while i < len(out):
        c = out[i]
        if c == 0x90 and i + 1 < len(out):
            n = out[i + 1]
            if n == 0:
                dec.append(0x90)
            elif dec:
                dec += bytes([dec[-1]]) * (n - 1)
            i += 2
        else:
            dec.append(c)
            i += 1
    nlen = dec[0]
    name = bytes(dec[1:1 + nlen]).decode("mac_roman", "replace")
    p = 1 + nlen + 1
    ftype, creator = bytes(dec[p:p + 4]), bytes(dec[p + 4:p + 8])
    flags, dlen, rlen = struct.unpack(">HII", dec[p + 8:p + 18])
    p += 20
    data = bytes(dec[p:p + dlen])
    p += dlen + 2
    rsrc = bytes(dec[p:p + rlen])
    if len(data) != dlen or len(rsrc) != rlen:
        raise ImageError("BinHex file is cut short")
    return name, ftype, creator, flags, data, rsrc


def decode_macbinary(raw):
    h = raw[:128]
    name = h[2:2 + h[1]].decode("mac_roman", "replace")
    dlen, rlen = struct.unpack(">II", h[83:91])
    sec = struct.unpack(">H", h[120:122])[0] if h[122] >= 0x81 else 0
    p = 128 + ((sec + 127) // 128) * 128
    data = raw[p:p + dlen]
    p += ((dlen + 127) // 128) * 128
    rsrc = raw[p:p + rlen]
    return name, h[65:69], h[69:73], (h[73] << 8) | h[101], data, rsrc


def read_mac_file(path):
    """(name, type, creator, flags, data, rsrc) for a Mac file as it came: BinHex,
    MacBinary, or a bare data fork (typed by its contents)."""
    with open(path, "rb") as f:
        raw = f.read()
    base = os.path.basename(path)
    if path.lower().endswith(".hqx") or b"(This file must be converted with BinHex" in raw[:4096]:
        return decode_binhex(raw)
    if is_macbinary(path):
        return decode_macbinary(raw)
    low = base.lower()
    if raw[:4] in (b"SIT!", b"ST46", b"ST50", b"ST60", b"ST65", b"STin", b"STi2", b"STi3", b"STi4") or raw[10:14] == b"rLau":
        ftype = b"SIT!"
    elif raw.startswith(b"StuffIt (c)1997"):
        ftype = b"SITD"
    elif low.endswith(".cpt") or raw[:1] == b"\x01":
        ftype = b"PACT"
    else:
        ftype = b"SIT!"
    return base, ftype, b"SITx", 0, raw, b""


def mac_safe_name(name):
    name = name.replace(":", "-").strip() or "Untitled"
    if len(name) > 31:
        stem, dot, ext = name.rpartition(".")
        name = (stem[:31 - len(ext) - 1] + "." + ext) if dot and len(ext) <= 5 else name[:31]
    return name


def add_file(disk, src, folder_path=None):
    """Copy a Mac file (BinHex/MacBinary/plain) onto an HFS+ disk, in the root
    folder (or folder_path, "Vol:Folder"). Prints its Mac path."""
    rollback(disk)
    name, ftype, creator, flags, data, rsrc = read_mac_file(src)
    if ftype != b"APPL":
        # Open archives with StuffIt Expander (signature SITx), which comes
        # with Mac OS 8.5-9; StuffIt Deluxe's SIT! is usually not installed.
        creator = b"SITx"
    cat = first_catalog(disk)
    parent = 2
    if folder_path:
        parent = next((c for c, e in cat.folders.items() if cat.path_of(e) == folder_path), None)
        if parent is None:
            raise ImageError("no folder %s" % folder_path)
    taken = {e.name.lower() for e in cat.files if e.parent == parent} | \
            {e.name.lower() for e in cat.folders.values() if e.parent == parent}
    name = mac_safe_name(name)
    stem, dot, ext = name.rpartition(".")
    if not dot or len(ext) > 5:
        stem, ext = name, ""
    n = 2
    while name.lower() in taken:
        suffix = " %d" % n + ("." + ext if ext else "")
        name = stem[:31 - len(suffix)] + suffix
        n += 1

    w = open_writer(disk)
    if isinstance(w, HFSWriter):
        name = name.encode("mac_roman", "replace")[:31].decode("mac_roman")
    dblocks = (len(data) + w.bs - 1) // w.bs
    rblocks = (len(rsrc) + w.bs - 1) // w.bs
    dext = w.alloc_extents(dblocks, w.max_extents)
    rext = w.alloc_extents(rblocks, w.max_extents)
    w.write_extents(dext, data)
    w.write_extents(rext, rsrc)
    file_id = w.next_cnid()
    w.insert(w.file_record(parent, name, file_id, ftype, creator, flags & 0xFEFF,
                           len(data), dext, len(rsrc), rext))
    thread = w.file_thread(file_id, parent, name)
    if thread:
        w.insert(thread)
    _bump_valence(w, cat, parent, +1)
    w.update_header(files=1, free=-(dblocks + rblocks), next_id=1, parent=parent)
    path = cat.path_of(cat.folders[parent]) + ":" + name if parent != 2 else cat.volume_name + ":" + name
    w.commit(lambda: any(e.name == name and e.parent == parent for e in first_catalog(disk).files))
    return path, ftype


def _bump_valence(w, cat, folder_id, delta):
    if folder_id == 2:
        key = (1, cat.volume_name)
    else:
        f = cat.folders[folder_id]
        key = (f.parent, f.name)
    found = w.lookup(key)
    if found:
        w.replace(key, w.bump_valence_rec(found[3], delta))


def remove_file(disk, mac_path):
    rollback(disk)
    cat = first_catalog(disk)
    item = next((e for e in cat.files if cat.path_of(e) == mac_path), None)
    if not item:
        return False
    _remove_entry(disk, cat, item)
    return True


# ---------------------------------------------------------------- disk images found on a disk

IMAGE_TYPES = (b"rohd", b"rdxw", b"rwhd", b"rkhd", b"dimg", b"hdro", b"dImg")
IMAGE_NAME = re.compile(r"\.(img|image|dsk|toast|iso|cdr|hfv|dmg)$", re.I)


def resource_of_type(fork, rtype):
    """The first resource of a type in a resource fork, or None."""
    if len(fork) < 16:
        return None
    data_off, map_off = struct.unpack(">II", fork[0:8])
    m = fork[map_off:]
    if len(m) < 30:
        return None
    tl = m[struct.unpack(">H", m[24:26])[0]:]
    for t in range(struct.unpack(">h", tl[0:2])[0] + 1):
        ty, _n, ref = struct.unpack(">4shH", tl[2 + 8 * t:10 + 8 * t])
        if ty == rtype:
            ent = tl[ref:ref + 12]
            start = data_off + struct.unpack(">I", b"\0" + ent[5:8])[0]
            ln = struct.unpack(">I", fork[start:start + 4])[0]
            return fork[start + 4:start + 4 + ln]
    return None


def ndif_to_raw(data, bcem, dst):
    """Rebuild a Disk Copy 6 (NDIF) image from its data fork and 'bcem' map."""
    total = struct.unpack(">I", bcem[68:72])[0]
    data_offset = struct.unpack(">I", bcem[76:80])[0]
    count = struct.unpack(">I", bcem[124:128])[0]
    chunks = [struct.unpack(">III", bcem[128 + 12 * i:140 + 12 * i]) for i in range(count)]
    with open(dst, "wb") as out:
        out.truncate(total * SECTOR)
        for i, (w0, off, length) in enumerate(chunks):
            sector, ctype = w0 >> 8, w0 & 0xFF
            if ctype == 0xFF:
                break
            nxt = chunks[i + 1][0] >> 8 if i + 1 < len(chunks) else total
            span = (nxt - sector) * SECTOR
            if ctype == 0x00 or length == 0:
                continue                                  # zero-filled
            src = data[data_offset + off:data_offset + off + length]
            if ctype == 0x02 or (ctype not in (0x80, 0x81, 0x82, 0x83, 0xF0) and length == span):
                piece = src[:span]
            elif ctype == 0x83:
                piece = adc_decompress(src, span)
            else:
                raise ImageError("this disk image uses a compression (type 0x%02X) the add-on can't read; "
                                 "convert it with Disk Copy on a real Mac" % ctype)
            out.seek(sector * SECTOR)
            out.write(piece)


def image_to_raw(data, rsrc, dst):
    """Write a plain disk image from a Mac disk image's forks. Returns a short
    description of what it was, or raises ImageError."""
    import io
    bcem = resource_of_type(rsrc, b"bcem") if rsrc else None
    if bcem:
        ndif_to_raw(data, bcem, dst)
        return "Disk Copy 6 image"
    if len(data) >= 512 and data[-512:-508] == b"koly":
        tmp = dst + ".dmg"
        with open(tmp, "wb") as f:
            f.write(data)
        try:
            convert_udif(tmp, dst)
        finally:
            os.remove(tmp)
        return "UDIF image"
    if len(data) > 84 + 0x400 and data[82:84] == b"\x01\x00" and 0 < data[0] < 64:
        dlen = struct.unpack(">I", data[64:68])[0]
        with open(dst, "wb") as f:
            f.write(data[84:84 + dlen])
        return "Disk Copy 4.2 image"
    if find_volumes(io.BytesIO(data)):
        with open(dst, "wb") as f:
            f.write(data)
        return "plain disk image"
    raise ImageError("not a disk image this add-on can read")


def disk_images(disk):
    """Mac paths of the disk images on a disk (outside the System Folder)."""
    cat = first_catalog(disk)
    sys_ids = cat.system_folder_ids()
    out = []
    for e in cat.files:
        if e.parent in sys_ids:
            continue
        if e.ftype in IMAGE_TYPES or (IMAGE_NAME.search(e.name) and e.ftype != b"APPL"):
            out.append(cat.path_of(e))
    return out


def extract_image(disk, mac_path, dst):
    cat = first_catalog(disk)
    e = cat.find(mac_path)
    if not e:
        raise ImageError('"%s" not found' % mac_path)
    return image_to_raw(e.data.read_all(), e.rsrc.read_all() if e.rsrc.size else b"", dst)


def unpack_image_file(src, dst):
    """A disk image that came as BinHex or MacBinary (or plain): write it raw."""
    _name, _t, _c, _f, data, rsrc = read_mac_file(src)
    return image_to_raw(data, rsrc, dst)


# ---------------------------------------------------------------- blank disks

def write_blank(template, dst, name=None):
    """Template: b'SSBLANK1', u64 size, then (u64 offset, u32 len, data)* blocks.
    The new disk gets its own name and creation date so Mac OS (and aliases)
    can tell disks apart."""
    if template.endswith(".xz"):
        if lzma is None:
            raise ImageError("this Python cannot read .xz files")
        opener = lzma.open
    elif template.endswith(".gz"):
        opener = gzip.open
    else:
        opener = open
    with opener(template, "rb") as t:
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
    if name:
        rename_volume(tmp, name)
    os.replace(tmp, dst)


def safe_volume_name(name):
    name = re.sub(r"[:\x00-\x1f]", " ", name).strip() or "Untitled"
    return name.encode("mac_roman", "replace")[:27].decode("mac_roman")


def rename_volume(path, name):
    """Rename a freshly made blank HFS+ disk and give it a new creation date."""
    name = safe_volume_name(name)
    w = HFSPlusWriter(path)
    if w.depth != 1:
        raise ImageError("only a freshly made blank disk can be renamed")
    found = w.lookup((1, first_catalog(path).volume_name))
    if not found:
        raise ImageError("root folder not found")
    node_no, node, i, rec = found
    recs = w.records(node)
    klen = struct.unpack(">H", rec[0:2])[0]
    recs[i] = cat_key(1, name) + rec[2 + klen:]
    for j, r in enumerate(recs):                       # root folder thread
        if w.rec_key(r) == (2, ""):
            recs[j] = r[:8 + 8] + utf16_name(name)
    w.write_node(node_no, w.build_node(node, recs))
    struct.pack_into(">I", w.vh, 16, hfs_now() - time.timezone + int.from_bytes(os.urandom(2), "big") % 3600)
    w.update_header()
    w.commit(lambda: first_catalog(path).volume_name == name)


def make_template(src, dst, block=4096):
    size = os.path.getsize(src)
    with open(src, "rb") as f, gzip.open(dst, "wb", compresslevel=9) as out:
        out.write(b"SSBLANK1" + struct.pack(">Q", size))
        off = 0
        while True:
            data = f.read(block)
            if not data:
                break
            if data.strip(b"\0"):
                out.write(struct.pack(">QI", off, len(data)) + data)
            off += len(data)


# ---------------------------------------------------------------- main

def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    cmd, args = argv[1], argv[2:]
    try:
        if cmd == "info":
            info(args[0])
        elif cmd == "kind":
            print(kind_of(args[0]))
        elif cmd == "convert":
            convert_udif(args[0], args[1])
        elif cmd == "extract-rom":
            path, kind = extract_rom(args[0], args[1])
            print("%s (%s)" % (path, kind))
        elif cmd == "extract-roms":
            for dest, where in extract_roms(args[0], args[1]):
                print("%s\t%s" % (dest, where))
        elif cmd == "check-rom":
            ok, kind = check_rom(args[0])
            print(kind)
            if not ok:
                print("ERROR: %s is a ROM SheepShaver does not support (%s). %s" % (args[0], kind, ROM_ADVICE), file=sys.stderr)
            return 0 if ok else 1
        elif cmd == "has-system":
            return 0 if has_system(args[0]) else 1
        elif cmd in ("boot-check", "fix-boot"):
            problems, notes = boot_check(args[0], fix=(cmd == "fix-boot"))
            for n in notes:
                if n:
                    print(n)
            for p in problems:
                print("PROBLEM: %s" % p)
            if not problems:
                print("startup disk looks bootable")
            return 1 if problems else 0
        elif cmd == "add-file":
            path, ftype = add_file(args[0], args[1], args[2] if len(args) > 2 else None)
            print("%s\t%s" % (path, ftype.decode("mac_roman")))
        elif cmd == "unlock":
            print(unlock(args[0]))
        elif cmd == "images":
            for p in disk_images(args[0]):
                print(p)
        elif cmd == "extract-image":
            print(extract_image(args[0], args[1], args[2]))
        elif cmd == "unpack-image":
            print(unpack_image_file(args[0], args[1]))
        elif cmd == "remove-file":
            return 0 if remove_file(args[0], args[1]) else 1
        elif cmd == "volume-format":
            print(volume_format(args[0]))
        elif cmd == "volname":
            print(first_catalog(args[0]).volume_name)
        elif cmd == "apps":
            cat = first_catalog(args[0])
            for e in cat.applications():
                if "--games" in args and NOT_GAMES.search(e.name):
                    continue
                if "--installers" in args and not INSTALLER.search(e.name):
                    continue
                print(cat.path_of(e))
        elif cmd == "blank":
            write_blank(args[0], args[1], args[2] if len(args) > 2 else None)
        elif cmd == "is-macbinary":
            return 0 if is_macbinary(args[0]) else 1
        elif cmd == "autostart":
            if args[1] == "-":
                set_autostart(args[0], "-", None)
            else:
                set_autostart(args[0], args[1], args[2])
        elif cmd == "autostart-remove":
            remove_autostart(args[0])
        elif cmd == "make-template":
            make_template(args[0], args[1])
        else:
            print(__doc__)
            return 2
    except (ImageError, OSError, ValueError, struct.error, zlib.error, EOFError, IndexError, TypeError) as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
