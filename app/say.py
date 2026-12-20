"""say.py - make the ship's computer speak a line from a script, a game tool or a shortcut.
  python app\\say.py "Docking complete."            a chime, then the line (steady pace)
  python app\\say.py "Docking complete." --high     spoken even in quiet hours
  python app\\say.py "Hey, captain." --casual       sentences made together, short pauses (chat talk)
  python app\\say.py "Hello." --voice k:af_heart    another voice for this line
  python app\\say.py "Build done." --chat "build script" --task "nightly build"   said after a who-said-it frame
  python app\\say.py "Build done." --chat "build script" --play "Ta-daa!" --guest c:announcer   a play line, in a guest voice
Exit 3 when the ship's computer is not running. Made by Rook and Claudia, 2026.
"""
import argparse, json, sys, urllib.error, urllib.request
if __package__:
    from . import pronunciation as speech
else:
    import pronunciation as speech


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("text")
    ap.add_argument("--high", action="store_true")
    ap.add_argument("--casual", action="store_true")
    ap.add_argument("--voice", default="")
    ap.add_argument("--language", "--lang", choices=speech.MODES, help="pronounce this line only: Church Latin, Classical Latin, Modern Greek or an exact local line")
    ap.add_argument("--preview", action="store_true", help="show the English reading without sending a line (use --voice for local words)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--chat", default="", help="the chat, script or program this comes from, said in the frame")
    ap.add_argument("--app", default="", help="the app it runs in, said in the frame")
    ap.add_argument("--model", default="", help="the model behind it, said in the frame; never guessed")
    ap.add_argument("--task", default="", help="the task, said in the frame")
    ap.add_argument("--asked", default="", help="the request being answered, if any, said in the frame")
    ap.add_argument("--play", default="", help="a play line, after the play marker and after the message")
    ap.add_argument("--guest", default="", help="a guest voice for the play line (the guest-voices opt-in); it names itself after")
    a = ap.parse_args()
    body = {"text": a.text, "priority": "high" if a.high else "normal", "pace": "casual" if a.casual else "steady"}
    if a.preview:
        try:
            reading = speech.render(a.text, a.language, a.voice)
        except ValueError as exc:
            ap.error(str(exc))
        print(json.dumps({"text": a.text, "reading": reading}, ensure_ascii=not sys.stdout.isatty()))
        return 0
    if a.language:
        body["language"] = a.language
    if a.voice:
        body["voice"] = a.voice
    fr = {k: v for k, v in (("chat", a.chat), ("app", a.app), ("model", a.model), ("task", a.task), ("request", a.asked),
                            ("play", a.play), ("guest", a.guest)) if v}
    if fr:   # the who-said-it frame, and any play with its guest
        body["frame"] = fr
    req = urllib.request.Request(f"http://127.0.0.1:{a.port}/announce", data=json.dumps(body).encode("utf-8"),
                                 method="POST", headers={"Content-Type": "application/json"})
    try:
        if a.language:
            with urllib.request.urlopen(f"http://127.0.0.1:{a.port}/voices", timeout=5) as check:
                info = json.load(check)
            if not isinstance(info, dict) or a.language not in (info.get("pronunciations") or []):
                print("start the matching server first; it did not advertise this pronunciation mode")
                return 2
        with urllib.request.urlopen(req, timeout=5) as r:
            print(r.read().decode("utf-8"))
        return 0
    except ValueError:
        print("the server returned an invalid capability response")
        return 2
    except urllib.error.HTTPError as exc:
        print("announcement rejected", exc.code, exc.read(256).decode("utf-8", "replace"))
        return 2
    except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
        print("the ship's computer is not running on port", a.port, "-", repr(e)[:120])
        return 3


if __name__ == "__main__":
    sys.exit(main())
