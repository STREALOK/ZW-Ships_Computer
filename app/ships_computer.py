"""ships_computer.py - ZW Ship's Computer: a local voice that speaks your notices, chats with you, and reads Elite
Observatory's notifications aloud.

Everything runs on this PC and listens on 127.0.0.1 only.
  GET  /            the page: say a line, or chat with the computer      GET /health   engines and queue
  GET  /voices      the voice ids
  POST /announce    {"text": "...", "priority": "normal" or "high", "voice": optional}   a chime, then the voice
  POST /say         {"text": "...", "voice": optional}                                    no chime
  POST /chat        {"message": "..."}                       the brain answers, the voice speaks the answer
  POST /skip        stops the line being spoken
  POST /quit        stops the ship's computer and the brain it started
Guards: a Host other than 127.0.0.1 or localhost is refused, a request sent by another web site (its Origin) is
refused, and a POST must be application/json. The logs keep timings, voice ids and lengths, never the text.
Voices: c:<name> is Chatterbox Turbo acting the reference clip voices\\<name>-ref.wav (needs an NVIDIA GPU; tags such
as [laugh], [chuckle], [sigh] or [whispering] in the text are acted; every clip carries Resemble AI's Perth
watermark). k:<name> is one of Kokoro's stock voices (CPU), e.g. k:af_nicole. Without a GPU the configured voice falls
back to the fallback voice (k:af_nicole), and tags are dropped from the text.
Config: config\\computer.json (the captain's name, the voice, quiet hours, cooldown, the persona, the brain);
config\\install.json is written by the installer (gpu or cpu, which brain).
Options: --port 8765 | --exit-with PID (stop when that process ends; the Observatory plugin passes its own) |
         --cpu (Kokoro only) | --selftest (the text and time rules, no audio, no models)
Made by Rook and Claudia, 2026.
"""
import argparse, collections, ctypes, datetime, glob, hashlib, http.server, itertools, json, os, queue, random, re, subprocess, sys, threading, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.update(HF_HUB_DISABLE_TELEMETRY="1", HF_HUB_OFFLINE="1", DO_NOT_TRACK="1")
MODELS = os.path.join(ROOT, "models")
KMODEL = os.path.join(MODELS, "kokoro", "kokoro-v1.0.onnx")
KVOICES = os.path.join(MODELS, "kokoro", "voices-v1.0.bin")
CMODEL = os.path.join(MODELS, "chatterbox-turbo")
VOICES = os.path.join(ROOT, "voices")
CFG = os.path.join(ROOT, "config", "computer.json")
INSTALL = os.path.join(ROOT, "config", "install.json")
LOGS = os.path.join(ROOT, "logs")
HOME = os.path.join(os.environ.get("LOCALAPPDATA", ROOT), "ZW-ShipsComputer")
TAG_RE = re.compile(r"\[[a-z ]{2,20}\]", re.I)
URL_RE = re.compile(r"(https?://\S+|www\.\S+)", re.I)
QUIT_HOOKS = []
LINE_IDS = itertools.count(1)            # every queued line gets an id, so the Observatory plugin can follow it to «spoken»
SPOKEN = collections.deque(maxlen=30)    # the last lines' ends: id, ts, voice, chars, done_ms, skipped, error
CACHE_DIR = os.path.join(ROOT, "cache")  # every acted sentence saved; a repeat plays the file
CACHE_CAP_MB = 500
STALE_S = 300                            # a notice that waited longer than this is dropped, not played late
STATS = {"recent": collections.deque(maxlen=12), "gpu": {}, "ram": {}, "verdict": "starting", "plain": "Nicole is starting.",
         "minimum": "", "best_s": None, "best_free_mb": None, "warned_at": 0.0, "errors": collections.deque(maxlen=20),
         "cache_hits": 0, "cache_saves": 0, "dropped": 0, "started": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
DEFAULTS = {
    "captain": "Commander",
    "voice": "c:nicole",
    "fallback_voice": "k:af_nicole",
    "cooldown_s": 120,
    "quiet": None,
    "quiet_mode": "hold",
    "morning_brief": "08:00",
    "greet_on_start": True,
    "alarm_sound": "warm",
    "cap": 300,
    "persona": ("You are Nicole, the ship's computer: warm, witty, a little cheeky and playful, and fond of {captain}. "
                "You speak out loud, so answer in one to three short sentences of plain speech, with no lists, no emoji "
                "and no markdown. You may use a laugh or a chuckle written as [laugh] or [chuckle] now and then. "
                "Call the user {captain} or captain."),
    "greetings": ["Ship's computer online. Good to see you, {captain}.",
                  "[chuckle] Back again, {captain}? Systems up and listening.",
                  "{captain}. [happy] All systems are running."],
    "brain": {"mode": "local", "url": "http://127.0.0.1:8081/v1/chat/completions", "model": "local",
              "github_url": "https://models.github.ai/inference/chat/completions", "github_model": "openai/gpt-4.1-mini",
              "max_tokens": 160, "temperature": 0.9},
}


# ---------- config ----------
def load_cfg():
    cfg = json.loads(json.dumps(DEFAULTS))
    for path in (CFG, INSTALL):
        try:
            data = json.load(open(path, encoding="utf-8-sig"))
        except (FileNotFoundError, ValueError):
            continue
        for k, v in data.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            elif not k.startswith("_"):
                cfg[k] = v
    return cfg


# ---------- text rules (pure, selftested) ----------
def clean(text, cap=300):
    t = URL_RE.sub("link", str(text))
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) > cap:
        cut = t[:cap]
        t = (cut.rsplit(" ", 1)[0] if " " in cut else cut).rstrip(",;:") + "."
    return t


def sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def casual_chunks(text, limit=220):
    """casual pace: sentences joined into chunks of up to `limit` characters, so a chat line is made in one or two goes
    with short pauses; announcements keep one sentence per go, with a beat between them"""
    out = []
    for s in sentences(text):
        if out and len(out[-1]) + 1 + len(s) <= limit:
            out[-1] += " " + s
        else:
            out.append(s)
    return out


MOODS = {"happy", "surprised", "dramatic", "angry", "fear", "sarcastic", "narration", "crying", "laugh", "chuckle", "sigh",
         "gasp", "advertisement", "whispering"}


def style_text(text, mood="", intensity=0):
    """mood and intensity by Chatterbox Turbo's own tags (Turbo ignores its exaggeration dial): 0 none; 1 the tag once at
    the start; 2 the tag before every sentence; 3 that, and every full stop becomes an exclamation mark"""
    mood = str(mood or "").strip().lower().strip("[]")
    try:
        intensity = max(0, min(3, int(intensity or 0)))
    except (TypeError, ValueError):
        intensity = 0
    if mood not in MOODS or intensity == 0:
        return text
    tag = "[" + mood + "] "
    if intensity == 1:
        return tag + text
    out = []
    for s in sentences(text):
        if intensity >= 3 and s.endswith(".") and not s.endswith(".."):
            s = s[:-1] + "!"
        out.append(tag + s)
    return " ".join(out)


def style_opts(body):
    """the per-line options from a request body, clamped: pause_ms 0..3000, temperature 0.3..1.2 (intensity 3 adds 0.15)"""
    o = {}
    try:
        o["pause_ms"] = max(0, min(3000, int(body.get("pause_ms") or 0)))
    except (TypeError, ValueError):
        o["pause_ms"] = 0
    try:
        t = float(body.get("temperature") or 0)
        o["temperature"] = max(0.3, min(1.2, t)) if t else None
    except (TypeError, ValueError):
        o["temperature"] = None
    try:
        if int(body.get("intensity") or 0) >= 3:
            o["temperature"] = round(min(1.2, (o["temperature"] or 0.8) + 0.15), 2)
    except (TypeError, ValueError):
        pass
    al = body.get("alarm")
    o["alarm"] = al if al in ALARMS else ("default" if al else "")
    return o


def untag(text):
    return re.sub(r"\s+", " ", TAG_RE.sub(" ", text)).strip()


def in_window(now_hm, pair):
    """True when HH:MM now_hm lies inside the [start, end) pair; a pair may wrap past midnight."""
    if not pair or len(pair) != 2:
        return False
    a, b = pair
    return (a <= now_hm < b) if a <= b else (now_hm >= a or now_hm < b)


def selftest():
    ok = True
    ok &= clean("see https://x.y/z now") == "see link now"
    ok &= clean("a " * 200, cap=20).endswith(".") and len(clean("a " * 200, cap=20)) <= 21
    ok &= sentences("Hi! How are you? Fine.") == ["Hi!", "How are you?", "Fine."]
    ok &= untag("[sigh] Fine. [chuckle] There.") == "Fine. There."
    ok &= casual_chunks("Hi! How are you? Fine.") == ["Hi! How are you? Fine."]
    ok &= diag_state({"busy_pct": 100, "vram_used_mb": 7516, "vram_total_mb": 8192, "vram_free_mb": 676}, {}, 9.0, 20, 8, True)["verdict"] == "slow"
    ok &= diag_state({"busy_pct": 30, "vram_free_mb": 3000}, {}, 1.3, 0, 0, True)["verdict"] == "ready"
    ok &= diag_state({}, {}, 12.0, 0, 1, True)["verdict"] == "stuck" and diag_state({}, {}, None, 0, 0, False)["verdict"] == "plain"
    ok &= casual_chunks("a" * 150 + ". " + "b" * 100 + ".") == ["a" * 150 + ".", "b" * 100 + "."]
    ok &= style_text("Found one. Big one.", "surprised", 1) == "[surprised] Found one. Big one."
    ok &= style_text("Found one. Big one.", "surprised", 2) == "[surprised] Found one. [surprised] Big one."
    ok &= style_text("Found one. Big one.", "surprised", 3) == "[surprised] Found one! [surprised] Big one!"
    ok &= style_text("Found one.", "nonsense", 3) == "Found one." and style_text("Found one.", "happy", 0) == "Found one."
    ok &= style_opts({"pause_ms": 99999, "temperature": 5})["pause_ms"] == 3000 and style_opts({"temperature": 5})["temperature"] == 1.2
    ok &= style_opts({"intensity": 3})["temperature"] == 0.95 and style_opts({"alarm": True})["alarm"] == "default" and not style_opts({})["alarm"]
    ok &= style_opts({"alarm": "pulse"})["alarm"] == "pulse" and all(len(make_alarm(k)[0]) > 24000 for k in ALARMS) and style_opts({})["temperature"] is None
    ok &= in_window("23:30", ["23:00", "08:00"]) and in_window("07:59", ["23:00", "08:00"])
    ok &= not in_window("08:00", ["23:00", "08:00"]) and not in_window("12:00", ["23:00", "08:00"])
    ok &= in_window("13:00", ["12:00", "14:00"]) and not in_window("14:00", ["12:00", "14:00"]) and not in_window("13:00", None)
    c = load_cfg()
    ok &= c["brain"]["max_tokens"] == 160 and "{captain}" in c["persona"]
    print("selftest:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


# ---------- the GitHub token (stored by SET-GITHUB-TOKEN.bat with Windows DPAPI: only this user on this PC opens it) ----------
def dpapi_decrypt(blob):
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(blob, len(blob))
    inp, out = BLOB(len(blob), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), BLOB()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(inp), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("Windows could not open the stored token")
    data = ctypes.string_at(out.pbData, out.cbData)
    ctypes.windll.kernel32.LocalFree(out.pbData)
    return data


def github_token():
    tok = os.environ.get("GITHUB_MODELS_TOKEN", "").strip()
    if tok:
        return tok
    try:
        hexblob = open(os.path.join(HOME, "github-token.dpapi"), encoding="ascii").read().strip()
        return dpapi_decrypt(bytes.fromhex(hexblob)).decode("utf-16-le").strip()
    except (FileNotFoundError, ValueError, OSError):
        return ""


# ---------- how she's doing: monitors, a plain verdict, the minimum, the line cache, a report ----------
def gpu_now():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=3, creationflags=0x08000000).stdout.strip().splitlines()[0]
        name, util, used, total = [x.strip() for x in out.split(",")]
        return {"name": name, "busy_pct": int(util), "vram_used_mb": int(used), "vram_total_mb": int(total), "vram_free_mb": int(total) - int(used)}
    except Exception as e:
        return {"error": "no NVIDIA reading: " + repr(e)[:80]}


def ram_now():
    try:
        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MS(); m.dwLength = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        gb = lambda b: round(b / 2 ** 30, 1)
        return {"ram_used_pct": int(m.dwMemoryLoad), "ram_free_gb": gb(m.ullAvailPhys), "ram_total_gb": gb(m.ullTotalPhys),
                "commit_free_gb": gb(m.ullAvailPageFile), "commit_total_gb": gb(m.ullTotalPageFile)}
    except Exception as e:
        return {"error": repr(e)[:80]}


def recent_speed():
    r = sorted(list(STATS["recent"])[-5:])
    return r[len(r) // 2] if r else None


def diag_state(gpu, ram, speed, oldest_wait, queued, acted):
    """the verdict in plain words (pure; selftested): ready, slow or stuck, why, and what to do"""
    why = []
    if gpu.get("vram_free_mb") is not None and gpu["vram_free_mb"] < 700:
        why.append(f"the graphics card's memory is nearly full ({gpu['vram_used_mb']:,} of {gpu['vram_total_mb']:,} MB used)")
    if gpu.get("busy_pct", 0) >= 95:
        why.append(f"the graphics card is {gpu['busy_pct']}% busy")
    if ram.get("ram_used_pct", 0) >= 92:
        why.append(f"the PC's memory is {ram['ram_used_pct']}% used")
    if ram.get("commit_free_gb", 99) < 2:
        why.append("Windows' memory and pagefile are almost used up")
    because = (" because " + " and ".join(why)) if why else ""
    if not acted:
        return {"verdict": "plain", "plain": "Nicole is using her plain voice: her acted voice needs an NVIDIA graphics card she can use."}
    if (speed is not None and speed > 10) or oldest_wait > 60:
        return {"verdict": "stuck", "plain": f"Nicole is stuck{because}: {queued} line(s) waiting, the oldest for {oldest_wait:.0f} s. "
                "Close a game or some browser tabs to free the graphics card, and she'll catch up."}
    if (speed is not None and speed > 4) or why:
        s = f" ({speed:.0f} s per sentence)" if speed else ""
        return {"verdict": "slow", "plain": f"Nicole is slow{s}{because}. Close or lower a game, or some browser tabs, for her full speed."}
    s = f" about {speed:.1f} s per sentence" if speed else " waiting for her first line"
    return {"verdict": "ready", "plain": f"Nicole is ready:{s}."}


def cached_synth(eng, voice, text, whisper=False, temperature=None):
    """acted lines are saved by voice, variety, whisper and text; a repeat plays the saved file at once"""
    if eng.voices.get(voice, ("", None))[0] != "cbox":
        return eng.synth(voice, text, whisper, temperature)
    p = os.path.join(CACHE_DIR, hashlib.sha1(f"{voice}|{temperature or ''}|{whisper}|{text}".encode("utf-8")).hexdigest() + ".wav")
    try:
        if os.path.exists(p):
            import soundfile as sf
            a, sr = sf.read(p, dtype="float32")
            os.utime(p, None); STATS["cache_hits"] += 1
            return a, sr
    except Exception:
        pass
    a, sr = eng.synth(voice, text, whisper, temperature)
    try:
        import soundfile as sf
        os.makedirs(CACHE_DIR, exist_ok=True)
        tmp = p + ".part.wav"
        sf.write(tmp, a, sr, subtype="FLOAT"); os.replace(tmp, p)
        STATS["cache_saves"] += 1
        if STATS["cache_saves"] % 50 == 1:
            files = sorted(glob.glob(os.path.join(CACHE_DIR, "*.wav")), key=os.path.getmtime)
            total = sum(os.path.getsize(f) for f in files)
            while files and total > CACHE_CAP_MB * 2 ** 20:
                f = files.pop(0); total -= os.path.getsize(f); os.remove(f)
    except Exception:
        pass
    return a, sr


def report_text(computer):
    """one block to copy and send back: numbers and timings, never what was said"""
    import platform
    from importlib import metadata
    def ver(p):
        try:
            return metadata.version(p)
        except Exception:
            return "-"
    q = list(computer.box.q.queue)
    files = glob.glob(os.path.join(CACHE_DIR, "*.wav"))
    lines = ["ZW Ship's Computer diagnostic report (copy all of it and send it back)",
             "time: " + datetime.datetime.now().astimezone().isoformat(timespec="seconds") + " | started: " + STATS["started"],
             "verdict: " + STATS["verdict"] + " | " + STATS["plain"], "minimum: " + (STATS["minimum"] or "-"),
             "graphics card: " + json.dumps(STATS["gpu"]), "memory: " + json.dumps(STATS["ram"]),
             f"speed: recent s/sentence {[round(x, 1) for x in STATS['recent']]} | best {STATS['best_s']} s at {STATS['best_free_mb']} MB free",
             f"queue: {len(q)} | dropped as too late {STATS['dropped']}",
             f"cache: {len(files)} files, {round(sum(os.path.getsize(f) for f in files) / 2 ** 20, 1)} MB, hits {STATS['cache_hits']}, saves {STATS['cache_saves']}",
             "voices: " + str(len(computer.eng.voices)) + " | engines: " + json.dumps(computer.eng.info),
             "config: " + json.dumps({k: computer.cfg.get(k) for k in ("mode", "brain_gpu", "voice", "quiet", "quiet_mode", "alarm_sound")}) + " | brain: " + str(computer.cfg["brain"].get("mode")),
             f"versions: python {platform.python_version()} | {platform.platform()} | torch {ver('torch')} | chatterbox-tts {ver('chatterbox-tts')} | kokoro-onnx {ver('kokoro-onnx')} | onnxruntime {ver('onnxruntime')}",
             "last lines (id, time, voice, chars, done ms, error):"]
    lines += [f"  {e.get('id')} {str(e.get('ts'))[11:19]} {e.get('voice')} {e.get('chars')} {e.get('done_ms')} {e.get('error') or ''}" for e in list(SPOKEN)[-20:]]
    lines += ["errors:"] + ["  " + e for e in STATS["errors"]] + ["(end of report)"]
    return "\n".join(lines)


# ---------- engines ----------
class Engines:
    def __init__(self, cpu=False):
        self.voices, self.info, self.kokoro, self.cbox, self.conds = {}, {}, None, None, {}
        self.lock = threading.Lock()
        if not cpu:
            try:
                import numpy as np
                import torch
                if not torch.cuda.is_available():
                    raise RuntimeError("no CUDA GPU")
                from chatterbox.tts_turbo import ChatterboxTurboTTS
                t0 = time.perf_counter()
                self.cbox = ChatterboxTurboTTS.from_local(CMODEL, device="cuda")
                _norm = self.cbox.norm_loudness   # numpy 2 returns float64 here; back to float32, loudness kept
                self.cbox.norm_loudness = lambda wav, sr, target_lufs=-27: np.asarray(_norm(wav, sr, target_lufs), dtype=np.float32)
                for ref in sorted(glob.glob(os.path.join(VOICES, "*-ref.wav"))):
                    vid = os.path.basename(ref)[:-len("-ref.wav")]
                    self.cbox.prepare_conditionals(ref)
                    self.conds[vid] = self.cbox.conds
                    self.voices["c:" + vid] = ("cbox", vid)
                self.info["chatterbox_load_s"] = round(time.perf_counter() - t0, 1)
            except Exception as e:
                self.cbox = None
                self.info["chatterbox_skipped"] = repr(e)[:160]
        try:
            from kokoro_onnx import Kokoro
            t0 = time.perf_counter()
            self.kokoro = Kokoro(KMODEL, KVOICES)
            for v in self.kokoro.get_voices():
                self.voices["k:" + v] = ("kokoro", v)
            self.info["kokoro_load_s"] = round(time.perf_counter() - t0, 1)
        except Exception as e:
            self.info["kokoro_error"] = repr(e)[:160]
        for v in ("c:nicole", "k:af_nicole"):
            if v in self.voices:
                self.synth(v, "Ready.")   # the first line is slow; pay for it here

    def pick(self, wanted, fallback):
        for v in (wanted, fallback, "k:af_nicole", "k:af_heart"):
            if v and v in self.voices:
                return v
        return next(iter(self.voices), None)

    def synth(self, voice, text, whisper=False, temperature=None):
        import numpy as np
        kind, h = self.voices[voice]
        with self.lock:
            if kind == "cbox":
                self.cbox.conds = self.conds[h]
                line = ("[whispering] " if whisper else "") + text
                wav = self.cbox.generate(line, temperature=temperature) if temperature else self.cbox.generate(line)
                return np.asarray(wav.squeeze().detach().cpu().numpy(), dtype=np.float32), self.cbox.sr
            t = untag(text)
            if not t:
                return np.zeros(2400, np.float32), 24000
            s, sr = self.kokoro.create(t, voice=h, speed=1.0, lang="en-us")
            s = np.asarray(s, dtype=np.float32)
            return (s * 0.4 if whisper else s), sr


# ---------- audio out ----------
class Player:
    def __init__(self):
        import sounddevice as sd
        self.sd, self.skip = sd, threading.Event()

    def play(self, samples, sr, ceiling=0.707):
        import numpy as np
        peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
        if peak > ceiling:
            samples = samples * (ceiling / peak)   # peaks at -3 dBFS at most
        with self.sd.OutputStream(samplerate=sr, channels=1, dtype="float32") as st:
            step = int(sr * 0.1)
            for i in range(0, len(samples), step):
                if self.skip.is_set():
                    return
                st.write(np.ascontiguousarray(samples[i:i + step]).reshape(-1, 1))


def make_chime(sr=24000):
    """the ship's computer's own two-tone chime, synthesised here"""
    import numpy as np

    def tone(f, d):
        t = np.arange(int(sr * d)) / sr
        env = np.minimum(1.0, np.minimum(t / 0.008, (d - t) / 0.03))
        return (0.22 * np.sin(2 * np.pi * f * t) * env).astype(np.float32)
    gap = lambda d: np.zeros(int(sr * d), np.float32)
    return np.concatenate([tone(880, 0.09), gap(0.03), tone(1320, 0.13), gap(0.12)]), sr

ALARMS = ("warm", "deep", "pulse", "bells")
ALARM_DEFAULT = {"kind": "warm"}   # config\\computer.json alarm_sound sets it


def make_alarm(kind="bells", sr=24000):
    """alarm sounds, all made here, no clip from anywhere. warm (the everyday bell): lower and rounder, a hum below;
    deep: a low ship's bell, three slow strikes; pulse (for the urgent): soft low two-tone pulses; bells: bright
    struck bells"""
    import numpy as np
    tt = lambda d: np.arange(int(sr * d)) / sr
    gap = lambda d: np.zeros(int(sr * d), np.float32)
    norm = lambda s, amp: (amp * s / max(1e-9, float(np.max(np.abs(s))))).astype(np.float32)

    def bell(f, d, parts, attack):
        t = tt(d)
        s = sum(am * np.sin(2 * np.pi * f * m * t) * np.exp(-k * t) for m, am, k in parts)
        return s * np.minimum(1.0, np.minimum(t / attack, (d - t) / 0.04))
    if kind == "warm":
        P = ((0.5, 0.35, 2.0), (1.0, 1.0, 3.0), (2.0, 0.30, 5.0), (3.0, 0.10, 8.0))
        one = [norm(bell(587.3, 0.30, P, 0.006), 0.34), norm(bell(587.3, 0.30, P, 0.006), 0.34), norm(bell(440.0, 0.70, P, 0.006), 0.36)]
        return np.concatenate(one + [gap(0.12)] + one + [gap(0.2)]), sr
    if kind == "deep":
        P = ((0.5, 0.45, 1.2), (1.0, 1.0, 1.8), (2.0, 0.25, 3.5), (2.4, 0.08, 5.0))
        s = norm(bell(330.0, 0.85, P, 0.008), 0.40)
        return np.concatenate([s, s, s, gap(0.2)]), sr
    if kind == "pulse":
        def tone(f, d):
            t = tt(d)
            return (np.sin(2 * np.pi * f * t) + 0.25 * np.sin(4 * np.pi * f * t)) * np.minimum(1.0, np.minimum(t / 0.015, (d - t) / 0.04))
        one = [norm(tone(392.0, 0.22), 0.32), gap(0.06), norm(tone(523.3, 0.30), 0.32), gap(0.16)]
        return np.concatenate(one * 3 + [gap(0.1)]), sr
    P = ((1.0, 1.0, 4.0), (2.76, 0.5, 7.0), (5.40, 0.25, 11.0), (8.93, 0.12, 16.0))
    one = [norm(bell(1046.5, 0.17, P, 0.003), 0.34), norm(bell(1046.5, 0.17, P, 0.003), 0.34), norm(bell(1318.5, 0.42, P, 0.003), 0.34)]
    return np.concatenate(one + [gap(0.10)] + one + [gap(0.18)]), sr


class Box:
    """one line at a time; each sentence is made while the one before it plays"""
    def __init__(self, eng, cap, log_path):
        self.eng, self.cap, self.log_path = eng, cap, log_path
        self.player, self.chime, self.q, self.busy = Player(), make_chime(), queue.Queue(), False
        threading.Thread(target=self.worker, daemon=True).start()

    def say(self, voice, text, chime=False, whisper=False, casual=False, opts=None):
        t = clean(text, self.cap)
        if t and voice:
            opts = opts if opts is not None else {}
            opts["id"] = next(LINE_IDS)
            self.q.put((voice, t, chime, whisper, casual, opts, time.perf_counter()))
        return self.q.qsize()

    def worker(self):
        while True:
            voice, text, chime, whisper, casual, opts, t_in = self.q.get()
            waited = time.perf_counter() - t_in
            if opts.get("kind") == "notice" and waited > STALE_S:   # too late to matter: dropped, and said so
                STATS["dropped"] += 1
                SPOKEN.append({"id": opts.get("id"), "ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "voice": voice,
                               "chars": len(text), "done_ms": None, "skipped": True, "error": f"dropped: it waited {waited:.0f} s, too late to matter"})
                self.q.task_done()
                continue
            self.busy = True
            self.player.skip.clear()
            parts, chunks = (casual_chunks(text) if casual else sentences(text)), queue.Queue(maxsize=2)
            rec = {"ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "voice": voice,
                   "chars": len(text), "sentences": len(parts), "whisper": whisper, "synth_ms": [], "id": opts.get("id")}

            def produce():
                try:
                    for s in parts:
                        if self.player.skip.is_set():
                            break
                        t0 = time.perf_counter()
                        a, sr = cached_synth(self.eng, voice, s, whisper, opts.get("temperature"))
                        rec["synth_ms"].append(round((time.perf_counter() - t0) * 1000))
                        chunks.put((a, sr))
                except Exception as e:
                    rec["error"] = repr(e)[:160]
                chunks.put(None)
            threading.Thread(target=produce, daemon=True).start()
            first = True
            try:
                while True:
                    c = chunks.get()
                    if c is None:
                        break
                    if first:
                        if opts.get("alarm"):
                            self.player.play(*make_alarm(opts["alarm"] if opts["alarm"] in ALARMS else ALARM_DEFAULT["kind"]))
                        elif chime:
                            self.player.play(*self.chime)
                        rec["first_audio_ms"] = round((time.perf_counter() - t_in) * 1000)
                        first = False
                    self.player.play(*c)
                    if opts.get("pause_ms"):
                        import numpy as np
                        self.player.play(np.zeros(int(c[1] * opts["pause_ms"] / 1000), np.float32), c[1])   # the extra pause after each sentence
            except Exception as e:   # a failed playback (a device gone, say) is recorded; the next line still gets its turn
                rec["error"] = rec.get("error") or "play: " + repr(e)[:160]
                self.player.skip.set()
            rec["skipped"] = self.player.skip.is_set() and "error" not in rec
            rec["done_ms"] = round((time.perf_counter() - t_in) * 1000)
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")
            print("spoke", json.dumps(rec), flush=True)
            SPOKEN.append({k: rec.get(k) for k in ("id", "ts", "voice", "chars", "done_ms", "skipped", "error")})
            if rec.get("error"):
                STATS["errors"].append(f"{rec['ts'][11:19]} line {rec.get('id')}: {rec['error']}")
            elif voice.startswith("c:") and rec["synth_ms"]:
                per = sum(rec["synth_ms"]) / len(rec["synth_ms"]) / 1000
                STATS["recent"].append(per)
                if STATS["best_s"] is None or per < STATS["best_s"]:
                    STATS["best_s"], STATS["best_free_mb"] = round(per, 2), STATS["gpu"].get("vram_free_mb")
            self.busy = False
            self.q.task_done()


# ---------- the computer ----------
class Computer:
    def __init__(self, eng, cfg, log_path):
        self.eng, self.cfg = eng, cfg
        if cfg.get("alarm_sound") in ALARMS:
            ALARM_DEFAULT["kind"] = cfg["alarm_sound"]
        self.box = Box(eng, int(cfg.get("cap") or 300), log_path)
        self.recent, self.held, self.chat = {}, 0, []
        self.voice = eng.pick(cfg.get("voice"), cfg.get("fallback_voice"))
        threading.Thread(target=self.morning_loop, daemon=True).start()
        threading.Thread(target=self.monitor_loop, daemon=True).start()
        if cfg.get("greet_on_start") and not self.quiet_now():
            self.announce(random.choice(cfg.get("greetings") or DEFAULTS["greetings"]))

    def fmt(self, s):
        return str(s).replace("{captain}", str(self.cfg.get("captain") or "Commander"))

    def quiet_now(self):
        return in_window(datetime.datetime.now().strftime("%H:%M"), self.cfg.get("quiet"))

    def announce(self, text, priority="normal", voice=None, casual=False, style=None):
        style = style or {}
        text = clean(style_text(self.fmt(text), style.get("mood"), style.get("intensity")), int(self.cfg.get("cap") or 300))
        if not text:
            return {"queued": 0, "why": "empty"}
        now, key = time.time(), text.lower()
        if priority != "high" and now - self.recent.get(key, 0) < float(self.cfg.get("cooldown_s") or 0):
            return {"queued": 0, "why": "said that a moment ago"}
        self.recent[key] = now
        whisper = bool(style.get("whisper"))
        if self.quiet_now() and priority != "high":
            if self.cfg.get("quiet_mode") == "hold":
                self.held += 1
                return {"queued": 0, "held": True}
            whisper = True
        v = self.eng.pick(voice, self.voice) if voice else self.voice
        opts = style_opts(style)
        opts["kind"] = "notice"
        return {"queued": self.box.say(v, text, chime=True, whisper=whisper, casual=casual, opts=opts), "id": opts.get("id"), "voice": v, "whisper": whisper}

    def monitor_loop(self):
        """every 5 s: the graphics card, memory and her own speed, said in plain words; when she turns slow or stuck,
        her plain CPU voice says so at once, past the queue (at most once in 10 minutes; never in quiet hours)"""
        last, first = "ready", True
        while True:
            try:
                q = list(self.box.q.queue)
                oldest = max([time.perf_counter() - item[2] for item in q], default=0.0)
                STATS["gpu"], STATS["ram"] = gpu_now(), ram_now()
                st = diag_state(STATS["gpu"], STATS["ram"], recent_speed(), oldest, len(q), any(v.startswith("c:") for v in self.eng.voices))
                STATS.update(st)
                if STATS["best_s"]:
                    STATS["minimum"] = (f"her full voice ran best at {STATS['best_s']} s a sentence, with "
                                        f"{STATS['best_free_mb'] if STATS['best_free_mb'] is not None else '?'} MB of graphics memory free")
                if st["verdict"] in ("slow", "stuck") and last == "ready" and not self.quiet_now() and time.time() - STATS["warned_at"] > 600:
                    STATS["warned_at"] = time.time()
                    threading.Thread(target=self.warn_plain, daemon=True).start()
                if first and self.cfg.get("greet_on_start") and st["verdict"] in ("slow", "stuck", "plain") and not self.quiet_now():
                    self.announce("Starting up. " + st["plain"], "high")   # his ask: context-aware initiation, plain words
                first = False
                last = st["verdict"]
            except Exception as e:
                STATS["errors"].append("monitor: " + repr(e)[:160])
            time.sleep(5)

    def warn_plain(self):
        """her plain Kokoro voice, straight to the speakers, not through the waiting queue"""
        try:
            if self.eng.kokoro is None:
                return
            s, sr = self.eng.kokoro.create("Heads up, captain. The graphics card is too busy, so my full voice is running slow. "
                                               "Close or lower a game, or some browser tabs, and I'll catch up.", voice="af_nicole", speed=1.0, lang="en-us")
            import numpy as np
            Player().play(np.asarray(s, dtype=np.float32), sr)
        except Exception as e:
            STATS["errors"].append("warning: " + repr(e)[:160])

    def morning_loop(self):
        briefed = None
        while True:
            time.sleep(60)
            mb, today = self.cfg.get("morning_brief"), datetime.date.today().isoformat()
            if self.held and mb and briefed != today and not self.quiet_now() and datetime.datetime.now().strftime("%H:%M") >= mb:
                briefed, n, self.held = today, self.held, 0
                self.announce(f"Good morning, {{captain}}. [happy] Quiet hours are over. {n} notice{'s' if n != 1 else ''} came in while you slept.")

    def ask_brain(self, message):
        b = self.cfg["brain"]
        self.chat.append({"role": "user", "content": message})
        del self.chat[:-16]
        msgs = [{"role": "system", "content": self.fmt(self.cfg.get("persona") or DEFAULTS["persona"])}] + self.chat
        if b.get("mode") == "github":
            tok = github_token()
            if not tok:
                self.chat.pop()
                raise RuntimeError("no GitHub token yet: run SET-GITHUB-TOKEN.bat")
            url, model = b["github_url"], b["github_model"]
            headers = {"Content-Type": "application/json", "Accept": "application/vnd.github+json",
                       "Authorization": "Bearer " + tok, "X-GitHub-Api-Version": "2022-11-28"}
        elif b.get("mode") == "local":
            url, model, headers = b["url"], b.get("model") or "local", {"Content-Type": "application/json"}
        else:
            self.chat.pop()
            raise RuntimeError("the brain is off (brain mode none in config\\install.json)")
        body = {"model": model, "messages": msgs, "max_tokens": int(b.get("max_tokens") or 160), "temperature": float(b.get("temperature") or 0.9)}
        try:
            req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
            reply = json.loads(urllib.request.urlopen(req, timeout=60).read())["choices"][0]["message"]["content"].strip()
        except Exception:
            self.chat.pop()
            raise
        self.chat.append({"role": "assistant", "content": reply})
        return reply


# ---------- the page ----------
PAGE = """<!doctype html><meta charset="utf-8"><title>Ship's Computer</title>
<style>body{font:15px system-ui,sans-serif;background:#161615;color:#e8e6df;max-width:760px;margin:24px auto;padding:0 16px}
textarea,input,select,button{font:inherit;color:inherit;background:#1f1f1d;border:1px solid #55534a;border-radius:8px;padding:8px}
textarea{width:100%;box-sizing:border-box;min-height:70px}.row{display:flex;gap:8px;margin:8px 0}button{cursor:pointer}
#log{max-height:320px;overflow:auto;border:1px solid #55534a;border-radius:8px;padding:8px;font-size:13px}h1,h3{font-weight:500}</style>
<h1>Ship's Computer</h1>
<textarea id="t" placeholder="Type a line, Enter to speak it"></textarea>
<div class="row"><select id="v"></select><button id="s">Speak</button><button id="k">Skip</button></div>
<div id="diag" style="margin:10px 0 4px;padding:8px 10px;border:1px solid #55534a;border-radius:8px">checking how Nicole is doing...</div>
<div class="row"><button id="rep">Copy diagnostic report</button></div>
<div id="st">loading voices</div>
<h3>Chat with the computer</h3><div id="log"></div>
<div class="row"><input id="ci" style="flex:1" placeholder="Say something, Enter to send"><button id="cs">Send</button></div>
<script>
const $=id=>document.getElementById(id), st=$('st');
fetch('/voices').then(r=>r.json()).then(j=>{for(const v of j.voices){const o=document.createElement('option');o.value=o.textContent=v;if(v===j.voice)o.selected=true;$('v').appendChild(o)} st.textContent=j.voices.length+' voices'});
async function post(p,b){const r=await fetch(p,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});return [r.ok,await r.json()]}
async function say(){const t=$('t').value.trim(); if(!t)return; const [ok,j]=await post('/say',{voice:$('v').value,text:t}); st.textContent=ok?'speaking':'refused: '+(j.error||'')}
async function diag(){try{const j=await (await fetch('/diag')).json();const c={ready:'#2aff8a',slow:'#ffb84d',stuck:'#ff4d4d',plain:'#4da6ff'}[j.verdict]||'#c2c0b6';
 const d=$('diag');d.textContent='';const b=document.createElement('b');b.style.color=c;b.textContent='\u25cf '+j.verdict+'  ';d.appendChild(b);d.appendChild(document.createTextNode(j.plain||''));
 if(j.minimum){const m=document.createElement('div');m.style.opacity='.75';m.textContent=j.minimum;d.appendChild(m)}}catch(e){$('diag').textContent='\u25cb the speak box is not answering'}}
diag(); setInterval(diag,5000);
$('rep').onclick=async()=>{const t=await (await fetch('/diag/report')).text();
 try{await navigator.clipboard.writeText(t);st.textContent='diagnostic report copied: paste it to whoever helps you'}
 catch(e){const a=document.createElement('textarea');a.value=t;document.body.appendChild(a);a.select();document.execCommand('copy');a.remove();st.textContent='diagnostic report copied'}};
function line(w,t){const d=document.createElement('div');d.style.margin='4px 0';d.textContent=w+': '+t;$('log').appendChild(d);$('log').scrollTop=1e9}
async function chat(){const m=$('ci').value.trim(); if(!m)return; line('You',m); $('ci').value=''; st.textContent='thinking';
 const [ok,j]=await post('/chat',{message:m}); if(ok){line('Computer',j.reply);st.textContent='speaking'} else st.textContent='refused: '+(j.error||'')}
$('s').onclick=say; $('k').onclick=()=>post('/skip',{}); $('cs').onclick=chat;
$('t').addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();say()}});
$('ci').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();chat()}});
</script>"""


def quit_now():
    for hook in QUIT_HOOKS:
        try:
            hook()
        except Exception:
            pass
    os._exit(0)


def exit_with(pid):
    """stop when process pid ends (Windows: wait on its handle)"""
    def wait():
        h = ctypes.windll.kernel32.OpenProcess(0x00100000, False, int(pid))   # SYNCHRONIZE
        if h:
            ctypes.windll.kernel32.WaitForSingleObject(h, 0xFFFFFFFF)
        print("the watched process", pid, "ended; stopping", flush=True)
        quit_now()
    threading.Thread(target=wait, daemon=True).start()


def serve(computer, port):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, code, obj):
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def guard(self):
            host = (self.headers.get("Host") or "").split(":")[0]
            origin = self.headers.get("Origin")
            if host not in ("127.0.0.1", "localhost") or (origin and not re.match(rf"^http://(127\.0\.0\.1|localhost):{port}$", origin)):
                self.reply(403, {"error": "local use only"})
                return False
            return True

        def do_GET(self):
            if not self.guard():
                return
            if self.path == "/":
                data = PAGE.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif self.path == "/voices":
                self.reply(200, {"voices": sorted(computer.eng.voices), "voice": computer.voice})
            elif self.path == "/diag":
                self.reply(200, {k: (list(v) if isinstance(v, collections.deque) else v) for k, v in STATS.items()})
            elif self.path == "/diag/report":
                data = report_text(computer).encode("utf-8")
                self.send_response(200); self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
            elif self.path == "/health":
                self.reply(200, {"queue": computer.box.q.qsize(), "busy": computer.box.busy, "voice": computer.voice, "engines": computer.eng.info,
                                 "quiet_now": computer.quiet_now(), "held": computer.held, "brain": computer.cfg["brain"].get("mode"),
                                 "voices": len(computer.eng.voices), "spoken": list(SPOKEN)[-20:]})
            else:
                self.reply(404, {"error": "not found"})

        def do_POST(self):
            if not self.guard():
                return
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                self.reply(415, {"error": "json only"})
                return
            n = min(int(self.headers.get("Content-Length", "0") or 0), 8192)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                self.reply(400, {"error": "bad json"})
                return
            if self.path == "/announce":
                self.reply(200, computer.announce(str(body.get("text", "")), str(body.get("priority", "normal")), str(body.get("voice") or "") or None,
                                                  body.get("pace") == "casual", body))
            elif self.path == "/say":
                v = computer.eng.pick(str(body.get("voice") or ""), computer.voice)
                self.reply(200, {"queued": computer.box.say(v, str(body.get("text", "")), casual=body.get("pace") != "steady"), "voice": v})
            elif self.path == "/chat":
                msg = str(body.get("message", "")).strip()[:1000]
                if not msg:
                    self.reply(400, {"error": "empty"})
                    return
                try:
                    reply = computer.ask_brain(msg)
                except Exception as e:
                    self.reply(502, {"error": "the brain is not answering: " + repr(e)[:160]})
                    return
                computer.box.say(computer.voice, reply, casual=True)
                self.reply(200, {"reply": reply, "voice": computer.voice})
            elif self.path == "/skip":
                computer.box.player.skip.set()
                self.reply(200, {"skipped": True})
            elif self.path == "/quit":
                self.reply(200, {"stopping": True})
                threading.Timer(0.3, quit_now).start()
            else:
                self.reply(404, {"error": "not found"})

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
    print(f"ship's computer on http://127.0.0.1:{port}/  ({len(computer.eng.voices)} voices, voice {computer.voice})", flush=True)
    srv.serve_forever()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--exit-with", type=int, default=0)
    ap.add_argument("--cpu", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if a.exit_with:
        exit_with(a.exit_with)
    cfg = load_cfg()
    os.makedirs(LOGS, exist_ok=True)
    eng = Engines(cpu=a.cpu or cfg.get("mode") == "cpu")
    print("engines", json.dumps(eng.info), flush=True)
    if not eng.voices:
        print("no voices: the models are missing; run INSTALL.bat", flush=True)
        return 1
    computer = Computer(eng, cfg, os.path.join(LOGS, f"spoken-{datetime.date.today():%Y%m%d}.jsonl"))
    serve(computer, a.port)


if __name__ == "__main__":
    sys.exit(main())
