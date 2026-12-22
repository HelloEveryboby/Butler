# 🤵 Butler — The Ultimate Local-First Intelligent Personal Agent System

<p align="center">
  <a href="./README.md"><b>🌐 中文版</b></a>
</p>

<p align="center">
  <img src="assets/butler_logo.svg" width="200" alt="Butler Logo"/>
</p>

<p align="center">
  <a href="https://github.com/HelloEveryboby/Butler"><img src="https://img.shields.io/github/stars/HelloEveryboby/Butler?style=social" alt="GitHub stars"></a>
  <img src="https://img.shields.io/badge/Language-Python%20%2B%20Go%20%2B%20C%2B%2B-blue" alt="Languages">
  <img src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-brightgreen" alt="Platforms">
  <img src="https://img.shields.io/badge/Architecture-Local--First%20%2F%20BHL-purple" alt="Architecture">
  <img src="https://img.shields.io/badge/License-MIT-orange" alt="License">
</p>

---

## 💡 The Hook

> **Butler** is a hardcore personal agent system designed entirely on a **Local-First** philosophy. Using Python as the central orchestrator and leveraging a high-performance Binary Hybrid Link (BHL) to coordinate C++/Go/Rust binaries, Butler manages your local Office/PDF documents, builds vector memories with millisecond-level graceful downgrades, and incorporates an AI-driven self-healing mechanism and background "dreaming" memory consolidation engine. It is a genuine digital life running right on your local machine.

---

## 📚 Documentation

Everything lives in one place: **[docs/index.md](./docs/index.md)** (Chinese, each page marked current / reference / archived).

| I want to | Start here |
| :--- | :--- |
| Install and run it once | [Installation & startup](./docs/start/install_en.md) · [`.env` reference](./docs/start/env-reference.md) |
| Open the panel and get work done | [Panel V1](./docs/UI_V1.md) · [Panel V2](./docs/UI_V2.md) · [Scheduler](./docs/SCHEDULER.md) |
| Write a skill / delegate to subagents | [Skills](./docs/SKILLS_GUIDE.md) · [Agent runtime](./docs/agent-runtime.md) · [Subagents](./docs/subagents.md) |
| Understand the architecture | [Code wiki](./docs/Butler_Code_Wiki.md) · [BHL](./docs/bhl.md) · [Error codes](./docs/dev/ERROR_CODES.md) |

> Docs ship in the same PR as the code: `python3 scripts/check_docs_links.py` fails on broken links, unregistered pages or archived pages without a status line.

---

## 🖥️ The Panel: One Entry, Five Screens

`butler tui` starts the gateway, `butler open` prints a tokenized URL and opens the browser.
**Today / Chat / Activity / Memory / Billing** — the home screen answers "what is waiting for *me*",
every "done" carries evidence, failures never vanish silently, and every call is priced.

```bash
butler tui        # start the gateway
butler open       # open the panel (token is prepared for you)
```

V2 adds in-panel model setup (writes your local `.env`), a real scheduler you can create/pause/inspect,
"this run changed N files → diff / rewind" on every job, and risk labels on every approval card.
See [docs/UI_V1.md](./docs/UI_V1.md) and [docs/UI_V2.md](./docs/UI_V2.md).

---

## ⚡ Killer Features & Reimagined Solutions

### 1. One Folder = One Skill (Ultra-Decoupled Hot-Pluggable Skills)
* ❌ **The Pain**: Conventional agent architectures require sprawling configurations, static registry code, or nested imports to add new capabilities, introducing regression risks.
* 💎 **The Butler Way**: Completely modular architecture. **To create a new capability, you only need to create a single directory containing `SKILL.md` and the code**. The system dynamically scans and registers it at runtime, fully exposing it to the LLM. Completely clean and decoupled.

### 2. BHL (Python + C++/Go/Rust/C) Hybrid Link Linkage
* ❌ **The Pain**: Pure Python agents are often sluggish when dealing with heavy networking, low-latency DSP/FFT, or high-security local memory operations.
* 💎 **The Butler Way**: **Butler is engineered for high performance**. We created the **Binary Hybrid Link (BHL)**. The low-level audio DSP and FFT are written in C++, high-concurrency network tasks and real-time audits run in lightweight Go, communicating asynchronously with the Python orchestrator via binary Type-Length-Value (TLV) protocols or local gRPC. You get LLM flexibility along with low-level speed.

### 3. Graceful Multi-Level Degrading Vector Memory (Redis ➔ Zvec ➔ SQLite)
* ❌ **The Pain**: Almost all current RAG and local knowledge base projects require complex, cloud-bound vector databases or heavy Docker setups to boot up.
* 💎 **The Butler Way**: Butler includes an autonomous **multi-level memory fallback strategy**. On startup, it attempts to load local Redis; if unavailable, it switches immediately to the lightning-fast **Zvec embedded vector database** (by Alibaba); if still restricted, it degrades seamlessly to a local **SQLite instance (augmented with FTS5 full-text search)**. You get semantic memory and search 100% offline with zero external configurations.

### 4. 🌙 Dream Engine & AI Self-Healing Systems
* ❌ **The Pain**: Long-running agents accumulate massive conversation histories, bloating context tokens and slowing down inference. They also crash or freeze easily when API calls fail or files get locked.
* 💎 **The Butler Way**:
  * **Dream Engine**: In periods of low system usage or late at night, Butler senses CPU and battery load and boots up the dreaming process. It takes the past three days of logs, consolidates them via the LLM into structured, high-value factual memories, deletes conversational fluff, and updates your long-term `MEMORY.md`.
  * **Dream-RSI recursive self-improvement**: Treats each discovery run's structured history (a discovery tree) as a **replay simulator**. While idle, it "dreams" over hundreds of alternative exploration policies at zero execution cost: `plan_grid` decides branch count × refinement depth, a beta sweep ranks candidates by a Pareto objective (AUC − λ·parallel penalty), and the best non-degrading policy is persisted to `data/dream/policy.json` for the next deployment. Only the exploration policy changes; the discovery agent and evaluator stay fixed. See [docs/DREAM.md](./docs/DREAM.md).
  * **Secure API gateway and end-to-end encryption**: `api_gateway` configures host/port/TLS/CORS/token; sensitive calls use the AES-256-GCM envelope at `/api/e2e/*`, and Runner WebSocket traffic supports message-level E2E as well. See [docs/API_GATEWAY.md](./docs/API_GATEWAY.md) and [docs/RUNNER_E2E.md](./docs/RUNNER_E2E.md).
  * **Self-Healing**: If any part of an execution chain throws an error (e.g., port already bound, API timeout, command failure), the Self-Healing module inspects the exception stack, leverages the LLM to design an immediate fallback or retry strategy, and dynamically executes it without human intervention.

---

## 📦 Zero-Configuration Out-of-the-Box (Portable Green Mode)

To eliminate the traditional "dependency hell," Butler incorporates its own automatic `dependency_manager.py` and isolates libraries inside the workspace.

> **💡 Complete Isolation, Zero Registry Pollution:**
> Butler supports a fully portable mode. Simply run `bin/install.sh`. The system automatically builds/installs all heavy dependencies (including Python runtimes, numerical libraries, audio packages) isolated inside the local `lib_external/` directory. No global system paths are polluted. Unzip to play, delete the folder to completely uninstall.

### Quick Start

> **⚡ One-Click Deploy (recommended):**
> Linux/macOS: `curl -fsSL https://raw.githubusercontent.com/HelloEveryboby/Butler/main/scripts/install.sh | bash`
> Windows (PowerShell): `irm https://raw.githubusercontent.com/HelloEveryboby/Butler/main/scripts/install.ps1 | iex`
> Installs into `~/.local/share/butler`, registers the `butler` command, and prints next-step hints.

1. **Clone the Repo:**
   ```bash
   git clone https://github.com/HelloEveryboby/Butler.git
   cd Butler
   ```

2. **One-Click Launch:**
   * **Windows**: Double-click `bin\run.bat` (or `bin\run_modern.bat` for the Glassmorphic modern web UI).
   * **Linux/macOS**: Run `./bin/run.sh` (or `./bin/run_modern.sh` for the Glassmorphic modern web UI).
   * *Note: Scripts automatically set up necessary local libraries and open the configuration wizard.*

3. **Unified CLI Entry (recommended):** Add `bin/` to your PATH and use the single `butler` command (same experience as one-click installs):
   ```bash
   export PATH="$PWD/bin:$PATH"   # Linux/macOS (persist in ~/.bashrc if desired)
   butler doctor    # system health check
   butler start     # start services
   butler tui       # terminal UI
   ```
   *Windows: add `%CD%\bin` to your system PATH, or run `bin\butler.bat` directly.*

4. **Minimalist Configuration:**
   On first launch `.env` is auto-created from `.env.example` (or copy it manually), then fill in **just one `DEEPSEEK_API_KEY` to run all core agent workflows, local RAG, and memory pipelines**:
   ```env
   DEEPSEEK_API_KEY="your_deepseek_api_key_here"
   ```

---

## ⚙️ Core Applications Suite

Beyond low-level frameworks, Butler includes several built-in desktop utilities:

* 🎙️ **Multi-Modal Voice Interaction**: Supports dual local/online modes. By default, it runs with `LocalVoiceEngine` (Faster-Whisper + pyttsx3 offline TTS) to bypass API signup limits, while Baidu Cloud and Picovoice serve as advanced drop-ins.
* 📊 **Excel Financial Wizard & PDF Assistant**: Advanced Excel processing and recalculation engines alongside full document conversion wrappers (built to Microsoft / LibreOffice standard compliance) to easily digest massive local spreadsheets.
* 🎵 **Multimedia Hub**: Full disk and mount-point (`/media`, `/mnt`) automatic scanning, enabling seamless background MP3/WAV playback with interactive offline trivia and formatting encyclopedias.
* 🔌 **Peripheral HAL Linkage & Security**:
  * **Zero-Crash Hardware Guarantees**: Integrates serial-bound USB screens, infrared/Bluetooth devices, and STM32 microcontroller gateways. If no hardware is connected, the HAL layer falls back gracefully to pure software simulation, printing a notification without interrupting the boot.
  * **Zero-Trust SecretVault**: PBKDF2 & AES-256-GCM local storage with OS-native keyring wrappers to secure API credentials.

---

## 🏗️ Repository Architecture

```text
├── butler/                   # Butler Agent Core & Main Orchestrator
│   ├── core/                 # KAIROS Automation Suite (NLU, Memory, Self-Healing, Dream)
│   ├── gui/                  # Setup & Configuration Wizards (Tkinter UI)
│   ├── hal/                  # Hardware Abstraction Layer & Peripherals Drivers
│   └── butler_app.py         # Primary Boot Entrance
├── package/                  # Modular Standalone Packages (Security, Document, Algos, Net)
├── skills/                   # One Folder = One Skill hot-pluggable directory
├── frontend/                 # 2x2 Glassmorphism Web UI Assets (HTML/CSS/JS/webview)
├── bin/                      # Unified cross-platform startup scripts (.sh / .bat)
└── docs/                     # Detailed documentation & technical Wikis
```

---

## 🤝 Contribution Guidelines

Butler is structured following strict, modern software practices. If you want to contribute your own skill, check out:
* 👉 **[Contributor Specifications & Quick Skill Creation Guide](./docs/SKILLS_GUIDE.md)**
* 👉 **[System Technical Internal Wiki: Deep Architecture Breakdown](./docs/Butler_Code_Wiki.md)**

---

## 📄 License

This project is licensed under the [MIT License](./LICENSE).
