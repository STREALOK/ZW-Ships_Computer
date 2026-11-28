"""nicole_core.py - ZW Ship's Computer: Nicole's brain helpers, the text side. Her seed and workflows read into every chat
(the seed's examples as real exchanges), the check that every asked sound and word is there, the performer that adds them in
the asker's order and spelling, her shelf and memory looked up before she answers (she says when she doesn't know), a vague
reply read against her last message, talk ABOUT a request dropped so the doing stays, nothing she just said said again, her
reply cut back to a full sentence when it runs long, and what her voice must never read aloud.
Pure functions over text and small files; the ship's computer calls nicole_turn. Copied from the speak box they were built
and tested in (re-copied 28 Nov 2026), so both stay the same; nicole_turn, shelf_sources, do_intent and optins are the kit's.
Made by Rook and Claudia, 2026.
"""
import datetime, json, os, re, threading, types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NICOLE_DIR = os.path.join(ROOT, "nicole")
SHELF = os.path.join(NICOLE_DIR, "shelf")
REMINDERS = os.path.join(NICOLE_DIR, "reminders.json")
PERSONA = ("You are Nicole, the ship's computer: warm, witty, a little cheeky and playful. You speak out loud, so answer in one to "
           "three short sentences of plain speech, with no lists, no emoji and no markdown.")

MOODS = {"happy", "surprised", "dramatic", "angry", "fear", "sarcastic", "narration", "crying", "laugh", "chuckle", "sigh",
         "gasp", "advertisement", "whispering"}


KNOWN_TAGS = set(MOODS) | {"groan", "clear throat"}


SOUND_WORDS = {"sigh": ("sigh",), "sighs": ("sigh",), "sighing": ("sigh",), "laugh": ("laugh", "chuckle"), "laughs": ("laugh", "chuckle"),
               "laughing": ("laugh", "chuckle"), "chuckle": ("chuckle", "laugh"), "chuckles": ("chuckle", "laugh"),
               "giggle": ("chuckle", "laugh"), "giggles": ("chuckle", "laugh"), "gasp": ("gasp",), "gasps": ("gasp",),
               "groan": ("groan",), "groans": ("groan",), "whisper": ("whispering",), "whispers": ("whispering",),
               "whispering": ("whispering",), "cry": ("crying",), "crying": ("crying",), "sob": ("crying",),
               "throat": ("clear throat",), "ghasp": ("gasp",), "ghasps": ("gasp",), "gasping": ("gasp",),
               "giggling": ("chuckle", "laugh"), "chuckling": ("chuckle", "laugh"), "groaning": ("groan",)}


COUNT_WORDS = {"twice": 2, "two times": 2, "three times": 3, "four times": 4, "five times": 5}


UNITS = {"s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1, "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
         "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600}


HESITATION = r"\b(u+h*m+|u+m+|h+m+|e+r+m+)s?\b"


PALETTE_DEFAULT = {"hesitations": ["uhmmm", "hmm", "uh", "erm", "sooo"],
                   "stretch": {"so": "sooo", "no": "nooo", "oh": "ohhh", "okay": "okaaay", "well": "wellll", "hey": "heeey",
                               "yes": "yesss", "wow": "wooow", "mmm": "mmmmm"},
                   "sounds": {"sigh": "end", "chuckle": "end", "laugh": "end", "gasp": "start", "clear throat": "start",
                              "groan": "start", "whispering": "line"}}


LAB_LINE = "So, captain, the scan is done. Oh, and there is something odd on the third moon. Well, I think you'll want to see it yourself!"


VAGUE = re.compile(r"^(yes|yeah|yep|yup|no|nope|nah|ok|okay|sure|do it|go on|go ahead|more|again|and|then|so|why|how come|what about|that|this|it|"
                   r"please|pls|hmm+|oh+|really|wait|haha|lol)\b", re.I)


TOPIC = {"last": ""}


STOP = {"the", "a", "an", "your", "my", "our", "his", "her", "of", "on", "in", "to", "about", "related", "content", "stuff", "files",
        "file", "things", "thing", "any", "some", "all", "that", "this", "it", "them", "those", "these", "there", "and", "or", "for"}


SEED_CACHE = {"key": None, "text": ""}


REM_LOCK = threading.Lock()


REPLY_TOKENS = {100: "short", 150: "medium", 300: "long"}


SHOT = re.compile(r"(?im)^\s*Asked:\s*(.+?)\s+You say:\s*(.+?)\s*$")


META = re.compile(r"\b(you('re| are) (asking|requesting|wanting)|your (request|prompt|message|question)|you want me to|let'?s dive (right )?into|"
                  r"as you (asked|requested)|i see (now )?(that )?you('re| are)?|in (our|this) (little )?chat|what tags mean|(playful|cheeky) (vibe|banter|request)|"
                  r"here'?s (a|my|another) (performance|response|attempt)|(some|a little) playful language|(get|go) back to being (your|a)|remember,? (our|my) voice|just (like|as) you asked|your playful (computer )?(companion|voice box)|(those|these) (sound )?tags)\b", re.I)


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def line_cap(opts, default):
    """a line's length cap: its own when it carries one (her chat and request replies), else the box's (selftested)"""
    try:
        return max(1, int((opts or {}).get("cap") or default))
    except (TypeError, ValueError):
        return default


def strip_comments(text):
    return re.sub(r"<!--.*?-->", "", text, flags=re.S).strip()


def seed_prompt(folder=None):
    """her system prompt: SEED.md, WORKFLOWS.md and the newest 30 lines of MEMORY.md, rebuilt when one of them changes;
    the old PERSONA when the folder has none of them"""
    folder = folder or NICOLE_DIR
    paths = [os.path.join(folder, n) for n in ("SEED.md", "WORKFLOWS.md", "MEMORY.md")]
    key = tuple((p, os.path.getmtime(p)) for p in paths if os.path.exists(p))
    if not key:
        return PERSONA
    if key == SEED_CACHE["key"]:
        return SEED_CACHE["text"]
    parts = [strip_comments(open(p, encoding="utf-8").read()) for p in paths[:2] if os.path.exists(p)]
    if os.path.exists(paths[2]):
        mem = [l for l in strip_comments(open(paths[2], encoding="utf-8").read()).splitlines() if l.strip()]
        parts.append("## What you remember\nBackground only: bring one up only when the captain asks about it.\n" + ("\n".join(mem[-30:]) if mem else "(nothing yet)"))
    SEED_CACHE.update(key=key, text="\n\n".join(parts))
    return SEED_CACHE["text"]


def seed_messages(folder=None):
    """her seed as chat messages: the system text without its «Asked: … You say: …» example lines, and each example as
    one real exchange before the chat, so her 3B brain learns the doing and has no script form to copy (27 Nov 2026;
    SEED.md itself is unchanged) (selftested)"""
    text = seed_prompt(folder)
    shots = SHOT.findall(text)
    if not shots:
        return [{"role": "system", "content": text}]
    body = re.sub(r"(?im)^Examples\..*$", "The first exchanges in this chat show the form only: never reuse their words, always make your own.", SHOT.sub("", text))
    out = [{"role": "system", "content": re.sub(r"\n{3,}", "\n\n", body).strip()}]
    for a, s in shots:
        out += [{"role": "user", "content": a[:1].upper() + a[1:]}, {"role": "assistant", "content": s}]
    return out


def squash(text):
    """lowercase letters and spaces only, each run of one letter cut to one: «Uuuuuhm... OKAY, okay!» -> «uhm okay okay»"""
    t = re.sub(r"[^a-z]+", " ", str(text).lower())
    return re.sub(r"([a-z])\1+", r"\1", t).strip()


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


def sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]


def asked_items(msg):
    """what a message asks her to perform (pure; selftested): sounds as tags, quoted words, unquoted stretched words, a
    hesitation, a stretched word, a count"""
    low = str(msg).lower()
    items = []
    for w, tags in SOUND_WORDS.items():
        if re.search(r"\b" + w + r"\b", low) and ("tag", tags) not in items:
            items.append(("tag", tags))
    for g in re.findall(r"\"([^\"]{1,40})\"|«([^»]{1,40})»|“([^”]{1,40})”|(?:^|\s)'([^']{1,40})'(?=[\s.,!?]|$)", str(msg)):
        q = next(x for x in g if x)
        if squash(q) and not any(i[0] == "words" and squash(i[1]) == squash(q) for i in items):
            items.append(("words", q))
    for w in re.findall(r"\b([a-z]*([a-z])\2\2[a-z]*)\b", low):   # an unquoted stretched word in his message, like uuuuhm
        if not any(i[0] == "words" and squash(i[1]) == squash(w[0]) for i in items):
            items.append(("words", w[0]))
    for b in re.findall(r"\[([a-z ]{2,20})\]", low):   # a tag he writes himself, even misspelt: [ghasp] is a gasp
        import difflib
        hit = b if b in KNOWN_TAGS else next(iter(difflib.get_close_matches(b, sorted(KNOWN_TAGS), 1, 0.7)), None)
        if hit and ("tag", (hit,)) not in items and not any(i[0] == "tag" and hit in i[1] for i in items):
            items.append(("tag", (hit,)))
    m = re.search(r"\b(more|lots of|loads of|plenty of|a bunch of|many|extra)\s+(tags|sounds|noises)\b|\b(use|play with|play around with)\s+(the\s+)?(tags|sounds|noises)\b", low)
    if m:
        items.append(("more_tags", 4 if m.group(1) in ("lots of", "loads of", "plenty of", "a bunch of") else 3))
    if re.search(HESITATION, low):
        items.append(("hesitation", ""))
    if re.search(r"\bemphas\w*", low) or (re.search(r"\btags?\b", low) and re.search(r"\b(elongat\w*|stretch\w*)", low)):
        if not any(i[0] == "more_tags" for i in items):   # «emphasis» (his word): tags and stretched words mixed
            items.append(("more_tags", 4 if re.search(r"\b(lots|loads|plenty|tons) of emphas", low) else 3))
        items.append(("stretch_n", 2))
    if re.search(r"\b(long|stretch\w*|drawn[- ]out|elongat\w*|drag\w* out)\b", low):
        items.append(("stretch", ""))
    n = next((v for k, v in COUNT_WORDS.items() if k in low), None)
    m = re.search(r"\b(\d)\s*times\b", low)
    if m:
        n = int(m.group(1))
    if n and n > 1:
        items.append(("count", n))
    return items


def missing_parts(items, reply):
    """the asked parts her reply leaves out (pure; selftested); a count applies to the first quoted word, else the first sound"""
    low, sq = str(reply).lower(), squash(reply)
    out, target = [], None
    for kind, val in items:
        if kind == "tag":
            if not any("[" + t in low for t in val):
                out.append("[" + val[0] + "]")
            target = target or ("tag", val)
        elif kind == "words":
            p = squash(val)
            if not (re.search(r"\b" + re.escape(p) + r"\b", sq) or p.replace(" ", "") in sq.replace(" ", "")):
                out.append('"' + val + '"')
            if target is None or target[0] == "tag":
                target = ("words", val)
        elif kind == "hesitation" and not re.search(r"\b(u+h*m+|u+m+|h+m+|e+r+m*|u+h+)\b", low):
            out.append("an uhm or a hmm")
        elif kind == "stretch" and not re.search(r"([a-z])\1\1", low):
            out.append("a stretched word (like uuuuhm)")
        elif kind == "stretch_n" and len(re.findall(r"\b\w*([a-z])\1\1\w*\b", low)) < val:
            out.append(f"at least {val} stretched words")
        elif kind == "more_tags" and len(re.findall(r"\[[a-z ]{2,20}\]", low)) < val:
            out.append(f"at least {val} sound tags")
    n = next((v for k, v in items if k == "count"), None)
    if n and target:
        if target[0] == "words":
            p = squash(target[1])
            got = len(re.findall(r"\b" + re.escape(p) + r"\b", sq)) if " " not in p else sq.count(p)
        else:
            got = sum(low.count("[" + t) for t in target[1])
        if got < n:
            out.append(f"{n} times (you did {got})")
    return out


def load_palette(path=None):
    """her sound palette (nicole\\SOUNDS.md, his to edit): hesitations, stretchable words with their long forms, and where
    each sound fits (start, end or line); the defaults stand for any section the file leaves empty (selftested)"""
    pal = json.loads(json.dumps(PALETTE_DEFAULT))
    try:
        text = strip_comments(open(path or os.path.join(NICOLE_DIR, "SOUNDS.md"), encoding="utf-8").read())
    except OSError:
        return pal
    got, sec = {"hesitations": [], "stretch": {}, "sounds": {}}, None
    for line in text.splitlines():
        h = re.match(r"##\s*(\w+)", line)
        if h:
            sec = h.group(1).lower() if h.group(1).lower() in got else None
            continue
        m = re.match(r"-\s*([^:]+?)\s*(?::\s*(.+?))?\s*$", line)
        if not (m and sec):
            continue
        a, b = m.group(1).strip().lower(), (m.group(2) or "").strip()
        if sec == "hesitations":
            got[sec].append(a)
        elif b:
            got[sec][a] = b.lower()
    for k, v in got.items():
        if v:
            pal[k] = v
    return pal


def stretch_words(text, pal, max_n=1):
    """stretches up to max_n of her own stretchable words, never inside a tag or a quote (selftested)"""
    parts, done = re.split(r"(\[[^\]]*\]|\"[^\"]*\")", text), [0]

    def rep(m):
        w = m.group(0)
        long = pal["stretch"].get(w.lower())
        if not long or done[0] >= max_n:
            return w
        done[0] += 1
        return long[0].upper() + long[1:] if w[0].isupper() else long
    for i, p in enumerate(parts):
        if done[0] < max_n and p and not p.startswith(("[", '"')):
            parts[i] = re.sub(r"\b[A-Za-z]+\b", rep, p)
    return "".join(parts)


def perform(reply, msg="", level="off", pal=None):
    """how she says it (his ask, 27 Nov 2026): every sound, hesitation, word and stretch he asked for goes into her reply,
    in his order and his spelling, then «Her delivery» adds some of her own (a little, a lot); her words stay hers, and
    nothing goes inside a tag (pure; selftested)"""
    import random
    pal = pal or load_palette()
    reply = str(reply).strip()
    rng = random.Random(int(__import__('hashlib').sha1(reply.encode("utf-8")).hexdigest()[:8], 16))
    sents = [s for s in re.split(r"(?<=[.!?…])\s+", reply) if s] or [""]
    pre, suf = [[] for _ in sents], [[] for _ in sents]
    items, low = asked_items(msg), str(msg).lower()
    n = next((v for k, v in items if k == "count"), 1) or 1
    whole = " ".join(sents)
    count_short = n > 1 and any("times (you did" in x for x in missing_parts(items, whole))
    todo = []
    for kind, val in items:
        if kind == "words" and (missing_parts([(kind, val)], whole) or (count_short and not any(t[1] == "words" for t in todo))):
            todo.append((max(0, low.find(val.lower())), "words", val))
        elif kind == "tag" and missing_parts([(kind, val)], whole):
            word = next((w for w, t in SOUND_WORDS.items() if t == val and re.search(r"\b" + w + r"\b", low)), val[0])
            todo.append((max(0, low.find(word)), "tag", val[0]))
        elif kind == "hesitation" and not any(k == "words" for k, _ in items) and missing_parts([(kind, val)], whole):
            todo.append((0, "words", pal["hesitations"][0]))
    todo.sort(key=lambda t: t[0])
    first_words = True
    for k, (_, kind, val) in enumerate(todo):
        last = len(sents) - 1
        if kind == "words":
            reps = n if first_words else 1
            first_words = False
            bit = "... ".join([val] * reps) + "..."
            pre[min(k, last)].append(bit[0].upper() + bit[1:])
            continue
        fit = pal["sounds"].get(val, "start")
        if fit == "line":
            if not sents[0].lower().startswith("[" + val):
                pre[0].insert(0, "[" + val + "]")
        elif fit == "end":
            suf[min(max(k - 1, 0), last)].append("[" + val + "]")
        else:
            pre[min(k, last)].append("[" + val + "]")
    text = " ".join(" ".join(pre[i] + [s] + suf[i]).strip() for i, s in enumerate(sents))
    sn = next((v for k, v in items if k == "stretch_n"), 0)
    if sn and len(re.findall(r"\b\w*([a-z])\1\1\w*\b", text.lower())) < sn:   # emphasis: her own words stretched first
        text = stretch_words(text, pal, sn)
        short = sn - len(re.findall(r"\b\w*([a-z])\1\1\w*\b", text.lower()))
        if short > 0:
            text = " ".join(["Sooo...", "uhmmm..."][:short]) + " " + text
    more = next((v for k, v in items if k == "more_tags"), 0)
    if more:   # «use more tags»: her sounds spread over her sentences until there are enough, never two alike in a row
        sents = [s for s in re.split(r"(?<=[.!?…])\s+", text) if s] or [""]
        have = len(re.findall(r"\[[a-z ]{2,20}\]", text))
        kinds = [t for t in pal["sounds"] if pal["sounds"][t] in ("start", "end")] or ["sigh", "chuckle", "gasp"]
        rng.shuffle(kinds)
        k, i, guard = 0, 0, 0
        while have < more and guard < 40:
            guard += 1
            t = kinds[k % len(kinds)]
            k += 1
            j = i % len(sents)
            i += 1
            if ("[" + t + "]") in sents[j]:
                continue
            sents[j] = ("[" + t + "] " + sents[j]) if pal["sounds"].get(t) == "start" else (sents[j] + " [" + t + "]")
            have += 1
        text = " ".join(sents)
    if ("stretch", "") in items and not re.search(r"([a-z])\1\1", text.lower()):
        text = stretch_words(text, pal, 1)
        if not re.search(r"([a-z])\1\1", text.lower()):
            text = pal["hesitations"][0].capitalize() + "... " + text
    if level in ("a little", "a lot"):
        sents = [s for s in re.split(r"(?<=[.!?…])\s+", text) if s] or [""]
        hes = [h for h in pal["hesitations"]] or ["uhmmm"]
        if not re.search(HESITATION, text.lower()):
            i = rng.randrange(min(2, len(sents)))
            sents[i] = rng.choice(hes).capitalize() + "... " + sents[i]
        if level == "a lot":
            for i in range(len(sents)):
                if i and rng.random() < 0.4 and not re.search(HESITATION, sents[i].lower()):
                    sents[i] = rng.choice(hes).capitalize() + "... " + sents[i]
            tags = 0
            for i in range(len(sents)):
                s = sents[i].rstrip()
                if tags < 2 and s.endswith(("!", "?")) and not s.endswith("]") and rng.random() < 0.6:
                    sents[i] = s + " [" + rng.choice(["chuckle", "sigh"]) + "]"
                    tags += 1
        text = stretch_words(" ".join(sents), pal, 2 if level == "a lot" else 1)
    return clean_tags(re.sub(r"\s+", " ", text).strip())


def knowledge_note(msg, sources):
    """what she really has about a topic he asks after (his «wires ain't hooked in yet», 27 Nov 2026): sources are
    (name, text) pairs from her shelf, her memory and her seed; a hit hands her the lines, a miss tells her plainly she
    has nothing, so she says she doesn't know instead of making it up (pure; selftested). None = not a knowledge question"""
    low = str(msg).lower().strip()
    m = re.search(r"\b(?:access to|know about|know anything about|tell me about|what about|what is|what's|whats|who is|heard of|"
                  r"something about|anything about)\s+(.+?)\s*[?.!]*$", low)
    if not m:
        return None
    words = [w for w in re.findall(r"[a-z0-9]+", m.group(1)) if w not in STOP]
    if words and set(words) <= {"yourself", "you", "u", "nicole", "herself", "self", "yours"}:
        words = ["nicole"]   # a question about herself reads her own shelf note
    if not words:   # «about it»: the topic asked about last
        words = TOPIC["last"].split()
    if not words:
        return None
    topic = " ".join(words)
    TOPIC["last"] = topic
    hits = []
    for name, text in sources:
        hay = (name + " " + text).lower()
        if all(re.search(r"\b" + re.escape(w), hay) for w in words):
            lines = [l.strip() for l in str(text).splitlines() if any(w in l.lower() for w in words)]
            hits.append(f"{name}: " + " ".join(lines)[:600])
    head = "Box: you can read only your shelf and your memory; you have no other files and no other access."
    if "access" in low:
        head += " Say so plainly."
    if hits:
        return head + f" About «{topic}», this is what you have: " + " | ".join(hits)[:1200]
    return head + (f" You have nothing about «{topic}», not on your shelf and not in your memory. Say plainly that you"
                   f" don't know it; the captain can put a note about it on your shelf. Never make it up.")


def continuity_note(msg, history):
    """his short or vague reply read against her last message (his «continuity checks», 27 Nov 2026): the box quotes her
    last words back to her, so «yes do it» answers what she just asked (pure; selftested); None = no need"""
    words = re.findall(r"[a-z']+", str(msg).lower())
    last = next((h["content"] for h in reversed(history or []) if h.get("role") == "assistant"), "")
    if not last or not words:
        return None
    vague = len(words) <= 6 or bool(VAGUE.match(str(msg).strip())) or bool(set(words) & {"it", "that", "this", "those", "them"}) and len(words) <= 12
    if not vague:
        return None
    return f"Box: he is answering your last message, which was: «{last[:300]}». Read his words as a reply to it."


def meta_talk(reply):
    """her reply talks ABOUT his request instead of doing it (his word, 27 Nov 2026): true when it describes the asking
    (pure; selftested)"""
    return bool(META.search(str(reply)))


def drop_repeats(reply, earlier):
    """her reply without the sentences she already said in her last replies or copied from her seed's examples (his
    screenshot, 28 Nov 2026: «The Elite Chat writes my call-outs» in every reply); a sentence of under three words stays,
    and so does the whole reply when every sentence would go (pure; selftested)"""
    import difflib
    def runs(w):
        return {" ".join(w[i:i + 5]) for i in range(len(w) - 4)}
    seen = [squash(s) for e in earlier for s in re.split(r"(?<=[.!?])\s+", str(e)) if len(squash(s).split()) >= 3]
    seen_runs = set().union(*[runs(k.split()) for k in seen]) if seen else set()
    def again(s):
        k = squash(s)
        return len(k.split()) >= 3 and (any(difflib.SequenceMatcher(None, k, x).ratio() > 0.8 for x in seen) or bool(runs(k.split()) & seen_runs))
    sents = re.split(r"(?<=[.!?])\s+", str(reply).strip())
    keep = [s for s in sents if not again(s)]
    return " ".join(keep).strip() if any(len(squash(s).split()) >= 3 for s in keep) else str(reply)


def drop_meta(reply):
    """her reply without the sentences that talk ABOUT his request (META); when every sentence does, it is kept whole,
    so she never goes silent (pure; selftested)"""
    sents = re.split(r"(?<=[.!?])\s+", str(reply).strip())
    keep = [s for s in sents if not META.search(s)]
    return " ".join(keep).strip() if any(re.search(r"[A-Za-z]{2}", re.sub(r"\[[^\]]*\]", "", s)) for s in keep) else str(reply)


def trim_to_sentence(text):
    """a reply the brain stopped mid-sentence, cut back to its last full sentence; a tag right after it stays; with no
    sentence end anywhere, it is kept and ends with «...» (pure; selftested)"""
    t = str(text).rstrip()
    ends = list(re.finditer(r"[.!?…][\"'»”)]*(?:\s*\[[a-z ]{2,20}\])*", t))
    if not ends:
        return t + "..."
    return t[:ends[-1].end()].rstrip()


def speech_only(text):
    """what her voice should say from a brain reply (selftested): no «Here's my reply», no «Rook:» or «Nicole:» labels,
    no invented «Box:» lines, no markdown stars, her tags cleaned, one line"""
    t = str(text).replace("*", "")
    t = re.sub(r"(?im)^\s*box:.*$", "", t)
    t = re.sub(r"(?i)\bbox:[^.!?\n]*[.!?]?", "", t)
    t = re.sub(r"(?is)^.{0,120}?here'?s my (reply|response|answer)\s*[:.]\s*", "", t.strip())
    t = re.sub(r"(?i)here'?s my (reply|response|answer)\s*:\s*", "", t)
    t = re.sub(r"(?is)^.{0,40}?\bhere'?s [^:\n]{0,80}:\s*", "", t.strip())
    if re.search(r"(?i)\b(?:asked\s*:|rook (?:asks|adds|says)\b)", t) and re.search(r"(?i)\b(?:you say|your reply|your answer|you reply)\s*:", t):
        # her seed's example scaffold leaked, or she scripted a chat: only what follows its last «You say:», up to the next «Rook adds»
        t = re.sub(r"(?is)^.*\b(?:you say|your reply|your answer|you reply)\s*:\s*", "", t)
        cut = re.split(r"(?i)\b(?:then )?rook (?:asks|adds|says)(?: you)?(?: again)?\b", t)[0]
        t = cut if re.search(r"[A-Za-z]{2}", cut) else t
    t = re.sub(r"(?is)\basked\s*:[^.!?\n]*[.!?]?\s*", "", t)
    t = re.sub(r"(\[[a-z ]{2,20}\])\s*:", r"\1", t)   # «[happy]:» is a script's label: the tag stays, the colon goes
    t = re.sub(r"(?i)\s*\([^()]{0,60}\b(?:stretch|tags?|sounds?|emphasis)\b[^()]{0,60}\)", "", t)   # her stage notes are not for her voice
    t = re.sub(r"\s*-{3,}\s*", " ", t)   # a «---» divider is not for her voice
    t = re.sub(r"(?im)^\s*(rook|nicole|captain)\s*:\s*", "", t.strip())
    t = re.sub(r"(?m)^\s*(?:\d+[.)]|[-•])\s+", "", t)          # no numbered or bulleted lists in speech
    t = re.sub(r"(?<=[.!?])\s+(?:\d+[.)]|[-•])\s+", " ", t)
    stage = {"giggle": "chuckle", "giggles": "chuckle", "chuckles": "chuckle", "laughs": "laugh", "sighs": "sigh", "gasps": "gasp", "groans": "groan"}
    t = re.sub(r"(?i)(?:^|(?<=[.!?…]\s))(giggles?|chuckles?|laughs?|sighs?|gasps?|groans?)\b[.!]?",
               lambda m: "[" + stage.get(m.group(1).lower(), m.group(1).lower()) + "]", t)   # a written stage word becomes her real sound
    t = re.sub(r"\s*(?:<3+|[:;]-?[()DPp*3])(?=\s|$|[.!?,…])", "", t)   # «<3» and «:)» are for reading, not for her voice
    t = re.sub(r"(?i)\((giggles?|chuckles?|laughs?|sighs?|gasps?|groans?)\)", lambda m: "[" + stage.get(m.group(1).lower(), m.group(1).lower()) + "]", t)
    t = re.sub(r"\(\s*\)", "", t)   # an empty «()» left behind is not for her voice
    t = clean_tags(t)
    seen, out = set(), []
    for sent in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", t).strip()):   # a sentence said twice is said once
        k = squash(sent)
        if k and k in seen:
            continue
        seen.add(k)
        out.append(sent)
    return " ".join(out).strip()


def clean_tags(text):
    """her own tags only: a known tag stays, an invented one becomes the known tag inside it ([dramatic whispering] ->
    [whispering]), a pause becomes «...», and anything else goes, so her voice never reads a bracket aloud (selftested)"""
    def fix(m):
        t = m.group(1).strip().lower()
        if t in KNOWN_TAGS:
            return "[" + t + "]"
        if any(w in t for w in ("pause", "beat", "silence")):
            return "..."
        hit = next((k for k in sorted(KNOWN_TAGS, key=len, reverse=True) if k in t), None)
        return ("[" + hit + "]") if hit else ""
    return re.sub(r"\[([^\[\]]{1,40})\]", fix, text)


def drop_echo(msg, reply):
    """her reply without a first sentence that only repeats the message back (pure; selftested)"""
    import difflib
    parts = re.split(r"(?<=[.!?])\s+", str(reply).strip(), maxsplit=1)
    body = re.sub(r"^\(A request from [^)]*\)\s*", "", str(msg))
    if len(parts) == 2 and difflib.SequenceMatcher(None, squash(parts[0]), squash(body)).ratio() > 0.7:
        return parts[1]
    return reply


def request_misses(req, reply):
    """a chat's request said back word for word, or an «ask» that came out with no question (pure; selftested)"""
    import difflib
    body = re.sub(r"^\(A request from [^)]*\)\s*", "", str(req))
    out = []
    if re.search(r"\bask\b", body, re.I) and "?" not in str(reply):
        out.append("a question to the captain")
    if difflib.SequenceMatcher(None, squash(body), squash(reply)).ratio() > 0.75:
        out.append("your own words, not the request's")
    return out


def intent_of(msg, shelf_names=(), now=None):
    """the four actions his page's chat can ask for, read from his own words (pure; selftested); None = conversation"""
    t = re.sub(r"^\s*(?:hey\s+)?(?:nicole|computer)[,!.:]?\s*", "", str(msg).strip(), flags=re.I)
    t = re.sub(r"^(?:please|could you|can you|would you)\s+", "", t, flags=re.I).strip()
    low = t.lower().rstrip(" .!")
    now = now or datetime.datetime.now()
    m = re.match(r"remember(?:\s+that)?\s+(.+)", t, re.I)
    if m and not low.endswith("?") and not re.match(r"remember\s+(when|how|what|if|the time)\b", low):
        return ("remember", m.group(1).rstrip(" .!"))
    m = re.match(r"remind me (?:in\s+(\d{1,4})\s*([a-z]+)|at\s+(\d{1,2})[:.](\d{2}))\s+(?:to\s+|about\s+|that\s+)?(.+)", t, re.I)
    if m:
        if m.group(1):
            unit = UNITS.get(m.group(2).lower())
            secs = int(m.group(1)) * unit if unit else 0
            if not 0 < secs <= 86400:
                return None
            due = now + datetime.timedelta(seconds=secs)
        else:
            h, mi = int(m.group(3)), int(m.group(4))
            if h > 23 or mi > 59:
                return None
            due = now.replace(hour=h, minute=mi, second=0, microsecond=0)
            if due <= now:
                due += datetime.timedelta(days=1)
        return ("remind", {"due": due.isoformat(timespec="seconds"), "text": m.group(5).rstrip(" .!")})
    if re.search(r"\b(status report|system status|how'?s the (pc|system|card)( doing)?)\b", low):
        return ("status", None)
    if re.match(r"(what'?s|what is) on (your|the) shelf|list (your|the) shelf", low):
        return ("shelf", None)
    m = re.match(r"read(?:\s+me)?\s+(?:the\s+|your\s+)?(?:file\s+)?[\"'«]?(.+?)[\"'»]?(?:\s+(?:from|on|off) (?:your|the) shelf)?$", low)
    if m:
        name = m.group(1).strip()
        for n in shelf_names:
            if name in (n.lower(), os.path.splitext(n)[0].lower()):
                return ("read", n)
    for n in shelf_names:   # a looser ask (his words, 28 Nov 2026): «wanna read some TT content», «but TT content?»
        stem = os.path.splitext(n)[0].lower()
        if stem in ("nicole", "welcome"):   # her own name is in half his messages
            continue
        w = re.escape(stem)
        if re.search(rf"\b(read|recite|share|give me|tell me)\b.*\b{w}\b", low) or re.search(rf"\b{w}\s+(content|text|post|posts|stuff|tenets)\b", low):
            return ("read", n)

    def secs(num, unit):
        u = UNITS.get(unit)
        return int(num) * u if u else None
    m = re.search(r"(?:rest|park)\s+(?:your\s+voice\s+)?after\s+(\d{1,5})\s*([a-z]+)", low)
    if m and secs(*m.groups()) is not None:
        return ("set", {"idle_park_s": secs(*m.groups())})
    m = re.search(r"brain\s+(?:should\s+)?(?:to\s+)?sleeps?\s+after\s+(\d{1,5})\s*([a-z]+)|sleep\s+your\s+brain\s+after\s+(\d{1,5})\s*([a-z]+)", low)
    if m:
        g = [x for x in m.groups() if x]
        if secs(*g) is not None:
            return ("set", {"brain_idle_s": secs(*g)})
    if re.search(r"\b(no|turn off|stop|disable)\s+(the\s+)?quiet hours\b", low):
        return ("set", {"quiet": None})
    m = re.search(r"quiet hours\s+(?:from\s+)?(\d{1,2})(?::|\.)?(\d{2})?\s*(?:to|until|till|-)\s*(\d{1,2})(?::|\.)?(\d{2})?", low)
    if m:
        return ("set", {"quiet": [f"{int(m.group(1)):02d}:{m.group(2) or '00'}", f"{int(m.group(3)):02d}:{m.group(4) or '00'}"]})
    m = re.search(r"in quiet hours,?\s+(hold|whisper|stay silent|be silent|silent|keep quiet)", low)
    if m:
        return ("set", {"quiet_mode": {"hold": "hold", "whisper": "whisper"}.get(m.group(1), "silent")})
    m = re.search(r"\b(warm|deep|pulse|bells)\s+alarm\b|alarm(?:\s+sound)?\s+(?:to\s+)?(warm|deep|pulse|bells)\b", low)
    if m:
        return ("set", {"alarm_sound": m.group(1) or m.group(2)})
    if re.search(r"\b(no|turn off)\s+(the\s+)?repeat guard\b", low):
        return ("set", {"cooldown_s": 0})
    m = re.search(r"repeat guard\s+(?:to\s+|of\s+)?(\d{1,4})\s*([a-z]+)", low)
    if m and secs(*m.groups()) is not None:
        return ("set", {"cooldown_s": secs(*m.groups())})
    return None


def reminders_load(path=None):
    try:
        return json.load(open(path or REMINDERS, encoding="utf-8"))
    except (OSError, ValueError):
        return []


def reminders_save(items, path=None):
    path = path or REMINDERS
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".new"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(items, fh, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def reminder_add(due_iso, text, path=None):
    with REM_LOCK:
        items = reminders_load(path)
        items.append({"due": due_iso, "text": text, "set_at": now_iso()})
        reminders_save(items, path)


def reminders_due(path=None, now=None):
    """the reminders whose time has come, taken out of the file (selftested); a broken entry is kept, never lost"""
    now = now or datetime.datetime.now()
    with REM_LOCK:
        items = reminders_load(path)
        due = []
        for r in items:
            try:
                if datetime.datetime.fromisoformat(r["due"]) <= now:
                    due.append(r)
            except (KeyError, TypeError, ValueError):
                pass
        if due:
            reminders_save([r for r in items if r not in due], path)
    return due


def reply_budget(computer, performing=False):
    """her reply's token budget from his page's «Her replies» (medium, 150, until he picks): a performance gets 1.6 times
    that, so medium keeps today's 150 for talk and 240 for a performance"""
    try:
        base = int((computer.cfg.get("reply_tokens") if computer is not None else None) or 150)
    except (TypeError, ValueError):
        base = 150
    return min(600, int(base * 1.6)) if performing else base


# ---------- the kit's own: opt-ins, her shelf, the box's actions and one turn with her brain ----------
OPTINS = {"voice_play": "her voice-play library: the sound palette (nicole\\SOUNDS.md), the performer (sound tags, stretched words, "
                        "emphasis) and the Sound lab on her page",
          "seed_stash": "the Seed Stash: a starter for small local models (nicole\\seed-stash\\), read into her seed"}
STASH_DIR = os.path.join(NICOLE_DIR, "seed-stash")
STASH_CAP = 6000


def optins(cfg):
    """which opt-ins are on: each is off unless the config says true (chosen at install, by OPT-INS.bat or by her page's
    switch); turning one off only stops reading its files, it removes nothing (selftested)"""
    o = (cfg or {}).get("optins") or {}
    return {k: o.get(k) is True for k in OPTINS}


def stash_text(folder=None):
    """the Seed Stash's starter for her seed when it is opted in and its files are there: START.md, comments stripped,
    cut at STASH_CAP; "" while the stash has not shipped (selftested)"""
    p = os.path.join(folder or STASH_DIR, "START.md")
    try:
        return strip_comments(open(p, encoding="utf-8", errors="replace").read())[:STASH_CAP]
    except OSError:
        return ""


def shelf_sources(folder=None, cap=200000):
    """her shelf files whole (each up to cap characters, comments stripped) and her memory, as (name, text) pairs for
    knowledge_note, so a question finds a line anywhere in a file, not only in its first part; and the shelf's file names"""
    folder = folder or NICOLE_DIR
    shelf = os.path.join(folder, "shelf")
    names = sorted(n for n in os.listdir(shelf) if n.lower().endswith((".md", ".txt"))) if os.path.isdir(shelf) else []
    srcs = []
    for n in names:
        try:
            srcs.append(("your shelf file " + n, strip_comments(open(os.path.join(shelf, n), encoding="utf-8", errors="replace").read(cap))))
        except OSError:
            pass
    try:
        srcs.append(("your memory", strip_comments(open(os.path.join(folder, "MEMORY.md"), encoding="utf-8").read())))
    except OSError:
        pass
    return names, srcs


def do_intent(it, folder=None, status=None, set_config=None):
    """carries out one action from the page and returns the note her brain confirms, starting «Box:»; status() and
    set_config(changes) come from the ship's computer (the speak box's do_intent, the kit's way)"""
    kind, data = it
    folder = folder or NICOLE_DIR
    shelf = os.path.join(folder, "shelf")
    if kind == "remember":
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "MEMORY.md"), "a", encoding="utf-8") as fh:
            fh.write(f"- {datetime.datetime.now():%Y-%m-%d %H:%M}: {data}\n")
        return f"Box: saved to your memory: {data}"
    if kind == "remind":
        reminder_add(data["due"], data["text"], os.path.join(folder, "reminders.json"))
        return f"Box: reminder set for {data['due'][11:16]}: {data['text']}"
    if kind == "shelf":
        names = sorted(n for n in os.listdir(shelf) if n.lower().endswith((".md", ".txt"))) if os.path.isdir(shelf) else []
        return ("Box: your shelf holds " + ", ".join(names)) if names else "Box: your shelf is empty."
    if kind == "read":
        with open(os.path.join(shelf, data), encoding="utf-8", errors="replace") as fh:
            return f"Box: here is the shelf file {data}:\n{strip_comments(fh.read(6144))}"
    if kind == "status" and status is not None:
        return "Box: " + str(status())
    if kind == "set" and set_config is not None:
        r = set_config(data)
        if "refused" in r:
            return "Box: that setting was refused."
        s = r.get("saved") or {}
        return ("Box: setting changed: " + ", ".join(f"{k} {v[0]} -> {v[1]}" for k, v in s.items())) if s else "Box: no change, it was already set that way."
    return ""


def nicole_turn(msg, history, brain, cfg=None, from_page=True, folder=None, fill=None, status=None, set_config=None):
    """one turn with her brain, as in the speak box it was built in: the box's action first (the page only), what she really
    has about a topic asked after, a vague reply read against her last message, her seed with its examples as real
    exchanges, the check for every asked part with one more try, talk ABOUT the request dropped, nothing she said just now
    said again, and the performer last when voice play is opted in. brain(messages, max_tokens) returns (text,
    finish_reason, completion_tokens); fill fills {captain}. A chat's request (from_page False) keeps no history"""
    cfg = cfg or {}
    fill = fill or (lambda s: s)
    folder = folder or NICOLE_DIR
    on = optins(cfg)
    note, acted = "", False
    if from_page:
        names, srcs = shelf_sources(folder)
        it = intent_of(msg, names)
        acted = bool(it)
        if it:
            note = do_intent(it, folder, status, set_config)
        else:   # a question about something: what she really has about it, or a plain «you have nothing»
            note = knowledge_note(msg, srcs) or ""
        if history:   # a vague reply read against her last message
            cont = continuity_note(msg, history)
            if cont:
                note = (note + "\n" if note else "") + cont
    ask = ("\n\nRead the captain a few lines from this note, the way they asked, keeping its words true." if note.startswith("Box: here is the shelf file")
           else "\n\nAnswer from this note only, honestly and briefly." if note.startswith("Box: you can read only")
           else "\n\nConfirm it to the captain in one or two short sentences, in your own words." if note else "")
    turn = list(history or []) + [{"role": "user", "content": msg + (f"\n\n({note})" if note else "") + ask}]
    head = [dict(m, content=fill(m["content"])) for m in seed_messages(folder)]
    if on["seed_stash"]:
        st = stash_text(os.path.join(folder, "seed-stash"))
        if st:
            head[0] = dict(head[0], content=head[0]["content"] + "\n\n## Your Seed Stash\n" + fill(st))
    items = asked_items(msg)

    def problems(r):   # every asked part; for a chat's request also its own words, and a question when it asks one
        return (missing_parts(items, r) + ([] if from_page else request_misses(msg, r))
                + (["doing it instead of talking about it"] if meta_talk(r) else []))
    budget = reply_budget(types.SimpleNamespace(cfg=cfg), bool(items))

    def say(messages):
        text, finish, tokens = brain(messages, budget)
        return speech_only(trim_to_sentence(text) if finish == "length" else text), {"finish": finish, "tokens": tokens}
    reply, info = say(head + turn)
    reply = drop_echo(msg, reply)
    miss = problems(reply)
    if any(m.startswith(("a question", "your own words", "doing it")) or (m.startswith('"') and " " in m) for m in miss):
        again, info2 = say(head + turn + [{"role": "assistant", "content": reply},
                                          {"role": "user", "content": ("Don't describe or discuss what I asked. Just do it, right now, as yourself. " if "doing it instead of talking about it" in miss else "")
                                           + "Try once more, and this time include " + " and ".join(m for m in miss if not m.startswith("doing it")) + "."}])
        again = drop_echo(msg, again)
        miss2 = problems(again)
        if len(miss2) < len(miss):
            reply, miss, info = again, miss2, info2
    if meta_talk(reply):   # still talking about it after the retry: those sentences go, the doing stays
        reply = drop_meta(reply)
    reply = drop_repeats(reply, [m["content"] for m in (history or []) if m.get("role") == "assistant"][-2:]
                         + [m["content"] for m in head if m.get("role") == "assistant"])
    if on["voice_play"]:   # the performer: every asked sound, in the asker's order (the voice-play opt-in)
        pal = load_palette(os.path.join(folder, "SOUNDS.md"))
        reply = perform(reply, re.sub(r"^\(A request from [^)]*\)\s*", "", msg), str(cfg.get("delivery") or "off"), pal)
    miss = problems(reply)
    if history is not None and from_page:
        history.extend([{"role": "user", "content": msg + (f"\n\n({note[:300]})" if note else "")}, {"role": "assistant", "content": reply}])
        del history[:-8]   # a 3B brain drifts with a long chat behind it: the last 4 exchanges
    return {"reply": reply, "missed": miss, "note": note, "acted": acted, "items": len(items), "ran_long": info.get("finish") == "length",
            "tokens": info.get("tokens"), "budget": budget}


def selftest():
    import tempfile, shutil
    ok, fails = True, []

    def chk(name, cond):
        nonlocal ok
        ok &= bool(cond)
        if not cond:
            fails.append(name)
    pal = load_palette(os.path.join(tempfile.gettempdir(), "no-such-sounds.md"))
    msg = "do a long uhmmm and then sigh"
    out = perform("Sure thing, captain! Here you go.", msg, "off", pal)
    chk("perform order", out.startswith("Uhmmm...") and out.index("Uhmmm") < out.index("[sigh]") and missing_parts(asked_items(msg), out) == [])
    chk("perform count", perform("Okay.", 'say "nooo" three times', "off", pal).lower().count("nooo") == 3)
    chk("knowledge miss", "nothing about «seed stash»" in knowledge_note("ok what about the Seed Stash?", []))
    chk("knowledge self", "this is what you have" in knowledge_note("tell me about yourself", [("your shelf file Nicole.md", "# Nicole, the ship's computer")]))
    chk("knowledge none", knowledge_note("how are you?", []) is None)
    chk("knowledge generic", "Rook" not in knowledge_note("what about the moon?", []))
    hist = [{"role": "assistant", "content": "Shall I sing you a little song, captain?"}]
    chk("continuity", "Shall I sing" in (continuity_note("yes do it", hist) or ""))
    chk("trim", trim_to_sentence("Hello there. I was going to say the") == "Hello there.")
    chk("speech labels", speech_only("Of course. Here's my reply:\nRook: hi there. Box: done.") == "hi there.")
    chk("speech stars", speech_only("[laugh] *Okay*, captain!") == "[laugh] Okay, captain!")
    chk("speech parens", speech_only("Yes... () fine (laughs) okay.") == "Yes... fine [laugh] okay.")
    chk("speech scaffold", speech_only('Oh! Asked: Say hi and groan. Your reply: Hi there [groan].') == "Hi there [groan].")
    chk("speech divider", speech_only("Uhmmm... I miss it. --- And now, back to you.") == "Uhmmm... I miss it. And now, back to you.")
    chk("speech heart", speech_only("Fun little shenanigans <3.") == "Fun little shenanigans.")
    chk("speech list", speech_only("1. Hum a little. 2. Hum a little. - [sigh] There.") == "Hum a little. [sigh] There.")
    chk("meta", meta_talk("Let's dive right into your delightful world of tags, shall we?") and not meta_talk("[gasp] Oh! There it is."))
    chk("drop meta", drop_meta("Ohhh, captain! Let's dive into some playful language here. [laugh] Psst... I keep a spare chime.")
        == "Ohhh, captain! [laugh] Psst... I keep a spare chime.")
    chk("drop meta whole", drop_meta("Let's dive into your request.") == "Let's dive into your request.")
    chk("repeats", drop_repeats("Systems are green and steady. Want a little song?", ["Systems are green and steady."]) == "Want a little song?")
    chk("repeats whole", drop_repeats("Systems are green and steady.", ["Systems are green and steady."]) == "Systems are green and steady.")
    chk("line cap", line_cap({"cap": 1200}, 300) == 1200 and line_cap(None, 300) == 300 and line_cap({"cap": "x"}, 300) == 300)
    chk("optins off", optins({}) == {"voice_play": False, "seed_stash": False} and optins({"optins": {"voice_play": "yes"}})["voice_play"] is False)
    chk("optins on", optins({"optins": {"voice_play": True}})["voice_play"] is True)
    td = tempfile.mkdtemp(prefix="nicole-core-")
    try:
        chk("persona", seed_prompt(td) == PERSONA and seed_messages(td) == [{"role": "system", "content": PERSONA}])
        open(os.path.join(td, "SEED.md"), "w", encoding="utf-8").write("You are Nicole, fond of {captain}.\nExamples. Form only.\nAsked: say hi. You say: Hi there, captain!\n")
        open(os.path.join(td, "MEMORY.md"), "w", encoding="utf-8").write("<!-- empty -->\n")
        sm = seed_messages(td)
        chk("seed messages", len(sm) == 3 and sm[1] == {"role": "user", "content": "Say hi."} and sm[2]["content"] == "Hi there, captain!"
            and "Asked:" not in sm[0]["content"] and "Background only" in sm[0]["content"] and "when the captain asks" in sm[0]["content"])
        os.makedirs(os.path.join(td, "shelf"))
        open(os.path.join(td, "shelf", "Moon.md"), "w", encoding="utf-8").write("# Moon\n" + "filler line\n" * 400 + "The third moon hums at night.\n")
        names, srcs = shelf_sources(td)
        chk("shelf whole", names == ["Moon.md"] and "hums at night" in (knowledge_note("tell me about the third moon", srcs) or ""))
        seen = []

        def brain(messages, max_tokens):
            seen.append((messages, max_tokens))
            return "Let's dive into your request. Hi there, captain! [laugh] The moon hums.", "stop", 12
        h = []
        r = nicole_turn("tell me about the third moon", h, brain, {"reply_tokens": 100}, folder=td, fill=lambda s: s.replace("{captain}", "Commander"))
        chk("turn reply", r["reply"] == "[laugh] The moon hums." and r["budget"] == 100 and len(h) == 2)
        chk("turn seed", seen[0][0][0]["content"].startswith("You are Nicole, fond of Commander.") and "hums at night" in seen[0][0][-1]["content"])
        r2 = nicole_turn("laugh twice", None, lambda m, n: ("Okay, captain.", "stop", 3), {"optins": {"voice_play": True}}, folder=td)
        chk("turn performer on", "[laugh]" in r2["reply"])
        r3 = nicole_turn("laugh twice", None, lambda m, n: ("Okay, captain.", "stop", 3), {}, folder=td)
        chk("turn performer off", "[laugh]" not in r3["reply"])
        r4 = nicole_turn("(A request from the build chat) say the build is green", [], lambda m, n: ("The build is green, captain.", "length", 9), {}, from_page=False, folder=td)
        chk("turn request", r4["reply"] == "The build is green, captain." and r4["ran_long"])
        chk("stash none", stash_text(os.path.join(td, "seed-stash")) == "")
        os.makedirs(os.path.join(td, "seed-stash"))
        open(os.path.join(td, "seed-stash", "START.md"), "w", encoding="utf-8").write("<!-- c -->Start small.\n")
        seen.clear()
        nicole_turn("hi", [], brain, {"optins": {"seed_stash": True}}, folder=td)
        chk("stash on", "## Your Seed Stash\nStart small." in seen[0][0][0]["content"])
        seen.clear()
        nicole_turn("hi", [], brain, {}, folder=td)
        chk("stash off", "Seed Stash" not in seen[0][0][0]["content"])
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("selftest:", "PASS" if ok else "FAIL " + ", ".join(fails))
    return 0 if ok else 1


if __name__ == "__main__":
    import sys
    sys.exit(selftest())
