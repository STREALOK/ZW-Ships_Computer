"""amd_check.py - ZW Ship's Computer: the AMD card checks (experimental), steps 2 to 4 of AMD-TESTING.md in one run.
Stop it first (STOP.bat), then from its folder:
    runtime\\venv-rocm\\Scripts\\python.exe app\\amd_check.py
It prints how PyTorch sees the card, loads the ship’s acted voice on it, makes three lines with their timings, and reads the card's
memory before and after. The lines land in logs\\amd-check-cuda-1.wav to -3.wav, for you to listen to.
    --cpu     the same three lines on the processor, to compare the speed (any of its Python environments)
    --help    this text
Made by Rook and Claudia, 2026. MIT licence.
"""
import argparse, os, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LINES = ("Ready, captain.",
         "All systems are green, and the coffee is warm.",
         "Hull integrity at ninety-four percent. Shields holding, and the reactor is steady.")


def main(argv=None):
    ap = argparse.ArgumentParser(description="the AMD card checks for the ship’s acted voice (experimental): see AMD-TESTING.md")
    ap.add_argument("--cpu", action="store_true", help="the same three lines on the processor, to compare")
    a = ap.parse_args(argv)
    import numpy as np
    import torch
    dev = "cpu" if a.cpu else "cuda"
    print("PyTorch", torch.__version__, "| HIP", torch.version.hip, "| card answers:", torch.cuda.is_available(), flush=True)
    if dev == "cuda":
        if not torch.cuda.is_available():
            print("FAIL at step 2: PyTorch does not see the card. Run this with runtime\\venv-rocm\\Scripts\\python.exe;"
                  " if it still says False, the card or its driver is not one AMD's ROCm build supports here.")
            return 1
        free, total = torch.cuda.mem_get_info()
        print(f"step 2: {torch.cuda.get_device_name(0)}, {total // 2 ** 20} MB in all, {free // 2 ** 20} MB free", flush=True)
    for k in ("MIOPEN_GEMM_ENFORCE_BACKEND", "MIOPEN_FIND_MODE", "MIOPEN_DEBUG_CONV_GEMM"):
        if os.environ.get(k):
            print(f"set: {k}={os.environ[k]}")
    from chatterbox.tts_turbo import ChatterboxTurboTTS
    import soundfile as sf
    t0 = time.perf_counter()
    m = ChatterboxTurboTTS.from_local(os.path.join(ROOT, "models", "chatterbox-turbo"), device=dev)
    _norm = m.norm_loudness   # numpy 2 returns float64 here; back to float32, loudness kept (as its server does)
    m.norm_loudness = lambda wav, sr, target_lufs=-27: np.asarray(_norm(wav, sr, target_lufs), dtype=np.float32)
    m.prepare_conditionals(os.path.join(ROOT, "voices", "nicole-ref.wav"))
    print(f"step 3: the ship’s acted voice loaded on {dev} in {time.perf_counter() - t0:.1f} s", flush=True)
    os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
    for i, line in enumerate(LINES, 1):
        t1 = time.perf_counter()
        wav = m.generate(line)
        if dev == "cuda":
            torch.cuda.synchronize()
        audio = np.asarray(wav.squeeze().detach().cpu().numpy(), dtype=np.float32)
        took, length = time.perf_counter() - t1, len(audio) / m.sr
        peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
        print(f"  line {i}: {took:.1f} s for {length:.1f} s of audio ({took / max(length, 0.01):.2f} s per second of audio), peak {peak:.3f}"
              + ("  <- silent: a FAIL" if peak < 0.01 else ""), flush=True)
        sf.write(os.path.join(ROOT, "logs", f"amd-check-{dev}-{i}.wav"), audio, m.sr)
    if dev == "cuda":
        free, total = torch.cuda.mem_get_info()
        print(f"step 4: now {free // 2 ** 20} MB free of {total // 2 ** 20} MB; compare with Task Manager's dedicated GPU memory right away")
    print(f"listen to logs\\amd-check-{dev}-1.wav to -3.wav: clean audio, with no clicks, hiss or noise, is the pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
