from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class BookProject:
    slug: str
    book_dir: Path
    out_dir: Path
    themes_dir: Path
    theme_dir: Path
    meta: dict[str, str]
    front_matter: list[Path]
    chapters: list[Path]
    appendices: list[Path] = field(default_factory=list)
    index_file: Path | None = None
    bib_file: Path | None = None
    covers: dict[str, Path] = field(default_factory=dict)


def _parse_book_yml(yml_path: Path) -> tuple[dict[str, str], dict[str, list[str]]]:
    meta: dict[str, str] = {}
    lists: dict[str, list[str]] = {"front_matter": [], "chapters": [], "appendices": []}
    current_list: str | None = None

    for raw_line in yml_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("- ") and current_list:
            item = line[2:].strip().strip('"').strip("'")
            if item:
                lists[current_list].append(item)
            continue

        if ":" in line:
            key, val = line.split(":", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if val in ("", "[]"):
                current_list = key if val == "" else None
                lists.setdefault(key, [])
            else:
                current_list = None
                meta[key] = val

    return meta, lists


def load_book(book_dir_arg: str) -> BookProject:
    press_root = Path(__file__).resolve().parents[2]
    themes_dir = press_root / "themes"
    book_dir = Path(book_dir_arg).resolve()

    yml_path = next(
        (p for p in (book_dir / "book.yml", book_dir / "book.yaml") if p.exists()),
        None,
    )
    if not yml_path:
        raise FileNotFoundError(f"Missing manifest: expected book.yml in {book_dir}")

    meta, lists = _parse_book_yml(yml_path)
    slug = meta.get("slug", book_dir.name)
    prefix = meta.get("cover_prefix", slug)
    theme_name = meta.get("theme", "ordinix-press")
    theme_dir = themes_dir / theme_name

    if book_dir == (press_root / "demo").resolve():
        out_dir = press_root / "dist" / slug
    else:
        out_dir = book_dir / "dist"
    out_dir.mkdir(parents=True, exist_ok=True)

    front_matter = [book_dir / rel for rel in lists.get("front_matter", [])]
    chapters = [book_dir / rel for rel in lists.get("chapters", [])]
    appendices = [book_dir / rel for rel in lists.get("appendices", [])]

    index_rel = meta.get("index")
    index_file = (book_dir / index_rel) if index_rel else None

    bib_name = meta.get("bibliography", "references.bib")
    bib_candidates = [book_dir / bib_name, book_dir / "chapters" / bib_name]
    bib_file = next((p for p in bib_candidates if p.exists()), None)

    assets_dir = book_dir / "assets"
    covers = {
        "portrait": assets_dir / f"{prefix}-1600-2560.jpg",
        "square": assets_dir / f"{prefix}-3000-3000.jpg",
        "landscape": assets_dir / f"{prefix}-1920-1080.jpg",
    }

    return BookProject(
        slug=slug,
        book_dir=book_dir,
        out_dir=out_dir,
        themes_dir=themes_dir,
        theme_dir=theme_dir,
        meta=meta,
        front_matter=front_matter,
        chapters=chapters,
        appendices=appendices,
        index_file=index_file,
        bib_file=bib_file,
        covers=covers,
    )
