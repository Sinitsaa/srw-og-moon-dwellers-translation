#!/usr/bin/env python3
"""Whole-word sprites built from pieces in the window sprite banks.

Some words on tex_06 are shown by several sprite records that each cut one
piece (LEVEL UP! = L E V E L U P !, reusing L and E; INTERMISSION = I + N +
TERMISSIO + N; the free-battle COMMAND = C O M M A N D).  A Russian word does
not split into the same pieces, so this tool draws the Russian word over the
pieces' area of tex_06 and collapses each run of records into one: the first
record shows the whole area with its left edge where the first piece's was,
the other records get a zero rect.  Record layout: see wbp_titles.py.

  wbp_words.py TEX06_IN.dds TEX06_OUT.dds MAIN_IN.wbp MAIN_OUT.wbp FREE_IN.wbp FREE_OUT.wbp [--preview P.png]
"""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
from texture_text import load_dds, save_dds
from exfont_text import FONT_DIR

TW, TH = 584, 384
# area (x0, y0, x1, y1) on tex_06, piece rects (x, y, w, h) that make up the word, text, style
WORDS = [
    dict(area=(232, 72, 424, 104), pieces=[(232, 72, 29, 32), (261, 72, 35, 32), (296, 72, 34, 32),
         (330, 72, 39, 32), (369, 72, 34, 32), (403, 72, 21, 32)],
         text="НОВЫЙ УРОВЕНЬ!", font="bahnschrift.ttf", var="Bold Condensed", italic=0.22,
         hollow=(110, 215, 225), draw=True),
    dict(area=(156, 288, 407, 322), pieces=[(156, 288, 16, 34), (373, 288, 34, 34), (172, 288, 201, 34)],
         text="ИНТЕРМИССИЯ", font="segoeuisl.ttf", var=None, italic=0.2, gradient=True, draw=True),
    # free-battle COMMAND letters -> the whole КОМАНДЫ sprite (drawn by textures/tex_06.json)
    dict(area=(232, 105, 416, 135), pieces=[(232, 104, 32, 32), (264, 104, 24, 32), (288, 104, 40, 32),
         (328, 104, 32, 32), (360, 104, 32, 32), (392, 104, 32, 32)], draw=False),
]


def font(name, size, var=None):
    f = ImageFont.truetype(os.path.join(FONT_DIR, name), size)
    if var:
        try: f.set_variation_by_name(var)
        except Exception: pass
    return f


def word_image(w, W, H):
    S = 4
    size = H * S
    f = font(w["font"], size, w.get("var"))
    l, t, r, b = f.getbbox(w["text"])
    m = Image.new("L", (r - l + 8 * S, b - t + 8 * S), 0)
    ImageDraw.Draw(m).text((4 * S - l, 4 * S - t), w["text"], font=f, fill=255)
    m = m.crop(m.getbbox())
    sh = w.get("italic", 0)
    if sh:
        ext = int(m.height * sh) + 2
        big = Image.new("L", (m.width + ext, m.height), 0); big.paste(m, (0, 0))
        m = big.transform(big.size, Image.AFFINE, (1, sh, -sh * m.height, 0, 1, 0), Image.BICUBIC)
        m = m.crop(m.getbbox())
    pad = 2
    th = H - 2 * pad
    tw = min(W - 2 * pad, round(m.width * th / m.height))
    m = m.resize((tw, th), Image.LANCZOS)
    a = Image.new("L", (W, H), 0); a.paste(m, ((W - tw) // 2, pad))
    if w.get("hollow"):
        edge = ImageChops.subtract(a.filter(ImageFilter.MaxFilter(3)), a.filter(ImageFilter.MinFilter(3)))
        inner = Image.new("RGBA", (W, H), (15, 35, 45, 0)); inner.putalpha(a.point(lambda v: v * 3 // 4))
        im = Image.new("RGBA", (W, H), tuple(w["hollow"]) + (0,)); im.putalpha(edge)
        inner.alpha_composite(im)
        return inner
    im = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    if w.get("gradient"):
        g = Image.linear_gradient("L").resize((W, H)).point(lambda v: 255 - v // 3)
        rgb = Image.merge("RGB", (g, g, g)); im = Image.merge("RGBA", (*rgb.split(), a))
    else:
        im.putalpha(a)
    glow = a.filter(ImageFilter.GaussianBlur(1.2)).point(lambda v: v // 3)
    out = Image.new("RGBA", (W, H), (20, 20, 30, 0)); out.putalpha(glow)
    out.alpha_composite(im)
    return out


def collapse(d, w):
    pieces = [(round(p[0]), round(p[1]), round(p[2]), round(p[3])) for p in w["pieces"]]
    x0, y0, x1, y1 = w["area"]
    recs = []
    for o in range(0, len(d) - 0x44, 4):
        if d[o + 2:o + 4] == b"\xfb\x03" and struct.unpack(">H", d[o + 4:o + 6])[0] == 5 \
                and d[o + 0x3A:o + 0x3C] == b"\x33\x05":
            ww, hh, xx, yy = struct.unpack(">4f", d[o + 8:o + 24])
            if (round(xx * TW), round(yy * TH), round(ww * TW), round(hh * TH)) in pieces:
                recs.append(o)
    runs = []; cur = []
    for o in recs:
        px = struct.unpack(">f", d[o + 0x18:o + 0x1C])[0]
        if cur:
            prev = struct.unpack(">f", d[cur[-1] + 0x18:cur[-1] + 0x1C])[0]
            # a new run: not adjacent, or the x position jumps back (next animation state)
            if o - cur[-1] != 0x44 or px < prev:
                runs.append(cur); cur = []
        cur.append(o)
    if cur: runs.append(cur)
    for run in runs:
        o = run[0]
        px = struct.unpack(">f", d[o + 0x18:o + 0x1C])[0]
        pvx, pvy = struct.unpack(">2f", d[o + 0x3C:o + 0x44])
        _, ph, _, py = struct.unpack(">4f", d[o + 8:o + 24])
        left = px - pvx
        struct.pack_into(">4f", d, o + 8, (x1 - x0) / TW, (y1 - y0) / TH, x0 / TW, y0 / TH)
        # keep the vertical anchor: same top as the first piece
        top_shift = y0 - round(py * TH)
        struct.pack_into(">2f", d, o + 0x3C, 0.0, pvy + top_shift)
        struct.pack_into(">f", d, o + 0x18, left)
        for o2 in run[1:]:
            struct.pack_into(">4f", d, o2 + 8, 0.0, 0.0, 0.0, 0.0)
    return len(runs)


def main(a):
    prev = a[a.index("--preview") + 1] if "--preview" in a else None
    tin, tout, mi, mo, fi, fo = a[1:7]
    header, tex, tail = load_dds(tin)
    banks = [bytearray(open(mi, "rb").read()), bytearray(open(fi, "rb").read())]
    for w in WORDS:
        x0, y0, x1, y1 = w["area"]
        if w.get("draw"):
            tex.paste((0, 0, 0, 0), (x0, y0, x1, y1))
            tex.alpha_composite(word_image(w, x1 - x0, y1 - y0), (x0, y0))
        n = [collapse(d, w) for d in banks]
        print(w.get("text", "(sprite)"), "runs main/free:", n)
    open(mo, "wb").write(banks[0]); open(fo, "wb").write(banks[1])
    save_dds(tout, header, tex, tail)
    if prev:
        bg = Image.new("RGBA", tex.size, (40, 40, 40, 255)); bg.alpha_composite(tex); bg.convert("RGB").save(prev)


if __name__ == "__main__":
    main(sys.argv)
