"""setbrain.py - writes config\\install.json: which brain the ship's computer chats with, and how it was installed.
  setbrain.py local                  the local brain (llama-server with Dolphin 3.0 Llama 3.2 3B, on this PC)
  setbrain.py github                 GitHub Models (your own GitHub token, set by SET-GITHUB-TOKEN.bat)
  setbrain.py none                   no chat; the voice still speaks notices
  --mode gpu|cpu|cpu-full|amd        the voices: Chatterbox on an NVIDIA GPU, Kokoro on the CPU, Chatterbox on the CPU, or Chatterbox on an
                                     AMD RDNA2 card through ROCm (experimental) (the installer sets it)
  --brain-gpu yes|no                 the local brain on the GPU or the CPU (the installer sets it)
  --brain-build cuda|vulkan|cpu      which llama.cpp build its brain runs: NVIDIA, AMD (through Vulkan) or the processor
Restart the ship's computer afterwards (STOP.bat, then START.bat). Made by Rook and Claudia, 2026.
"""
import argparse, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALL = os.path.join(ROOT, "config", "install.json")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("brain", choices=["local", "github", "none"])
    ap.add_argument("--mode", choices=["gpu", "cpu", "cpu-full", "amd"])
    ap.add_argument("--brain-gpu", choices=["yes", "no"])
    ap.add_argument("--brain-build", choices=["cuda", "vulkan", "cpu"])
    a = ap.parse_args()
    try:
        cur = json.load(open(INSTALL, encoding="utf-8-sig"))
    except (FileNotFoundError, ValueError):
        cur = {}
    cur.setdefault("brain", {})["mode"] = a.brain
    if a.mode:
        cur["mode"] = a.mode
    if a.brain_gpu:
        cur["brain_gpu"] = a.brain_gpu == "yes"
    if a.brain_build:
        cur["brain_build"] = a.brain_build
    os.makedirs(os.path.dirname(INSTALL), exist_ok=True)
    tmp = INSTALL + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cur, fh, indent=1)
    os.replace(tmp, INSTALL)
    print("config\\install.json:", json.dumps(cur))
    return 0


if __name__ == "__main__":
    sys.exit(main())
