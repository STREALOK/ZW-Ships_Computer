import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from unittest import mock

APP = Path(__file__).resolve().parents[1] / "app"
sys.path.insert(0, str(APP))
import pronunciation as pron


class Readings(unittest.TestCase):
    def test_untouched(self):
        line = "Voice A. [sigh] Καλημέρα. Veni! Ἀθήνη"
        self.assertEqual(pron.render(line, ""), line)
        self.assertEqual(pron.render(" [sigh] 42 A87 x2-x9 https://abc.com a@b.dev", "la"),
                         " [sigh] 42 A87 x2-x9 https://abc.com a@b.dev")

    def test_two_latin_traditions(self):
        self.assertEqual(pron.render("Vēnī, vīdī, vīcī.", "la-classical"), "weh-nee, wee-dee, wee-kee.")
        self.assertEqual(pron.render("Veni, vidi, vici.", "la"), "veh-nee, vee-dee, vee-chee.")
        self.assertEqual(pron.render("Cælum", "la"), "cheh-loom")
        self.assertEqual(pron.render("Caesar", "la-classical"), "kye-sahr")
        self.assertNotEqual(pron.render("caeli", "la"), pron.render("caëli", "la"))
        self.assertIn("ch", pron.render("civis", "la"))
        self.assertIn("k", pron.render("civis", "la-classical"))
        self.assertIn("ts", pron.render("natio", "la"))
        self.assertNotIn("ts", pron.render("hostia", "la"))

    def test_modern_greek(self):
        for q in (";", "\u037e"):
            raw = unicodedata.normalize("NFD", "Με ακούς" + q)
            self.assertEqual(pron.render(raw, "el"), "meh ah-koos?")
        self.assertEqual(pron.render("ΓΕΙΑ σου, Pilot 7.", "el"), "yah soo, Pilot 7.")
        self.assertEqual(pron.render("Αύριο. Αυτό.", "el"), "ahv-ree-oh. ahf-toh.")
        self.assertEqual(pron.render("αυλή ευχή μπλε ντο", "el"), "ahv-lee ehf-hee bleh doh")
        self.assertNotEqual(pron.render("αι", "el"), pron.render("αϊ", "el"))
        self.assertEqual(pron.render("Καλημέρα.", "la"), "Καλημέρα.")
        self.assertEqual(pron.render("C; D", "la"), "c; d")

    def test_languages(self):
        self.assertEqual(pron.language(" EL-GR "), "el")
        self.assertEqual(pron.language("la-ecclesiastical"), "la")
        for bad in [True, 42, {}, [], "grc", "en-xx", "latin-test"]:
            with self.assertRaises(ValueError):
                pron.language(bad)

    def test_private_table(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"LOCALAPPDATA":tmp}):
            f = Path(tmp)/"ZW-ShipsComputer"/"pronunciation.json"
            f.parent.mkdir()
            voice = "c:test"
            def read():
                return pron.render("[sigh] Ave Caesar.", "la", voice)
            original = read()
            f.write_text(json.dumps({voice:{"la":{"Ave":"ah-vay","Caesar":"[tag]"}}}),encoding="utf-8-sig")
            self.assertEqual(read(), "[sigh] ah-vay cheh-sahr.")
            self.assertEqual(pron.render("Ave", "la", "c:else"), "ah-veh")
            self.assertEqual(pron.render("Ave", "la-classical", voice), "ah-weh")
            self.assertEqual(pron.render("Ave", "", voice), "Ave")
            f.write_text("{",encoding="utf-8")
            self.assertEqual(read(), original)
            f.write_bytes(b"x"*65537)
            self.assertEqual(read(), original)

    def test_after_expansion(self):
        line = ("[sigh] gratias " * 80).strip()
        for mode in ("la","la-classical"):
            pairs = list(pron.pieces(line,mode,{},240))
            self.assertEqual(" ".join(a for a,b in pairs), line)
            self.assertEqual(" ".join(b for a,b in pairs), pron.render(line,mode))
            self.assertTrue(all(0 < len(b) <= 240 and b.count("[")==b.count("]") for a,b in pairs))
