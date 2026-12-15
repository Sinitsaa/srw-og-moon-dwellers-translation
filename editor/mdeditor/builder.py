"""Build the changed worksheets into the installed archives and install them.

Only the files of changed worksheets are rebuilt. Each archive is patched on
top of the copy that is installed now (decrypted once and cached), so earlier
work (font, textures, title cards) stays as it is. The game copy that is
replaced is kept in WORK/editor_backups for one-step rollback.
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import time

ARCHIVES = ["Logic", "Common", "General2d", "General3d", "Battle"]
STAGE_DATA = "Logic/Dat/FixedData/StageData.dat.json"


class BuildError(Exception):
    pass


def sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def rpcs3_running():
    """True / False, or None when it cannot be told."""
    if os.name == "nt":
        try:
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq rpcs3.exe", "/NH"], capture_output=True,
                                 text=True, creationflags=0x08000000).stdout
            return "rpcs3.exe" in out.lower()
        except OSError:
            return None
    try:
        for pid in os.listdir("/proc"):
            if pid.isdigit():
                try:
                    if "rpcs3" in open("/proc/%s/comm" % pid).read().lower():
                        return True
                except OSError:
                    pass
        return False
    except OSError:
        return None


class Builder:
    def __init__(self, settings, project, log=print):
        self.s = settings
        self.project = project
        self.log = log
        self.state_path = os.path.join(settings.state_dir, "installed.json")
        self.cancelled = False

    # what changed ----------------------------------------------------------------
    def state(self):
        if os.path.exists(self.state_path):
            try:
                return json.load(open(self.state_path, encoding="utf-8"))
            except ValueError:
                pass
        return None

    def save_state(self, st):
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)

    def baseline(self):
        """Take every worksheet as it is now as the installed state."""
        st = {"sheets": {sh.rel: sha1(sh.path) for sh in self.project.sheets},
              "time": time.strftime("%Y-%m-%d %H:%M"), "history": []}
        self.save_state(st)
        return st

    def changed(self):
        st = self.state() or self.baseline()
        known = st["sheets"]
        return [sh.rel for sh in self.project.sheets if known.get(sh.rel) != sha1(sh.path)]

    # paths --------------------------------------------------------------------
    def _w(self, *p):
        return os.path.join(self.s["work"], *p)

    def disc_sdat(self, a):
        return os.path.join(self.s["game_usrdir"], "PSARC", a + ".psarc.sdat")

    def hdd_sdat(self, a):
        return os.path.join(self.s.hdd_psarc, a + ".psarc.sdat")

    # running the repo's tools -----------------------------------------------------
    def run(self, tool, *args, label=None):
        cmd = [sys.executable, "-E", os.path.join(self.s.tools, tool)] + [str(a) for a in args]
        self.log("$ %s" % (label or " ".join([tool] + [os.path.basename(str(a)) for a in args])))
        kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="replace", env=env, **kw)
        t0, tail = time.time(), []
        for line in p.stdout:
            line = line.rstrip()
            tail.append(line)
            if len(tail) > 40:
                tail.pop(0)
            if line:
                self.log("  " + line)
        p.wait()
        if p.returncode:
            raise BuildError("%s завершился с кодом %d:\n%s" % (tool, p.returncode, "\n".join(tail[-12:])))
        return time.time() - t0

    # checks -------------------------------------------------------------------------
    def preflight(self, need_install=True):
        probs = []
        for d, what in ((self.s.worksheets, "worksheets"), (self._w("dec"), "srwmd-work/dec (расшифрованные архивы)"),
                        (self._w("pristine", "USRDIR", "PSARC"), "srwmd-work/pristine (исходные .sdat)")):
            if not os.path.isdir(d):
                probs.append("нет папки %s: %s" % (what, d))
        if need_install:
            probs += [p for p in self.s.problems() if "RPCS3" in p or "игры" in p]
            if rpcs3_running():
                probs.append("RPCS3 запущен — закройте его перед установкой")
        try:
            import Crypto  # noqa: F401
        except ImportError:
            probs.append("не установлен pycryptodome (запустите INSTALL-DEPS.cmd)")
        return probs

    # build ---------------------------------------------------------------------------
    def build_install(self, rels, install=True):
        t_start = time.time()
        groups = {}
        for rel in rels:
            a = "EBOOT" if rel == "EBOOT.elf.json" else rel.split("/", 1)[0]
            groups.setdefault(a, []).append(rel)
        if STAGE_DATA in rels:
            groups.setdefault("Common", [])     # stage title cards are drawn from StageData
        probs = self.preflight(install)
        if probs:
            raise BuildError("\n".join(probs))
        if self.s.tools not in sys.path:
            sys.path.insert(0, self.s.tools)
        import build as B
        import deploy as D
        done = []
        root = self._w("editor_build")
        shutil.rmtree(root, ignore_errors=True)
        os.makedirs(root, exist_ok=True)
        for a in [x for x in ARCHIVES + ["EBOOT"] if x in groups]:
            if self.cancelled:
                raise BuildError("остановлено")
            self.log("\n== %s: %d файл(ов)" % (a, len(groups[a])))
            if a == "EBOOT":
                self._eboot(root, install)
            else:
                self._archive(a, groups[a], root, install, B, D, STAGE_DATA in rels and a == "Common")
            done.append(a)
        if install:
            st = self.state() or {"sheets": {}, "history": []}
            for rel in rels:
                sh = self.project.sheet(rel)
                if sh:
                    st["sheets"][rel] = sha1(sh.path)
            st.setdefault("history", []).append({"time": time.strftime("%Y-%m-%d %H:%M"), "archives": done,
                                                 "sheets": rels})
            st["history"] = st["history"][-30:]
            self.save_state(st)
        self.log("\nГотово за %d с: %s" % (time.time() - t_start, ", ".join(done)))
        return done

    def _eboot(self, root, install):
        out = os.path.join(root, "eboot")
        self.run("build.py", "--work", self.s["work"], "--out", out, "--only", "EBOOT", "--no-scene-titles",
                 label="build.py --only EBOOT")
        src = os.path.join(out, "USRDIR", "EBOOT.BIN")
        if not os.path.exists(src):
            raise BuildError("EBOOT.BIN не собран")
        if install:
            dst = os.path.join(self.s["game_usrdir"], "EBOOT.BIN")
            bdir = self._w("editor_backups")
            os.makedirs(bdir, exist_ok=True)
            if os.path.exists(dst):
                shutil.copy2(dst, os.path.join(bdir, "EBOOT.BIN"))
            shutil.copy2(src, dst)
            self.log("установлен EBOOT.BIN")

    def _quiet(self, fn, *args):
        """Run a tools/ function with its print() sent to the editor log, not
        the console: a console window paused by a mouse selection (QuickEdit)
        blocks print() and froze installs after the copy (2026-12-11)."""
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            r = fn(*args)
        for line in buf.getvalue().splitlines():
            self.log(line)
        return r

    def _template(self, a):
        """The installed archive, decrypted; cached until the installed copy changes."""
        cache_dir = self._w("editor_cache")
        os.makedirs(cache_dir, exist_ok=True)
        psarc = os.path.join(cache_dir, a + ".psarc")
        meta = psarc + ".meta.json"
        disc = self.disc_sdat(a)
        st = os.stat(disc)
        want = {"size": st.st_size, "mtime": int(st.st_mtime)}
        if os.path.exists(psarc) and os.path.exists(meta):
            try:
                if json.load(open(meta)) == want:
                    return psarc
            except ValueError:
                pass
        self.log("расшифровка установленного %s (один раз, потом из кэша)..." % a)
        tmp = psarc + ".part"
        self.run("sdat.py", "decrypt", disc, tmp)
        os.replace(tmp, psarc)
        json.dump(want, open(meta, "w"))
        return psarc

    def _archive(self, a, rels, root, install, B, D, scene_titles):
        tree = os.path.join(root, "tree", a)
        for rel in rels:
            inner = rel[len(a) + 1:-5]
            orig = self._w("ext", a, *inner.split("/"))
            dst = os.path.join(tree, *inner.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            B.ensure_extracted(self.s["work"], a, [inner])
            ws = os.path.join(self.s.worksheets, *rel.split("/"))
            fmt = str(json.load(open(ws, encoding="utf-8")).get("format", "")).split()[0]
            tool = B.TOOL_FOR_FORMAT.get(fmt)
            if not tool:
                raise BuildError("%s: неизвестный формат %r" % (rel, fmt))
            self.run(tool, "build", orig, ws, dst, label="%s build %s" % (tool, inner))
        if scene_titles:
            st_orig = self._w("ext", "Common", "Dat", "SceneTitle")
            B.ensure_extracted(self.s["work"], "Common", ["Dat/SceneTitle/"])
            B.ensure_extracted(self.s["work"], "Logic", ["Dat/FixedData/StageData.dat"])
            self.run("scene_title_md.py", "render", st_orig, os.path.join(tree, "Dat", "SceneTitle"),
                     os.path.join(self.s.worksheets, *STAGE_DATA.split("/")), label="заставки названий этапов")
        if not os.path.isdir(tree):
            self.log("нечего собирать")
            return
        template = self._template(a)
        new_psarc = os.path.join(root, a + ".psarc")
        self.run("psarc_patch.py", template, tree, new_psarc)
        out_sdat = os.path.join(root, a + ".psarc.sdat")
        pristine = self._w("pristine", "USRDIR", "PSARC", a + ".psarc.sdat")
        self.log("шифрование %s (большие архивы — несколько минут)..." % a)
        self.run("sdat.py", "encrypt", pristine, new_psarc, out_sdat)
        if not install:
            self.log("собрано: %s" % out_sdat)
            return
        if rpcs3_running():
            raise BuildError("RPCS3 запущен — установка прервана, собранный файл: %s" % out_sdat)
        bdir = self._w("editor_backups")
        os.makedirs(bdir, exist_ok=True)
        self.log("резервная копия установленного %s..." % a)
        shutil.copy2(self.disc_sdat(a), os.path.join(bdir, a + ".psarc.sdat"))
        self.log("установка %s в игру..." % a)
        D.copy_both(out_sdat, self.disc_sdat(a), self.hdd_sdat(a))
        self._quiet(D.stamp_icon, self.s["rpcs3"])
        # the new archive is now the installed one: keep it as the next template
        cache = os.path.join(self._w("editor_cache"), a + ".psarc")
        os.replace(new_psarc, cache)
        st = os.stat(self.disc_sdat(a))
        json.dump({"size": st.st_size, "mtime": int(st.st_mtime)}, open(cache + ".meta.json", "w"))
        os.remove(out_sdat)
        self.log("установлен %s" % a)

    # rollback ------------------------------------------------------------------------
    def backups(self):
        bdir = self._w("editor_backups")
        out = []
        for a in ARCHIVES:
            p = os.path.join(bdir, a + ".psarc.sdat")
            if os.path.exists(p):
                out.append((a, p))
        p = os.path.join(bdir, "EBOOT.BIN")
        if os.path.exists(p):
            out.append(("EBOOT", p))
        return out

    def rollback(self, archives):
        if rpcs3_running():
            raise BuildError("RPCS3 запущен — закройте его")
        if self.s.tools not in sys.path:
            sys.path.insert(0, self.s.tools)
        import deploy as D
        st = self.state() or {"sheets": {}, "history": []}
        last = {}
        for h in st.get("history", []):
            for a in h.get("archives", []):
                last[a] = h.get("sheets", [])
        for a, p in self.backups():
            if a not in archives:
                continue
            if a == "EBOOT":
                shutil.copy2(p, os.path.join(self.s["game_usrdir"], "EBOOT.BIN"))
            else:
                D.copy_both(p, self.disc_sdat(a), self.hdd_sdat(a))
                self._quiet(D.stamp_icon, self.s["rpcs3"])
            # those sheets are no longer installed in their current form
            for rel in last.get(a, []):
                if (rel == "EBOOT.elf.json") == (a == "EBOOT") and (a == "EBOOT" or rel.startswith(a + "/")):
                    st["sheets"].pop(rel, None)
            self.log("возвращена прошлая версия %s" % a)
        self.save_state(st)
