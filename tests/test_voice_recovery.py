"""The real queue with simulated voices and speakers. No model, microphone or service."""
from pathlib import Path
import queue
import sys
import tempfile
import threading
import unittest
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import ships_computer as ship


class VoiceRecovery(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(ship, "COMPUTER_CFG", str(root / "absent.json")))
        self.enterContext(mock.patch.object(ship, "SAY_AS_FILE", str(root / "absent.json")))
        self.enterContext(mock.patch.dict(ship.ACTIVITY, clear=True))
        self.keep = self.enterContext(mock.patch.object(ship, "clip_keep"))
        c = self.c = ship.Computer.__new__(ship.Computer)
        c.cfg, c.voice, c.recent = {}, "k:test", {}
        c.quiet_now = lambda: False
        c.eng = mock.Mock(voices={"k:test": ("kokoro", "test"), "k:guest": ("kokoro", "guest")}, mode="cpu")
        c.eng.device_for.return_value = ""
        c.eng.gpu_inflight_since = None
        sound = (np.zeros(32, dtype=np.float32), 24000)
        c.eng.synth.return_value = sound
        b = c.box = self.box = ship.Box.__new__(ship.Box)
        b.eng, b.chime, b.cfg, b.cap = c.eng, sound, c.cfg, 300
        b.log_path = str(root / "trace")
        b.player = mock.Mock(skip=threading.Event(), line_gate=threading.Lock())
        b.q = queue.Queue()

    def drain(self):
        jobs = self.box.q
        with mock.patch.object(self.box, "q", wraps=jobs) as feed:
            feed.get.side_effect = [jobs.get_nowait() for _ in range(jobs.qsize())] + [StopIteration]
            with self.assertRaises(StopIteration):
                self.box._worker_loop()
        self.assertEqual(jobs.unfinished_tasks, 0)
        self.assertFalse(self.box.player.line_gate.locked())

    def test_device_failure_releases_full_queue_and_next_turn(self):
        # First turn fills both look-ahead slots. The next put is either another
        # piece or the end marker. No sleeps or dependence on synthesis speed.
        for extra in ("", " Four."):
            with self.subTest(extra=extra):
                ready = threading.Event()
                blocked = []

                class ObservedQueue(queue.Queue):
                    def put(self, item, *args, **kwargs):
                        target = (item is not None and item[2] == 3) if extra else item is None
                        if target and self.full():
                            blocked.append(threading.current_thread())
                            ready.set()
                        super().put(item, *args, **kwargs)

                def fail_first(*args, **kwargs):
                    self.box.player.play.side_effect = None
                    if not ready.wait(3):
                        raise AssertionError("look-ahead never filled")
                    raise OSError("device closed")

                opts, following = {}, {}
                self.box.say("k:test", "One. Two. Three." + extra, opts=opts)
                self.box.say("k:test", "Next turn.", opts=following)
                self.box.player.play.side_effect = fail_first
                with mock.patch.object(ship.queue, "Queue", ObservedQueue):
                    self.drain()
                self.assertTrue(ready.is_set())
                blocked[0].join(timeout=2)
                self.assertFalse(blocked[0].is_alive(), "old producer blocked in put")
                self.assertEqual(ship.ACTIVITY[opts["id"]]["state"], "failed")
                self.assertIn("device closed", ship.ACTIVITY[opts["id"]]["error"])
                self.assertEqual(ship.ACTIVITY[following["id"]]["state"], "spoken")

    def test_skip_keeps_only_complete_sentences(self):
        opts = {}
        self.box.say("k:test", "First. Second. Third.", opts=opts)

        def stop_second(*args, **kwargs):
            if self.box.player.play.call_count == 2:
                self.box.player.skip.set()

        self.box.player.play.side_effect = stop_second
        self.drain()
        self.assertEqual(self.box.player.play.call_count, 2)
        self.assertEqual(len(self.keep.call_args.args[1]), 1)
        self.assertEqual(ship.ACTIVITY[opts["id"]]["state"], "skipped")
        self.assertEqual(ship.rest_of(opts["id"])["text"], "Second. Third.")

    def test_skip_during_chime_creates_no_replay(self):
        opts = {}
        self.box.say("k:test", "After the bell.", chime=True, opts=opts)
        self.box.player.play.side_effect = lambda *args: self.box.player.skip.set()
        self.drain()
        self.keep.assert_not_called()
        self.assertEqual(self.box.player.play.call_count, 1)
        self.assertEqual(ship.rest_of(opts["id"])["text"], "After the bell.")

    def test_guest_requires_opt_in_at_both_ends_of_queue(self):
        for queued, current in ((False, False), (False, True), (True, False), (True, True)):
            for named in (False, True):
                with self.subTest(queued=queued, current=current, named=named):
                    self.c.cfg["optins"] = {"guest_voices": queued}
                    frame = {"play": "Hello."}
                    if named:
                        frame["guest"] = "k:guest"
                    r = self.c.announce("Ready.", style={"frame": frame, "guest_voices": True})
                    self.c.cfg["optins"] = {"guest_voices": current}
                    with mock.patch.object(ship, "guest_pick", return_value="k:guest") as pick:
                        self.drain()
                    roles = [p["role"] for p in ship.ACTIVITY[r["id"]]["pieces"]]
                    self.assertEqual(pick.call_count, int(queued and current))
                    self.assertEqual("guest:k:guest" in roles, queued and current)
                    self.assertEqual(ship.ACTIVITY[r["id"]]["state"], "spoken")


if __name__ == "__main__":
    unittest.main()
