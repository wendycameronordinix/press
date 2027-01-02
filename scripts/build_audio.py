#!/usr/bin/env python3
"""Build chapterized .m4b and 64 kbps mono .mp3 ZIP audiobooks."""

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from lib.book import load_book

AUDIO_CUE_BLOCK_RE = re.compile(r"<!--\s*audio:\s*(.*?)\s*-->", re.DOTALL | re.IGNORECASE)
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
TABLE_BLOCK_RE = re.compile(r"(?:^\|.*\|\s*\n)+", re.MULTILINE)
IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]+\)")
LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
CITATION_RE = re.compile(r"\[[^\]]*?@[a-zA-Z0-9_:-]+[^\]]*\]")
INLINE_CITE_RE = re.compile(r"(?<![\w.])@[a-zA-Z0-9_:-]+")
ATTR_BLOCK_RE = re.compile(r"\{[.#][^}]+\}")
EMOJI_RE = re.compile(r"[✅❌⚠🔑📝📎🚀🎯]")
AUDIO_EXTS = (".wav", ".flac", ".m4a", ".mp3", ".aiff")

_GH_BASE = "/".join([
    "https://github.com",
    "thewh1teagle",
    "kokoro-onnx",
    "releases",
    "download",
    "model-files-v1.0",
])

_HF_BASE = "/".join([
    "https://huggingface.co",
    "onnx-community",
    "Kokoro-82M-v1.0-ONNX",
    "resolve",
    "main",
    "onnx",
])

KOKORO_MIRRORS = {
    "kokoro-v1.0.onnx": [
        f"{_GH_BASE}/kokoro-v1.0.onnx",
        f"{_HF_BASE}/model.onnx",
    ],
    "voices-v1.0.bin": [
        f"{_GH_BASE}/voices-v1.0.bin",
    ],
}


def ensure_kokoro_models() -> tuple[Path, Path]:
    cache_dir = Path.home() / ".cache" / "ordinix-press" / "kokoro"
    cache_dir.mkdir(parents=True, exist_ok=True)
    model_path = cache_dir / "kokoro-v1.0.onnx"
    voices_path = cache_dir / "voices-v1.0.bin"

    for fname, dest in (("kokoro-v1.0.onnx", model_path), ("voices-v1.0.bin", voices_path)):
        if dest.exists() and dest.stat().st_size > 1_000_000:
            continue
        last_err: Exception | None = None
        for url in KOKORO_MIRRORS[fname]:
            try:
                print(f"Downloading {fname} from {url}...", flush=True)
                tmp_dest = dest.with_suffix(".tmp")
                urllib.request.urlretrieve(url, tmp_dest)
                if tmp_dest.stat().st_size < 1_000_000:
                    raise RuntimeError(f"Downloaded {fname} is unexpectedly small")
                tmp_dest.replace(dest)
                last_err = None
                break
            except Exception as err:
                last_err = err
        if last_err is not None:
            raise RuntimeError(f"Failed to download {fname} from all mirrors") from last_err

    return model_path, voices_path


def run_validation(press_root: Path, book_dir: Path) -> None:
    validate_script = press_root / "scripts" / "validate.py"
    result = subprocess.run([sys.executable, str(validate_script), "--book-dir", str(book_dir)])
    if result.returncode != 0:
        print("[ERROR] Build aborted because validation failed.")
        sys.exit(result.returncode)


def markdown_to_speech(md_text: str, heading_prefix: str = "") -> str:
    """Convert chapter Markdown into clean spoken prose, preserving <!-- audio: --> cues."""
    text = AUDIO_CUE_BLOCK_RE.sub(lambda m: f"\n\n{m.group(1).strip()}\n\n", md_text)
    text = HTML_COMMENT_RE.sub("", text)
    text = FENCED_CODE_RE.sub("\nCode example omitted in audio edition.\n", text)
    text = TABLE_BLOCK_RE.sub(
        "\nRefer to the companion digital edition for the summary table.\n", text
    )
    text = IMAGE_RE.sub("", text)
    text = CITATION_RE.sub("", text)
    text = INLINE_CITE_RE.sub("", text)
    text = ATTR_BLOCK_RE.sub("", text)
    text = LINK_RE.sub(r"\1", text)
    text = EMOJI_RE.sub("", text)

    lines: list[str] = []
    first_h1_seen = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("# ") and not first_h1_seen:
            first_h1_seen = True
            title = line[2:].strip()
            lines.append(f"{heading_prefix}{title}." if heading_prefix else f"{title}.")
            lines.append("")
        elif line.startswith("#"):
            heading = line.lstrip("#").strip()
            lines.append(f"\n{heading}.\n")
        else:
            line = re.sub(r"^[-*+]\s+", "", line)
            line = re.sub(r"^\d+\.\s+", "", line)
            line = re.sub(r"`([^`]+)`", r"\1", line)
            line = re.sub(r"\*{1,3}([^*]+)\*{1,3}", r"\1", line)
            line = re.sub(r"_{1,2}([^_]+)_{1,2}", r"\1", line)
            lines.append(line)

    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\s+([.,;:!?])", r"\1", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def chunk_paragraphs(text: str, max_chars: int = 3500) -> list[str]:
    """Group paragraphs into API/model-safe chunks without splitting sentences."""
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    for para in [p.strip() for p in text.split("\n\n") if p.strip()]:
        if current and current_len + len(para) + 2 > max_chars:
            chunks.append("\n\n".join(current))
            current = [para]
            current_len = len(para)
        else:
            current.append(para)
            current_len += len(para) + 2

    if current:
        chunks.append("\n\n".join(current))
    return chunks


def find_recorded_track(narration_dir: Path, idx: int, stem: str) -> Path:
    """Locate a matching recording (e.g., 01-front-matter.wav or 00-front-matter.wav)."""
    candidates = [narration_dir / f"{idx:02d}-{stem}{ext}" for ext in AUDIO_EXTS] + [
        narration_dir / f"{stem}{ext}" for ext in AUDIO_EXTS
    ]
    for path in candidates:
        if path.exists():
            return path
    raise FileNotFoundError(
        f"Missing recorded narration for '{stem}' in {narration_dir} "
        f"(expected {idx:02d}-{stem}.wav or {stem}.wav)"
    )


class SpeechSynthesizer:
    def __init__(
        self,
        engine: str,
        voice: str,
        speed: float,
        narration_dir: Path | None = None,
    ) -> None:
        self.engine = engine
        self.voice = voice
        self.speed = speed
        self.narration_dir = narration_dir
        self._kokoro = None
        self._openai = None

        if engine == "kokoro":
            from kokoro_onnx import Kokoro

            model_path, voices_path = ensure_kokoro_models()
            self._kokoro = Kokoro(str(model_path), str(voices_path))
        elif engine == "openai":
            from openai import OpenAI

            self._openai = OpenAI()

    def render_wav(self, spoken_text: str, out_wav: Path, idx: int = 0, stem: str = "") -> None:
        if self.engine == "recorded":
            if not self.narration_dir:
                raise ValueError("narration_dir is required for --engine recorded")
            src_audio = find_recorded_track(self.narration_dir, idx, stem)
            subprocess.run(
                [
                    "ffmpeg", "-y", "-i", str(src_audio),
                    "-af", "loudnorm=I=-19:TP=-3.0:LRA=11",
                    "-ar", "24000", "-ac", "1", str(out_wav),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return

        if self.engine == "kokoro":
            import numpy as np
            import soundfile as sf

            paragraphs = [p.strip() for p in spoken_text.split("\n\n") if p.strip()]
            segments = []
            sample_rate = 24000
            for p_idx, para in enumerate(paragraphs, start=1):
                print(
                    f"   [{p_idx}/{len(paragraphs)}] Synthesizing ({len(para)} chars)...",
                    flush=True,
                )
                samples, sr = self._kokoro.create(
                    para, voice=self.voice, speed=self.speed, lang="en-gb"
                )
                sample_rate = sr
                segments.append(samples)
                segments.append(np.zeros(int(sr * 0.35), dtype=samples.dtype))

            combined = np.concatenate(segments) if segments else np.zeros(1, dtype="float32")
            sf.write(str(out_wav), combined, sample_rate)
            return

        if self.engine == "openai":
            with tempfile.TemporaryDirectory(prefix="ordinix-oai-") as tmp:
                tmp_dir = Path(tmp)
                concat_list = tmp_dir / "parts.txt"
                part_files: list[str] = []
                for c_idx, chunk in enumerate(chunk_paragraphs(spoken_text, max_chars=3800)):
                    part_mp3 = tmp_dir / f"part-{c_idx:03d}.mp3"
                    resp = self._openai.audio.speech.create(
                        model="gpt-4o-mini-tts",
                        voice=self.voice,
                        input=chunk,
                        speed=self.speed,
                    )
                    resp.write_to_file(str(part_mp3))
                    part_files.append(f"file '{part_mp3}'")

                concat_list.write_text("\n".join(part_files), encoding="utf-8")
                subprocess.run(
                    [
                        "ffmpeg", "-y", "-f", "concat", "-safe", "0",
                        "-i", str(concat_list), "-ar", "24000", "-ac", "1", str(out_wav),
                    ],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            return

        if self.engine == "mock":
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "lavfi",
                    "-i", "anullsrc=r=24000:cl=mono",
                    "-t", "0.5", str(out_wav),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return

        # Fast-draft macOS `say` backend
        with tempfile.TemporaryDirectory(prefix="ordinix-say-") as tmp:
            tmp_dir = Path(tmp)
            txt_file = tmp_dir / "script.txt"
            aiff_file = tmp_dir / "raw.aiff"
            txt_file.write_text(spoken_text, encoding="utf-8")
            wpm = int(175 * self.speed)
            subprocess.run(
                ["say", "-v", self.voice, "-r", str(wpm), "-f", str(txt_file), "-o", str(aiff_file)],
                check=True,
            )
            subprocess.run(
                ["ffmpeg", "-y", "-i", str(aiff_file), "-ar", "24000", "-ac", "1", str(out_wav)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )


def get_duration_ms(audio_path: Path) -> int:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(audio_path),
        ],
        text=True,
    ).strip()
    return int(round(float(out) * 1000))


def encode_mp3_track(
    wav_path: Path,
    mp3_path: Path,
    title: str,
    author: str,
    album: str,
    track_num: int,
    cover_path: Path | None,
) -> None:
    cmd = ["ffmpeg", "-y", "-i", str(wav_path)]
    if cover_path and cover_path.exists():
        cmd.extend(["-i", str(cover_path), "-map", "0:a", "-map", "1:v"])
    cmd.extend([
        "-c:a", "libmp3lame", "-b:a", "64k", "-ac", "1",
        "-id3v2_version", "3",
        "-metadata", f"title={title}",
        "-metadata", f"artist={author}",
        "-metadata", f"album={album}",
        "-metadata", f"track={track_num}",
        str(mp3_path),
    ])
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def build_m4b(
    tracks: list[tuple[str, Path]],
    m4b_path: Path,
    title: str,
    author: str,
    cover_path: Path | None,
) -> None:
    with tempfile.TemporaryDirectory(prefix="ordinix-m4b-") as tmp:
        tmp_dir = Path(tmp)
        concat_txt = tmp_dir / "concat.txt"
        meta_txt = tmp_dir / "ffmetadata.txt"

        concat_lines: list[str] = []
        meta_lines = [";FFMETADATA1", f"title={title}", f"artist={author}", f"album={title}", ""]
        cursor_ms = 0

        for chap_title, wav_path in tracks:
            dur_ms = get_duration_ms(wav_path)
            concat_lines.append(f"file '{wav_path.resolve()}'")
            meta_lines.extend([
                "[CHAPTER]",
                "TIMEBASE=1/1000",
                f"START={cursor_ms}",
                f"END={cursor_ms + dur_ms}",
                f"title={chap_title}",
                "",
            ])
            cursor_ms += dur_ms

        concat_txt.write_text("\n".join(concat_lines), encoding="utf-8")
        meta_txt.write_text("\n".join(meta_lines), encoding="utf-8")

        cmd = [
            "ffmpeg", "-y", "-f", "concat", "-safe", "0",
            "-i", str(concat_txt), "-i", str(meta_txt),
        ]
        if cover_path and cover_path.exists():
            cmd.extend(["-i", str(cover_path)])
        cmd.extend(["-map", "0:a", "-map_metadata", "1"])
        if cover_path and cover_path.exists():
            cmd.extend(["-map", "2:v", "-c:v", "mjpeg", "-disposition:v:0", "attached_pic"])
        cmd.extend([
            "-c:a", "aac", "-b:a", "64k", "-ac", "1", "-movflags", "+faststart", str(m4b_path)
        ])
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build chapterized .m4b and .mp3 ZIP audiobooks")
    parser.add_argument("--book-dir", default="demo", help="Path to the target book directory")
    parser.add_argument(
        "--engine",
        choices=("kokoro", "openai", "say", "recorded", "mock"),
        default="kokoro",
    )
    parser.add_argument(
        "--voice", default=None, help="Voice ID (e.g. bf_emma, bm_george, onyx, Daniel)"
    )
    parser.add_argument(
        "--speed", type=float, default=1.0, help="Speech speed multiplier (default: 1.0)"
    )
    parser.add_argument(
        "--export-script",
        action="store_true",
        help="Write clean teleprompter scripts to dist/<slug>/scripts/ and exit",
    )
    parser.add_argument(
        "--force", action="store_true", help="Re-synthesize all chapters instead of using cached WAVs"
    )
    parser.add_argument("--skip-validate", action="store_true", help="Skip running validate.py first")
    args = parser.parse_args()

    default_voices = {
        "kokoro": "bf_emma",
        "openai": "onyx",
        "say": "Daniel",
        "recorded": "human",
        "mock": "silent",
    }
    voice = args.voice or default_voices[args.engine]

    press_root = Path(__file__).resolve().parents[1]
    book = load_book(args.book_dir)
    if not args.skip_validate:
        run_validation(press_root, book.book_dir)

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RuntimeError("ffmpeg and ffprobe are required (`brew install ffmpeg`).")

    sections: list[tuple[Path, str]] = [(p, "") for p in book.front_matter]
    sections.extend((p, f"Chapter {i}: ") for i, p in enumerate(book.chapters, start=1))
    sections.extend((p, f"Appendix {i}: ") for i, p in enumerate(book.appendices, start=1))

    scripts_dir = book.out_dir / "scripts"
    if args.export_script:
        if scripts_dir.exists():
            shutil.rmtree(scripts_dir)
        scripts_dir.mkdir(parents=True, exist_ok=True)
        for idx, (md_path, prefix) in enumerate(sections, start=1):
            spoken = markdown_to_speech(md_path.read_text(encoding="utf-8"), heading_prefix=prefix)
            if not spoken:
                continue
            script_out = scripts_dir / f"{idx:02d}-{md_path.stem}.txt"
            script_out.write_text(spoken + "\n", encoding="utf-8")
            print(f"[{idx:02d}/{len(sections):02d}] Exported script -> {script_out.name}")
        print(f"\n✅ Teleprompter scripts exported to {scripts_dir}")
        return

    build_wav_dir = book.out_dir / ".build" / "audio-wav"
    build_wav_dir.mkdir(parents=True, exist_ok=True)
    mp3_dir = book.out_dir / "audio"
    if mp3_dir.exists():
        shutil.rmtree(mp3_dir)
    mp3_dir.mkdir(parents=True, exist_ok=True)

    normalized_cover = book.out_dir / "audiobook" / "cover-square.jpg"
    cover_path = normalized_cover if normalized_cover.exists() else book.covers["square"]

    synth = SpeechSynthesizer(
        engine=args.engine,
        voice=voice,
        speed=args.speed,
        narration_dir=book.book_dir / "narration",
    )
    album_title = book.meta.get("title", book.slug)
    author = book.meta.get("author", "Ordinix")

    wav_tracks: list[tuple[str, Path]] = []
    mp3_files: list[Path] = []

    for idx, (md_path, prefix) in enumerate(sections, start=1):
        spoken = markdown_to_speech(md_path.read_text(encoding="utf-8"), heading_prefix=prefix)
        if not spoken:
            continue
        chap_title = spoken.splitlines()[0].rstrip(".")
        wav_path = build_wav_dir / f"{idx:02d}-{md_path.stem}-{args.engine}-{voice}.wav"
        mp3_path = mp3_dir / f"{idx:02d}-{md_path.stem}.mp3"

        is_cached = (
            not args.force
            and wav_path.exists()
            and wav_path.stat().st_mtime >= md_path.stat().st_mtime
        )
        if is_cached:
            print(f"[{idx:02d}/{len(sections):02d}] (cached) {chap_title}", flush=True)
        else:
            print(f"[{idx:02d}/{len(sections):02d}] ({args.engine}:{voice}) {chap_title}...", flush=True)
            tmp_wav = wav_path.with_suffix(".tmp.wav")
            synth.render_wav(spoken, tmp_wav, idx=idx, stem=md_path.stem)
            tmp_wav.replace(wav_path)

        encode_mp3_track(wav_path, mp3_path, chap_title, author, album_title, idx, cover_path)
        wav_tracks.append((chap_title, wav_path))
        mp3_files.append(mp3_path)

    m4b_path = book.out_dir / f"{book.slug}.m4b"
    print(f"Packaging chapterized M4B -> {m4b_path.name}...", flush=True)
    build_m4b(wav_tracks, m4b_path, album_title, author, cover_path)

    zip_path = book.out_dir / f"{book.slug}-audiobook-mp3.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as zf:
        for mp3 in mp3_files:
            zf.write(mp3, arcname=mp3.name)
        if cover_path and cover_path.exists():
            zf.write(cover_path, arcname="cover.jpg")

    print("\n✅ Audiobook complete:")
    print(f"   M4B: {m4b_path} ({m4b_path.stat().st_size / (1024 * 1024):.2f} MB)")
    print(f"   ZIP: {zip_path} ({zip_path.stat().st_size / (1024 * 1024):.2f} MB)")


if __name__ == "__main__":
    main()
