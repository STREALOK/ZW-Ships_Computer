Model files for the ZW Ship's Computer installer, byte-identical to their makers' own files. Their sha256 sums are
in `install/manifest.json`, and the installer refuses any file that does not match. You don't need to download
these by hand: `INSTALL.bat` fetches the ones your PC needs.

- `kokoro-v1.0.onnx`, `voices-v1.0.bin`: Kokoro-82M (Apache-2.0), the CPU voices and Nicole's base voice.
- `t3_turbo_v1.safetensors`, `s3gen_meanflow.safetensors`, `ve.safetensors`, `conds.pt` and the tokenizer files:
  Chatterbox Turbo by Resemble AI (MIT), the acted GPU voice. Every clip it makes carries the Perth watermark.
- `Dolphin3.0-Llama3.2-3B-Q4_K_M.gguf`: Dolphin 3.0 on Llama 3.2 3B (Llama 3.2 Community License), the local chat
  brain. Built with Llama. Llama 3.2 is licensed under the Llama 3.2 Community License, Copyright © Meta Platforms,
  Inc. All Rights Reserved.

Licence texts: `licenses/` in the repository.
