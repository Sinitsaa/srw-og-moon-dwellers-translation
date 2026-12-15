"""Worksheets: loading, the Russian/English/Japanese view of an entry, saving.

Russian goes into each entry's "en" field (the build tools read "en"). The
English it replaced is kept in "en_orig"; older translations without it take
the English from _en_backup/worksheets.
"""
import datetime
import glob
import json
import os
import re
import shutil
import sys
import threading

from . import settings as S

_tools_lock = threading.Lock()


def tools(settings):
    """Import the repo's tools (ru_sheet, fitcheck, fttf, script, fixh) once."""
    with _tools_lock:
        if settings.tools not in sys.path:
            sys.path.insert(0, settings.tools)
        import ru_sheet  # noqa: F401
        return sys.modules["ru_sheet"]


ARCHIVE_ORDER = ["Logic", "Battle", "Common", "General2d", "General3d", "EBOOT"]

# How each format separates lines in the stored text, for editing with real newlines.
SEPARATORS = {"LDBI": "@", "LOGO": "@", "ELF": "@", "BMD": "/　"}


def to_edit(fmt, s):
    sep = SEPARATORS.get(fmt)
    if not sep:
        return s
    if fmt == "BMD":
        import re
        return re.sub(r"/　?", "\n", s)
    return s.replace(sep, "\n")


def from_edit(fmt, s):
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    sep = SEPARATORS.get(fmt)
    if not sep:
        return s
    return s.replace("\n", sep)


class Sheet:
    def __init__(self, project, path):
        self.project = project
        self.path = path
        self.rel = os.path.relpath(path, project.settings.worksheets).replace("\\", "/")
        self.archive = "EBOOT" if self.rel == "EBOOT.elf.json" else self.rel.split("/", 1)[0]
        self._data = None
        self._en_backup = None
        self.stats = None          # (displayed, russian)
        self.lock = threading.RLock()

    # loading -------------------------------------------------------------
    @property
    def data(self):
        with self.lock:
            if self._data is None:
                with open(self.path, encoding="utf-8") as f:
                    self._data = json.load(f)
            return self._data

    def unload(self):
        with self.lock:
            self._data = None

    @property
    def fmt(self):
        return str(self.data.get("format", "")).split()[0]

    @property
    def name(self):
        return self.rel[:-5] if self.rel.endswith(".json") else self.rel

    @property
    def strings(self):
        return self.data["strings"]

    def by_id(self, i):
        for e in self.strings:
            if e["id"] == i:
                return e
        return None

    # entry views ------------------------------------------------------------
    def jp(self, e):
        return self.project.rs.jp_of(e)

    def is_ru(self, e):
        return bool(e.get("en")) and self.project.rs.is_ru(e)

    def ru(self, e):
        return e.get("en", "") if self.is_ru(e) else ""

    def en(self, e):
        if "en_orig" in e:
            return e["en_orig"]
        if not self.is_ru(e):
            return e.get("en", "")
        b = self.en_backup().get(e["id"])
        return b if b is not None else ""

    def en_backup(self):
        if self._en_backup is None:
            self._en_backup = {}
            p = os.path.join(self.project.settings["repo"], "_en_backup", "worksheets", *self.rel.split("/"))
            if os.path.exists(p):
                try:
                    for x in json.load(open(p, encoding="utf-8"))["strings"]:
                        if not x.get("en") or not self.project.rs.is_ru(x):
                            self._en_backup[x["id"]] = x.get("en", "")
                except (ValueError, KeyError):
                    pass
        return self._en_backup

    def done(self, e):
        """Nothing left to translate: Russian, or text without any Latin letters ("...", "!!", "???")."""
        if self.is_ru(e):
            return True
        en = e.get("en", "")
        return bool(en) and not re.search(r"[A-Za-z]", self.project.rs.fc.TAG.sub("", en))

    def displayed(self, e):
        return bool(self.project.rs.displayed(e))

    def editable(self, e):
        return not e.get("keep")

    def visible(self, e, show_internal=False):
        if e.get("keep"):
            return show_internal
        if self.displayed(e):
            return True
        return show_internal and bool(self.jp(e))

    def compute_stats(self):
        shown = [e for e in self.strings if self.displayed(e)]
        self.stats = (len(shown), sum(1 for e in shown if self.done(e)))
        return self.stats

    # editing ----------------------------------------------------------------
    def set_ru(self, e, text):
        """Store a Russian line (stored form, with the format's separators).
        An empty text restores the English."""
        with self.lock:
            if not text.strip():
                if "en_orig" in e:
                    e["en"] = e.pop("en_orig")
                elif self.is_ru(e):
                    e["en"] = self.en(e)
                return
            if "en_orig" not in e and not self.is_ru(e):
                e["en_orig"] = e.get("en", "")
            e["en"] = text

    def save(self):
        with self.lock:
            self.project.backup_once(self)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(self.data, ensure_ascii=False, indent=1) + "\n")
            os.replace(tmp, self.path)
            self.compute_stats()


class Project:
    def __init__(self, settings):
        self.settings = settings
        self.rs = tools(settings)
        self.sheets = []
        for p in sorted(glob.glob(os.path.join(settings.worksheets, "**", "*.json"), recursive=True)):
            self.sheets.append(Sheet(self, p))
        self.by_rel = {s.rel: s for s in self.sheets}
        self._backed = set()
        self.backup_dir = os.path.join(S.EDITOR_DIR, "backups",
                                       datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S"))

    def sheet(self, rel):
        return self.by_rel.get(rel)

    def backup_once(self, sheet):
        """Keep the file as it was before this session's first change."""
        if sheet.rel in self._backed:
            return
        dst = os.path.join(self.backup_dir, *sheet.rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(sheet.path, dst)
        self._backed.add(sheet.rel)

    def check(self, sheet, e, ru_stored):
        """Problems of a Russian line (stored form), using the repo's checker."""
        return self.rs.check(sheet.fmt, sheet.path, e, ru_stored, self.settings.font_path)
