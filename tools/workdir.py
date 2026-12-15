"""Where the work folder (pristine/dec/ext/build...) lives.

Order: environment variable SRWMD_WORK; the path written in work_path.txt in
the repository root; ~/srwmd-work.
"""
import os

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def work():
    env = os.environ.get("SRWMD_WORK")
    if env:
        return env
    p = os.path.join(_REPO, "work_path.txt")
    if os.path.exists(p):
        line = open(p, encoding="utf-8").read().strip()
        if line and os.path.isdir(line):
            return line
    return os.path.join(os.path.expanduser("~"), "srwmd-work")


WORK = work()
