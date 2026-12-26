# Antigravity Clipper

**Zero-token, 100% local selective conversation exporter for Google Antigravity.**

[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen.svg)](#quick-start)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

> Pick the exact turns you want to share from any local Antigravity conversation, redact private paths/IPs/keywords in one click, and export clean **Standalone HTML**, **Print-Ready PDF**, or **Markdown** — **without spending a single LLM token**.

---

## Why Antigravity Clipper?

When a long Antigravity session spans multiple topics (or contains local file paths, credentials, and verbose tool logs), asking the AI to rewrite and share parts of it wastes tokens and loses the original wording.

**Antigravity Clipper** reads your local `~/.gemini/antigravity/brain/*/transcript*.jsonl` logs directly on `127.0.0.1` and gives you a fast, offline visual picker:

- **Zero Tokens, Zero Cloud, Zero Dependencies** — Pure Python 3 standard library (`app.py` + `index.html`). No `pip install`, no telemetry, no API calls.
- **Selective Turn-by-Turn Export** — Groups raw JSONL events into clean Q&A turns with checkboxes, **Shift+Click range selection**, keyword filtering, All / None / Invert.
- **One-Click Local Privacy Redaction** — Automatically masks local Windows/macOS/Linux file paths, IPv4 addresses, emails, and custom sensitive keywords before export.
- **4 Clean Export Formats**:
  - **Standalone HTML** (100% offline, zero CDN, dark/light toggle, embedded uploaded images via Base64)
  - **Print-Ready PDF** (clean print stylesheet directly via browser Print → Save as PDF)
  - **Clean Markdown (`.md`)** (ready for Notion, Obsidian, GitHub, Feishu, etc.)
  - **Copy to Clipboard**
- **Granular Toggles** — Optionally include or hide Thinking blocks, Tool Call summaries, Timestamps, and Uploaded Images.
- **Bilingual UI** — Instant `EN / 中文` switcher.

---

## Quick Start

```bash
git clone https://github.com/dubaib/antigravity-clipper.git
cd antigravity-clipper
python app.py
```

Or on Windows, simply double-click **`start.bat`** — your browser opens automatically.

### CLI Options

```bash
python app.py --port 8765             # Bind to a fixed localhost port
python app.py --dir /path/to/brain    # Add a custom brain directory
python app.py --no-browser            # Start server without opening browser
```

By default, Antigravity Clipper automatically scans:
- `~/.gemini/antigravity/brain`
- `~/.gemini/antigravity-cli/brain`
- `~/.gemini/antigravity-ide/brain`

---

## 中文简介

**Antigravity Clipper** 是一款专为 Google Antigravity 打造的**纯本地离线、0 Token 选择性对话导出工具**。

- **零依赖开箱即用**：仅依赖 Python 3 标准库，无需 `pip install`，Windows 双击 `start.bat` 即可启动。
- **精准勾选轮次**：自动读取本机所有历史会话并归并为清晰的问答轮次，支持单选、搜索过滤与 **Shift 范围连选**。
- **内置本地脱敏**：一键屏蔽本机文件路径、IP、邮箱及自定义敏感词，放心转发给朋友或同事。
- **多格式一键导出**：支持离线单文件精美 HTML（图片内嵌、自带明暗主题）、一键另存为 PDF、纯净 Markdown 下载与剪贴板复制。

---

## Security & Privacy

- Binds strictly to `127.0.0.1` (localhost only).
- Strict path-traversal validation on conversation IDs and media filenames.
- Never sends any request outside your machine.

## License

[MIT](LICENSE)
