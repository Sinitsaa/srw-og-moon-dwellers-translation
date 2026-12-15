"""Paths of the project, the work folder, RPCS3 and the game, stored in editor/settings.json."""
import json
import os
import re

EDITOR_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(EDITOR_DIR)
SETTINGS = os.path.join(EDITOR_DIR, "settings.json")
SERIAL = "BLJS10335"

def _default_work():
    p = os.path.join(REPO, "work_path.txt")
    if os.path.exists(p):
        line = open(p, encoding="utf-8").read().strip()
        if line:
            return line
    return os.path.join(os.path.expanduser("~"), "srwmd-work")


DEFAULTS = {
    "repo": REPO,
    "work": _default_work(),
    "rpcs3": "",
    "game_usrdir": "",
    "font": "",
    "show_internal": False,
}


def game_from_rpcs3(rpcs3):
    """The game's PS3_GAME/USRDIR from RPCS3's games.yml, else the dev_hdd0 disc folder."""
    yml = os.path.join(rpcs3, "config", "games.yml")
    if os.path.exists(yml):
        for line in open(yml, encoding="utf-8", errors="replace"):
            m = re.match(r"\s*%s:\s*(.+?)\s*$" % SERIAL, line)
            if m:
                root = m.group(1).strip().strip('"').strip("'")
                cand = os.path.join(root, "PS3_GAME", "USRDIR")
                if os.path.isdir(cand):
                    return os.path.normpath(cand)
    cand = os.path.join(rpcs3, "dev_hdd0", "disc", SERIAL, "PS3_GAME", "USRDIR")
    return cand if os.path.isdir(cand) else ""


class Settings(dict):
    def __init__(self, path=SETTINGS):
        super().__init__(DEFAULTS)
        self.path = path
        if os.path.exists(path):
            try:
                self.update(json.load(open(path, encoding="utf-8")))
            except ValueError:
                pass
        if self["rpcs3"] and not self["game_usrdir"]:
            self["game_usrdir"] = game_from_rpcs3(self["rpcs3"])

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(dict(self), f, ensure_ascii=False, indent=1)

    # derived paths -------------------------------------------------------
    @property
    def worksheets(self):
        return os.path.join(self["repo"], "worksheets")

    @property
    def tools(self):
        return os.path.join(self["repo"], "tools")

    @property
    def font_path(self):
        return self["font"] or os.path.join(self["work"], "ext", "Common", "Dat", "Font", "font.bin")

    @property
    def state_dir(self):
        d = os.path.join(EDITOR_DIR, "state")
        os.makedirs(d, exist_ok=True)
        return d

    @property
    def hdd_psarc(self):
        return os.path.join(self["rpcs3"], "dev_hdd0", "game", SERIAL, "USRDIR", "PSARC")

    def problems(self):
        out = []
        if not os.path.isdir(self.worksheets):
            out.append("нет папки worksheets: %s" % self.worksheets)
        if not os.path.exists(self.font_path):
            out.append("нет шрифта игры: %s" % self.font_path)
        if not self["rpcs3"] or not os.path.isdir(self["rpcs3"]):
            out.append("не указана папка RPCS3 (нужна для установки)")
        if not self["game_usrdir"] or not os.path.isdir(self["game_usrdir"]):
            out.append("не найдена папка игры PS3_GAME/USRDIR (нужна для установки)")
        return out
