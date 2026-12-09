# The ship's acted voice on an AMD card: a tester's checklist (experimental)

The installer's `amd` voice runs the ship's acted voice on an AMD Radeon RX 6800 or 6900 series card (RDNA2, gfx1030), such as an RX 6900 XT, through AMD's ROCm build of PyTorch.
**It has never run on a real AMD card.**
The maker's tests ran on an NVIDIA card, where the installer resolved AMD's packages, installed them, and fell back to the processor as it should, because no AMD card was there.
These checks are how a real card shows whether it works.
Run them in order, and note what each one prints.

## 0. Install

- Run `INSTALL.bat`. When it finds the card it says `RDNA2 card: …` and offers three voices; choose `a` (amd).
  Unattended: `INSTALL.bat -Voice amd`.
- It installs the ship's acted voice on the processor first, then AMD's PyTorch (about 1 GB to download) in its own `runtime\venv-rocm`.
- It ends with one of two lines:
  - `the AMD card answers PyTorch: <the card's name> (HIP …)`: the ship's voice will run on the card;
  - `The ship's acted voice falls back to the processor`: something failed (the lines above it say what), and it runs on the processor, which works.

## 1. Detection

In PowerShell:

```powershell
Get-CimInstance Win32_VideoController | Select-Object Name, PNPDeviceID
```

- **Pass:** a `PNPDeviceID` holding `VEN_1002&DEV_73AF` or `VEN_1002&DEV_73BF`.
- If your RDNA2 card shows another `DEV_` number, note it: the installer offers the AMD voice only for these two, and `INSTALL.bat -Mode amd` tries it anyway.

## 2. PyTorch sees the card

Stop it first (`STOP.bat`), then from its folder:

```powershell
runtime\venv-rocm\Scripts\python.exe app\amd_check.py
```

- Its first lines are step 2. **Pass:** `card answers: True`, the Radeon's name, and about 16 GB in all on an RX 6900 XT.
- `FAIL at step 2` means AMD's PyTorch cannot see the card here; it runs on the processor, and steps 3 and 4 do not apply.

## 3. The ship's acted voice on the card

The same run loads the ship's voice on the card and makes three lines, with the seconds each took.

- **Pass:** listen to `logs\amd-check-cuda-1.wav` to `-3.wav`: clean audio, with no clicks, hiss or noise.
- **Speed:** run `runtime\venv-rocm\Scripts\python.exe app\amd_check.py --cpu` too, and compare the seconds per second of audio. The card should be faster.
- **If it fails or crawls:** in the same PowerShell window, set the first variable and run it again; then the second, if the first did not help.

```powershell
$env:MIOPEN_GEMM_ENFORCE_BACKEND = '1'
```

```powershell
$env:MIOPEN_FIND_MODE = '2'
```

- A variable that helps should also be set for it: as a user environment variable (Windows Settings, "Edit environment variables for your account"), then `START.bat`.

## 4. The memory reading

Its page reads the card's free memory through PyTorch on an AMD card, and moves the ship's voice to the processor when the card is full.
That only works if the reading is true.

- The run's `step 4` line prints the free memory right after its three lines. Compare it at once with Task Manager → Performance → GPU → Dedicated GPU memory.
- While it speaks from its page, this counter shows the same thing:

```powershell
typeperf "\GPU Adapter Memory(*)\Dedicated Usage" -sc 5
```

- **Pass:** the three agree within a few hundred MB. If PyTorch's number stays fixed, or reports far less than the card has, note both numbers.

## 5. Its brain on the card (Vulkan)

With 4 GB or more on the card, the installer puts its brain on it through llama.cpp's Vulkan build, in `runtime\llama-vulkan`.

```powershell
runtime\llama-vulkan\llama-server.exe --list-devices
```

- **Pass:** `Vulkan0` is the Radeon.

```powershell
runtime\llama-vulkan\llama-bench.exe -m models\brain\Dolphin3.0-Llama3.2-3B-Q4_K_M.gguf -ngl 99 -fa 0
```

- **Pass:** generation (`tg`) well above 100 tokens a second. (Skip this half if the folder has no `llama-bench.exe`.)

## 6. Both at once

Start it (`START.bat`) and chat with it for a few minutes, so its brain and the ship's voice share the card.

- On its page, the chip under the banner reads `The ship’s voice: acted, on the AMD card (experimental)`, and Settings shows the AMD note.
- If the card did not answer, the chip reads `The ship’s voice: acted, on the processor (the AMD card did not answer)` in orange instead: go back to step 2.
- **Pass:** no `device lost` or similar errors on its page or in `logs\start.log`, the ship's voice stays on the card, and the banner never turns orange.

## What to send back

The lines each step printed, the seconds per line from step 3 (card and processor), the step 4 numbers, and a screenshot of its page.
Send them to whoever gave you the kit.

## If it does not work

- It falls back to the processor by itself when the card does not answer.
- To run it on the processor for good: `INSTALL.bat -Voice acted`.
- `runtime\venv-rocm` stays after a fallback, for a later try; delete that folder to free its space.
