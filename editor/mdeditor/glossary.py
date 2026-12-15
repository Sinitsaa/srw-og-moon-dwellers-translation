"""Glossary (glossary/ru/*.tsv) and translation memory (same Japanese elsewhere)."""
import csv
import os
import re
import threading

NAMES = ("glossary", "ru", "names.tsv")


class Term:
    __slots__ = ("category", "jp", "en", "ru", "note", "source")

    def __init__(self, category, jp, en, ru, note, source):
        self.category, self.jp, self.en, self.ru, self.note, self.source = category, jp, en, ru, note, source


class Glossary:
    def __init__(self, repo):
        self.repo = repo
        self.terms = []
        self.load()

    @property
    def path(self):
        return os.path.join(self.repo, *NAMES)

    def load(self):
        self.terms = []
        folder = os.path.dirname(self.path)
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if not name.endswith(".tsv"):
                continue
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                for r in csv.DictReader(f, delimiter="\t"):
                    jp = (r.get("jp") or "").replace("\\n", "")
                    ru = (r.get("ru") or "").replace("\\n", " ")
                    if jp and ru:
                        self.terms.append(Term(r.get("category", ""), jp, r.get("en", ""), ru,
                                               r.get("note", ""), name))
        # longest Japanese first, so a long name wins over a name inside it
        self.by_len = sorted(self.terms, key=lambda t: -len(t.jp))

    def find_in(self, jp):
        """Terms whose Japanese occurs in the text, longest match first, no overlaps."""
        text = re.sub(r"\s", "", jp)
        taken = [False] * len(text)
        out, seen = [], set()
        for t in self.by_len:
            if len(t.jp) < 2 and not re.match(r"[一-鿿]", t.jp):
                continue
            start = text.find(t.jp)
            while start >= 0:
                if not any(taken[start:start + len(t.jp)]):
                    for i in range(start, start + len(t.jp)):
                        taken[i] = True
                    if (t.jp, t.ru) not in seen:
                        out.append((start, t))
                        seen.add((t.jp, t.ru))
                    break
                start = text.find(t.jp, start + 1)
        return [t for _, t in sorted(out, key=lambda x: x[0])]

    def search(self, q, limit=500):
        q = q.strip().lower()
        if not q:
            return self.terms[:limit]
        return [t for t in self.terms if q in t.jp.lower() or q in t.en.lower()
                or q in t.ru.lower() or q in t.note.lower()][:limit]

    def add(self, category, jp, en, ru, note=""):
        new = not os.path.exists(self.path)
        with open(self.path, "a", encoding="utf-8", newline="\n") as f:
            if new:
                f.write("category\tjp\ten\tru\tnote\n")
            f.write("\t".join(x.replace("\t", " ").replace("\n", "\\n")
                              for x in (category, jp, en, ru, note)) + "\n")
        self.load()


def norm_jp(s):
    return re.sub(r"[\s「」『』@/　]", "", s)


class Memory:
    """Japanese text -> Russian translations found in all worksheets. Built in a thread."""

    def __init__(self, project):
        self.project = project
        self.index = {}
        self.ready = False
        self.lock = threading.Lock()

    def build(self, progress=None):
        idx = {}
        sheets = self.project.sheets
        for n, sh in enumerate(sheets):
            try:
                for e in sh.strings:
                    if sh.is_ru(e):
                        key = norm_jp(sh.jp(e))
                        if key:
                            idx.setdefault(key, []).append((sh.rel, e["id"], e["en"]))
            except (ValueError, KeyError):
                pass
            if progress:
                progress(n + 1, len(sheets))
        with self.lock:
            self.index, self.ready = idx, True

    def update(self, sheet, e):
        key = norm_jp(sheet.jp(e))
        if not key:
            return
        with self.lock:
            rows = [r for r in self.index.get(key, []) if not (r[0] == sheet.rel and r[1] == e["id"])]
            if sheet.is_ru(e):
                rows.append((sheet.rel, e["id"], e["en"]))
            self.index[key] = rows

    def lookup(self, sheet, e):
        with self.lock:
            rows = self.index.get(norm_jp(sheet.jp(e)), [])
        out, seen = [], set()
        for rel, i, ru in rows:
            if rel == sheet.rel and i == e["id"]:
                continue
            if ru not in seen:
                seen.add(ru)
                out.append((rel, i, ru))
        return out
