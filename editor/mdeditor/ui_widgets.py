"""Small widgets: game-font preview, width bars, syntax highlight of tags."""
import re

from PySide6.QtCore import Qt, QRect, QSize
from PySide6.QtGui import (QColor, QFont, QImage, QPainter, QPen, QPixmap, QSyntaxHighlighter,
                           QTextCharFormat)
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget

TAG = re.compile(r"<[^<>]*>")
FMT_TAG = re.compile(r"<(?:/[^<>]*|[^<>]*=[^<>]*)>")
KEYWORD_COLOR = QColor(255, 190, 70)


class TagHighlighter(QSyntaxHighlighter):
    """Keyword tags in orange, format tags and printf codes in grey, line markers in blue."""

    def __init__(self, doc):
        super().__init__(doc)
        self.kw = QTextCharFormat()
        self.kw.setForeground(QColor(200, 110, 0))
        self.kw.setFontWeight(QFont.Bold)
        self.fmt = QTextCharFormat()
        self.fmt.setForeground(QColor(120, 120, 120))
        self.code = QTextCharFormat()
        self.code.setForeground(QColor(40, 110, 200))
        self.space = QTextCharFormat()
        self.space.setBackground(QColor(255, 200, 200))

    def highlightBlock(self, text):
        for m in TAG.finditer(text):
            self.setFormat(m.start(), m.end() - m.start(), self.fmt if FMT_TAG.fullmatch(m.group()) else self.kw)
        for m in re.finditer(r"%[-+#0]?\d*(?:\.\d+)?[hl]?[diouxXfcs]|[@;]", text):
            self.setFormat(m.start(), m.end() - m.start(), self.code)
        for m in re.finditer(r"  +| +$", text):
            self.setFormat(m.start(), m.end() - m.start(), self.space)


class Preview(QWidget):
    """Draws the lines with the game's own glyphs inside a window of the allowed width."""

    PAD = 12

    def __init__(self, gamefont):
        super().__init__()
        self.gf = gamefont
        self.lines, self.max_w, self.max_lines, self.widths = [], 800, 3, []
        self.scale = 0.75
        self._images = {}
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumHeight(60)

    def set_text(self, lines, widths, max_w, max_lines):
        self.lines, self.widths, self.max_w, self.max_lines = lines, widths, max_w, max_lines
        self.updateGeometry()
        self.update()

    def _glyph(self, cp, tint=None):
        key = (cp, tint.rgb() if tint else None)
        if key in self._images:
            return self._images[key]
        g = self.gf.glyph(cp) if self.gf.ready else None
        if not g:
            self._images[key] = None
            return None
        adv, raw = g
        img = QImage(raw, self.gf.cell_w, self.gf.cell_h, self.gf.cell_w * 4, QImage.Format_RGBA8888).copy()
        if tint is not None:
            p = QPainter(img)
            p.setCompositionMode(QPainter.CompositionMode_Multiply)
            p.fillRect(img.rect(), tint)
            p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
            p.drawImage(0, 0, QImage(raw, self.gf.cell_w, self.gf.cell_h, self.gf.cell_w * 4,
                                     QImage.Format_RGBA8888))
            p.end()
        self._images[key] = (adv, img)
        return self._images[key]

    def sizeHint(self):
        n = max(len(self.lines), self.max_lines, 1)
        return QSize(int((self.max_w + 2 * self.PAD) * self.scale) + 4,
                     int((n * self.gf.cell_h + 2 * self.PAD) * self.scale) + 22)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), self.palette().window())
        if not self.gf.ready:
            p.drawText(self.rect().adjusted(4, 4, -4, -4), Qt.TextWordWrap,
                       "Шрифт игры загружается…" if not self.gf.error else "Шрифт не загружен: " + self.gf.error)
            return
        need = max([self.max_w] + list(self.widths)) + 2 * self.PAD
        s = min(self.scale, max(0.25, (self.width() - 8) / need))
        ch = self.gf.cell_h
        n = max(len(self.lines), self.max_lines, 1)
        box = QRect(2, 2, int((self.max_w + 2 * self.PAD) * s), int((n * ch + 2 * self.PAD) * s))
        p.fillRect(box, QColor(18, 30, 62))
        p.setPen(QPen(QColor(110, 140, 200), 1))
        p.drawRect(box)
        # allowed line count
        if len(self.lines) > self.max_lines:
            y = box.top() + int((self.PAD + self.max_lines * ch) * s)
            p.setPen(QPen(QColor(230, 60, 60), 1, Qt.DashLine))
            p.drawLine(box.left(), y, box.left() + box.width() + 400, y)
        p.scale(s, s)
        x0, y0 = (box.left() + 0.0) / s + self.PAD, (box.top() + 0.0) / s + self.PAD
        for li, line in enumerate(self.lines):
            x = x0
            for ch_, kw in self._segments(line):
                cp = ord(ch_)
                if ch_ == "　":
                    x += 32
                    continue
                g = self._glyph(cp, KEYWORD_COLOR if kw else None)
                if g is None:
                    p.fillRect(int(x), int(y0 + li * ch + 4), 18, ch - 8, QColor(220, 40, 40))
                    x += 20
                    continue
                adv, img = g
                p.drawImage(int(x), int(y0 + li * ch), img)
                x += adv
            if li < len(self.widths) and self.widths[li] > self.max_w:
                p.fillRect(int(x0 + self.max_w), int(y0 + li * ch), int(self.widths[li] - self.max_w), ch,
                           QColor(230, 40, 40, 110))
        p.resetTransform()
        # right edge of the allowed width
        p.setPen(QPen(QColor(230, 60, 60), 1))
        xr = box.left() + int((self.PAD + self.max_w) * s)
        p.drawLine(xr, box.top(), xr, box.bottom())
        p.setPen(self.palette().text().color())
        p.drawText(4, box.bottom() + 16, "ширина окна %d px · строк ≤ %d · масштаб %d%%" %
                   (self.max_w, self.max_lines, int(s * 100)))

    @staticmethod
    def _segments(line):
        """Characters of a line with tags removed; True for characters inside keyword tags."""
        out, pos = [], 0
        for m in TAG.finditer(line):
            out += [(c, False) for c in line[pos:m.start()]]
            if not FMT_TAG.fullmatch(m.group()):
                out += [(c, True) for c in m.group()[1:-1]]
            pos = m.end()
        out += [(c, False) for c in line[pos:]]
        return out

    def wheelEvent(self, ev):
        if ev.modifiers() & Qt.ControlModifier:
            self.scale = min(2.0, max(0.4, self.scale + (0.1 if ev.angleDelta().y() > 0 else -0.1)))
            self.updateGeometry()
            self.update()
        else:
            super().wheelEvent(ev)


class WidthBars(QLabel):
    def __init__(self):
        super().__init__()
        self.setWordWrap(True)
        self.setTextFormat(Qt.RichText)

    def show_measure(self, m):
        if m is None:
            self.setText("")
            return
        rows = []
        for i, w in enumerate(m.widths):
            bad = w > m.max_w
            pct = min(100, int(100 * w / max(1, m.max_w)))
            color = "#d33" if bad else ("#e90" if pct > 92 else "#3a3")
            full = 160
            fill = max(2, int(full * pct / 100))
            bar = ('<table cellspacing=0 cellpadding=0><tr><td bgcolor="%s" width=%d height=9></td>'
                   '<td bgcolor="#dddddd" width=%d height=9></td></tr></table>' % (color, fill, max(1, full - fill)))
            rows.append('<tr><td>строка %d&nbsp;</td><td>%s</td><td style="color:%s">&nbsp;%d / %d px%s</td></tr>'
                        % (i + 1, bar, color, w, m.max_w, ("  (+%d)" % (w - m.max_w)) if bad else ""))
        over = len(m.lines) > m.max_lines
        head = '<b style="color:%s">строк: %d / %d</b>' % ("#d33" if over else "#3a3", len(m.lines), m.max_lines)
        txt = head + "<table>%s</table>" % "".join(rows)
        if m.problems:
            txt += '<div style="color:#d33">⛔ ' + "<br>⛔ ".join(_esc(ru_problem(p)) for p in m.problems) + "</div>"
        if m.warnings:
            txt += '<div style="color:#c70">⚠ ' + "<br>⚠ ".join(_esc(p) for p in m.warnings) + "</div>"
        self.setText(txt)


_PROBLEMS = [
    (r"^lines (\d+) > (\d+)$", r"строк \1, а можно не больше \2"),
    (r"^width (\d+) > (\d+) px \(short label: check on screen\)$", r"ширина \1 px > \2 px (короткая подпись: проверьте на экране)"),
    (r"^width (\d+) > (\d+) px$", r"ширина \1 px > \2 px"),
    (r"^no glyph for (.*)$", r"в шрифте игры нет знаков: \1"),
    (r"^stray < or >$", r"лишний знак < или > вне тега (игра его съест)"),
    (r"^printf (.*) vs (.*)$", r"коды подстановки не совпадают: в оригинале \1, в переводе \2"),
    (r"^tags (.*) vs (.*)$", r"теги формата не совпадают: нужно \1, в переводе \2"),
    (r"^MTI (\d+) bytes > 63$", r"\1 байт > 63 (предел названия местности)"),
    (r"^EBOOT (\d+) bytes > (\d+).*$", r"\1 байт > \2 (строку EBOOT нельзя перенести)"),
]


def ru_problem(p):
    for a, b in _PROBLEMS:
        if re.match(a, p):
            return re.sub(a, b, p)
    return p


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def progress_color(done, total):
    if not total:
        return QColor(150, 150, 150)
    f = done / total
    if f >= 1:
        return QColor(60, 160, 70)
    if f > 0:
        return QColor(220, 150, 30)
    return QColor(150, 150, 150)
