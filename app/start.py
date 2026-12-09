"""start.py - ZW Ship's Computer launcher: starts the ship's computer with no windows. Its brain (llama-server, when the
brain is local and installed) wakes on the first chat and sleeps after brain_idle_s; "brain_on_start": true in
config\\computer.json starts it here at once, as before. With --exit-with PID both stop when that process ends: the Observatory plugin passes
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
    rocm = rocm_python()
    if rocm:   # the ship’s voice on the AMD card: it runs from runtime\venv-rocm, where AMD's PyTorch lives
        print("the ship’s voice on the AMD card (experimental): starting from runtime\\venv-rocm", flush=True)
        return subprocess.call([rocm, os.path.abspath(__file__)] + sys.argv[1:])
    sys.path.insert(0, APP)
    import ships_computer as sc
    cfg = sc.load_cfg()
    if cfg.get("brain_on_start") and sc.brain_local(cfg) and not answers(8081):
        brain = sc.brain_start(cfg)   # stopped on quit by the ship's computer's own hook
        print("brain started on 127.0.0.1:8081, pid", brain.pid, flush=True)
    try:
        return sc.main(sys.argv[1:])
    finally:
        for hook in sc.QUIT_HOOKS:
            hook()


def rocm_python(root=None, exe=None):
    """the ROCm environment's python to hand over to, when config\\install.json says mode «amd» and this is not it; else None"""
    import json
    root = root or os.path.dirname(APP)
    exe = exe or sys.executable
    try:
        mode = json.load(open(os.path.join(root, "config", "install.json"), encoding="utf-8-sig")).get("mode")
    except (OSError, ValueError):
        return None
    target = os.path.join(root, "runtime", "venv-rocm", "Scripts", os.path.basename(exe))
    if mode != "amd" or not os.path.exists(target) or os.path.normcase(os.path.abspath(exe)) == os.path.normcase(os.path.abspath(target)):
        return None
    return target


if __name__ == "__main__":
    sys.exit(main())
