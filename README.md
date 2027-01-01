# Ordinix Press

A reusable, multi-format digital publishing engine built with Python, Pandoc, XeLaTeX, and FFmpeg. Compiles Markdown manuscripts into print/digital PDF, EPUB3, KDP-compliant Kindle EPUB3, and chapterized audiobooks.

## Architecture

`press` is decoupled from book manuscripts. All scripts accept `--book-dir <path>` so a single engine builds both the built-in `demo` fixture and external book repositories (such as `../evolveordie`).

```text
press/
├── .github/workflows/ci.yml   # Flake8, Pytest, and demo build CI
├── demo/                      # Lightweight test fixture (Front Matter + Chapter 1)
├── scripts/
│   ├── lib/book.py            # Shared BookProject manifest & path loader
│   ├── validate.py            # Validates covers, assets, @citations, and audio cues
│   ├── validate-covers.py     # Checks cover dimensions and aspect ratios
│   ├── build-pdf.py           # Pandoc -> LaTeX -> XeLaTeX (2 passes)
│   ├── build-epub.py          # Pandoc -> Reflowable EPUB3
│   ├── build-kindle.py        # Pandoc -> KDP EPUB3 (SVG->PNG + EPUBCheck)
│   └── build-audio.py         # TTS & human narration -> .m4b + .mp3 ZIP
├── tests/                     # Pytest suite
├── themes/
│   ├── harvard.csl            # Cite Them Right Harvard referencing
│   └── ordinix-press/         # print.tex, epub.css, Lua filters, and 128px PNG icons
├── Makefile
└── pyproject.toml
```

---

## Prerequisites

### System Toolchain
* **Python 3.11+**
* **Pandoc** & **XeLaTeX** (MacTeX on macOS, or `texlive-xetex` + `lmodern` on Linux)
* **FFmpeg** & **FFprobe** (`brew install ffmpeg`)
* **librsvg** (`brew install librsvg`) — converts `.svg` diagrams to `.png` for Kindle
* **Java JRE + EPUBCheck 5.4.0** — validates Kindle EPUB3 output

### Python Setup

```bash
# Core + dev tools (Flake8, Pytest, EPUBCheck)
pip install -e ".[dev]"

# Optional: Neural TTS audio dependencies (Kokoro-82M & OpenAI)
pip install -e ".[audio]"
```

---

## Quick Start

Use the `Makefile` targets for common workflows:

```bash
# Run Flake8 linter and Pytest suite
make test

# Build all four formats for the built-in demo book -> dist/demo/
make demo

# Build all four formats for an external book -> ../evolveordie/dist/
make book BOOK=../evolveordie
```

### Individual Build Commands

```bash
python3 scripts/validate.py --book-dir ../evolveordie
python3 scripts/build-pdf.py --book-dir ../evolveordie --skip-validate
python3 scripts/build-epub.py --book-dir ../evolveordie --skip-validate
python3 scripts/build-kindle.py --book-dir ../evolveordie --skip-validate
python3 -u scripts/build-audio.py --book-dir ../evolveordie --engine kokoro --voice bf_emma --skip-validate
```

Outputs are written to `dist/<slug>/` (for `demo`) or `<book-dir>/dist/` (for external books):
* `<slug>.pdf` — Print/Digital PDF with full-bleed cover, Roman-numeral front matter, and `tabularray` tables
* `<slug>.epub` — Reflowable EPUB3
* `<slug>-kindle.epub` — KDP-compliant EPUB3 (SVG diagrams rasterized to PNG, verified with `epubcheck`)
* `<slug>.m4b` & `<slug>-audiobook-mp3.zip` — 64 kbps mono chapterized audiobook with embedded square cover art

---

## Manuscript Conventions

Each book repository requires a `book.yml` manifest and a flat `assets/` folder:

```yaml
slug: evolve-or-die
cover_prefix: evolve-or-die
theme: ordinix-press
title: "Evolve or Die: The Architecture of Cooperation"
subtitle: "Untangling Monolithic Systems and Operating Models"
author: "Wendy Cameron"
publisher: "Ordinix Limited"
language: en-GB
bibliography: references.bib

front_matter:
  - chapters/00-front-matter.md

chapters:
  - chapters/01-monolith-to-microservices.md

appendices: []
```

### Covers & Diagrams (`assets/`)
* **Portrait cover:** `<cover_prefix>-1600-2560.jpg` (PDF, EPUB, Kindle)
* **Square cover:** `<cover_prefix>-3000-3000.jpg` (Audiobook `.m4b` and MP3 ID3 tags)
* **Landscape cover:** `<cover_prefix>-1920-1080.jpg` (Storefront catalogue card)
* **Diagrams:** Referenced via standard Markdown `![Alt text](diagram.svg)` or `![Alt text](diagram.png)` inside `assets/`.

### Citations, Icons & Audio Cues
* **UK Harvard Citations:** Use Pandoc syntax (`[@key]`) backed by `references.bib`. `chapter-refs.lua` automatically generates per-chapter `References` lists plus an alphabetical A–Z `Appendix N: Bibliography`.
* **Inline Icons:** `icons.lua` replaces `✅`, `❌`, `⚠`, `🔑`, `📝`, `📎`, `🚀`, and `🎯` at build time with crisp 128px PNG icons.
* **Diagram Audio Cues:** Add `<!-- audio: Spoken description of the diagram. -->` beneath visual diagrams. `build-audio.py` narrates these cues while stripping tables, citations, code blocks, and emojis.

---

## Audiobook Engines & Human Narration

`scripts/build-audio.py` supports multiple backends via `--engine`:

| Engine | Command | Notes |
| :--- | :--- | :--- |
| **Kokoro-82M** (default) | `--engine kokoro --voice bf_emma` | Local neural UK English TTS (`bf_emma`, `bm_george`). Models auto-download to `~/.cache/ordinix-press/kokoro/`. |
| **OpenAI TTS** | `--engine openai --voice onyx` | Cloud neural TTS via `gpt-4o-mini-tts` (requires `OPENAI_API_KEY`). |
| **macOS `say`** | `--engine say --voice Daniel` | Fast offline draft synthesis on macOS. |
| **Human Recording** | `--engine recorded` | Masters chapter audio files from `<book-dir>/narration/` to **-19 LUFS** via FFmpeg `loudnorm`. |
| **CI Mock** | `--engine mock` | Generates 0.5s silent tracks for fast CI packaging verification. |

### Recording Your Own Narration
1. Export clean teleprompter reading scripts (with citations and tables stripped and `<!-- audio: -->` cues expanded):
   ```bash
   python3 scripts/build-audio.py --book-dir ../evolveordie --export-script
   ```
2. Record lossless mono WAV files (`01-00-front-matter.wav`, `02-01-monolith-to-microservices.wav`, etc.) into `../evolveordie/narration/`.
3. Master and package the audiobook:
   ```bash
   python3 scripts/build-audio.py --book-dir ../evolveordie --engine recorded
   ```
