import argparse
import re
import subprocess
import sys
from pathlib import Path

from lib.book import BookProject, load_book

IMG_RE = re.compile(r"!\[(.*?)\]\((.*?)\)")
# Negative lookbehind prevents matching email domains like user@ordinix.co.uk
CITE_KEY_RE = re.compile(r"(?<![\w.])@([a-zA-Z0-9_:-]+)")
BIB_ENTRY_RE = re.compile(r"^@\w+\{([^,]+),", re.MULTILINE)
AUDIO_CUE_RE = re.compile(r"<!--\s*audio:")


def run_cover_validation(covers_script: Path, book: BookProject) -> bool:
    if not covers_script.exists():
        print(f"[WARN]  Cover validator not found at {covers_script}; skipping cover check.")
        return True

    cmd = [
        sys.executable,
        str(covers_script),
        "--vertical",
        str(book.covers["portrait"]),
        "--square",
        str(book.covers["square"]),
        "--out-dir",
        str(book.out_dir),
    ]

    print(f"Running cover validation ({covers_script.name})...")
    result = subprocess.run(cmd, cwd=book.book_dir)
    return result.returncode == 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Validate covers, manifest, assets, citations, and audio cues"
    )
    parser.add_argument("--book-dir", default="demo", help="Path to the target book directory")
    args = parser.parse_args()

    book = load_book(args.book_dir)
    press_root = Path(__file__).resolve().parents[1]
    covers_script = press_root / "scripts" / "validate-covers.py"

    errors = 0
    warnings = 0

    # 1. Verify cover files exist and pass validate-covers.py
    for variant in ("portrait", "square"):
        cov_path = book.covers[variant]
        if not cov_path.exists():
            print(
                f"[ERROR] Missing required {variant} cover: "
                f"{cov_path.relative_to(book.book_dir)}"
            )
            errors += 1

    if not book.covers["landscape"].exists():
        print(
            "[WARN]  Optional landscape cover not found: "
            f"{book.covers['landscape'].relative_to(book.book_dir)}"
        )
        warnings += 1

    if book.covers["portrait"].exists() and book.covers["square"].exists():
        if not run_cover_validation(covers_script, book):
            print("[ERROR] Cover validation failed.")
            errors += 1

    # 2. Load valid BibTeX keys
    valid_bib_keys: set[str] = set()
    if book.bib_file:
        valid_bib_keys = set(BIB_ENTRY_RE.findall(book.bib_file.read_text(encoding="utf-8")))
    else:
        print("[WARN]  No references.bib found; skipping citation key verification.")
        warnings += 1

    all_files = book.front_matter + book.chapters + book.appendices
    if book.index_file:
        all_files.append(book.index_file)

    for md_path in all_files:
        if not md_path.exists():
            print(f"[ERROR] Missing Markdown file listed in book.yml: {md_path}")
            errors += 1
            continue

        rel_name = md_path.relative_to(book.book_dir)
        text = md_path.read_text(encoding="utf-8")

        # 3. Verify chapter images in assets/ & alt text
        images = IMG_RE.findall(text)
        for alt, raw_target in images:
            img_rel = raw_target.split()[0]
            candidates = [book.book_dir / img_rel, book.book_dir / "assets" / img_rel]
            if not any(c.exists() for c in candidates):
                print(f"[ERROR] {rel_name}: Missing image '{img_rel}'")
                errors += 1
            if not alt.strip():
                print(f"[WARN]  {rel_name}: Empty alt text for '{img_rel}'")
                warnings += 1

        # 4. Verify @citation keys against references.bib
        if valid_bib_keys:
            for key in CITE_KEY_RE.findall(text):
                if key not in valid_bib_keys:
                    print(f"[ERROR] {rel_name}: Citation '@{key}' not found in {book.bib_file.name}")
                    errors += 1

        # 5. Check audio cues for chapters with diagrams
        if md_path in book.chapters and images:
            cues = len(AUDIO_CUE_RE.findall(text))
            if cues < len(images):
                print(f"[WARN]  {rel_name}: {len(images)} images but only {cues} <!-- audio: --> cues")
                warnings += 1

    print(f"\nValidation complete for '{book.slug}': {errors} errors, {warnings} warnings.")
    if errors > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
