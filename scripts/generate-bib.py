import argparse
import json
import re
import unicodedata
from pathlib import Path

BULLET_RE = re.compile(r"^[\*\-]\s+(?P<author>.+?)\s*\((?P<year>\d{4}[a-z]?|n\.d\.)\)\s*(?P<rest>.+)$")
PLAIN_RE = re.compile(r"^(?P<author>.+?)\s*\((?P<year>\d{4}[a-z]?|n\.d\.)\)\s*(?P<rest>.+)$")
BOOK_RE = re.compile(r"^\*(?P<title>.+?)\*(?:,\s*(?P<pub>.+?))?\.?$")
QUOTED_RE = re.compile(r"^[‘'“\"](?P<title>.+?)[’'”\"](?:,\s*(?P<venue>.+?))?\.?$")
EXISTING_KEY_RE = re.compile(r"^@\w+\{([^,]+),", re.MULTILINE)


def slugify(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", ascii_text.lower())


def escape_bibtex(text: str) -> str:
    return (
        text.replace("&", r"\&")
        .replace("‑", "-")
        .replace("—", "---")
        .replace("–", "--")
        .strip()
    )


def strip_md(text: str) -> str:
    return re.sub(r"\*(.+?)\*", r"\1", text).strip()


def is_human_author(raw_author: str) -> bool:
    return bool(re.search(r",\s*[A-Z]\.", raw_author))


def format_bibtex_author(raw_author: str) -> str:
    author = raw_author.replace("‑", "-").strip()
    if is_human_author(author):
        author = re.sub(r"(?<=\.),\s+", " and ", author)
        author = re.sub(r"\s+et al\.?$", " and others", author)
        author = re.sub(r"\s+and\s+", " and ", author)
        author = author.replace(" & ", " and ")
        return author
    if " & " in author or " and " in author:
        parts = re.split(r"\s+(?:&|and)\s+", author)
        return " and ".join(f"{{{{{p.strip()}}}}}" for p in parts)
    return f"{{{{{author}}}}}"


def build_citation_labels(raw_author: str, year: str) -> list[str]:
    clean = raw_author.replace("‑", "-").strip()
    labels = {f"{clean}, {year}"}

    if is_human_author(clean):
        normalized = re.sub(r"(?<=\.),\s+", " | ", clean)
        normalized = re.sub(r"\s+(?:&|and)\s+", " | ", normalized)
        people = [p.strip() for p in normalized.split(" | ") if p.strip()]
        surnames = [p.split(",")[0].strip() for p in people]

        if len(surnames) == 1:
            labels.add(f"{surnames[0]}, {year}")
        elif len(surnames) == 2:
            labels.add(f"{surnames[0]} & {surnames[1]}, {year}")
            labels.add(f"{surnames[0]} and {surnames[1]}, {year}")
        elif len(surnames) >= 3:
            labels.add(f"{surnames[0]} et al., {year}")
            labels.add(f"{people[0]} et al., {year}")

    return list(labels)


def make_key(raw_author: str, year: str, seen: set[str]) -> str:
    first_chunk = re.split(r",|\s+&\s+|\s+and\s+", raw_author)[0]
    first_chunk = first_chunk.replace("et al.", "").strip()
    year_slug = "_nd" if year == "n.d." else slugify(year)
    base_key = f"{slugify(first_chunk)}{year_slug}"
    key = base_key
    counter = 2
    while key in seen:
        key = f"{base_key}_{counter}"
        counter += 1
    seen.add(key)
    return key


def resolve_input_file(raw_bib_arg: str, book_dir: Path) -> Path:
    for candidate in (Path(raw_bib_arg), book_dir / raw_bib_arg):
        if candidate.exists():
            return candidate.resolve()
    raise FileNotFoundError(f"Could not find raw bibliography at '{raw_bib_arg}'.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert Markdown Harvard bibliography to .bib")
    parser.add_argument("--book-dir", default="demo", help="Path to the target book directory")
    parser.add_argument("--raw-bib", required=True, help="Path to the Markdown bibliography file")
    parser.add_argument(
        "--append",
        action="store_true",
        help="Append to existing references.bib and citation_map.json",
    )
    args = parser.parse_args()

    book_dir = Path(args.book_dir).resolve()
    input_file = resolve_input_file(args.raw_bib, book_dir)
    target_dir = book_dir / "chapters" if (book_dir / "chapters" / "references.bib").exists() or (
                book_dir / "chapters").exists() else book_dir
    bib_output = target_dir / "references.bib"
    map_output = target_dir / "citation_map.json"

    seen_keys: set[str] = set()
    existing_bib = ""
    citation_map: dict[str, str] = {}

    if args.append:
        if bib_output.exists():
            existing_bib = bib_output.read_text(encoding="utf-8").strip()
            seen_keys.update(EXISTING_KEY_RE.findall(existing_bib))
        if map_output.exists():
            citation_map = json.loads(map_output.read_text(encoding="utf-8"))

    bib_blocks: list[str] = []

    for line_no, raw_line in enumerate(input_file.read_text(encoding="utf-8").splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        match = BULLET_RE.match(line) or PLAIN_RE.match(line)
        if not match:
            print(f"[SKIPPED line {line_no}] {line}")
            continue

        raw_author = match.group("author").strip()
        year = match.group("year").strip()
        rest = match.group("rest").strip()

        key = make_key(raw_author, year, seen_keys)
        bib_author = format_bibtex_author(raw_author)

        book_m = BOOK_RE.match(rest)
        quoted_m = QUOTED_RE.match(rest)

        if book_m:
            title = escape_bibtex(book_m.group("title"))
            pub_raw = strip_md(book_m.group("pub") or "")
            if ": " in pub_raw:
                address, publisher = pub_raw.split(": ", 1)
                bib_blocks.append(
                    f"@book{{{key},\n"
                    f"  author    = {{{bib_author}}},\n"
                    f"  title     = {{{title}}},\n"
                    f"  year      = {{{year}}},\n"
                    f"  address   = {{{escape_bibtex(address)}}},\n"
                    f"  publisher = {{{escape_bibtex(publisher)}}}\n"
                    f"}}"
                )
            elif pub_raw:
                bib_blocks.append(
                    f"@book{{{key},\n"
                    f"  author    = {{{bib_author}}},\n"
                    f"  title     = {{{title}}},\n"
                    f"  year      = {{{year}}},\n"
                    f"  publisher = {{{escape_bibtex(pub_raw)}}}\n"
                    f"}}"
                )
            else:
                bib_blocks.append(
                    f"@book{{{key},\n"
                    f"  author = {{{bib_author}}},\n"
                    f"  title  = {{{title}}},\n"
                    f"  year   = {{{year}}}\n"
                    f"}}"
                )
        elif quoted_m:
            title = escape_bibtex(quoted_m.group("title"))
            venue = escape_bibtex(strip_md(quoted_m.group("venue") or ""))
            if venue:
                bib_blocks.append(
                    f"@misc{{{key},\n"
                    f"  author       = {{{bib_author}}},\n"
                    f"  title        = {{{title}}},\n"
                    f"  year         = {{{year}}},\n"
                    f"  howpublished = {{{venue}}}\n"
                    f"}}"
                )
            else:
                bib_blocks.append(
                    f"@misc{{{key},\n"
                    f"  author = {{{bib_author}}},\n"
                    f"  title  = {{{title}}},\n"
                    f"  year   = {{{year}}}\n"
                    f"}}"
                )
        else:
            bib_blocks.append(
                f"@misc{{{key},\n"
                f"  author = {{{bib_author}}},\n"
                f"  title  = {{{escape_bibtex(strip_md(rest.rstrip('.')))}}},\n"
                f"  year   = {{{year}}}\n"
                f"}}"
            )

        for label in build_citation_labels(raw_author, year):
            citation_map[label] = key

    book_dir.mkdir(parents=True, exist_ok=True)
    combined_bib = (
        f"{existing_bib}\n\n" + "\n\n".join(bib_blocks)
        if existing_bib
        else "\n\n".join(bib_blocks)
    )
    bib_output.write_text(combined_bib.strip() + "\n", encoding="utf-8")
    map_output.write_text(json.dumps(citation_map, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"Appended {len(bib_blocks)} entries -> {bib_output} "
        f"(total keys: {len(seen_keys)})"
    )


if __name__ == "__main__":
    main()
