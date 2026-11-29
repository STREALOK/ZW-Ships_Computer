"""prompt_costs.py - ZW Ship's Computer: measures her prompt's token costs on your own local brain, so the budget on her page
and the module loader count real tokens, not guesses. It asks the brain's /tokenize for her seed (as she sends it) and for
each module in nicole\\modules.json, and writes nicole\\prompt-costs.json.
Use: prompt_costs.py [--url http://127.0.0.1:8081] | --selftest | --help
Her brain must be awake: chat with her once, or press «Wake her brain» on her page. Run it again after you change her seed,
her shelf or modules.json. Made by Rook and Claudia, 2026.
"""
import datetime, json, os, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nicole_core as core


def module_key(m):
    """the name load_modules looks a module's cost up by"""
    f = m["file"]
    return ("shelf: " + os.path.basename(f)) if f.startswith("shelf/") else (f + " (palette)" if f == "SOUNDS.md" else f)


def measure(count, folder=None, captain="Commander"):
    """her seed's system text (her captain's name filled in) and each module, counted by count(text) -> tokens"""
    folder = folder or core.NICOLE_DIR
    seed = core.seed_messages(folder)[0]["content"].replace("{captain}", captain)
    rows = [{"piece": "seed (system text)", "tokens": count(seed)}]
    _cap, mods = core.load_modules(os.path.join(folder, "modules.json"))
    for m in mods:
        rows.append({"piece": module_key(m), "tokens": count(m["text"])})
    return {"measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"), "seed_prompt_today": rows[0]["tokens"], "rows": rows}


def tokenizer(url):
    def count(text):
        req = urllib.request.Request(url.rstrip("/") + "/tokenize", data=json.dumps({"content": text}).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        return len(json.loads(urllib.request.urlopen(req, timeout=30).read())["tokens"])
    return count


def selftest():
    import tempfile, shutil
    td = tempfile.mkdtemp(prefix="prompt-costs-")
    ok = True
    try:
        os.makedirs(os.path.join(td, "shelf"))
        open(os.path.join(td, "SEED.md"), "w", encoding="utf-8").write("You are Nicole, fond of {captain}.\n")
        open(os.path.join(td, "shelf", "Moon.md"), "w", encoding="utf-8").write("The moon hums.\n")
        json.dump({"cap_tokens": 2048, "modules": [{"name": "Moon", "file": "shelf/Moon.md", "mode": "auto", "triggers": ["moon"]}]},
                  open(os.path.join(td, "modules.json"), "w", encoding="utf-8"))
        r = measure(lambda t: len(t.split()), td)
        ok &= r["seed_prompt_today"] == len("You are Nicole, fond of Commander.".split()) and r["rows"][1] == {"piece": "shelf: Moon.md", "tokens": 3}
        json.dump(r, open(os.path.join(td, "prompt-costs.json"), "w", encoding="utf-8"))
        ok &= core.load_modules(os.path.join(td, "modules.json"))[1][0]["measured"] is True
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("selftest:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main(argv):
    if argv[:1] in (["--help"], ["-h"]):
        print(__doc__)
        return 0
    if argv[:1] == ["--selftest"]:
        return selftest()
    url = argv[argv.index("--url") + 1] if "--url" in argv else "http://127.0.0.1:8081"
    try:
        r = measure(tokenizer(url))
    except OSError as e:
        print(f"her brain is not answering at {url}: chat with her once, or press «Wake her brain» on her page, then run this again ({e!r:.80})")
        return 2
    p = os.path.join(core.NICOLE_DIR, "prompt-costs.json")
    with open(p + ".new", "w", encoding="utf-8", newline="\n") as fh:
        json.dump(r, fh, ensure_ascii=False, indent=1)
    os.replace(p + ".new", p)
    for row in r["rows"]:
        print(f"  {row['piece']:<24} {row['tokens']:>5} tokens")
    print("written:", p)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
