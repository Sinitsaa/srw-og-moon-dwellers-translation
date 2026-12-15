"""Glyphs of the game font as the build ships it (proportional Latin + Cyrillic).

The font is patched in memory with tools/fttf.make_proportional, exactly as the
build does, then each glyph cell is read on demand as 32x32 RGBA bytes.
"""
import hashlib
import os
import pickle
import threading


class GameFont:
    def __init__(self, settings, cache_dir):
        self.settings = settings
        self.cache_dir = cache_dir
        self.cells = {}            # cp -> (advance, bytes RGBA 32*32*4) or None
        self.font = None
        self.cell_w = self.cell_h = 32
        self.ready = False
        self.error = ""
        self.lock = threading.Lock()

    def _key(self):
        p = self.settings.font_path
        st = os.stat(p)
        cyr = os.path.join(self.settings["repo"], "textures", "cyrillic.png")
        extra = os.stat(cyr).st_mtime if os.path.exists(cyr) else 0
        return hashlib.sha1(("%s|%d|%d|%s" % (p, st.st_size, st.st_mtime, extra)).encode()).hexdigest()[:16]

    def load(self):
        try:
            import fttf  # tools/ is on sys.path (project.tools)
            key = self._key()
            cache = os.path.join(self.cache_dir, "font_%s.pickle" % key)
            if os.path.exists(cache):
                with open(cache, "rb") as f:
                    data = pickle.load(f)
                f = fttf.Font.__new__(fttf.Font)
                f.__dict__.update(data)
            else:
                f = fttf.Font(self.settings.font_path)
                fttf.make_proportional(f, write=True)
                with open(cache, "wb") as out:
                    pickle.dump(f.__dict__, out)
            self.font = f
            self.cell_w, self.cell_h = f.cell_w, f.cell_h
            self.ready = True
        except Exception as ex:  # shown in the preview instead of a picture
            self.error = "%s: %s" % (type(ex).__name__, ex)

    def glyph(self, cp):
        """(advance, RGBA bytes) or None when the font has no glyph."""
        with self.lock:
            if cp in self.cells:
                return self.cells[cp]
            g = self.font.glyph(cp) if self.font else None
            if not g:
                self.cells[cp] = None
                return None
            adv, col, row = g
            img = self.font.read_cell(col, row)
            raw = bytes(c for line in img for px in line for c in px)
            self.cells[cp] = (adv, raw)
            return self.cells[cp]
