#!/usr/bin/env python3
import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from lib.book import BookProject, load_book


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


def assemble_markdown(book: BookProject, cover_path: Path | None) -> Path:
    build_tmp = book.out_dir / ".build"
    build_tmp.mkdir(parents=True, exist_ok=True)
    assembled_path = build_tmp / f"{book.slug}-print.md"

    parts: list[str] = []

    if cover_path and cover_path.exists():
        parts.append(
            "\n".join([
                "```{=latex}",
                f"\\insertfullcover{{{cover_path.as_posix()}}}",
                "```",
            ]) + "\n"
        )

    if book.front_matter:
        parts.append(
            "\n".join([
                "```{=latex}",
                r"\frontmatter",
                "```",
            ]) + "\n"
        )
        for fm_path in book.front_matter:
            parts.append(fm_path.read_text(encoding="utf-8").strip() + "\n")

    parts.append(
        "\n".join([
            "```{=latex}",
            r"\begingroup",
            r"\(\hypersetup{linkcolor=OrdinixNavy}\)",
            r"\tableofcontents",
            r"\endgroup",
            r"\clearpage",
            r"\mainmatter",
            "```",
        ]) + "\n"
    )

    for chap_path in book.chapters:
        parts.append(chap_path.read_text(encoding="utf-8").strip() + "\n")

    if book.appendices or book.index_file:
        parts.append(
            "\n".join([
                "```{=latex}",
                r"\backmatter",
                r"\(\addtocontents{toc}{\protect\setcounter{tocdepth}{0}}\)",
                "```",
            ]) + "\n"
        )

    for idx, app_path in enumerate(book.appendices, start=1):
        raw_app = app_path.read_text(encoding="utf-8").strip()
        formatted_app = re.sub(
            r"^#\s+(.+?)(?:\s*\{\.unnumbered\})?$",
            rf"# Appendix {idx}: \1 {{.unnumbered}}",
            raw_app,
            count=1,
            flags=re.MULTILINE,
        )
        parts.append(formatted_app + "\n")

    assembled_path.write_text("\n\n".join(parts), encoding="utf-8")
    return assembled_path


def _extract_balanced_braces(text: str, start_idx: int) -> tuple[str, int]:
    depth = 0
    for i in range(start_idx, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start_idx + 1 : i], i + 1
    raise ValueError("Unbalanced braces in LaTeX longtable specification")


def _parse_colspec(colspec: str) -> str:
    # Extract Pandoc's proportional column weights (\real{0.3333}) if present
    weights = re.findall(r"\\real\{([0-9.]+)\}", colspec)
    aligns = re.findall(r"\\(raggedright|raggedleft|centering)", colspec)
    align_map = {"raggedright": "l", "raggedleft": "r", "centering": "c"}

    if weights:
        cols = []
        for idx, w in enumerate(weights):
            a = align_map.get(aligns[idx], "l") if idx < len(aligns) else "l"
            cols.append(f"X[{w},{a}]")
        return "|" + "|".join(cols) + "|"

    # Simple l/c/r table without explicit widths
    clean = re.sub(r"@\{\}", "", colspec)
    letters = [ch for ch in clean if ch in ("l", "c", "r")]
    if letters:
        return "|" + "|".join(f"X[{ch}]" for ch in letters) + "|"
    return "|X[l]|"


def _strip_pandoc_minipages(cell_block: str) -> str:
    # Pandoc 3 wraps cells in \begin{minipage}[b]{\linewidth}\raggedright ... \end{minipage}
    cleaned = re.sub(
        r"\\begin\{minipage\}\[[a-z]+\]\{\\linewidth\}(?:\\raggedright|\\raggedleft|\\centering)?\s*",
        "",
        cell_block,
    )
    cleaned = re.sub(r"\s*\\end\{minipage\}", "", cleaned)
    return cleaned.strip()


def _clean_table_rows(raw_rows: str) -> str:
    cleaned = _strip_pandoc_minipages(raw_rows)
    cleaned = re.sub(r"\\(?:toprule|midrule|bottomrule|hline)(?:\\noalign\{\})?", "", cleaned)
    return cleaned.strip()


def _convert_single_longtable(lt_block: str) -> str:
    header_match = re.match(r"^\\begin\{longtable\}(?:\[\])?\{", lt_block)
    if not header_match:
        return lt_block

    colspec_raw, body_start = _extract_balanced_braces(lt_block, header_match.end() - 1)
    colspec = _parse_colspec(colspec_raw)
    inner = lt_block[body_start:]
    inner = re.sub(r"\\end\{longtable\}\s*$", "", inner)

    head_m = re.search(
        r"\\toprule(?:\\noalign\{\})?\s*(.*?)\\midrule(?:\\noalign\{\})?",
        inner,
        re.DOTALL,
    )
    body_m = re.search(r"\\endlastfoot\s*(.*)$", inner, re.DOTALL)
    if not body_m:
        body_m = re.search(r"\\endhead\s*(.*)$", inner, re.DOTALL)

    if not head_m or not body_m:
        return lt_block

    header_rows = _clean_table_rows(head_m.group(1))
    body_rows = _clean_table_rows(body_m.group(1))
    body_row_count = len([r for r in body_rows.splitlines() if r.strip()])

    style_block = "\n".join([
        "  width = \\linewidth,",
        f"  colspec = {{{colspec}}},",
        "  hline{1,3-Z} = {wd=0.5pt, fg=black},",
        "  hline{2} = {wd=0.8pt, fg=black},",
        "  vlines = {wd=0.5pt, fg=black},",
        "  row{1} = {font=\\bfseries, bg=OrdinixHeaderBg},",
        "  row{even[2]} = {bg=white},",
        "  row{odd[3]} = {bg=OrdinixRowAlt},",
        "  cells = {valign=m},",
    ])

    # Keep tables <= 25 rows together in tblr (avoids longtblr's rowhead double-border bug)
    if body_row_count <= 25:
        return "\n".join([
            "\\begin{center}",
            "\\begin{tblr}{",
            style_block,
            "}",
            header_rows,
            body_rows,
            "\\end{tblr}",
            "\\end{center}",
        ])

    return "\n".join([
        "\\begin{longtblr}[",
        "  entry = none,",
        "  label = none",
        "]{",
        style_block,
        "}",
        header_rows,
        body_rows,
        "\\end{longtblr}",
    ])


def style_latex_tables(tex_path: Path) -> None:
    tex = tex_path.read_text(encoding="utf-8")
    styled, count = re.subn(
        r"\\begin\{longtable\}.*?\\end\{longtable\}",
        lambda m: _convert_single_longtable(m.group(0)),
        tex,
        flags=re.DOTALL,
    )
    print(f"Styled {count} tables with tabularray.")
    tex_path.write_text(styled, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build print-ready PDF via Pandoc and XeLaTeX")
    parser.add_argument("--book-dir", default="demo", help="Path to the target book directory")
    parser.add_argument("--skip-validate", action="store_true", help="Skip running validate.py first")
    args = parser.parse_args()

    press_root = Path(__file__).resolve().parents[1]
    book = load_book(args.book_dir)

    if not args.skip_validate:
        run_validation(press_root, book.book_dir)

    print_tex = resolve_theme_asset(book, "print.tex")
    selected_theme_dir = print_tex.parent
    csl_file = resolve_theme_asset(book, "harvard.csl")
    lua_filter = resolve_theme_asset(book, "chapter-refs.lua")
    icons_filter = resolve_theme_asset(book, "icons.lua")
    copyright_filter = resolve_theme_asset(book, "copyright.lua")

    normalized_cover = book.out_dir / "ebook" / "cover-vertical.jpg"
    cover_path = normalized_cover if normalized_cover.exists() else book.covers["portrait"]

    assembled_md = assemble_markdown(book, cover_path)
    build_tmp = book.out_dir / ".build"
    generated_tex = build_tmp / f"{book.slug}-print.tex"
    output_pdf = book.out_dir / f"{book.slug}.pdf"

    resource_paths = ":".join([
        str(selected_theme_dir),
        str(book.book_dir),
        str(book.book_dir / "chapters"),
        str(book.book_dir / "assets"),
        str(book.out_dir),
    ])

    pandoc_cmd = [
        "pandoc",
        str(assembled_md),
        "-o",
        str(generated_tex),
        "--standalone",
        "--from=" + "markdown" + "+tex_math_dollars" + "+raw_tex" + "+lists_without_preceding_blankline",
        "--to=latex",
        "--number-sections",
        f"--resource-path={resource_paths}",
        "-H",
        str(print_tex),
        "-V",
        "documentclass=book",
        "-V",
        f"classoption={book.meta.get('classoption', 'openany')}",
        "-V",
        f"papersize={book.meta.get('papersize', 'a4')}",
        "-V",
        f"geometry:margin={book.meta.get('margin', '22mm')}",
        "-V",
        f"lang={book.meta.get('language', 'en-GB')}",
        "-V",
        f"title={book.meta.get('title', book.slug)}",
        "-V",
        f"author={book.meta.get('author', '')}",
    ]

    if book.meta.get("subtitle"):
        pandoc_cmd.extend(["-V", f"subtitle={book.meta['subtitle']}"])

    if book.bib_file and csl_file.exists() and lua_filter.exists():
        pandoc_cmd.extend([
            f"--bibliography={book.bib_file}",
            f"--csl={csl_file}",
            f"--lua-filter={lua_filter}",
        ])

    if icons_filter.exists():
        pandoc_cmd.extend([f"--lua-filter={icons_filter}"])

    if copyright_filter.exists():
        pandoc_cmd.extend([f"--lua-filter={copyright_filter}"])

    print(f"Generating LaTeX -> {generated_tex}...")
    pandoc_env = os.environ.copy()
    bib_appendix_num = len(book.appendices) + 1
    pandoc_env["ORDINIX_BIB_TITLE"] = f"Appendix {bib_appendix_num}: Bibliography"
    subprocess.run(pandoc_cmd, env=pandoc_env, check=True)
    style_latex_tables(generated_tex)

    tex_env = os.environ.copy()
    tex_env["TEXINPUTS"] = f"{resource_paths}:{tex_env.get('TEXINPUTS', '')}"
    tex_cwd = book.book_dir / "chapters" if (book.book_dir / "chapters").exists() else book.book_dir

    xelatex_cmd = [
        "xelatex",
        "-interaction=nonstopmode",
        "-halt-on-error",
        f"-output-directory={build_tmp}",
        str(generated_tex),
    ]

    print(f"Compiling PDF -> {output_pdf}...")
    for pass_num in (1, 2):
        res = subprocess.run(
            xelatex_cmd,
            cwd=tex_cwd,
            env=tex_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        if res.returncode != 0:
            err_lines = [line for line in res.stdout.splitlines() if line.startswith("!") or "Error" in line]
            print("\n".join(err_lines[-15:]) or res.stdout[-1500:])
            sys.exit(res.returncode)

    shutil.copy2(build_tmp / f"{book.slug}-print.pdf", output_pdf)
    print(f"PDF build complete: {output_pdf}")


if __name__ == "__main__":
    main()
