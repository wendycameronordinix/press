#!/usr/bin/env python3
"""Post-process Pandoc EPUBs: copyright page order and TOC entry.

Pandoc inserts the generated TOC (nav) immediately after the title
page, before any body content. That puts TOC before copyright.
Conventional order is cover, title, copyright, TOC, preface.

Pandoc also lists the injected Copyright heading in the TOC despite
{.unlisted}, because it is a chapter-level H1.

This rewrites the EPUB zip:
- EPUB/content.opf: move nav itemref after ch001 (copyright)
- EPUB/nav.xhtml: remove the Copyright TOC entry
- EPUB/toc.ncx: remove the Copyright navPoint

No-ops if ch001 is not the copyright page.
"""

import re
import shutil
import tempfile
import zipfile
from pathlib import Path


def fix_copyright_order(epub_path: Path) -> None:
    with zipfile.ZipFile(epub_path, "r") as zin:
        try:
            ch001 = zin.read("EPUB/text/ch001.xhtml").decode("utf-8")
        except KeyError:
            return

    if 'id="copyright"' not in ch001:
        return

    with tempfile.TemporaryDirectory() as tmp:
        cleaned_epub = Path(tmp) / epub_path.name
        with zipfile.ZipFile(epub_path, "r") as zin, zipfile.ZipFile(cleaned_epub, "w") as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "EPUB/content.opf":
                    data = _reorder_spine(data.decode("utf-8")).encode("utf-8")
                elif item.filename == "EPUB/nav.xhtml":
                    data = _strip_copyright_from_nav(data.decode("utf-8")).encode("utf-8")
                elif item.filename == "EPUB/toc.ncx":
                    data = _strip_copyright_from_ncx(data.decode("utf-8")).encode("utf-8")
                compress = zipfile.ZIP_STORED if item.filename == "mimetype" else zipfile.ZIP_DEFLATED
                zout.writestr(item, data, compress_type=compress)
        shutil.move(str(cleaned_epub), str(epub_path))


def _reorder_spine(opf_text: str) -> str:
    nav_match = re.search(r'[ \t]*<itemref idref="nav"[^>]*/>\n?', opf_text)
    if not nav_match:
        return opf_text

    nav_line = nav_match.group(0)
    without_nav = opf_text[:nav_match.start()] + opf_text[nav_match.end():]

    ch001_match = re.search(r'[ \t]*<itemref idref="ch001_xhtml"[^>]*/>\n?', without_nav)
    if not ch001_match:
        return opf_text

    insert_at = ch001_match.end()
    return without_nav[:insert_at] + nav_line + without_nav[insert_at:]


def _strip_copyright_from_nav(nav_text: str) -> str:
    # <li id="toc-li-1"><a href="text/ch001.xhtml#copyright">Copyright</a></li>
    return re.sub(
        r'<li[^>]*><a href="text/ch001\.xhtml#copyright">.*?</a></li>',
        "",
        nav_text,
        count=1,
    )


def _strip_copyright_from_ncx(ncx_text: str) -> str:
    # Remove the whole navPoint containing the copyright content src.
    # Copyright is a top-level entry with no nested navPoints.
    pattern = (
        r'<navPoint[^>]*>'
        r'(?:(?!</navPoint>).)*?'
        r'<content src="text/ch001\.xhtml#copyright"\s*/>'
        r'(?:(?!</navPoint>).)*?</navPoint>'
    )
    return re.sub(
        pattern,
        "",
        ncx_text,
        count=1,
        flags=re.DOTALL,
    )
