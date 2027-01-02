#!/usr/bin/env python3
import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

from lib.book import BookProject, load_book
from lib.epub_postprocess import fix_copyright_order


def run_validation(press_root: Path, book_dir: Path) -> None:
    validate_script = press_root / "scripts" / "validate.py"
    result = subprocess.run([sys.executable, str(validate_script), "--book-dir", str(book_dir)])
    if result.returncode != 0:
        print("[ERROR] Build aborted because validation failed.")
        sys.exit(result.returncode)


def resolve_theme_asset(book: BookProject, filename: str) -> Path:
    for folder in (book.theme_dir, book.themes_dir):
        candidate = folder / filename
        if candidate.exists():
            return candidate
    raise FileNotFoundError(f"Could not find '{filename}' in {book.theme_dir} or {book.themes_dir}")


def prepare_epub_assets(book: BookProject, max_px: int = 1400) -> Path:
    """Copy diagrams into .build/epub-assets and downscale oversized images for e-readers."""
    epub_assets = book.out_dir / ".build" / "epub-assets"
    if epub_assets.exists():
        shutil.rmtree(epub_assets)
    epub_assets.mkdir(parents=True, exist_ok=True)

    src_assets = book.book_dir / "assets"
    if not src_assets.exists():
        return epub_assets

    for item in src_assets.iterdir():
        if not item.is_file():
            continue
        dest = epub_assets / item.name
        shutil.copy2(item, dest)

        if item.suffix.lower() in (".png", ".jpg", ".jpeg") and shutil.which("sips"):
            subprocess.run(
                ["sips", "-Z", str(max_px), str(dest)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

    return epub_assets


def _mark_headings(
    md_text: str,
    min_level: int,
    max_level: int,
    attributes: str,
    title_prefix: str = "",
    count: int = 0,
) -> str:
    level_pattern = "#" if min_level == max_level == 1 else rf"#{{{min_level},{max_level}}}"
    pattern = rf"^({level_pattern})\s+(.+?)(?:\s*\{{.*?\}})?$"

    def replacement(match: re.Match[str]) -> str:
        return f"{match.group(1)} {title_prefix}{match.group(2)} {{{attributes}}}"

    return re.sub(pattern, replacement, md_text, count=count, flags=re.MULTILINE)


def _mark_unnumbered_h1(md_text: str) -> str:
    return _mark_headings(md_text, 1, 1, ".unnumbered")


def _mark_unlisted_subheadings(md_text: str) -> str:
    return _mark_headings(md_text, 2, 6, ".unnumbered .unlisted")


def assemble_epub_markdown(book: BookProject) -> Path:
    build_tmp = book.out_dir / ".build"
    build_tmp.mkdir(parents=True, exist_ok=True)
    assembled_path = build_tmp / f"{book.slug}-epub.md"

    parts: list[str] = []

    # 0. Copyright heading (hidden in CSS)
    # Front matter starts with <section class="copyright"> before any H1.
    # Without an explicit heading, Pandoc's EPUB writer invents one from
    # the book title metadata, duplicating the title page above copyright.
    # Injecting a hidden, unlisted Copyright heading gives that preamble
    # its own chapter file, so the block can sit at the bottom like print.
    if book.front_matter:
        first_fm = book.front_matter[0].read_text(encoding="utf-8")
        if '<section class="copyright">' in first_fm:
            parts.append("# Copyright {.unnumbered .unlisted}\n")

    # 1. Front matter (unnumbered so Preface/About don't become Chapter 1)
    for fm_path in book.front_matter:
        raw_fm = fm_path.read_text(encoding="utf-8").strip()
        parts.append(_mark_unnumbered_h1(raw_fm) + "\n")

    # 2. Main chapters (numbered automatically by Pandoc)
    for chap_path in book.chapters:
        parts.append(chap_path.read_text(encoding="utf-8").strip() + "\n")

    # 3. Appendices (Appendix N: Title, with level-2+ headings hidden from TOC)
    for idx, app_path in enumerate(book.appendices, start=1):
        raw_app = app_path.read_text(encoding="utf-8").strip()
        formatted_app = _mark_headings(
            raw_app,
            1,
            1,
            ".unnumbered",
            title_prefix=f"Appendix {idx}: ",
            count=1,
        )
        formatted_app = _mark_unlisted_subheadings(formatted_app)
        parts.append(formatted_app + "\n")

    # 4. Optional Index
    if book.index_file and book.index_file.exists():
        raw_idx = _mark_unnumbered_h1(book.index_file.read_text(encoding="utf-8").strip())
        raw_idx = _mark_unlisted_subheadings(raw_idx)
        parts.append(raw_idx + "\n")

    assembled_path.write_text("\n\n".join(parts), encoding="utf-8")
    return assembled_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build reflowable EPUB3 via Pandoc")
    parser.add_argument("--book-dir", default="demo", help="Path to the target book directory")
    parser.add_argument("--skip-validate", action="store_true", help="Skip running validate.py first")
    args = parser.parse_args()

    press_root = Path(__file__).resolve().parents[1]
    book = load_book(args.book_dir)

    if not args.skip_validate:
        run_validation(press_root, book.book_dir)

    epub_css = resolve_theme_asset(book, "epub.css")
    csl_file = resolve_theme_asset(book, "harvard.csl")
    lua_filter = resolve_theme_asset(book, "chapter-refs.lua")
    icons_filter = resolve_theme_asset(book, "icons.lua")

    optimized_assets = prepare_epub_assets(book)
    assembled_md = assemble_epub_markdown(book)
    output_epub = book.out_dir / f"{book.slug}.epub"

    normalized_cover = book.out_dir / "ebook" / "cover-vertical.jpg"
    cover_path = normalized_cover if normalized_cover.exists() else book.covers["portrait"]

    # Put optimized_assets first so Pandoc embeds compressed diagrams instead of huge originals
    resource_paths = ":".join([
        str(optimized_assets),
        str(book.book_dir),
        str(book.book_dir / "chapters"),
        str(book.out_dir),
    ])

    bib_appendix_num = len(book.appendices) + 1

    pandoc_cmd = [
        "pandoc",
        str(assembled_md),
        "-o",
        str(output_epub),
        "--from=markdown+tex_math_dollars+lists_without_preceding_blankline",
        "--to=epub3",
        "--toc",
        "--toc-depth=2",
        "--number-sections",
        "--epub-chapter-level=1",
        f"--resource-path={resource_paths}",
        f"--css={epub_css}",
        "-M",
        f"title={book.meta.get('title', book.slug)}",
        "-M",
        f"author={book.meta.get('author', '')}",
        "-M",
        f"publisher={book.meta.get('publisher', '')}",
        "-M",
        f"lang={book.meta.get('language', 'en-GB')}",
    ]

    if book.meta.get("subtitle"):
        pandoc_cmd.extend(["-M", f"subtitle={book.meta['subtitle']}"])

    if cover_path and cover_path.exists():
        pandoc_cmd.append(f"--epub-cover-image={cover_path}")

    if book.bib_file and csl_file.exists() and lua_filter.exists():
        pandoc_cmd.extend([
            f"--bibliography={book.bib_file}",
            f"--csl={csl_file}",
            f"--lua-filter={lua_filter}",
            "-M",
            f"bibliography-title=Appendix {bib_appendix_num}: Bibliography",
        ])

    if icons_filter.exists():
        pandoc_cmd.extend([f"--lua-filter={icons_filter}"])

    print(f"Building EPUB3 -> {output_epub}...")
    subprocess.run(pandoc_cmd, check=True)
    fix_copyright_order(output_epub)
    print(f"EPUB build complete: {output_epub}")


if __name__ == "__main__":
    main()
