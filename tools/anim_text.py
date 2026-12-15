#!/usr/bin/env python3
"""Repaint the animated word sprites that are whole pictures rather than
label boxes: title-menu words (game_title_menu_font_*.dds), GAME OVER
(game_over.dds) and LOADING (now_loading.dds).

  anim_text.py title    WORD ORIGINAL.dds OUT.dds [--preview P.png]
  anim_text.py gameover WORD ORIGINAL.dds OUT.dds [--preview P.png]
  anim_text.py loading  WORD ORIGINAL.dds OUT.dds [--preview P.png]

title: the sheet holds the word 7 times, one 40 px row each: two pixelated
(mosaic) ghosts, solid, outline, glow, short and long motion trail.  Every
row is regenerated from one italic mask, centred where the original was.
gameover: 4 glitched rows (y 25..613) and a condensed cyan copy (y ~997);
the effect sprites between them are kept.  loading: letter-spaced word in
the original's ink box; the ring and lines are kept.
"""
import os, sys, random
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image, ImageDraw, ImageFilter, ImageChops, ImageFont
from texture_text import load_dds, save_dds
from exfont_text import FONT_DIR


def font(name, size):
    return ImageFont.truetype(os.path.join(FONT_DIR, name), size)


def text_mask(word, fname, cap_h, max_w, spacing=0, ss=4):
    """L mask, cap height cap_h px, squeezed horizontally to max_w."""
    f = font(fname, cap_h * ss * 2)
    cap = -f.getbbox("Н", anchor="ls")[1]
    f = font(fname, int(cap_h * ss * 2 * cap_h * ss / cap))
    cap = -f.getbbox("Н", anchor="ls")[1]
    desc = max(0, f.getbbox(word, anchor="ls")[3])
    if spacing:
        ws = [f.getlength(c) for c in word]
        W = int(sum(ws) + spacing * ss * (len(word) - 1)) + 8 * ss
    else:
        l, _, r, _ = f.getbbox(word, anchor="ls"); W = r - l + 8 * ss
    H = cap + desc + 4 * ss
    m = Image.new("L", (W, H), 0); d = ImageDraw.Draw(m)
    if spacing:
        x = 4 * ss
        for c, w in zip(word, ws):
            d.text((x, cap + 2 * ss), c, font=f, fill=255, anchor="ls"); x += w + spacing * ss
    else:
        d.text((4 * ss - l, cap + 2 * ss), word, font=f, fill=255, anchor="ls")
    m = m.crop(m.getbbox())
    w, h = m.size
    tw, th = round(w / ss), round(h / ss)
    capf = cap / ss
    if tw > max_w:
        tw = max_w
    return m.resize((max(1, tw), max(1, th)), Image.LANCZOS), capf


def italicize(m, shear=0.2):
    w, h = m.size
    extra = int(h * shear) + 2
    big = Image.new("L", (w + extra, h), 0); big.paste(m, (0, 0))
    return big.transform(big.size, Image.AFFINE, (1, -shear, shear * h, 0, 1, 0), Image.BICUBIC)


def place(canvas_size, m, cx, top):
    out = Image.new("L", canvas_size, 0)
    out.paste(m, (int(cx - m.width / 2), top))
    return out


def solid(color, alpha):
    im = Image.new("RGBA", alpha.size, tuple(color) + (0,)); im.putalpha(alpha); return im


def scale(a, k):
    return a.point(lambda v: min(255, int(v * k)))


def title(word, src, dst, preview=None):
    header, im, tail = load_dds(src)
    W = im.width
    ref = im.crop((0, 80, W, 120)).split()[3].point(lambda v: 255 if v > 40 else 0).getbbox()
    cx = (ref[0] + ref[2]) / 2
    maxw = 150 if W < 250 else W - 30
    m, _ = text_mask(word, "segoeuiz.ttf", 20, maxw)
    m = italicize(m, 0.05)
    if m.width > maxw + 10:
        m = m.resize((maxw + 10, m.height), Image.LANCZOS)
    import numpy as np
    A = np.asarray(im).astype(int)
    def col(y0):
        r = A[y0:y0 + 40]; k = r[..., 3] > 20
        return tuple(int(v) for v in r[k][:, :3].mean(0)) if k.any() else (255, 255, 255)
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    def row(y0, top, color, alpha):
        out.alpha_composite(solid(color, alpha), (0, y0))
    size = (W, 40)
    base = place(size, m, cx, 2)
    # 0, 40: mosaic ghosts
    for y0, blk, k in ((0, 8, 0.39), (40, 5, 0.58)):
        g = place(size, m, cx, 8 if y0 == 0 else 4).filter(ImageFilter.GaussianBlur(1.5))
        g = g.resize((max(1, W // blk), max(1, 40 // blk)), Image.BOX).resize(size, Image.NEAREST)
        row(y0, 0, col(y0), scale(g, k * 1.6))
    row(80, 0, (255, 255, 255), base)
    edge = ImageChops.subtract(base.filter(ImageFilter.MaxFilter(3)), base)
    row(120, 0, (255, 255, 255), scale(edge, 0.72))
    g0 = place(size, m, cx, 4)
    glow = ImageChops.subtract(scale(g0.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(3)), 1.3), g0)
    row(160, 0, col(160), scale(glow, 0.45))
    for y0, n, k in ((200, 18, 0.93), (240, 40, 0.8)):
        t = place(size, m, cx, 10)
        import numpy as np
        src = np.asarray(t, dtype=np.float32)
        acc = np.zeros_like(src); tot = 0.0
        step = 2 if n > 20 else 1
        for i in range(n):
            wgt = (1 - i / n) ** 1.5
            sh = np.zeros_like(src)
            d_ = i * step
            sh[:, :src.shape[1] - d_] = src[:, d_:] if d_ else src
            acc += sh * wgt; tot += wgt
        acc = np.clip(acc / (tot / 2.2), 0, 255).astype("uint8")
        acc = Image.fromarray(acc, "L")
        a = acc.convert("L").filter(ImageFilter.BoxBlur(1))
        row(y0, 0, (255, 255, 255), scale(a, k))
    save_dds(dst, header, out, tail)
    if preview:
        bg = Image.new("RGBA", out.size, (0, 0, 80, 255)); bg.alpha_composite(out); bg.convert("RGB").save(preview)


def gameover(word, src, dst, preview=None):
    header, im, tail = load_dds(src)
    out = im.copy()
    rows = [(25, 134), (185, 293), (347, 454), (506, 613)]
    x0, x1 = 56, 839
    m, _ = text_mask(word, "segoeui.ttf", 100, x1 - x0)
    rnd = random.Random(7)
    for i, (y0, y1) in enumerate(rows):
        out.paste((0, 0, 0, 0), (0, y0 - 5, im.width, y1 + 5))
        a = place((im.width, y1 - y0 + 1), m, (x0 + x1) / 2, (y1 - y0 + 1 - m.height) // 2)
        # glitch: horizontal streaks of lowered alpha, stronger in later rows
        k = (0.15, 0.35, 0.55, 0.8)[i]
        noise = Image.new("L", a.size, 255); d = ImageDraw.Draw(noise)
        y = 0
        while y < a.height:
            h = rnd.randint(1, 6)
            x = 0
            while x < a.width:
                w = rnd.randint(20, 160)
                v = 255 - int(255 * k * rnd.random() ** 0.7)
                if rnd.random() < k * 0.35:
                    v = int(v * 0.25)
                d.rectangle((x, y, x + w, y + h), fill=v); x += w
            y += h
        a = ImageChops.multiply(a, noise)
        out.alpha_composite(solid((255, 255, 255), a), (0, y0))
    # cyan condensed copy
    cy0, cy1, cx0, cx1 = 997, 1086, 60, 578
    out.paste((0, 0, 0, 0), (0, cy0 - 4, im.width, min(im.height, cy1 + 6)))
    mc, _ = text_mask(word, "segoeui.ttf", 84, cx1 - cx0)
    mc = mc.resize((cx1 - cx0, mc.height), Image.LANCZOS)
    a = place((im.width, cy1 - cy0 + 1), mc, (cx0 + cx1) / 2, (cy1 - cy0 + 1 - mc.height) // 2)
    grad = Image.linear_gradient("L").resize(a.size).point(lambda v: 120 + v // 2)
    a = ImageChops.multiply(a.filter(ImageFilter.GaussianBlur(0.8)), grad)
    out.alpha_composite(solid((111, 239, 255), scale(a, 0.9)), (0, cy0))
    save_dds(dst, header, out, tail)
    if preview:
        bg = Image.new("RGBA", out.size, (0, 0, 80, 255)); bg.alpha_composite(out); bg.convert("RGB").save(preview)


def loading(word, src, dst, preview=None):
    header, im, tail = load_dds(src)
    out = im.copy()
    box = (3, 7, 146, 26)
    out.paste((0, 0, 0, 0), (box[0] - 2, box[1] - 2, box[2] + 2, box[3] + 2))
    m, _ = text_mask(word, "seguisb.ttf", box[3] - box[1] - 1, box[2] - box[0], spacing=6)
    a = place((im.width, box[3] - box[1] + 1), m, (box[0] + box[2]) / 2, 0)
    out.alpha_composite(solid((255, 255, 255), a), (0, box[1]))
    save_dds(dst, header, out, tail)
    if preview:
        bg = Image.new("RGBA", out.size, (0, 0, 80, 255)); bg.alpha_composite(out); bg.convert("RGB").save(preview)


if __name__ == "__main__":
    a = sys.argv
    prev = a[a.index("--preview") + 1] if "--preview" in a else None
    {"title": title, "gameover": gameover, "loading": loading}[a[1]](a[2], a[3], a[4], prev)
    print("wrote", a[4])
