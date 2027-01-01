import argparse
import json
import re
from pathlib import Path

PAREN_RE = re.compile(r"\(([^()]+?\b(?:\d{4}[a-z]?|n\.d\.)[^()]*)\)")
LOCATOR_RE = re.compile(r"^(?P<base>.+?)(?:,\s*(?P<locator>(?:pp?|ch|sec|fig)\.\s*.+))?$")

ORG_ALIASES = {
    "gartner": ["gartner inc.", "gartner, inc."],
    "forrester": ["forrester research", "forrester research inc."],
    "mckinsey": ["mckinsey & company"],
    "panorama": ["panorama consulting group"],
    "cncf": ["cloud native computing foundation"],
    "o'reilly": ["o'reilly media"],
    "nist": ["national institute of standards and technology"],
    "rfc": ["ietf rfc"],
    "iso": ["iso/iec"],
}


def normalize(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text)
    return (
        cleaned.replace("‑", "-")
        .replace("–", "-")
        .replace("—", "-")
        .replace("’", "'")
        .replace("‘", "'")
        .replace(" and ", " & ")
        .strip()
    )


def expand_aliases(raw_map: dict[str, str]) -> dict[str, str]:
    expanded: dict[str, str] = {}
    for k, v in raw_map.items():
        norm_k = normalize(k)
        expanded[k.strip()] = v
        expanded[norm_k] = v

        if ", " in norm_k:
            author_part, year_part = norm_k.rsplit(", ", 1)
            lower_author = author_part.lower()

            for short_name, long_names in ORG_ALIASES.items():
                if lower_author == short_name:
                    for alias in long_names:
                        expanded[normalize(f"{alias.title()}, {year_part}")] = v
                        expanded[f"{alias}, {year_part}"] = v
                elif lower_author in long_names:
                    expanded[f"{short_name}, {year_part}"] = v

            if lower_author.startswith("ietf rfc "):
                expanded[f"{lower_author.replace('ietf ', '', 1)}, {year_part}"] = v
            elif lower_author.startswith("rfc "):
                expanded[f"ietf {lower_author}, {year_part}"] = v

    return expanded


def lookup_key(base: str, expanded_map: dict[str, str]) -> str | None:
    norm = normalize(base)
    return (
        expanded_map.get(base)
        or expanded_map.get(norm)
        or expanded_map.get(norm.lower())
    )


def clean_line_spacing(line: str) -> str:
    # Preserve leading indentation while collapsing double spaces and space-before-punctuation
    indent_match = re.match(r"^(\s*)", line)
    indent = indent_match.group(1) if indent_match else ""
    body = line[len(indent):]
    body = re.sub(r"\s+([.,;:!?])", r"\1", body)
    body = re.sub(r" {2,}", " ", body)
    return indent + body


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrate valid citations to [@key] and drop unmapped ones")
    parser.add_argument("--book-dir", default="demo", help="Path to the book directory")
    parser.add_argument("--map", dest="map_path", default=None, help="Path to citation_map.json")
    parser.add_argument(
        "--drop-missing",
        action="store_true",
        help="Remove unmapped citations from body text",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files")
    args = parser.parse_args()

    book_dir = Path(args.book_dir).resolve()
    map_candidates = [Path(args.map_path)] if args.map_path else [
        book_dir / "citation_map.json",
        book_dir / "chapters" / "citation_map.json",
    ]
    map_file = next((p for p in map_candidates if p.exists()), None)
    if not map_file:
        raise FileNotFoundError(
            f"Could not find citation_map.json in {book_dir}"
        )

    raw_map = json.loads(map_file.read_text(encoding="utf-8"))
    citation_map = expand_aliases(raw_map)

    chapters_dir = book_dir / "chapters"
    md_files = sorted(chapters_dir.glob("*.md")) if chapters_dir.exists() else sorted(book_dir.glob("*.md"))

    if not md_files:
        raise FileNotFoundError(f"No Markdown files found in {book_dir} (did you mean ../{args.book_dir}?)")

    total_converted = 0
    total_dropped = 0

    for md_file in md_files:
        if md_file.name.startswith("00-"):
            continue

        lines = md_file.read_text(encoding="utf-8").splitlines(keepends=True)
        new_lines = []
        file_conversions = 0
        file_drops = 0

        for line_no, line in enumerate(lines, 1):
            def replace_citation(match: re.Match) -> str:
                nonlocal file_conversions, file_drops
                raw_inner = match.group(1)
                parts = [p.strip() for p in re.split(r"\s*[\|;]\s*", raw_inner) if p.strip()]
                converted_parts = []
                dropped_in_group = 0

                for part in parts:
                    loc_m = LOCATOR_RE.match(part)
                    base = loc_m.group("base").strip() if loc_m else part
                    locator = loc_m.group("locator") if loc_m else None

                    key = lookup_key(base, citation_map)
                    if key:
                        converted_parts.append(f"@{key}, {locator}" if locator else f"@{key}")
                    elif args.drop_missing:
                        dropped_in_group += 1
                        print(f"[DROPPED] {md_file.name}:{line_no} -> '{part}'")
                    else:
                        return match.group(0)

                file_drops += dropped_in_group
                if converted_parts:
                    file_conversions += 1
                    return f"[{'; '.join(converted_parts)}]"
                return ""

            updated_line = PAREN_RE.sub(replace_citation, line)
            if updated_line != line:
                updated_line = clean_line_spacing(updated_line)
            new_lines.append(updated_line)

        total_converted += file_conversions
        total_dropped += file_drops
        if (file_conversions > 0 or file_drops > 0) and not args.dry_run:
            md_file.write_text("".join(new_lines), encoding="utf-8")

        prefix = "[DRY-RUN] " if args.dry_run else ""
        print(
            f"{prefix}{md_file.name}: {file_conversions} groups converted, "
            f"{file_drops} unmapped dropped"
        )

    print(
        f"\nSummary: {total_converted} citation groups converted, "
        f"{total_dropped} unmapped citations dropped."
    )


if __name__ == "__main__":
    main()
