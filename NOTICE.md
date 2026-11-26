# Notice: what this kit fetches, and whose it is

This repository's own code is MIT (see `LICENSE`). The installer fetches the parts below from this repository's
release (`models-v1`, byte-identical copies) or from their makers, checks each one's sha256, and keeps each under its
own licence. The licence texts are in `licenses\`.

| Part | Made by | Licence | Fetched from |
|---|---|---|---|
| Kokoro-82M voice model (`kokoro-v1.0.onnx`, `voices-v1.0.bin`), Nicole's base voice `af_nicole` | hexgrad; ONNX build by thewh1teagle | Apache-2.0 (model), MIT (kokoro-onnx) | release, or github.com/thewh1teagle/kokoro-onnx |
| Chatterbox Turbo voice model (`chatterbox-turbo` files) and the `chatterbox-tts` package | Resemble AI | MIT | release, or huggingface.co/ResembleAI/chatterbox-turbo |
| Dolphin 3.0 Llama 3.2 3B, Q4_K_M (the local chat brain) | Cognitive Computations (Dolphin), on Meta's Llama 3.2; GGUF by bartowski | Llama 3.2 Community License | release, or huggingface.co/bartowski/Dolphin3.0-Llama3.2-3B-GGUF |
| llama.cpp `llama-server` (build b12600) | the ggml authors | MIT | github.com/ggml-org/llama.cpp releases |
| uv (installs Python and the packages) | Astral | MIT or Apache-2.0 | github.com/astral-sh/uv releases |
| Python 3.12, PyTorch, and the Python packages in `install\requirements-*.txt` | their makers | each its own (PSF, BSD-style, MIT, Apache-2.0, and others) | python-build-standalone via uv, download.pytorch.org, pypi.org |
| espeak-ng (through `espeakng-loader`, used by Kokoro for pronunciation) | the espeak-ng authors | GPL-3.0 | pypi.org, at install time; not part of this repository |

**Built with Llama.** The chat brain is Dolphin 3.0, built on Meta's Llama 3.2.

Llama 3.2 is licensed under the Llama 3.2 Community License, Copyright © Meta Platforms, Inc. All Rights Reserved.

The Llama 3.2 Acceptable Use Policy (`licenses\Llama-3.2-USE_POLICY.md`) applies to the brain's use.

**Watermark.** Every clip Chatterbox makes carries Resemble AI's Perth watermark, an inaudible mark that lets
generated speech be recognised as generated. This kit leaves it on.

**Voices and consent.** Nicole's voice is built from Kokoro's stock voice `af_nicole`, not from any real person's
recording. If you add a voice of your own (`voices\<name>-ref.wav`), use only a voice you have the right to use: your
own, or someone's who has said yes.
