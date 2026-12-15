"""Line widths, limits and problems of a Russian line, with the repo's font rules."""
import re


class Measure:
    def __init__(self, lines, widths, max_lines, max_w, problems, warnings):
        self.lines, self.widths = lines, widths
        self.max_lines, self.max_w = max_lines, max_w
        self.problems, self.warnings = problems, warnings


class Checker:
    def __init__(self, project):
        self.project = project
        self.rs = project.rs
        self.fc = self.rs.fc
        self.fontpath = project.settings.font_path
        self._keywords = None

    @property
    def font(self):
        return self.rs.font(self.fontpath)[0]

    def keywords(self):
        """Russian names of the library keywords: valid text of a <keyword> tag."""
        if self._keywords is None:
            self._keywords = set()
            sh = self.project.sheet("Logic/Dat/FixedData/KeyWordData.dat.json")
            if sh:
                for e in sh.strings:
                    if e.get("kind") == "name" and e.get("en"):
                        self._keywords.add(e["en"].replace("\n", ""))
                        if "en_orig" in e:
                            self._keywords.add(e["en_orig"].replace("\n", ""))
        return self._keywords

    def limits(self, sheet, e, jp_lines):
        fc, fmt, path = self.fc, sheet.fmt, sheet.path
        F = self.font
        if fmt in fc.DIALOGUE:
            return 3, {"LDBI": 832, "BMD": 800}[fmt]
        max_lines = fc.line_limit(fmt, path, len(jp_lines), e.get("kind"))
        jw = [F.width(l) for l in jp_lines] or [0]
        max_w = fc.width_limit(fmt, max(jw)) if len(jp_lines) == 1 else max(jw)
        if fmt == "FIXH" and "KeyWordData.dat" in path and e.get("kind") == "text":
            max_w = self.rs.keyword_article_width(path, self.fontpath)
        return max_lines, max_w

    def measure(self, sheet, e, ru):
        fc, fmt = self.fc, sheet.fmt
        jp = sheet.jp(e)
        jl = fc.split_lines(fmt, jp or sheet.en(e))
        body = ru.rstrip("\n") if fmt in ("FIXH", "CSB") else ru
        lines = fc.split_lines(fmt, body) if ru else []
        shown = [l.split("@")[0] for l in lines] if fmt == "MTI" else lines
        widths = [self.font.width(l) for l in shown]
        max_lines, max_w = self.limits(sheet, e, jl)
        problems = self.project.check(sheet, e, ru) if ru else []
        warnings = []
        if ru:
            for tag in re.findall(r"<([^<>=/]+)>", ru):
                if re.fullmatch(r"[A-Z]", tag):
                    continue
                if self.keywords() and tag not in self.keywords():
                    warnings.append("ключевое слово «%s» не найдено в словаре (нужен именительный падеж)" % tag)
            if re.search(r"[぀-ヿ一-鿿]", fc.TAG.sub("", ru)):
                warnings.append("в переводе остались японские знаки")
            if "  " in ru:
                warnings.append("двойной пробел")
        return Measure(lines, widths, max_lines, max_w, problems, warnings)
