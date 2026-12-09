"""chatlab.py - ZW Ship's Computer: Z's conversation tested in text, with no audio at all.

It runs its brain exactly as its ship's computer does (nicole_core.nicole_turn: its seed, its modules, every filter), but
nothing is spoken, nothing is queued, its page's chat and history are never touched, and no action is taken (its shelf,
memory and settings actions are switched off here unless --actions is given).

Every turn keeps every stage (the trace): what was sent and which modules went in, its brain's raw words, each check, the
retry, and the reply after each filter. So a fault names the stage where it starts.

Both directions:
  - how to ask it: the cases hold several phrasings of one intent (a «group»); the tally shows which phrasing works best;
  - how it answers: each reply is measured (words, sounds, on topic, talks about it or does it).

Commands (with the kit's own python, runtime\\venv\\Scripts\\python.exe; its brain must be up, or it is woken as the ship’s computer wakes it):
  chat "<message>"                      one turn as from its page; every stage printed
  request "<text>" [--from CHAT]        one chat's request, worded as it words it (nicole_core.request_turn)
  run [--cases FILE] [--only a,b] [--repeat N]
                                        every case; one line per turn in lab\\chat-runs\\<time>.jsonl, a tally beside it
  tally [RUN.jsonl]                     the tally of a run (the newest by default)
  --selftest                            the checks on fixed replies and a stand-in brain: no brain, no audio

Files: cases in lab\\chat-cases.jsonl (one JSON per line: id, mode page|request, text, from, history, group, intent, expect,
forbid, topic, question, min_words, max_words); runs in lab\\chat-runs\\ (never committed).
Made by Rook and Claudia, 2026.
"""
import argparse, datetime, glob, json, os, re, sys, time, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import nicole_core as core   # noqa: E402
import ships_computer as sc   # noqa: E402


def _cfg():
    try:
        return sc.load_cfg()
    except Exception:
        return json.loads(json.dumps(sc.DEFAULTS))


def _brain_reply(messages, max_tokens=240, temperature=0.9, timeout=90, info=None):
    """its brain, called as the ship's computer calls it (local or GitHub, as config\\install.json says)"""
    text, finish, tokens = sc.Computer.brain_call(types.SimpleNamespace(cfg=_cfg()), messages, max_tokens)
    if info is not None:
        info.update(finish=finish, tokens=tokens, max_tokens=max_tokens, raw=text)
    return core.speech_only(text)


def _ask_nicole(msg, history, computer=None, from_page=True, trace=None):
    """one turn through nicole_core.nicole_turn, its brain being sb.brain_reply (so the selftest can stand one in)"""
    cfg = json.loads(json.dumps(sc.DEFAULTS))
    cfg.update(getattr(computer, "cfg", None) or {})

    def brain(messages, max_tokens):
        info = {}
        text = sb.brain_reply(messages, max_tokens=max_tokens, info=info)
        return info.get("raw", text), info.get("finish"), info.get("tokens")
    return core.nicole_turn(msg, history, brain, cfg, from_page=from_page,
                            fill=lambda s: s.replace("{captain}", str(cfg.get("captain") or "Commander")), trace=trace)


def _brain_wake():
    cfg = _cfg()
    sc.BRAIN_PORT[0] = sc.brain_port(cfg)
    return sc.brain_wake(cfg)


# the names the lab reads (it began beside the maker's own box): its text helpers, its brain, its folders
sb = types.SimpleNamespace(**{k: getattr(core, k) for k in dir(core) if not k.startswith("_")})
sb.LANE, sb.COMPUTER_CFG, sb.Box, sb.Player = sc.ROOT, sc.CFG, sc.Box, sc.Player
sb.brain_reply, sb.ask_nicole, sb.brain_wake = _brain_reply, _ask_nicole, _brain_wake
sb.request_turn = lambda who, text: core.request_turn(who, text, str(_cfg().get("captain") or "the captain"))

LAB = os.path.join(sb.LANE, "lab")
CASES = os.path.join(LAB, "chat-cases.jsonl")
RUNS = os.path.join(LAB, "chat-runs")
SOUND_TAG = re.compile(r"\[([a-z ]{2,30})\]")


def stand_in(cfg_path=None):
    """its box's settings as a read-only stand-in computer: ask_nicole reads its cfg (its replies' length, the delivery
    level), and nothing else of it; nothing is ever written back"""
    try:
        cfg = json.load(open(cfg_path or sb.COMPUTER_CFG, encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    return types.SimpleNamespace(cfg=cfg)


def no_actions():
    """its shelf, memory and settings actions off for the lab: the words are tested, never the deeds"""
    core.intent_of = sb.intent_of = lambda *a, **k: None


def words(text):
    return re.sub(r"\[[^\]]*\]", " ", str(text)).split()


def stems(items):
    return {sb.squash(w)[:5] for w in items if sb.squash(w)}


def score(case, msg, reply):
    """every check on one reply, each True (pass) or False (fail), plus its measures; pure"""
    checks, n = {}, len(words(reply))
    checks["not_filler"] = len(sb.content_words(reply)) >= int(case.get("min_words", 3))
    checks["does_it"] = not sb.meta_talk(reply)
    if case.get("mode") == "request" or case.get("topic"):
        checks["on_topic"] = not sb.off_topic(msg, reply)
    if case.get("mode") == "request":
        checks["carries_message"] = sb.topic_cover(msg, reply) >= 0.5                     # at least half of the request's words of meaning
        checks["no_scaffold"] = sb.drop_scaffold(reply, msg) == re.sub(r"\s{2,}", " ", str(reply)).strip()   # no frame or retry words read back
    if case.get("expect"):
        have = sb.topic_words(reply) | stems(sb.content_words(reply))
        checks["expected_words"] = all(any(sb.squash(x)[:5] in have for x in e.split("|")) for e in case["expect"])   # «grey|gray»: either
    if case.get("forbid"):
        low = sb.squash(reply)
        checks["no_forbidden"] = not any(sb.squash(f) in low for f in case["forbid"])
    if case.get("question"):
        checks["asks_back"] = "?" in str(reply)
    items = sb.asked_items(re.sub(r"^\(A request from [^)]*\)\s*", "", msg))
    if items:
        checks["asked_parts"] = not sb.missing_parts(items, reply)
    if case.get("max_words"):
        checks["short_enough"] = n <= int(case["max_words"])
    measures = {"words": n, "sounds": SOUND_TAG.findall(str(reply)), "question": "?" in str(reply),
                "cover": round(sb.topic_cover(msg, reply), 2) if case.get("mode") == "request" else None}
    return checks, measures


def one_turn(case, computer=None):
    """one case through its brain, with every stage kept; returns the record of the turn"""
    mode = case.get("mode", "page")
    msg = sb.request_turn(case.get("from") or "Chat lab", case["text"]) if mode == "request" else case["text"]
    hist = [dict(m) for m in case.get("history") or []] if mode == "page" else None
    trace, t0 = {}, time.perf_counter()
    try:
        out = sb.ask_nicole(msg, hist, computer if computer is not None else stand_in(), from_page=(mode == "page"), trace=trace)
        reply, err = out["reply"], None
    except Exception as e:   # the brain down, say: kept as the turn's error, never a crash of the run
        out, reply, err = {}, "", repr(e)[:200]
    checks, measures = score(case, msg, reply) if not err else ({"answered": False}, {"words": 0, "sounds": [], "question": False})
    first_fail = next((k for k, v in checks.items() if not v), None)
    return {"ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "case": case.get("id"), "group": case.get("group"),
            "mode": mode, "msg": msg, "reply": reply, "error": err, "checks": checks, "pass": not first_fail and not err,
            "first_fail": first_fail, "measures": measures, "ms": round((time.perf_counter() - t0) * 1000),
            "modules": out.get("modules"), "missed": out.get("missed"), "trace": trace}


def where_it_went_wrong(rec):
    """the first stage at which an off-topic or empty reply appears, read from the trace (pure)"""
    tr, msg = rec.get("trace") or {}, rec.get("msg", "")
    for stage in ("first_raw", "first", "retry_raw", "retry", "after_drop_meta", "after_drop_repeats", "after_perform"):
        if stage in tr and tr[stage] is not None:
            t = tr[stage]
            if (rec.get("mode") == "request" and sb.off_topic(msg, t)) or len(sb.content_words(t)) < 3:
                return stage
    return None


def load_cases(path=None, only=None):
    out = []
    for ln in open(path or CASES, encoding="utf-8"):
        ln = ln.strip()
        if ln and not ln.startswith("#"):
            c = json.loads(ln)
            if not only or c["id"] in only:
                out.append(c)
    return out


def tally(rows):
    """pass rate per case, per group (which phrasing of one intent works best) and per check; its replies' measures"""
    by_case, by_group, by_check = {}, {}, {}
    for r in rows:
        by_case.setdefault(r["case"], []).append(r["pass"])
        if r.get("group"):
            by_group.setdefault(r["group"], {}).setdefault(r["case"], []).append(r["pass"])
        for k, v in r["checks"].items():
            by_check.setdefault(k, [0, 0])
            by_check[k][0 if v else 1] += 1
    rate = lambda xs: f"{sum(xs)}/{len(xs)}"
    w = [r["measures"]["words"] for r in rows if not r.get("error")]
    return {"turns": len(rows), "passed": sum(r["pass"] for r in rows), "errors": sum(bool(r.get("error")) for r in rows),
            "cases": {k: rate(v) for k, v in by_case.items()},
            "groups": {g: {k: rate(v) for k, v in cs.items()} for g, cs in by_group.items()},
            "checks_failed": {k: v[1] for k, v in by_check.items() if v[1]},
            "bad_stages": {c: [where_it_went_wrong(r) for r in rows if r["case"] == c and (not r["pass"] or where_it_went_wrong(r))]
                           for c in by_case if any(where_it_went_wrong(r) or not r["pass"] for r in rows if r["case"] == c)},
            "fallbacks": sum(bool((r.get("trace") or {}).get("fallback_request") or (r.get("trace") or {}).get("fallback_page")) for r in rows),
            "retries_kept": sum(bool((r.get("trace") or {}).get("retry_kept")) for r in rows),
            "reply_words_avg": round(sum(w) / len(w), 1) if w else None,
            "replies_with_sounds": sum(bool(r["measures"]["sounds"]) for r in rows),
            "replies_asking_back": sum(r["measures"]["question"] for r in rows)}


def show(rec):
    tr = rec.get("trace") or {}
    print(f"--- {rec['case']} ({rec['mode']}) {'PASS' if rec['pass'] else 'FAIL at ' + str(rec['first_fail'] or 'error')}  {rec['ms']} ms")
    print("  sent:      ", rec["msg"][:200])
    print("  modules:   ", tr.get("modules"), " left out:", tr.get("left_out"))
    for k in ("first_raw", "first", "first_missed", "retry_raw", "retry", "retry_missed", "retry_kept", "after_drop_meta",
              "after_drop_repeats", "fallback_raw", "after_perform", "final_missed"):
        if k in tr:
            print(f"  {k + ':':<20}", str(tr[k])[:220].replace("\n", " "))
    print("  checks:    ", rec["checks"], " measures:", rec["measures"])
    if rec.get("error"):
        print("  error:     ", rec["error"])
    bad = where_it_went_wrong(rec)
    if bad:
        print("  first bad stage:", bad)


def cmd_run(a):
    no_actions() if not a.actions else None
    sb.brain_wake()
    cases = load_cases(a.cases, set(a.only.split(",")) if a.only else None)
    os.makedirs(RUNS, exist_ok=True)
    path = os.path.join(RUNS, datetime.datetime.now().strftime("%Y%m%dT%H%M%S") + ".jsonl")
    comp, rows = stand_in(), []
    with open(path, "w", encoding="utf-8") as fh:
        for n in range(a.repeat):
            for c in cases:
                rec = one_turn(c, comp)
                rec["repeat"] = n + 1
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n"); fh.flush()
                rows.append(rec)
                print(f"{rec['case']:<22} #{n + 1} {'PASS' if rec['pass'] else 'FAIL ' + str(rec['first_fail'] or 'error'):<22} {rec['reply'][:90]!r}", flush=True)
    t = tally(rows)
    json.dump(t, open(path[:-6] + ".tally.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(t, ensure_ascii=False, indent=1))
    print("run:", path)
    return 0


def selftest():
    ok = True
    # no audio: a box or a player made during a lab turn is a failure
    def refuse(*a, **k):
        raise AssertionError("audio touched in the chat lab")
    sb.Box.__init__, sb.Player.__init__, sb.Player.play = refuse, refuse, refuse
    no_actions()
    canned = {"n": 0, "texts": []}
    def fake_brain(messages, max_tokens=240, temperature=0.9, timeout=90, info=None):
        canned["n"] += 1
        t = canned["texts"].pop(0) if canned["texts"] else "Captain, the guest voices are ready."
        if isinstance(t, Exception):   # a brain that fails, for the retry test
            raise t
        if info is not None:
            info.update(finish="stop", tokens=12, max_tokens=max_tokens, raw=t)
        return sb.speech_only(t)
    sb.brain_reply = fake_brain
    req = {"id": "t-req", "mode": "request", "text": "Tell the captain in one short sentence that guest voices are ready.", "from": "the build chat",
           "expect": ["guest", "voice"]}
    canned["texts"] = ["Captain, the guest voices are ready."]
    r = one_turn(req, stand_in("nonexistent.json"))
    ok &= r["pass"] and r["trace"].get("first_raw") == "Captain, the guest voices are ready." and "after_perform" in r["trace"]
    ok &= "sent" in r["trace"] and "modules" in r["trace"] and r["msg"].startswith("(A request from the build chat.")
    canned["texts"] = ['Uhmmm... "Ava and Benny\'s laughs fill the air as they share their silliest stories."'] * 2
    r = one_turn(req, stand_in("nonexistent.json"))   # off topic twice: the retry was asked, then its box said the message plainly
    ok &= r["pass"] and r["trace"].get("fallback_request") is True and "retry_raw" in r["trace"] and where_it_went_wrong(r) == "first_raw"
    ok &= "guest voices are ready" in r["reply"].lower()
    canned["texts"] = ["Box: Ready with pleasure!", "Commander, the guest voices are ready for you."]
    r = one_turn(req, stand_in("nonexistent.json"))   # a «Box:» line cleared to nothing: the retry's words are kept
    ok &= r["pass"] and r["trace"].get("first") == "" and r["trace"].get("retry_kept") is True and not r["trace"].get("fallback_request")
    canned["texts"] = ["Ava and Benny laugh together.", "Ava and Benny laugh again."]   # the plain fallback is never undone (29 Nov 2026)
    r = one_turn({"id": "t-short", "mode": "request", "text": "Tell the captain that tests passed.", "from": "the build chat"}, stand_in("nonexistent.json"))
    ok &= r["trace"].get("fallback_request") is True and "tests passed" in r["reply"].lower() and "ava" not in r["reply"].lower()
    canned["texts"] = ["Hi, captain!"]                                                   # a right short answer stands, with no retry
    r = one_turn({"id": "t-hi", "mode": "request", "text": "Say hi.", "from": "the build chat"}, stand_in("nonexistent.json"))
    ok &= "hi, captain" in r["reply"].lower() and not r["trace"].get("fallback_request") and "retry_raw" not in r["trace"]
    canned["texts"] = ["Ava and Benny laugh.", RuntimeError("the brain timed out")]     # a failed retry: the turn goes on
    r = one_turn(req, stand_in("nonexistent.json"))
    ok &= r["error"] is None and bool(r["trace"].get("retry_error")) and r["trace"].get("fallback_request") is True
    page = {"id": "t-page", "mode": "page", "text": "Hi Z, how are you?"}
    canned["texts"] = ["Let's dive into your request."] * 2
    r = one_turn(page, stand_in("nonexistent.json"))
    ok &= r["checks"]["does_it"] is False and r["first_fail"] == "does_it"
    ok &= score({"min_words": 3}, "hi", "Uh... hm.")[0]["not_filler"] is False and score({}, "hi", "Good evening, my dear captain.")[0]["not_filler"]
    ok &= score({"question": True}, "x", "Shall I start?")[0]["asks_back"] and not score({"question": True}, "x", "Starting.")[0]["asks_back"]
    t = tally([{"case": "a", "group": "g", "pass": True, "checks": {"x": True}, "measures": {"words": 4, "sounds": [], "question": False}},
               {"case": "b", "group": "g", "pass": False, "checks": {"x": False}, "measures": {"words": 2, "sounds": ["sigh"], "question": True},
                "msg": "", "mode": "page", "trace": {}}])
    ok &= t["groups"] == {"g": {"a": "1/1", "b": "0/1"}} and t["checks_failed"] == {"x": 1} and t["reply_words_avg"] == 3.0
    ok &= canned["n"] >= 4   # the stand-in brain was really asked (never a pass that exercised nothing)
    if os.path.exists(CASES):
        cs = load_cases()
        ok &= len(cs) >= 12 and all({"id", "mode", "text"} <= set(c) for c in cs) and len({c["id"] for c in cs}) == len(cs)
    print("selftest:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", nargs="?", choices=["chat", "request", "run", "tally"])
    ap.add_argument("text", nargs="?")
    ap.add_argument("--from", dest="frm", default="Chat lab")
    ap.add_argument("--cases")
    ap.add_argument("--only")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--actions", action="store_true", help="let its shelf, memory and settings actions run (off by default)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if a.selftest:
        return selftest()
    if a.cmd in ("chat", "request"):
        if not a.text:
            ap.error("the message is missing")
        no_actions() if not a.actions else None
        sb.brain_wake()
        show(one_turn({"id": a.cmd, "mode": "page" if a.cmd == "chat" else "request", "text": a.text, "from": a.frm, "topic": a.cmd == "request"}))
        return 0
    if a.cmd == "run":
        return cmd_run(a)
    if a.cmd == "tally":
        p = a.text or max(glob.glob(os.path.join(RUNS, "*.jsonl")), default=None, key=os.path.getmtime)
        if not p:
            print("no runs yet"); return 1
        print(json.dumps(tally([json.loads(ln) for ln in open(p, encoding="utf-8") if ln.strip()]), ensure_ascii=False, indent=1))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
