#!/usr/bin/env python3
"""Phase banners (ENEMY PHASE / PLAYER PHASE / COM PHASE) in Russian.

General2d/Dat/Battle/MapEventAnime/PhaseChange: PhaseChange_OGMI.dds holds
small-caps Latin letters in two rows (y 0: outline, y 56: solid; big caps
40x56, small 40x48).  Each banner (*.bn2) animates every letter as its own
track, in three layers (solid, outline, solid).  Positions are animated
by 0x1201 (x) and 0x9401 (x, sx, sy) keyframes keyed by track<<7.  A track's sprite records
are the same 0xFB03 records as in the window sprite banks (rect w,h,x,y
normalised to 512; +0x18 pos x, +0x1C pos y).

This tool repaints the English cells the Russian banners no longer need with
Cyrillic letters (A, O and M are kept), then, in every banner, gives each
track a Russian letter (big letters to the big-cap tracks), shifts every
record of the track by the same x so the Russian words sit centred where the
English ones did, and hides spare tracks.

  phase_text.py TEX_IN.dds TEX_OUT.dds BN2_DIR OUT_DIR [--preview P.png]
"""
import glob, os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
from texture_text import load_dds, save_dds
from exfont_text import FONT_DIR

T = 512
GAP_IN, GAP_WORD = 10, 34   # ink gaps inside a word / between words
PIVOT = 24          # sprite pivot x (3305 record) of every letter track
# English cells: x, width, big?
CELLS_EN = {"P": (0, 40, True), "L": (36, 40, False), "A": (76, 40, False), "Y": (116, 40, False),
            "e": (156, 40, False), "R": (196, 40, False), "H": (236, 40, False), "S": (276, 40, False),
            "E": (320, 40, True), "N": (360, 32, False), "M": (396, 40, False), "C": (436, 40, True),
            "O": (476, 36, False)}
# Russian letter -> (cell x, width, big); A, O, M reuse the Latin small caps
RU = {"А": (76, 40, False), "О": (476, 36, False), "М": (396, 40, False),
      "Ф": (0, 36, True), "В": (320, 40, True), "И*": (436, 40, True), "К*": (156, 40, True),
      "З": (36, 40, False), "Р": (116, 40, False), "Г": (360, 32, False), "И": (196, 40, False),
      "К": (236, 40, False), "П": (276, 40, False)}
NEW = [k for k in RU if k not in ("А", "О", "М")]
PHRASES = {"enemy": ["Ф", "А", "З", "А", " ", "В", "Р", "А", "Г", "А"],
           "player": ["Ф", "А", "З", "А", " ", "И*", "Г", "Р", "О", "К", "А"],
           "com": ["Ф", "А", "З", "А", " ", "К*", "О", "М", "П"]}


def glyph(ch, big, w, font="segoeuib.ttf"):
    """(solid L, outline L) for a cell: big caps rows 6..45 of 56, small caps 14..43 of 48."""
    cap, h, base = (40, 56, 46) if big else (30, 48, 44)
    S = 4
    f = ImageFont.truetype(os.path.join(FONT_DIR, font), 64)
    capr = -f.getbbox("Н", anchor="ls")[1]
    f = ImageFont.truetype(os.path.join(FONT_DIR, font), int(64 * cap * S / capr))
    # draw on a wide canvas first so nothing is cut, then squeeze to fit
    pad = 40 * S
    big_m = Image.new("L", (w * S + 2 * pad, h * S), 0)
    ImageDraw.Draw(big_m).text((pad, base * S), ch, font=f, fill=255, anchor="ls")
    bb = big_m.getbbox(); g = big_m.crop((bb[0], 0, bb[2], h * S))
    maxw = (w - 4) * S
    if g.width > maxw:                       # squeeze wide letters (Ф, Ж, Ш)
        g = g.resize((maxw, g.height), Image.LANCZOS)
    m = Image.new("L", (w * S, h * S), 0)
    m.paste(g, ((w * S - g.width) // 2, 0))
    solid = m.resize((w, h), Image.LANCZOS)
    edge = ImageChops.subtract(m.filter(ImageFilter.MaxFilter(5)), m.filter(ImageFilter.MinFilter(5)))
    outline = edge.resize((w, h), Image.LANCZOS).point(lambda v: min(194, v))
    return solid, outline


def records(d):
    out = []
    for o in range(0, len(d) - 0x20, 4):
        if d[o + 2:o + 4] == b"\xfb\x03":
            idx = (d[o] << 1) | (d[o + 1] >> 7)
            w, h, x, y = struct.unpack(">4f", d[o + 8:o + 24])
            out.append((o, idx, (round(x * T), round(y * T), round(w * T), round(h * T))))
    return out


def letter_of(rect):
    x, y, w, h = rect
    if y not in (0, 56) or not (32 <= w <= 40 and h in (48, 52, 56)):
        return None
    for k, (cx, cw, big) in CELLS_EN.items():
        if cx - 4 <= x <= cx + 4:
            return k
    return None


def rewrite(d, kind, ink_en, ink_ru):
    recs = records(d)
    tracks = {}
    for o, idx, r in recs:
        tracks.setdefault(idx, []).append((o, r))
    # letter tracks and their layer (consecutive ids)
    lt = sorted(i for i, rs in tracks.items() if any(letter_of(r) for o, r in rs))
    layers = []; cur = []
    for i in lt:
        if cur and i != cur[-1] + 1:
            layers.append(cur); cur = []
        cur.append(i)
    if cur: layers.append(cur)
    phrase = PHRASES[kind]
    letters = [c for c in phrase if c != " "]
    split = phrase.index(" ")
    # resting x of every track = its last x keyframe (else the sprite pos)
    rest = {}
    for o in range(0, len(d) - 8, 4):
        k, t = struct.unpack(">HH", d[o:o + 4])
        if (t == 0x1201 and k & 0x7F == 0) or (t == 0x9401 and k & 0x7F == 1):
            rest[k >> 7] = struct.unpack(">f", d[o + 4:o + 8])[0]
    infos = []
    for layer in layers:
        info = []
        for i in layer:
            o, r = next((o, r) for o, r in tracks[i] if letter_of(r))
            px = rest.get(i, struct.unpack(">f", d[o + 0x18:o + 0x1C])[0])
            info.append((i, CELLS_EN[letter_of(r)][2], px, letter_of(r), r))
        infos.append(info)
    # The .ami files move whole tracks, and layers 2-3 start with extra
    # per-track offsets, so their base x is not the resting layout.  Take
    # the layout from the most regular layer and apply the same per-ordinal
    # letter and shift to every layer.
    # Sprites hang from a pivot 24 texels right of the rect's left edge, and
    # cells differ in width and ink placement, so lay out by ink edges:
    # screen ink = rest x - PIVOT + ink offset inside the rect.
    def ink_edges(info):
        out = []
        for t in info:
            l, r_ = ink_en(t[4])
            out.append((t[2] - PIVOT + l, t[2] - PIVOT + r_))
        return out
    def irregularity(info):
        e = ink_edges(info)
        g = sorted(b_[0] - a_[1] for a_, b_ in zip(e, e[1:]))
        return g[-2] - g[0] if len(g) > 1 else 0
    ref = min(infos, key=irregularity)
    e = ink_edges(ref)
    gaps = [b_[0] - a_[1] for a_, b_ in zip(e, e[1:])]
    gap_at = max(range(len(gaps)), key=lambda k: gaps[k])
    g_in = float(np.median([g for k, g in enumerate(gaps) if k != gap_at]))
    g_word = gaps[gap_at]
    mid = (e[0][0] + e[-1][1]) / 2
    # Russian ink boxes, then rest positions
    boxes = []; x = 0.0; prev_space = False
    for c in phrase:
        if c == " ": prev_space = True; continue
        l, r_ = ink_ru(c)
        if boxes: x += GAP_WORD if prev_space else GAP_IN
        boxes.append((x, x + (r_ - l), l)); x += r_ - l; prev_space = False
    shift = mid - (boxes[0][0] + boxes[-1][1]) / 2
    cen = [bx[0] + shift + PIVOT - bx[2] for bx in boxes]     # rest x per letter
    plan = {}
    used = set()
    for k, c in enumerate(letters):
        big = RU[c][2]
        j = next(j for j, t in enumerate(ref) if t[1] == big and j not in used)
        used.add(j)
        plan[j] = (c, cen[k] - ref[j][2])
    track_dx = {}
    for info in infos:
        assert [t[3] for t in info] == [t[3] for t in ref], "layers differ"
        for j, t in enumerate(info):
            if j not in plan:
                for o, r in tracks[t[0]]:
                    struct.pack_into(">4f", d, o + 8, 0.0, 0.0, 0.0, 0.0)
                continue
            c, dx = plan[j]
            track_dx[t[0]] = dx
            cx, cw, big = RU[c]
            for o, r in tracks[t[0]]:
                if letter_of(r):
                    struct.pack_into(">4f", d, o + 8, cw / T, r[3] / T, cx / T, r[1] / T)
                px = struct.unpack(">f", d[o + 0x18:o + 0x1C])[0]
                struct.pack_into(">f", d, o + 0x18, px + dx)
    # x keyframes: 0x1201 (sub 0: x) and 0x9401 (sub 1: x, sx, sy)
    for o in range(0, len(d) - 8, 4):
        k, t = struct.unpack(">HH", d[o:o + 4])
        if (k >> 7) in track_dx and ((t == 0x1201 and k & 0x7F == 0) or (t == 0x9401 and k & 0x7F == 1)):
            v = struct.unpack(">f", d[o + 4:o + 8])[0]
            struct.pack_into(">f", d, o + 4, v + track_dx[k >> 7])
    return len(layers)


def main(a):
    prev = a[a.index("--preview") + 1] if "--preview" in a else None
    header, tex, tail = load_dds(a[1])
    orig_a = tex.getchannel("A").copy()
    for key in NEW:
        cx, cw, big = RU[key]
        ch = key.rstrip("*")
        h = 56 if big else 48
        solid, outline = glyph(ch, big, cw)
        for y0, m, col in ((56, solid, (255, 255, 255)), (0, outline, (225, 228, 240))):
            tex.paste((0, 0, 0, 0), (cx, y0, cx + cw, y0 + 56))
            cell = Image.new("RGBA", (cw, h), col + (0,)); cell.putalpha(m)
            tex.alpha_composite(cell, (cx, y0))
    save_dds(a[2], header, tex, tail)
    new_a = tex.getchannel("A")
    def ink_en(r):                       # ink l, r inside an English rect (solid row)
        x, y, w, h = r
        bb = orig_a.crop((x, 56, x + w, 112)).getbbox()
        return bb[0], bb[2]
    def ink_ru(c):
        cx, cw, big = RU[c]
        bb = new_a.crop((cx, 56, cx + cw, 112)).getbbox()
        return bb[0], bb[2]
    os.makedirs(a[4], exist_ok=True)
    for fn in sorted(glob.glob(os.path.join(a[3], "*.bn2"))):
        kind = os.path.basename(fn).split("_")[0]
        d = bytearray(open(fn, "rb").read())
        n = rewrite(d, kind, ink_en, ink_ru)
        open(os.path.join(a[4], os.path.basename(fn)), "wb").write(d)
        print(os.path.basename(fn), kind, "layers", n)
    if prev:
        bg = Image.new("RGBA", tex.size, (40, 40, 80, 255)); bg.alpha_composite(tex)
        bg.convert("RGB").crop((0, 0, 512, 112)).resize((1024, 224), Image.NEAREST).save(prev)


if __name__ == "__main__":
    main(sys.argv)
