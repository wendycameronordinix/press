#!/usr/bin/env python3
"""Build a KDP-compliant EPUB3 edition for Amazon Kindle."""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from lib.book import BookProject, load_book
from lib.epub_postprocess import fix_copyright_order

MAX_IMAGE_PX = 1400
GITHUB_MAX_BYTES = 100 * 1024 * 1024  # 100 MB vault cap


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


def convert_svg_to_png(svg_path: Path, png_path: Path) -> None:
    """Convert an SVG diagram to PNG for KDP Enhanced Typesetting compatibility."""
    if shutil.which("rsvg-convert"):
        subprocess.run(
            ["rsvg-convert", "-w", str(MAX_IMAGE_PX), str(svg_path), "-o", str(png_path)],
            check=True,
        )
        return

    if shutil.which("inkscape"):
        subprocess.run(
            [
                "inkscape",
                str(svg_path),
                "--export-type=png",
                f"--export-width={MAX_IMAGE_PX}",
                f"--export-filename={png_path}",
            ],
            check=True,
        )
        return

    if shutil.which("qlmanage"):
        with tempfile.TemporaryDirectory() as ql_dir:
            subprocess.run(
                ["qlmanage", "-t", "-s", str(MAX_IMAGE_PX), "-o", ql_dir, str(svg_path)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            generated = Path(ql_dir) / f"{svg_path.name}.png"
            if generated.exists():
                shutil.move(str(generated), str(png_path))
                return

    raise RuntimeError(
        f"Cannot convert {svg_path.name}: install librsvg (`brew install librsvg`) or Inkscape."
    )


def downscale_image(img_path: Path, max_px: int = MAX_IMAGE_PX) -> None:
    if not shutil.which("sips"):
        return
    subprocess.run(
        ["sips", "-Z", str(max_px), str(img_path)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def prepare_kindle_assets(book: BookProject, max_px: int = MAX_IMAGE_PX) -> tuple[Path, set[str]]:
    """Copy diagrams into .build/kindle-assets, convert SVGs to PNGs, and downscale oversized images."""
    kindle_assets = book.out_dir / ".build" / "kindle-assets"
    if kindle_assets.exists():
        shutil.rmtree(kindle_assets)
    kindle_assets.mkdir(parents=True, exist_ok=True)

    converted_svgs: set[str] = set()
    src_assets = book.book_dir / "assets"
    if not src_assets.exists():
        return kindle_assets, converted_svgs

    for item in src_assets.iterdir():
        if not item.is_file():
            continue

        if item.suffix.lower() == ".svg":
            png_dest = kindle_assets / f"{item.stem}.png"
            convert_svg_to_png(item, png_dest)
            downscale_image(png_dest, max_px)
            converted_svgs.add(item.name)
        else:
            dest = kindle_assets / item.name
            shutil.copy2(item, dest)
            if item.suffix.lower() in (".png", ".jpg", ".jpeg"):
                downscale_image(dest, max_px)

    return kindle_assets, converted_svgs


def _rewrite_svg_links(md_text: str, converted_svgs: set[str]) -> str:
    if not converted_svgs:
        return md_text

    def _replace(match: re.Match) -> str:
        alt, path_str = match.group(1), match.group(2)
        if Path(path_str).name in converted_svgs:
            return f"![{alt}]({Path(path_str).with_suffix('.png')})"
        return match.group(0)

    return re.sub(r"!\[([^\]]*)\]\(([^)]+\.svg)\)", _replace, md_text, flags=re.IGNORECASE)


def _mark_unnumbered_h1(md_text: str) -> str:
    return re.sub(
        r"^#\s+(.+?)(?:\s*\{.*?\})?$",
        r"# \1 {.unnumbered}",
        md_text,
        flags=re.MULTILINE,
    )


def _mark_unlisted_subheadings(md_text: str) -> str:
    return re.sub(
        r"^(#{2,6})\s+(.+?)(?:\s*\{.*?\})?$",
        r"\1 \2 {.unnumbered .unlisted}",
        md_text,
        flags=re.MULTILINE,
    )


def assemble_kindle_markdown(book: BookProject, converted_svgs: set[str]) -> Path:
    build_tmp = book.out_dir / ".build"
    build_tmp.mkdir(parents=True, exist_ok=True)
    assembled_path = build_tmp / f"{book.slug}-kindle.md"

    parts: list[str] = []

    # Copyright heading (hidden in CSS)
    # Front matter starts with <section class="copyright"> before any H1.
    # Without an explicit heading, Pandoc's EPUB writer invents one from
    # the book title metadata, duplicating the title page above copyright.
    # Injecting a hidden, unlisted Copyright heading gives that preamble
    # its own chapter file, so the block can sit at the bottom like print.
    if book.front_matter:
        first_fm = book.front_matter[0].read_text(encoding="utf-8")
        if '<section class="copyright">' in first_fm:
            parts.append("# Copyright {.unnumbered .unlisted}\n")

    for fm_path in book.front_matter:
        raw_fm = _rewrite_svg_links(fm_path.read_text(encoding="utf-8").strip(), converted_svgs)
        parts.append(_mark_unnumbered_h1(raw_fm) + "\n")

    for chap_path in book.chapters:
        raw_chap = _rewrite_svg_links(chap_path.read_text(encoding="utf-8").strip(), converted_svgs)
        parts.append(raw_chap + "\n")

    for idx, app_path in enumerate(book.appendices, start=1):
        raw_app = _rewrite_svg_links(app_path.read_text(encoding="utf-8").strip(), converted_svgs)
        formatted_app = re.sub(
            r"^#\s+(.+?)(?:\s*\{.*?\})?$",
            rf"# Appendix {idx}: \1 {{.unnumbered}}",
            raw_app,
            count=1,
            flags=re.MULTILINE,
        )
        formatted_app = _mark_unlisted_subheadings(formatted_app)
        parts.append(formatted_app + "\n")

    if book.index_file and book.index_file.exists():
        raw_idx = _rewrite_svg_links(book.index_file.read_text(encoding="utf-8").strip(), converted_svgs)
        raw_idx = _mark_unnumbered_h1(raw_idx)
        raw_idx = _mark_unlisted_subheadings(raw_idx)
        parts.append(raw_idx + "\n")

    assembled_path.write_text("\n\n".join(parts), encoding="utf-8")
    return assembled_path


def strip_deprecated_roles(epub_path: Path) -> None:
    """Remove deprecated role="doc-biblioentry" attributes for clean EPUB 3.4 validation."""
    with tempfile.TemporaryDirectory() as tmp:
        cleaned_epub = Path(tmp) / epub_path.name
        with zipfile.ZipFile(epub_path, "r") as zin, zipfile.ZipFile(cleaned_epub, "w") as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename.endswith(".xhtml"):
                    text = data.decode("utf-8").replace(' role="doc-biblioentry"', "")
                    data = text.encode("utf-8")
                compress = zipfile.ZIP_STORED if item.filename == "mimetype" else zipfile.ZIP_DEFLATED
                zout.writestr(item, data, compress_type=compress)
        shutil.move(str(cleaned_epub), str(epub_path))


def run_epubcheck(epub_path: Path) -> None:
    epubcheck_bin = shutil.which("epubcheck")
    if not epubcheck_bin:
        print("⚠ epubcheck not found on PATH; skipping EPUB3 validation.")
        return

    print(f"Running epubcheck on {epub_path.name}...")
    result = subprocess.run([epubcheck_bin, str(epub_path)], capture_output=True, text=True)
    if result.stdout:
        print(result.stdout.strip())
    if result.stderr:
        print(result.stderr.strip(), file=sys.stderr)
    if result.returncode != 0:
        sys.exit(result.returncode)
    print("✅ epubcheck passed with zero errors.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build KDP-compliant Kindle EPUB3 via Pandoc")
    parser.add_argument("--book-dir", default="demo", help="Path to the target book directory")
    parser.add_argument("--skip-validate", action="store_true", help="Skip running validation first")
    args = parser.parse_args()

    press_root = Path(__file__).resolve().parents[1]
    book = load_book(args.book_dir)

    if not args.skip_validate:
        run_validation(press_root, book.book_dir)

    css_file = (
        book.theme_dir / "kindle.css"
        if (book.theme_dir / "kindle.css").exists()
        else resolve_theme_asset(book, "epub.css")
    )
    csl_file = resolve_theme_asset(book, "harvard.csl")
    lua_filter = resolve_theme_asset(book, "chapter-refs.lua")
    icons_filter = resolve_theme_asset(book, "icons.lua")

    optimized_assets, converted_svgs = prepare_kindle_assets(book)
    assembled_md = assemble_kindle_markdown(book, converted_svgs)
    output_epub = book.out_dir / f"{book.slug}-kindle.epub"

    normalized_cover = book.out_dir / "kindle" / "cover-vertical.jpg"
    cover_path = normalized_cover if normalized_cover.exists() else book.covers["portrait"]

    resource_paths = ":".join([
        str(optimized_assets),
        str(book.book_dir),
        str(book.book_dir / "chapters"),
        str(book.out_dir),
    ])

    bib_appendix_num = len(book.appendices) + 1
    bib_title = f"Appendix {bib_appendix_num}: Bibliography"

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
        f"--css={css_file}",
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
            f"bibliography-title={bib_title}",
        ])

    if icons_filter.exists():
        pandoc_cmd.extend([f"--lua-filter={icons_filter}"])

    env = os.environ.copy()
    env["ORDINIX_BIB_TITLE"] = bib_title

    print(f"Building Kindle EPUB3 -> {output_epub}...")
    subprocess.run(pandoc_cmd, check=True, env=env)
    strip_deprecated_roles(output_epub)
    fix_copyright_order(output_epub)

    size_bytes = output_epub.stat().st_size
    print(f"Kindle build complete: {output_epub} ({size_bytes / (1024 * 1024):.2f} MB)")
    if size_bytes > GITHUB_MAX_BYTES:
        print(f"⚠ Warning: {output_epub.name} exceeds GitHub's 100 MB file limit.")

    run_epubcheck(output_epub)


if __name__ == "__main__":
    main()
