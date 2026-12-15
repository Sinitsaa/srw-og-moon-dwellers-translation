#!/usr/bin/env python3
"""Russian end-of-phrase punctuation in translated worksheets.

Rules (docs/style-guide.md, «Знаки в конце фразы»):
  ...!  -> !..      ...?  -> ?..      ...?! / ...!? -> ?!..
  !...  -> !..      ?...  -> ?..      !? -> ?!
  !!    -> !        !!! stays (three or more -> !!!), ...!!! -> !!!..
  ??    -> ?        ?!! / !?! / ?!?! -> ?!
Runs made only of dots ("...", "......") or only of "?" ("????" placeholder)
are not touched; a single abbreviation dot before ?/! stays («вкл.!»).  Only entries whose
"en" has Cyrillic letters are changed; tags <...> are left alone.

  ru_punct.py check [SHEET ...]   list what would change (all worksheets by default)
  ru_punct.py fix   [SHEET ...]   rewrite the worksheets
"""
import glob
import json
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = os.path.join(REPO, "worksheets")
CYR = re.compile("[А-Яа-яЁё]")
RUN = re.compile(r"[.!?…]{2,}")
TAG = re.compile(r"(<[^<>]*>)")


def norm_run(run):
    if "!" not in run and "?" not in run:
        return run                       # plain dots
    if "!" not in run and "." not in run and "…" not in run:
        return run                       # "????" is a placeholder (unknown name), not a question
    dots = run.count(".") + 3 * run.count("…")
    q = "?" in run
    e = run.count("!")
    if q:
        core = "?!" if e else "?"
    else:
        core = "!!!" if e >= 3 else "!"
    if dots == 1:                        # abbreviation dot before ?/! stays: «вкл.!»
        return (run[0] + core) if run[0] == "." else (core + ".")
    return core + (".." if dots >= 2 else "")


def norm_text(s):
    parts = TAG.split(s)
    for i in range(0, len(parts), 2):    # even parts are outside tags
        parts[i] = RUN.sub(lambda m: norm_run(m.group(0)), parts[i])
    return "".join(parts)


def sheets(args):
    if args:
        return [os.path.join(WS, *a.split("/")) for a in args]
    return sorted(glob.glob(os.path.join(WS, "**", "*.json"), recursive=True))


def main(argv):
    if len(argv) < 2 or argv[1] not in ("check", "fix"):
        print(__doc__)
        return 2
    fix = argv[1] == "fix"
    total = files = 0
    for p in sheets(argv[2:]):
        try:
            d = json.load(open(p, encoding="utf-8"))
        except (ValueError, OSError):
            continue
        if not isinstance(d, dict) or "strings" not in d:
            continue
        n = 0
        for e in d["strings"]:
            t = e.get("en")
            if not isinstance(t, str) or e.get("keep") or not CYR.search(t):
                continue
            u = norm_text(t)
            if u != t:
                n += 1
                if not fix and total + n <= 60:
                    print("%s #%s: %r -> %r" % (os.path.relpath(p, WS), e.get("id"), t, u))
                e["en"] = u
        if n:
            files += 1
            total += n
            if fix:
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(d, f, ensure_ascii=False, indent=1)
                    f.write("\n")
    print("%s: %d entries in %d worksheets" % ("fixed" if fix else "would change", total, files))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
