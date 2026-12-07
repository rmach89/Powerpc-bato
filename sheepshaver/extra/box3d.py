#!/usr/bin/env python3
"""Render a 3D game box from front, spine and back cover scans (needs Pillow).

  box3d.py <front> <out.png> [--spine <img>] [--back <img>] [--height 1000]

The box is seen slightly from the left: the spine on the left, the front on
the right, both shrinking away from the shared edge, with shading, edge
highlights and a soft shadow on a transparent background. Without a spine
scan, a spine is made from the front cover's edge colour. (The back cover is
not visible from this angle; it is accepted so callers can pass everything.)
"""
import sys

try:
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps, ImageStat
except ImportError:  # Batocera ships Pillow; without it, callers keep 2D art
    Image = None


def solve(a, b):
    """Gaussian elimination for the 8x8 perspective system (no numpy)."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        m[col], m[piv] = m[piv], m[col]
        if abs(m[col][col]) < 1e-12:
            raise ValueError("degenerate quad")
        for r in range(n):
            if r != col:
                f = m[r][col] / m[col][col]
                for c in range(col, n + 1):
                    m[r][c] -= f * m[col][c]
    return [m[i][n] / m[i][i] for i in range(n)]


def perspective_coeffs(dst_quad, src_size):
    """Coefficients mapping output points (dst_quad) back to the source rectangle."""
    w, h = src_size
    src = [(0, 0), (w, 0), (w, h), (0, h)]
    a, b = [], []
    for (x, y), (u, v) in zip(dst_quad, src):
        a.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        b.append(u)
        a.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        b.append(v)
    return solve(a, b)


def warp(img, quad, canvas_size):
    """Draw img into quad (TL, TR, BR, BL) on a transparent canvas."""
    img = img.convert("RGBA")
    coeffs = perspective_coeffs(quad, img.size)
    out = img.transform(canvas_size, Image.PERSPECTIVE, coeffs, Image.BICUBIC)
    mask = Image.new("L", canvas_size, 0)
    ImageDraw.Draw(mask).polygon(quad, fill=255)
    out.putalpha(ImageChops.multiply(out.getchannel("A"), mask))
    return out


def edge_colour(front):
    strip = front.convert("RGB").crop((0, 0, max(1, front.width // 25), front.height))
    return tuple(int(c) for c in ImageStat.Stat(strip).mean)


def make_spine(front, spine, height, depth_ratio):
    if spine is not None:
        spine = spine.convert("RGB")
        if spine.width > spine.height:          # scanned lying down
            spine = spine.rotate(-90, expand=True)
        return spine
    colour = edge_colour(front)
    w = max(8, int(front.height * depth_ratio))
    s = Image.new("RGB", (w, front.height), colour)
    # carry the front's left edge onto the spine, softly
    edge = front.convert("RGB").crop((0, 0, max(1, front.width // 12), front.height)).resize((w, front.height))
    return Image.blend(s, edge.filter(ImageFilter.GaussianBlur(6)), 0.35)


def shade(img, amount):
    """Darken (amount < 1) or lighten an RGBA image, keeping alpha."""
    r, g, b, a = img.split()
    rgb = Image.merge("RGB", (r, g, b)).point(lambda p: max(0, min(255, int(p * amount))))
    return Image.merge("RGBA", (*rgb.split(), a))


def render(front_path, out_path, spine_path=None, back_path=None, height=1000):
    if Image is None:
        raise RuntimeError("Pillow is not available")
    front = ImageOps.exif_transpose(Image.open(front_path)).convert("RGB")
    spine = ImageOps.exif_transpose(Image.open(spine_path)).convert("RGB") if spine_path else None

    # Box size in "front pixels": front W x H, depth from the spine scan's
    # proportions (or a typical big-box depth).
    fw, fh = front.size
    if spine is not None:
        sw, sh = (spine.height, spine.width) if spine.width > spine.height else spine.size
        depth = fh * sw / float(sh)
        depth = min(max(depth, fw * 0.08), fw * 0.6)
    else:
        depth = fw * 0.22
    spine_img = make_spine(front, spine, fh, depth / fh)

    # Projection: shared (near) edge full height; far edges shorter.
    scale = height / float(fh)
    H = height
    front_w = fw * scale * 0.93
    spine_w = depth * scale * 0.45
    shrink_front = H * 0.045                    # far edge of the front
    shrink_spine = H * 0.025                    # far edge of the spine
    pad = int(H * 0.06)
    shadow_h = int(H * 0.06)
    x0 = pad
    xs = x0 + spine_w
    canvas = (int(xs + front_w + pad), int(H + 2 * pad + shadow_h))
    top = pad

    spine_quad = [(x0, top + shrink_spine), (xs, top), (xs, top + H), (x0, top + H - shrink_spine)]
    front_quad = [(xs, top), (xs + front_w, top + shrink_front), (xs + front_w, top + H - shrink_front), (xs, top + H)]

    out = Image.new("RGBA", canvas, (0, 0, 0, 0))

    # soft shadow under the box
    shadow = Image.new("L", canvas, 0)
    sd = ImageDraw.Draw(shadow)
    sd.polygon([(x0 + spine_w * 0.3, top + H - shrink_spine * 0.5),
                (xs + front_w, top + H - shrink_front),
                (xs + front_w + pad * 0.6, top + H + shadow_h * 0.9),
                (x0 + pad * 0.6, top + H + shadow_h)], fill=150)
    shadow = shadow.filter(ImageFilter.GaussianBlur(max(4, H // 45)))
    out.paste(Image.new("RGBA", canvas, (0, 0, 0, 255)), (0, 0), shadow)

    spine_face = shade(warp(spine_img, spine_quad, canvas), 0.72)
    front_face = warp(front, front_quad, canvas)

    # gentle light from the upper left on the front
    light = Image.new("L", canvas, 0)
    ld = ImageDraw.Draw(light)
    steps = 24
    for i in range(steps):
        x = xs + front_w * i / steps
        ld.rectangle([x, 0, x + front_w / steps + 1, canvas[1]], fill=int(28 * (1 - i / steps)))
    glow = Image.new("RGBA", canvas, (255, 255, 255, 0))
    glow.putalpha(ImageChops.multiply(light, front_face.getchannel("A")))
    front_face = Image.alpha_composite(front_face, glow)
    out = Image.alpha_composite(out, spine_face)
    out = Image.alpha_composite(out, front_face)

    # edge highlights
    d = ImageDraw.Draw(out)
    lw = max(1, H // 400)
    d.line([front_quad[0], front_quad[3]], fill=(255, 255, 255, 90), width=lw)
    d.line([front_quad[0], front_quad[1]], fill=(255, 255, 255, 60), width=lw)
    d.line([spine_quad[0], spine_quad[1]], fill=(255, 255, 255, 40), width=lw)

    bbox = out.getbbox()
    if bbox:
        out = out.crop(bbox)
    out.save(out_path, "PNG", optimize=True)


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    front, out = argv[1], argv[2]
    spine = back = None
    height = 1000
    args = argv[3:]
    while args:
        opt = args.pop(0)
        if opt == "--spine":
            spine = args.pop(0)
        elif opt == "--back":
            back = args.pop(0)
        elif opt == "--height":
            height = int(args.pop(0))
    try:
        render(front, out, spine, back, height)
    except Exception as e:  # noqa: BLE001 - report any image problem plainly
        print("ERROR: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
