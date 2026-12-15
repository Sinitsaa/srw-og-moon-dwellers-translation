#!/usr/bin/env python3
"""Russian window titles (COMMAND, STATUS, SELECT-PILOT ...).

The titles are not text: each one is a run of letter sprites in the sprite
banks windowdataMain.wbp / windowdataFreeBattle.wbp, cut from the Latin
alphabet row at the top of tex_06.dds (A..Z - ! ? 0..9, cap height ~19 px,
cell height 21).  Every title occurs 3 times (animation states).

Letter record (0x44 bytes, big-endian):
  +00 u16 (index<<7 | 0x3F)  u16 0xFB03
  +04 u16 texture slot (5 = tex_06)  u16 0
  +08 f32 w  +0C f32 h  +10 f32 x  +14 f32 y      rect in the texture, normalised (584 x 384)
  +18 f32 pos x (centre, px)  +1C f32 pos y  +20 f32 0
  +24 f32 scale x  +28 f32 scale y
  +2C u32 ..3304  +30 2 x u32 colour (0x2710 = 1.0)
  +38 u32 ..3305  +3C f32 pivot x (= w/2)  +40 f32 pivot y (= h/2)
Consecutive letters of one title are consecutive records; centres step by
(w_i + w_i+1)/2 - 1.

This tool draws the Cyrillic letters the titles need into free space of
tex_06 (space not used by any sprite of either bank) and rewrites the letter
records: rect, centre x (the run stays centred where the original was),
pivot.  A Russian title may be shorter than the English one; the spare
records get a zero rect.  It may not be longer.

  wbp_titles.py TEX06_ORIG.dds TEX06_OUT.dds MAIN.wbp MAIN_OUT.wbp FREE.wbp FREE_OUT.wbp [--preview P.png]
"""
import os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from texture_text import load_dds, save_dds
from exfont_text import FONT_DIR

TW, TH = 584, 384
LATIN = "ABCDEFGHIJKLMNOPQRSTUVWXYZ-!?0123456789"
# Cyrillic letters that look like Latin capitals reuse the original glyph
SAME = {"А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O", "Р": "P", "С": "C",
        "Т": "T", "Х": "X", "S": "S", "R": "R", "!": "!", "-": "-"}
TITLES = {
    "MAPDATA": "КАРТА", "CAUTION": "ВАЖНО", "REPORT": "ОТЧЁТ", "QUESTION": "ВОПРОС",
    "COMMAND": "КОМАНДЫ", "GETRESULT": "ИТОГИ БОЯ", "GETSR-POINT!": "ОЧКО SR!",
    "SELECT-TYPE": "ВЫБОР ТИПА", "INPUT-NUMBER": "ВВОД ЧИСЛА", "SELECT-ACTION": "ВЫБОР ДЕЙСТВИЯ",
    "SELECT-PARTS": "ВЫБОР ДЕТАЛЕЙ", "SELECT-PILOT": "ВЫБОР ПИЛОТА", "SELECT-SHAPE": "ВЫБОР ФОРМЫ",
    "SETUP-SEARCH": "ПОИСК", "KEYWORD": "ТЕРМИНЫ", "SELECT-MUSIC": "ВЫБОР МУЗЫКИ",
    "OTHERSCOMMAND": "ДРУГИЕ КОМАНДЫ", "SELECT-ORDER": "ВЫБОР ПОРЯДКА",
    "SELECT-SCENARIO": "ВЫБОР СЦЕНАРИЯ", "SELECT-MODE": "ВЫБОР РЕЖИМА", "MENU-COMMAND": "КОМАНДЫ МЕНЮ",
    "STATUS": "СТАТУС", "SELECT-STORY": "ВЫБОР ИСТОРИИ",
    # free battle
    "SELECT-ROBOT": "ВЫБОР МАШИНЫ", "SETTING": "ОПЦИИ", "SAVEDATA": "ДАННЫЕ", "ATTACK": "АТАКА",
    "PILOTVIEW": "ПИЛОТЫ", "ROBOTVIEW": "МАШИНЫ", "SELECT-WEAPON": "ВЫБОР ОРУЖИЯ",
    "SELECT-UNIT": "ВЫБОР ОТРЯДА", "SELECT-BACKGROUND": "ВЫБОР ФОНА", "SETTING-BATTLE": "ОПЦИИ БОЯ",
    "SETTING-UNIT": "ОПЦИИ ОТРЯДА", "BGVIEW": "ФОН", "SELECT-ALBUM": "ВЫБОР АЛЬБОМА",
}
SPACE = 7          # extra px between words
KERN = -1


def latin_cells(tex):
    a = np.asarray(tex)[1:21, :, 3] > 60
    cols = a.any(0); segs = []; s = None
    for x, c in enumerate(cols):
        if c and s is None: s = x
        if not c and s is not None: segs.append((s, x)); s = None
    assert len(segs) == len(LATIN), len(segs)
    return dict(zip(LATIN, segs))


def records(d):
    """All tex_06 letter records (h = 21 px, y = 0) grouped into runs."""
    L = []
    for o in range(0, len(d) - 0x44, 4):
        if d[o + 2:o + 4] == b"\xfb\x03" and struct.unpack(">H", d[o + 4:o + 6])[0] == 5:
            w, h, x, y = struct.unpack(">4f", d[o + 8:o + 24])
            if abs(h * TH - 21) < 1.5 and y * TH < 1 and d[o + 0x3A:o + 0x3C] == b"\x33\x05":
                L.append(o)
    runs = []; cur = [L[0]]
    for o in L[1:]:
        if o - cur[-1] == 0x44: cur.append(o)
        else: runs.append(cur); cur = [o]
    runs.append(cur)
    return runs


def spelled(d, run, cells):
    out = ""
    for o in run:
        x = struct.unpack(">f", d[o + 0x10:o + 0x14])[0] * TW
        best = min(cells.items(), key=lambda kv: abs(kv[1][0] - x))
        out += best[0] if abs(best[1][0] - x) <= 4 else "#"
    return out


def coverage(banks, tex):
    cov = np.asarray(tex)[..., 3] > 0
    cov = cov.copy()
    for d in banks:
        for o in range(0, len(d) - 24, 4):
            if d[o + 2:o + 4] == b"\xfb\x03" and struct.unpack(">H", d[o + 4:o + 6])[0] == 5:
                w, h, x, y = struct.unpack(">4f", d[o + 8:o + 24])
                if w > 0 and h > 0:
                    x0, y0 = int(x * TW), int(y * TH)
                    x1, y1 = int(np.ceil((x + w) * TW)), int(np.ceil((y + h) * TH))
                    cov[max(0, y0):y1, max(0, x0):x1] = True
    return cov


def free_slots(cov, need_h=23):
    """Free horizontal bands (y, x0, x1), largest first, non-overlapping."""
    H, W = cov.shape
    taken = np.zeros_like(cov); bands = []
    while True:
        best = None
        for y in range(0, H - need_h, 1):
            band = (cov[y:y + need_h] | taken[y:y + need_h]).any(0)
            x = 0
            while x < W:
                if not band[x]:
                    s = x
                    while x < W and not band[x]: x += 1
                    if best is None or x - s > best[2] - best[1]:
                        best = (y, s, x)
                x += 1
        if best is None or best[2] - best[1] < 24:
            return bands
        bands.append(best); taken[best[0]:best[0] + need_h, best[1]:best[2]] = True


EXT = 2            # new glyph cells are 21 + 2*EXT tall: room for Й/Ё marks and Д/Ц/Щ tails


def render_glyph(ch, fnt, cap=17, base=19):
    """Glyph image (L) for a cell of 21 + 2*EXT rows; cap height and baseline
    match the original Latin row (caps on rows 2..18 of the 21-row cell)."""
    S = 4
    f = ImageFont.truetype(os.path.join(FONT_DIR, fnt), 64)
    capr = -f.getbbox("Н", anchor="ls")[1]
    f = ImageFont.truetype(os.path.join(FONT_DIR, fnt), int(64 * cap * S / capr))
    l, t, r, b = f.getbbox(ch, anchor="ls")
    H = (21 + 2 * EXT) * S
    im = Image.new("L", (r - l + 4 * S, H), 0)
    ImageDraw.Draw(im).text((2 * S - l, (base + EXT) * S), ch, font=f, fill=255, anchor="ls")
    # Segoe UI Semibold strokes are 2.9 px at this size, the original Latin
    # ones 3.2-3.3: thicken by 1/4 px per side (one 4x supersample pixel)
    from PIL import ImageFilter
    im = im.filter(ImageFilter.MaxFilter(3))
    bb = im.getbbox()
    im = im.crop((bb[0], 0, bb[2], H))
    return im.resize((max(1, round(im.width / S)), 21 + 2 * EXT), Image.LANCZOS)


def main(a):
    prev = a[a.index("--preview") + 1] if "--preview" in a else None
    tex_src, tex_dst, mw, mo, fw, fo = a[1:7]
    header, tex, tail = load_dds(tex_src)
    banks = [bytearray(open(mw, "rb").read()), bytearray(open(fw, "rb").read())]
    cells = latin_cells(tex)
    need = sorted({c for t in TITLES.values() for c in t if c != " " and c not in SAME})
    cov = coverage(banks, tex)
    bands = free_slots(cov, 21 + 2 * EXT + 2)
    # draw new glyphs
    glyph = {}
    for c, lat in SAME.items():
        x0, x1 = cells[lat]; glyph[c] = (x0 - 1, x1 - x0 + 2, 0, 21)  # (x, w, y, h): ink + 1 px each side
    fill = Image.new("RGBA", (1, 1), (255, 255, 255, 255))
    bi, cx = 0, None
    for c in need:
        g = render_glyph(c, "seguisb.ttf")
        w = g.width + 2; gh = 21 + 2 * EXT
        while True:
            y, b0, b1 = bands[bi]
            if cx is None: cx = b0 + 1
            if cx + w <= b1 - 1: break
            bi += 1; cx = None
            if bi >= len(bands): raise SystemExit("no room for glyphs")
        y, b0, b1 = bands[bi]
        cell = Image.new("RGBA", (w, gh), (255, 255, 255, 0))
        al = Image.new("L", (w, gh), 0); al.paste(g, (1, 0)); cell.putalpha(al)
        tex.paste((0, 0, 0, 0), (cx, y, cx + w, y + gh))
        tex.alpha_composite(cell, (cx, y))
        glyph[c] = (cx, w, y, gh)
        cx += w + 1
    # rewrite the runs
    report = []
    for d in banks:
        runs = []
        for run in records(d):
            en = spelled(d, run, cells)
            for t in TITLES:                       # two copies back to back
                if len(en) == 2 * len(t) and en == t * 2:
                    runs += [(t, run[:len(t)]), (t, run[len(t):])]; break
            else:
                runs.append((en, run))
        for en, run in runs:
            if en not in TITLES:
                continue
            ru = TITLES[en]
            letters = [c for c in ru if c != " "]
            assert len(letters) <= len(run), (en, ru)
            gaps = [0] * len(letters); k = 0
            for i, c in enumerate(ru):
                if c == " ": gaps[k] += SPACE
                else: k += 1
            # original centre of the run
            pos = [struct.unpack(">f", d[o + 0x18:o + 0x1C])[0] for o in run]
            ow = [struct.unpack(">f", d[o + 8:o + 12])[0] * TW for o in run]
            mid = ((pos[0] - ow[0] / 2) + (pos[-1] + ow[-1] / 2)) / 2
            ws = [glyph[c][1] for c in letters]
            centres = [0.0]
            for i in range(1, len(letters)):
                centres.append(centres[-1] + (ws[i - 1] + ws[i]) / 2 + KERN + gaps[i])
            span = (centres[-1] + ws[-1] / 2) - (centres[0] - ws[0] / 2)
            shift = mid - ((centres[0] - ws[0] / 2) + span / 2)
            for i, o in enumerate(run):
                if i < len(letters):
                    x, w, y, h = glyph[letters[i]]
                    struct.pack_into(">4f", d, o + 8, w / TW, h / TH, x / TW, y / TH)
                    struct.pack_into(">f", d, o + 0x18, centres[i] + shift)
                    # pivot: centre in x; in y the 21-row cell centre, so the
                    # taller cells keep the same baseline as the Latin ones
                    struct.pack_into(">2f", d, o + 0x3C, w / 2, 10.5 + (h - 21) / 2)
                else:
                    struct.pack_into(">4f", d, o + 8, 0.0, 0.0, 0.0, 0.0)
                    struct.pack_into(">f", d, o + 0x18, mid)
            report.append((en, ru))
    open(mo, "wb").write(banks[0]); open(fo, "wb").write(banks[1])
    save_dds(tex_dst, header, tex, tail)
    print("glyphs", "".join(need), "bands", bands[:bi + 1])
    print("titles rewritten:", len(report), sorted(set(report)))
    if prev:
        bg = Image.new("RGBA", tex.size, (40, 40, 40, 255)); bg.alpha_composite(tex)
        im = bg.convert("RGB"); dr = ImageDraw.Draw(im)
        # render each Russian title from its glyph cells under the sheet
        rows = sorted(set(TITLES.values()))
        out = Image.new("RGB", (TW, TH + 24 * len(rows) + 4), (20, 30, 50)); out.paste(im, (0, 0))
        for k, t in enumerate(rows):
            x = 4
            for c in t:
                if c == " ": x += SPACE; continue
                gx, gw, gy, gh = glyph[c]
                out.paste(bg.crop((gx, gy, gx + gw, gy + gh)).convert("RGB"), (x, TH + 24 * k + 1 - (gh - 21) // 2)); x += gw + KERN
        out.save(prev)


if __name__ == "__main__":
    main(sys.argv)
