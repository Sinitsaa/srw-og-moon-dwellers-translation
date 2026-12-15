"""Story structure: stages from StageData, scene/map files, speakers, battle cast."""
import json
import os
import struct

LANES = {0: "Общий", 1: "Ветка А", 2: "Ветка Б"}
SPECIAL = {96, 97, 199, 200}


class Stage:
    def __init__(self, rec, sid, order, prev, title, subtitle, route_type, route):
        self.rec, self.id, self.order, self.prev = rec, sid, order, prev
        self.title, self.subtitle = title, subtitle
        self.route_type, self.route = route_type, route
        self.prevs, self.nexts = [], []

    @property
    def branch(self):
        return 100 <= self.id < 200

    @property
    def scene(self):
        return "Logic/Dat/logic/talk/ls%03d.bin.json" % self.id

    @property
    def script(self):
        return "Logic/Dat/logic/scr%05d.bin.json" % self.id

    @property
    def label(self):
        if self.branch:
            return self.title or "Ветвление"
        if self.id == 0:
            return "Пролог"
        return "Этап %d" % self.id


class Story:
    def __init__(self, project):
        self.project = project
        self.settings = project.settings
        self.stages = []
        self.special = []
        self.speaker_names = {}          # BMD speaker id -> Russian name
        self.characters = []             # registry rows from progress/story_battle.json
        self.error = ""
        try:
            self._load_stages()
        except Exception as ex:
            self.error = "StageData: %s: %s" % (type(ex).__name__, ex)
        self._load_speakers()

    # stages -------------------------------------------------------------------
    def _text(self, sheet, idx):
        e = sheet.by_id(idx)
        if not e:
            return ""
        t = e.get("en") if sheet.is_ru(e) else (sheet.jp(e) or e.get("en", ""))
        return (t or "").replace("\n", " ")

    def _load_stages(self):
        import fixh
        sheet = self.project.sheet("Logic/Dat/FixedData/StageData.dat.json")
        path = os.path.join(self.settings["work"], "ext", "Logic", "Dat", "FixedData", "StageData.dat")
        f = fixh.load(path)
        for ri, r in enumerate(f.records):
            sid, order, prev = r[0], r[1], r[2]
            title = self._text(sheet, r[3])
            jp_title = sheet.jp(sheet.by_id(r[3]) or {}) if sheet.by_id(r[3]) else ""
            if not jp_title or jp_title in ("ダミー", "－－－", "未使用") or title in ("Пусто", "Dummy"):
                continue
            st = Stage(ri, sid, order, prev, title, self._text(sheet, r[4]), r[7], self._text(sheet, r[6]))
            (self.special if sid in SPECIAL else self.stages).append(st)
        # A branch scenario (100-199) comes after the stages of its order (the
        # first one, order 1, after the prologue) and before the stages that
        # name that order as their previous one.
        plain = [st for st in self.stages if not st.branch]
        by_order = {}
        for st in plain:
            by_order.setdefault(st.order, []).append(st)
        branch_after = {}
        for b in self.stages:
            if b.branch:
                b.after = b.order if b.order > 1 else 0
                branch_after[b.after] = b
                for p in by_order.get(b.after, []):
                    self._link(p, b)
        for st in plain:
            if st.id == 0:
                continue
            if st.prev in branch_after:
                self._link(branch_after[st.prev], st)
                continue
            for p in by_order.get(st.prev, []):
                if p is not st and (self.common(p) or self.common(st) or p.route == st.route):
                    self._link(p, st)

    def common(self, st):
        first = self.stages[0].route if self.stages else ""
        return st.branch or st.route == first

    @staticmethod
    def _link(a, b):
        a.nexts.append(b)
        b.prevs.append(a)

    def column(self, st):
        """Horizontal position on the mission map."""
        return st.after + 0.5 if st.branch else float(st.order)

    def stage_of_file(self, rel):
        for st in self.stages + self.special:
            if rel in (st.scene, st.script):
                return st
        return None

    # speakers -----------------------------------------------------------------
    def _load_speakers(self):
        repo = self.settings["repo"]
        for p in (os.path.join(repo, "editor", "data", "speaker_names.json"),
                  os.path.join(repo, "editor", "state", "speaker_names.json")):
            if os.path.exists(p):
                try:
                    data = json.load(open(p, encoding="utf-8"))
                except ValueError:
                    continue
                if isinstance(data, dict):
                    for key, rows in data.items():
                        if isinstance(rows, list):
                            for r in rows:
                                if isinstance(r, dict) and "id" in r:
                                    self.speaker_names[int(r["id"])] = r.get("ru") or r.get("jp") or key
                        elif isinstance(rows, str) and key.isdigit():
                            self.speaker_names[int(key)] = rows
        reg = os.path.join(repo, "editor", "data", "characters.json")
        if os.path.exists(reg):
            try:
                self.characters = json.load(open(reg, encoding="utf-8")).get("characters", [])
            except ValueError:
                pass

    def speaker_name(self, sid):
        return self.speaker_names.get(sid, "#%d" % sid)

    def characters_of(self, stage):
        key = "ls%03d" % stage.id
        return [c for c in self.characters if c.get("first_story_file") == key]

    # dialogue order of a scene --------------------------------------------------
    def scene_sequence(self, sheet):
        """[(name_id, text_id), ...] in script order for an LDBI scene, or None."""
        rel = sheet.rel
        if not rel.endswith(".bin.json"):
            return None
        binp = os.path.join(self.settings["work"], "ext", *rel[:-5].split("/"))
        if not os.path.exists(binp):
            return None
        try:
            import script
            data = open(binp, "rb").read()
            p = script.ldbi_parse(data)
            size = script.ldbi_record_size(data)
            if not size:
                return []
            names = {e["id"] for e in sheet.strings if e.get("kind") == "name"}
            texts = {e["id"] for e in sheet.strings if e.get("kind") != "name"}
            n3 = struct.unpack_from(">I", data, 0x20)[0]
            seq = []
            for r in range(n3):
                spk, line = struct.unpack_from(">2I", data, p["off3"] + 4 + r * size + 8)
                if 0 < line < p["count"] and line in texts and (spk in names or spk == 0):
                    seq.append((spk if spk in names else 0, line))
            return seq
        except Exception:
            return None
