#!/usr/bin/env python3
"""Russian labels for the map battle pop-ups (HIT / MISS / カウンター, barrier
names, debuffs ...): General3d/Dat/Particle/MapFontEffect/@Ja/edp4990_ja.edp.

The .edp is a particle bank ("PDE@", big-endian).  Its 62 effect records
(names "NNNN_moji") each hold the UV rect of one label: four floats followed
by the texture size 1024.0, 2048.0.  The texture is embedded at the end of
the file as a DXT5 DDS, 1024x2048 with 12 mip levels.  Labels are white with
a black outline; the effect tints them (HIT orange, MISS cyan, カウンター red).

This tool decodes the texture, clears every label rect listed in LABELS,
draws the Russian text there (bold italic, centred, squeezed to fit), rebuilds
the mip chain, re-encodes DXT5 and writes it back in place (same size, the
records are not touched).

  edp_text.py IN.edp OUT.edp [--preview P.png]
"""
import io
import os
import struct
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image, ImageDraw, ImageFont
from exfont_text import FONT_DIR

FONT = "segoeuiz.ttf"          # Segoe UI Bold Italic, like the original
CAP = 38                       # cap height in px (original ~40 in 64 px rows)
SS = 4

# (x0, y0, x1, y1) in texture pixels -> Russian.  Japanese for reference.
LABELS = [
    ((0, 0, 600, 64), "Оргонное облако"),            # オルゴン・クラウド
    ((600, 0, 1000, 64), "Точность- L2"),            # 照準値ダウンＬ２
    ((0, 64, 600, 128), "Отражающее поле"),          # ディフレクトフィールド
    ((600, 64, 1000, 128), "Точность- L3"),
    ((0, 128, 600, 192), "Оргонное облако S"),
    ((600, 128, 1000, 192), "Перемещение-"),         # 移動力ダウン
    ((0, 192, 600, 256), "Оргонное облако H"),
    ((600, 192, 1000, 256), "Атака- L1"),            # 攻撃ダウンＬ１
    ((0, 256, 432, 320), "Блок робота"),
    ((432, 256, 864, 320), "Полный блок"),
    ((0, 320, 432, 384), "Блок пилота"),
    ((432, 320, 832, 384), "Атака- L2"),
    ((832, 320, 1000, 384), "МИМО"),                 # MISS
    ((0, 384, 400, 448), "Атака- L3"),
    ((400, 384, 800, 448), "Дальность-"),            # 射程ダウン
    ((0, 448, 400, 512), "EN- L1"),                  # ＥＮダウンＬ１
    ((400, 448, 800, 512), "EN- L2"),
    ((0, 512, 400, 576), "EN- L3"),
    ((400, 512, 800, 576), "Ослабление L1"),         # 能力ダウンＬ１
    ((0, 576, 400, 640), "Ослабление L2"),
    ((400, 576, 800, 640), "Ослабление L3"),
    ((0, 640, 400, 704), "Мораль- L1"),              # 気力ダウンＬ１
    ((400, 640, 800, 704), "Мораль- L2"),
    ((0, 704, 400, 768), "Мораль- L3"),
    ((400, 704, 800, 768), "Броня- L1"),             # 装甲値ダウンＬ１
    ((0, 768, 400, 832), "Броня- L2"),
    ((400, 768, 800, 832), "Броня- L3"),
    ((0, 832, 400, 896), "Мобильность- L1"),         # 運動性ダウンＬ１
    ((400, 832, 800, 896), "Мобильность- L2"),
    ((0, 896, 400, 960), "Мобильность- L3"),
    ((400, 896, 800, 960), "Точность- L1"),
    ((0, 960, 392, 1024), "ТК-поле"),                # 念動フィールド
    ((392, 960, 784, 1024), "ТК-поле S"),
    ((0, 1024, 392, 1088), "Искажающее поле"),       # 歪曲フィールド
    ((392, 1024, 784, 1088), "Антилучевое поле"),    # ＡＢフィールド
    ((0, 1088, 392, 1152), "Энергополе"),            # Ｅフィールド
    ((392, 1088, 784, 1152), "G-стена"),
    ((0, 1152, 392, 1216), "G-территория"),
    ((392, 1152, 784, 1216), "Щит божьего слуги"),   # 神僕の盾
    ((0, 1216, 392, 1280), "Божий щит"),             # 神の盾
    ((392, 1216, 784, 1280), "Звериный щит"),        # 神獣盾
    ((0, 1280, 392, 1344), "Ларсейлам"),             # ラースエイレム
    ((392, 1280, 784, 1344), "Пассивный бит"),
    ((0, 1344, 392, 1408), "TE-сфера"),
    ((392, 1344, 784, 1408), "Лучевое покрытие"),    # ビームコート
    ((0, 1408, 392, 1472), "Поглощение лучей"),      # ビーム吸収
    ((392, 1408, 680, 1472), "Двойник"),             # 分身
    ((680, 1408, 968, 1472), "ПОПАЛ"),               # HIT
    ((0, 1472, 288, 1536), "Крит"),                  # クリティカル
    ((288, 1472, 576, 1536), "Контратака"),          # カウンター
    ((576, 1472, 864, 1536), "Везунчик"),            # ラッキー
    ((0, 1536, 288, 1600), "Глушилка"),              # ジャマー
    ((288, 1536, 576, 1600), "Серия действий"),      # 連続行動
    ((576, 1536, 850, 1600), "Погл. SP L1"),    # ＳＰ吸収Ｌ１
    ((0, 1600, 274, 1664), "Погл. SP L2"),
    ((280, 1600, 554, 1664), "Погл. SP L3"),
    ((560, 1600, 834, 1664), "Запрет духа"),         # 精神禁止
    ((0, 1664, 274, 1728), "Небоеспособен"),         # 戦闘不能
    ((280, 1664, 554, 1728), "Погл. EN L1"),    # ＥＮ吸収Ｌ１
    ((560, 1664, 834, 1728), "Погл. EN L2"),
    ((0, 1728, 274, 1792), "Погл. EN L3"),
]


def font(px):
    return ImageFont.truetype(os.path.join(FONT_DIR, FONT), px)


def render(text, w, h):
    """RGBA label w x h: white, black outline, centred, squeezed to fit."""
    f = font(100 * SS)
    cap = -f.getbbox("Н", anchor="ls")[1]
    size = int(100 * SS * CAP * SS / cap)
    stroke = 3 * SS
    while True:
        f = font(size)
        l, t, r, b = f.getbbox(text, anchor="ls", stroke_width=stroke)
        tw = r - l
        if tw <= (w - 6) * SS / 0.62 or size < 40 * SS:
            break
        size = int(size * 0.94)
    capr = -f.getbbox("Н", anchor="ls")[1]
    cw, ch = tw + 8 * SS, h * SS
    m = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    base = ch // 2 + capr // 2
    ImageDraw.Draw(m).text((4 * SS - l, base), text, font=f, fill=(255, 255, 255, 255),
                           anchor="ls", stroke_width=stroke, stroke_fill=(0, 0, 0, 255))
    bb = m.getbbox()
    m = m.crop((bb[0], 0, bb[2], ch))
    maxw = (w - 6) * SS
    if m.width > maxw:
        m = m.resize((maxw, ch), Image.LANCZOS)
    out = Image.new("RGBA", (w * SS, ch), (0, 0, 0, 0))
    out.alpha_composite(m, ((w * SS - m.width) // 2, 0))
    return out.resize((w, h), Image.LANCZOS)


def dxt5(img):
    b = io.BytesIO()
    w, h = img.size
    if w < 4 or h < 4:                     # DXT works on 4x4 blocks
        pad = Image.new("RGBA", (max(4, w), max(4, h)), (0, 0, 0, 0))
        pad.paste(img, (0, 0))
        img = pad
    img.save(b, "DDS", pixel_format="DXT5")
    return b.getvalue()[128:]


def main(a):
    prev = a[a.index("--preview") + 1] if "--preview" in a else None
    d = bytearray(open(a[1], "rb").read())
    i = d.find(b"DDS ")
    hdr = d[i:i + 128]
    H, W = struct.unpack("<II", hdr[12:20])
    mips = struct.unpack("<I", hdr[28:32])[0] or 1
    tex = Image.open(io.BytesIO(bytes(d[i:]))).convert("RGBA")
    for (x0, y0, x1, y1), text in LABELS:
        tex.paste((0, 0, 0, 0), (x0, y0, x1, y1))
        tex.alpha_composite(render(text, x1 - x0, y1 - y0), (x0, y0))
    data = b""
    lvl = tex
    for k in range(mips):
        data += dxt5(lvl)
        nw, nh = max(1, lvl.width // 2), max(1, lvl.height // 2)
        lvl = tex.resize((nw, nh), Image.LANCZOS)
    old = len(d) - i - 128
    if len(data) != old:
        raise SystemExit("mip data %d bytes, original %d" % (len(data), old))
    d[i + 128:] = data
    open(a[2], "wb").write(d)
    print("repainted %d labels, %dx%d, %d mips -> %s" % (len(LABELS), W, H, mips, a[2]))
    if prev:
        bg = Image.new("RGBA", tex.size, (60, 60, 90, 255))
        bg.alpha_composite(tex)
        bg.convert("RGB").save(prev)


if __name__ == "__main__":
    main(sys.argv)
