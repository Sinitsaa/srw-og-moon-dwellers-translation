"""Core checks without a window: python -m unittest discover -s tests (from the editor folder)."""
import copy
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from mdeditor import glossary, project, settings  # noqa: E402


class Separators(unittest.TestCase):
    def test_roundtrip(self):
        for fmt, stored in (("LDBI", "Строка один@строка два"), ("BMD", "Раз/　два"), ("FIXH", "a\nb"),
                            ("MTI", "Вне зоны@No Go")):
            self.assertEqual(project.from_edit(fmt, project.to_edit(fmt, stored)), stored)

    def test_bmd_plain_slash(self):
        self.assertEqual(project.to_edit("BMD", "a/b"), "a\nb")


class Editing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = settings.Settings(os.path.join(HERE, "_tmp_settings.json"))
        cls.P = project.Project(cls.s)

    @classmethod
    def tearDownClass(cls):
        p = os.path.join(HERE, "_tmp_settings.json")
        if os.path.exists(p):
            os.remove(p)

    def test_set_and_clear(self):
        sh = next(s for s in self.P.sheets if s.fmt == "LDBI")
        e = copy.deepcopy(next(x for x in sh.strings if sh.displayed(x)))
        en = sh.en(e)
        sh.set_ru(e, "Проверка")
        self.assertEqual(e["en"], "Проверка")
        self.assertEqual(sh.en(e), en)
        sh.set_ru(e, "")
        self.assertEqual(e["en"], en)
        self.assertNotIn("en_orig", e)

    def test_glossary_longest(self):
        g = glossary.Glossary(self.s["repo"])
        if g.terms:
            t = max(g.terms, key=lambda t: len(t.jp))
            self.assertIn(t, g.find_in("「" + t.jp + "」"))


if __name__ == "__main__":
    unittest.main()
