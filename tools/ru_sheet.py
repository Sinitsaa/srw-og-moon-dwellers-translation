#!/usr/bin/env python3
"""Russian translation helper for worksheets (export / apply / check).

Russian text goes into each entry's "en" field: the build tools read "en"
whatever its language. The Japanese original is in "jp", "text" or "lines".

  ru_sheet.py export SHEET OUT.tsv [--all]
        id<TAB>jp<TAB>current text, one entry per line (newlines as \\n).
        By default only displayed entries that are not yet Russian.
  ru_sheet.py apply SHEET IN.tsv
        IN: id<TAB>russian. Writes it into "en" and checks every line.
  ru_sheet.py check [SHEET ...]
        Checks the Russian already in the sheets (all worksheets if none given).
  ru_sheet.py status
        Per sheet: displayed entries, how many are Russian.
  ru_sheet.py glossary SHEET [SHEET ...] [--dry-run]
        Entries whose whole Japanese text is a glossary name (glossary/ru/names.tsv,
        line breaks ignored) get the Russian name, if they are not Russian yet.
        Good for speaker names, dictionary titles and data-table names.

SHEET is a path relative to worksheets/ (or a full path).
Checks: printf codes, formatting tags, stray < >, line count, pixel width
(same rules as tools/fitcheck.py, measured with the Russian font advances),
MTI byte limit (63), EBOOT byte budget for strings that cannot move,
and glyphs missing from the game font.
Options: --font PATH (default ~/srwmd-work/ext/Common/Dat/Font/font.bin)
"""
import glob
import json
import os
import re
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import workdir as _workdir  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
WS = os.path.join(REPO, "worksheets")
sys.path.insert(0, HERE)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import fitcheck as fc  # noqa: E402
import fttf  # noqa: E402

CYR = re.compile(r"[\u0400-\u04FF]")
EXTRA = open(os.path.join(REPO, "textures", "cyrillic.txt"), encoding="utf-8").read() \
    if os.path.exists(os.path.join(REPO, "textures", "cyrillic.txt")) else ""
_font = {}
_keyword_width = {}
_location_ids = {}


def font(path):
    if path not in _font:
        _font[path] = (fc.Font(path), fttf.Font(path))
    return _font[path]


def jp_of(e):
    t = e.get("jp", e.get("text", ""))
    if isinstance(t, list):
        t = "\n".join(t)
    if not t and e.get("lines"):
        t = "\n".join(e["lines"])
    return t


def esc(s):
    return s.replace("\\", "\\\\").replace("\n", "\\n").replace("\t", "\\t")


def unesc(s):
    out, i = [], 0
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s):
            out.append({"n": "\n", "t": "\t", "\\": "\\"}.get(s[i + 1], s[i:i + 2]))
            i += 2
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def sheet_path(s):
    return s if os.path.isabs(s) or s.startswith("worksheets") else os.path.join(WS, s)


def fmt_of(d):
    return str(d.get("format", "")).split()[0]


def displayed(e):
    return e.get("en") and not e.get("keep") and e.get("role", "display") in {"display", "text", "name+text"}


def is_ru(e):
    text = e.get("en", "")
    body = fc.TAG.sub("", text)
    if CYR.search(body):
        return True
    # A translated glossary link does not translate the English sentence
    # around it. Pure links/punctuation still count as translated labels.
    if re.search(r"[A-Za-z\u3040-\u30ff\u4e00-\u9fff]", body):
        return False
    return bool(CYR.search(text))


def keyword_article_width(path, fontpath):
    # Every dictionary article is shown in the same page widget. A short
    # Japanese cross-reference does not make that page narrower.
    key = (path, fontpath)
    if key not in _keyword_width:
        F, _ = font(fontpath)
        d = load(path)
        _keyword_width[key] = max(F.width(line) for entry in d['strings']
                                  if entry.get('kind') == 'text'
                                  for line in jp_of(entry).split('\n'))
    return _keyword_width[key]


def check(fmt, path, e, ru, fontpath):
    F, raw = font(fontpath)
    jp, en_ref = jp_of(e), e.get("en_orig", e.get("en", ""))
    probs = []
    single_line_label = False
    if fmt == 'LDBI':
        single_line_label = e.get('kind') == 'name'
        match = re.search(r'(ls\d{3}\.bin)(?:\.json)?$', str(path), flags=re.IGNORECASE)
        if match:
            source = os.path.join(_workdir.WORK, 'ext', 'Logic', 'Dat', 'logic', 'talk', match.group(1))
            if os.path.isfile(source):
                stamp = (os.path.getmtime(source), os.path.getsize(source))
                if source not in _location_ids or _location_ids[source][0] != stamp:
                    import script
                    with open(source, 'rb') as stream:
                        ids = set(script.ldbi_location_refs(stream.read()))
                    _location_ids[source] = (stamp, ids)
                single_line_label = single_line_label or e.get('id') in _location_ids[source][1]
        if single_line_label and any(separator in ru for separator in ('@', '\n', '\r')):
            probs.append('LDBI name/location label must stay on one line (no @ or newline)')
    pj, pr = fc.PRINTF.findall(jp), fc.PRINTF.findall(ru)
    if pj != pr and fc.PRINTF.findall(en_ref) != pr:
        probs.append("printf %s vs %s" % (pj, pr))
    ftags = lambda s: sorted(t for t in fc.TAG.findall(s) if fc.FMT_TAG.fullmatch(t) or re.fullmatch(r"<[A-Z](?:=[^<>]*)?>", t))
    if ftags(jp) != ftags(ru) and ftags(en_ref) != ftags(ru):
        probs.append("tags %s vs %s" % (ftags(en_ref), ftags(ru)))
    if re.search(r"[<>]", fc.TAG.sub("", ru)):
        probs.append("stray < or >")
    jl, el = fc.split_lines(fmt, jp or en_ref), fc.split_lines(fmt, ru.rstrip("\n") if fmt in ("FIXH", "CSB") else ru)
    if fmt in fc.DIALOGUE:
        max_lines, max_w = 3, {"LDBI": 832, "BMD": 800}[fmt]
    else:
        max_lines = fc.line_limit(fmt, path, len(jl), e.get("kind"))
        jw = [F.width(l) for l in jl]
        max_w = fc.width_limit(fmt, max(jw)) if len(jl) == 1 else max(jw)
        if fmt == 'FIXH' and 'KeyWordData.dat' in path and e.get('kind') == 'text':
            max_w = keyword_article_width(path, fontpath)
    if len(el) > max_lines:
        probs.append("lines %d > %d" % (len(el), max_lines))
    shown = [l.split("@")[0] for l in el] if fmt == "MTI" else el
    w = max(F.width(l) for l in shown)
    if w > max_w:
        probs.append(("width %d > %d px (short label: check on screen)" if max_w <= fc.LABEL_PX
                      else "width %d > %d px") % (w, max_w))
    if fmt == "MTI" and len(ru.encode("utf-8")) > 63:
        probs.append("MTI %d bytes > 63" % len(ru.encode("utf-8")))
    if fmt == "ELF" and not e.get("movable") and len(ru.encode("utf-8")) > e.get("budget", 1 << 30):
        probs.append("EBOOT %d bytes > %d (string cannot move)" % (len(ru.encode("utf-8")), e["budget"]))
    text = fc.TAG.sub("", ru)
    missing = sorted({c for c in text if ord(c) > 0x7E and c not in "\n\u3000"
                      and not raw.glyph(ord(c)) and not CYR.match(c)
                      and c not in EXTRA})
    if missing:
        probs.append("no glyph for %s" % "".join(missing))
    return probs


def load(p):
    with open(p, encoding='utf-8') as stream:
        return json.load(stream)


def save(p, d):
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(d, ensure_ascii=False, indent=1) + "\n")


def main(argv):
    fontpath = os.path.join(_workdir.WORK, "ext", "Common", "Dat", "Font", "font.bin")
    if "--font" in argv:
        i = argv.index("--font")
        fontpath = argv[i + 1]
        del argv[i:i + 2]
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[1]
    if cmd == "export":
        p = sheet_path(argv[2])
        d = load(p)
        allx = "--all" in argv
        rows = [e for e in d["strings"] if displayed(e) and (allx or not is_ru(e))]
        with open(argv[3], "w", encoding="utf-8", newline="\n") as f:
            for e in rows:
                f.write("%d\t%s\t%s\n" % (e["id"], esc(jp_of(e)), esc(e["en"])))
        print("%d entries exported" % len(rows))
    elif cmd == "apply":
        p = sheet_path(argv[2])
        d = load(p)
        fmt = fmt_of(d)
        by = {e["id"]: e for e in d["strings"]}
        n = bad = 0
        for line in open(argv[3], encoding="utf-8"):
            line = line.rstrip("\n")
            if not line.strip():
                continue
            i, ru = line.split("\t", 1)
            e = by[int(i)]
            ru = unesc(ru)
            if e.get("keep"):
                print("!! %s is a kept entry; skipped" % i)
                continue
            if not is_ru(e):
                e.setdefault("en_orig", e.get("en", ""))
            pr = check(fmt, p, e, ru, fontpath)
            if pr:
                bad += 1
                print("!! %s %r -> %r : %s" % (i, e.get("en_orig", "")[:40], ru[:60], "; ".join(pr)))
            e["en"] = ru
            n += 1
        save(p, d)
        left = sum(1 for e in d["strings"] if displayed(e) and not is_ru(e))
        print("%d applied, %d with problems, %d displayed entries still not Russian" % (n, bad, left))
    elif cmd == "check":
        paths = [sheet_path(s) for s in argv[2:]] or sorted(glob.glob(os.path.join(WS, "**", "*.json"), recursive=True))
        total = 0
        for p in paths:
            d = load(p)
            fmt = fmt_of(d)
            for e in d["strings"]:
                if displayed(e) and is_ru(e):
                    pr = check(fmt, p, e, e["en"], fontpath)
                    if pr:
                        total += 1
                        print("%s #%s: %s | %r" % (os.path.relpath(p, WS), e["id"], "; ".join(pr), e["en"][:60]))
        print("%d entries with problems" % total)
        return 1 if total else 0
    elif cmd == "glossary":
        import csv
        dry = "--dry-run" in argv
        g = {}
        for r in csv.DictReader(open(os.path.join(REPO, "glossary", "ru", "names.tsv"), encoding="utf-8"), delimiter="\t"):
            g[r["jp"].replace("\\n", "")] = r["ru"]
        for s_ in [a for a in argv[2:] if a != "--dry-run"]:
            p = sheet_path(s_)
            d = load(p)
            n = 0
            for e in d["strings"]:
                if not displayed(e) or is_ru(e):
                    continue
                j = jp_of(e).replace("\n", "")
                if j in g:
                    ru = g[j]
                    ru = ru.replace("\\n", "\n") if "\n" in e["en"] else ru.replace("\\n", " ")
                    e.setdefault("en_orig", e["en"])
                    e["en"] = ru
                    n += 1
            if not dry:
                save(p, d)
            print("%5d names %s %s" % (n, "would be set in" if dry else "set in", os.path.relpath(p, WS)))
    elif cmd == "status":
        for p in sorted(glob.glob(os.path.join(WS, "**", "*.json"), recursive=True)):
            d = load(p)
            shown = [e for e in d["strings"] if displayed(e)]
            if shown:
                ru = sum(1 for e in shown if is_ru(e))
                print("%5d / %5d  %s" % (ru, len(shown), os.path.relpath(p, WS)))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
