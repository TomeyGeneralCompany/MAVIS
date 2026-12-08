# Third-Party Licenses & Ownership Notices

Tomey General Company, LLC owns the original MAVIS application source code,
studio UI, packaging scripts, and branding (`LICENSE`). MAVIS also uses or
references the third-party components and public-domain texts listed below,
which Tomey General Company, LLC does **not** claim as its own original work.

## 1. Bundled Open-Source Components (Permissive / Compatible Notices)

| Component | Where Used | License | Notes |
| --- | --- | --- | --- |
| `qwentts.cpp` / `omnivoice.cpp` + `ggml` | Compiled voice binary (`qwen-tts`) | MIT | Copyright (c) 2023-2026 The omnivoice.cpp authors. License included in `voice-runtime/LICENSE-engine.txt` and `ENGINE-LICENSE.txt`. |
| Python 3.12 Embeddable Runtime | Windows native installer | PSF-2.0 | Standard Python Software Foundation License v2. |
| `Pillow` | Image/cel rendering | MIT-CMU | Python Imaging Library permissive license. |
| `requests` | Local/news HTTP client | Apache-2.0 | Transitive deps: `urllib3` (MIT), `charset-normalizer` (MIT), `idna` (BSD-3-Clause), `certifi` (**MPL-2.0** — bundled unaltered; source available from Mozilla/certifi). |
| `python-dotenv` | `.env` loader | BSD-3-Clause | Permissive. |
| `google-api-python-client`, `google-auth`, `google-auth-oauthlib` | User-authorized YouTube upload | Apache-2.0 | Permissive. |
| `langcodes` & `language_data` | BCP-47 language validation | MIT / Unicode-3.0 | Includes Unicode CLDR data under Unicode-3.0. |
| `cryptography` (with OpenSSL) | Ed25519 signature verification | Apache-2.0 OR BSD-3-Clause | OpenSSL 3.x is Apache-2.0. |
| `tzdata` | IANA time zone rules | Apache-2.0 / Public Domain | Permissive. |

## 2. External Tools & AI Models Installed on the User's Machine at Setup (Not Bundled)

These components are **not** bundled inside MAVIS's repository or Windows/Debian
installers; they are installed directly on the user's machine during setup:

- **FFmpeg & FFprobe** (LGPL/GPL depending on OS/upstream build): Installed via
  Ubuntu/Debian `apt` (`Depends: ffmpeg`) on Linux, or downloaded directly onto
  the user's machine into `%LOCALAPPDATA%\MAVIS\tools` during `MAVIS Setup`
  on Windows. MAVIS invokes `ffmpeg` / `ffprobe` strictly as separate CLI
  subprocesses and does not link against FFmpeg libraries or bundle GPL FFmpeg
  binaries inside its installers.
- **Ollama** (MIT License): Installed directly from `ollama.com` during setup.
- **`qwen3:4b`** (Apache-2.0): Pulled directly via Ollama during setup.
- **`Serveurperso/Qwen3-TTS-GGUF`** (Apache-2.0 Qwen3-TTS model weights):
  Downloaded directly from Hugging Face with SHA-256 verification during setup.

## 3. Public-Domain Texts & External Reference Links

- **King James Version Scripture (`mavis/scripture.py` and inline comments)**:
  1611/1769 King James Version text is in the public domain in the United States
  (note: Crown copyright applies within the United Kingdom).
- **Ante-Nicene Fathers Excerpts (`mavis/patristic_index.json`)**:
  Four brief passages from Roberts & Donaldson, *Ante-Nicene Fathers*, vol. 1
  (1885), which is in the public domain in the United States.
- **External Reference Links (`mavis/patristic_sources.py`)**:
  Citation links point to external web pages (`newadvent.org` and third-party
  YouTube reference videos). Those external websites and videos are owned by
  their respective publishers, not Tomey General Company, LLC.
