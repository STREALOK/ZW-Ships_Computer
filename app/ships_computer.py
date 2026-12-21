"""ships_computer.py - ZW Ship's Computer: a local voice that speaks your notices, chats with you, and reads Elite
Observatory's notifications aloud.

Everything runs on this PC and listens on 127.0.0.1 only.
  GET  /            the page: say a line, or chat with the computer      GET /health   engines and queue
  GET  /voices      the voice ids
  POST /announce    {"text": "...", "priority": "normal" or "high", "voice": optional}   a chime, then the voice
  POST /say         {"text": "...", "voice": optional}                                    no chime
  POST /chat        {"message": "..."}                       the brain answers, the voice speaks the answer
  POST /skip        stops the line being spoken
  POST /request     {"request": "...", "from": "a chat"}   it says it in its own words, under the notice rules
  POST /pause, /resume   hold the ship’s voice at the very point, then carry on      POST /say_rest {"id": n}   the rest of a stopped line
  GET  /clip/<id>.wav    its line again, for the page's ▶ (served from memory)     GET/POST /page   the page's choices (Keep on disk: all)
  GET  /palette, POST /lab, /lab/try   the Sound lab (the voice-play opt-in)
  GET  /budget      its prompt budget: its core, each module's cost and mode, the cap
  GET/POST /guests  the guest voices and their state: new, approved or blocked (the guest-voices opt-in)
A frame on /announce or /request ({"frame": {"chat", "app", "model", "task", "request", "play", "guest"}}) is said before
the message in the ship’s plain voice, then a mini-chime; any play comes after the play marker.
The watchdog: when the graphics card is full (under 450 MB free) for 3 s while the ship’s acted voice has a line on it, it
switches to its full voice on the processor (slower, every sound tag kept) with its CPU sound first, and comes back
after 10 s with room; its page's banner is purple on the card and orange on the processor. A PC without an NVIDIA card
speaks with Kokoro's Nicole, and the banner is orange from the start.
  GET  /diag        how it's doing, in plain words and numbers      GET /diag/report   the same, to copy and send
  GET  /activity    the last 20 lines and where each one is
  GET  /config      its settings    POST /config {"set": {...}}   checked, saved to config\\computer.json, live at once
  POST /control     {"action": "park", "wake", "brain_sleep", "brain_wake", "brain_restart", "cache_clear", "test_line", "test_alarm",
                    "voice_cpu", "voice_gpu" (the ship’s voice to the processor and back) or "test_cpu_sound"}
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
import argparse, collections, ctypes, datetime, glob, hashlib, http.server, itertools, json, os, queue, random, re, shutil, subprocess, sys, threading, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pronunciation as speech
import nicole_core as core   # its brain helpers, the text side: app\\nicole_core.py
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
STATS = {"recent": collections.deque(maxlen=12), "cpu_voice": "asleep", "cpu_load_s": None, "gpu": {}, "ram": {}, "verdict": "starting", "plain": "Z is starting.",
         "minimum": "", "best_s": None, "best_free_mb": None, "warned_at": 0.0, "errors": collections.deque(maxlen=20),
         "cache_hits": 0, "cache_saves": 0, "dropped": 0, "started": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
         "voice_state": "awake", "last_park_s": None, "last_wake_s": None, "parked_at": None,
         "brain_state": "unknown", "last_brain_wake_s": None, "brain_slept_at": None}
ACTIVITY = collections.OrderedDict()     # the last 40 lines and where each one is (the page's Activity list)
ACT_LOCK, CFG_LOCK = threading.Lock(), threading.Lock()
HOLD_MAX_S = 300                         # a pause from the page lasts five minutes at most, then it carries on by itself
COMPUTER_CFG = CFG
HISTORY_DIR = os.path.join(LOGS, "history")              # «Keep on disk» (off by default): its lines and chat, one file a day
PAGE_CFG = os.path.join(ROOT, "config", "page.json")     # the page's own choices, with «Keep on disk: all»
PAGE_KEYS = ("wh", "mo", "in", "pa", "va", "al", "ca", "o")
CLIPS = collections.OrderedDict()   # the audio of its last 40 lines, for the ▶ on its page; in memory, and each line also saved in clips-generated
CLIPS_DIR = os.path.join(ROOT, "clips-generated")   # every line's audio, saved at generation, beside its install
CLIP_TRIM = {"at": 0.0}


def clips_cap_gb():
    """the size line for the saved clips (config clips_cap_gb, 2 GB until set)"""
    try:
        with open(COMPUTER_CFG, encoding="utf-8-sig") as fh:
            val = json.load(fh).get("clips_cap_gb")
        return 2.0 if val is None else max(0.0, float(val))
    except (OSError, ValueError, TypeError):
        return 2.0


def clips_trim(cap_gb=None, folder=None):
    """past the size line the oldest saved clips move to <folder>/history/<day>/, never deleted (his call 17); how many moved (selftested)"""
    folder = folder or CLIPS_DIR
    cap = (clips_cap_gb() if cap_gb is None else float(cap_gb)) * 2 ** 30
    files = []
    for dp, dns, fns in os.walk(folder):
        dns[:] = [d for d in dns if d != "history"]
        files += [os.path.join(dp, f) for f in fns if f.endswith(".wav")]
    files.sort(key=os.path.getmtime)
    total, moved = sum(os.path.getsize(f) for f in files), 0
    while files and total > cap:
        f = files.pop(0)
        total -= os.path.getsize(f)
        dst = os.path.join(folder, "history", os.path.basename(os.path.dirname(f)))
        os.makedirs(dst, exist_ok=True)
        dst_file = os.path.join(dst, os.path.basename(f))
        os.replace(f, dst_file)
        abs_f = os.path.abspath(f)
        with ACT_LOCK:
            for rec in ACTIVITY.values():
                cp = rec.get("clip_path")
                if cp and os.path.abspath(cp) == abs_f:
                    rec["clip_path"] = dst_file
        moved += 1
    return moved


def clip_save(line_id, data, folder=None):
    """a line's WAV into <folder>/<day>/<time>-<id>.wav and its index; never in a selftest run unless a folder is given; the path"""
    if line_id is None or (folder is None and "--selftest" in sys.argv):
        return None
    folder = folder or CLIPS_DIR
    day = os.path.join(folder, datetime.date.today().isoformat())
    try:
        os.makedirs(day, exist_ok=True)
        p = os.path.join(day, f"{datetime.datetime.now():%H%M%S}-{line_id}.wav")
        with open(p + ".part", "wb") as fh:
            fh.write(data)
        os.replace(p + ".part", p)
        with ACT_LOCK:
            rec = dict(ACTIVITY.get(line_id) or {})
        with open(os.path.join(folder, "index.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": now_iso(), "id": line_id, "path": p, "source": rec.get("source"), "voice": rec.get("voice"),
                                 "preview": rec.get("preview")}, ensure_ascii=False) + "\n")
        if time.time() - CLIP_TRIM["at"] > 3600:   # the size line, at the first save after a start and once an hour
            CLIP_TRIM["at"] = time.time()
            clips_trim(folder=folder)
        return p
    except OSError as e:
        STATS["errors"].append(f"{datetime.datetime.now():%H:%M:%S} clip not saved: {e!r:.80}")
        return None


def clips_view(folder=None):
    """the saved clips for his page: count, size, the size line, history (selftested by its shape)"""
    folder = folder or CLIPS_DIR
    live, hist = [], []
    for dp, dns, fns in os.walk(folder):
        (hist if os.path.join(folder, "history") in dp else live).extend(os.path.join(dp, f) for f in fns if f.endswith(".wav"))
    mb = lambda fs: round(sum(os.path.getsize(f) for f in fs) / 2 ** 20, 1)
    return {"folder": folder, "files": len(live), "mb": mb(live), "history_files": len(hist), "history_mb": mb(hist), "cap_gb": clips_cap_gb()}


def _clip_inside(p, folder):
    try:
        root = os.path.abspath(folder)
        return os.path.commonpath([os.path.abspath(p), root]) == root
    except ValueError:   # another drive is outside too
        return False


def _clip_archived_path(p, folder=None):
    """if clips_trim moved p into <folder>/history/<day>/<name>, return that path (safe-checked inside folder)"""
    folder = os.path.abspath(folder or CLIPS_DIR)
    ap = os.path.abspath(p)
    if not _clip_inside(ap, folder):
        return None
    cand = os.path.abspath(os.path.join(folder, "history", os.path.basename(os.path.dirname(ap)), os.path.basename(ap)))
    if _clip_inside(cand, folder) and os.path.isfile(cand):
        return cand
    return None


def clip_disk_path(line_id, folder=None, scan_index=True):
    """find a saved clip WAV on disk (live or archived in history/) inside folder, never outside it"""
    if line_id is None:
        return None
    folder = os.path.abspath(folder or CLIPS_DIR)

    def resolve(raw):
        if not raw or not isinstance(raw, str):
            return None
        ap = os.path.abspath(raw)
        if not (_clip_inside(ap, folder) and ap.lower().endswith(".wav")):
            return None
        if os.path.isfile(ap):
            return ap
        return _clip_archived_path(ap, folder)

    with ACT_LOCK:
        p = (ACTIVITY.get(line_id) or {}).get("clip_path")
    found = resolve(p)
    if found or not scan_index:
        return found
    try:
        with open(os.path.join(folder, "index.jsonl"), encoding="utf-8") as fh:
            lines = collections.deque(fh, maxlen=3000)
    except OSError:
        return None
    for line in reversed(lines):
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("id") == line_id:
            found = resolve(rec.get("path"))
            if found:
                return found
    return None


def clip_read(line_id, folder=None):
    """WAV bytes for a line: in-memory CLIPS first, then disk fallback inside clips-generated/ (selftested)"""
    with ACT_LOCK:
        data = CLIPS.get(line_id)
    if data is not None:
        return data
    p = clip_disk_path(line_id, folder=folder, scan_index=True)
    if not p:
        return None
    try:
        with open(p, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def open_known(body, run=True):
    """the 📂 buttons (his call 11): a line's saved clip, one of his clip buttons' files, or a known folder, opened in Explorer with
    the file selected; a path from the page alone is never opened; (code, reply) (selftested)"""
    known = {"generated": CLIPS_DIR, "cache": CACHE_DIR, "callouts": CALLOUTS_DIR}
    p, lid = None, None
    if "id" in body and str(body.get("id")).lstrip("-").isdigit():
        lid = int(body["id"])
        with ACT_LOCK:
            p = (ACTIVITY.get(lid) or {}).get("clip_path")
        if not p:
            p = clip_disk_path(lid, scan_index=True)
    elif body.get("folder") in known:
        p = known[body["folder"]]
    if not p:
        return 404, {"error": "no saved clip or folder by that name"}
    p = os.path.abspath(p)
    if not any(_clip_inside(p, r) for r in known.values()):
        return 403, {"error": "outside the known folders"}
    if not os.path.exists(p) and _clip_inside(p, CLIPS_DIR):
        arch = _clip_archived_path(p, CLIPS_DIR)
        if arch:
            p = arch
            if lid is not None:
                with ACT_LOCK:
                    if lid in ACTIVITY:
                        ACTIVITY[lid]["clip_path"] = p
    if not os.path.exists(p):
        return 404, {"error": "the file is gone: " + os.path.basename(p)}
    if run:
        subprocess.Popen(f'explorer /select,"{p}"' if os.path.isfile(p) else f'explorer "{p}"')
    return 200, {"opened": p}
LLAMA = os.path.join(ROOT, "runtime", "llama", "llama-server.exe")   # an earlier install's shared folder, still read
LLAMA_BUILDS = ("cuda", "vulkan", "cpu")   # each llama.cpp build in its own folder, so a switch never overwrites another


def llama_exe(cfg=None):
    """its brain's llama-server: the build config\\install.json names (cuda, vulkan or cpu) in runtime\\llama-<build>, else the
    first build found, else an earlier install's runtime\\llama (selftested)"""
    b = str((cfg or {}).get("brain_build") or "")
    for p in ([os.path.join(ROOT, "runtime", "llama-" + b, "llama-server.exe")] if b in LLAMA_BUILDS else []) + \
             [os.path.join(ROOT, "runtime", "llama-" + x, "llama-server.exe") for x in LLAMA_BUILDS] + [LLAMA]:
        if os.path.exists(p):
            return p
    return LLAMA
GGUF = os.path.join(MODELS, "brain", "Dolphin3.0-Llama3.2-3B-Q4_K_M.gguf")
PIDF = os.path.join(ROOT, "runtime", "brain.pid")
BRAIN_PORT = [8081]                     # its local brain's port, from the brain url in config (8081 unless it says otherwise)
BRAIN = {"proc": None}                   # the brain this computer started; only that one is ever stopped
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
    "cpu_sound": "bell",        # the sound before a line in the ship’s processor voice: bell, or glitch
    "frame": "full",
    "guest_level": "asked",     # guests (the opt-in): off, asked (only when a line names one), sometimes, often
    "guest_volume": 100,        # a guest's loudness, in percent of the ship’s own voice: 50, 70, 85 or 100            # the who-said-it frame before a chat's request: full (who, task, request), short (who) or off
    "idle_park_s": 60,          # the ship’s acted voice rests in RAM after this many quiet seconds (0 = never); waking takes about a second
    "brain_idle_s": 300,        # the local brain stops after this many seconds without a chat (0 = never); the next chat wakes it
    "brain_on_start": False,    # true: start.py starts the brain at once, as before; false: it wakes on the first chat
    "cap": 300,
    "reply_tokens": 150,        # its replies: 100 short, 150 medium, 300 long (a performance gets 1.6 times that)
    "delivery": "off",          # sounds it adds on its own (the voice-play opt-in): off, a little, a lot
    "keep_on_disk": "off",      # text history and page choices. The WAV archive has its own index.
    "clips_cap_gb": 2.0,        # the size line for saved clips before the oldest move to clips-generated/history/
    "optins": {"voice_play": False, "seed_stash": False, "guest_voices": False},   # off unless chosen: at install, by OPT-INS.bat or on its page
    "persona": ("You are Z, the ship's computer: warm, witty, a little cheeky and playful, and fond of {captain}. "
                "You speak out loud, so answer in one to three short sentences of plain speech, with no lists, no emoji "
                "and no markdown. Your sounds are written in square brackets: [laugh], [chuckle], [gasp], [sigh], [groan], "
                "[clear throat], and moods: [angry], [fear], [happy], [surprised], [dramatic], [sarcastic], [crying], [whispering]. "
                "Use one now and then. When {captain} asks you to play or emphasise, go wild: strings of sounds like "
                "[gasp][gasp][laugh][laugh][chuckle], stretched words like sooo and nooo, and CAPS. "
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


PAGE_LINE_CAP = 50000   # reading and resuming the same page use the same limit
MAX_PIECE = 240   # the longest go the voice makes (16 Dec 2026, the long-read plan): a longer one loops or cuts off


def split_long(s, limit=MAX_PIECE):
    """a sentence too long for one go (a long read with no full stops) is cut at its last clause break before the limit
    (; or :, then a comma, then a dash), else at its last space; never inside a [tag], and no word is lost (selftested)"""
    out = []
    while len(s) > limit:
        w, cut = s[:limit + 1], 0
        for pat in (r"[;:]\s", r",\s", r"\s[-\u2013\u2014]\s", r"\s"):
            ends = [m.end() for m in re.finditer(pat, w) if m.start() >= limit * 0.4 and w.rfind("[", 0, m.start()) <= w.rfind("]", 0, m.start())]
            if ends:
                cut = ends[-1]
                break
        cut = cut or limit
        out.append(s[:cut].rstrip())
        s = s[cut:].lstrip()
    if s.strip():
        out.append(s)
    return out


def casual_chunks(text, limit=220):
    """casual pace: sentences joined into chunks of up to `limit` characters, so a chat line is made in one or two goes
    with short pauses; announcements keep one sentence per go, with a beat between them"""
    out = []
    for s in sentences(text):
        if out and len(out[-1]) + 1 + len(s) <= limit and len(re.findall(r"\[[A-Za-z ]+\]", out[-1] + " " + s)) <= 2:   # a go with many tags loops or stops early
            out[-1] += " " + s
        else:
            out.append(s)
    return out


MOODS = {"happy", "surprised", "dramatic", "angry", "fear", "sarcastic", "narration", "crying", "laugh", "chuckle", "sigh",
         "gasp", "advertisement", "whispering"}


AUTO_MOODS = ("happy", "surprised", "dramatic", "angry", "fear", "sarcastic", "crying", "laugh", "chuckle", "sigh", "gasp")
AUTO_LAST = {}        # Auto's last pick, for the page's heads-up line
AUTO_BRAIN = [None]   # the computer whose brain Auto asks (set at start)


def tag_free_key(text, n=60):
    """a line as the clip log compares it: no tags, no punctuation, lower case, its first n characters (n=0: all of it)"""
    s = re.sub(r"\W+", " ", re.sub(r"\[[a-z ]+\]", " ", str(text).lower())).strip()
    return s[:n] if n else s


def said_today(text):
    """how often today's clip log already holds this line: a repeat gets more emphasis; the log keeps a line's first
    70 characters with its tags, so a line counts when its plain words start with the logged ones; only the log's last
    3000 lines are read"""
    full, n, today = tag_free_key(text, 0), 0, datetime.date.today().isoformat()
    if not full:
        return 0
    try:
        with open(os.path.join(CLIPS_DIR, "index.jsonl"), encoding="utf-8") as fh:
            for line in collections.deque(fh, maxlen=3000):
                if today in line[:40]:
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(rec, dict):
                        continue
                    pk = tag_free_key(rec.get("preview", ""), 0)
                    if pk and (pk == full or (len(pk) >= 12 and full.startswith(pk))):
                        n += 1
    except OSError:
        pass
    return n


def auto_rules(s):
    """quick built-in picks for one sentence when the brain is not answering: (main mood, a touch of a second) or ("", "")"""
    low = re.sub(r"\[[a-z ]+\]", " ", s.lower())
    w = set(re.findall(r"[a-z']+", low))
    loud = "!" in s or bool(re.search(r"\b[A-Z]{3,}\b", s))
    if w & {"haha", "hehe", "lol", "lmao"}:
        return ("laugh", "")
    if w & {"scared", "afraid", "help", "danger", "run", "hide", "dark", "terrified"}:
        return ("fear", "angry" if loud else "")
    if w & {"sorry", "miss", "lost", "sad", "alone", "goodbye"}:
        return ("crying", "")
    if loud and w & {"no", "stop", "again", "never", "damn", "hate", "enough"}:
        return ("angry", "")
    if "?!" in s or (loud and w & {"wow", "whoa", "what"}):
        return ("surprised", "")
    if w & {"thanks", "thank", "love", "great", "yay", "awesome", "wonderful", "perfect"}:
        return ("happy", "")
    if "..." in s and w & {"sure", "obviously", "totally", "right"}:
        return ("sarcastic", "")
    if "!" in s:
        return ("dramatic", "")
    if s.rstrip().endswith("..."):
        return ("sigh", "")
    return ("", "")


def brain_answers():
    """true when its local brain is awake (it is never woken for this); an online brain is not asked, so typed lines are
    never sent online just to pick a mood"""
    c = AUTO_BRAIN[0]
    if c is None:
        return False
    mode = (c.cfg.get("brain") or {}).get("mode")
    return brain_up(0.5) if mode == "local" else False


def auto_brain(ss):
    """its brain's picks per sentence (None for a sentence it gave no answer for); None when the brain does not answer now"""
    if not brain_answers():
        return None
    ss = ss[:12]
    prompt = ("You direct a voice actor. For each numbered line, pick how it should be acted. Moods: " + ", ".join(AUTO_MOODS)
              + ". Answer one line per number, like 1: angry or 2: fear+angry (a main mood and maybe a touch of a second) or 3: none."
              + " No other words.\n" + "\n".join(f"{i + 1}: {s}" for i, s in enumerate(ss)))
    try:
        out = AUTO_BRAIN[0].brain_call([{"role": "user", "content": prompt}], 12 * len(ss) + 20)[0]
    except Exception:
        return None
    picks = {}
    for m in re.finditer(r"(\d+)\s*[:.)-]\s*([a-z]+)(?:\s*\+\s*([a-z]+))?", out.lower()):
        a, b = m.group(2), m.group(3) or ""
        picks[int(m.group(1)) - 1] = (a if a in AUTO_MOODS else "", b if b in AUTO_MOODS and b != a else "")
    return [picks.get(i) for i in range(len(ss))] if picks else None


def auto_style(text, intensity=1):
    """«auto» mood: its brain picks for each sentence when it answers, quick rules when it does not (it is never woken for
    this), and quick rules fill any sentence it gave no answer for; a main mood and maybe a touch of a second; a line already
    said today gets one step more strength per repeat, up to 3. Only tags are added; at strength 3 full stops become
    exclamation marks, as for every mood"""
    ss = sentences(text) or [text]
    try:
        base = 1 if intensity in (None, "") else int(intensity)
    except (TypeError, ValueError):
        base = 1
    if base <= 0:
        return text   # strength 0 means no mood, as for every other mood
    rep_n = said_today(text)
    st = max(1, min(3, base + rep_n))
    picks, who = auto_brain(ss), "its brain"
    if picks is None:
        picks, who = [None] * len(ss), "simple word rules"
    filled = [p is None for p in picks] + [True] * (len(ss) - len(picks))
    picks = [p if p is not None else auto_rules(s) for p, s in zip(picks + [None] * (len(ss) - len(picks)), ss)]
    if who == "its brain" and any(filled):
        who = "its brain, simple word rules where it gave no answer"
    out, done_one, applied = [], False, []
    for s, (a, b) in zip(ss, picks):
        if re.match(r"\s*\[[a-z ]+\]", s):
            a = b = ""
        if st >= 3 and s.endswith(".") and not s.endswith(".."):
            s = s[:-1] + "!"
        tagged = ""
        if a and (st >= 2 or not done_one):
            s = f"[{a}] " + (f"[{b}] " if b else "") + s
            done_one, tagged = True, a + ("+" + b if b else "")
        out.append(s)
        applied.append(tagged or "none")
    AUTO_LAST.clear()
    AUTO_LAST.update(at=datetime.datetime.now().strftime("%H:%M:%S"), who=who, repeats=rep_n, strength=st, picks=applied)
    return " ".join(out)


def style_text(text, mood="", intensity=0):
    """mood and intensity by Chatterbox Turbo's own tags (Turbo ignores its exaggeration dial): 0 none; 1 the tag once at
    the start; 2 the tag before every sentence; 3 that, and every full stop becomes an exclamation mark"""
    mood = str(mood or "").strip().lower().strip("[]")
    if mood == "auto":
        return auto_style(text, intensity)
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
    lang = speech.language(body.get("language"))
    if lang:
        o["language"] = lang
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
    _long = ("I kept walking, " * 95).strip() + " and then the road ran out"   # about 1,500 characters and no full stop
    _book = (("A short line. " * 40) + _long + ". " + ("[sigh] Then " + "on and on, " * 30 + "the end. ") * 60)[:20000].rsplit(" ", 1)[0]
    for _pace in ([False, True, "auto"] if "auto_pieces" in globals() else [False, True]):
        _ps = live_pieces(_book, _pace) if "live_pieces" in globals() else [q for p in (casual_chunks(_book) if _pace else sentences(_book)) for q in split_long(p)]
        ok &= all(len(p) <= MAX_PIECE and p.count("[") == p.count("]") for p in _ps) and " ".join(_ps).split() == _book.split()
    ok &= auto_rules("I'm SO scared, help!") == ("fear", "angry") and auto_rules("Thanks, that's great.") == ("happy", "") and auto_rules("A plain line.") == ("", "")
    ok &= tag_free_key("[angry] Hello,  there!") == tag_free_key("Hello there") == "hello there"
    ok &= tag_free_key("[angry] Hello, there! And more", 0) == "hello there and more"
    ok &= storm_parts("[gasp][gasp][laugh] oh yooou") == [("text", "[gasp][gasp][laugh] oh yooou", False)]
    ok &= storm_parts("[gasp] [gasp] [laugh][laugh] oh yooou") == [("sound", "gasp", False), ("sound", "gasp", False), ("text", "[laugh][laugh] oh yooou", False)]
    ok &= not SPACED_RE.search("[laugh][laugh] hi") and bool(SPACED_RE.search("[laugh] [laugh] hi"))
    ok &= hold_parts("Sooo... my rifle jammed.") == [("hold", "Sooo..."), ("text", "my rifle jammed.")] and hold_parts("A plain line.") == [("text", "A plain line.")]
    ok &= hold_parts("[groan] Okay.") == [("text", "[groan] Okay.")] and hold_count("sooo") == 1 and hold_count("iiiiiiiii") == 4 and auto_style("Hello there.", 0) == "Hello there."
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
    good, bad = check_config({"alarm_sound": "deep", "quiet": ["23:00", "08:00"], "idle_park_s": "60", "brain_gpu_layers": 0}, {"c:nicole": 0})
    ok &= good == {"alarm_sound": "deep", "quiet": ["23:00", "08:00"], "idle_park_s": 60, "brain_gpu_layers": 0} and bad == []
    ok &= check_config({"alarm_sound": "twang", "quiet": ["25:00", "08:00"], "brain_gpu_layers": 50, "voice": "nobody", "evil": 1}, {"c:nicole": 0})[1] == [
        "alarm_sound", "quiet", "brain_gpu_layers", "voice", "evil"]
    ok &= check_config({"quiet": "off", "voice": ["x"], "cooldown_s": "x"}, {"c:nicole": 0}) == ({"quiet": None}, ["voice", "cooldown_s"])
    import tempfile, shutil
    td = tempfile.mkdtemp(prefix="shipscomputer-selftest-")
    p, hd, lg = os.path.join(td, "computer.json"), os.path.join(td, "history"), os.path.join(td, "changes.jsonl")
    with open(p, "w", encoding="utf-8") as fh:
        json.dump({"_help": "kept", "voice": "c:nicole", "cooldown_s": 120}, fh)
    d = save_config({"cooldown_s": 300}, p, hd, lg)
    ok &= d == {"cooldown_s": [120, 300]} and json.load(open(p, encoding="utf-8")) == {"_help": "kept", "voice": "c:nicole", "cooldown_s": 300}
    ok &= len(os.listdir(hd)) == 1 and save_config({"cooldown_s": 300}, p, hd, lg) == {} and len(open(lg, encoding="utf-8").read().splitlines()) == 1
    ok &= save_config({"brain_gpu": True}, os.path.join(td, "install.json"), hd, lg) == {"brain_gpu": [None, True]}
    shutil.rmtree(td, ignore_errors=True)

    class _E:
        voices = {"c:nicole": 0, "k:af_nicole": 0}

        def pick(self, wanted, fallback):
            return wanted if wanted in self.voices else fallback

    class _C:
        eng, voice = _E(), "c:nicole"

        def quiet_now(self):
            return False
    ok &= page_line({"text": "Hi."}, _C()) == ("c:nicole", "Hi.", False, True, {"pause_ms": 0, "temperature": None, "alarm": "", "source": "page", "cap": 50000})
    ok &= page_line({"text": "Hi.", "pace": "steady"}, _C())[3] is False and page_line({"text": "Hi.", "whisper": "on", "casual": False}, _C())[2:4] == (True, False)
    ok &= page_line({"text": "Hi.", "whisper": "quiet", "voice": "k:af_nicole"}, _C())[:3] == ("k:af_nicole", "Hi.", False)
    ok &= now_line() == "Now: quiet, and ready."
    act(-1, ts=now_iso(), state="waiting", preview="Hi")
    ok &= "1 line waiting" in now_line()
    act(-1, state="speaking", started=now_iso())
    ok &= "speaking line -1" in now_line()
    act(-1, state="spoken", done_ms=10)
    ok &= ACTIVITY[-1]["state"] == "spoken" and ACTIVITY[-1]["preview"] == "Hi" and now_line() == "Now: quiet, and ready."
    ACTIVITY.pop(-1, None)
    import tempfile as _tf   # slice 1: saved clips, the size line, the known folders (9 Dec 2026)
    _cd = _tf.mkdtemp()
    _p = clip_save(-7, b"RIFF0000WAVEdata", folder=_cd)
    ok &= bool(_p) and os.path.exists(_p) and len(open(os.path.join(_cd, "index.jsonl"), encoding="utf-8").read().splitlines()) == 1
    ok &= clip_save(-7, b"x") is None   # a selftest run never writes to his folder
    ok &= clips_trim(cap_gb=0, folder=_cd) == 1 and clips_view(_cd)["files"] == 0 and clips_view(_cd)["history_files"] == 1
    ACTIVITY[-8] = {"id": -8, "clip_path": os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "notepad.exe")}
    ok &= open_known({"id": -8}, run=False)[0] == 403 and open_known({"folder": "nowhere"}, run=False)[0] == 404
    ok &= open_known({"path": "C:/"}, run=False)[0] == 404   # a bare path is never taken
    ACTIVITY.pop(-8, None)
    _pc = os.path.join(_cd, "parts.json")   # its parts switches
    ok &= parts_set("brain", False, cfg=_pc)[0] == 200 and parts_view(None, cfg=_pc)["brain"]["on"] is False and parts_view(None, cfg=_pc)["sounds"]["installed"] is True
    ok &= parts_set("brain", True, cfg=_pc)[0] == 200 and parts_view(None, cfg=_pc)["brain"]["on"] is True and parts_set("nope", True, cfg=_pc)[0] == 400

    class _M:
        dev = "cuda"

        def to(self, d):
            self.dev = d
            return self
    keep = dict(STATS)
    e = Engines.__new__(Engines)
    e.lock, e.cbox, e.conds = threading.Lock(), type("C", (), {})(), {"x": _M()}
    e.cbox.t3, e.cbox.s3gen, e.cbox.ve = _M(), _M(), _M()
    ok &= e.park() is not None and e.cbox.t3.dev == "cpu" and e.conds["x"].dev == "cpu" and e.parked and STATS["voice_state"] == "parked"
    ok &= e.park() is None and e.wake() is not None and e.cbox.ve.dev == "cuda" and not e.parked and STATS["voice_state"] == "awake"
    STATS.clear(); STATS.update(keep)
    import numpy as np
    ok &= check_config({"optins": {"voice_play": True}}, set()) == ({"optins": {"voice_play": True}}, [])
    ok &= check_config({"optins": {"nope": True}}, set())[1] == ["optins"] and check_config({"optins": {"voice_play": "yes"}}, set())[1] == ["optins"]
    ok &= check_config({"keep_on_disk": "all", "reply_tokens": 300, "delivery": "a lot"}, set())[1] == []
    ok &= core.optins(DEFAULTS) == {"voice_play": False, "seed_stash": False, "guest_voices": False} and DEFAULTS["keep_on_disk"] == "off"
    g0 = {"c:a": {"state": "approved"}, "c:b": {"state": "blocked"}, "c:n": {"state": "new"}}
    vv = {"c:a": 1, "c:b": 1, "c:n": 1}
    ok &= guest_choose("c:a", g0, vv, "asked", False, 0.9) == "c:a" and guest_choose("c:b", g0, vv, "often", False, 0.0) is None
    ok &= guest_choose("c:n", g0, vv, "asked", True, 0.0) is None and guest_choose("c:a", g0, vv, "off", False, 0.0) is None
    ok &= guest_choose(None, g0, vv, "asked", False, 0.0) is None and guest_choose(None, g0, vv, "often", False, 0.1) == "c:a" and guest_choose(None, g0, vv, "often", False, 0.6) is None
    ok &= check_config({"guest_level": "often", "guest_volume": 70}, set())[1] == [] and check_config({"guest_volume": 60}, set())[1] == ["guest_volume"]
    import tempfile as _tf
    _td = _tf.mkdtemp(prefix="kit-gates-")
    try:   # one ship's computer per port, and a strict server
        l1, l2 = claim_instance(1, _td), claim_instance(1, _td)
        ok &= l1 is not None and l2 is None
        l1.close()
    finally:
        shutil.rmtree(_td, ignore_errors=True)
    s1 = StrictServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
    try:
        StrictServer(("127.0.0.1", s1.server_address[1]), http.server.BaseHTTPRequestHandler).server_close()
        ok &= False   # a second server bound beside the first
    except OSError:
        pass
    s1.server_close()

    class _St:   # a fake sound device: each stream records when it played
        log = []

        def __init__(self, **kw):
            pass

        def __enter__(self):
            _St.log.append(("in", time.perf_counter()))
            return self

        def __exit__(self, *a):
            _St.log.append(("out", time.perf_counter()))

        def write(self, x):
            time.sleep(0.02)

    def _overlap(g1, g2):
        _St.log = []
        ps = []
        for g in (g1, g2):
            p = Player.__new__(Player)
            p.sd, p.skip, p.hold, p.hold_at, p.gate = type("SD", (), {"OutputStream": _St}), threading.Event(), threading.Event(), 0.0, g
            p.line_gate, p.piece_gate = play_gate(g)
            ps.append(p)
        th = [threading.Thread(target=p.play, args=(np.zeros(9600, np.float32), 24000)) for p in ps]
        [t.start() for t in th]
        [t.join() for t in th]
        depth, most = 0, 0
        for k, _t in sorted(_St.log, key=lambda e: e[1]):
            depth += 1 if k == "in" else -1
            most = max(most, depth)
        return most
    ok &= _overlap("selftest-one", "selftest-one") == 1 and _overlap("selftest-a", "selftest-b") == 2   # one gate, never two at once; two gates do overlap
    ok &= [t for t, _ in frame_parts({"chat": "build chat", "app": "an app", "task": "a task", "request": "a request"})] == ["From build chat, an app.", "Task: a task.", "Request: a request.", "· mini-chime ·"]
    ok &= [t for t, _ in frame_parts({"chat": "build chat", "task": "a task"}, "short")] == ["From build chat.", "· mini-chime ·"] and frame_parts({"chat": "x"}, "off") == [] and frame_parts({}) == []
    ok &= frame_parts({"kind": "test", "chat": "lab", "gen": 2, "intended": "a sigh"})[:2] == [("Test from lab. Generation 2.", "plain"), ("Intended: a sigh.", "plain")]
    ok &= len({len(make_mini_chime()[0]), len(make_play_marker()[0]), len(make_test_chime()[0])}) == 3
    ok &= not guest_allowed("blocked", False) and not guest_allowed("new", True) and guest_allowed("new", False) and guest_allowed("approved", True)
    ok &= check_config({"frame": "short"}, set())[0] == {"frame": "short"} and check_config({"frame": "loud"}, set())[1] == ["frame"]
    ok &= 'id="c_frame"' in PAGE and 'id="gvcard"' in PAGE and 'id="op_guest_voices"' in PAGE and "function budget" in PAGE
    ok &= keep_write("lines", {"x": 1}, mode="off") is None and page_clean({"wh": "on", "ca": 1, "zz": "x"}) == {"wh": "on", "ca": True}
    ACTIVITY[-3] = {"id": -3, "voice": "k:af_nicole", "whisper": True, "pieces": [{"text": "A.", "state": "done"}, {"text": "B.", "state": "stopped"},
                                                                                  {"text": "C.", "state": "waiting"}]}
    ok &= rest_of(-3) == {"voice": "k:af_nicole", "whisper": True, "text": "B. C.", "from_piece": 2}
    piece(-3, 1, state="done"); piece(-3, 2, state="done")
    ok &= rest_of(-3) is None and rest_of(-99) is None
    ACTIVITY.pop(-3, None)
    clip_keep(-4, [(np.zeros(240, np.float32), 24000)])
    ok &= CLIPS.pop(-4, b"")[:4] == b"RIFF"
    ok &= "Rook" not in PAGE and "G:\\" not in PAGE and 'id="labcard"' in PAGE and 'id="op_seed_stash"' in PAGE and 'id="pz"' in PAGE
    ok &= brain_port({"brain": {"url": "http://127.0.0.1:8082/v1/chat/completions"}}) == 8082 and brain_port(DEFAULTS) == 8081 and brain_port({}) == 8081
    vs = {"mode": "gpu"}   # the watchdog's rule, as in the box it was built in
    for t in (100.0, 101.0, 102.0, 102.9):
        vs = voice_device(vs, t, 150, True, True, 1000)
    ok &= vs["mode"] == "gpu"
    vs = voice_device(vs, 103.1, 150, True, True, 1000)
    ok &= vs["mode"] == "cpu" and "3 s" in vs["reason"]
    gp = voice_device(voice_device({"mode": "gpu"}, 100.0, 150, True, True, 1000), 101.0, 2000, True, True, 1000)
    ok &= gp["full_since"] is None and voice_device(gp, 103.5, 150, True, True, 1000)["mode"] == "gpu"   # a gap resets the 3 s
    ok &= voice_device({"mode": "gpu"}, 100.0, 150, False, False, 1000)["full_since"] is None   # full but quiet: no count
    nr0 = voice_device({"mode": "gpu"}, 100.0, None, True, False, 1000)   # missing reading while not hung: never trips
    ok &= nr0["full_since"] is None and nr0["no_read_since"] is None and nr0["mode"] == "gpu"
    nr = voice_device({"mode": "gpu"}, 100.0, None, True, True, 1000)   # one hiccup while hung: tracked separately, no 3 s trip
    ok &= nr["full_since"] is None and nr["no_read_since"] == 100.0 and nr["no_read_count"] == 1 and nr["mode"] == "gpu"
    nr = voice_device(nr, 103.5, None, True, True, 1000)
    ok &= nr["mode"] == "gpu" and nr["no_read_count"] == 2
    nr = voice_device(nr, 106.1, None, True, True, 1000)
    ok &= nr["mode"] == "cpu" and "no reading" in nr["reason"]
    ok &= check_config({"clips_cap_gb": 3.5}, set())[0] == {"clips_cap_gb": 3.5} and check_config({"clips_cap_gb": -1}, set())[1] == ["clips_cap_gb"]
    rv = {"mode": "cpu"}
    for t in (200.0, 205.0, 209.9):
        rv = voice_device(rv, t, 4000, False, False, 3500)
    ok &= rv["mode"] == "cpu" and voice_device(rv, 210.1, 4000, False, False, 3500)["mode"] == "gpu"
    ok &= voice_device({"mode": "cpu", "free_since": 200.0}, 211.0, 4000, False, True, 3500)["mode"] == "cpu"   # a card call still hanging
    ok &= voice_device({"mode": "cpu", "free_since": 200.0}, 211.0, 2000, False, False, 3500)["mode"] == "cpu"   # not enough room yet
    ok &= voice_device({"mode": "gpu"}, 100.0, 440, True, True, 1000)["full_since"] == 100.0 and voice_device({"mode": "gpu"}, 100.0, 460, True, True, 1000)["full_since"] is None
    cq = make_cpu_bell(quiet=True)[0]
    ok &= len(cq) > 0 and float(abs(cq).max()) < 0.06 < float(abs(make_cpu_bell()[0]).max()) <= 0.14   # softer, and softer still at night
    import inspect, ast as _ast   # the gate for a slip found in the box: Box.__init__ itself starts the worker, and no function has code after a return
    ok &= "target=self.worker" in inspect.getsource(Box.__init__)
    for fn in [n for n in _ast.walk(_ast.parse(open(__file__, encoding="utf-8").read())) if isinstance(n, _ast.FunctionDef)]:
        for st in fn.body[:-1]:
            if isinstance(st, _ast.Return):
                ok &= False
                print("selftest: code after a return in", fn.name, "line", st.lineno)
    cg, cb, ch = make_cpu_glitch()[0], make_cpu_bell()[0], make_chime()[0]
    ok &= len(cg) > 0 and len(cg) != len(cb) and float(abs(cg).max()) <= 0.19 and len(cb) > 0 and len(cb) != len(ch) and float(abs(cb).max()) <= 0.25
    ok &= voice_device_now(None) == {} and check_config({"cpu_sound": "glitch"}, set())[0] == {"cpu_sound": "glitch"} and check_config({"cpu_sound": "x"}, set())[1] == ["cpu_sound"]
    vc = voice_device_now(type("C", (), {"eng": type("E", (), {"cbox": None, "cpu_install": True})()})())
    ok &= vc["mode"] == "cpu" and vc["cpu_only"] is True and vc["reason"] == "this is a CPU install" and vc["by_design"] is True and vc["acted"] is False
    vf = voice_device_now(type("C", (), {"eng": type("E", (), {"cbox": None, "cpu_install": False})()})())
    ok &= vf["by_design"] is False   # a card PC whose acted voice did not load: orange, not teal
    vd = voice_device_now(type("C", (), {"eng": type("E", (), {"cbox": object(), "cpu_only": True, "mode": "cpu", "vstate": {"reason": "by design"}})()})())
    ok &= vd["acted"] is True and vd["by_design"] is True and vd["cpu_only"] is True and vd["mode"] == "cpu"
    va = voice_device_now(type("C", (), {"cfg": {"mode": "amd"}, "eng": type("E", (), {"cbox": object(), "cpu_only": True, "fell_back": True, "mode": "cpu", "vstate": {"reason": "the AMD card did not answer PyTorch"}})()})())
    ok &= va["amd"] is True and va["fell_back"] is True and va["by_design"] is False and va["cpu_only"] is True   # the AMD card did not answer: orange, not teal
    ok &= diag_state({"busy_pct": None, "vram_free_mb": 9000}, {}, 1.3, 0, 0, True)["verdict"] == "ready"   # an AMD reading: busy unknown
    ok &= 'id="amdvoicenote"' in PAGE and "on the AMD card (experimental)" in PAGE
    ok &= llama_exe({"brain_build": "nope"}).endswith("llama-server.exe") and LLAMA_BUILDS == ("cuda", "vulkan", "cpu") and 'id="amdnote"' in PAGE
    ok &= "function whereStrip" in PAGE and 'id="where"' in PAGE and "#0f766e" in PAGE and "The banner stays orange" not in PAGE
    ok &= 'id="vbanner"' in PAGE and 'id="c_cpu_sound"' in PAGE and 'data-a="voice_cpu"' in PAGE and "vbanner(j.voice_device)" in PAGE
    import tempfile, shutil   # a hung card piece is made again on the processor, with fakes (no card, no audio)
    keep_cache, CACHE = CACHE_DIR, tempfile.mkdtemp(prefix="kit-watchdog-")
    globals()["CACHE_DIR"] = CACHE

    class _Pl:
        def __init__(self):
            self.skip, self.hold, self.played = threading.Event(), threading.Event(), []
            self.line_gate, self.piece_gate = play_gate("selftest-fake")

        def play(self, a, sr, ceiling=0.707, skip=None, gain=1.0):
            self.played.append(len(a))

    class _En:
        voices = {"c:nicole": ("cbox", "nicole")}

        def __init__(self):
            self.mode, self.calls, self.release, self.gpu_inflight_since, self.slow, self.start_dev = "gpu", [], threading.Event(), None, False, None

        def device_for(self, v):
            return self.start_dev or self.mode

        def synth(self, v, t, w=False, temp=None):
            self.calls.append((self.mode, t))
            if self.mode == "gpu":
                self.gpu_inflight_since = time.time()
                self.release.wait(5)   # the card hangs
                self.gpu_inflight_since = None
            elif self.slow:
                time.sleep(0.8)   # the processor is slow, and nothing hangs
            return np.zeros(240, np.float32), 24000
    try:
        fb, fe = Box.__new__(Box), _En()
        fb.eng, fb.cap, fb.log_path = fe, 300, os.path.join(CACHE, "spoken.jsonl")
        fb.player, fb.chime, fb.q, fb.busy = _Pl(), make_chime(), queue.Queue(), False
        fb._line_held, fb._pending = False, False
        fb.cpu_bell, fb.cpu_glitch, fb.cpu_bell_quiet = make_cpu_bell(), make_cpu_glitch(), make_cpu_bell(quiet=True)
        threading.Thread(target=fb.worker, daemon=True).start()
        o = {"source": "test"}
        fb.say("c:nicole", "One. Two.", opts=o)
        time.sleep(0.8)
        fe.mode = "cpu"   # the watchdog's switch, while the card call hangs
        for _ in range(80):
            if ACTIVITY.get(o["id"], {}).get("state") in ("spoken", "failed", "skipped"):
                break
            time.sleep(0.1)
        r = ACTIVITY.get(o["id"], {})
        ok &= r.get("state") == "spoken" and r.get("device") == "cpu" and ("cpu", "One.") in fe.calls and ("cpu", "Two.") in fe.calls
        ok &= fb.player.played[:1] == [len(cb)] and len(fb.player.played) == 3   # its CPU sound first, then both pieces
        fe.release.set()
        ACTIVITY.pop(o["id"], None)
        CLIPS.pop(o["id"], None)
        QUIET_NOW["fn"] = lambda: True   # quiet hours: the low bell, and the glitch at 35%
        ok &= fb.cpu_sound() is fb.cpu_bell_quiet
        CPU_SOUND["kind"] = "glitch"
        ok &= abs(float(abs(fb.cpu_sound()[0]).max()) - 0.35 * float(abs(fb.cpu_glitch[0]).max())) < 1e-6
        CPU_SOUND["kind"], QUIET_NOW["fn"] = "bell", None
        fe2 = _En()   # the line starts as «gpu», the ship’s voice goes to the processor by itself, nothing hangs: no piece is made twice
        fe2.mode, fe2.slow, fe2.start_dev = "cpu", True, "gpu"
        fb.eng = fe2
        o2 = {"source": "test"}
        fb.say("c:nicole", "Three. Four.", opts=o2)
        for _ in range(80):
            if ACTIVITY.get(o2["id"], {}).get("state") in ("spoken", "failed", "skipped"):
                break
            time.sleep(0.1)
        ok &= ACTIVITY.get(o2["id"], {}).get("state") == "spoken" and [t for _, t in fe2.calls] == ["Three.", "Four."] and ACTIVITY[o2["id"]].get("device") == "cpu"
        ACTIVITY.pop(o2["id"], None)
        CLIPS.pop(o2["id"], None)
        ee = Engines.__new__(Engines)   # Kokoro passes a held card lock; a card out-of-memory moves it to the processor
        ee.voices = {"k:x": ("kokoro", "x"), "c:nicole": ("cbox", "nicole")}
        ee.kokoro = type("Ko", (), {"create": lambda self, t, voice, speed, lang: (np.zeros(10, np.float32), 24000)})()
        ee.lock, ee.mode, ee.gpu_inflight_since, ee.conds, ee.moved = threading.Lock(), "gpu", None, {"nicole": None}, []
        ee.cbox = type("Cb", (), {"conds": None, "sr": 24000, "generate": lambda self, t: (_ for _ in ()).throw(RuntimeError("CUDA out of memory. Tried to allocate"))})()
        ee.go_cpu = lambda reason: ee.moved.append(reason)
        ee.synth_cpu = lambda h, t, temp=None: (np.ones(5, np.float32), 24000)
        with ee.lock:
            ok &= len(ee.synth("k:x", "Hi.")[0]) == 10   # returns at once, the card lock held elsewhere
        a, _sr = ee.synth("c:nicole", "Hi.")
        ok &= len(a) == 5 and ee.moved and "out of memory" in ee.moved[0] and ee.gpu_inflight_since is None
        keep_gf = GUESTS_FILE   # the frame, the play section and its guest, with fakes: every piece in order, each in its voice
        globals()["GUESTS_FILE"] = os.path.join(CACHE, "guests.json")
        fe3 = _En()
        fe3.mode = "cpu"
        fe3.voices = {"c:nicole": ("cbox", "nicole"), "k:af_nicole": ("kokoro", "af_nicole"), "c:announcer": ("cbox", "announcer")}
        used = []
        fe3.synth = lambda v, t, w=False, temp=None: (used.append((v, t)), (np.zeros(240, np.float32), 24000))[1]
        fb.eng = fe3
        fb.cfg = {"optins": {"guest_voices": True}}
        o3 = {"source": "test", "guest_voices": True, "frame": {"chat": "build chat", "task": "guest voices", "play": "Ahoy there.", "guest": "c:announcer"}}
        fb.say("c:nicole", "The build is green.", opts=o3)
        for _ in range(80):
            if ACTIVITY.get(o3["id"], {}).get("state") in ("spoken", "failed", "skipped"):
                break
            time.sleep(0.1)
        r3 = ACTIVITY.get(o3["id"], {})
        ok &= [p["text"] for p in r3.get("pieces", [])] == ["From build chat.", "Task: guest voices.", "· mini-chime ·", "The build is green.", "Play.",
                                                           "Ahoy there.", "That was announcer.", "That was announcer."]
        ok &= ("k:af_nicole", "From build chat.") in used and ("c:announcer", "Ahoy there.") in used and ("c:announcer", "That was announcer.") in used and ("c:nicole", "That was announcer.") in used
        ok &= guests_load().get("c:announcer", {}).get("state") == "new" and guests_load()["c:announcer"].get("uses") == 1
        ACTIVITY.pop(o3["id"], None)
        CLIPS.pop(o3["id"], None)
        globals()["GUESTS_FILE"] = keep_gf

        class _BadOpts(dict):   # a line that fails after the line gate is taken
            def get(self, k, d=None):
                if k == "id":
                    raise RuntimeError("a bad line")
                return dict.get(self, k, d)
        fb.eng = fe3
        fb.q.put(("c:nicole", "Bad.", False, False, False, _BadOpts(), time.perf_counter()))
        fb.q.join()
        ok &= not fb.busy and not fb._line_held and fb.player.line_gate.acquire(timeout=1)   # the failed line let go of the gate
        fb.player.line_gate.release()
        o4 = {"source": "test"}
        fb.say("c:nicole", "Still here.", opts=o4)
        for _ in range(60):
            if ACTIVITY.get(o4["id"], {}).get("state") in ("spoken", "failed", "skipped"):
                break
            time.sleep(0.1)
        ok &= ACTIVITY.get(o4["id"], {}).get("state") == "spoken"   # and the next line still speaks
        ACTIVITY.pop(o4["id"], None)
        CLIPS.pop(o4["id"], None)
    finally:
        globals()["CACHE_DIR"] = keep_cache
        shutil.rmtree(CACHE, ignore_errors=True)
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


# ---------- how it's doing: monitors, a plain verdict, the minimum, the line cache, a report ----------
def gpu_now():
    try:
        kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=3, **kw).stdout.strip().splitlines()[0]
        name, util, used, total = [x.strip() for x in out.split(",")]
        return {"name": name, "busy_pct": int(util), "vram_used_mb": int(used), "vram_total_mb": int(total), "vram_free_mb": int(total) - int(used)}
    except Exception as e:
        t = sys.modules.get("torch")   # an AMD card under ROCm: no nvidia-smi, but PyTorch still sees it as «cuda»
        try:
            if t is not None and t.cuda.is_available():
                free, total = t.cuda.mem_get_info()
                return {"name": t.cuda.get_device_name(0), "busy_pct": None, "vram_used_mb": (total - free) // 2 ** 20,
                        "vram_total_mb": total // 2 ** 20, "vram_free_mb": free // 2 ** 20, "via": "PyTorch"}
        except Exception:
            pass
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
    if (gpu.get("busy_pct") or 0) >= 95:
        why.append(f"the graphics card is {gpu['busy_pct']}% busy")
    if ram.get("ram_used_pct", 0) >= 92:
        why.append(f"the PC's memory is {ram['ram_used_pct']}% used")
    if ram.get("commit_free_gb", 99) < 2:
        why.append("Windows' memory and pagefile are almost used up")
    because = (" because " + " and ".join(why)) if why else ""
    if not acted:
        return {"verdict": "plain", "plain": "Z is using the ship’s plain voice: the ship’s acted voice needs an NVIDIA graphics card it can use."}
    if (speed is not None and speed > 10) or oldest_wait > 60:
        return {"verdict": "stuck", "plain": f"Z is stuck{because}: {queued} line(s) waiting, the oldest for {oldest_wait:.0f} s. "
                "Close a game or some browser tabs to free the graphics card, and it'll catch up."}
    if (speed is not None and speed > 4) or why:
        s = f" ({speed:.0f} s per sentence)" if speed else ""
        return {"verdict": "slow", "plain": f"Z is slow{s}{because}. Close or lower a game, or some browser tabs, for its full speed."}
    s = f" about {speed:.1f} s per sentence" if speed else " waiting for its first line"
    return {"verdict": "ready", "plain": f"Z is ready:{s}."}


def ref_stamp(ref):
    """a voice clip's date and size at load: part of every saved line's name, so a changed clip never replays old lines"""
    try:
        return f"{int(os.path.getmtime(ref))}-{os.path.getsize(ref)}"
    except OSError:
        return ""


SPACED_RE = re.compile(r"\[(?:gasp|laugh|chuckle|sigh|groan|clear throat)\]\s+\[(?:gasp|laugh|chuckle|sigh|groan|clear throat)\]", re.I)
STORM_RE = re.compile(r"(?:\[(?:gasp|laugh|chuckle|sigh|groan|clear throat)\]\s*){2,}", re.I)
SOUND_CARRIER = {"gasp": ("Ah!", "Oh!", "Hah!"), "laugh": ("Haha!", "Hahaha!", "Ha ha!"), "chuckle": ("Heh.", "Hehe.", "Mm-hm."),
                 "sigh": ("Hm.", "Haah.", "Mm."), "groan": ("Ugh.", "Uhh.", "Nngh."), "clear throat": ("Ahem.", "Hm-hm.")}


def storm_parts(text):
    """a line cut into its tag storms and its words, as (kind, value, joined) (pure; selftested): sound tags with a space
    between, «[laugh] [laugh]», are exclaimed one by one with a beat between; tags that touch, «[laugh][laugh][chuckle]»,
    are one blended take flowing into the words after them; mood tags ride along with the words that follow them"""
    parts, pos, carry = [], 0, ""

    def words(seg):
        nonlocal carry
        seg = (carry + " " + seg).strip()
        if re.sub(r"\[[^\]]*\]", " ", seg).strip():
            parts.append(("text", seg, False))
            carry = ""
        else:
            carry = seg
    for m in STORM_RE.finditer(text):
        if text[pos:m.start()].strip():
            words(text[pos:m.start()])
        g, runs = m.group(0), []
        for x in re.finditer(r"\[([a-z ]+)\]", g, re.I):
            if runs and x.start() > 0 and g[x.start() - 1] == "]":
                runs[-1].append(x.group(1).lower())
            else:
                runs.append([x.group(1).lower()])
        for r in runs:
            parts.append(("sound", r[0], False) if len(r) == 1 else ("blend", "".join(f"[{y}]" for y in r), False))
        pos = m.end()
    if text[pos:].strip() or carry:
        words(text[pos:])
    out = []
    for p in parts:
        if out and out[-1][0] == "blend" and p[0] == "text":
            out[-1] = ("text", out[-1][1] + " " + p[1], False)
        else:
            out.append(p)
    return out


def trim_quiet(a, sr, thr=0.02):
    """a sound without its leading and trailing quiet (20 ms kept at each end)"""
    import numpy as np
    a = np.asarray(a, dtype=np.float32).ravel()
    idx = np.where(np.abs(a) > thr * (float(np.max(np.abs(a))) or 1.0))[0]
    if not len(idx):
        return a
    pad = int(0.02 * sr)
    return a[max(0, idx[0] - pad):min(len(a), idx[-1] + pad)]


def storm_synth(eng, voice, text, whisper=False, temperature=None):
    """spaced sound tags played sound by sound, each a short take of its own in this voice (a few takes each, saved, so
    repeats differ and come fast), with a beat between; a touching run stays one blended take"""
    import numpy as np
    out, sr = None, None
    for kind, val, _ in storm_parts(text):
        if kind == "sound":
            a, s = cached_synth(eng, voice, f"[{val}] " + random.choice(SOUND_CARRIER.get(val, ("Hm.",))), whisper, temperature)
            a = trim_quiet(a, s)
        elif kind == "blend":
            last = re.findall(r"\[([a-z ]+)\]", val)[-1]
            a, s = cached_synth(eng, voice, val + " " + random.choice(SOUND_CARRIER.get(last, ("Hm.",))), whisper, temperature)
            a = trim_quiet(a, s)
        else:
            a, s = cached_synth(eng, voice, val, whisper, temperature)
            a = np.asarray(a, dtype=np.float32).ravel()
        sr = sr or s
        out = a if out is None else np.concatenate([out, np.zeros(int(sr * (0.12 if kind == "text" else random.uniform(0.06, 0.14))), np.float32), a])
    if out is None:
        return cached_synth(eng, voice, re.sub(r"\[[^\]]*\]", " ", text).strip() or "Hm.", whisper, temperature)
    return out, sr


SAY_AS_FILE = os.path.join(ROOT, "config", "say-as.json")   # the user's pronunciation list: a word, and how to say it
_SAY_AS = {"mtime": None, "map": {}}


def say_as(text):
    """how its voices say a word (config/say-as.json, word -> how to say it), applied to the words outside tags before
    any voice speaks; read again whenever the file changes, so an edit works on the next line"""
    try:
        mt = os.path.getmtime(SAY_AS_FILE)
        if mt != _SAY_AS["mtime"]:
            _SAY_AS.update(mtime=mt, map={k: str(v) for k, v in json.load(open(SAY_AS_FILE, encoding="utf-8")).items() if not k.startswith("_")})
    except (OSError, ValueError):
        return text
    if not _SAY_AS["map"]:
        return text
    parts = re.split(r"(\[[^\]]*\])", str(text))
    for i in range(0, len(parts), 2):
        for k, v in _SAY_AS["map"].items():
            parts[i] = re.sub(r"(?i)\b" + re.escape(k) + r"\b", lambda m, v=v: v, parts[i])
    return "".join(parts)


HOLD_RE = re.compile(r"\b(\w*([a-z])\2\2\w*)([.!?…,]*)", re.I)   # a stretched word: one letter three times or more


def hold_parts(text):
    """a line cut at its stretched words, as (kind, value): «Sooo... my rifle?» gives a held word «Sooo...» and the words
    after it; tags never count as stretched (pure; selftested)"""
    parts, pos = [], 0
    for m in HOLD_RE.finditer(text):
        if re.search(r"\[[^\]]*$", text[:m.start()]):
            continue   # inside a tag
        if text[pos:m.start()].strip():
            parts.append(("text", text[pos:m.start()].strip()))
        parts.append(("hold", m.group(0)))
        pos = m.end()
    if text[pos:].strip():
        parts.append(("text", text[pos:].strip()))
    return parts


def hold_count(word):
    """how often the vowel's middle repeats: three letters once, more letters more, capped at four"""
    run = max(len(m.group(0)) for m in re.finditer(r"([a-z])\1+", word.lower()))
    return min(4, 1 + max(0, run - 3) // 2)


def sustain(a, sr, n):
    """the held note: the word's steady middle (35 to 65 %) repeated n times with 30 ms blends, at its own speed, so it
    never sounds slowed down"""
    import numpy as np
    v = trim_quiet(a, sr)
    k0, k1, xf = int(len(v) * 0.35), int(len(v) * 0.65), int(0.03 * sr)
    grain = v[k0:k1]
    if len(grain) <= 2 * xf:
        return v
    fade = np.linspace(0.0, 1.0, xf, dtype=np.float32)
    held = v[:k1].copy()
    for _ in range(n):
        held[-xf:] = held[-xf:] * (1 - fade) + grain[:xf] * fade
        held = np.concatenate([held, grain[xf:]])
    return np.concatenate([held, v[k1:]])


def hold_synth(eng, voice, text, whisper=False, temperature=None):
    """a line with stretched words: each stretched word is its own take with its vowel held at its own speed, the rest as
    usual, stitched with a short beat"""
    import numpy as np
    out, sr = None, None
    for kind, val in hold_parts(text):
        a, s = cached_synth(eng, voice, val, whisper, temperature, hold=False)
        a = sustain(a, s, hold_count(val)) if kind == "hold" else np.asarray(a, dtype=np.float32).ravel()
        sr = sr or s
        out = a if out is None else np.concatenate([out, np.zeros(int(sr * 0.06), np.float32), a])
    return (out, sr) if out is not None else cached_synth(eng, voice, text, whisper, temperature, hold=False)


def cached_synth(eng, voice, text, whisper=False, temperature=None, hold=True, exact=False):
    """acted lines are saved by voice, variety, whisper and text; a repeat plays the saved file at once"""
    if not exact:
        text = say_as(text)   # exact readings already have final words
    if eng.voices.get(voice, ("", None))[0] != "cbox":
        return eng.synth(voice, text, whisper, temperature)
    if SPACED_RE.search(text):
        return storm_synth(eng, voice, text, whisper, temperature)   # spaced sound tags, each exclaimed; touching tags stay one take
    if hold and any(k == "hold" for k, _ in hold_parts(text)):
        return hold_synth(eng, voice, text, whisper, temperature)   # stretched words held at its own speed
    stamp = getattr(eng, "cbox_stamp", {}).get(voice[2:] if voice.startswith("c:") else voice, "")
    p = os.path.join(CACHE_DIR, hashlib.sha1(f"{voice}|{stamp}|{temperature or ''}|{whisper}|{text}".encode("utf-8")).hexdigest() + ".wav")
    try:
        ref = getattr(eng, "cbox_refs", {}).get(voice[2:] if voice.startswith("c:") else voice)
        stale = bool(ref) and os.path.exists(p) and os.path.getmtime(p) < os.path.getmtime(ref)   # the voice's clip changed after this take: make it fresh
        if os.path.exists(p) and not stale:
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
             "config: " + json.dumps({k: computer.cfg.get(k) for k in ("mode", "brain_gpu", "voice", "quiet", "quiet_mode", "alarm_sound", "cooldown_s", "idle_park_s", "brain_idle_s", "brain_on_start")}) + " | brain: " + str(computer.cfg["brain"].get("mode")),
             f"sleep: voice {STATS['voice_state']} (last rest {STATS['last_park_s']} s, last wake {STATS['last_wake_s']} s) | brain {STATS['brain_state']} on the {'card' if computer.cfg.get('brain_gpu') else 'processor'} (last wake {STATS['last_brain_wake_s']} s)",
             f"versions: python {platform.python_version()} | {platform.platform()} | torch {ver('torch')} | chatterbox-tts {ver('chatterbox-tts')} | kokoro-onnx {ver('kokoro-onnx')} | onnxruntime {ver('onnxruntime')}",
             "last lines (id, time, voice, chars, done ms, error):"]
    lines += [f"  {e.get('id')} {str(e.get('ts'))[11:19]} {e.get('voice')} {e.get('chars')} {e.get('done_ms')} {e.get('error') or ''}" for e in list(SPOKEN)[-20:]]
    lines += ["errors:"] + ["  " + e for e in STATS["errors"]] + ["(end of report)"]
    return "\n".join(lines)


# ---------- the page: the tracker, the Now line, the settings, the buttons ----------
CONFIG_KEYS = ("voice", "quiet", "quiet_mode", "alarm_sound", "cooldown_s", "idle_park_s", "brain_idle_s", "brain_gpu_layers", "brain_card_when_ready", "reply_tokens",
               "delivery", "keep_on_disk", "clips_cap_gb", "optins", "cpu_sound", "frame", "guest_level", "guest_volume")


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def empty_card():
    try:   # PyTorch keeps freed card memory for itself; this hands it back (no-op without PyTorch)
        import torch
        torch.cuda.empty_cache()
    except Exception:
        pass


def act(line_id, **kw):
    """put or update one line's place in ACTIVITY (waiting, speaking, spoken, skipped, dropped, failed); the oldest fall off past 40"""
    if line_id is None:
        return
    with ACT_LOCK:
        ACTIVITY.setdefault(line_id, {"id": line_id}).update(kw)
        while len(ACTIVITY) > 40:
            ACTIVITY.popitem(last=False)
    if kw.get("state") in ("spoken", "skipped", "failed", "dropped"):
        keep_line(line_id)   # «Keep on disk» (off by default): a finished line goes to its history files too


def keep_mode():
    """the opt-in «Keep on disk» (28 Nov 2026): off (the default), history, or all; always off in a selftest run"""
    if "--selftest" in sys.argv:
        return "off"
    try:
        return str(json.load(open(COMPUTER_CFG, encoding="utf-8")).get("keep_on_disk") or "off")
    except (OSError, ValueError):
        return "off"


def keep_write(kind, obj, mode=None, folder=None):
    """one line of its history into <folder>/<kind>-<date>.jsonl when the opt-in says so; None when it is off (selftested)"""
    mode = mode or keep_mode()
    if mode not in ("history", "all"):
        return None
    folder = folder or HISTORY_DIR
    os.makedirs(folder, exist_ok=True)
    p = os.path.join(folder, f"{kind}-{datetime.date.today().isoformat()}.jsonl")
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(obj, ensure_ascii=False) + "\n")
    return p


def keep_line(line_id):
    with ACT_LOCK:
        rec = dict(ACTIVITY.get(line_id) or {})
    if rec:
        try:
            keep_write("lines", {k: rec.get(k) for k in ("id", "ts", "source", "out", "voice", "state", "text", "preview", "error", "first_audio_ms", "done_ms")})
        except OSError:
            pass


def keep_chat(msg, reply, line_id=None):
    try:
        keep_write("chat", {"ts": now_iso(), "captain": msg, "nicole": reply, "line": line_id})
    except OSError:
        pass


def page_clean(d):
    """the page's own choices: the known keys only, short values (pure; selftested)"""
    out = {}
    for k, v in (d or {}).items() if isinstance(d, dict) else []:
        if k == "ca":
            out[k] = bool(v)
        elif k in PAGE_KEYS and isinstance(v, (str, int, float)) and len(str(v)) <= 40:
            out[k] = str(v)
    return out


PARTS_CFG = os.path.join(ROOT, "config", "parts.json")   # the parts switched off on its page
CALLOUTS_DIR = os.path.join(os.environ.get("LOCALAPPDATA", ""), "ZW-ShipsComputer")   # the Observatory plugin's callouts file lives here


def parts_view(computer=None, cfg=None):
    """each part on or off (the switch) and installed or not (found here) (selftested)"""
    try:
        off = set(json.load(open(cfg or PARTS_CFG, encoding="utf-8")).get("off") or [])
    except (OSError, ValueError):
        off = set()
    try:
        brain_cfg = json.dumps(json.load(open(COMPUTER_CFG, encoding="utf-8")).get("brain") or {})
    except (OSError, ValueError):
        brain_cfg = ""
    inst = {"sounds": True, "brain": bool(glob.glob(os.path.join(ROOT, "models", "brain", "*.gguf"))) or "models.github.ai" in brain_cfg,
            "elite": os.path.exists(os.path.join(CALLOUTS_DIR, "callouts.json"))}
    return {p: {"installed": bool(inst[p]), "on": p not in off} for p in ("sounds", "brain", "elite")}


def parts_set(part, on, cfg=None):
    """one switch flipped; (code, reply) (selftested)"""
    if part not in ("sounds", "brain", "elite"):
        return 400, {"error": "no such part"}
    cfg = cfg or PARTS_CFG
    try:
        off = set(json.load(open(cfg, encoding="utf-8")).get("off") or [])
    except (OSError, ValueError):
        off = set()
    (off.discard if on else off.add)(part)
    with open(cfg + ".part", "w", encoding="utf-8") as fh:
        json.dump({"off": sorted(off)}, fh)
    os.replace(cfg + ".part", cfg)
    return 200, {"off": sorted(off)}


def piece(line_id, i, **kw):
    """one piece of a line moves on: waiting, making, made, playing, done (for the page, word for word)"""
    with ACT_LOCK:
        rec = ACTIVITY.get(line_id)
        if rec and i < len(rec.get("pieces") or []):
            rec["pieces"][i].update(kw)


def clip_keep(line_id, played, cap=40):
    """its line's audio, its voice pieces joined, kept as a WAV in memory; the oldest falls off past cap (selftested)"""
    import io
    import numpy as np
    import soundfile as sf
    if line_id is None or not played:
        return
    sr = played[0][1]
    parts = []
    for arr, psr in played:
        x = np.asarray(arr, dtype=np.float32).reshape(-1)
        if not len(x):
            continue
        if psr and psr != sr:
            n_out = max(1, int(round(len(x) * sr / psr)))
            x = np.interp(np.linspace(0, len(x) - 1, n_out), np.arange(len(x)), x).astype(np.float32)
        parts.append(x)
    if not parts:
        return
    a = np.concatenate(parts)
    buf = io.BytesIO()
    sf.write(buf, a, sr, format="WAV", subtype="PCM_16")
    data = buf.getvalue()
    with ACT_LOCK:
        CLIPS[line_id] = data
        while len(CLIPS) > cap:
            CLIPS.popitem(last=False)
    p = clip_save(line_id, data)
    if p:
        with ACT_LOCK:
            if line_id in ACTIVITY:
                ACTIVITY[line_id]["clip_path"] = p


def rest_of(line_id):
    """the words of a line it never finished, from the piece where it stopped, for the page's «rest» button; a whispered
    line stays whispered; None when the line is unknown or was said whole (pure; selftested)"""
    with ACT_LOCK:
        rec = ACTIVITY.get(line_id)
        if not rec:
            return None
        ps = rec.get("pieces") or []
        i = next((k for k, p in enumerate(ps) if p.get("state") != "done"), None)
        if i is None:
            return None
        remaining = [(str(p.get("text", "")), p.get("language", "")) for p in ps[i:]
                     if not str(p.get("role", "")).startswith("sound:")]
        result = {"voice": rec.get("voice"), "whisper": bool(rec.get("whisper")),
                  "text": " ".join(t for t, _ in remaining).strip(), "from_piece": i + 1}
        if any(lang for _, lang in remaining):
            result["sections"] = remaining
        return result


def paused_now(computer=None, box=None):
    """true while the page's Pause holds the ship’s voice on the speakers (or the one box there is)"""
    b = computer.box if computer is not None else box
    hold = getattr(getattr(b, "player", None), "hold", None)
    return bool(hold is not None and hold.is_set())


def now_line(computer=None):
    """what it is doing right now, in plain words, and any hold-up (selftested)"""
    with ACT_LOCK:
        recs = [dict(r) for r in ACTIVITY.values()]
    now = datetime.datetime.now().astimezone()

    def ago(iso):
        try:
            return max(0.0, (now - datetime.datetime.fromisoformat(iso)).total_seconds())
        except Exception:
            return 0.0
    bits = []
    if STATS.get("voice_state") == "waking":
        bits.append("waking the ship’s voice")
    if STATS.get("brain_state") == "waking":
        bits.append("waking its brain")
    for r in recs:
        if r.get("state") == "speaking":
            bits.append(f"speaking line {r['id']} (\u201c{r.get('preview', '')}\u201d) for {ago(r.get('started')):.0f} s")
    waiting = [r for r in recs if r.get("state") == "waiting"]
    if waiting:
        bits.append(f"{len(waiting)} line{'s' if len(waiting) != 1 else ''} waiting, the oldest for {max(ago(r.get('ts')) for r in waiting):.0f} s")
    if bits:
        return "Now: " + "; ".join(bits) + "."
    rest = [w for k, v, w in (("voice_state", "parked", "the ship’s voice is resting"), ("brain_state", "asleep", "its brain is asleep")) if STATS.get(k) == v]
    if rest:
        return "Now: quiet; " + " and ".join(rest) + ". The next line wakes what it needs."
    return "Now: quiet, and ready."


def cache_size():
    n, b = 0, 0
    for f in glob.glob(os.path.join(CACHE_DIR, "*.wav")):
        try:
            b += os.path.getsize(f); n += 1
        except OSError:
            pass
    return n, round(b / 2 ** 20, 1)


def voice_device(st, now, free_mb, active, hung, need_mb):
    """the rule (29 Nov 2026, «3 seconds for after gpu fully hanging because of vram being too full»): the ship’s voice stays on the
    card («gpu») until the card has been full (under 450 MB free) for 3 s straight while it has a line on it, or until readings
    disappear (no reading) for 3+ consecutive polls over 6 s while a card call is actually in flight; then the processor («cpu»)
    until the card has had need_mb free for 10 s straight with no card call hanging. Returns the new state; the caller makes the
    switch (pure; selftested)"""
    st = dict(st)
    low = free_mb is not None and free_mb < 450   # measured 29 Nov: with the card filled to 198 MB free its own use read 288 to 346 MB
    if st.get("mode", "gpu") == "gpu":
        if low and active:
            st["no_read_since"], st["no_read_count"] = None, 0
            st["full_since"] = now if st.get("full_since") is None else st["full_since"]
            if now - st["full_since"] >= 3.0:
                st.update(mode="cpu", full_since=None, free_since=None, no_read_since=None, no_read_count=0,
                          reason=f"the graphics card was full ({free_mb} MB free) for 3 s while it spoke")
        elif free_mb is None and active and hung:
            st["full_since"] = None
            st["no_read_since"] = now if st.get("no_read_since") is None else st["no_read_since"]
            st["no_read_count"] = int(st.get("no_read_count") or 0) + 1
            if st["no_read_count"] >= 3 and now - st["no_read_since"] >= 6.0:
                st.update(mode="cpu", full_since=None, free_since=None, no_read_since=None, no_read_count=0,
                          reason="the graphics card stopped answering (no reading) for 6 s while it spoke")
        else:
            st["full_since"] = None
            st["no_read_since"], st["no_read_count"] = None, 0
    else:
        st["full_since"] = None
        st["no_read_since"], st["no_read_count"] = None, 0
        if free_mb is not None and not low and free_mb >= need_mb and not hung:
            st["free_since"] = now if st.get("free_since") is None else st["free_since"]
            if now - st["free_since"] >= 10.0:
                st.update(mode="gpu", full_since=None, free_since=None, no_read_since=None, no_read_count=0,
                          reason=f"the graphics card has room again ({free_mb} MB free)")
        else:
            st["free_since"] = None
    return st


def voice_device_now(computer=None):
    """where the ship’s voice lives now, for the banner on its page: «gpu» or «cpu», the reason and the card reading. A PC without
    the ship’s acted voice on a graphics card (a CPU install, no NVIDIA card, or an acted voice that did not load) is «cpu» from the
    start and says why (cpu_only), so «no reading» is never counted as a full card there; {} with no engines (selftested)"""
    eng = getattr(computer, "eng", None)
    if eng is None:
        return {}
    if getattr(eng, "cbox", None) is None:
        g = STATS.get("gpu") or {}
        why = ("this is a CPU install" if getattr(eng, "cpu_install", False)
               else "this PC has no NVIDIA graphics card the ship’s acted voice can use" if g.get("error") or not g.get("vram_total_mb")
               else "the ship’s acted voice did not load on the graphics card")
        return {"mode": "cpu", "cpu_only": True, "acted": False, "by_design": bool(getattr(eng, "cpu_install", False)), "reason": why,
                "free_mb": g.get("vram_free_mb"), "total_mb": g.get("vram_total_mb"), "full_for": 0}
    v = eng.vstate
    full_for = round(time.time() - v["full_since"], 1) if v.get("full_since") is not None else 0
    return {"mode": eng.mode, "reason": v.get("reason", ""), "switched_at": v.get("switched_at"), "free_mb": v.get("free_mb"),
            "total_mb": v.get("total_mb"), "full_for": full_for, "cpu_voice": STATS.get("cpu_voice", "asleep"), "cpu_load_s": STATS.get("cpu_load_s"),
            "manual": bool(v.get("manual")), "acted": True, "amd": (getattr(computer, "cfg", None) or {}).get("mode") == "amd", "cpu_only": bool(getattr(eng, "cpu_only", False)),
            "by_design": bool(getattr(eng, "cpu_only", False)) and not getattr(eng, "fell_back", False), "fell_back": bool(getattr(eng, "fell_back", False))}   # fell_back: the AMD card did not answer


def diag_extra(computer):
    n, mb = cache_size()
    return {"now": now_line(computer), "brain_place": (("amd-vulkan" if computer.cfg.get("brain_build") == "vulkan" else "card") if computer.cfg.get("brain_gpu") else "processor"),
            "brain_mode": computer.cfg["brain"].get("mode"), "cache_files": n, "cache_mb": mb, "cache_cap_mb": CACHE_CAP_MB,
            "quiet_now": computer.quiet_now(), "answered_at": now_iso(), "voice_device": voice_device_now(computer)}


def check_config(changes, voices):
    """the page's settings, each key against its whitelist (pure; selftested): returns (the good ones, the refused keys)"""
    good, bad = {}, []
    for k, v in (changes or {}).items():
        try:
            if k == "voice" and v in voices:
                good[k] = v
            elif k == "quiet" and (v is None or v == "off"):
                good[k] = None
            elif (k == "quiet" and isinstance(v, (list, tuple)) and len(v) == 2 and v[0] != v[1]
                  and all(isinstance(x, str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", x) for x in v)):
                good[k] = [v[0], v[1]]
            elif k == "quiet_mode" and v in ("hold", "whisper", "silent"):
                good[k] = v
            elif k == "alarm_sound" and v in ALARMS:
                good[k] = v
            elif k == "cpu_sound" and v in ("bell", "glitch"):
                good[k] = v
            elif k == "frame" and v in ("full", "short", "off"):
                good[k] = v
            elif k == "guest_level" and v in GUEST_LEVELS:
                good[k] = v
            elif k == "guest_volume" and int(v) in GUEST_VOLUMES:
                good[k] = int(v)
            elif k == "cooldown_s" and 0 <= int(v) <= 3600:
                good[k] = int(v)
            elif k in ("idle_park_s", "brain_idle_s") and 0 <= int(v) <= 86400:
                good[k] = int(v)
            elif k == "delivery" and v in ("off", "a little", "a lot"):
                good[k] = v
            elif k == "keep_on_disk" and v in ("off", "history", "all"):
                good[k] = v
            elif k == "clips_cap_gb" and not isinstance(v, bool) and 0.0 <= float(v) <= 1000.0:
                good[k] = round(float(v), 2)
            elif k == "reply_tokens" and int(v) in (100, 150, 300):
                good[k] = int(v)
            elif k == "optins" and isinstance(v, dict) and v and all(n in core.OPTINS and isinstance(b, bool) for n, b in v.items()):
                good[k] = dict(v)
            elif k == "brain_gpu_layers" and int(v) in (0, 99):
                good[k] = int(v)
            elif k == "brain_card_when_ready" and str(v).lower() in ("true", "false", "on", "off", "1", "0"):
                good[k] = str(v).lower() in ("true", "on", "1")
            else:
                bad.append(k)
        except (TypeError, ValueError):
            bad.append(k)
    return good, bad


def save_config(changes, path=None, hist=None, log=None):
    """a config file written whole beside itself, read back, then os.replace; the old file goes to config\\history first, and
    each save is one line, old -> new, in logs\\config-changes.jsonl. Every other key is kept. Returns the diff."""
    path = path or CFG
    hist = hist or os.path.join(ROOT, "config", "history")
    log = log or os.path.join(LOGS, "config-changes.jsonl")
    try:
        cur = json.load(open(path, encoding="utf-8-sig"))
    except FileNotFoundError:
        cur = {}
    diff = {k: [cur.get(k), v] for k, v in changes.items() if cur.get(k) != v}
    if not diff:
        return {}
    import shutil
    if os.path.exists(path):
        os.makedirs(hist, exist_ok=True)
        shutil.copy2(path, os.path.join(hist, os.path.basename(path)[:-5] + "." + datetime.datetime.now().strftime("%Y%m%dT%H%M%S%f") + ".json"))
    cur.update(changes)
    tmp = path + ".new"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(cur, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    json.load(open(tmp, encoding="utf-8"))   # it must read back before it replaces the old one
    os.replace(tmp, path)
    os.makedirs(os.path.dirname(log), exist_ok=True)
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": now_iso(), "file": os.path.basename(path), "changed": diff, "by": "the page"}, ensure_ascii=False) + "\n")
    return diff


def page_line(body, computer):
    """a line from the page with its style row (whisper off/on/quiet, mood and strength, pause, variety, casual, alarm);
    with none of it, the old line: casual unless pace is steady (selftested)"""
    v = computer.eng.pick(str(body.get("voice") or ""), computer.voice)
    text = style_text(str(body.get("text", "")), body.get("mood"), body.get("intensity"))
    w = str(body.get("whisper") or "off")
    whisper = w == "on" or (w == "quiet" and computer.quiet_now())
    casual = bool(body["casual"]) if "casual" in body else body.get("pace") != "steady"
    opts = style_opts(body)
    if opts.get("language") == "exact":
        opts["exact_reading"] = body.get("_exact_reading") or speech.exact(text, v)
    opts["source"] = "page"
    opts.setdefault("cap", PAGE_LINE_CAP)   # the user's own typed text is read whole (long reads were cut at the 300-character default)
    return v, text, whisper, casual, opts


# ---------- the brain's sleep (local brain only): it wakes on the first chat and stops after brain_idle_s ----------
def brain_local(cfg):
    return cfg["brain"].get("mode") == "local" and os.path.exists(llama_exe(cfg)) and os.path.exists(GGUF)


def brain_port(cfg):
    """the local brain's port, read from its url in config (a PC with something else on 8081 moves it there); 8081 by default"""
    m = re.match(r"^https?://(?:127\.0\.0\.1|localhost):(\d{2,5})/", str((cfg.get("brain") or {}).get("url") or ""))
    return int(m.group(1)) if m and 1024 <= int(m.group(1)) <= 65535 else 8081


def brain_up(timeout=1.0):
    try:
        return json.loads(urllib.request.urlopen(f"http://127.0.0.1:{BRAIN_PORT[0]}/health", timeout=timeout).read()).get("status") == "ok"
    except Exception:
        return False


def brain_layers(cfg):
    if cfg.get("brain_gpu"):
        return 99
    return 0


def brain_layers_live(cfg):
    """the layers for a brain start: the saved choice, or the card when «card when ready» is on and the card has room now;
    the page shows the saved choice alone"""
    n = brain_layers(cfg)
    return 99 if n == 0 and cfg.get("brain_card_when_ready") and card_ready() else n


BRAIN_CARD_FREE_MB = 3500   # the card counts as ready for the brain with this much graphics memory free (the voice keeps its share)


def card_ready(g=None):
    """true when the graphics card has room for the brain (BRAIN_CARD_FREE_MB free)"""
    g = g if g is not None else gpu_now()
    return ((g or {}).get("vram_free_mb") or 0) >= BRAIN_CARD_FREE_MB


def brain_start(cfg):
    """llama-server with no window, on the graphics card or the processor as config says; its pid in runtime\\brain.pid"""
    p = BRAIN["proc"]
    if p is not None and p.poll() is None:
        return p
    os.makedirs(LOGS, exist_ok=True)
    log = open(os.path.join(LOGS, "brain.log"), "a", encoding="utf-8")
    fa = ["-fa", "off"] if cfg.get("brain_build") == "vulkan" else []   # Vulkan on an AMD card: flash attention off
    n = brain_layers_live(cfg)
    STATS["brain_on"] = "the graphics card" if n else "the processor"
    p = subprocess.Popen([llama_exe(cfg), "-m", GGUF, "--host", "127.0.0.1", "--port", str(BRAIN_PORT[0]), "-c", "4096", "-ngl", str(n)] + fa,
                         stdout=log, stderr=log, creationflags=0x08000000)
    BRAIN["proc"] = p
    try:
        with open(PIDF, "w", encoding="ascii") as fh:
            fh.write(str(p.pid))
    except OSError:
        pass
    return p


def brain_sleep():
    """stops only the brain this computer started; a brain started by anything else is left alone"""
    p = BRAIN["proc"]
    if p is None or p.poll() is not None:
        return False
    p.terminate()
    try:
        p.wait(10)
    except Exception:
        p.kill()
    BRAIN["proc"] = None
    try:
        os.remove(PIDF)
    except OSError:
        pass
    STATS.update(brain_state="asleep", brain_slept_at=now_iso())
    return True


def brain_wake(cfg, wait_s=90):
    """start the brain if it is asleep and wait until it answers; the time it took goes to /diag"""
    if not brain_local(cfg):
        return None
    if brain_up():
        STATS["brain_state"] = "awake"
        return 0.0
    STATS["brain_state"] = "waking"
    t0 = time.perf_counter()
    p = brain_start(cfg)
    while time.perf_counter() - t0 < wait_s:
        if brain_up():
            took = round(time.perf_counter() - t0, 1)
            STATS.update(brain_state="awake", last_brain_wake_s=took)
            return took
        if p.poll() is not None:
            break
        time.sleep(0.5)
    STATS["brain_state"] = "failed to wake"
    return None


QUIT_HOOKS.append(brain_sleep)


def control(action, computer):
    """the page's buttons: each one says what it did, and how long it took"""
    eng, cfg = computer.eng, computer.cfg
    if action == "park":
        took = eng.park()
        return {"done": "the ship’s voice is resting" if took is not None else "the ship’s voice was already resting, or has no graphics card", "took_s": took}
    if action == "wake":
        if eng.cbox is not None and eng.mode == "cpu":
            return {"done": "the ship’s voice is on the processor now: it goes back to the graphics card when it has room, or with Back to the graphics card"}
        took = eng.wake()
        eng.last_acted = time.time()   # the monitor then gives it the full rest timer before resting it again
        return {"done": "the ship’s voice is awake" if took is not None else "the ship’s voice was already awake", "took_s": took}
    if action in ("brain_sleep", "brain_wake", "brain_restart") and not brain_local(cfg):
        return {"done": f"its brain is {STATS.get('brain_state')}: nothing to sleep or wake on this PC"}
    if action == "brain_sleep":
        if brain_sleep():
            return {"done": "its brain is asleep"}
        return {"done": "its brain was started by something else, so it is left alone" if brain_up() else "its brain was already asleep"}
    if action in ("brain_wake", "brain_restart"):
        if action == "brain_restart":
            brain_sleep()
            time.sleep(1.0)
        computer.last_chat = time.time()
        took = brain_wake(cfg)
        where = "the graphics card" if cfg.get("brain_gpu") else "the processor"
        return {"done": f"its brain is awake, on {where}" if took is not None else "its brain did not wake: see logs\\brain.log", "took_s": took}
    if action == "cache_clear":
        n = 0
        for f in glob.glob(os.path.join(CACHE_DIR, "*.wav")):
            try:
                os.remove(f); n += 1
            except OSError:
                pass
        return {"done": f"cleared {n} saved line{'s' if n != 1 else ''} from the cache"}
    if action in ("voice_cpu", "voice_gpu"):   # its page's buttons: the ship’s voice to the processor and back, by hand
        if eng.cbox is None or getattr(eng, "cpu_only", False):
            return {"done": "the ship’s voice is on the processor already: this PC has no graphics-card voice to move"}
        if action == "voice_cpu":
            eng.vstate["manual"] = True
            eng.go_cpu("you moved the ship’s voice to the processor from its page")
            return {"done": "the ship’s voice is on the processor until you move it back"}
        if eng.gpu_inflight_since is not None:
            return {"done": "a line on the graphics card is still hanging: it stays on the processor until the card lets it go"}
        eng.vstate["manual"] = False
        eng.go_gpu("you moved the ship’s voice back to the graphics card from its page")
        return {"done": "the ship’s voice is on the graphics card again (the watchdog still moves it if the card fills)"}
    if action == "test_cpu_sound":
        threading.Thread(target=computer.box.player.play, args=computer.box.cpu_sound(), kwargs={"skip": threading.Event()}, daemon=True).start()   # its own player, its own skip
        return {"done": "played its CPU sound: " + CPU_SOUND["kind"]}
    if action in ("test_line", "test_alarm"):
        opts = {"source": "test", "alarm": "default" if action == "test_alarm" else ""}
        text = ("Test alarm. This is how I sound when something big turns up." if action == "test_alarm"
                else "Test line. Ship's computer here, loud and clear.")
        computer.box.say(computer.voice, text, chime=action == "test_line", opts=opts)
        return {"done": "queued", "id": opts.get("id")}
    return {"error": "unknown action: " + str(action)[:40]}


# ---------- engines ----------
class Engines:
    def __init__(self, cpu=False, cpu_full=False, fallback_cpu=False):
        self.voices, self.info, self.kokoro, self.cbox, self.conds = {}, {}, None, None, {}
        self.lock = threading.Lock()
        self.cbox_stamp = {}   # each voice clip's date and size at load (ref_stamp)
        self.cpu_install, self.cbox_refs = cpu and not cpu_full, {}   # a plain CPU install has no acted voice; the refs: its processor copy prepares the same voices
        self.cpu_only = False   # the ship’s acted voice on the processor by design (cpu-full: a PC without an NVIDIA card)
        if not cpu or cpu_full:
            try:
                import numpy as np
                import torch
                cuda = torch.cuda.is_available()
                if not cuda and not cpu_full and not fallback_cpu:
                    raise RuntimeError("no CUDA GPU")
                from chatterbox.tts_turbo import ChatterboxTurboTTS
                t0 = time.perf_counter()
                if cpu_full or not cuda:   # its full acted voice on the processor, by design: no card to read
                    start_dev = "cpu"
                else:
                    r0 = gpu_now()
                    start_dev = "cuda" if (r0.get("vram_free_mb") or 0) >= 3500 else "cpu"   # a full card at start: it starts on the processor
                self.cbox = ChatterboxTurboTTS.from_local(CMODEL, device=start_dev)
                _norm = self.cbox.norm_loudness   # numpy 2 returns float64 here; back to float32, loudness kept
                self.cbox.norm_loudness = lambda wav, sr, target_lufs=-27: np.asarray(_norm(wav, sr, target_lufs), dtype=np.float32)
                for ref in sorted(glob.glob(os.path.join(VOICES, "*-ref.wav"))):
                    vid = os.path.basename(ref)[:-len("-ref.wav")]
                    try:   # a short or broken clip is skipped and named; the other voices still load
                        self.cbox.prepare_conditionals(ref)
                    except Exception as e:
                        STATS.setdefault("errors", []).append(f"{time.strftime('%H:%M:%S')} voice {vid} skipped: {e!r:.90}")
                        continue
                    self.conds[vid] = self.cbox.conds
                    self.cbox_refs[vid] = ref
                    self.cbox_stamp[vid] = ref_stamp(ref)
                    self.voices["c:" + vid] = ("cbox", vid)
                self.info["chatterbox_load_s"] = round(time.perf_counter() - t0, 1)
                if cpu_full or not cuda:
                    self.cpu_only = True
                    self.fell_back = bool(fallback_cpu and not cuda)   # the AMD card did not answer: the processor instead
                    STATS.update(voice_state="on the processor: the AMD card did not answer" if self.fell_back else "on the processor, by design")
                elif start_dev == "cpu":   # held in RAM like a resting voice; it wakes onto the card once it has room
                    self.parked, self.start_on_cpu = True, True
                    STATS.update(voice_state="parked", parked_at=now_iso())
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
        self.mode, self.gpu_inflight_since = "gpu", None   # the watchdog: «gpu» or «cpu», and when a card call began
        self.cpu_cbox, self.cpu_conds, self.cpu_lock, self.cpu_used_at = None, {}, threading.Lock(), 0.0
        self.vstate = {"mode": "gpu", "full_since": None, "free_since": None, "no_read_since": None, "no_read_count": 0, "switched_at": None, "reason": "", "free_mb": None, "total_mb": None}
        if getattr(self, "start_on_cpu", False):
            self.mode = "cpu"
            self.vstate.update(mode="cpu", switched_at=now_iso(), reason="the graphics card was full when it started")
        if self.cpu_only:   # the loaded voice IS the ship’s processor voice: no second copy, never a switch to a card
            self.mode, self.cpu_cbox, self.cpu_conds, self.cpu_used_at = "cpu", self.cbox, dict(self.conds), time.time()
            self.vstate.update(mode="cpu", switched_at=now_iso(), reason=("the AMD card did not answer PyTorch, so the ship’s acted voice runs on the processor"
                                                                          if getattr(self, "fell_back", False) else "this PC runs the ship’s acted voice on the processor, by design"))
            STATS["cpu_voice"] = "awake"
        for v in ("c:nicole", "k:af_nicole"):
            if v in self.voices and not (v.startswith("c:") and self.mode == "cpu"):   # on the processor at start: that copy loads with its first line
                self.synth(v, "Ready.")   # the first line is slow; pay for it here

    def pick(self, wanted, fallback):
        for v in (wanted, fallback, "k:af_nicole", "k:af_heart"):
            if v and v in self.voices:
                return v
        return next(iter(self.voices), None)

    def park(self):
        """the ship’s acted voice rests in RAM: t3, s3gen, ve and every voice's conditionals move off the card and the card's cache
        is emptied; the weights stay in this process, so waking is a copy back to the card, not a reload from disk"""
        if self.cbox is None or getattr(self, "parked", False):
            return None
        with self.lock:
            t0 = time.perf_counter()
            for m in (self.cbox.t3, self.cbox.s3gen, self.cbox.ve):
                m.to("cpu")
            for c in self.conds.values():
                c.to("cpu")
            self.cbox.device = "cpu"
            empty_card()
            self.parked = True
            took = round(time.perf_counter() - t0, 2)
        STATS.update(voice_state="parked", last_park_s=took, parked_at=now_iso())
        return took

    def wake(self):
        if self.cbox is None or not getattr(self, "parked", False):
            return None
        STATS["voice_state"] = "waking"
        with self.lock:
            t0 = time.perf_counter()
            for m in (self.cbox.t3, self.cbox.s3gen, self.cbox.ve):
                m.to("cuda")
            for c in self.conds.values():
                c.to("cuda")
            self.cbox.device = "cuda"
            self.parked = False
            took = round(time.perf_counter() - t0, 2)
        STATS.update(voice_state="awake", last_wake_s=took)
        return took

    def device_for(self, voice):
        """«gpu» or «cpu» for the ship’s acted voice, "" for any other voice"""
        kind = self.voices.get(voice, ("",))[0]
        return ("cpu" if self.mode == "cpu" else "gpu") if kind == "cbox" else ""

    def cpu_load(self):
        """its full voice on the processor, loaded the first time it needs it and asleep otherwise, so the processor's memory
        stays free while nothing needs it there"""
        with self.cpu_lock:
            if self.cpu_cbox is not None:
                return
            import numpy as np
            from chatterbox.tts_turbo import ChatterboxTurboTTS
            t0 = time.perf_counter()
            STATS["cpu_voice"] = "waking"
            try:
                m = ChatterboxTurboTTS.from_local(CMODEL, device="cpu")
            except Exception as e:
                STATS["cpu_voice"] = "failed to wake: " + repr(e)[:80]
                raise
            _norm = m.norm_loudness
            m.norm_loudness = lambda wav, sr, target_lufs=-27: np.asarray(_norm(wav, sr, target_lufs), dtype=np.float32)
            self.cpu_cbox, self.cpu_conds = m, {}   # each voice is prepared the first time it speaks (measured: all of them up front took 48.3 s)
            self.cpu_used_at = time.time()   # woken counts as used: the 10 minutes start now, not at 0
            STATS.update(cpu_voice="awake", cpu_load_s=round(time.perf_counter() - t0, 1))

    def cpu_sleep(self):
        """the processor copy back to sleep: its memory handed back"""
        with self.cpu_lock:
            if self.cpu_cbox is None:
                return
            self.cpu_cbox, self.cpu_conds = None, {}
        import gc
        gc.collect()
        STATS["cpu_voice"] = "asleep"

    def synth_cpu(self, h, text, temperature=None):
        """one piece in its full voice on the processor; its own lock, so a hung card call never blocks it"""
        import numpy as np
        for _ in range(2):
            self.cpu_load()
            with self.cpu_lock:
                if self.cpu_cbox is None:   # put back to sleep between the load and this lock: load it again
                    continue
                self.cpu_used_at = time.time()
                if h not in self.cpu_conds:
                    self.cpu_cbox.prepare_conditionals(self.cbox_refs[h])
                    self.cpu_conds[h] = self.cpu_cbox.conds
                self.cpu_cbox.conds = self.cpu_conds[h]
                wav = self.cpu_cbox.generate(text, temperature=temperature) if temperature else self.cpu_cbox.generate(text)
                return np.asarray(wav.squeeze().detach().cpu().numpy(), dtype=np.float32), self.cpu_cbox.sr
        raise RuntimeError("the ship’s processor voice went back to sleep twice while waking")

    def go_cpu(self, reason):
        """the switch to the processor: every acted line there from now; the card copy parks once the card lets go of it"""
        if self.mode == "cpu":
            return
        self.mode = "cpu"
        self.vstate.update(mode="cpu", switched_at=now_iso(), reason=reason, full_since=None, free_since=None, no_read_since=None, no_read_count=0)
        threading.Thread(target=self.cpu_load, daemon=True).start()
        threading.Thread(target=self.park, daemon=True).start()

    def go_gpu(self, reason):
        if self.mode == "gpu":
            return
        self.mode = "gpu"
        self.vstate.update(mode="gpu", switched_at=now_iso(), reason=reason, full_since=None, free_since=None, no_read_since=None, no_read_count=0)

    def synth(self, voice, text, whisper=False, temperature=None):
        import numpy as np
        kind, h = self.voices[voice]
        if kind == "cbox":
            self.last_acted = time.time()
            if self.mode == "cpu":   # the watchdog moved the ship’s voice to the processor
                return self.synth_cpu(h, ("[whispering] " if whisper else "") + text, temperature)
            if getattr(self, "parked", False):
                r = gpu_now()
                if r.get("vram_free_mb") is None:   # one retry before treating a brief nvidia-smi hiccup as no room
                    r = gpu_now()
                if r.get("vram_free_mb") is None or r["vram_free_mb"] < 3500:   # no room to wake it on the card: the processor, not a hang
                    self.go_cpu(f"no room on the graphics card to wake the ship’s voice ({r.get('vram_free_mb', 'no reading')} MB free)")
                    return self.synth_cpu(h, ("[whispering] " if whisper else "") + text, temperature)
                self.wake()
        if kind != "cbox":   # Kokoro: never behind the card's lock, so a hung card call cannot hold up the ship’s plain voice
            t = untag(text)
            if not t:
                return np.zeros(2400, np.float32), 24000
            s, sr = self.kokoro.create(t, voice=h, speed=1.0, lang="en-us")
            s = np.asarray(s, dtype=np.float32)
            return (s * 0.4 if whisper else s), sr
        line, oom = ("[whispering] " if whisper else "") + text, None
        with self.lock:
            self.cbox.conds = self.conds[h]
            self.gpu_inflight_since = time.time()   # the watchdog's «a line on the card, in flight»
            try:
                wav = self.cbox.generate(line, temperature=temperature) if temperature else self.cbox.generate(line)
            except Exception as e:
                if "out of memory" not in str(e).lower():
                    raise
                oom = e
            finally:
                self.gpu_inflight_since = None
            if oom is None:
                return np.asarray(wav.squeeze().detach().cpu().numpy(), dtype=np.float32), self.cbox.sr
        empty_card()   # the card ran out of memory mid-line: this piece, and the next ones, on the processor
        self.go_cpu("the graphics card ran out of memory for the ship’s voice")
        return self.synth_cpu(h, line, temperature)


PLAY_GATES = {}                 # one pair of gates per output: every sound that reaches the speakers shares «speakers»


GATE_WAIT_S = HOLD_MAX_S + 60    # never stuck: a gate held longer than a pause can last is passed, and the wait is recorded


def play_gate(name):
    """the (line, piece) gates of one output. A line holds the line gate from its first sound to its last, so two lines never
    interleave; every sound holds the piece gate while it plays, so no two sounds overlap. So its lines never
    interleave and its sounds never overlap (29 Nov 2026) (selftested)"""
    return PLAY_GATES.setdefault(str(name), (threading.Lock(), threading.Lock()))


def gate_take(lock, what):
    """take a gate, waiting at most GATE_WAIT_S; past that the sound goes on and the wait is recorded, never a mute box"""
    if lock.acquire(timeout=GATE_WAIT_S):
        return True
    STATS["errors"].append(f"{datetime.datetime.now():%H:%M:%S} {what}: a gate was held over {GATE_WAIT_S} s; played anyway")
    return False


def claim_instance(port, folder=None):
    """one ship's computer per port: a lock file held for the life of the process and taken BEFORE any model loads, so a
    second start exits in a second instead of loading beside the first. On Windows two servers can share a port (probed
    29 Nov 2026, Python 3.12.6). Returns the open handle to keep, or None when another process holds it (selftested)"""
    p = os.path.join(folder or LOGS, f"ships-computer-{int(port)}.lock")
    fh = open(p, "a+")
    try:
        try:
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        except ImportError:   # not Windows: the same lock, the POSIX way
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    return fh


class StrictServer(http.server.ThreadingHTTPServer):
    """the page's server without SO_REUSEADDR: on Windows that option let a second server bind beside a live one (probed
    29 Nov 2026: the second bind succeeded). Without it the second is refused (10048), and a restart still binds at once,
    with the old connections in TIME_WAIT (probed the same hour) (selftested)"""
    allow_reuse_address = False


INSTANCE = {"lock": None}   # the open lock file of this process's port, kept for its whole life


# ---------- audio out ----------
class Player:
    def __init__(self, gate="speakers"):
        import sounddevice as sd
        self.sd, self.skip = sd, threading.Event()
        self.hold, self.hold_at = threading.Event(), 0.0   # the page's Pause: it waits at the very point, and carries on from it
        self.gate = gate   # one voice at a time: every player on the speakers shares their gates
        self.line_gate, self.piece_gate = play_gate(gate)

    def play(self, samples, sr, ceiling=0.707, skip=None, gain=1.0):
        """one sound, through this output's piece gate: it waits while another sound plays, never over it; a sound with its
        own skip (its warning, a test) is never cut by a line's Skip; gain (the guest volume) comes after the ceiling"""
        import numpy as np
        skip = skip if skip is not None else self.skip
        peak = float(np.max(np.abs(samples))) if len(samples) else 0.0
        if peak > ceiling:
            samples = samples * (ceiling / peak)   # peaks at -3 dBFS at most
        if gain != 1.0:
            samples = (samples * float(gain)).astype(np.float32)
        got = gate_take(self.piece_gate, "play")
        try:
            with self.sd.OutputStream(samplerate=sr, channels=1, dtype="float32") as st:
                step = int(sr * 0.1)
                for i in range(0, len(samples), step):
                    if skip.is_set():
                        return
                    while self.hold.is_set() and not skip.is_set():   # paused from the page: silence, and its place kept
                        if time.time() - self.hold_at > HOLD_MAX_S:
                            self.hold.clear()   # never stuck: after five minutes it carries on by itself
                            break
                        st.write(np.zeros((step, 1), np.float32))
                    if skip.is_set():
                        return
                    st.write(np.ascontiguousarray(samples[i:i + step]).reshape(-1, 1))
        finally:
            if got:
                self.piece_gate.release()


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


def make_cpu_bell(sr=24000, quiet=False):
    """the CPU bell, before a line in the ship’s processor voice, made softer (29 Nov 2026): a gentle 25 ms swell instead of a strike,
    the bright overtones gone, about two thirds as loud; in quiet hours one low bell at a third of that; our own synthesis"""
    import numpy as np
    def bell(f, d, amp):
        t = np.arange(int(sr * d)) / sr
        s = sum(a * np.sin(2 * np.pi * f * m * t) * np.exp(-t * k) for m, a, k in ((1.0, 1.0, 3.0), (2.0, 0.28, 6.0), (2.76, 0.08, 9.0)))
        env = np.minimum(1.0, np.minimum(t / 0.025, (d - t) / 0.08))
        return (amp * s * env / 1.36).astype(np.float32)
    gap = lambda d: np.zeros(int(sr * d), np.float32)
    if quiet:
        return np.concatenate([bell(392.0, 0.8, 0.045), gap(0.1)]), sr
    return np.concatenate([bell(523.25, 0.55, 0.13), bell(392.0, 0.8, 0.13), gap(0.1)]), sr


def make_cpu_glitch(sr=24000):
    """an alternate idea (29 Nov 2026): a CPU sound in the spirit of the System Shock games' cold, stuttering station
    computers; our own synthesis, no sound from any game: a stuttered grain, a falling bit-crushed sweep, a low machine hum"""
    import numpy as np
    def grain(f, d):
        t = np.arange(int(sr * d)) / sr
        return np.sign(np.sin(2 * np.pi * f * t)) * np.minimum(1.0, np.minimum(t / 0.002, (d - t) / 0.004))
    stutter = np.concatenate([np.concatenate([grain(1180, 0.035), np.zeros(int(sr * 0.022))]) for _ in range(3)])
    d = 0.42
    t = np.arange(int(sr * d)) / sr
    f = 900 * (300 / 900) ** (t / d)                                   # 900 Hz falling to 300 Hz
    sweep = np.sin(2 * np.pi * np.cumsum(f) / sr) * (0.6 + 0.4 * np.sin(2 * np.pi * 60 * t))   # a 60 Hz machine hum riding it
    sweep = np.round(sweep * 7) / 7                                     # bit-crushed to 15 levels
    sweep = np.repeat(sweep[::6], 6)[:len(t)]                           # sample-held: a cheap old converter
    sweep *= np.minimum(1.0, np.minimum(t / 0.005, (d - t) / 0.08))
    out = np.concatenate([stutter * 0.55, np.zeros(int(sr * 0.03)), sweep, np.zeros(int(sr * 0.1))])
    return (0.18 * out / max(1e-9, float(np.max(np.abs(out))))).astype(np.float32), sr


CPU_SOUND = {"kind": "bell"}
QUIET_NOW = {"fn": None}   # the computer's quiet_now, set when it starts: its CPU sound is quieter in quiet hours


FRAME_MODE = {"mode": "full"}


PLAIN_VOICE = "k:af_nicole"


def frame_parts(fr, mode="full"):
    """the who-said-it frame (29 Nov 2026): what is said before the real message, as (text, role) pieces. Work: «From <chat,
    app, model>.», «Task: …», «Request: …»; a test: «Test from <…>. Generation n.», «Intended: …»; then the mini-chime. A
    missing field is left out, never guessed; short says only who (pure; selftested)"""
    fr = fr if isinstance(fr, dict) else {}
    if mode == "off":
        return []
    who = ", ".join(str(fr[k]).strip() for k in ("chat", "app", "model") if fr.get(k))
    out = []
    if fr.get("kind") == "test":
        gen = f" Generation {fr['gen']}." if fr.get("gen") else ""
        out.append(("Test from " + (who or "an unnamed sender") + "." + gen, "plain"))
        if mode == "full" and fr.get("intended"):
            out.append(("Intended: " + str(fr["intended"]).strip().rstrip(".") + ".", "plain"))
    else:
        if who:
            out.append(("From " + who + ".", "plain"))
        if mode == "full":
            for k, label in (("task", "Task"), ("request", "Request")):
                if fr.get(k):
                    out.append((label + ": " + str(fr[k]).strip().rstrip(".") + ".", "plain"))
    if out:
        out.append(("· mini-chime ·", "sound:mini"))
    return out


def make_mini_chime(sr=24000):
    """the second, small chime: the real message starts now"""
    import numpy as np
    t = np.arange(int(sr * 0.08)) / sr
    tone = 0.12 * np.sin(2 * np.pi * 1320 * t) * np.minimum(1.0, np.minimum(t / 0.005, (0.08 - t) / 0.03))
    return np.concatenate([np.zeros(int(sr * 0.15)), tone, np.zeros(int(sr * 0.25))]).astype(np.float32), sr


def make_play_marker(sr=24000):
    """the play marker: a light two-note rise, then the ship’s plain voice says «Play»"""
    import numpy as np
    def tone(f, d):
        t = np.arange(int(sr * d)) / sr
        return 0.12 * np.sin(2 * np.pi * f * t) * np.minimum(1.0, np.minimum(t / 0.005, (d - t) / 0.02))
    return np.concatenate([np.zeros(int(sr * 0.4)), tone(660, 0.07), tone(990, 0.09), np.zeros(int(sr * 0.2))]).astype(np.float32), sr


def make_test_chime(sr=24000):
    """the test chime: three quick rising notes, so a test is never taken for its real work"""
    import numpy as np
    def tone(f, d):
        t = np.arange(int(sr * d)) / sr
        return 0.16 * np.sin(2 * np.pi * f * t) * np.minimum(1.0, np.minimum(t / 0.005, (d - t) / 0.02))
    return np.concatenate([tone(660, 0.07), np.zeros(int(sr * 0.03)), tone(880, 0.07), np.zeros(int(sr * 0.03)), tone(1100, 0.1), np.zeros(int(sr * 0.2))]).astype(np.float32), sr


GUESTS_FILE = os.path.join(ROOT, "config", "guests.json")   # guest voices (the opt-in): new, approved or blocked


def guest_allowed(state, quiet):
    """the rules: a blocked guest never speaks; a new one never in quiet hours; an approved one may (pure; selftested)"""
    if state == "blocked":
        return False
    if state != "approved" and quiet:
        return False
    return True


def guests_load():
    try:
        return json.load(open(GUESTS_FILE, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def guests_save(g):
    os.makedirs(os.path.dirname(GUESTS_FILE), exist_ok=True)
    with open(GUESTS_FILE + ".new", "w", encoding="utf-8", newline="\n") as fh:
        json.dump(g, fh, ensure_ascii=False, indent=1)
    os.replace(GUESTS_FILE + ".new", GUESTS_FILE)


GUEST_LEVELS = ("off", "asked", "sometimes", "often")   # how often a guest joins its play (the guest-voices opt-in)
GUEST_CHANCE = {"off": 0.0, "asked": 0.0, "sometimes": 0.2, "often": 0.5}
GUEST_VOLUMES = (50, 70, 85, 100)                         # and how loud, in percent of the ship’s own voice
GUEST_CFG = {"level": "asked", "volume": 100}             # computer.json guest_level and guest_volume


def guest_choose(named, guests, voices, level, quiet, roll, pick=0.0):
    """which guest plays a play section, or None (then it plays it itself) (pure; selftested). Off: never a guest.
    A guest a chat names plays by the rules (never a blocked one, never a new one in quiet hours), at every level but off.
    «Now and then» and «often» let it add a guest itself to about one play in five, or one in two: only one you approved,
    never a new one. roll and pick are two numbers in [0, 1): the chance, and which approved guest."""
    if level not in GUEST_LEVELS or level == "off":
        return None
    if named:
        if named not in voices:
            return None
        return named if guest_allowed((guests.get(named) or {}).get("state", "new"), quiet) else None
    if roll >= GUEST_CHANCE.get(level, 0.0):
        return None
    ok = sorted(v for v, r in guests.items() if isinstance(r, dict) and r.get("state") == "approved" and v in voices)
    return ok[min(len(ok) - 1, int(pick * len(ok)))] if ok else None


def guest_pick(voice, voices, chat=""):
    """the guest for a play section, or None (then it plays it itself), by the guest level; a first use is listed as
    «new» until you approve or block it"""
    import random
    g = guests_load()
    quiet = bool(QUIET_NOW["fn"] and QUIET_NOW["fn"]())
    voice = guest_choose(voice, g, voices, GUEST_CFG["level"], quiet, random.random(), random.random())
    if not voice:
        return None
    row = g.get(voice) or {"state": "new", "first": now_iso(), "uses": 0}
    row.update(uses=int(row.get("uses", 0)) + 1, last=now_iso(), last_chat=str(chat)[:40])
    g[voice] = row
    guests_save(g)
    return voice


def message_plan(text, casual, voice, opts):
    """Display, reading and mode stay paired. Never transform frames, guests or play."""
    if "exact_reading" in opts:
        return [(text, opts["exact_reading"], "exact")]
    plan, tables = [], {}
    sections = opts.get("sections") or [(text, opts.get("language", ""))]
    for original, mode in sections:
        if not mode:
            plan.extend((q, q, "") for p in (casual_chunks(original) if casual else sentences(original))
                        for q in split_long(p))
            continue
        if mode not in tables:
            tables[mode] = speech.local_words(voice, mode)
        # Keep Greek question marks in Activity. Give them a real sentence boundary.
        chunks = (re.split(r"(?<=[.!?;;])\s+", original) if mode == "el" else sentences(original))
        for part in chunks:
            for src, said in speech.pieces(part, mode, tables[mode], MAX_PIECE):
                if (casual and plan and plan[-1][2] == mode
                        and len(plan[-1][0]) + 1 + len(src) <= 220
                        and len(plan[-1][1]) + 1 + len(said) <= 220
                        and len(TAG_RE.findall(plan[-1][0] + " " + src)) <= 2):
                    old, sound, _ = plan.pop()
                    src, said = old + " " + src, sound + " " + said
                plan.append((src, said, mode))
    return plan


class Box:
    """one line at a time; each sentence is made while the one before it plays"""
    def __init__(self, eng, cap, log_path, cfg=None):
        self.cfg = cfg   # shared with the computer so queued lines see opt-outs
        self.eng, self.cap, self.log_path = eng, cap, log_path
        self.player, self.chime, self.q, self.busy = Player(gate="speakers"), make_chime(), queue.Queue(), False
        self.cpu_bell, self.cpu_glitch = make_cpu_bell(), make_cpu_glitch()   # the sound before a line in the ship’s processor voice
        self.cpu_bell_quiet = make_cpu_bell(quiet=True)   # one low, soft bell in quiet hours
        self._line_held, self._pending = False, False   # the worker's own state, so a failed line lets go of everything it held
        threading.Thread(target=self.worker, daemon=True).start()

    def cpu_sound(self):
        """the sound before a line in the ship’s processor voice: your pick of the bell or the glitch, quieter in quiet hours"""
        quiet = bool(QUIET_NOW["fn"] and QUIET_NOW["fn"]())
        if CPU_SOUND["kind"] == "glitch":
            return (self.cpu_glitch[0] * (0.35 if quiet else 1.0), self.cpu_glitch[1])
        return self.cpu_bell_quiet if quiet else self.cpu_bell

    def say(self, voice, text, chime=False, whisper=False, casual=False, opts=None):
        t = clean(text, core.line_cap(opts, self.cap))   # a chat reply carries its own cap
        if t and voice:
            opts = opts if opts is not None else {}
            opts["id"] = next(LINE_IDS)
            words = untag(t)
            act(opts["id"], ts=now_iso(), state="waiting", source=opts.get("source") or opts.get("kind") or "line", out="speakers",
                voice=voice, whisper=bool(whisper), preview=t[:70] + ("..." if len(t) > 70 else ""), chars=len(t))   # the log keeps its tags
            self.q.put((voice, t, chime, whisper, casual, opts, time.perf_counter()))
        return self.q.qsize()

    def worker(self):
        """the queue's one worker: every line through _worker_loop. An error that escapes a line lets go of the line gate, clears
        busy and marks the item done, so it never stays mute and nothing waits on it for ever"""
        while True:
            try:
                self._worker_loop()
            except Exception as e:
                STATS["errors"].append(f"{datetime.datetime.now():%H:%M:%S} worker: " + repr(e)[:160])
                if self._line_held:
                    self._line_held = False
                    self.player.line_gate.release()
                self.busy = False
                if self._pending:
                    self._pending = False
                    self.q.task_done()
                time.sleep(0.2)

    def _worker_loop(self):
        import numpy as np
        while True:
            voice, text, chime, whisper, casual, opts, t_in = self.q.get()
            self._pending = True
            waited = time.perf_counter() - t_in
            if opts.get("kind") == "notice" and waited > STALE_S:   # too late to matter: dropped, and said so
                STATS["dropped"] += 1
                SPOKEN.append({"id": opts.get("id"), "ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "voice": voice,
                               "chars": len(text), "done_ms": None, "skipped": True, "error": f"dropped: it waited {waited:.0f} s, too late to matter"})
                act(opts.get("id"), state="dropped", error=f"it waited {waited:.0f} s, too late to matter")
                self._pending = False
                self.q.task_done()
                continue
            self.busy = True
            self._line_held = gate_take(self.player.line_gate, "line")   # one line at a time on the speakers, start to end
            act(opts.get("id"), state="speaking", started=now_iso(), waited_ms=round(waited * 1000))
            self.player.skip.clear()
            plan = message_plan(text, casual, voice, opts)
            parts = [src for src, _, _ in plan]
            roles, chunks = ["acted"] * len(parts), queue.Queue(maxsize=2)
            offset = 0
            fr = opts.get("frame") if isinstance(opts.get("frame"), dict) else None
            if fr:   # the who-said-it frame: who, task, request (or a test's intent), the mini-chime, the message, then any play
                head = frame_parts(fr, FRAME_MODE["mode"])
                offset = len(head)
                play = sentences(str(fr["play"])) if fr.get("play") else []
                parts = [t for t, _ in head] + parts + (["Play."] + play if play else [])
                roles = [r for _, r in head] + roles + (["sound:play"] + ["acted"] * len(play) if play else [])
                # Even an unnamed play can pick a guest. Require the opt-in both when queued and now.
                gv = None
                if play and opts.get("guest_voices") and core.optins(self.cfg)["guest_voices"]:
                    gv = guest_pick(fr.get("guest"), self.eng.voices, fr.get("chat"))
                if gv:   # a guest voice in play: its lines, then its name said by the guest and by it
                    name = gv.split(":", 1)[-1].replace("_", " ")
                    n = len(play)
                    roles = roles[:-n] + ["guest:" + gv] * n
                    parts = parts + [f"That was {name}.", f"That was {name}."]
                    roles = roles + ["guest:" + gv, "acted"]
            readings = list(parts)
            items = [{"text": p, "state": "waiting", "role": r} for p, r in zip(parts, roles)]
            for at, (_, reading, mode) in enumerate(plan, offset):
                if mode:
                    items[at]["language"] = mode
                    readings[at] = reading
            act(opts.get("id"), text=text, pieces=items)   # original words, including on resume
            played = []
            rec = {"ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "voice": voice,
                   "chars": len(text), "sentences": len(parts), "whisper": whisper, "synth_ms": [], "id": opts.get("id")}
            rec.update({k: opts[k] for k in ("ran_long", "tokens") if k in opts})   # its brain's run, never its words

            line_dev = self.eng.device_for(voice)   # «gpu», «cpu» or "" (not the ship’s acted voice): the watchdog's
            if line_dev:
                act(opts.get("id"), device=line_dev)
            gen, gave_up = {"n": 0}, [None]

            def produce(start, q, my, gen=gen, parts=readings, rec=rec, voice=voice, whisper=whisper, opts=opts, roles=roles):   # this line's own state, bound now
                def send(item):
                    # The consumer can leave a full queue on device failure or a watchdog switch.
                    # Check this line's generation even for the end marker. Skip resets on the next line.
                    while gen["n"] == my:
                        try:
                            q.put(item, timeout=0.1)
                            return True
                        except queue.Full:
                            continue
                    return False

                try:
                    for pi in range(start, len(parts)):
                        s = parts[pi]
                        if self.player.skip.is_set() or gen["n"] != my:
                            break
                        piece(opts.get("id"), pi, state="making")
                        t0 = time.perf_counter()
                        role = roles[pi] if pi < len(roles) else "acted"
                        pv = PLAIN_VOICE if PLAIN_VOICE in self.eng.voices else voice
                        if role.startswith("guest:"):
                            a, sr = cached_synth(self.eng, role[6:], s, False, None)
                        elif role == "sound:mini":
                            a, sr = make_mini_chime()
                        elif role == "sound:play":   # the marker, then the ship’s plain voice says «Play»
                            m, sr = make_play_marker()
                            w, sr2 = cached_synth(self.eng, pv, "Play.", False, None)
                            a = np.concatenate([m, np.asarray(w, dtype=np.float32)]).astype(np.float32) if sr == sr2 else m
                        elif "exact_reading" in opts:
                            a, sr = cached_synth(self.eng, voice, s, whisper, opts.get("temperature"), exact=True)
                        elif role == "plain":
                            a, sr = cached_synth(self.eng, pv, s, False, None)
                        else:
                            a, sr = cached_synth(self.eng, voice, s, whisper, opts.get("temperature"))
                        if gen["n"] != my:   # given up on: the processor has this piece now
                            return
                        rec["synth_ms"].append(round((time.perf_counter() - t0) * 1000))
                        piece(opts.get("id"), pi, state="made", synth_ms=rec["synth_ms"][-1])
                        if not send((a, sr, pi)):
                            return
                except Exception as e:
                    if gen["n"] == my:
                        rec["error"] = repr(e)[:160]
                finally:
                    send(None)
            threading.Thread(target=produce, args=(0, chunks, 0), daemon=True).start()
            first, next_pi = True, 0
            try:
                while True:
                    try:
                        c = chunks.get(timeout=0.5)
                    except queue.Empty:
                        hung = getattr(self.eng, "gpu_inflight_since", None)
                        if self.eng.mode == "cpu" and line_dev == "cpu" and hung is None:
                            pass
                        elif line_dev == "gpu" and self.eng.mode == "cpu" and hung is None:
                            line_dev = "cpu"   # no hang: its next pieces go to the processor by themselves, nothing is made twice
                            act(opts.get("id"), device="cpu")
                        if self.eng.mode == "cpu" and hung is not None and hung != gave_up[0]:
                            # a card call hangs and the watchdog moved the ship’s voice: the piece is made again on the processor, once per hung call
                            gave_up[0] = hung
                            gen["n"] += 1
                            line_dev, rec["switched_to_cpu"] = "cpu", True
                            act(opts.get("id"), device="cpu")
                            chunks = queue.Queue(maxsize=2)
                            threading.Thread(target=produce, args=(next_pi, chunks, gen["n"]), daemon=True).start()
                        continue
                    if c is None:
                        break
                    if self.player.skip.is_set():
                        continue   # drain look-ahead without playing or archiving it
                    if first:
                        if opts.get("alarm"):
                            self.player.play(*make_alarm(opts["alarm"] if opts["alarm"] in ALARMS else ALARM_DEFAULT["kind"]))
                        elif (fr or {}).get("kind") == "test":
                            self.player.play(*make_test_chime())   # a test is never taken for its real work
                        elif line_dev == "cpu":
                            self.player.play(*self.cpu_sound())   # its CPU sound before every line in the ship’s processor voice (it stands in for the chime)
                        elif chime:
                            self.player.play(*self.chime)
                        rec["first_audio_ms"] = round((time.perf_counter() - t_in) * 1000)
                        first = False
                        if self.player.skip.is_set():
                            continue   # stopped during the opening sound
                    next_pi = c[2] + 1
                    piece(opts.get("id"), c[2], state="playing")
                    self.player.play(c[0], c[1], gain=(GUEST_CFG["volume"] / 100.0) if c[2] < len(roles) and roles[c[2]].startswith("guest:") else 1.0)   # a guest at its volume
                    if self.player.skip.is_set():
                        piece(opts.get("id"), c[2], state="stopped")
                        continue   # a partial sentence is still due on resume
                    played.append(c[:2])
                    piece(opts.get("id"), c[2], state="done")
                    if c[2] < len(roles) and roles[c[2]] == "plain":   # good space between each spoken marker and the next piece
                        gap = np.zeros(int(c[1] * 0.8), np.float32)
                        self.player.play(gap, c[1]); played.append((gap, c[1]))
                    if opts.get("pause_ms") and not self.player.skip.is_set():
                        import numpy as np
                        self.player.play(np.zeros(int(c[1] * opts["pause_ms"] / 1000), np.float32), c[1])   # the extra pause after each sentence
            except Exception as e:   # a failed playback (a device gone, say) is recorded; the next line still gets its turn
                rec["error"] = rec.get("error") or "play: " + repr(e)[:160]
                self.player.skip.set()
            finally:
                gen["n"] += 1   # retire this producer before another line clears Skip
            rec["skipped"] = self.player.skip.is_set() and "error" not in rec
            rec["done_ms"] = round((time.perf_counter() - t_in) * 1000)
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec) + "\n")
            print("spoke", json.dumps(rec), flush=True)
            SPOKEN.append({k: rec.get(k) for k in ("id", "ts", "voice", "chars", "done_ms", "skipped", "error")})
            if played:
                clip_keep(opts.get("id"), played)   # a page replay plus the local WAV archive
            act(opts.get("id"), state="failed" if rec.get("error") else "skipped" if rec.get("skipped") else "spoken",
                first_audio_ms=rec.get("first_audio_ms"), done_ms=rec.get("done_ms"), error=rec.get("error"), synth_ms=rec.get("synth_ms"))
            if voice.startswith("c:") and self.eng.mode == "gpu":
                empty_card()
            if rec.get("error"):
                STATS["errors"].append(f"{rec['ts'][11:19]} line {rec.get('id')}: {rec['error']}")
            elif voice.startswith("c:") and rec["synth_ms"]:
                per = sum(rec["synth_ms"]) / len(rec["synth_ms"]) / 1000
                STATS["recent"].append(per)
                if STATS["best_s"] is None or per < STATS["best_s"]:
                    STATS["best_s"], STATS["best_free_mb"] = round(per, 2), STATS["gpu"].get("vram_free_mb")
            if self._line_held:
                self._line_held = False
                self.player.line_gate.release()
            self.busy = False
            self._pending = False
            self.q.task_done()


# ---------- the computer ----------
class Computer:
    def __init__(self, eng, cfg, log_path):
        self.eng, self.cfg = eng, cfg
        BRAIN_PORT[0] = brain_port(cfg)
        if cfg.get("alarm_sound") in ALARMS:
            ALARM_DEFAULT["kind"] = cfg["alarm_sound"]
        if cfg.get("cpu_sound") in ("bell", "glitch"):
            CPU_SOUND["kind"] = cfg["cpu_sound"]
        QUIET_NOW["fn"] = self.quiet_now
        if cfg.get("frame") in ("full", "short", "off"):
            FRAME_MODE["mode"] = cfg["frame"]
        if cfg.get("guest_level") in GUEST_LEVELS:
            GUEST_CFG["level"] = cfg["guest_level"]
        if cfg.get("guest_volume") in GUEST_VOLUMES:
            GUEST_CFG["volume"] = cfg["guest_volume"]
        self.box = Box(eng, int(cfg.get("cap") or 300), log_path, cfg)
        self.recent, self.held, self.chat = {}, 0, []
        self.last_chat = time.time()
        self.voice = eng.pick(cfg.get("voice"), cfg.get("fallback_voice"))
        threading.Thread(target=self.morning_loop, daemon=True).start()
        threading.Thread(target=self.monitor_loop, daemon=True).start()
        threading.Thread(target=self.gpu_watch_loop, daemon=True).start()   # the watchdog: only with the ship’s acted voice on a card
        if cfg.get("greet_on_start") and not self.quiet_now():
            self.announce(random.choice(cfg.get("greetings") or DEFAULTS["greetings"]))

    def fmt(self, s):
        return str(s).replace("{captain}", str(self.cfg.get("captain") or "Commander"))

    def config_view(self):
        v = {k: self.cfg.get(k) for k in CONFIG_KEYS if k != "brain_gpu_layers"}
        v["brain_gpu_layers"] = brain_layers(self.cfg)
        v["brain_build"] = self.cfg.get("brain_build")
        v["mode"] = self.cfg.get("mode")   # gpu, cpu, cpu-full or amd: what Settings says about the ship’s voice   # cuda, vulkan or cpu: what Settings says about where its brain can go
        v["voice"] = self.voice   # the voice it really speaks with (c:nicole falls back to k:af_nicole on a PC without the acted voice)
        return v

    def set_config(self, changes):
        """the page's settings: checked (check_config), saved whole (save_config), live at once. Where the brain lives is
        kept in config\\install.json beside the installer's own choice; everything else in config\\computer.json"""
        if not isinstance(changes, dict) or not changes:
            return {"refused": ["nothing to set"]}
        good, bad = check_config(changes, self.eng.voices)
        if bad:
            return {"refused": bad}
        if "optins" in good:   # one switch at a time: the others stay as they are
            good["optins"] = dict(self.cfg.get("optins") or {}, **good["optins"])
        to_cfg = {k: v for k, v in good.items() if k != "brain_gpu_layers"}
        with CFG_LOCK:
            diff = save_config(to_cfg) if to_cfg else {}
            if "brain_gpu_layers" in good:
                diff.update(save_config({"brain_gpu": good["brain_gpu_layers"] == 99}, INSTALL))
                self.cfg["brain_gpu"] = good["brain_gpu_layers"] == 99
            self.cfg.update(to_cfg)
        if "voice" in to_cfg:
            self.voice = self.eng.pick(to_cfg["voice"], self.cfg.get("fallback_voice"))
        if good.get("alarm_sound") in ALARMS:
            ALARM_DEFAULT["kind"] = good["alarm_sound"]
        if good.get("cpu_sound") in ("bell", "glitch"):
            CPU_SOUND["kind"] = good["cpu_sound"]
        if good.get("frame") in ("full", "short", "off"):
            FRAME_MODE["mode"] = good["frame"]
        if good.get("guest_level") in GUEST_LEVELS:
            GUEST_CFG["level"] = good["guest_level"]
        if good.get("guest_volume") in GUEST_VOLUMES:
            GUEST_CFG["volume"] = good["guest_volume"]
        return {"saved": diff, "config": self.config_view()}

    def quiet_now(self):
        return in_window(datetime.datetime.now().strftime("%H:%M"), self.cfg.get("quiet"))

    def announce(self, text, priority="normal", voice=None, casual=False, style=None):
        style = style or {}
        plain = tag_free_key(self.fmt(text), 0)   # the repeat guard reads the words, never Auto's changing tags
        text = clean(style_text(self.fmt(text), style.get("mood"), style.get("intensity")), core.line_cap(style, int(self.cfg.get("cap") or 300)))
        if not text:
            return {"queued": 0, "why": "empty"}
        now, key = time.time(), plain or text.lower()
        lang = speech.language(style.get("language"))
        if lang:
            key = (lang, key)
        if priority != "high" and now - self.recent.get(key, 0) < float(self.cfg.get("cooldown_s") or 0):
            return {"queued": 0, "why": "said that a moment ago"}
        self.recent[key] = now
        whisper = bool(style.get("whisper"))
        if self.quiet_now() and priority != "high":
            if self.cfg.get("quiet_mode") == "hold":
                self.held += 1
                return {"queued": 0, "held": True}
            if self.cfg.get("quiet_mode") == "silent":
                return {"queued": 0, "why": "quiet hours"}
            whisper = True
        v = self.eng.pick(voice, self.voice) if voice else self.voice
        if (style.get("alarm") or priority == "high") and getattr(self.eng, "cpu_only", False) and v.startswith("c:"):
            v = self.eng.pick(self.cfg.get("fallback_voice"), "k:af_nicole")   # an urgent line never waits on the slow processor voice
        opts = style_opts(style)
        if lang == "exact":
            opts["exact_reading"] = style.get("_exact_reading") or speech.exact(text, v)
        opts["kind"] = "notice"
        opts.update({k: style[k] for k in ("cap", "source") if k in style})   # a chat's request keeps its own cap
        if isinstance(style.get("frame"), dict):   # the who-said-it frame, and any play (its guest only with the guest-voices opt-in)
            fr = dict(style["frame"])
            opts["guest_voices"] = core.optins(self.cfg)["guest_voices"]
            if not opts["guest_voices"]:
                fr.pop("guest", None)
            opts["frame"] = fr
        return {"queued": self.box.say(v, text, chime=True, whisper=whisper, casual=casual, opts=opts), "id": opts.get("id"), "voice": v, "whisper": whisper}

    def monitor_loop(self):
        """every 5 s: the graphics card, memory and its own speed, said in plain words; when it turns slow or stuck,
        its plain CPU voice says so at once, past the queue (at most once in 10 minutes; never in quiet hours)"""
        last, first = "ready", True
        while True:
            try:
                q = list(self.box.q.queue)
                oldest = max([time.perf_counter() - item[-1] for item in q], default=0.0)   # the time it came in is the last item
                STATS["gpu"], STATS["ram"] = gpu_now(), ram_now()
                st = diag_state(STATS["gpu"], STATS["ram"], recent_speed(), oldest, len(q), any(v.startswith("c:") for v in self.eng.voices))
                STATS.update(st)
                if STATS["best_s"]:
                    STATS["minimum"] = (f"its full voice ran best at {STATS['best_s']} s a sentence, with "
                                        f"{STATS['best_free_mb'] if STATS['best_free_mb'] is not None else '?'} MB of graphics memory free")
                if st["verdict"] in ("slow", "stuck") and last == "ready" and not self.quiet_now() and time.time() - STATS["warned_at"] > 600:
                    STATS["warned_at"] = time.time()
                    threading.Thread(target=self.warn_plain, daemon=True).start()
                if brain_local(self.cfg):
                    brain_idle = float(self.cfg.get("brain_idle_s") or 0)
                    p = BRAIN["proc"]
                    if brain_idle and time.time() - self.last_chat > brain_idle and p is not None and p.poll() is None:
                        brain_sleep()   # no chat for brain_idle_s: the brain this computer started stops; the next chat wakes it
                    elif (self.cfg.get("brain_card_when_ready") and STATS.get("brain_on") == "the processor" and p is not None and p.poll() is None
                          and time.time() - self.last_chat > 120 and time.time() - STATS.get("card_try_at", 0) > 600
                          and not getattr(getattr(self, "eng", None), "parked", False) and card_ready(STATS.get("gpu") or {})):
                        STATS.update(brain_on="moving to the graphics card", card_try_at=time.time())   # 120 s after a chat began (a reply runs at most 90 s), at most once in 10 min, only while the voice holds its own share
                        threading.Thread(target=lambda: (brain_sleep(), brain_wake(self.cfg)), daemon=True).start()
                    elif STATS.get("brain_state") != "waking":
                        STATS["brain_state"] = "awake" if brain_up() else "asleep"
                else:
                    STATS["brain_state"] = {"github": "online (GitHub Models)", "local": "not installed"}.get(self.cfg["brain"].get("mode"), "off")
                idle_park = float(self.cfg.get("idle_park_s") or 0)
                if (idle_park and self.eng.cbox is not None and not getattr(self.eng, "cpu_only", False) and not getattr(self.eng, "parked", False) and not q and not self.box.busy
                        and time.time() - getattr(self.eng, "last_acted", time.time()) > idle_park):
                    threading.Thread(target=self.eng.park, daemon=True).start()   # quiet for idle_park_s: the ship’s acted voice rests in RAM
                if first and self.cfg.get("greet_on_start") and st["verdict"] in ("slow", "stuck", "plain") and not self.quiet_now():
                    self.announce("Starting up. " + st["plain"], "high")   # his ask: context-aware initiation, plain words
                first = False
                last = st["verdict"]
            except Exception as e:
                STATS["errors"].append("monitor: " + repr(e)[:160])
            time.sleep(5)

    def gpu_watch_loop(self):
        """the watchdog (29 Nov 2026): the card read every 0.5 s while it has a line in flight or waiting (1 s on the
        processor, 5 s when quiet); voice_device decides and the engines switch; the processor copy sleeps after 10 minutes
        unused while it is on the card"""
        eng = self.box.eng
        if eng.cbox is None or getattr(eng, "cpu_only", False):   # nothing to watch: no card voice
            return
        while True:
            pace = 5.0
            try:
                active = eng.gpu_inflight_since is not None or self.box.q.qsize() > 0 or self.box.busy
                r = gpu_now()
                free = r.get("vram_free_mb")
                if (eng.mode == "gpu" and not getattr(eng, "parked", False) and free is not None and free < 450
                        and eng.gpu_inflight_since is None and eng.lock.acquire(blocking=False)):
                    try:   # hand back PyTorch's own idle cached workspace before blaming the card for being full
                        empty_card()
                    finally:
                        eng.lock.release()
                    r = gpu_now()
                    free = r.get("vram_free_mb")
                need = 3500 if getattr(eng, "parked", False) else 1000   # waking needs room for all of it; awake, a margin
                new = voice_device(eng.vstate, time.time(), free, active, eng.gpu_inflight_since is not None, need)
                if eng.vstate.get("manual") and new["mode"] == "gpu" and eng.mode == "cpu":
                    new["mode"] = "cpu"   # you moved it to the processor himself: it stays until you move it back
                if new.get("full_since") is not None and eng.cpu_cbox is None and STATS.get("cpu_voice") != "waking":
                    threading.Thread(target=eng.cpu_load, daemon=True).start()   # the 3 s count runs: the ship’s processor voice starts waking now
                eng.vstate.update(full_since=new.get("full_since"), free_since=new.get("free_since"),
                                  no_read_since=new.get("no_read_since"), no_read_count=new.get("no_read_count", 0),
                                  free_mb=free, total_mb=r.get("vram_total_mb"))
                if new["mode"] != eng.mode:
                    (eng.go_cpu if new["mode"] == "cpu" else eng.go_gpu)(new["reason"])
                    print("voice_device", json.dumps({"mode": new["mode"], "reason": new["reason"]}), flush=True)
                if eng.mode == "gpu" and eng.cpu_cbox is not None and time.time() - eng.cpu_used_at > 600:
                    eng.cpu_sleep()
                pace = 0.5 if (active or eng.vstate.get("full_since") is not None or eng.vstate.get("no_read_since") is not None) else 1.0 if eng.mode == "cpu" else 5.0
            except Exception as e:
                STATS["errors"].append("gpu watch: " + repr(e)[:160])
            time.sleep(pace)

    def warn_plain(self):
        """its plain Kokoro voice, straight to the speakers, not through the waiting queue"""
        wid = next(LINE_IDS)
        try:
            if self.eng.kokoro is None:
                return
            act(wid, ts=now_iso(), state="speaking", started=now_iso(), source="warning", out="speakers", voice="k:af_nicole",
                preview="Heads up, captain. The graphics card is too busy...", chars=137)
            s, sr = self.eng.kokoro.create("Heads up, captain. The graphics card is too busy, so my full voice is running slow. "
                                               "Close or lower a game, or some browser tabs, and I'll catch up.", voice="af_nicole", speed=1.0, lang="en-us")
            import numpy as np
            self.box.player.play(np.asarray(s, dtype=np.float32), sr, skip=threading.Event())   # through its own player: between two sounds, never over one
            act(wid, state="spoken")
        except Exception as e:
            STATS["errors"].append("warning: " + repr(e)[:160])
            act(wid, state="failed", error="warning: " + repr(e)[:120])

    def morning_loop(self):
        briefed = None
        while True:
            time.sleep(60)
            mb, today = self.cfg.get("morning_brief"), datetime.date.today().isoformat()
            if self.held and mb and briefed != today and not self.quiet_now() and datetime.datetime.now().strftime("%H:%M") >= mb:
                briefed, n, self.held = today, self.held, 0
                self.announce(f"Good morning, {{captain}}. [happy] Quiet hours are over. {n} notice{'s' if n != 1 else ''} came in while you slept.")

    def brain_call(self, messages, max_tokens):
        """one call to its brain, local or GitHub as config\\install.json says: (text, finish reason, completion tokens)"""
        b = self.cfg["brain"]
        if b.get("mode") == "github":
            tok = github_token()
            if not tok:
                raise RuntimeError("no GitHub token yet: run SET-GITHUB-TOKEN.bat")
            url, model = b["github_url"], b["github_model"]
            headers = {"Content-Type": "application/json", "Accept": "application/vnd.github+json",
                       "Authorization": "Bearer " + tok, "X-GitHub-Api-Version": "2022-11-28"}
        elif b.get("mode") == "local":
            url, model, headers = b["url"], b.get("model") or "local", {"Content-Type": "application/json"}
        else:
            raise RuntimeError("the brain is off (brain mode none in config\\install.json)")
        body = {"model": model, "messages": messages, "max_tokens": int(max_tokens), "temperature": float(b.get("temperature") or 0.9)}
        if b.get("mode") == "local":
            body["repeat_penalty"] = 1.15   # against the loops a 3B brain falls into
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
        j = json.loads(urllib.request.urlopen(req, timeout=90).read())
        c = j["choices"][0]
        return str(c["message"]["content"]).strip(), c.get("finish_reason"), (j.get("usage") or {}).get("completion_tokens")

    def turn(self, msg, from_page=True):
        """one turn with its brain through nicole_core: its seed, the box's action, the check, and the performer when voice
        play is opted in; config brain_helpers false keeps the plain persona chat (ask_brain)"""
        if self.cfg.get("brain_helpers") is False:
            return {"reply": self.ask_brain(msg), "missed": [], "note": "", "acted": False, "ran_long": False, "tokens": None}
        return core.nicole_turn(msg, self.chat if from_page else None, self.brain_call, self.cfg, from_page=from_page, fill=self.fmt,
                                status=self.status_text, set_config=self.set_config)

    def status_text(self):
        return (str(STATS.get("plain") or "") + " " + now_line(self)).strip()

    def request(self, who, text, priority="normal", body=None):
        """a chat's request: its brain says it in its own words (a fresh context, never the page's chat), and it is spoken
        through announce, so quiet hours and the repeat guard apply as for any notice"""
        try:
            self.last_chat = time.time()
            if brain_local(self.cfg) and not brain_up():
                brain_wake(self.cfg)
            out = self.turn(core.request_turn(who, text, self.fmt("{captain}")), from_page=False)   # one wording with the chat lab
            style = {k: v for k, v in (body or {}).items() if k in ("mood", "intensity", "pause_ms", "alarm", "temperature")}
            style["source"], style["cap"] = "request", 1200
            fr = dict((body or {}).get("frame") or {}) if isinstance((body or {}).get("frame"), dict) else {}
            fr.setdefault("chat", who)   # the frame names at least the chat it came from
            style["frame"] = fr
            r = self.announce(out["reply"], priority, None, True, style)
            act(r.get("id"), modules=out.get("modules"), left_out=out.get("left_out"))   # what its prompt carried, for Activity
            return r
        except Exception as e:
            STATS["errors"].append("request: " + repr(e)[:160])
            act(next(LINE_IDS), ts=now_iso(), state="failed", source="request", out="speakers", preview=str(text)[:50], error="the brain: " + repr(e)[:100])
            try:   # its brain failed: the message itself, plainly, so it still reaches the captain
                fr = dict((body or {}).get("frame") or {}) if isinstance((body or {}).get("frame"), dict) else {}
                fr.setdefault("chat", who)
                return self.announce(core.plain_message(text), priority, None, True, {"frame": fr, "source": "request", "cap": 1200})
            except Exception as e2:
                STATS["errors"].append("request fallback: " + repr(e2)[:160])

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
PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Ship's Computer</title><style>
:root{color-scheme:dark}
body{margin:0;padding:12px;background:#141412;color:#e8e6dc;font:14px/1.4 system-ui,"Segoe UI",sans-serif}
textarea,select,button,input{font:inherit;color:inherit;background:#1f1f1d;border:1px solid #55534a;border-radius:8px;padding:8px}
textarea{width:100%;box-sizing:border-box;height:84px;resize:vertical}.row{display:flex;gap:8px;margin-top:8px;flex-wrap:wrap;align-items:flex-end}
select{flex:1;min-width:140px}button{cursor:pointer}button:hover{border-color:#8a877c}#st{margin-top:8px;color:#9c9a92;font-size:12px}
body{font-size:clamp(14px,calc(9px + .35vw),16px)}
.wrap{display:grid;grid-template-columns:minmax(0,1fr);gap:12px;max-width:1400px;margin:0 auto;align-items:start}
@media(min-width:960px){.wrap{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}}
.rc #acts{max-height:clamp(260px,50vh,620px)}#log{max-height:clamp(160px,38vh,560px)!important}
@media(min-width:1500px){.wrap{grid-template-columns:minmax(0,1fr) minmax(0,2fr);max-width:2600px}
 .rc{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:12px;align-items:start}
 .rc #acts{max-height:calc(100vh - 96px)}}
.card{border:1px solid #55534a;border-radius:10px;padding:10px 12px;background:#181816;margin-bottom:12px}
h3{margin:0 0 6px;font-weight:500;font-size:15px}.small{font-size:12px;color:#9c9a92}
.meter{height:8px;background:#2a2a27;border-radius:4px;overflow:hidden;margin:2px 0 6px}.meter>i{display:block;height:100%;width:0;background:#4da6ff}
.tabhide{display:none!important}#tabs button[aria-selected="true"]{border-color:#9b5de5;color:#e8e6dc}#tabs button.off{opacity:.45}#tabs button.missing::after{content:" \u25cf not installed";color:#ff4d4d;font-size:11px}body:not([data-tab="core"]) .wrap,body:not([data-tab="core"]) .rc{grid-template-columns:minmax(0,1fr)!important}body:not([data-tab="core"]) .rB{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:0 12px;align-items:start}.kv{display:grid;grid-template-columns:auto minmax(0,1fr);gap:3px 10px;font-size:13px;margin-top:4px}.kv b{font-weight:500;color:#c2c0b6}
label.f{display:flex;flex-direction:column;gap:3px;flex:1;min-width:130px;font-size:12px;color:#9c9a92}label.f select{min-width:0;width:100%}
table{width:100%;border-collapse:collapse;font-size:12px}td{padding:3px 4px;border-top:1px solid #2e2d29;vertical-align:top;overflow-wrap:anywhere}
#acts{max-height:300px;overflow:auto}#acts td:nth-child(-n+3){white-space:nowrap}#log:empty{min-height:48px}.vb{max-width:2600px;margin:0 auto 12px;padding:14px 18px;border-radius:10px;font-size:clamp(16px,calc(10px + .5vw),22px);font-weight:600;color:#fff}</style></head><body><div id="vbanner" class="vb" style="display:none"></div><div id="cpunote" class="card small" style="display:none;max-width:2600px;margin:0 auto 12px"></div><div id="where" class="vb" style="display:none;background:transparent;border:1px solid #555;padding:10px 14px"><div id="wchips" style="display:flex;gap:10px;flex-wrap:wrap;align-items:center"></div><div class="small" style="margin-top:6px">Colours show where it runs: purple = the graphics card \u00b7 teal = the processor, by your choice or set up that way \u00b7 orange = the processor because the card is full, or the AMD card did not answer</div></div><div id="tabs" role="tablist" style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;max-width:2600px;margin:0 auto 12px"><button role="tab" data-tab="core">Core</button><button role="tab" data-tab="sounds">Sounds</button><button role="tab" data-tab="brain">Brain</button><button role="tab" data-tab="elite">Elite</button><span id="tabs_st" class="small" role="status"></span></div><div class="wrap"><div>
<div class="card" data-tab="core"><h3>How Z is doing</h3><div id="conn" class="small" role="status" aria-live="polite">connecting...</div>
<div id="diag" style="margin:6px 0 4px">checking how Z is doing...</div><div id="now" style="margin:4px 0 8px"></div>
<div class="small">Graphics card memory: <span id="gpuT"></span></div><div class="meter"><i id="gpuM"></i></div>
<div class="small">Memory (RAM): <span id="ramT"></span></div><div class="meter"><i id="ramM"></i></div>
<div class="small">Pagefile (memory borrowed from disk): <span id="pfT"></span></div><div class="meter"><i id="pfM"></i></div>
<div class="kv"><b>The ship’s voice</b><span id="voiceS"></span><b>Its brain (the small AI that writes its replies)</b><span id="brainS"></span><b>Saved lines</b><span id="cacheS"></span></div>
<div class="row"><button id="rep">Copy diagnostic report</button></div></div>
<div class="card" data-tab="core"><h3>Say it word for word <span class="small">it says exactly what you type</span></h3>
<textarea id="t" placeholder="Type a line, Enter to speak (Shift+Enter for a new line)"></textarea>
<div class="row" id="tagrow" style="flex-wrap:wrap;gap:4px;align-items:center"><span class="small">Add:</span></div>
<div class="small">A tag goes in where your cursor is, replacing anything highlighted. Tags that touch blend into one take; a space between gives each its own beat.</div>
<div class="row"><select id="v"></select>
<label title="Direct lines only. Approximate sounds for English voices. Type text in the selected language.">Pronunciation
<select id="speechLang" autocomplete="off"><option value="">As written</option><option value="la">Latin · Church</option><option value="la-classical">Latin · Classical</option><option value="el">Modern Greek</option><option value="exact">Exact · local list only</option></select></label>
<button id="go">Speak</button><button id="sk">Skip</button><button id="pz" title="pause it on your speakers: Resume carries on from the same point">Pause</button></div>
<div class="row"><label class="f">Whisper<select id="wh"><option value="off">off</option><option value="on">on</option><option value="quiet">in quiet hours</option></select></label>
<label class="f">Mood<select id="mo"><option value="">none</option></select></label>
<label class="f">Strength<select id="in"><option value="1">1, a touch</option><option value="2">2, every sentence</option><option value="3">3, all out</option></select></label></div>
<div id="mo_st" class="small" role="status" aria-live="polite" style="margin-top:4px"></div>
<div class="row"><label class="f">Pause after each sentence<select id="pa"><option value="0">none</option><option value="250">0.25 s</option><option value="500">0.5 s</option><option value="1000">1 s</option><option value="2000">2 s</option></select></label>
<label class="f">Variety in its voice<select id="va"><option value="0.5">steady</option><option value="0" selected>its normal</option><option value="1.0">lively</option></select></label>
<label class="f">Alarm before the line<select id="al"><option value="">none</option><option value="default">its alarm sound</option><option value="warm">warm</option><option value="deep">deep</option><option value="pulse">pulse</option><option value="bells">bells</option></select></label></div>
<div class="row"><label style="display:flex;gap:6px;align-items:center"><input type="checkbox" id="ca" style="width:auto"> Casual pace (longer stretches, fewer pauses)</label></div>
<div id="st">loading voices</div></div>
<div class="card" data-tab="brain"><h3>Ask Z <span class="small">it understands, answers, does things, and can play with the ship’s voice</span></h3><div id="log" style="max-height:300px;overflow:auto;border:1px solid #55534a;border-radius:8px;padding:8px;font-size:13px"></div>
<div class="row"><input id="ci" style="flex:1;font:inherit;color:inherit;background:#1f1f1d;border:1px solid #55534a;border-radius:8px;padding:8px" placeholder="Ask it anything, or ask it to play: a long uuuuhm, a sigh, a whisper..."><button id="cs">Send</button></div>
<div class="small" style="margin-top:6px">Whisper and Mood here are for its chat replies only, said at its casual pace. The word-for-word box in the Core tab has its own; Strength comes from that box.</div><div class="row"><label class="f">Whisper<select id="cwh"><option value="off">off</option><option value="on">on</option><option value="quiet">in quiet hours</option></select></label><label class="f">Mood<select id="cmo"><option value="">none</option></select></label></div><div id="cmo_st" class="small" role="status" aria-live="polite" style="margin-top:4px"></div><div id="chat_st" class="small" role="status" aria-live="polite" style="margin-top:6px"></div></div>
</div><div class="rc"><div class="rA">
<div class="card" data-tab="core"><h3>What it has said, and what is waiting</h3><div id="acts" class="small">no lines yet</div><div id="acts_st" class="small" style="margin-top:4px"></div></div></div><div class="rB">
<div class="card" data-tab="core"><h3>Core settings <span class="small">saved automatically; changes apply at once</span></h3>
<div class="row"><label class="f">The ship’s voice for notices (alerts it reads out for you) and chat<select id="c_voice"></select></label></div>
<div class="row"><label class="f">Quiet hours from<select id="c_qa"></select></label><label class="f">until<select id="c_qb"></select></label></div>
<div class="row"><label class="f">In quiet hours, notices are<select id="c_quiet_mode"></select></label></div>
<div class="row"><label class="f">Do not repeat the same notice within<select id="c_cooldown_s"></select></label></div>
<div class="row"><label class="f">The ship’s voice sleeps after<select id="c_idle_park_s"></select></label></div>
<div class="row"><label class="f">Who-said-it frame (before a chat\u2019s request)<select id="c_frame"></select></label></div>
<div class="row"><label class="f">Keep on disk (its history and this page’s choices; off by default)<select id="c_keep_on_disk"></select></label></div>
<div class="small">Text history (with Keep on disk): logs\\history in its folder (its lines and chat, one file a day) and config\\page.json. Completed audio pieces are saved in clips-generated with a short text preview in index.jsonl, even with history off. Older recordings move to its history folder when the size limit is reached. Its settings above are always saved.</div><div class="row" id="folders"><button data-open="generated">📂 Saved clips</button><button data-open="cache">📂 The voice cache</button><span id="clips_sz" class="small"></span></div>
<div id="cst" class="small cardst" role="status" style="margin-top:6px"></div></div>
<div class="card" data-tab="core"><h3>Voice controls</h3>
<div class="row"><button data-a="park">Put the ship’s voice to sleep now (frees memory)</button><button data-a="wake">Wake the ship’s voice now</button></div>
<div class="row"><button data-a="test_line">Test line</button><button data-a="cache_clear">Forget saved lines</button></div>
<div class="row gpuonly"><button data-a="voice_cpu">Move the ship’s voice to the processor</button><button data-a="voice_gpu">Back to the graphics card</button></div>
<div id="kst" class="small cardst" role="status" style="margin-top:6px"></div></div>
<div class="card" data-tab="core" id="parts_card"><h3>Parts <span class="small">switch a part off to grey its tab; a part that is not installed shows a red mark</span></h3>
<div class="row"><label><input type="checkbox" id="part_sounds" style="width:auto"> Sounds</label> <label><input type="checkbox" id="part_brain" style="width:auto"> Brain</label> <label><input type="checkbox" id="part_elite" style="width:auto"> Elite</label></div>
<div id="parts_st" class="small cardst" role="status" style="margin-top:6px"></div></div>
<div class="card" data-tab="sounds"><h3>Alarm and processor sound</h3>
<div class="row"><label class="f">Alarm sound<select id="c_alarm_sound"></select></label><button id="b_alarm">Test alarm</button></div>
<div class="row"><label class="f">Its processor sound (before a line in the ship’s processor voice)<select id="c_cpu_sound"></select></label><button id="b_cpusnd">Test it</button></div>
<div class="small" id="amdvoicenote" style="display:none;border:1px solid #9f1239;border-radius:8px;padding:8px;margin-top:8px">The ship’s voice on the AMD card (experimental): this install runs the ship’s acted voice on an AMD Radeon RX 6800 or 6900 series card (RDNA2), through AMD\u2019s ROCm build of PyTorch. It is untested on a real AMD card. If it sounds wrong, crackles or is slower than the processor, reinstall with -Voice acted to run it on the processor; if the card stops answering, it falls back to the processor by itself. AMD-TESTING.md in its folder lists the checks a tester can run.</div>
<div id="snd_st" class="small cardst" role="status" style="margin-top:6px"></div></div>
<div class="card" data-tab="brain"><h3>Brain settings <span class="small">saved automatically; changes apply at once</span></h3>
<div class="row"><label class="f">Its brain runs on<select id="c_brain_gpu_layers"></select></label><button id="b_brainrs">Restart its brain now</button></div>
<div class="row"><label class="f">Move its brain onto the graphics card when it has room<select id="c_brain_card_when_ready"></select></label></div>
<div class="small" id="amdnote" style="display:none;border:1px solid #9f1239;border-radius:8px;padding:8px;margin-top:8px">Its brain on an AMD card: this install found an AMD card and uses llama.cpp\u2019s Vulkan build for its brain. This setting is meant for AMD cards only. It could be tested only on an NVIDIA RTX card (Vulkan runs there too), never on an AMD card, so if its brain is slow or stops, set it back to the processor. On a PC with a built-in graphics chip as well, logs\\brain.log says which device Vulkan used.</div>
<div class="row"><label class="f">Its brain sleeps after<select id="c_brain_idle_s"></select></label></div>
<div class="row"><label class="f">Reply length (longer replies take longer)<select id="c_reply_tokens"></select></label></div>
<div class="row vp" style="display:none"><label class="f">Its own sounds (sighs and uhms it adds itself; the voice-play opt-in)<select id="c_delivery"></select></label></div>
<div class="small" id="budget" style="margin-top:6px">working memory: loading\u2026</div>
<div class="row"><button data-a="brain_sleep">Put its brain to sleep</button><button data-a="brain_wake">Wake its brain</button></div>
<div id="brn_st" class="small cardst" role="status" style="margin-top:6px"></div></div>
<div class="card" data-tab="elite" id="elite_card"><h3>Elite Dangerous <span class="small">Elite Observatory Core speaks its notices through the ship’s computer</span></h3>
<div id="elite_info" class="small">checking for the Observatory plugin…</div>
<div class="row" style="margin-top:6px"><button data-open="callouts">📂 The callouts folder</button></div>
<div id="elite_st" class="small cardst" role="status" style="margin-top:6px"></div></div>
<div class="card" data-tab="brain" id="gvcard" style="display:none"><h3>Guest voices <span class="small">now and then another voice says a playful line and gives its name; Z tells you who it was; no new guests in quiet hours</span></h3>
<div class="row"><label class="f">Guest voices in its play<select id="c_guest_level"></select></label><label class="f">Guest volume<select id="c_guest_volume"></select></label></div>
<div id="guests" class="small">no guest has played yet</div><div id="gst_st" class="small cardst" role="status" style="margin-top:6px"></div></div>
<div class="card" data-tab="core"><h3>Opt-ins <span class="small">off unless you choose them; turning one off removes nothing</span></h3>
<div class="row"><label style="display:flex;gap:6px;align-items:center"><input type="checkbox" id="op_voice_play" style="width:auto"> The ship’s voice-play library: the sound palette, the performer and the Sound lab</label></div>
<div class="row"><label style="display:flex;gap:6px;align-items:center"><input type="checkbox" id="op_seed_stash" style="width:auto"> The Seed Stash: a starter for small local models</label></div>
<div class="row"><label style="display:flex;gap:6px;align-items:center"><input type="checkbox" id="op_guest_voices" style="width:auto"> Guest voices in play: another voice may say a play line, then names itself</label></div>
<div class="small">Try it plain first, then add one at a time, so you notice what each one changes. OPT-INS.bat sets the same switches.</div>
<div id="ost" class="small" style="margin-top:6px"></div></div>
<div class="card vp" data-tab="sounds" id="labcard" style="display:none"><h3>Sound lab <span class="small">hear each of its sounds; keep the good ones in nicole\\SOUNDS.md (the voice-play opt-in)</span></h3>
<div id="labb" class="row"></div>
<div class="row"><button data-try="off">Test line with sounds: none</button><button data-try="a little">a little</button><button data-try="a lot">a lot</button></div>
<div id="lst" class="small" style="margin-top:6px"></div></div>
</div></div></div>
<script>
const $=id=>document.getElementById(id), st=$('st');
function chatSt(t){st.textContent=t;const c=$('chat_st');if(c)c.textContent=t}   // the Ask card shows its own state too
const LS={get(k,d){try{const v=localStorage.getItem('nicole.'+k);return v===null?d:JSON.parse(v)}catch(e){return d}},set(k,v){try{localStorage.setItem('nicole.'+k,JSON.stringify(v))}catch(e){}}};
async function post(url,body){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});let j={};try{j=await r.json()}catch(e){j={error:'the reply was not readable ('+r.status+')'}}return {ok:r.ok,status:r.status,j}}
const hms=iso=>iso?String(iso).slice(11,19):'';
fetch('/voices').then(r=>r.json()).then(j=>{for(const v of j.voices){const o=document.createElement('option');o.value=o.textContent=v;$('v').appendChild(o)}$('v').value=j.default;fetch('/config').then(r=>r.ok?r.json():null).then(c=>{const want=c&&c.config&&c.config.voice;if(want&&[...$('v').options].some(o=>o.value===want))$('v').value=want}).catch(()=>{st.textContent+=' - its saved voice choice could not be read'});st.textContent=j.voices.length+' voices'}).catch(()=>{st.textContent='its voices could not be loaded: the ship\u2019s computer did not answer'});
const SR=['wh','mo','in','pa','va','al'];
function restore(){for(const k of SR){const v=LS.get(k,null);if(v!==null)$(k).value=v}$('ca').checked=!!LS.get('ca',false)}
for(const k of SR)$(k).addEventListener('change',()=>LS.set(k,$(k).value)); $('ca').addEventListener('change',()=>LS.set('ca',$('ca').checked));
function style(){return {whisper:$('wh').value,mood:$('mo').value,intensity:+$('in').value,pause_ms:+$('pa').value,temperature:+$('va').value,casual:$('ca').checked,alarm:$('al').value}}
function putTag(s){const x=$('t');const a=(x.selectionStart==null)?x.value.length:x.selectionStart,b=(x.selectionEnd==null)?a:x.selectionEnd;x.setRangeText(s,a,b,'end');x.focus();x.dispatchEvent(new Event('input'))}
for(const[tg,d]of [['laugh','a laugh'],['chuckle','a chuckle'],['gasp','a gasp'],['sigh','a sigh'],['groan','a groan'],['clear throat','a throat-clear'],['angry','mood: angry'],['fear','mood: fear'],['happy','mood: happy'],['surprised','mood: surprised'],['dramatic','mood: dramatic'],['sarcastic','mood: sarcastic'],['crying','mood: crying'],['whispering','whisper the rest of the line'],[' ','a space: tags with a space between get a beat each']]){
 const b=document.createElement('button');b.type='button';b.textContent=tg===' '?'space':'['+tg+']';b.style.cssText='padding:2px 7px;font-size:12px';
 b.title=tg===' '?'Add a space where your cursor is: tags with a space between get a beat each; tags that touch blend into one take.':'Add ['+tg+'] where your cursor is ('+d+'), replacing anything highlighted.';
 b.addEventListener('mousedown',e=>e.preventDefault());b.onclick=()=>putTag(tg===' '?' ':'['+tg+']');$('tagrow').appendChild(b)}
async function moodLine(){let j=null,err='';try{const r=await fetch('/mood');if(r.ok)j=await r.json();else{err='the ship’s computer gave an error ('+r.status+')';$('mo_st').textContent='Mood heads-up: '+err+'.'}}catch(e){err='the ship’s computer does not answer ('+e.message+')';$('mo_st').textContent='Mood heads-up: '+err+'.'}
 const one=(sel,st,what)=>{const m=$(sel).value;if(!m)return 'No mood: '+what+' is said plainly.';
  if(m!=='auto')return 'Mood «'+m+'», strength '+st+': '+(st==1?'one ['+m+'] tag at the start.':st==2?'a ['+m+'] tag before every sentence.':'a tag before every sentence, and full stops become exclamation marks.');
  if(!j)return 'Auto: the ship’s computer does not answer, so it cannot say who picks.';
  let s='Auto, now: '+(j.next==='its brain'?'its brain is awake on '+j.on+', so the brain picks a mood for each sentence (it may mix two, like fear with a touch of angry).':(j.mode==='local'?'its brain is asleep, so simple built-in word rules pick. The brain is not woken for this; once awake, the brain picks.':j.mode==='github'?'its brain is online (GitHub), so simple built-in word rules pick: your lines are never sent online just to pick a mood.':'its brain is off, so simple built-in word rules pick.'));
  if(j.card_when_ready)s+=' Moving to the graphics card: '+(j.card_ready?'the card has room now.':'waiting for room on the card ('+(j.card_free_mb==null?'?':(j.card_free_mb/1024).toFixed(1))+' GB free, needs 3.5).');
  const L=j.last||{};if(L.at)s+=' Last pick at '+L.at+', by '+L.who+': '+(L.picks||[]).join(', ')+(L.repeats?('; said '+L.repeats+'× today already, so '+L.repeats+' step'+(L.repeats>1?'s':'')+' stronger'):'')+'.';
  return s};
 $('mo_st').textContent=one('mo',+$('in').value,'what you type here')+(err?' (Heads-up: '+err+'.)':'');$('cmo_st').textContent=one('cmo',+$('in').value,'its chat reply')}
for(const id of ['mo','in','cmo'])$(id).addEventListener('change',moodLine);setInterval(moodLine,5000);setTimeout(moodLine,800);
const TIPS={t:'Type exactly what it should say. Enter speaks it, Shift+Enter starts a new line. Tags like [laugh] or [whispering] are acted, never read out.',
 v:'Which voice says the line.',go:'Speak the line now.',sk:'Skip the line it is saying now.',
 wh:'Whisper the line: always, never, or only in quiet hours.',
 mo:'How it acts the line you type in this box. «auto» lets its local brain pick for each sentence; simple built-in word rules pick while it sleeps or when the brain is online, so typed lines are never sent online for this. Its chat replies have their own Mood in the Brain tab.',
 in:'How strongly the mood shows: 1 puts one mood tag at the start, 2 one before every sentence, 3 that plus exclamation marks. In Auto, a line said again today gets one step stronger by itself.',
 pa:'A short silence after each sentence.',va:'How much its voice moves: steady, its normal, or lively.',al:'A sound played just before the line, to get attention.',
 ca:'Casual pace: sentences joined into longer stretches with fewer pauses, good for chatty lines. At most two tags go in one stretch, so lines with many tags do not stumble or stop early.',
 rep:'Copy a report of how the box is doing, to paste somewhere when something is wrong.',
 ci:'Ask or tell it anything. It answers out loud and can play with its voice: a long uuuuhm, a sigh, a whisper.',cs:'Send your message.',
 cwh:'Whisper its chat replies: always, never, or only in quiet hours.',cmo:'How it acts its own chat replies. «auto» lets its brain pick for each sentence. Separate from the Core box’s Mood.',
 c_voice:'Which voice reads notices and alerts to you.',c_qa:'Quiet hours start: from this time it keeps it down.',c_qb:'Quiet hours end.',
 c_quiet_mode:'What happens to notices in quiet hours: held for the morning, whispered, or kept silent.',c_cooldown_s:'It will not repeat the same notice within this time.',
 c_idle_park_s:'After this long without speaking, its voice sleeps to free memory. It wakes by itself for the next line.',
 c_frame:'What it says before a message another program sends: who it is from, then the message.',c_keep_on_disk:'Keep its history and this page’s choices on disk between restarts.',
 part_sounds:'Turn the Sounds part on or off. Off greys its tab.',part_brain:'Turn the Brain part (the small AI that writes its replies) on or off. Off greys its tab.',part_elite:'Turn the Elite part (game callouts) on or off. Off greys its tab.',
 c_alarm_sound:'The alarm sound played before an urgent line.',b_alarm:'Play the alarm sound once, to hear it.',
 c_cpu_sound:'The short sound before a line in its slower backup voice, used when the voice runs without the graphics card.',b_cpusnd:'Play that sound once.',
 c_brain_gpu_layers:'Where its brain runs: the processor (slower, leaves the card to the voice) or the graphics card (faster, uses about 2.5 GB of graphics memory).',
 c_brain_card_when_ready:'On: once the graphics card has 3.5 GB of graphics memory free while the voice is awake, its brain moves onto it by itself with a short restart, never during a reply. Off: it stays where «Its brain runs on» says; turning it off takes effect at the brain’s next restart.',
 b_brainrs:'Restart its brain now, so a new setting takes effect.',c_brain_idle_s:'After this long without a chat, its brain sleeps to free memory. It wakes when you next ask it something.',
 c_reply_tokens:'How long its chat replies may be. Longer replies take longer to make.',
 c_delivery:'Little sounds (sighs, uhms) it adds to its own chat replies by itself. Separate from Mood, which sets how a whole line is acted.',
 c_guest_level:'How other voices may join in when it plays with its voice.',c_guest_volume:'How loud guest voices are.',co_f:'Callout priority, 01 to 10: 10 plays first; «from file» keeps the callout’s own rank.'};
for(const[k,v]of Object.entries(TIPS)){const e=$(k);if(e&&!e.title){e.title=v;const l=e.closest('label');if(l&&!l.title)l.title=v}}
const TIPQ={'[data-tab="core"][role="tab"]':'Speaking, what it has said, and its main settings.','[data-tab="sounds"][role="tab"]':'Its alarm and processor sounds.',
 '[data-tab="brain"][role="tab"]':'Chat with it, and its brain’s settings.','[data-tab="elite"][role="tab"]':'Game callouts for Elite Dangerous.',
 '[data-open="generated"]':'Open the folder of every line it has made (saved clips).','[data-open="cache"]':'Open the folder of saved lines it replays instead of making again.',
 '[data-open="callouts"]':'Open the folder of its game callouts.',
 '[data-a="park"]':'Put its voice to sleep now to free memory. It wakes by itself for the next line.','[data-a="wake"]':'Wake its voice now, so the next line starts at once.',
 '[data-a="voice_cpu"]':'Move its voice off the graphics card onto the processor (slower, frees the card).','[data-a="voice_gpu"]':'Move its voice back onto the graphics card (faster).',
 '[data-a="test_line"]':'Say a short test line.','[data-a="cache_clear"]':'Forget the saved lines; it makes them again as it speaks.','[data-a="brain_sleep"]':'Put its brain to sleep now to free memory.',
 '[data-a="brain_wake"]':'Wake its brain now, so its next reply (and Auto mood) uses it at once.','[data-try="off"]':'A test reply with none of its own little sounds.','[data-try="a little"]':'A test reply with a few of its own sounds.',
 '[data-try="a lot"]':'A test reply with lots of its own sounds.'};
function tipAll(){for(const[q,v]of Object.entries(TIPQ))for(const e of document.querySelectorAll(q))if(!e.title)e.title=v;
 for(const e of document.querySelectorAll('#co_list select'))if(!e.title)e.title='This callout’s priority: 10 plays first; «from file» keeps its own rank.';
 for(const e of document.querySelectorAll('button[data-sb]'))if(!e.title)e.title='Play «'+e.textContent.trim()+'» on your speakers. Its border shows it waiting, playing, and done.';
 for(const e of document.querySelectorAll('#guests button')){const x=e.textContent.trim();if(!e.title&&(x==='Approve'||x==='Block'))e.title=x==='Approve'?'Approve: this guest voice may play.':'Block: this guest voice will not play.'}
 for(const e of document.querySelectorAll('button,select,input,textarea'))if(!e.title){const l=e.closest('label');const x=(l?l.textContent:e.textContent||e.placeholder||'').trim().split(' ').filter(Boolean).join(' ');if(x)e.title=x}}
tipAll();new MutationObserver(()=>tipAll()).observe(document.body,{childList:true,subtree:true});
async function say(){const text=$('t').value.trim(); if(!text){st.textContent='Type a line first';return}
 const line=Object.assign({voice:$('v').value,text},style());
 if($('speechLang').value)line.language=$('speechLang').value;
 const r=await fetch('/say',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(line)});
 const j=await r.json(); st.textContent=r.ok?('queued'+(j.id?' as line '+j.id:'')+', '+j.queued+' waiting'):('refused: '+(j.error||r.status)); if(r.ok)$('t').value=''; acts()}
let KEEP='off',PAUSED=false,LIVEHELD=false,PLID=null;const PL=new Audio(),POS={};   // one player for every replay: one voice at a time
$('go').onclick=say; $('sk').onclick=()=>{plStop();LIVEHELD=false;post('/skip',{}).then(()=>{st.textContent='skipped: the line\u2019s \u293c rest button says the rest';acts()})};
$('pz').onclick=()=>{LIVEHELD=false;post(PAUSED?'/resume':'/pause',{out:'speakers'}).then(()=>{st.textContent=PAUSED?'carrying on':'paused, its place kept';diag()})};
$('t').addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();say()}});
let downSince=null;
function meter(id,frac,warn){const m=$(id);frac=Math.max(0,Math.min(1,frac||0));m.style.width=(frac*100).toFixed(0)+'%';m.style.background=frac>=warn?'#ff4d4d':frac>=warn-0.1?'#ffb84d':'#4da6ff'}
function dot(color,text){const c=$('conn');c.textContent='';const s=document.createElement('span');s.style.color=color;s.textContent='● ';c.appendChild(s);c.appendChild(document.createTextNode(text))}
function vbanner(v){const b=$('vbanner'),n=$('cpunote');if(!b)return;if(!v||!v.mode){b.style.display='none';return}b.style.display='';
 for(const e of document.querySelectorAll('.gpuonly'))e.style.display=v.cpu_only?'none':'';
 const mb=(v.free_mb!=null&&v.total_mb)?' ('+v.free_mb+' of '+v.total_mb+' MB free)':'';
 if(v.cpu_only){b.style.background=v.by_design?'#0f766e':'#b85e0d';b.textContent=v.acted?(v.fell_back?'Processor voice: '+v.reason+'. Slower than the card, and the ship’s real voice; AMD-TESTING.md in its folder lists the checks.':'Processor voice: this PC runs the ship’s acted voice on the processor, set up this way at install. Slower than a graphics card, and the ship’s real voice.'):(v.by_design?'Processor voice: '+v.reason+', so it speaks with the ship’s plain voice on the processor. Nothing is wrong.':'Processor voice: '+v.reason+', so it speaks with the ship’s plain voice on the processor.');
  let seen=false;try{seen=localStorage.getItem('nicole.cpunote')==='1'}catch(e){}
  if(n&&v.by_design&&!seen&&n.style.display==='none'){n.style.display='';n.textContent='';n.appendChild(document.createTextNode(v.acted?'First run on this PC: the ship’s acted voice runs on the processor here, set up this way at install. It is slower than on a graphics card, and it is the ship’s real voice. The banner stays teal, and that is expected. ':'First run on this PC: the ship’s acted voice (Chatterbox) needs an NVIDIA graphics card with about 3.5 GB free, or a processor install of it, so here it speaks with Kokoro\u2019s Nicole on the processor. The banner stays teal, and that is expected. '));
   const x=document.createElement('button');x.textContent='Got it';x.onclick=()=>{try{localStorage.setItem('nicole.cpunote','1')}catch(e){}n.style.display='none'};n.appendChild(x)}
  return}
 if(n)n.style.display='none';
 if(v.mode==='cpu'){b.style.background=v.manual?'#0f766e':'#b85e0d';b.textContent=v.manual?'Processor voice: you moved it to the processor'+mb+'. It stays there, slower, with its CPU sound first, until you press Back to the graphics card.':'Processor voice: the graphics card is full'+mb+'. It speaks on the processor, slower, with its CPU sound first.'+(v.reason?' Why: '+v.reason+'.':'')}
 else if(v.full_for>0){b.style.background='#b85e0d';b.textContent='Switching: the graphics card is full'+mb+' while it speaks, '+v.full_for+' s of 3.'}
 else{b.style.background='#5a2a9c';b.textContent='Graphics card voice: it speaks on the graphics card'+mb+'.'+(v.cpu_voice==='awake'?' The ship’s processor voice stays loaded 10 more minutes, then unloads.':'')}}
function chip(color,text,act,label){const c=document.createElement('span');c.style.cssText='display:inline-flex;gap:8px;align-items:center;padding:6px 12px;border-radius:16px;color:#fff;font-weight:600;background:'+color;c.textContent=text;
 if(act){const b=document.createElement('button');b.textContent=label;b.style.cssText='font-size:12px;padding:2px 8px';b.onclick=()=>ctl(act,$('kst'));c.appendChild(b)}return c}
function whereStrip(j){const w=$('where'),c=$('wchips');if(!w||!c)return;c.textContent='';const v=j.voice_device||{};   // where it runs, at a glance: the words carry it, the colour adds to it
 if(!v.mode)return;
 if(!v.acted)c.appendChild(chip(v.by_design?'#0f766e':'#b85e0d','The ship’s voice: plain, on the processor'+(v.by_design?' (set up this way at install)':'')));
 else if(v.mode==='gpu')c.appendChild(chip(v.amd?'#9f1239':'#5a2a9c',v.amd?'The ship’s voice: acted, on the AMD card (experimental)':'The ship’s voice: acted, on the graphics card','voice_cpu','to the processor'));
 else if(v.fell_back)c.appendChild(chip('#b85e0d','The ship’s voice: acted, on the processor (the AMD card did not answer)'));
 else if(v.by_design)c.appendChild(chip('#0f766e','The ship’s voice: acted, on the processor (set up this way at install)'));
 else if(v.manual)c.appendChild(chip('#0f766e','The ship’s voice: acted, on the processor (your choice)','voice_gpu','back to the card'));
 else c.appendChild(chip('#b85e0d','The ship’s voice: acted, on the processor (the card is full)'));
 const bp=j.brain_place;c.appendChild(bp==='card'?chip('#5a2a9c','Its brain: on the graphics card'):bp==='amd-vulkan'?chip('#9f1239','Its brain: on the AMD card (experimental)'):chip('#0f766e','Its brain: on the processor'));
 w.style.display=''}
async function diag(){try{const j=await (await fetch('/diag')).json();downSince=null;vbanner(j.voice_device);whereStrip(j);
 dot('#2aff8a','answering, '+hms(j.answered_at)+(j.quiet_now?' · quiet hours now':''));
 const c={ready:'#2aff8a',slow:'#ffb84d',stuck:'#ff4d4d',plain:'#4da6ff'}[j.verdict]||'#c2c0b6';
 const d=$('diag');d.textContent='';const b=document.createElement('b');b.style.color=c;b.textContent='● '+j.verdict+'  ';d.appendChild(b);d.appendChild(document.createTextNode(j.plain||''));
 if(j.minimum){const m=document.createElement('div');m.className='small';m.textContent=j.minimum;d.appendChild(m)}
 PAUSED=!!j.paused;$('pz').textContent=PAUSED?'Resume':'Pause';
 $('now').textContent=(PAUSED?'\u23f8 paused, its place kept: Resume carries on (after 5 min it carries on by itself) \u00b7 ':'')+(j.now||'');
 const g=j.gpu||{}; if(g.vram_total_mb){$('gpuT').textContent=g.vram_used_mb+' of '+g.vram_total_mb+' MB used'+(g.busy_pct==null?' (busy: no reading)':', '+g.busy_pct+'% busy');meter('gpuM',g.vram_used_mb/g.vram_total_mb,0.92)}else{$('gpuT').textContent=g.error||'no reading yet'}
 const m=j.ram||{}; if(m.ram_total_gb){$('ramT').textContent=m.ram_used_pct+'% used, '+m.ram_free_gb+' of '+m.ram_total_gb+' GB free';meter('ramM',m.ram_used_pct/100,0.92);
  $('pfT').textContent=m.commit_free_gb+' of '+m.commit_total_gb+' GB free';meter('pfM',1-m.commit_free_gb/m.commit_total_gb,0.92)}else{$('ramT').textContent=m.error||'no reading yet'}
 const vs={awake:'awake',parked:'asleep',waking:'waking'}[j.voice_state]||j.voice_state||'?';
 $('voiceS').textContent=vs+(j.voice_state==='parked'&&j.parked_at?' since '+hms(j.parked_at):'')+(j.last_park_s!=null?' · last rest took '+j.last_park_s+' s':'')+(j.last_wake_s!=null?' · last wake took '+j.last_wake_s+' s':'');
 $('brainS').textContent=(j.brain_state||'?')+', on the '+(j.brain_place==='card'?'graphics card':'processor')+(j.brain_state==='asleep'&&j.brain_slept_at?' · asleep since '+hms(j.brain_slept_at):'')+(j.last_brain_wake_s!=null?' · last wake took '+j.last_brain_wake_s+' s':'');
 $('cacheS').textContent=j.cache_files+' lines, '+j.cache_mb+' of '+j.cache_cap_mb+' MB · '+j.cache_hits+' replays and '+j.cache_saves+' saves since it started';
 }catch(e){if(!downSince)downSince=new Date();dot('#ff4d4d','the ship’s computer isn\u2019t answering (since '+downSince.toTimeString().slice(0,8)+'). Is it still running? Try starting it again.');$('diag').textContent='○ the ship’s computer is not answering'}}
diag(); setInterval(diag,2000);
$('rep').onclick=async()=>{const t=await (await fetch('/diag/report')).text();
 try{await navigator.clipboard.writeText(t);st.textContent='diagnostic report copied: paste it to whoever helps you'}
 catch(e){const a=document.createElement('textarea');a.value=t;document.body.appendChild(a);a.select();document.execCommand('copy');a.remove();st.textContent='diagnostic report copied'}};
function fmt(s){s=Math.floor(s||0);return Math.floor(s/60)+':'+String(s%60).padStart(2,'0')}
async function liveHold(on){try{if(on){if(!PAUSED){await post('/pause',{out:'speakers'});LIVEHELD=true}}
 else if(LIVEHELD){LIVEHELD=false;await post('/resume',{out:'speakers'})}}catch(e){$('kst').textContent='its live voice could not be held for the replay: the ship\u2019s computer did not answer'}}   // the ship’s live voice waits while a replay plays, then carries on
function plStop(){if(PLID!==null&&!PL.paused){POS[PLID]=PL.currentTime;PL.pause()}}
async function plPlay(id,fromStart){if(PLID===id&&!PL.paused){plStop();await liveHold(false);acts();return}
 plStop();if(PLID!==id){PLID=id;await new Promise(r=>{PL.onloadedmetadata=r;PL.onerror=r;PL.src='/clip/'+id+'.wav'})}
 if(PL.readyState>0)PL.currentTime=fromStart?0:(POS[id]||0);await liveHold(true);PL.play().catch(()=>{liveHold(false);st.textContent='this clip could not be played: its file is missing or unreadable'});acts()}
PL.onended=()=>{delete POS[PLID];liveHold(false);acts()};PL.onerror=()=>{liveHold(false);acts()};
function pageSave(){if(KEEP==='all')post('/page',{page:Object.assign({ca:$('ca').checked},Object.fromEntries(SR.map(k=>[k,$(k).value])))})}
for(const k of SR)$(k).addEventListener('change',pageSave);$('ca').addEventListener('change',pageSave);
$('c_keep_on_disk').addEventListener('change',()=>{KEEP=$('c_keep_on_disk').value;pageSave()});
const OPEN=new Set();
const SC={waiting:'#ffb84d',speaking:'#4da6ff',spoken:'#2aff8a',skipped:'#9c9a92',dropped:'#ff9a4d',failed:'#ff4d4d'};
const FROM={page:'you',chat:'chat',notice:'notice',warning:'warning',test:'test',line:'line',request:'request',reminder:'reminder',lab:'lab',rest:'rest of a line'};
async function acts(){try{const j=await (await fetch('/activity')).json();const box=$('acts');$('acts_st').textContent='';
 if(!j.lines.length){box.textContent='no lines yet';return}
 const t=document.createElement('table');
 for(const a of j.lines){const tr=t.insertRow();
  for(const c of [hms(a.ts),'#'+a.id,(FROM[a.source]||a.source||'')+' → '+(a.out||'')+(a.device?' · '+a.device:''),a.preview||''])tr.insertCell().textContent=c;
  const s=tr.insertCell();const b=document.createElement('b');b.style.color=SC[a.state]||'#c2c0b6';b.textContent=a.state;s.appendChild(b);
  let det='';if(a.first_audio_ms!=null)det+=' first sound '+(a.first_audio_ms/1000).toFixed(1)+' s';if(a.done_ms!=null)det+=', done '+(a.done_ms/1000).toFixed(1)+' s';if(a.error)det+=' · '+a.error;
  if(det)s.appendChild(document.createTextNode(det));
  tr.title=a.text||a.preview||'';tr.style.cursor='pointer';tr.onclick=()=>{OPEN.has(a.id)?OPEN.delete(a.id):OPEN.add(a.id);acts()};
  const pc=tr.insertCell();if(a.has_clip){const on=PLID===a.id&&!PL.paused,at=POS[a.id];const pb=document.createElement('button');pb.textContent=on?'\u23f8':(at?'\u25b6 '+fmt(at):'\u25b6');
   pb.title=on?'pause it: \u25b6 then carries on from here':(at?'carry on from '+fmt(at):'play it again here, in the page (the ship’s live voice waits meanwhile)');pb.style.padding='2px 8px';pb.onclick=e=>{e.stopPropagation();plPlay(a.id,false)};pc.appendChild(pb);
   if(at&&!on){const rb=document.createElement('button');rb.textContent='\u21ba';rb.title='from the start';rb.style.padding='2px 6px';rb.onclick=e=>{e.stopPropagation();plPlay(a.id,true)};pc.appendChild(rb)}}
  if(a.clip_path){const ob=document.createElement('button');ob.textContent='📂';ob.title='open its folder, this clip selected';ob.style.padding='2px 6px';ob.onclick=e=>{e.stopPropagation();post('/open',{id:a.id}).then(r=>{st.textContent=r.ok?('opened: '+r.j.opened):('could not open: '+(r.j.error||r.status))})};pc.appendChild(ob)}
  if(a.state==='skipped'&&(a.pieces||[]).some(p=>p.state!=='done')){const xb=document.createElement('button');xb.textContent='\u293c rest';xb.title='say the rest, from the sentence where it stopped';xb.style.padding='2px 6px';
   xb.onclick=e=>{e.stopPropagation();post('/say_rest',{id:a.id}).then(()=>{st.textContent='saying the rest of line '+a.id;acts()})};pc.appendChild(xb)}
  if(OPEN.has(a.id)){const d=t.insertRow().insertCell();d.colSpan=6;d.style.color='#e8e6dc';const ps=a.pieces||[];
   if(!ps.length)d.textContent=a.text||a.preview||'';
   ps.forEach((p,i)=>{const q=document.createElement('div');q.textContent=(i+1)+'. ['+(p.state||'')+(p.synth_ms!=null?', made in '+(p.synth_ms/1000).toFixed(1)+' s':'')+'] '+p.text;d.appendChild(q)})}}
 const sc=box.scrollTop;box.textContent='';box.appendChild(t);box.scrollTop=sc}catch(e){$('acts_st').textContent='the ship\u2019s computer did not answer: the list above may be old'}}
acts(); setInterval(acts,2000);
const TABS=['core','sounds','brain','elite'];let TAB='core';try{TAB=localStorage.getItem('shipscomputer.tab')||'core'}catch(e){TAB='core'}   // its four tabs
function showTab(t){if(!TABS.includes(t))t='core';TAB=t;document.body.dataset.tab=t;try{localStorage.setItem('shipscomputer.tab',t)}catch(e){}
 document.querySelectorAll('.card[data-tab]').forEach(c=>c.classList.toggle('tabhide',c.dataset.tab!==t));
 document.querySelectorAll('#tabs [data-tab]').forEach(b=>b.setAttribute('aria-selected',b.dataset.tab===t?'true':'false'));$('tabs_st').textContent=''}
async function parts(){try{const j=await (await fetch('/parts')).json();
 for(const p of ['sounds','brain','elite']){const s=j[p]||{},b=document.querySelector('#tabs [data-tab="'+p+'"]');b.classList.toggle('off',!s.on);b.classList.toggle('missing',!s.installed)}
 $('part_sounds').checked=!!(j.sounds||{}).on;$('part_brain').checked=!!(j.brain||{}).on;$('part_elite').checked=!!(j.elite||{}).on;
 $('parts_st').textContent=['sounds','brain','elite'].map(p=>p+': '+((j[p]||{}).installed?((j[p]||{}).on?'on':'off'):'not installed')).join(' \u00b7 ');
 $('elite_info').textContent=(j.elite||{}).installed?'The callouts file was found: the Observatory plugin speaks its notices here. Its own settings are in Observatory\u2019s plugin list.':'Not installed: run INSTALL.bat again and say yes to the Observatory plugin, or see the README\u2019s Observatory section.'}
 catch(e){$('parts_st').textContent='parts: the ship\u2019s computer did not answer'}}
for(const p of ['sounds','brain','elite'])$('part_'+p).addEventListener('change',()=>post('/parts',{part:p,on:$('part_'+p).checked}).then(r=>{$('parts_st').textContent=r.ok?'saved':'not saved: '+(r.j.error||r.status);parts()}));
document.querySelectorAll('#tabs [data-tab]').forEach(b=>b.onclick=()=>showTab(b.dataset.tab));showTab(TAB);parts();setInterval(parts,30000);
$('cwh').value=$('wh').value;
document.querySelectorAll('[data-open]').forEach(b=>b.onclick=()=>post('/open',{folder:b.dataset.open}).then(r=>{$('cst').textContent=r.ok?('opened: '+r.j.opened):('could not open: '+(r.j.error||r.status))}));
async function clipsSz(){try{const j=await (await fetch('/clips')).json();$('clips_sz').textContent=j.files+' saved clips, '+j.mb+' MB (size line '+j.cap_gb+' GB; '+j.history_files+' in history, '+j.history_mb+' MB)'}catch(e){$('clips_sz').textContent='saved clips: the ship\u2019s computer did not answer'}}
clipsSz();setInterval(clipsSz,30000);
const HH=[];for(let h=0;h<24;h++)for(const mm of ['00','30'])HH.push((h<10?'0':'')+h+':'+mm);
function fill(id,pairs,cur){const s=$(id);s.textContent='';let hit=false;for(const [v,l] of pairs){const o=document.createElement('option');o.value=String(v);o.textContent=l;s.appendChild(o);if(String(v)===String(cur))hit=true}
 if(!hit&&cur!==undefined&&cur!==null){const o=document.createElement('option');o.value=String(cur);o.textContent=cur+' (as set now)';s.appendChild(o)}s.value=String(cur)}
const secs=list=>list.map(s=>[s,s===0?'never':s<60?s+' s':(s/60)+' min']);
async function loadCfg(){try{const r=await fetch('/config');if(!r.ok){$('cst').textContent='settings need the ship computer, and it is off in this box';return}
 const j=await r.json(),C=j.config,ch=j.choices;
 fill('c_voice',ch.voice.map(v=>[v,v]),C.voice);
 const q=C.quiet||null,QH=[['off','off']].concat(HH.map(h=>[h,h]));fill('c_qa',QH,q?q[0]:'off');fill('c_qb',QH,q?q[1]:'off');
 fill('c_quiet_mode',[['hold','held for the morning brief'],['whisper','whispered'],['silent','kept silent']],C.quiet_mode||'hold');
 fill('c_alarm_sound',ch.alarm_sound.map(a=>[a,a]),C.alarm_sound||'warm');
 fill('c_cpu_sound',[['bell','bell: two soft struck bells'],['glitch','glitch: a cold station-computer stutter']],C.cpu_sound||'bell');
 fill('c_cooldown_s',[[0,'off'],[30,'30 s'],[120,'2 min'],[300,'5 min'],[600,'10 min']],C.cooldown_s==null?120:C.cooldown_s);
 fill('c_idle_park_s',secs([60,300,1800,0]),C.idle_park_s==null?1800:C.idle_park_s);
 fill('c_brain_idle_s',secs([60,300,1800,0]),C.brain_idle_s==null?1800:C.brain_idle_s);
 fill('c_brain_card_when_ready',[['false','off: stays where «Its brain runs on» says'],['true','on: moves to the card once 3.5 GB of graphics memory is free']],String(!!C.brain_card_when_ready));
 fill('c_brain_gpu_layers',[[0,'the processor (slower, no card)'],[99,C.brain_build==='vulkan'?'the AMD card, through Vulkan (meant for AMD cards only; see the note below)':'the graphics card (faster, uses about 2.5 GB of graphics memory)']],C.brain_gpu_layers==null?0:C.brain_gpu_layers);
 $('amdnote').style.display=C.brain_build==='vulkan'?'':'none';$('amdvoicenote').style.display=C.mode==='amd'?'':'none';
 fill('c_reply_tokens',[[100,'short'],[150,'medium'],[300,'long']],C.reply_tokens==null?150:C.reply_tokens);
 fill('c_guest_level',[['off','off: never a guest'],['asked','asked: only when a line names one'],['sometimes','sometimes: about one play in five'],['often','often: about one play in two']],C.guest_level||'asked');
 fill('c_guest_volume',[[50,'50%'],[70,'70%'],[85,'85%'],[100,'100%, as loud as its own voice']],C.guest_volume==null?100:C.guest_volume);
 fill('c_frame',[['full','full: who, task, request, then the message'],['short','short: who, then the message'],['off','off: the message only']],C.frame||'full');
 fill('c_delivery',[['off','off: only the sounds you ask for'],['a little','a little'],['a lot','a lot']],C.delivery||'off');
 fill('c_keep_on_disk',[['off','off (audio and previews still saved)'],['history','its lines and chat, to files'],['all','its lines and chat, and this page’s choices']],C.keep_on_disk||'off');
 KEEP=C.keep_on_disk||'off';if(KEEP==='all')fetch('/page').then(r=>r.json()).then(j=>{const p=j.page||{};for(const k of SR)if(p[k]!=null)$(k).value=p[k];if(p.ca!=null)$('ca').checked=!!p.ca}).catch(()=>{$('cst').textContent='this page could not read its saved choices: the ship\u2019s computer did not answer'});
 const O=C.optins||{};$('op_voice_play').checked=O.voice_play===true;$('op_seed_stash').checked=O.seed_stash===true;$('op_guest_voices').checked=O.guest_voices===true;vp(O.voice_play===true);gvshow(O.guest_voices===true);$('ost').textContent=j.stash_ready?'':'The Seed Stash has not shipped yet: its switch is ready for it.';
 for(const mo of ch.moods){const o=document.createElement('option');o.value=mo;o.textContent=mo==='auto'?'auto: picked for you':mo;$('mo').appendChild(o);$('cmo').appendChild(o.cloneNode(true))}
 }catch(e){$('cst').textContent='settings did not load: '+e}finally{restore()}}
const NUM=['cooldown_s','idle_park_s','brain_idle_s','brain_gpu_layers','reply_tokens','guest_volume'];
async function saveCfg(set,out){out=out||$('cst');const r=await post('/config',{set});
 if(r.ok){const s=r.j.saved||{},k=Object.keys(s);out.textContent=k.length?('saved: '+k.map(x=>x+' '+JSON.stringify(s[x][0])+' → '+JSON.stringify(s[x][1])).join(', ')):'no change';diag()}
 else{out.textContent='not saved: '+(r.j.refused?('refused: '+r.j.refused.join(', ')):(r.j.error||r.status))}}
for(const k of ['voice','quiet_mode','alarm_sound','cooldown_s','idle_park_s','brain_idle_s','brain_gpu_layers','brain_card_when_ready','reply_tokens','delivery','keep_on_disk','cpu_sound','frame','guest_level','guest_volume'])$('c_'+k).addEventListener('change',()=>{const v=$('c_'+k).value;saveCfg({[k]:NUM.includes(k)?+v:v},$('c_'+k).closest('.card').querySelector('.cardst'))});
function quietSave(){const a=$('c_qa').value,b=$('c_qb').value;if(a==='off'&&b==='off')saveCfg({quiet:'off'});else if(a==='off'||b==='off')$('cst').textContent='pick both times, or set both to off';else if(a===b)$('cst').textContent='the two times must differ';else saveCfg({quiet:[a,b]})}
$('c_qa').addEventListener('change',quietSave);$('c_qb').addEventListener('change',quietSave);
loadCfg();
for(const n of ['voice_play','seed_stash','guest_voices'])$('op_'+n).addEventListener('change',()=>{const on=$('op_'+n).checked;saveCfg({optins:{[n]:on}});if(n==='voice_play')vp(on);if(n==='guest_voices')gvshow(on)});
async function ctl(a,out){if(a==='cache_clear'&&!confirm('Clear all saved lines from the cache? It makes them again as it speaks.'))return;
 out.textContent='working...';const r=await post('/control',{action:a}),j=r.j;
 out.textContent=(j.done||j.error||'done')+(j.took_s!=null?' ('+j.took_s+' s)':'')+(j.id?' (line '+j.id+')':'');diag();acts()}
for(const b of document.querySelectorAll('button[data-a]'))b.onclick=()=>ctl(b.dataset.a,b.closest('.card').querySelector('.cardst')||$('kst'));
$('b_alarm').onclick=()=>ctl('test_alarm',$('snd_st'));$('b_cpusnd').onclick=()=>ctl('test_cpu_sound',$('snd_st'));$('b_brainrs').onclick=()=>ctl('brain_restart',$('brn_st'));
async function lab(){try{const j=await (await fetch('/palette')).json(),b=$('labb');b.textContent='';
 const cap=s=>s[0].toUpperCase()+s.slice(1)+'...';
 const items=[].concat(j.hesitations.map(h=>[h,cap(h)]),Object.values(j.stretch).map(s=>[s,cap(s)]),Object.keys(j.sounds).filter(s=>s!=='whispering').map(s=>['['+s+']','['+s+']']));
 for(const [label,text] of items){const x=document.createElement('button');x.textContent=label;x.onclick=()=>post('/lab',{text,whisper:$('wh').value}).then(r=>{$('lst').textContent=r.ok?('saying: '+text):('refused: '+(r.j.error||r.status));acts()});b.appendChild(x)}
 }catch(e){$('lst').textContent='the sound lab did not load'}}
for(const b of document.querySelectorAll('button[data-try]'))b.onclick=()=>post('/lab/try',{level:b.dataset.try,whisper:$('wh').value}).then(r=>{$('lst').textContent=r.ok?(b.dataset.try+': '+r.j.text):('refused: '+(r.j.error||r.status));acts()});
async function budget(){try{const j=await (await fetch('/budget')).json();
 $('budget').textContent='Working memory: its built-in instructions take '+(j.core==null?'not measured yet (app\\prompt_costs.py)':j.core)+' of a '+j.cap+' tokens (it holds '+j.context+' in all); extra notes by need: '+(j.modules.length?j.modules.map(m=>m.name+' '+m.tokens+(m.measured?'':'~')+' ('+m.mode+')').join(', '):'none')+'. The rest is free for your conversation.'}catch(e){$('budget').textContent='working memory: the ship\u2019s computer did not answer'}}
budget();
let GVT=null;
async function guests(){try{const r=await fetch('/guests');if(!r.ok)return;const g=await r.json();const box=$('guests');const ks=Object.keys(g);if(!ks.length){box.textContent='no guest has played yet';return}
 box.textContent='';for(const v of ks){const x=g[v];const d=document.createElement('div');d.className='row';d.textContent=v+' \u00b7 '+(x.state||'new')+' \u00b7 '+(x.uses||0)+' plays'+(x.last_chat?' \u00b7 last from '+x.last_chat:'')+' ';
  for(const s of ['approved','blocked']){const b=document.createElement('button');b.textContent=s==='approved'?'Approve':'Block';b.onclick=()=>post('/guests',{voice:v,state:s}).then(guests);d.appendChild(b)}box.appendChild(d)}}catch(e){$('gst_st').textContent='guest list: the ship\u2019s computer did not answer'}}
function gvshow(on){$('gvcard').style.display=on?'':'none';clearInterval(GVT);if(on){guests();GVT=setInterval(guests,10000)}}
function vp(on){for(const e of document.querySelectorAll('.vp'))e.style.display=on?'':'none';if(on)lab()}
function line(who,t){const d=document.createElement('div');d.style.margin='4px 0';d.textContent=who+': '+t;$('log').appendChild(d);$('log').scrollTop=1e9}
async function chat(){const m=$('ci').value.trim(); if(!m){chatSt('Type something first');return} line('You',m); $('ci').value=''; chatSt('Z is thinking (its brain wakes first if it was asleep)');
 const s=style();s.whisper=$('cwh').value;s.mood=$('cmo').value;const r=await fetch('/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:m,whisper:s.whisper,mood:s.mood,intensity:s.intensity})}).catch(()=>null); if(!r){chatSt('the ship\u2019s computer did not answer: is it running?');return} let j={};try{j=await r.json()}catch(e){j={error:'the reply was not readable ('+r.status+')'}}
 if(r.ok){line('Z',j.reply); if(j.ran_long)line('Box','(it ran long; trimmed to its last full sentence)'); if(j.box)line('Box',j.box.split(String.fromCharCode(10))[0]); chatSt((j.missed&&j.missed.length)?('Z is speaking; it missed: '+j.missed.join(', ')):'Z is speaking')} else {chatSt('refused: '+(j.error||r.status))}; acts()}
$('cs').onclick=chat; $('ci').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();chat()}});
</script></body></html>"""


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
                self.reply(200, {"voices": sorted(computer.eng.voices), "voice": computer.voice, "default": computer.voice, "pronunciations": speech.MODES})
            elif self.path == "/diag":
                d = {k: (list(v) if isinstance(v, collections.deque) else v) for k, v in STATS.items()}
                d.update(diag_extra(computer))
                d["paused"] = paused_now(computer)
                self.reply(200, d)
            elif self.path == "/mood":   # Auto mood's heads-up: what is used now, and what will be used next
                c, g = AUTO_BRAIN[0], STATS.get("gpu") or {}
                mode = ((c.cfg.get("brain") or {}).get("mode") if c else None) or "none"
                ans = brain_answers()
                self.reply(200, {"mode": mode, "brain": "answers" if ans else ("asleep" if mode == "local" else ("online" if mode == "github" else "off")),
                                 "on": STATS.get("brain_on") or ("the graphics card" if c and c.cfg.get("brain_gpu") else "the processor"),
                                 "next": "its brain" if ans else "simple word rules", "card_when_ready": bool(c and c.cfg.get("brain_card_when_ready")),
                                 "card_free_mb": g.get("vram_free_mb"), "card_ready": card_ready(g), "last": dict(AUTO_LAST)})
            elif self.path == "/parts":   # its parts switches
                self.reply(200, parts_view(computer))
            elif self.path == "/clips":   # the saved clips for its page: count, size, the size line, history
                self.reply(200, clips_view())
            elif self.path == "/activity":
                with ACT_LOCK:
                    lines = [dict(r) for r in reversed(ACTIVITY.values())][:20]
                    in_mem = set(CLIPS)
                for r in lines:
                    r["has_clip"] = (r["id"] in in_mem) or bool(clip_disk_path(r["id"], scan_index=False))
                self.reply(200, {"lines": lines})
            elif re.fullmatch(r"/clip/-?\d+\.wav", self.path):   # the ▶ on its page: its line again (memory, then disk)
                data = clip_read(int(self.path[6:-4]))
                if data is None:
                    self.reply(404, {"error": "no clip"})
                    return
                self.send_response(200); self.send_header("Content-Type", "audio/wav"); self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(data)
            elif self.path == "/page":   # the page's own choices, read from disk only with «Keep on disk: all»
                try:
                    p = json.load(open(PAGE_CFG, encoding="utf-8")) if keep_mode() == "all" else {}
                except (OSError, ValueError):
                    p = {}
                self.reply(200, {"keep": keep_mode(), "page": page_clean(p)})
            elif self.path == "/budget":   # the budget line on its page: its core, each module's cost and mode, the cap
                cap, mods = core.load_modules(core.MODULES_FILE)
                try:
                    pc = json.load(open(os.path.join(core.NICOLE_DIR, "prompt-costs.json"), encoding="utf-8"))
                except (OSError, ValueError):
                    pc = {}
                self.reply(200, {"cap": cap, "context": 4096, "core": pc.get("seed_prompt_today"), "measured_at": pc.get("measured_at"),
                                 "modules": [{k: m[k] for k in ("name", "mode", "tokens", "measured")} for m in mods]})
            elif self.path == "/guests":   # the guest list: each voice, its state, its uses (the guest-voices opt-in)
                if not core.optins(computer.cfg)["guest_voices"]:
                    self.reply(404, {"error": "guest voices come with their opt-in"})
                    return
                self.reply(200, guests_load())
            elif self.path == "/palette":   # the Sound lab's sounds (the voice-play opt-in)
                if not core.optins(computer.cfg)["voice_play"]:
                    self.reply(404, {"error": "the Sound lab comes with the voice-play opt-in"})
                    return
                self.reply(200, core.load_palette(os.path.join(core.NICOLE_DIR, "SOUNDS.md")))
            elif self.path == "/config":
                self.reply(200, {"config": computer.config_view(), "choices": {"voice": sorted(computer.eng.voices), "quiet_mode": ["hold", "whisper", "silent"],
                                                                                "alarm_sound": list(ALARMS), "moods": ["auto"] + sorted(MOODS - {"whispering"})},
                                 "stash_ready": os.path.exists(os.path.join(core.STASH_DIR, "START.md"))})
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
            n = min(int(self.headers.get("Content-Length", "0") or 0), 4_000_000)   # long pastes and whole texts read in full (was 8 KB; 16 Dec 2026)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                self.reply(400, {"error": "bad json"})
                return
            if self.path in ("/say", "/announce"):
                if not isinstance(body, dict):
                    self.reply(400, {"error": "expected an object"})
                    return
                try:
                    mode = speech.language(body.get("language"))
                    if mode == "exact":
                        # Require the requested voice. Never redirect a rehearsed line on fallback.
                        v = body.get("voice")
                        if (not isinstance(v, str) or v not in computer.eng.voices
                                or not isinstance(body.get("text"), str)):
                            raise ValueError("Select an available voice and provide a line.")
                        if body.get("frame") or body.get("priority") == "high" or body.get("alarm"):
                            raise ValueError("Exact readings support unframed, normal lines only.")
                        body.update(mood="", intensity=0, cap=240)
                        body["_exact_reading"] = speech.exact(body["text"], v)
                except ValueError as exc:
                    self.reply(400, {"error": str(exc)})
                    return
            if self.path == "/announce":
                self.reply(200, computer.announce(str(body.get("text", "")), str(body.get("priority", "normal")), str(body.get("voice") or "") or None,
                                                  body.get("pace") == "casual", body))
            elif self.path == "/say":
                v, text, whisper, casual, opts = page_line(body, computer)   # the page's style row; with none, the old line
                self.reply(200, {"queued": computer.box.say(v, text, whisper=whisper, casual=casual, opts=opts), "id": opts.get("id"), "voice": v})
            elif self.path == "/chat":
                msg = str(body.get("message", "")).strip()[:1000]
                if not msg:
                    self.reply(400, {"error": "empty"})
                    return
                computer.last_chat = time.time()
                if brain_local(computer.cfg) and not brain_up():   # asleep after brain_idle_s: woken for this message
                    brain_wake(computer.cfg)
                try:
                    out = computer.turn(msg)   # its seed, the box's action, the check, and (opted in) the performer
                except Exception as e:
                    self.reply(502, {"error": "the brain is not answering: " + repr(e)[:160]})
                    return
                reply = out["reply"]
                spoken = style_text(reply, body.get("mood"), body.get("intensity"))   # the page's whisper and mood
                w = str(body.get("whisper") or "off")
                o = {"source": "chat", "cap": 1200, "ran_long": out["ran_long"], "tokens": out["tokens"]}   # its replies run past the 300 of a notice
                computer.box.say(computer.voice, spoken, whisper=w == "on" or (w == "quiet" and computer.quiet_now()), casual=True, opts=o)
                act(o.get("id"), ran_long=out["ran_long"], tokens=out["tokens"], modules=out.get("modules"), left_out=out.get("left_out"))
                keep_chat(msg, reply, o.get("id"))   # «Keep on disk» (off by default): the exchange goes to its chat file too
                self.reply(200, {"reply": reply, "voice": computer.voice, "missed": out["missed"], "ran_long": out["ran_long"], "tokens": out["tokens"],
                                 "box": (re.sub(r"^Box:\s*", "", out["note"].split("\n")[0])[:300] if out.get("acted") else "")})
            elif self.path == "/request":
                text = str(body.get("request", "")).strip()[:1000]
                if not text:
                    self.reply(400, {"error": "empty"})
                    return
                who = re.sub(r"[^\w .'-]", "", str(body.get("from") or "a chat"))[:40].strip() or "a chat"
                threading.Thread(target=computer.request, args=(who, text, "high" if body.get("priority") == "high" else "normal", body), daemon=True).start()
                self.reply(200, {"accepted": True, "from": who})
            elif self.path == "/guests":   # your click: approve or block a guest voice (the guest-voices opt-in)
                if not core.optins(computer.cfg)["guest_voices"]:
                    self.reply(404, {"error": "guest voices come with their opt-in"})
                    return
                v, st = str(body.get("voice") or ""), str(body.get("state") or "")
                if v not in computer.eng.voices or st not in ("approved", "blocked", "new"):
                    self.reply(400, {"error": "a known voice and one of: approved, blocked, new"})
                    return
                g = guests_load()
                g.setdefault(v, {"first": now_iso(), "uses": 0}).update(state=st, set_at=now_iso())
                guests_save(g)
                self.reply(200, {"saved": {v: g[v]}})
            elif self.path in ("/pause", "/resume"):   # the page's Pause and Resume: its place is kept to a tenth of a second
                pl = computer.box.player
                if self.path == "/pause":
                    pl.hold_at = time.time()
                    pl.hold.set()
                else:
                    pl.hold.clear()
                self.reply(200, {"paused": pl.hold.is_set()})
            elif self.path == "/page":   # saved only with «Keep on disk: all»
                if keep_mode() != "all":
                    self.reply(200, {"saved": False, "why": "Keep on disk is not set to all"})
                    return
                p = page_clean(body.get("page"))
                os.makedirs(os.path.dirname(PAGE_CFG), exist_ok=True)
                tmp = PAGE_CFG + ".new"
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(p, fh, ensure_ascii=False)
                os.replace(tmp, PAGE_CFG)
                self.reply(200, {"saved": True, "page": p})
            elif self.path == "/say_rest":   # a line stopped by mistake: the rest of it, from the sentence where it stopped
                try:
                    r = rest_of(int(body.get("id") or 0))
                except (TypeError, ValueError):
                    r = None
                if not r:
                    self.reply(404, {"error": "nothing left to say for that line"})
                    return
                o = {"source": "rest", "cap": PAGE_LINE_CAP}
                if r.get("sections"):
                    if any(mode == "exact" for _, mode in r["sections"]):
                        try:
                            if r["voice"] not in computer.eng.voices:
                                raise ValueError("Selected voice is unavailable.")
                            o["exact_reading"] = speech.exact(r["text"], r["voice"])
                        except ValueError as exc:
                            self.reply(400, {"error": str(exc)})
                            return
                    else:
                        o["sections"] = r["sections"]
                computer.box.say(r["voice"], r["text"], whisper=r["whisper"], opts=o)
                self.reply(200, {"queued": True, "id": o.get("id"), "from_piece": r["from_piece"]})
            elif self.path in ("/lab", "/lab/try"):   # the Sound lab (the voice-play opt-in)
                if not core.optins(computer.cfg)["voice_play"]:
                    self.reply(404, {"error": "the Sound lab comes with the voice-play opt-in"})
                    return
                if self.path == "/lab":
                    text = str(body.get("text", "")).strip()[:60]
                else:
                    level = str(body.get("level", "off"))
                    if level not in ("off", "a little", "a lot"):
                        self.reply(400, {"error": "level"})
                        return
                    text = core.perform(core.LAB_LINE, "", level, core.load_palette(os.path.join(core.NICOLE_DIR, "SOUNDS.md")))
                w = str(body.get("whisper") or "off")
                o = {"source": "lab", "cap": 600}
                computer.box.say(computer.voice, text, whisper=w == "on" or (w == "quiet" and computer.quiet_now()), opts=o)
                self.reply(200, {"id": o.get("id"), "text": text})
            elif self.path == "/skip":
                computer.box.player.hold.clear()   # a paused line is skipped, not left waiting
                computer.box.player.skip.set()
                self.reply(200, {"skipped": True})
            elif self.path == "/config":
                r = computer.set_config(body.get("set"))
                self.reply(400 if "refused" in r else 200, r)
            elif self.path == "/parts":   # one part switched on or off
                code, r = parts_set(str(body.get("part") or ""), bool(body.get("on")))
                self.reply(code, r)
            elif self.path == "/open":   # the 📂 buttons: Explorer at a known folder, the file selected; never a path from the page; dry checks only
                code, r = open_known(body, run=not body.get("dry"))
                self.reply(code, r)
            elif self.path == "/control":
                self.reply(200, control(str(body.get("action", "")), computer))
            elif self.path == "/quit":
                self.reply(200, {"stopping": True})
                threading.Timer(0.3, quit_now).start()
            else:
                self.reply(404, {"error": "not found"})

    srv = StrictServer(("127.0.0.1", port), H)   # no second server beside a live one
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
    for _ in range(20):   # before any model loads; one just stopped may hold its lock a moment longer: up to 10 s
        INSTANCE["lock"] = claim_instance(a.port)
        if INSTANCE["lock"] is not None:
            break
        time.sleep(0.5)
    if INSTANCE["lock"] is None:
        print(f"another ship's computer holds port {a.port} (running or still loading); this start exits", flush=True)
        return 3
    try:   # it is idle most of the time, so Above Normal costs nothing then, and it comes first when it speaks
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00008000)
    except Exception:
        pass
    mode = cfg.get("mode")
    eng = Engines(cpu=a.cpu or mode in ("cpu", "cpu-full"), cpu_full=(mode == "cpu-full" and not a.cpu), fallback_cpu=(mode == "amd"))   # cpu-full: the ship’s acted voice on the processor
    print("engines", json.dumps(eng.info), flush=True)
    if eng.cbox is None:
        STATS["voice_state"] = "plain voice only"
    if not eng.voices:
        print("no voices: the models are missing; run INSTALL.bat", flush=True)
        return 1
    computer = Computer(eng, cfg, os.path.join(LOGS, f"spoken-{datetime.date.today():%Y%m%d}.jsonl"))
    AUTO_BRAIN[0] = computer   # Auto mood asks this computer's brain
    serve(computer, a.port)


if __name__ == "__main__":
    sys.exit(main())
