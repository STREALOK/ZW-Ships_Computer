"""optin.py - ZW Ship's Computer: its opt-ins, each off unless you choose it.
  voice_play   the ship’s voice-play library: the sound palette (nicole\\SOUNDS.md), the performer (sound tags, stretched words,
               «emphasis») and the Sound lab on its page
  seed_stash   the Seed Stash: a starter for small local models (nicole\\seed-stash\\), read into its seed
  guest_voices guest voices in play: another voice may say a play line, then names itself (config\\guests.json)
Try it plain first, then add one at a time, so you notice what each one changes.
Use: optin.py                 shows each one and asks (Enter keeps it as it is)
     optin.py voice_play on   or off; the same for seed_stash
     optin.py --list | --selftest | --help
The switch is saved in config\\computer.json (the same one its page's Opt-ins card sets); a running ship's computer takes
it at its next start, its page's switch at once. Turning one off only stops reading its files: it removes nothing.
Made by Rook and Claudia, 2026.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nicole_core as core
import ships_computer as sc


def current(cfg=None):
    return core.optins(cfg if cfg is not None else sc.load_cfg())


def set_one(name, on, path=None):
    """one opt-in on or off in config\\computer.json, the others kept; returns the saved diff"""
    if name not in core.OPTINS:
        raise SystemExit(f"no opt-in called {name}: " + ", ".join(core.OPTINS))
    o = dict(current())
    o[name] = bool(on)
    return sc.save_config({"optins": o}, path)


def show(o):
    for k, about in core.OPTINS.items():
        print(f"  {k:<11} {'ON ' if o[k] else 'off'}  {about}")
    if not os.path.exists(os.path.join(core.STASH_DIR, "START.md")):
        print("  (the Seed Stash has not shipped in this kit yet: its switch is ready for it)")


def selftest():
    import json, tempfile, shutil
    td = tempfile.mkdtemp(prefix="optin-")
    ok = True
    try:
        p = os.path.join(td, "computer.json")
        json.dump({"captain": "Commander", "optins": {"voice_play": False, "seed_stash": False}}, open(p, "w", encoding="utf-8"))
        hist, log = os.path.join(td, "history"), os.path.join(td, "changes.jsonl")
        d = sc.save_config({"optins": {"voice_play": True, "seed_stash": False}}, p, hist, log)
        c = json.load(open(p, encoding="utf-8"))
        ok &= d == {"optins": [{"voice_play": False, "seed_stash": False}, {"voice_play": True, "seed_stash": False}]}
        ok &= c["captain"] == "Commander" and core.optins(c) == {"voice_play": True, "seed_stash": False, "guest_voices": False}
        ok &= core.optins({}) == {"voice_play": False, "seed_stash": False, "guest_voices": False}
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
    if argv[:1] == ["--list"]:
        show(current())
        return 0
    if len(argv) == 2 and argv[1] in ("on", "off"):
        d = set_one(argv[0], argv[1] == "on")
        print(f"{argv[0]}: {argv[1]}" + ("" if d else " (it already was)") + ". It takes it at its next start; its page's switch works at once.")
        return 0
    if argv:
        print(__doc__)
        return 1
    print("Its opt-ins, each off unless you choose it. Try it plain first, then add one at a time.\n")
    o = current()
    show(o)
    for k in core.OPTINS:
        a = input(f"\n{k} on? [y/n, Enter keeps {'on' if o[k] else 'off'}] ").strip().lower()
        if a in ("y", "yes", "n", "no"):
            set_one(k, a.startswith("y"))
    print()
    show(current())
    print("\nIt takes these at its next start (STOP.bat, then START.bat); its page's Opt-ins card switches at once.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
