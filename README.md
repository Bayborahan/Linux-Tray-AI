<div align="center">
  <img src="assets/linux-tray-ai.svg" width="128" height="128" alt="Linux Tray AI — Ghost Penguin Logo" />
  <h1>Linux Tray AI</h1>
  <p><strong>Ultra-lightweight, native PyQt6 GGUF LLM &amp; VLM Server, SysAdmin Copilot, and Offline Voice Assistant living quietly in your Linux system tray.</strong></p>

  <p>
    <a href="https://github.com/Bayborahan/Linux-Tray-AI/releases">
      <img src="https://img.shields.io/github/v/release/Bayborahan/Linux-Tray-AI?style=for-the-badge&color=7aa2f7&label=Release" alt="Latest Release" />
    </a>
    <a href="https://github.com/Bayborahan/Linux-Tray-AI/releases">
      <img src="https://img.shields.io/badge/Linux-.deb%20%7C%20.rpm-9ece6a?style=for-the-badge&logo=linux&logoColor=white" alt="Linux Packages" />
    </a>
    <img src="https://img.shields.io/badge/Engine-llama.cpp%20Vulkan%20%2F%20CUDA%20%2F%20ROCm-bb9af7?style=for-the-badge" alt="llama.cpp Engine" />
    <img src="https://img.shields.io/badge/License-MIT-73daca?style=for-the-badge" alt="MIT License" />
  </p>

  <p>
    <a href="#-installation--quick-start">Installation</a> •
    <a href="#-key-features">Key Features</a> •
    <a href="#-ghost-penguin-tray-states">Tray States</a> •
    <a href="#-shortcuts--cli-triggers">Shortcuts &amp; CLI</a> •
    <a href="https://github.com/Bayborahan/Linux-Tray-AI/releases">Download Releases</a>
  </p>
</div>

---

**Linux Tray AI** is engineered as a blazing-fast, zero-Electron, native Linux alternative to heavy local AI suites like LM Studio and Ollama. Built with PyQt6 and bundled directly with `llama.cpp`, it gives you full hardware control, dual OpenAI + Ollama APIs, an interactive Linux terminal copilot, offline speech-to-text &amp; text-to-speech, and automatic GitHub updates right from your system tray.

---

## ✨ Key Features

### 🐧 Ghost Penguin System Tray &amp; Quick Menu
- **Native Monochrome Symbolic Tray Icon:** Blends seamlessly with standard Linux tray icons (Wi-Fi, Bluetooth, Volume) while dynamically shifting color to reflect real-time model state.
- **Dynamic Right-Click Quick Menu:** Check active model status, jump into Chat / Quick Text Assist / Voice Assistant, switch between your **starred Favorite models** in one click, or unload VRAM without even opening the main window.
- **Boot-Safe Autostart:** Built-in XDG autostart with desktop panel delay (`GNOME`, `Cinnamon`, `MATE`, `XFCE`, `KDE Plasma`) and automatic tray readiness retry.

### 🧠 Resilient GGUF Engine (Split Shards, 1-Bit Models &amp; Auto-Metadata)
- **Pure-Binary GGUF v1/v2/v3 Reader:** Reads context length, layer count, architecture, RoPE/YaRN, MTP layers, and thinking templates directly without crashing on experimental or 1-bit quantizations (such as PrismML **Bonsai `Q1_0` / `Q1_0_G128`**, `TQ1_0`, `TQ2_0`, `MXFP4`, `NVFP4`).
- **Smart Split-GGUF Grouping:** Multi-part models (`-00001-of-00003.gguf`, etc.) are automatically grouped into a single clean card with combined total size, shard badge, unified deletion, and clean API aliases.
- **Favorites &amp; Mini Speed Benchmark:** Star frequently used models to pin them to the top, and run one-click **TTFT (ms) &amp; tokens/sec** benchmarks saved right onto each model card.

### 💻 Disciplined Linux SysAdmin Copilot &amp; Document Chat
- **In-Chat Terminal Execution:** Safe read-only diagnostic commands run seamlessly on auto-pilot only when you actually request system inspection (casual greetings stay normal chat!).
- **Native Linux Root Elevation (`pkexec`):** Privileged `sudo` commands (package updates, service restarts, firewall changes) prompt via your desktop's native **Polkit** password dialog with explicit safety confirmations for critical commands.
- **Multimodal Vision + Code/Log/PDF Drop:** Drag and drop images (`.png`, `.jpg`, `.webp`) for VLMs (`--mmproj`), or drop `.pdf`, `.log`, `.py`, `.sh`, `.conf`, `.json`, and `.md` files directly into chat context.
- **Collapsible Reasoning &amp; Session Export:** Dedicated collapsible `Reasoning` cards for `<think>` models, plus JSON session save/load and Markdown (`.md`) export.

### ⚡ Quick Text Assist (`Ctrl+Alt+A`)
- Highlight any text anywhere on your Linux desktop and press **`Ctrl+Alt+A`** (or trigger `--quick-assist` on Wayland) to open a sleek floating popup to **Summarize**, **Translate (TR/EN)**, **Explain Code**, **Fix/Improve**, or run any custom instruction using your local model.

### 🎙️ 100% Offline Voice Assistant (Whisper + Piper TTS)
- **Speech-to-Text (`whisper-cli`):** Push-to-talk local transcription with Turkish, English, and Auto language detection.
- **Offline Neural Voice Replies (Piper TTS):** Optional one-click Turkish (`tr_TR-dfki-medium`) and English (`en_US-lessac-medium`) neural voice synthesis played directly through PipeWire/PulseAudio/ALSA.

### ⚖️ Asymmetric Multi-GPU Load Balancer &amp; Idle Auto-Unload
- **Main GPU Selection (`--main-gpu`) &amp; Desktop VRAM Headroom:** Keep your graphical desktop smooth by reserving dedicated VRAM per GPU and dynamically calculating `-ts` layer splits across dGPU + iGPU or dual-GPU rigs.
- **Idle Auto-Unload + Gateway Auto-Reload:** Automatically free VRAM after `5–60 minutes` of inactivity (great before launching games!) and transparently reload your model when the next API or chat request arrives.
- **Dual OpenAI + Ollama API Gateway (`:8080`):** Plug directly into Cursor, Continue.dev, Cline, Open WebUI, or Ollama clients with automatic on-demand model switching.

### 🔄 Built-In App &amp; Engine Updaters
- **GitHub Release Self-Updater:** Automatically checks [Bayborahan/Linux-Tray-AI Releases](https://github.com/Bayborahan/Linux-Tray-AI/releases) on startup, notifies you with release notes when a new version drops, and installs the matching `.deb` or `.rpm` via Polkit in one click.
- **One-Click `llama.cpp` Runtime Updater:** Update your Vulkan, CPU, ROCm, or CUDA `llama-server` backend directly from GitHub releases or native source build inside Settings.

---

## 👻 Ghost Penguin Tray States

| State | Tray Color | Meaning |
| :--- | :---: | :--- |
| **Ready / Idle** | `#d8dee9` (Light Gray) | Service ready, no model loaded — blends natively with system icons |
| **Loading** | `#e0af68` (Amber) | Loading GGUF weights into VRAM / RAM |
| **Active** | `#9ece6a` (Green) | Model loaded in memory and ready for requests |
| **Generating** | `#bb9af7` (Violet) | Actively streaming tokens or executing prompt processing |
| **Stopped** | `#f7768e` (Coral Red) | Server service stopped or encountered an error |

---

## 🛠️ Installation &amp; Quick Start

Download the latest `.deb` or `.rpm` package from the **[GitHub Releases](https://github.com/Bayborahan/Linux-Tray-AI/releases)** page — everything (Python runtime, PyQt6, SVG icons, and Vulkan/AVX2 `llama-server`) is bundled inside.

### 📦 Ubuntu / Debian / Linux Mint (`.deb`)
```bash
sudo apt install ./linux-tray-ai_*_amd64.deb
```

### 📦 Fedora / RHEL / openSUSE (`.rpm`)
```bash
sudo dnf install ./linux-tray-ai-*.x86_64.rpm
```

Once installed, launch **Linux Tray AI** from your application menu (look for the Ghost Penguin icon) or run `linux-tray-ai` from a terminal.

### 👨‍💻 From Source (Developers)
```bash
git clone https://github.com/Bayborahan/Linux-Tray-AI.git
cd Linux-Tray-AI
python3 -m venv --system-site-packages venv
./venv/bin/pip install -r requirements.txt
./run.sh
```

---

## ⌨️ Shortcuts &amp; CLI Triggers

Linux Tray AI enforces a single running instance and forwards CLI flags directly to the active tray process — ideal for custom Wayland/GNOME/KDE/MATE/Cinnamon keyboard shortcuts:

| Shortcut / Command | Action |
| :--- | :--- |
| `Ctrl+Alt+A` *(X11 built-in)* | Open **Quick Text Assist** with currently selected/clipboard text |
| `linux-tray-ai --quick-assist` | Trigger **Quick Text Assist** (works on both X11 &amp; Wayland) |
| `linux-tray-ai --chat` | Open the **Chat &amp; SysAdmin Copilot** window |
| `linux-tray-ai --voice` | Open the **Offline Voice Assistant** window |

---

## 📜 License

This project is licensed under the **MIT License**. See the `LICENSE` file for details.
