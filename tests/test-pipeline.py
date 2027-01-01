import importlib.util
import subprocess
import sys
from pathlib import Path

from lib.book import load_book

PRESS_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = PRESS_ROOT / "scripts"


def _load_script_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


build_audio = _load_script_module("build_audio", "build-audio.py")


def test_load_demo_book() -> None:
    book = load_book(str(PRESS_ROOT / "demo"))
    assert book.slug == "demo"
    assert len(book.front_matter) >= 1
    assert len(book.chapters) >= 1
    assert book.covers["portrait"].exists()
    assert book.covers["square"].exists()


def test_audio_cue_extraction_and_cleanup() -> None:
    sample = (
        "# Chapter Title\n\n"
        "Body text with citation [@acm2024] and icon ✅.\n\n"
        "<!-- audio: Figure 1 illustrates the monolith boundary. -->\n\n"
        "| Col A | Col B |\n| --- | --- |\n| 1 | 2 |\n"
    )
    spoken = build_audio.markdown_to_speech(sample, heading_prefix="Chapter 1: ")
    assert "Chapter 1: Chapter Title." in spoken
    assert "Figure 1 illustrates the monolith boundary." in spoken
    assert "@acm2024" not in spoken
    assert "✅" not in spoken
    assert "Col A" not in spoken


def test_demo_validation_and_builds() -> None:
    for script in ("validate.py", "build-pdf.py", "build-epub.py", "build-kindle.py"):
        res = subprocess.run(
            [sys.executable, str(SCRIPTS / script), "--book-dir", "demo"],
            cwd=PRESS_ROOT,
        )
        assert res.returncode == 0, f"{script} failed"

    audio_res = subprocess.run(
        [sys.executable, str(SCRIPTS / "build-audio.py"), "--book-dir", "demo", "--engine", "mock"],
        cwd=PRESS_ROOT,
    )
    assert audio_res.returncode == 0, "build-audio.py failed"

    dist = PRESS_ROOT / "dist" / "demo"
    for artifact in ("demo.pdf", "demo.epub", "demo-kindle.epub", "demo.m4b", "demo-audiobook-mp3.zip"):
        out_file = dist / artifact
        assert out_file.exists() and out_file.stat().st_size > 1_000
