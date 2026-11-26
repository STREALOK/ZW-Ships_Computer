"""say.py - make the ship's computer speak a line from a script, a game tool or a shortcut.
  python app\\say.py "Docking complete."            a chime, then the line (steady pace)
  python app\\say.py "Docking complete." --high     spoken even in quiet hours
  python app\\say.py "Hey, captain." --casual       sentences made together, short pauses (chat talk)
  python app\\say.py "Hello." --voice k:af_heart    another voice for this line
Exit 3 when the ship's computer is not running. Made by Rook and Claudia, 2026.
"""
import argparse, json, sys, urllib.error, urllib.request


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("text")
    ap.add_argument("--high", action="store_true")
    ap.add_argument("--casual", action="store_true")
    ap.add_argument("--voice", default="")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    body = {"text": a.text, "priority": "high" if a.high else "normal", "pace": "casual" if a.casual else "steady"}
    if a.voice:
        body["voice"] = a.voice
    req = urllib.request.Request(f"http://127.0.0.1:{a.port}/announce", data=json.dumps(body).encode("utf-8"),
                                 method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            print(r.read().decode("utf-8"))
        return 0
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        print("the ship's computer is not running on port", a.port, "-", repr(e)[:120])
        return 3


if __name__ == "__main__":
    sys.exit(main())
