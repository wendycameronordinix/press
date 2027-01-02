#!/usr/bin/env python3
import argparse
import html
import re
from pathlib import Path

BLOCK_IMG_RE = re.compile(
    r"(?:<(?:p|div)\b[^>]*>\s*)?(?:<a\b[^>]*>\s*)?<img\b([^>]*?)/?>\s*(?:</a>\s*)?(?:</(?:p|div)>)?",
    re.IGNORECASE | re.DOTALL,
)


def extract_attr(attrs: str, name: str) -> str | None:
    m = re.search(rf'\b{name}\s*=\s*(["\'])(.*?)\1', attrs, re.IGNORECASE | re.DOTALL)
    return html.unescape(m.group(2)).strip() if m else None


def convert_tag(match: re.Match) -> str:
    attrs = match.group(1)
    src = extract_attr(attrs, "src")
    if not src:
        return match.group(0)
    alt = extract_attr(attrs, "alt") or ""
    return f"\n\n![{alt}]({src})\n\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert HTML <img> tags in Markdown to native ![alt](src)")
    parser.add_argument("--book-dir", default="demo", help="Path to the target book directory")
    parser.add_argument("--dry-run", action="store_true", help="Preview conversions without modifying files")
    args = parser.parse_args()

    book_dir = Path(args.book_dir).resolve()
    chapters_dir = book_dir / "chapters"
    md_files = sorted(chapters_dir.glob("*.md")) if chapters_dir.exists() else sorted(book_dir.glob("*.md"))

    if not md_files:
        raise FileNotFoundError(f"No Markdown files found in {book_dir}")

    total_converted = 0

    for md_file in md_files:
        original = md_file.read_text(encoding="utf-8")
        updated, count = BLOCK_IMG_RE.subn(convert_tag, original)
        # Collapse any triple+ blank lines created around replaced blocks
        updated = re.sub(r"\n{3,}", "\n\n", updated)

        total_converted += count
        if count > 0 and not args.dry_run:
            md_file.write_text(updated, encoding="utf-8")

        prefix = "[DRY-RUN] " if args.dry_run else ""
        print(f"{prefix}{md_file.name}: {count} HTML images converted")

    print(f"\nSummary: {total_converted} HTML image tags converted to Markdown.")


if __name__ == "__main__":
    main()
