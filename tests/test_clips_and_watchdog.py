"""Regression tests for Speak Box clip replay/archive, config cap, and GPU watchdog."""
import datetime
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import ships_computer as ship


class ClipsAndConfig(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.clips_dir = self.root / "clips-generated"
        self.clips_dir.mkdir()
        self.cfg_path = self.root / "computer.json"
        self.enterContext(mock.patch.object(ship, "CLIPS_DIR", str(self.clips_dir)))
        self.enterContext(mock.patch.object(ship, "COMPUTER_CFG", str(self.cfg_path)))
        self.enterContext(mock.patch.dict(ship.ACTIVITY, clear=True))
        self.enterContext(mock.patch.dict(ship.CLIPS, clear=True))

    def _wav_bytes(self, samples=240, sr=24000):
        buf = io.BytesIO()
        sf.write(buf, np.zeros(samples, dtype=np.float32), sr, format="WAV", subtype="PCM_16")
        return buf.getvalue()

    def test_clip_read_disk_fallback_and_archive_open(self):
        wav = self._wav_bytes()
        ship.ACTIVITY[101] = {"id": 101, "preview": "Hello world"}
        saved = ship.clip_save(101, wav, folder=str(self.clips_dir))
        self.assertIsNotNone(saved)
        ship.ACTIVITY[101]["clip_path"] = saved

        # Evicted from in-memory CLIPS -> still readable from disk via ACTIVITY
        ship.CLIPS.clear()
        self.assertEqual(ship.clip_read(101, folder=str(self.clips_dir)), wav)

        # Archived by clips_trim -> ACTIVITY path updated, clip_read & open_known still work
        moved = ship.clips_trim(cap_gb=0, folder=str(self.clips_dir))
        self.assertEqual(moved, 1)
        archived = ship.ACTIVITY[101]["clip_path"]
        self.assertIn(os.path.join("history", ""), archived + os.sep)
        self.assertTrue(os.path.isfile(archived))
        self.assertEqual(ship.clip_read(101, folder=str(self.clips_dir)), wav)
        code, reply = ship.open_known({"id": 101}, run=False)
        self.assertEqual(code, 200)
        self.assertEqual(os.path.abspath(reply["opened"]), os.path.abspath(archived))

        # Stale pre-archive clip_path in ACTIVITY still resolves to history/<day>/
        ship.ACTIVITY[101]["clip_path"] = saved
        code2, reply2 = ship.open_known({"id": 101}, run=False)
        self.assertEqual(code2, 200)
        self.assertEqual(os.path.abspath(reply2["opened"]), os.path.abspath(archived))

        # Full restart (ACTIVITY empty) -> still resolved via index.jsonl -> history/<day>/
        ship.ACTIVITY.clear()
        self.assertEqual(ship.clip_read(101, folder=str(self.clips_dir)), wav)
        code3, reply3 = ship.open_known({"id": 101}, run=False)
        self.assertEqual(code3, 200)
        self.assertEqual(os.path.abspath(reply3["opened"]), os.path.abspath(archived))

    def test_clip_path_traversal_rejected(self):
        outside = self.root / "outside.wav"
        outside.write_bytes(self._wav_bytes())
        ship.ACTIVITY[202] = {"id": 202, "clip_path": str(outside)}
        with open(self.clips_dir / "index.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": ship.now_iso(), "id": 202, "path": str(outside)}) + "\n")

        self.assertIsNone(ship.clip_disk_path(202, folder=str(self.clips_dir)))
        self.assertIsNone(ship.clip_read(202, folder=str(self.clips_dir)))
        code, _ = ship.open_known({"id": 202}, run=False)
        self.assertEqual(code, 403)

    def test_clips_cap_gb_config_and_zero_value(self):
        good, bad = ship.check_config({"clips_cap_gb": 4.25}, set())
        self.assertEqual(good, {"clips_cap_gb": 4.25})
        self.assertEqual(bad, [])
        self.assertIn("clips_cap_gb", ship.CONFIG_KEYS)
        self.assertEqual(ship.DEFAULTS["clips_cap_gb"], 2.0)

        for invalid in (-0.5, True, False, 1001, "nope", float("nan"), float("inf")):
            with self.subTest(invalid=invalid):
                g, b = ship.check_config({"clips_cap_gb": invalid}, set())
                self.assertEqual(g, {})
                self.assertEqual(b, ["clips_cap_gb"])

        self.cfg_path.write_text(json.dumps({"clips_cap_gb": 0}), encoding="utf-8")
        self.assertEqual(ship.clips_cap_gb(), 0.0)

    def test_said_today_skips_corrupt_jsonl_line(self):
        today = datetime.date.today().isoformat()
        idx = self.clips_dir / "index.jsonl"
        idx.write_text(
            json.dumps({"ts": f"{today}T10:00:00+01:00", "id": 1, "preview": "Shields are up."}) + "\n"
            + f'{{"ts": "{today}T10:01:00+01:00", "broken": ' + "\n"
            + json.dumps({"ts": f"{today}T10:02:00+01:00", "id": 2, "preview": "Shields are up."}) + "\n",
            encoding="utf-8",
        )
        self.assertEqual(ship.said_today("Shields are up."), 2)

    def test_clip_keep_resamples_mismatched_rates(self):
        p1 = (np.ones(2400, dtype=np.float32) * 0.2, 24000)   # 0.1 s at 24 kHz
        p2 = (np.ones(1600, dtype=np.float32) * 0.2, 16000)   # 0.1 s at 16 kHz
        with mock.patch.object(ship, "clip_save", return_value=None):
            ship.clip_keep(303, [p1, p2])
        data, sr = sf.read(io.BytesIO(ship.CLIPS[303]))
        self.assertEqual(sr, 24000)
        self.assertEqual(len(data), 4800)   # both 0.1 s pieces preserved


class GpuWatchdog(unittest.TestCase):
    def test_missing_reading_when_not_hung_never_trips(self):
        st = {"mode": "gpu"}
        for t in (100.0, 101.0, 103.5, 107.0, 112.0):
            st = ship.voice_device(st, t, None, active=True, hung=False, need_mb=1000)
        self.assertEqual(st["mode"], "gpu")
        self.assertIsNone(st.get("full_since"))
        self.assertIsNone(st.get("no_read_since"))

    def test_transient_missing_readings_while_hung_do_not_false_trip(self):
        st = {"mode": "gpu"}
        st = ship.voice_device(st, 100.0, None, active=True, hung=True, need_mb=1000)
        self.assertEqual(st["mode"], "gpu")
        self.assertIsNone(st.get("full_since"))
        # Second hiccup after 3.5 s still does not trip (was an instant false-trip before)
        st = ship.voice_device(st, 103.5, None, active=True, hung=True, need_mb=1000)
        self.assertEqual(st["mode"], "gpu")
        self.assertEqual(st["no_read_count"], 2)
        # Healthy reading resets the missing-reading counter
        st = ship.voice_device(st, 104.0, 4000, active=True, hung=True, need_mb=1000)
        self.assertEqual(st["mode"], "gpu")
        self.assertIsNone(st.get("no_read_since"))
        self.assertEqual(st.get("no_read_count"), 0)

    def test_sustained_missing_readings_while_hung_trips_after_6s(self):
        st = {"mode": "gpu"}
        st = ship.voice_device(st, 100.0, None, active=True, hung=True, need_mb=1000)
        st = ship.voice_device(st, 103.0, None, active=True, hung=True, need_mb=1000)
        self.assertEqual(st["mode"], "gpu")
        st = ship.voice_device(st, 106.1, None, active=True, hung=True, need_mb=1000)
        self.assertEqual(st["mode"], "cpu")
        self.assertIn("no reading", st["reason"])

    def test_genuine_low_vram_still_trips_after_3s(self):
        st = {"mode": "gpu"}
        for t in (100.0, 101.0, 102.9):
            st = ship.voice_device(st, t, 300, active=True, hung=True, need_mb=1000)
            self.assertEqual(st["mode"], "gpu")
        st = ship.voice_device(st, 103.0, 300, active=True, hung=True, need_mb=1000)
        self.assertEqual(st["mode"], "cpu")
        self.assertIn("300 MB free", st["reason"])

    def test_wake_retries_once_on_transient_none_reading(self):
        e = ship.Engines.__new__(ship.Engines)
        e.voices = {"c:nicole": ("cbox", "nicole")}
        e.mode, e.parked, e.lock = "gpu", True, threading.Lock()
        e.gpu_inflight_since, e.conds = None, {"nicole": None}
        e.cbox = mock.Mock(sr=24000)
        e.cbox.generate.return_value = mock.Mock(
            squeeze=lambda: mock.Mock(detach=lambda: mock.Mock(cpu=lambda: mock.Mock(numpy=lambda: np.zeros(16, np.float32))))
        )
        e.wake = mock.Mock(side_effect=lambda: setattr(e, "parked", False))
        e.go_cpu = mock.Mock()
        e.synth_cpu = mock.Mock()

        with mock.patch.object(ship, "gpu_now", side_effect=[{"error": "timeout"}, {"vram_free_mb": 4200}]):
            wav, sr = e.synth("c:nicole", "Hello.")
        self.assertEqual(sr, 24000)
        self.assertEqual(len(wav), 16)
        e.wake.assert_called_once()
        e.go_cpu.assert_not_called()


if __name__ == "__main__":
    unittest.main()
