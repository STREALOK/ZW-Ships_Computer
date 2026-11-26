"""start.py - ZW Ship's Computer launcher: starts the brain (llama-server, when the brain is local and installed) and the
ship's computer, with no windows. With --exit-with PID both stop when that process ends: the Observatory plugin passes
Observatory's own process id, so the computer starts and stops with Observatory. Output goes to logs\\start.log.
Run by START.bat, by the Observatory plugin, and by the installer's last step.
Made by Rook and Claudia, 2026.
"""
import datetime, os, socket, subprocess, sys

APP = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(APP)
LOG = os.path.join(ROOT, "logs", "start.log")
PIDF = os.path.join(ROOT, "runtime", "brain.pid")
LLAMA = os.path.join(ROOT, "runtime", "llama", "llama-server.exe")
GGUF = os.path.join(ROOT, "models", "brain", "Dolphin3.0-Llama3.2-3B-Q4_K_M.gguf")


def answers(port):
    s = socket.socket()
    s.settimeout(1)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def main():
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    fh = open(LOG, "a", encoding="utf-8", buffering=1)
    if sys.stdout is None or os.path.basename(sys.executable).lower() == "pythonw.exe":
        sys.stdout = sys.stderr = fh   # no console under pythonw
    print("--- start", datetime.datetime.now().astimezone().isoformat(timespec="seconds"), " ".join(sys.argv[1:]), flush=True)
    port = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv[:-1] else 8765
    if answers(port):
        print(f"the ship's computer already answers on 127.0.0.1:{port}; this start exits", flush=True)
        return 0
    sys.path.insert(0, APP)
    import ships_computer as sc
    cfg = sc.load_cfg()
    if cfg["brain"].get("mode") == "local" and os.path.exists(LLAMA) and os.path.exists(GGUF) and not answers(8081):
        args = [LLAMA, "-m", GGUF, "--host", "127.0.0.1", "--port", "8081", "-c", "4096"]
        args += ["-ngl", "99"] if cfg.get("brain_gpu") else ["-ngl", "0"]
        brain = subprocess.Popen(args, stdout=fh, stderr=fh, creationflags=0x08000000)   # no window
        with open(PIDF, "w", encoding="ascii") as p:
            p.write(str(brain.pid))

        def stop_brain():
            brain.terminate()
            try:
                os.remove(PIDF)
            except OSError:
                pass
        sc.QUIT_HOOKS.append(stop_brain)
        print("brain started on 127.0.0.1:8081, pid", brain.pid, flush=True)
    try:
        return sc.main(sys.argv[1:])
    finally:
        for hook in sc.QUIT_HOOKS:
            hook()


if __name__ == "__main__":
    sys.exit(main())
