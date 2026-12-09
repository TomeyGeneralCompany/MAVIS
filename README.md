# MAVIS — Local Video Production Studio

**MAVIS** is a local-first automated video production studio by **Tomey General Company, LLC**. It generates scripts locally (Ollama + Qwen3), synthesizes voiceover locally (`qwen-tts`), renders animated vertical shorts with FFmpeg, and optionally publishes to your own YouTube channel.

## Supported Platforms

| Platform | Installer / Package | Notes |
| --- | --- | --- |
| **Windows 10/11 (x64)** | `MAVIS-0.3.0-Windows-Setup.exe` | Native installer with embedded Python + compiled `qwen-tts.exe`; automatic setup installs FFmpeg & local AI models. |
| **Linux (Ubuntu / Debian / Zorin)** | `mavis_0.3.0_all.deb` | System package with desktop launcher and automatic first-run provisioning. |
| **ChromeOS (Crostini Linux)** | `mavis-chromeos_0.3.0_all.deb` | Crostini `.deb` using `garcon-url-handler` so MAVIS opens directly in Chrome. |
| **macOS 13+ (Apple Silicon & Intel)** | `MAVIS-0.3.0-macOS.dmg` | Native `MAVIS.app` bundle + one-click `MAVIS Setup.command`. |
| **Android (Advanced / Termux)** | `packaging/android/` | Runs MAVIS locally in Termux with loopback Android WebView wrapper. |
| **KaiOS 2.5 / 3.x (Companion)** | `mavis-kaios-2.5.zip`, `mavis-kaios-3.zip` | D-pad companion remote for a MAVIS host on your local network. |

## Licensing & Activation (One-Time Perpetual)

MAVIS uses a **one-time perpetual single-machine hardware-locked license** with no recurring subscription.

Buyers can unlock MAVIS in either of two ways on the activation screen:

1. **Gumroad License Key (Automatic):** Paste your Gumroad key (`XXXXXXXX-XXXXXXXX-XXXXXXXX-XXXXXXXX`). MAVIS verifies it once against Gumroad (capped at 2 computers), binds a tamper-evident receipt to your machine's hardware code, and runs **100% offline** thereafter.
2. **Offline Publisher Key (`MAV1...`):** Copy your Hardware Device Code from MAVIS, receive a signed `MAV1...` Ed25519 key minted via `packaging/issue_activation.py`, and paste it into MAVIS for completely air-gapped activation.

> **Publisher setup:** Before selling on Gumroad, set your Gumroad product ID in `mavis/activation.py` (`GUMROAD_PRODUCT_ID`) or the `MAVIS_GUMROAD_PRODUCT_ID` environment variable, and keep your Ed25519 private key strictly offline (never commit it to git).

## Buyer Prerequisites

- **Your own Google / YouTube OAuth credentials** if you want direct YouTube uploading.
- **Your own channel branding & mascot animation assets** (MAVIS does not bundle copyrighted third-party characters or media).
- **Editorial guardrails:** MAVIS enforces built-in code-level editorial and scripture policy checks on generated scripts.

## Commercial License

Copyright © 2026 Tomey General Company, LLC. All rights reserved. See `LICENSE` and `THIRD_PARTY_LICENSES.md`.
