# The ship's acted voice and brain on an AMD RX 6900 XT under Windows

Research report, written 2026-11-30. The card: an RX 6900 XT (RDNA2, Navi 21, LLVM target gfx1030, 16 GB). The systems: Windows 10 or 11. Nothing in the kit was changed for this report, and nothing was run on a real AMD card. Every finding comes from published sources, read on 2026-11-30, and from reading the public source code of the packages the kit pins.

How to read it:
- A sentence with a link is a fact taken from that source, with the source's own date. "Undated" means the page shows no date and was read on 2026-11-30.
- A sentence that starts with **Reading:** is this report's own inference, not a fact from a source.
- Some links point at upstream projects whose web address contains the maintainer's account name. No person is named in the text.

---

## Verdict (one screen)

| Part | Recommended route on an RX 6900 XT | Status | Confidence |
|---|---|---|---|
| **The ship's acted voice** (Chatterbox Turbo, PyTorch) | **TheRock's ROCm PyTorch wheels for gfx1030, native Windows**: `torch[device-gfx1030]==2.11.0+rocm10.0.0` and `torchaudio==2.11.0+rocm10.0.0` from `https://stable.repo.amd.com/rocm/whl-next/` (§1c; the wheels are confirmed on the index, the command itself is untested). Reading: Chatterbox should need no code changes, because the card still appears as `"cuda"` (§1d). | partly works: wheels published and CI-tested; not in AMD's official support list; no Chatterbox run on RDNA2 published | medium |
| Fallback for the ship's acted voice | the processor (being built elsewhere). Not torch-directml, WSL2 or ZLUDA (§2, §3). The official ONNX export on onnxruntime-directml is a research project, not a fallback (§3c). | — | high that those three fail |
| **Its brain** (llama.cpp) | **`llama-b12600-bin-win-vulkan-x64.zip`** (37.1 MB), same `llama-server` command plus `-fa off` (§4). Expected about 150–180 tokens/s generation (Reading, §4b). | works | high that it runs, medium on speed |
| **The ship's plain voice** (Kokoro) | stay on the processor with `onnxruntime==1.32.0`. DirectML fails on Kokoro's ConvTranspose (§5). | — | medium-high |
| **Detection and free memory** | PCI device ID `VEN_1002` + `DEV_73AF`/`DEV_73BF` from `Win32_VideoController`, size from `HardwareInformation.qwMemorySize`. Free memory = DXGI total − the `\GPU Adapter Memory(<LUID>)\Dedicated Usage` counter (§6). | works without vendor tools | high on detection, medium on the counter |

```mermaid
flowchart LR
  card["RX 6900 XT<br/>gfx1030, 16 GB"] --> voice["acted voice<br/>Chatterbox Turbo"]
  card --> brain["brain<br/>llama.cpp"]
  voice -->|first try| rock["TheRock ROCm wheels<br/>torch 2.11 + device-gfx1030"]
  rock -->|fails or too slow| cpu["processor"]
  voice -.->|not viable| dead["torch-directml · WSL2 · ZLUDA"]
  brain --> vk["Vulkan zip<br/>-ngl 99 -fa off"]
  plain["plain voice<br/>Kokoro"] --> cpu2["processor<br/>onnxruntime 1.32.0"]
```

**Open questions this research could not settle:**
- **Windows 10:** TheRock's wheels were not shown to run on it. HIP SDK 7.2.0 lists Windows 11 only ([requirements](https://rocm.docs.amd.com/projects/install-on-windows/en/latest/reference/system-requirements.html), 2026-07-31), while HIP SDK 6.4.2 listed both.
- **Speed:** how fast Chatterbox Turbo is on this card without fused attention.
- **Memory reading:** whether `torch.cuda.mem_get_info` on Windows reports the whole card or a per-process budget.

**What would confirm it on a real card** (in this order; each step has a pass mark):
1. **Detection:** `Get-CimInstance Win32_VideoController | Select-Object Name, PNPDeviceID` shows `PCI\VEN_1002&DEV_73AF` or `PCI\VEN_1002&DEV_73BF…&REV_C0`. The sketch in §6d reports about 16 GiB from `qwMemorySize`.
2. **PyTorch:** in a fresh Python 3.12 venv, the install command in §1c, then `python -c "import torch; print(torch.__version__, torch.version.hip, torch.cuda.is_available(), torch.cuda.get_device_name(0), torch.cuda.mem_get_info())"`. Pass: `True`, the Radeon's name, and about 16 GB total.
3. **The ship's acted voice:** `ChatterboxTurboTTS.from_local(<models\chatterbox-turbo>, device="cuda")`, then `prepare_conditionals` on one reference clip and `generate` on three lines.
   - Pass: clean audio, no clicks or noise from the STFT/iSTFT steps, and faster than the same lines on the processor. Record the seconds per second of audio.
   - If convolutions fail or crawl: set `MIOPEN_GEMM_ENFORCE_BACKEND=1`, then try `MIOPEN_FIND_MODE=2` (§1e, §1d).
4. **Memory:** while it speaks, compare `torch.cuda.mem_get_info()` with the `Dedicated Usage` counter and Task Manager's dedicated GPU memory. Pass: the counter tracks Task Manager, so the kit's 700 MB / 3,500 MB rules can use it.
5. **Its brain:** unzip the Vulkan build.
   - `llama-server --list-devices` lists `Vulkan0` as the Radeon.
   - `llama-bench -m Dolphin3.0-Llama3.2-3B-Q4_K_M.gguf -ngl 99 -fa 0` gives generation well above 100 t/s.
6. **Both at once:** the brain on Vulkan and the ship's acted voice on ROCm at the same time for a few minutes. Pass: no device-lost errors, and free memory stays above the kit's thresholds.

---

## 1. PyTorch on this card under native Windows (ROCm / HIP SDK / TheRock)

**Answer: partly works.** AMD's own Windows releases leave gfx1030 out. AMD's open build project, TheRock, publishes Windows PyTorch wheels built for gfx1030, and its own table marks them release ready. Confidence: medium-high that the wheels install and see the card; medium that Chatterbox Turbo runs well on them, because nobody has published such a run.

### 1a. AMD's official Windows releases leave gfx1030 out

- **HIP SDK 7.2.0:** the system requirements mark the RX 6900 XT / RX 6800 XT / PRO W6800 (gfx1030) ❌ for Runtime, HIP SDK and Debugger. The legend reads "The current HIP SDK release does not support this hardware." The page now calls itself legacy. ([HIP SDK 7.2.0 requirements](https://rocm.docs.amd.com/projects/install-on-windows/en/latest/reference/system-requirements.html), page date 2026-07-31; 7.1.1 is the same, [page](https://rocm.docs.amd.com/projects/install-on-windows/en/docs-7.1.1/reference/system-requirements.html), 2026-06-25)
- **HIP SDK 6.4.2 still supported it:** the same page marks the RX 6900 XT ✅ for Runtime and HIP SDK, on Windows 10 and 11. ([HIP SDK 6.4.2 requirements](https://rocm.docs.amd.com/projects/install-on-windows/en/docs-6.4.2/reference/system-requirements.html), 2025-09-08)
- **Why it was dropped:** HIP SDK 7.1.1's bundled driver "lacks gfx1030 hardware IDs" (2026-06-15). The issue was closed with "TheRock is the highly favoured approach to getting gfx1030 support on Windows" (2026-08-12). ([ROCm/HIP#3899](https://github.com/ROCm/hip/issues/3899))
- **AMD's "PyTorch on Windows" for Radeon** (releases through ROCm 7.2.1) offers PyTorch 2.9 on Python 3.12 for the RX 9070/9060 XT, AI PRO R9700, RX 7900 XTX, PRO W7900 and RX 7700 only. No RDNA2 card is listed. ([Windows compatibility](https://rocm.docs.amd.com/projects/radeon-ryzen/en/latest/docs/compatibility/compatibilityrad/windows/windows_compatibility.html), undated; [install guide](https://rocm.docs.amd.com/projects/radeon-ryzen/en/latest/docs/install/installrad/windows/install-pytorch.html), undated: wheels `torch-2.9.1+rocm7.2.1` from `repo.radeon.com/rocm/windows/rocm-rel-7.2.1/`, Adrenalin 26.2.2)
- **The ROCm 10.2.0 release notes** list PyTorch 2.15.0 on Windows for "gfx1100, gfx1101, gfx1102, gfx1103, gfx1150, gfx1151, gfx1152, gfx1153, gfx1200, gfx1201 GPUs only", with Python 3.11–3.14. ([ROCm 10.2.0 release notes](https://rocm.docs.amd.com/en/docs-10.2.0/about/release-notes.html), released 2026-11-18)
- **The ROCm 10.2.0 compatibility matrix** ("Applies to Linux and Windows") does include gfx1030, but names it only as Radeon PRO W6000 / PRO V620. ([compatibility matrix](https://rocm.docs.amd.com/en/latest/compatibility/compatibility-matrix.html), 2026-08-26)

### 1b. TheRock builds Windows wheels for gfx1030

- **Supported-GPU table:** in TheRock's "AMD Radeon - Windows" table, gfx1030 has Build Passing ✅, Sanity Tested ✅ and Release Ready ✅, like every gfx103X target. The change came in a commit dated 2026-07-03, with the reason that the wheels were "published at repo.amd.com/rocm/whl-multi-arch/ for both Linux and Windows". The file was last changed 2026-10-28. ([SUPPORTED_GPUS.md](https://github.com/ROCm/TheRock/blob/main/SUPPORTED_GPUS.md))
  - **Reading:** that ✅ comes from packaging and CI. It contradicts the GPU list in AMD's 10.2.0 release notes above, so treat gfx1030 on Windows as built and tested by TheRock but not officially supported by AMD.
- **CI:** gfx103x is a "Nightly-only family, tests only on nightly", on Linux and on Windows, with a Windows runner named `windows-gfx1030-gpu-rocm`. ([amdgpu_family_matrix.py](https://github.com/ROCm/TheRock/blob/main/build_tools/github_actions/amdgpu_family_matrix.py), commit 2026-11-25)
  - The Windows gfx103X runners were re-enabled on 2026-04-23. ([TheRock#3200](https://github.com/ROCm/TheRock/issues/3200))
- **Releases page:** for Windows it marks "PyTorch Python packages" as "✅ Available". Its table maps "RX 6900 XT / 6800 XT, PRO W6800 / V620" to gfx1030 and the extra `device-gfx1030`. Its example command uses the **nightly** index: `pip install --index-url https://nightly.repo.amd.com/rocm/whl-next/ "torch[device-gfx942]" "torchvision[device-gfx942]" torchaudio`. ([RELEASES.md](https://github.com/ROCm/TheRock/blob/main/RELEASES.md), commit 2026-11-13)
  - It does not say torchaudio is built for Windows. The index listing below shows that it is.
- **PyTorch build status on Windows:** torch, aotriton, torchaudio and torchvision are ✅. Triton is "🚧 In progress". torchcodec is ❌. ([external-builds/pytorch](https://github.com/ROCm/TheRock/tree/main/external-builds/pytorch), commit 2026-11-25)
- **What the stable index holds** (listed 2026-11-30; dates are the server's Last-Modified):
  - `torch-2.11.0+rocm10.0.0-cp312-cp312-win_amd64.whl`, `torchaudio-2.11.0+rocm10.0.0-cp312-cp312-win_amd64.whl` and `amd_torch_device_gfx1030-2.11.0+rocm10.0.0-cp312-cp312-win_amd64.whl`, all 2026-08-26.
  - The newest stable set: `torch-2.15.0+rocm10.2.0-cp312-cp312-win_amd64.whl`, `amd_torch_device_gfx1030-2.15.0+rocm10.2.0-…-win_amd64.whl`, `torchaudio-2.11.1+rocm10.2.0-py3-none-win_amd64.whl` and `rocm_sdk_device_gfx1030-10.2.0-py3-none-win_amd64.whl`, all 2026-11-18.
  - Stable Windows cp312 torch runs from 2.11 to 2.15. The nightly index runs from 2.12 to `2.16.0a0+rocm10.3.0a20261130`.
  - The older per-family index `https://repo.amd.com/rocm/whl/gfx103X-all/` also holds `torch-2.11.0+rocm7.13.0-cp312-cp312-win_amd64.whl` and the matching torchaudio (2026-05-14).
- **How the card shows up in PyTorch:** ROCm builds of PyTorch "intentionally reuse the existing torch.cuda interfaces". `torch.cuda.is_available()` returns True, the device string stays `"cuda"`, and `torch.version.hip` is set. ([PyTorch HIP notes](https://docs.pytorch.org/docs/2.15/notes/hip.html), updated 2026-10-01)

### 1c. An install command a script could run

**Reading:** this command is built from TheRock's documented pattern. It has not been run on a real card, and exactly how the dependencies resolve is unverified. It pins the same torch minor version the kit already uses (`torch==2.11.0+cu128` in `install/manifest.json`):

```
pip install --index-url https://stable.repo.amd.com/rocm/whl-next/ "torch[device-gfx1030]==2.11.0+rocm10.0.0" "torchaudio==2.11.0+rocm10.0.0"
```

- The shape comes from two sources:
  - TheRock's [RELEASES.md](https://github.com/ROCm/TheRock/blob/main/RELEASES.md) (2026-11-13) shows a `torch[device-<target>]` extra on the nightly index.
  - AMD's AI-ecosystem page uses the stable index, `--index-url https://stable.repo.amd.com/rocm/whl-next/ "torch[device-all]==2.15.0+rocm10.2.0"`, and lists `device-gfx1030` among the extras. ([AI-ecosystem PyTorch install](https://rocm.docs.amd.com/projects/ai-ecosystem/en/latest/frameworks/pytorch/install.html?rocm-ver=10.2.0), undated)
  - No source shows a command with `device-gfx1030` itself.
- **The driver:** TheRock wants an up-to-date Adrenalin driver, and calls its runtime DLL "driver-agnostic". ([RELEASES.md](https://github.com/ROCm/TheRock/blob/main/RELEASES.md); [ROCm/HIP#3899](https://github.com/ROCm/hip/issues/3899))
- **Reading:** the kit installs into a uv virtual environment and installs chatterbox-tts with `--no-deps` (`install/install.ps1`, `install/requirements-gpu.txt`). The ROCm index replaces only the PyTorch step; the rest of `requirements-gpu.txt` would still come from PyPI.

### 1d. What Chatterbox Turbo needs from PyTorch on this route

The source of chatterbox-tts 0.1.7 was read from the PyPI wheel (uploaded 2026-03-26), together with s3tokenizer 0.3.0 and resemble-perth 1.0.1. 0.1.7 was still the newest release on 2026-11-30, and the files on the Turbo path match upstream commit `59bc590` (2026-03-26).

- **No CUDA-only code on the Turbo path:** no hard-coded `"cuda"`, no `torch.cuda.*` calls, no autocast, no `torch.compile`, no fp16 or bf16. Everything runs in fp32. The only device-dependent line is the `map_location` choice in `chatterbox/tts_turbo.py` lines 136–140.
- **Reading:** on a ROCm build the device string is `"cuda"`, so Chatterbox itself would need no changes. The kit's check at `app/ships_computer.py` line 1129 (`torch.cuda.is_available()`) would pass unchanged.
- **Every operation it uses is a standard PyTorch operator:** complex STFT/iSTFT, conv1d and conv-transpose, SDPA attention in GPT-2 and in the S3Gen decoder, an LSTM in the voice encoder, `multinomial` sampling. **Reading:** ROCm ships HIP kernels for all of them.
- **No torchcodec needed:** torchaudio's file loading now goes through torchcodec, which TheRock does not build for Windows. Chatterbox's Turbo path loads audio with librosa (`chatterbox/tts_turbo.py` line 219), and takes only `padding` from `s3tokenizer.utils` (`chatterbox/models/s3tokenizer/s3tokenizer.py` line 7), never its `torchaudio.load` helper. The kit's own code does not import torchaudio.
- **Reports from other AMD cards** in Chatterbox's own tracker:
  - An RX 7600 on Linux ran it with no source changes. ([chatterbox#445](https://github.com/resemble-ai/chatterbox/issues/445), 2026-01-24)
  - An RX 7800 XT runs with MIOpen workspace warnings; setting `MIOPEN_DEBUG_CONV_GEMM=0` and `MIOPEN_FIND_MODE=2` roughly halved generation time. ([chatterbox#293](https://github.com/resemble-ai/chatterbox/issues/293), reply 2026-05-01)
  - An RX 9070 XT on Windows tried early TheRock builds; no success was reported. ([chatterbox#216](https://github.com/resemble-ai/chatterbox/issues/216), 2025-08-10)
  - A third-party voice app that ships Chatterbox Turbo reports a real-time factor of about 1.1 on an RX 9070 XT under ROCm. ([tracker comment](https://github.com/jamiepine/voicebox/issues/676), 2026-08-25)
  - No published run on any RDNA2 card was found.

### 1e. Known gaps for RDNA2, compared with RDNA3 and RDNA4

- **Fused attention:**
  - The SDPA smoke tests state "gfx1030 and other unsupported families are skipped". ([smoke-tests README](https://github.com/ROCm/TheRock/blob/main/external-builds/pytorch/smoke-tests/README.md), 2026-11-19)
  - The wheel build script's AOTriton prefix list names `gfx90a`, `gfx942`, `gfx950`, `gfx11` and `gfx12`, and on other GPUs PyTorch "gracefully falls back to math/CK backends". ([build_prod_wheels.py](https://github.com/ROCm/TheRock/blob/main/external-builds/pytorch/build_prod_wheels.py), 2026-11-25)
  - **Reading:** that gfx1030 gets no fused attention is inferred from the prefix list. AOTriton's own target list was not read.
  - **Reading:** on this card, GPT-2's attention and the decoder's attention likely run on the plain-maths path, which is slower and uses more memory. With Turbo's short sequences, the memory cost should be small.
- **Libraries left out for gfx1030:** hipBLASLt, hipSPARSELt, composable_kernel, rocWMMA, hipTensor and rocprofiler-compute. RDNA2 also has no WMMA matrix instructions. ([therock_amdgpu_targets.cmake](https://github.com/ROCm/TheRock/blob/main/cmake/therock_amdgpu_targets.cmake), 2026-10-30)
- **MIOpen convolution:** conv3d fails on gfx1030 because MIOpen's GEMM solver routes to hipBLASLt, which has no gfx1030 kernels. The workaround is `MIOPEN_GEMM_ENFORCE_BACKEND=1`. Seen on Linux; opened 2026-10-04 and still open. ([TheRock#8729](https://github.com/ROCm/TheRock/issues/8729))
  - **Reading:** Chatterbox uses 1-D convolutions, and these may take the same route. If a convolution fails or crawls on the card, that variable is the first thing to try.
- **No Triton or torch.compile on native Windows** ("🚧 In progress"). Chatterbox Turbo does not use them.
- **Slow hostcalls:** on gfx1030 under Windows each hostcall/printf takes seconds. A fix was submitted 2026-11-05. ([TheRock#9475](https://github.com/ROCm/TheRock/issues/9475), opened 2026-10-25)
- **The Linux trick `HSA_OVERRIDE_GFX_VERSION` does not apply on Windows.** A contributor wrote "the override has never worked on Windows" (2025-10-22), and an organisation member gave the reason, "Windows uses PAL where Linux uses HSA" (2025-10-30). The issue was closed as not planned on 2026-04-30, in favour of native support. ([TheRock#1719](https://github.com/ROCm/TheRock/issues/1719))
- **RDNA3 and RDNA4 have more:** AMD's official Windows PyTorch wheels and support, AOTriton fused attention, hipBLASLt, WMMA, and WSL2. RDNA2 has none of these. (Sources in 1a, 1e and 3a.)

---

## 2. torch-directml on this card

**Answer: does not work as-is.** It might partly work after hand-patching, but no one has published a working run. Confidence: high that unpatched Chatterbox Turbo fails; medium that a patched split between the processor and DirectML would run; low on whether that split would beat the processor alone.

### 2a. Which PyTorch it pins

- **Latest release:** torch-directml 0.2.5.dev240914, uploaded 2024-09-15. It has cp38–cp312 win_amd64 wheels, and its `requires_dist` is exactly `torch==2.4.1` and `torchvision==0.19.1`, with no torchaudio pin. ([PyPI JSON](https://pypi.org/pypi/torch-directml/json))
- **Maintenance mode:** the DirectML repository says "DirectML is in maintenance mode" and "no new functionality or feature updates are planned". The notice was added 2025-07-19. ([microsoft/DirectML](https://github.com/microsoft/DirectML), undated README; [commits](https://github.com/microsoft/DirectML/commits/master))
  - Microsoft Learn: "DirectML is in sustained engineering… new feature development has moved to Windows ML". ([DirectML overview](https://learn.microsoft.com/en-us/windows/ai/directml/dml), updated 2026-01-09)
  - On 2025-07-23 the open torch-directml issues were closed as not planned, the request for newer PyTorch among them. ([DirectML#693](https://github.com/microsoft/DirectML/issues/693))
- **Clash with Chatterbox's pins:** chatterbox-tts 0.1.7 declares `torch==2.6.0`, `torchaudio==2.6.0` and `transformers==5.2.0`. ([PyPI JSON](https://pypi.org/pypi/chatterbox-tts/0.1.7/json), 2026-03-26)
  - transformers 5.2.0 accepts torch 2.4 or newer. ([PyPI JSON](https://pypi.org/pypi/transformers/5.2.0/json), 2026-02-16)
  - transformers 5.15.0 and later need torch 2.5 or newer, and 5.20.0 and later need 2.6. ([5.20.0 JSON](https://pypi.org/pypi/transformers/5.20.0/json), 2026-10-15)
  - **Reading:** a DirectML setup needs its own virtual environment, with torch 2.4.1, torchaudio 2.4.1 and torch-directml, and chatterbox installed `--no-deps`. That combination is untested, and it freezes transformers at 5.14 or older.

### 2b. Whether Chatterbox Turbo's operations run on it

- **Complex tensors:** not supported. The maintainers wrote "we don't support complex and it's not in our backlog either". ([DirectML#421](https://github.com/microsoft/DirectML/issues/421), 2023-04-17)
  - `torch.stft` fails with "Invalid or unsupported data type ComplexFloat". ([DirectML#704](https://github.com/microsoft/DirectML/issues/704), opened 2025-05-25, closed not planned 2025-07-23)
- **Where Chatterbox Turbo uses complex STFT** (from the 0.1.7 wheel):
  - the S3 tokenizer's mel (`chatterbox/models/s3tokenizer/s3tokenizer.py` lines 156–161)
  - the S3Gen mel (`chatterbox/models/s3gen/utils/mel.py` lines 60–78)
  - the HiFT vocoder, which runs STFT then iSTFT on every line (`chatterbox/models/s3gen/hifigan.py` lines 396–410)
- **Other gaps that hit its code:**
  - The voice encoder's LSTM: `aten::_thnn_fused_lstm_cell` is unsupported and its CPU fallback raises NotImplementedError. ([DirectML#654](https://github.com/microsoft/DirectML/issues/654), 2024-10-13)
  - Scaled-dot-product attention fails on AMD, and the workaround was to run it on the processor. ([DirectML#703](https://github.com/microsoft/DirectML/issues/703), 2025-05-16)
  - `torch.inference_mode`, which Chatterbox's T3 and flow code use, fails; `torch.no_grad` works. An RX 6900 XT owner is on the thread. ([DirectML#622](https://github.com/microsoft/DirectML/issues/622), 2024-08-09)
  - Concatenating zero-width slices, which Turbo's T3 conditioning does on every line, fails with "The parameter is incorrect." ([python-audio-separator#292](https://github.com/nomadkaraoke/python-audio-separator/issues/292), 2026-07-10, on torch-directml 0.2.5)
- **Microsoft's operator roadmap** was last revised 2023-04-27. It does not list stft/fft, scaled_dot_product_attention, LSTM or multinomial, and lists convolution for float32 only. Not being listed does not prove an operation unsupported. ([Operator Roadmap](https://github.com/microsoft/DirectML/wiki/PyTorch-DirectML-Operator-Roadmap))
- **The loading code breaks too:** `ChatterboxTurboTTS.from_local` picks `map_location` by comparing the device to strings (`chatterbox/tts_turbo.py` lines 136–140). **Reading:** a DirectML device object would get `None`. The workaround is to load on the processor and move modules afterwards.
- **Reading — the patch list a DirectML split would need:**
  1. A separate venv on torch 2.4.1.
  2. Load on the processor, then move the GPT-2 and S3Gen flow modules to DirectML.
  3. Switch GPT-2 to eager attention.
  4. Swap the S3Gen decoder's attention processors.
  5. Replace `inference_mode` with `no_grad`.
  6. Patch the zero-width concatenation.
  7. Keep the tokenizer, both mels, the vocoder and the voice encoder on the processor, and fix S3Gen's device property, which follows its tokenizer (`chatterbox/models/s3gen/s3gen.py` lines 108–111).
- **No report anywhere of Chatterbox (original or Turbo) running on torch-directml.**
  - Chatterbox's issue tracker returns 0 results for "directml". ([search](https://github.com/resemble-ai/chatterbox/issues?q=directml), read 2026-11-30)
  - A third-party voice app that ships Chatterbox Turbo closed a DirectML request from an RX 6600 owner and chose ROCm wheels instead. ([tracker](https://github.com/jamiepine/voicebox/issues/531), closed 2026-06-30)

### 2c. Speed compared with the processor

- **No measurement of Chatterbox on torch-directml exists.**
- **The closest analogue is F5-TTS**, also STFT plus a vocoder, on an RX 5700 XT with torch-directml 0.2.5. ([DirectML#742](https://github.com/microsoft/DirectML/issues/742), 2026-11-07)
  - It ran only after the mel/STFT and the whole vocoder were moved to the processor.
  - Card memory rose to 7.2 GB, against about 0.6 GB on CUDA.
  - The author then moved to ONNX Runtime with DirectML, which peaked at 1.9 GB.
- **For image generation**, torch-directml measured "7-10x faster than the CPU" on an RX 7700 XT. ([blog post](https://easydiffusion.github.io/blog/1736020626), 2025-01-04)
- **Reading:** Turbo's GPT-2 generates one token at a time. Per-token dispatch overhead, processor↔card copies for the spectral parts, and any processor fallback of the sampling step could eat much of that gain. Whether it beats a modern processor is unknown until measured.

---

## 3. Other routes

| Route | Rating for gfx1030 on Windows today | Confidence |
|---|---|---|
| **TheRock ROCm wheels, native Windows** (section 1) | partly works: installs and is CI-tested, not officially supported, no Chatterbox run published | medium-high |
| **WSL2 + ROCm** | does not work | high |
| **ZLUDA** | partly works at best; not shown for Chatterbox | low to medium |
| **ONNX export + onnxruntime-directml** | partly works: official export exists, no AMD/DirectML run published | medium that it runs, low on speed |
| **torch-directml** (section 2) | does not work without patches | high |

### 3a. WSL2 with ROCm: does not work

- **AMD's WSL matrix** (through ROCm 7.2.1) lists only RDNA3 and RDNA4 cards, with Ubuntu 22.04/24.04 and PyTorch 2.9.1. No RX 6000 card. ([WSL compatibility](https://rocm.docs.amd.com/projects/radeon-ryzen/en/latest/docs/compatibility/compatibilityrad/wsl/wsl_compatibility.html), undated)
  - The older 6.4.x matrix had no RDNA2 card either. ([6.4.4 WSL matrix](https://rocm.docs.amd.com/projects/radeon-ryzen/en/docs-6.4.4/docs/compatibility/compatibilityrad/wsl/wsl_compatibility.html), undated)
- **The WSL bridge** (librocdxg, talking to the Windows driver through `/dev/dxg`) lists Windows 11 with RDNA3/RDNA4 and Ryzen AI parts only. ([ROCm/librocdxg](https://github.com/ROCm/librocdxg), undated; [WSL how-to](https://rocm.docs.amd.com/projects/radeon-ryzen/en/latest/docs/install/installrad/wsl/howto_wsl.html), undated)
- **AMD's answers on RX 6800 XT cards under WSL:**
  - "the 6800XT is not supported in WSL at this time". ([ROCm#5631](https://github.com/ROCm/ROCm/issues/5631), 2025-11-06)
  - The card is recognised but programs hang, which AMD tied to "missing PCIe atomics support". ([ROCm#3581](https://github.com/ROCm/ROCm/issues/3581), 2024-08-21)
- **An open request** to add RDNA2 to WSL was triaged 2026-10-26 without an answer. ([TheRock#9109](https://github.com/ROCm/TheRock/issues/9109))
- **Reading:** gfx1030 is already this card's native target, so the Linux `HSA_OVERRIDE_GFX_VERSION` trick has nothing to fix. The failure is in the driver bridge.

### 3b. ZLUDA: partly works at best

- **The upstream project:**
  - Latest build v7-preview.21 (2026-11-12). It supports "AMD Radeon RX 5000 series and newer". ([releases](https://github.com/vosen/ZLUDA/releases); [FAQ](https://github.com/vosen/ZLUDA/blob/master/docs/src/faq.md), undated)
  - Its PyTorch support is thin: "We don't have much PyTorch support to show yet". ([Q4 2025 update](https://vosen.github.io/ZLUDA/blog/zluda-update-q4-2025/), 2026-01-13)
  - Development is "no longer commercially funded". ([Q1–Q2 2026 update](https://vosen.github.io/ZLUDA/blog/zluda-update-q1q2-2026/), 2026-06-29)
- **The fork used by Stable Diffusion front-ends:** v3.9.6 (2026-02-11). Its MIOpen build targets gfx1030. ([fork releases](https://github.com/lshqqytiger/ZLUDA/releases))
  - Its known issues include "PyTorch: `torch.stft` does not always return correct result" and "PyTorch built for CUDA 12+ will not work". ([fork README](https://github.com/lshqqytiger/ZLUDA/blob/master/README.md), undated)
  - The STFT fault is open upstream. ([ZLUDA#247](https://github.com/vosen/ZLUDA/issues/247), opened 2024-06-09)
- **Under it sits the HIP SDK,** which dropped gfx1030 after 6.4.2 (section 1a).
- **The TTS evidence is against it:**
  - The one TTS report found, F5-TTS on an RX 7800 XT, failed on exactly that STFT error. ([F5-TTS#415](https://github.com/SWivid/F5-TTS/issues/415), closed 2024-11-15)
  - A ZLUDA run of Chatterbox on an RX 6700 XT needed a patch to complex `abs()` in the s3tokenizer, and reached about 27 it/s against 73 it/s on an RTX 4070 Ti Super. ([chatterbox#52](https://github.com/resemble-ai/chatterbox/issues/52), 2025-05-29)
- **Reading:** Chatterbox needs STFT in three places and iSTFT in its vocoder, so audio correctness under ZLUDA is unproven. It would need an old CUDA 11.8 build of PyTorch (torch 2.6.0+cu118 exists for cp312, [index](https://download.pytorch.org/whl/cu118/torch/), read 2026-11-30), and the ecosystem around it is winding down.

### 3c. ONNX export and onnxruntime-directml: partly works

- **An official export exists:** [ResembleAI/chatterbox-turbo-ONNX](https://huggingface.co/ResembleAI/chatterbox-turbo-ONNX), created 2025-12-14, last modified 2025-12-15.
  - It has four graphs, `speech_encoder`, `embed_tokens`, `language_model` (with a KV cache) and `conditional_decoder` (which outputs the 24 kHz waveform), each in fp32, fp16, q8, q4 and q4f16.
  - The model card's example uses plain `onnxruntime.InferenceSession` with greedy argmax decoding, and does not mention DirectML.
- **Reported problems** ([discussions](https://huggingface.co/ResembleAI/chatterbox-turbo-ONNX/discussions)):
  - Paralinguistic tags ignored or causing artefacts (#9, 2026-04-19).
  - "fp16 models are actually fp32?" (#7, 2026-01-07).
  - The q4 `GatherBlockQuantized` op failing on CUDA (#5, 2025-12-24).
- **A DirectML-specific rewrite** exists only for the multilingual model, not Turbo. It rewrote attention "with standard operators and a fixed-capacity KV cache" so it "runs fast on DirectML". ([chatterbox-multilingual-ONNX-DML](https://huggingface.co/ExNihilus/chatterbox-multilingual-ONNX-DML), 2026-10-06)
  - No report was found of any Chatterbox ONNX model running on an AMD card through DirectML.
- **onnxruntime-directml:** latest 1.24.4, uploaded 2026-03-17, with a cp312 win_amd64 wheel. ([PyPI JSON](https://pypi.org/pypi/onnxruntime-directml/1.24.4/json))
  - Plain onnxruntime is already at 1.32.0 (2026-11-13), the version the kit pins. ([PyPI JSON](https://pypi.org/pypi/onnxruntime/1.32.0/json))
- **DirectML's limits in ONNX Runtime:**
  - "DirectML is in sustained engineering"; it supports opset ≤ 20, needs sequential execution with memory patterns off, allows one `Run` per session at a time, and needs overrides for free dimensions to perform well. ([DirectML execution provider](https://onnxruntime.ai/docs/execution-providers/DirectML-ExecutionProvider.html), undated)
  - Windows ML labels DirectML "(legacy)". ([supported execution providers](https://learn.microsoft.com/en-us/windows/ai/new-windows-ml/supported-execution-providers), 2026-11-20)
- **Reading:**
  - The DirectML provider will load on an RX 6900 XT under Windows 10 or 11.
  - The growing KV cache (a dynamic dimension), int64 shape ops and quantised ops may fall back or run slowly.
  - The kit would also have to do sampling and text handling itself, because the ONNX example decodes greedily while the PyTorch package samples.
  - This is a bigger build than the ROCm route, with a less certain payoff.

---

## 4. llama.cpp (its brain) on this card

**Answer: use the Windows Vulkan build.** Keep the same `llama-server` command and add `-fa off`. A Windows ROCm build exists and includes gfx1030, but it is seven times the download for no clear gain in generation speed. Confidence: high that the Vulkan build runs on this card; medium on the speed estimate.

### 4a. The release files

- **The release layout changed in late November 2026.** The release marked "Latest" is now `v1.1.0` (2026-11-26). It has no binaries of its own and points to build b12774, and the numbered b-builds are now marked pre-release. ([latest release](https://github.com/ggml-org/llama.cpp/releases/latest), read 2026-11-30)
- **The kit's pinned build, b12600, published 2026-11-20:** ([b12600 assets](https://github.com/ggml-org/llama.cpp/releases/expanded_assets/b12600))
  - **`llama-b12600-bin-win-vulkan-x64.zip`**, 37.1 MB
  - `llama-b12600-bin-win-rocm-10.0-x64.zip`, 271 MB
- **The newest build with binaries on 2026-11-30 is b12867:** `llama-b12867-bin-win-vulkan-x64.zip` (37.6 MB) and `llama-b12867-bin-win-rocm-10.0-x64.zip` (285 MB). ([b12867 assets](https://github.com/ggml-org/llama.cpp/releases/expanded_assets/b12867))
  - Sizes are the rounded values GitHub displays. The kit's manifest would still need the exact bytes and SHA-256.
- **`llama-server.exe` ships in every backend zip.** It is copied into each one from the CPU build. (`.github/workflows/release-publish.yml` in the [llama.cpp repository](https://github.com/ggml-org/llama.cpp), read at commit `779b413`, 2026-11-30)
- **The HIP build is now called `win-rocm-10.0-x64`, and it covers gfx1030:**
  - The `windows-rocm` job builds against ROCm 10.0.0 (since 2026-09-02).
  - Its `AMDGPU_TARGETS` list runs `gfx1010;…;gfx1030;gfx1031;…;gfx1036;gfx1100;…;gfx1153;gfx1200;gfx1201`.
  - It bundles `amdhip64_7.dll`, `rocm_kpack.dll` and `amd_comgr.dll`, because "The Adrenalin driver ships an amdhip64_7.dll in System32".
  - ([release.yml](https://github.com/ggml-org/llama.cpp/blob/master/.github/workflows/release.yml), last changed 2026-11-23; b12600's copy matches it apart from one OpenCL line)
  - An earlier Windows ROCm zip saw no GPU ([llama.cpp#26929](https://github.com/ggml-org/llama.cpp/issues/26929), 2026-08-11). Bundling the HIP runtime DLLs fixed that ([PR #26973](https://github.com/ggml-org/llama.cpp/pull/26973), merged 2026-08-27).
  - **Reading:** a workflow comment says rocBLAS and hipBLASLt "resolve fine via PATH and are not copied". Whether a clean machine with only the Adrenalin driver needs anything beyond the zip is unconfirmed.

### 4b. Expected speed

Measured numbers, llama-bench, prompt processing (pp512) / generation (tg128), in tokens per second:

| Card | Backend | Model | pp512 | tg128 | Source |
|---|---|---|---|---|---|
| RX 6900 XT | Vulkan, flash attention off | Llama 2 7B Q4_0 | 1901.20 | 108.00 | [Vulkan scoreboard](https://github.com/ggml-org/llama.cpp/discussions/10879), commit `a972fae` (2025-09-09); no OS or driver given |
| RX 6900 XT | Vulkan, flash attention on | Llama 2 7B Q4_0 | 1761.93 | 106.15 | same |
| RX 6800 XT | Vulkan | Llama 2 7B Q4_0 | 1752.92 | 100.32 | same |
| RX 6900 XT | ROCm, flash attention off | Llama 2 7B Q4_0 | 1889.84 | 88.49 | [ROCm scoreboard](https://github.com/ggml-org/llama.cpp/discussions/15021), undated row |
| RX 6900 XT, **Windows**, Adrenalin 26.11.2, b12532 | ROCm | Qwen2.5-1.5B Q4_K_M | 7369 | 233.5 | [benchmark repo](https://github.com/Corfirean/rdna-forge), commits 2026-11-20 to 28 |
| same | Vulkan | Qwen2.5-1.5B Q4_K_M | 5228 (6211 with `-fa 0`) | 240.2 | same |
| RX 9070 XT (RDNA4), Linux | Vulkan | Llama-3.2-3B Q4_K_M | — | about 220 (7B Q4_0 on the same card: about 132) | [ROCm scoreboard](https://github.com/ggml-org/llama.cpp/discussions/15021), b10034 (2026-07-15) |

- **Reading:** no one has published a 3B Q4_K_M number for this card. Scaling the RX 6900 XT's 108 t/s on 7B Q4_0 by the 1.67× ratio seen between 7B and 3B on the RX 9070 XT gives roughly **150–180 t/s generation and 2,500–3,000 t/s prompt processing** on Vulkan for the kit's Dolphin 3.0 Llama 3.2 3B Q4_K_M. That is an estimate, not a measurement. It agrees with the Windows 1.5B result of about 240 t/s.
- **Reading:** on this card Vulkan generates as fast as ROCm or faster, and generation speed is what a chat reply waits on. ROCm's faster prompt processing matters little at the kit's `-c 4096`.

### 4c. Flags

- **The kit's command already works:** `llama-server -m … -c 4096 -ngl 99`.
  - `-ngl` now defaults to `auto` with `--fit on`, and `-ngl 99` is still accepted.
  - `-fa on|off|auto` defaults to `auto`.
  - `--list-devices` lists the devices by name (`Vulkan0`, `ROCm0`), and `-dev` picks one.
  - ([server README](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md), commit `779b413`, 2026-11-30)
- **Vulkan environment variables** include `GGML_VK_VISIBLE_DEVICES`, which works like `CUDA_VISIBLE_DEVICES`. The source also detects RDNA2 and takes a special flash-attention path on AMD's Windows driver for GCN, RDNA1 and RDNA2. (`ggml/src/ggml-vulkan/ggml-vulkan.cpp`, commit `779b413`)
  - RDNA2 has no cooperative-matrix support, so `GGML_VK_DISABLE_COOPMAT` changes nothing on this card. Missing coopmat caused a Linux crash that was fixed 2026-05-14. ([llama.cpp#22992](https://github.com/ggml-org/llama.cpp/issues/22992))
- **Flash attention has a Windows history on these cards:** garbage output from flash attention on Windows AMD RDNA2 and older was fixed in [PR #19921](https://github.com/ggml-org/llama.cpp/pull/19921), merged 2026-02-26.
  - **Reading:** pass `-fa off` on this card. It lowered prompt speed in both Vulkan measurements above, and it has a record of driver bugs.
- **Reading — room on the card:**
  - A 3B Q4_K_M model is about 2 GB.
  - Its KV cache at 4,096 tokens is about 0.5 GB (28 layers × 8 KV heads × 128 × 2 × 2 bytes × 4,096).
  - So the brain and the ship's acted voice should fit together in 16 GB.
  - Running a Vulkan program and a ROCm program on one card at once is untested here.

### 4d. Answer

- **Recommended:** `llama-b12600-bin-win-vulkan-x64.zip` (or a newer build's Vulkan zip). It needs nothing but the Adrenalin driver, which ships the Vulkan runtime.
- **Alternative:** the ROCm zip, which covers gfx1030, for a later comparison.

---

## 5. Kokoro (the ship's plain voice) through onnxruntime-directml

**Answer: not as-is.** Every report found of the stock Kokoro model on DirectML fails at a ConvTranspose node or falls back to the processor, on AMD and NVIDIA cards alike. No one has published Kokoro's speed on DirectML on an AMD card. Keep the ship's plain voice on the processor. Confidence: medium-high that the stock `kokoro-v1.0.onnx` fails; low on speed, since nothing was measured.

### 5a. What the packages allow

- **kokoro-onnx 0.6.1** (uploaded 2026-08-19) depends on `onnxruntime>=1.20.1`. ([PyPI JSON](https://pypi.org/pypi/kokoro-onnx/json))
- **It can use any execution provider.** `create_session` builds `rt.InferenceSession(model_path, providers=resolve_providers())`. ([session.py](https://github.com/thewh1teagle/kokoro-onnx/blob/main/src/kokoro_onnx/session.py), last changed 2026-08-18, the day before 0.6.1)
  - The `ONNX_PROVIDER` environment variable forces one provider.
  - Otherwise, if a GPU build of onnxruntime is installed, all available providers are used.
  - `Kokoro.from_session(session)` accepts a session built by the caller.
- **onnxruntime-directml has stopped at 1.24.4** (2026-03-17). There is a `cp312-win_amd64` wheel. ([PyPI JSON](https://pypi.org/pypi/onnxruntime-directml/1.24.4/json)) The kit pins the processor build, `onnxruntime==1.32.0`.
- **The two packages clash.** Both install into the same `onnxruntime/` folder, so whichever is installed last wins; with 1.32.0 next to directml 1.24.4, only the CPU and Azure providers showed. ([report](https://github.com/MemPalace/mempalace/issues/2981), 2026-11-10)
  - pip does not count onnxruntime-directml as satisfying `onnxruntime`, so installing kokoro-onnx pulls the processor build back in. ([report](https://github.com/MTs0ra/offline-tts), October 2026)
- **DirectML's own limits in ONNX Runtime are listed in section 3c.**

### 5b. Reports of Kokoro on DirectML

- **AMD card, DirectML 1.19.2:** the run fails with `ConvTranspose node '/N.1/pool/ConvTranspose'` — "The parameter is incorrect". No fix was posted. ([Kokoro-82M ONNX discussion #5](https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX/discussions/5), 2025-02-16)
- **The same error in onnxruntime-node.** ([kokoro#79](https://github.com/hexgrad/kokoro/issues/79), opened 2025-02-11, still open)
  - With the ConvTranspose patched, fp32 ran at about 1.5× processor speed on an RTX 2060.
  - A q8 opset-22 model ran 3–6× faster than the processor on a GTX 1660 Super, but with ringing around 4.8 kHz.
  - fp16 on DirectML was slower than the processor.
- **Current versions fail the same way.** kokoro-onnx with onnxruntime-directml 1.24.4 on an RTX 3050: "Kokoro's vocoder currently fails on DirectML and the app falls back to CPU". ([offline-tts](https://github.com/MTs0ra/offline-tts), October 2026)
- **DirectML itself runs on RDNA2:** onnxruntime-directml 1.24.4 on an RX 6600 ran a different, non-Kokoro ONNX model about 6.8× faster than the processor. ([report](https://github.com/abd3lraouf-studios/vocaldrop/issues/3), September–November 2026)
- **Kokoro-FastAPI** offers AMD support only as experimental ROCm in Linux Docker, with no DirectML. ([README](https://github.com/remsky/Kokoro-FastAPI), undated)
- **Reading:**
  - With `ONNX_PROVIDER=DmlExecutionProvider` set, a ConvTranspose failure raises an error instead of falling back.
  - Making Kokoro run on the card would mean patching the graph, plus a separate environment on the older onnxruntime-directml, for a speed gain nobody has measured on AMD.
  - Kokoro is the small, always-available voice the kit already runs on the processor by design. The gain is not worth that risk now.

---

## 6. Detecting an AMD card and reading its free memory without vendor tools

**Answer:** both need nothing from AMD.
- **Detection:** the PCI device ID from `Win32_VideoController`, plus the real memory size from the registry.
- **Free memory:** the Windows performance counter for the card's dedicated memory in use, subtracted from the total that DXGI reports.

Confidence: high on detection; medium on the counter, which Microsoft does not document as a counter set.

### 6a. Detection in a PowerShell 5.1 installer

- **`Win32_VideoController` gives** `Name`, `AdapterCompatibility`, `DriverVersion`, `PNPDeviceID` and `AdapterRAM`. `AdapterRAM` is a **uint32**, so it cannot report more than 4 GB. ([Win32_VideoController](https://learn.microsoft.com/en-us/windows/win32/cimwin32prov/win32-videocontroller), updated 2023-11-09)
  - Microsoft documents a related misreport of large display memory. ([KB on MSInfo32](https://learn.microsoft.com/en-us/troubleshoot/windows-client/setup-upgrade-and-drivers/msinfo32-report-wrong-display-adapter-ram), 2026-02-12)
- **Reading the ID:** Windows reports PCI IDs as `PCI\VEN_v(4)&DEV_d(4)&SUBSYS_…&REV_r(2)`. ([PCI identifiers](https://learn.microsoft.com/en-us/windows-hardware/drivers/install/identifiers-for-pci-devices), 2024-05-02)
  - Keep the entries whose `PNPDeviceID` starts with `PCI\VEN_1002`, then match the 4-digit `DEV_` part against exact ID sets (table below), not ranges and not names.
- **Real memory size:** the 64-bit value `HardwareInformation.qwMemorySize`, under the adapter's own key in `HKLM\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\NNNN`.
  - This value is documented by the community, not by Microsoft. ([Stack Overflow answer](https://stackoverflow.com/a/74552200), 2022-11-23)
  - The right `NNNN` key comes from the device property `DEVPKEY_Device_Driver`, readable with `Get-PnpDeviceProperty`. ([DEVPKEY_Device_Driver](https://learn.microsoft.com/en-us/windows-hardware/drivers/install/devpkey-device-driver), 2023-02-28; [Get-PnpDeviceProperty](https://learn.microsoft.com/en-us/powershell/module/pnpdevice/get-pnpdeviceproperty), 2025-05-21)
- **Skip AMD integrated graphics.** They share vendor `1002`, for example `164E` and `15BF`. ([pci.ids](https://pci-ids.ucw.cz/read/PC/1002), version 2026.11.30)

### 6b. Device IDs by generation (vendor 0x1002)

| Generation | Chip | LLVM target | Device IDs | Examples |
|---|---|---|---|---|
| RDNA2 | Navi 21 | gfx1030 | 73A0–73A3, 73A5, 73A8, 73A9, 73AB–73AF, 73BF | RX 6800 / 6800 XT / 6900 XT = 73BF; RX 6900 XT = 73AF; RX 6950 XT = 73A5 |
| RDNA2 | Navi 22 | gfx1031 | 73C0, 73C1, 73C3, 73DA–73DF | RX 6700 / 6700 XT / 6750 XT = 73DF |
| RDNA2 | Navi 23 | gfx1032 | 73E0–73E3, 73E8–73ED, 73EF, 73FF | RX 6600 / 6600 XT = 73FF; RX 6650 XT = 73EF |
| RDNA2 | Navi 24 | gfx1034 | 7420–7424, 743F | RX 6400 / 6500 XT = 743F |
| RDNA3 | Navi 31 | gfx1100 | 7448, 7449, 744A, 744B, 744C, 745E | RX 7900 XT / XTX / GRE = 744C |
| RDNA3 | Navi 32 | gfx1101 | 7460, 7461, 7470, 747E | RX 7700 XT / 7800 XT = 747E |
| RDNA3 | Navi 33 | gfx1102 | 73F0, 7480, 7481, 7483, 7487, 7489, 748B, 7499, 749F | RX 7600 / 7600 XT = 7480 |
| RDNA4 | Navi 44 | gfx1200 | 7590 | RX 9060 XT |
| RDNA4 | Navi 48 | gfx1201 | 7550, 7551 | RX 9070 / 9070 XT = 7550 |

Sources:
- RDNA2 IDs: the Linux amdgpu driver's table ([amdgpu_drv.c](https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/tree/drivers/gpu/drm/amd/amdgpu/amdgpu_drv.c), last commit 2026-11-18).
- RDNA3/4 IDs: [pci.ids](https://raw.githubusercontent.com/pciutils/pciids/master/pci.ids) (2026.11.30) and libdrm's [amdgpu.ids](https://gitlab.freedesktop.org/mesa/libdrm/-/blob/main/data/amdgpu.ids) (2026-10-27).
- Chip-to-target mapping: Mesa's [amd_family.c](https://gitlab.freedesktop.org/mesa/mesa/-/blob/main/src/amd/common/amd_family.c) (2026-11-13) and LLVM's [AMDGPUUsage](https://llvm.org/docs/AMDGPUUsage.html) (2026-11-30).

Caveats:
- One ID covers several products: 73BF is the RX 6800, 6800 XT and 6900 XT, told apart by the `REV_` byte (C0 = 6900 XT, C1 = 6800 XT, C3 = 6800). And the RX 6900 XT has two IDs, 73AF and 73BF. ([amdgpu.ids](https://gitlab.freedesktop.org/mesa/libdrm/-/blob/main/data/amdgpu.ids))
- Ranges are unsafe: 73F0 is an RDNA3 mobile part sitting among the RDNA2 Navi 23 IDs. ([pci.ids](https://pci-ids.ucw.cz/read/PC/1002))
- **Reading:** an unknown `VEN_1002` ID should count as "AMD, generation unknown".

### 6c. Reading free card memory on AMD

- **The performance counter** `\GPU Adapter Memory(*)\Dedicated Usage` counts dedicated memory in use across all processes. It is the same figure Task Manager's GPU page shows, gathered "directly from VidSch and VidMm".
  - It needs Windows 10 Fall Creators Update (1709) or later and a WDDM 2.0+ driver. ([GPUs in the Task Manager](https://devblogs.microsoft.com/directx/gpus-in-the-task-manager/), 2017-07-21)
  - Instances are named like `luid_0x00000000_0x00013245_phys_0`. ([example](https://forums.developer.nvidia.com/t/windows-get-amount-of-shared-vram-used-and-total-from-command-line/302642), 2024-08-11)
  - Counter names are translated on non-English Windows; `PdhAddEnglishCounterW` adds a counter by its English name. ([Get-Counter](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.diagnostics/get-counter?view=powershell-5.1), 2026-01-18; [PdhAddEnglishCounterW](https://learn.microsoft.com/en-us/windows/win32/api/pdh/nf-pdh-pdhaddenglishcounterw), 2025-07-01)
  - Use the adapter counters, not the per-process ones: Microsoft says the **GPU Process Memory** counters over-report on 1709 and later. ([KB](https://learn.microsoft.com/en-us/troubleshoot/windows-client/performance/gpu-process-memory-counters-report-wrong-value), 2026-02-12)
- **DXGI** (`IDXGIAdapter3::QueryVideoMemoryInfo`) gives a per-process budget and usage, not free memory for the whole card. ([QueryVideoMemoryInfo](https://learn.microsoft.com/en-us/windows/win32/api/dxgi1_4/nf-dxgi1_4-idxgiadapter3-queryvideomemoryinfo), 2018-12-05)
  - `DXGI_ADAPTER_DESC` does give VendorId, DeviceId, Revision, the 64-bit `DedicatedVideoMemory` and the `AdapterLuid` that names the counter instance. ([DXGI_ADAPTER_DESC](https://learn.microsoft.com/en-us/windows/win32/api/dxgi/ns-dxgi-dxgi_adapter_desc), 2018-12-05)
- **To avoid as the main signal:**
  - `D3DKMTQueryStatistics` is "Reserved for system use". ([page](https://learn.microsoft.com/en-us/windows-hardware/drivers/ddi/d3dkmthk/nf-d3dkmthk-d3dkmtquerystatistics), 2022-02-28)
  - DXCore's memory-usage state is marked prerelease. ([DXCoreAdapterState](https://learn.microsoft.com/en-us/windows/win32/api/dxcore_interface/ne-dxcore_interface-dxcoreadapterstate), 2026-08-21)
  - AMD's ADLX can read card memory, but it is a vendor library. ([ADLX](https://gpuopen.com/adlx/), v2.0, September 2026)
- **Inside the app with a ROCm build:** `torch.cuda.mem_get_info` returns "global free and total GPU memory", and HIP provides the matching `hipMemGetInfo`. ([mem_get_info](https://docs.pytorch.org/docs/main/generated/torch.cuda.memory.mem_get_info.html), undated; [HIP memory API](https://rocm.docs.amd.com/projects/HIP/en/latest/doxygen/html/group___memory.html), undated)
  - **Reading:** whether HIP on Windows reports the whole card's free memory, or a per-process budget, is unverified. Check it against the counter on the card.
- **Recommendation (Reading):**
  - **Installer:** match the exact device ID and read `qwMemorySize`. The kit's NVIDIA thresholds (5,500 MB for the acted voice, 7,500 MB for the brain on the card) would compare against that.
  - **Poller:** at start-up, take total memory and the LUID from DXGI once, then read the `Dedicated Usage` counter for that LUID through PDH every 1–5 s. Free = total − usage. This works the same for NVIDIA cards, so it could replace `nvidia-smi` in `gpu_now()` (`app/ships_computer.py` lines 559–565) for both vendors.
  - **Note:** busy % (`\GPU Engine(*)\Utilization Percentage`) is a sum over engines and processes and needs its own aggregation. It was not researched here.

### 6d. Sketches (untested)

```powershell
# UNTESTED SKETCH - Windows PowerShell 5.1: find an AMD card, its generation and its real memory size
$navi21 = '73A0','73A1','73A2','73A3','73A5','73A8','73A9','73AB','73AC','73AD','73AE','73AF','73BF'
Get-CimInstance Win32_VideoController | ForEach-Object {
    if ($_.PNPDeviceID -notmatch '^PCI\\VEN_1002&DEV_([0-9A-F]{4}).*?&REV_([0-9A-F]{2})') { return }
    $dev = $Matches[1]; $rev = $Matches[2]
    $key = (Get-PnpDeviceProperty -InstanceId $_.PNPDeviceID -KeyName DEVPKEY_Device_Driver).Data
    $p = "HKLM:\SYSTEM\CurrentControlSet\Control\Class\$key"
    $q = (Get-ItemProperty $p -ErrorAction SilentlyContinue).'HardwareInformation.qwMemorySize'
    if ($q -is [byte[]]) { $q = [BitConverter]::ToUInt64($q, 0) }
    [pscustomobject]@{ Name = $_.Name; Dev = $dev; Rev = $rev; RDNA2_Navi21 = ($navi21 -contains $dev)
        VRAM = if ($q) { [uint64]$q } else { [uint64]$_.AdapterRAM } }   # AdapterRAM caps at 4 GB
}
```

```python
# UNTESTED SKETCH - Python 3.12 on Windows: card memory in use, all processes, from the performance counter
import ctypes as C, ctypes.wintypes as W
pdh = C.WinDLL("pdh")
class FMT(C.Structure): _fields_ = [("Status", W.DWORD), ("Large", C.c_longlong)]
class ITEM(C.Structure): _fields_ = [("Name", W.LPWSTR), ("Val", FMT)]
q, h = C.c_void_p(), C.c_void_p()
pdh.PdhOpenQueryW(None, 0, C.byref(q))
pdh.PdhAddEnglishCounterW(q, r"\GPU Adapter Memory(*)\Dedicated Usage", 0, C.byref(h))

def used_bytes_by_instance():
    pdh.PdhCollectQueryData(q)
    size, n = W.DWORD(0), W.DWORD(0)
    pdh.PdhGetFormattedCounterArrayW(h, 0x400, C.byref(size), C.byref(n), None)   # 0x400 = PDH_FMT_LARGE
    buf = (C.c_byte * size.value)()
    pdh.PdhGetFormattedCounterArrayW(h, 0x400, C.byref(size), C.byref(n), buf)
    items = C.cast(buf, C.POINTER(ITEM))
    return {items[k].Name: items[k].Val.Large for k in range(n.value)}   # "luid_0x..._0x..._phys_0" -> bytes
# free = DXGI DedicatedVideoMemory of the AMD adapter - the value for its LUID's instance
```

---

## What the kit would touch (for whoever builds the AMD path; nothing was changed here)

**Reading.** This list comes from reading the kit at commit `62c4fb7` (2026-11-29):
- **`install/install.ps1` lines 51–66:** the card is found with `nvidia-smi` and judged by compute capability. An AMD branch would use section 6a, and needs its own rule for which generations qualify.
- **`install/manifest.json` (`"torch"`):** the CUDA 12.8 index and `torch==2.11.0+cu128` / `torchaudio==2.11.0+cu128`. An AMD branch would point at TheRock's stable index with `device-gfx1030` (section 1c), and at the llama.cpp build in section 4.
- **`app/ships_computer.py`:**
  - `gpu_now()` (lines 559–565) reads `nvidia-smi`; section 6c gives a vendor-neutral replacement.
  - The voice loader's `torch.cuda.is_available()` check (line 1129) and its `"cuda"` device strings (lines 1134, 1201–1204) would work unchanged on a ROCm build.
  - The out-of-memory handler (line 1305) matches the text "out of memory". **Reading:** ROCm's errors read "HIP out of memory…", so that still matches; check it on the card.
- **README lines 32 and 134, and the page text at `app/ships_computer.py` lines 601 and 872,** say the ship's acted voice needs an NVIDIA card.
