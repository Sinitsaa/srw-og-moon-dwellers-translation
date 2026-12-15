#!/usr/bin/env python3
"""Repaint sprite labels baked into an FTTF font's uncompressed ARGB8 texture.

Common/Dat/Font/exFont01.bin only maps ASCII and full-width digits as
glyphs (texture rows 0-351). The rest of its 256 x 2048 texture is a sprite
sheet the game references by fixed UV rectangles: the red italic 援護攻撃 /
blue 援護防御 map overlays, the 攻/反 badges, 再攻撃, 不参加, 合体, 例 and
so on. Each label is repainted inside its own ink bounds so the UV
rectangles still frame it.

Spec (textures/exfont01.json):
  {"texture": "Common/Dat/Font/exFont01.bin", "tool": "exfont_text.py",
   "font": "bahnschrift.ttf",
   "labels": [{"box": [x0,y0,x1,y1], "jp": "援護攻撃", "en": "SUP ATK",
               "fill": [255,50,50], "outline": [0,0,0],
               "italic": true,            # shear the letters like the original
               "inner": true,             # badge: keep the frame, repaint the
                                          #   interior row by row from its
                                          #   left edge before drawing
               "cross": [251,83,0],       # draw an X behind the text
               "variation": "Condensed",
               "align": "left",           # or "right"; default: centred in the box
               "shrink": 2}]}             # draw 2 px narrower on each side than the cleared box
Boxes are exclusive pixel bounds [x0, y0, x1, y1).

Also accepts an uncompressed 32-bit DDS sprite sheet (e.g. the intermission
title in General2d/.../Texture/tex_06.dds).

Usage: exfont_text.py SPEC ORIGINAL.bin|.dds OUT [--preview OUT.png]
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

FONT_DIR = os.environ.get("SRW_FONT_DIR") or next((d for d in (r"C:\Windows\Fonts", os.path.expanduser("~/mnt/Fonts")) if os.path.isdir(d)), r"C:\Windows\Fonts")


def load_font_texture(path):
    d = open(path, "rb").read()
    if d[:4] != b"FTTF":
        raise ValueError("%s: not an FTTF font" % path)
    t = struct.unpack_from(">I", d, 0x14)[0]
    data_rel = struct.unpack_from(">I", d, t + 0x10)[0]
    fmt = d[t + 0x18]
    w, h = struct.unpack_from(">HH", d, t + 0x20)
    if fmt & 0x9F != 0x85:
        raise ValueError("%s: texture format 0x%02x is not ARGB8" % (path, fmt))
    off = t + data_rel
    im = Image.frombuffer("RGBA", (w, h), d[off:off + w * h * 4], "raw", "ARGB", 0, 1).copy()
    return d, off, im


def make_font(path, size, variation=None):
    f = ImageFont.truetype(path, size)
    if variation:
        try:
            f.set_variation_by_name(variation)
        except Exception:
            pass
    return f


REF = "ДНрду"   # Cyrillic reference: cap height + deepest descenders


def fit_size(text, box_w, box_h, font_path, variation=None, pad=2, ref=None):
    """Largest size whose ref (or text) height fits box_h and text width fits box_w."""
    size = max(8, box_h)
    while size > 8:
        font = make_font(font_path, size, variation)
        l, t, r, b = font.getbbox(ref or text)
        tl, _, tr, _ = font.getbbox(text)
        if b - t + 2 * pad <= box_h and (box_w is None or tr - tl + 2 * pad <= box_w):
            break
        size -= 1
    return size


def render_label(text, box_w, box_h, font_path, fill, outline, italic=False, variation=None, pad=2,
                 align="centre", size=None, ref=None, xscale=None, hollow=False):
    """RGBA box_w x box_h: text with a 1 px outline, sized to the box
    height, squeezed to the width if needed, centred.  With ref, the size and
    the vertical position come from the reference string, so labels with and
    without descenders share one baseline; size fixes the font size."""
    if size is None:
        size = fit_size(text, None, box_h, font_path, variation, pad, ref)
    font = make_font(font_path, size, variation)
    l, t, r, b = font.getbbox(text)
    if ref:
        _, t, _, b = font.getbbox(ref)
    tw, th = r - l + 2 * pad + (4 if italic else 0), b - t + 2 * pad
    layer = Image.new("L", (tw, th), 0)
    ImageDraw.Draw(layer).text((pad - l + (2 if italic else 0), pad - t), text, font=font, fill=255)
    if italic:
        layer = layer.transform(layer.size, Image.AFFINE, (1, 0.22, -0.11 * th, 0, 1, 0), Image.BICUBIC)
    if xscale and xscale < 1:
        tw = max(1, round(tw * xscale))
        layer = layer.resize((tw, th), Image.LANCZOS)
    if tw > box_w:
        layer = layer.resize((box_w, th), Image.LANCZOS)
        tw = box_w
    edge = layer.filter(ImageFilter.MaxFilter(3))
    o = Image.new("RGBA", (tw, th), tuple(outline) + (0,))
    o.putalpha(edge)
    if hollow:                       # outline only (cyan "COMMAND", "1st score.")
        edge = ImageChops.subtract(edge, layer)
        o.putalpha(edge)
        f = Image.new("RGBA", (tw, th), tuple(fill) + (0,))
    else:
        f = Image.new("RGBA", (tw, th), tuple(fill) + (0,))
        f.putalpha(layer)
    tile = Image.alpha_composite(o, f)
    out = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    x = {"left": 0, "right": box_w - tw}.get(align, (box_w - tw) // 2)
    out.alpha_composite(tile, (x, (box_h - th) // 2))
    return out


SS = 4   # supersampling for group labels


def group_metrics(font_path, size, variation):
    """Cap height and descender depth (baseline-relative, supersampled px)."""
    f = make_font(font_path, size * SS, variation)
    cap = -f.getbbox("Н", anchor="ls")[1]
    desc = f.getbbox("рду", anchor="ls")[3]
    return f, cap, desc


def group_size(box_h, font_path, variation):
    """Largest size whose cap height plus descenders (and the 1 px outline)
    fit box_h."""
    size = box_h * 2
    while size > 6:
        _, cap, desc = group_metrics(font_path, size, variation)
        if (cap + desc) / SS + 2 <= box_h:
            return size
        size -= 1
    return size


def render_group_label(text, box_w, box_h, font_path, fill, outline, variation, size, xscale):
    """Cap height centred in the box, shared baseline, uniform horizontal
    squeeze; drawn 4x larger and reduced for even strokes."""
    f, cap, desc = group_metrics(font_path, size, variation)
    l, _, r, _ = f.getbbox(text, anchor="ls")
    W, H = r - l + 2 * SS, box_h * SS
    big = Image.new("L", (W, H), 0)
    base = min((H + cap) // 2, H - SS - desc)   # cap centred, unless descenders would leave the box
    ImageDraw.Draw(big).text((SS - l, base), text, font=f, fill=255, anchor="ls")
    tw = max(1, round(W * xscale / SS))
    if tw > box_w:
        tw = box_w
    layer = big.resize((tw, box_h), Image.LANCZOS)
    edge = layer.filter(ImageFilter.MaxFilter(3))
    o = Image.new("RGBA", (tw, box_h), tuple(outline) + (0,))
    o.putalpha(edge)
    fl = Image.new("RGBA", (tw, box_h), tuple(fill) + (0,))
    fl.putalpha(layer)
    tile = Image.alpha_composite(o, fl)
    out = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
    out.alpha_composite(tile, ((box_w - tw) // 2, 0))
    return out


def group_text_width(text, font_path, variation, size):
    f, _, _ = group_metrics(font_path, size, variation)
    l, _, r, _ = f.getbbox(text, anchor="ls")
    return (r - l + 2 * SS) / SS


def clear_box(im, box, lab):
    x0, y0, x1, y1 = box
    if lab.get("inner"):
        # Badge interior: continue each row's leftmost colour across the row
        # (these badges shade vertically), keeping the frame outside the box.
        px = im.load()
        for y in range(y0, y1):
            c = px[x0, y]
            for x in range(x0, x1):
                px[x, y] = c
    else:
        im.paste((0, 0, 0, 0), (x0, y0, x1, y1))
    if lab.get("cross"):
        d = ImageDraw.Draw(im)
        col = tuple(lab["cross"]) + (255,)
        d.line((x0, y0, x1 - 1, y1 - 1), fill=col, width=3)
        d.line((x0, y1 - 1, x1 - 1, y0), fill=col, width=3)


def apply(spec_path, src, dst, preview=None):
    spec = json.load(open(spec_path, encoding="utf-8"))
    if open(src, "rb").read(4) == b"DDS ":
        import texture_text
        header, im, tail = texture_text.load_dds(src)
        d, off = None, None
    else:
        d, off, im = load_font_texture(src)
    font_path = os.path.join(FONT_DIR, spec.get("font", "bahnschrift.ttf"))
    # "group": labels of one group are drawn with one font size and one
    # horizontal squeeze, cap height centred on a shared baseline.  Boxes in
    # one row (same group, tops within 3 px) are unified vertically so the
    # baseline does not jitter with the original kanji's ink bounds.
    groups = {}
    for lab in spec["labels"]:
        if lab.get("group") and lab["en"]:
            groups.setdefault(lab["group"], []).append(lab)
    gsize, gscale, gbox = {}, {}, {}
    for g, labs in groups.items():
        rows = []
        for lab in labs:
            for row in rows:
                if abs(row[0]["box"][1] - lab["box"][1]) <= 3:
                    row.append(lab); break
            else:
                rows.append([lab])
        for row in rows:
            y0 = min(l_["box"][1] for l_ in row); y1 = max(l_["box"][3] for l_ in row)
            for l_ in row:
                gbox[id(l_)] = [l_["box"][0], y0, l_["box"][2], y1]
        var = labs[0].get("variation", spec.get("variation"))
        size = min(group_size(gbox[id(l_)][3] - gbox[id(l_)][1], font_path, var) for l_ in labs)
        gsize[g] = size
        gscale[g] = min(1.0, min((gbox[id(l_)][2] - gbox[id(l_)][0] - 2 * l_.get("shrink", 0))
                                 / group_text_width(l_["en"], font_path, var, size) for l_ in labs))
        print("group %s: size %d, horizontal scale %.2f" % (g, size, gscale[g]))
    for lab in spec["labels"]:
        box = gbox.get(id(lab), lab["box"])
        if lab.get("inset"):              # badge: work inside its frame (MD badges have a thick rim)
            n = lab["inset"]              # one number, or [left, top, right, bottom]
            l, t, r, b = (n, n, n, n) if isinstance(n, int) else n
            box = [box[0] + l, box[1] + t, box[2] - r, box[3] - b]
        clear_box(im, box, lab)
        if not lab["en"]:                 # blanked sprite
            continue
        sh = lab.get("shrink", 0)          # draw narrower than the cleared box (gaps between legend sprites)
        if lab.get("group"):
            tile = render_group_label(lab["en"], box[2] - box[0] - 2 * sh, box[3] - box[1], font_path,
                                      lab.get("fill", spec.get("fill", [255, 255, 255])),
                                      lab.get("outline", spec.get("outline", [0, 0, 0])),
                                      lab.get("variation", spec.get("variation")),
                                      gsize[lab["group"]], gscale[lab["group"]])
        else:
            tile = render_label(lab["en"], box[2] - box[0] - 2 * sh, box[3] - box[1] - 2 * lab.get("vpad", 0), font_path,
                                lab.get("fill", spec.get("fill", [255, 255, 255])),
                                lab.get("outline", spec.get("outline", [0, 0, 0])),
                                lab.get("italic", False), lab.get("variation", spec.get("variation")),
                                align=lab.get("align", "centre"), hollow=lab.get("hollow", False))
        im.alpha_composite(tile, (box[0] + sh, box[1] + lab.get("vpad", 0)))
    if d is None:
        texture_text.save_dds(dst, header, im, tail)
    else:
        r, g, b, a = im.split()
        raw = Image.merge("RGBA", (a, r, g, b)).tobytes()   # A,R,G,B byte order
        open(dst, "wb").write(d[:off] + raw + d[off + len(raw):])
    if preview:
        bg = Image.new("RGBA", im.size, (40, 40, 40, 255))
        bg.alpha_composite(im)
        bg.convert("RGB").save(preview)
    return len(spec["labels"])


def main(argv):
    if len(argv) < 4:
        print(__doc__)
        return 2
    prev = argv[argv.index("--preview") + 1] if "--preview" in argv else None
    n = apply(argv[1], argv[2], argv[3], prev)
    print("repainted %d label(s) -> %s" % (n, argv[3]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
