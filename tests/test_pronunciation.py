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


class Routes(unittest.TestCase):
    def setUp(self):
        import ships_computer as ship
        self.ship = ship
        self.c = c = ship.Computer.__new__(ship.Computer)
        c.eng = ship.Engines.__new__(ship.Engines)
        c.eng.voices = {"k:test": ("kokoro","test"), "c:test": ("cbox","test")}
        c.voice, c.recent, c.cfg = "k:test", {}, {"cooldown_s":120}
        c.quiet_now = lambda: False
        c.box = mock.Mock()
        c.box.say.return_value = 1
        local = mock.patch.dict(os.environ, {"LOCALAPPDATA":""})
        local.start()
        self.addCleanup(local.stop)

    def test_default_and_page(self):
        page = self.ship.page_line
        self.assertNotIn("language", page({"text":"Test"},self.c)[-1])
        v,t,whisper,casual,opts = page({"text":"Γεια","language":"el-GR","voice":"c:test","whisper":"on"}, self.c)
        self.assertEqual((v,t,whisper,opts["language"]),("c:test","Γεια",True,"el"))
        self.assertEqual(self.ship.message_plan(t,casual,v,opts), [("Γεια","yah","el")])

    def test_original_activity_and_resume(self):
        s = self.ship
        original = "Με ακούς; Γεια σου."
        pieces = s.message_plan(original, False, "c:test", {"language":"el"})
        self.assertEqual(pieces,[("Με ακούς;","meh ah-koos?","el"),("Γεια σου.","yah soo.","el")])
        record = {"voice":"c:test","whisper":True,"pieces":[
            {"state":"done","text":"Task."}, {"role":"sound:mini","text":"chime"},
            {"state":"stopped","text":original,"language":"el"}, {"text":"Play."}]}
        with mock.patch.dict(s.ACTIVITY, {-108:record}):
            rest = s.rest_of(-108)
            self.assertEqual(rest["text"],original+" Play.")
            plan = s.message_plan(rest["text"],False,rest["voice"],rest)
            self.assertEqual(plan, pieces+[("Play.","Play.","")])

    def test_cooldown(self):
        for mode in ("", "la", "la-classical"):
            self.assertEqual(self.c.announce("Ave.",style={"language":mode})["queued"],1)
            self.assertEqual(self.c.announce("Ave.",style={"language":mode})["queued"],0)
        self.assertEqual(self.c.box.say.call_count,3)
        self.assertEqual(self.c.box.say.call_args.kwargs["opts"]["language"],"la-classical")
        self.c.cfg["quiet_mode"] = "silent"
        self.c.quiet_now = lambda: True
        self.assertEqual(self.c.announce("Salve",style={"language":"la"})["why"],"quiet hours")

    def test_offline_preview(self):
        result = subprocess.run([sys.executable, str(APP/"say.py"),"Γεια σου.","--lang","el","--preview"],
                                capture_output=True, encoding="utf-8",check=True,
                                env=dict(os.environ,PYTHONIOENCODING="utf-8"))
        self.assertEqual(json.loads(result.stdout),{"text":"Γεια σου.","reading":"yah soo."})

    def test_older_server_cannot_ignore_mode(self):
        import io, say
        with mock.patch.object(sys,"argv",["say.py","Test","--lang","exact","--voice","k:test"]), \
                mock.patch.object(say.urllib.request,"urlopen",return_value=io.BytesIO(b'{"voices":["k:test"]}')) as send:
            self.assertEqual(say.main(),2)
            self.assertEqual(send.call_count,1)
            self.assertTrue(send.call_args.args[0].endswith("/voices"))

    def test_one_real_queue_cycle(self):
        import queue, threading
        import numpy as np
        s = self.ship
        box = s.Box.__new__(s.Box)
        box.cap, box.busy, box._pending, box._line_held = 300,False,False,False
        box.eng = mock.Mock(voices=self.c.eng.voices, mode="cpu")
        box.eng.device_for.return_value = ""
        box.eng.synth.return_value = (np.zeros(32, dtype=np.float32),24000)
        box.player = mock.Mock(skip=threading.Event(), line_gate=threading.Lock())
        box.q = queue.Queue()
        opts = {"language":"la","frame":{"chat":"Desk","play":"Hello."}}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(s,"SAY_AS_FILE",str(Path(tmp)/"absent")):
            self.enterContext(mock.patch.object(s, "CLIPS_DIR", tmp))
            self.enterContext(mock.patch.object(s, "COMPUTER_CFG", str(Path(tmp) / "absent.json")))
            box.log_path = str(Path(tmp)/"trace")
            box.say("k:test","Ave.",whisper=True,opts=opts)
            first = box.q.get()
            box.q.task_done()
            box.q = mock.Mock()
            box.q.get.side_effect = [first,StopIteration]
            with self.assertRaises(StopIteration):
                box._worker_loop()
        calls = [a.args[1] for a in box.eng.synth.call_args_list]
        self.assertEqual(calls,["From Desk.","ah-veh.","Play.","Hello."])
        self.assertTrue(box.eng.synth.call_args_list[1].args[2])
        rec = s.ACTIVITY[opts["id"]]
        self.assertEqual(rec["text"],"Ave.")
        self.assertEqual([p["text"] for p in rec["pieces"] if p.get("language")],["Ave."])

    def test_http_and_cli(self):
        from http.server import ThreadingHTTPServer
        import threading, urllib.request, urllib.error
        import say
        class Server(ThreadingHTTPServer):
            def serve_forever(self):
                pass
        s = self.ship
        started = []
        def make(addr, handler):
            started.append(Server(addr, handler))
            return started[0]
        with mock.patch.object(s,"StrictServer",side_effect=make):
            s.serve(self.c,0)
        http = started[0]
        self.addCleanup(http.server_close)
        worker = threading.Thread(target=ThreadingHTTPServer.serve_forever,args=(http,),daemon=True)
        worker.start()
        self.addCleanup(http.shutdown)
        port = str(http.server_port)
        for route in ("announce","say"):
            req = urllib.request.Request("http://127.0.0.1:"+port+"/"+route,data=b'{"text":"Ave","language":[]}',
                                         headers={"Content-Type":"application/json"})
            with self.assertRaises(urllib.error.HTTPError) as bad:
                urllib.request.urlopen(req,timeout=3)
            self.assertEqual(bad.exception.code,400)
        self.c.box.say.assert_not_called()
        with mock.patch.object(sys,"argv",["say.py","Ave","--language","la","--port",port]):
            self.assertEqual(say.main(),0)
        self.assertEqual(self.c.box.say.call_args.kwargs["opts"]["language"],"la")
        self.assertEqual(self.c.box.say.call_args.args[:2],("k:test","Ave"))

        # Exercise the real Box.say cleaner. A mock would miss a second, shorter limit on resume.
        import queue
        tail = ["Waiting sentence number %d." % n for n in range(125)]
        record = {"voice": "k:test", "whisper": True, "pieces": [
            {"text": "Already heard.", "state": "done"},
            {"text": "Interrupted.", "state": "stopped"},
            *({"text": line, "state": "waiting"} for line in tail)]}
        box = s.Box.__new__(s.Box)
        box.cap, box.q = 300, queue.Queue()
        with mock.patch.dict(s.ACTIVITY, {-99: record}), mock.patch.object(self.c, "box", box):
            request = urllib.request.Request("http://127.0.0.1:"+port+"/say_rest", data=b'{"id":-99}',
                                             headers={"Content-Type":"application/json"})
            with urllib.request.urlopen(request, timeout=3) as response:
                self.assertEqual(json.load(response)["from_piece"], 2)
            v, resumed, _, whispered, _, opts, _ = box.q.get_nowait()
            self.assertEqual((v, whispered, opts["source"]), ("k:test", True, "rest"))
            self.assertEqual(resumed, " ".join(["Interrupted."] + tail))

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"LOCALAPPDATA":tmp}):
            p = Path(tmp)/"ZW-ShipsComputer"/"pronunciation.json"
            p.parent.mkdir()
            p.write_text(json.dumps({"c:test":{"exact":{"Caelum":"cheh loom","Ave lux":"ah-veh looks"}}}),encoding="utf-8")
            def exact(route, line="Caelum", voice="c:test", **extras):
                data = dict(language="exact", text=line, voice=voice, **extras)
                req = urllib.request.Request("http://127.0.0.1:"+port+"/"+route,data=json.dumps(data).encode(),
                                             headers={"Content-Type":"application/json"})
                with urllib.request.urlopen(req,timeout=3) as response:
                    return json.load(response)
            for route in ("say","announce"):
                calls = self.c.box.say.call_count
                for bad in ({"line":"Ave"},{"voice":"c:absent"},{"priority":"high"},{"frame":{"play":"Hi"}},
                            {"line":"unknown","_exact_reading":"bad"},{"line":"[sigh] Caelum"}):
                    with self.assertRaises(urllib.error.HTTPError) as err:
                        exact(route,**bad)
                    self.assertEqual(err.exception.code,400)
                self.assertEqual(self.c.box.say.call_count,calls)
                exact(route, mood="auto", intensity=3)
                opts = self.c.box.say.call_args.kwargs["opts"]
                self.assertEqual(s.message_plan("Caelum",True,"c:test",opts),[("Caelum","cheh loom","exact")])
            self.assertEqual(pron.render("AVE LUX","exact","c:test"),"ah-veh looks")
            with self.assertRaises(ValueError):
                pron.render("Caelum","exact","k:test")
            eng = mock.Mock(voices={"k:test":("kokoro","test")})
            with mock.patch.object(s,"say_as",return_value="wrong"):
                s.cached_synth(eng,"k:test","cheh loom",exact=True)
                eng.synth.assert_called_once_with("k:test","cheh loom",False,None)


if __name__ == "__main__":
    unittest.main()
