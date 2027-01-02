#!/usr/bin/env python3
"""
Ordinix Press — Cover Validation & Store Export Script
Enforces Amazon KDP, EPUB 3, and Audible/ACX image specifications.
"""

import argparse
import io
import sys
from pathlib import Path
from PIL import Image, ImageOps


# Store specifications
SPECS = {
    "vertical": {
        "width": 1600,
        "height": 2560,
        "ratio": 1600 / 2560,  # 0.625 (1 : 1.6)
        "max_bytes": 5 * 1024 * 1024,  # 5 MB limit for broad EPUB compatibility
        "outputs": ["kindle/cover-vertical.jpg", "ebook/cover-vertical.jpg"],
    },
    "square": {
        "width": 3000,
        "height": 3000,
        "ratio": 1.0,  # 1 : 1
        "max_bytes": 5 * 1024 * 1024,  # 5 MB limit for ACX / Spotify / Apple
        "outputs": ["audiobook/cover-square.jpg"],
    },
}

ORDINIX_NAVY_BG = (6, 20, 46)  # #06142E fallback if flattening transparency
ASPECT_TOLERANCE = 0.025


def strip_alpha_and_convert_rgb(img: Image.Image) -> Image.Image:
    """Flattens any transparency onto Ordinix Navy and converts to 24-bit RGB."""
    img = ImageOps.exif_transpose(img)

    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, ORDINIX_NAVY_BG)
        background.paste(rgba, mask=rgba.split()[3])
        return background

    if img.mode != "RGB":
        return img.convert("RGB")

    return img


def encode_under_size_limit(img: Image.Image, max_bytes: int) -> bytes:
    """Encodes a 300 DPI baseline RGB JPEG, stepping down quality if over max_bytes."""
    for quality in (95, 92, 88, 84, 80):
        buf = io.BytesIO()
        img.save(
            buf,
            format="JPEG",
            quality=quality,
            optimize=True,
            progressive=False,  # Baseline JPEG is safest for KDP and ACX ingestion
            dpi=(300, 300),
            subsampling=0 if quality >= 92 else 1,
        )
        data = buf.getvalue()
        if len(data) <= max_bytes:
            return data

    raise RuntimeError(
        f"Unable to compress cover below {max_bytes / (1024 * 1024):.1f} MB."
    )


def process_cover(src_path: Path, spec_name: str, out_dir: Path) -> None:
    if not src_path.is_file():
        raise FileNotFoundError(f"Missing required {spec_name} cover: {src_path}")

    spec = SPECS[spec_name]
    target_w, target_h = spec["width"], spec["height"]

    with Image.open(src_path) as raw_img:
        orig_w, orig_h = raw_img.size
        actual_ratio = orig_w / orig_h

        # 1. Enforce aspect ratio so rectangular covers aren't accidentally squashed into squares
        if abs(actual_ratio - spec["ratio"]) > ASPECT_TOLERANCE:
            raise ValueError(
                f"[{spec_name}] Invalid aspect ratio {orig_w}x{orig_h} ({actual_ratio:.3f}). "
                f"Expected ~{spec['ratio']:.3f} ({target_w}x{target_h})."
            )

        # 2. Warn if source resolution is smaller than target store dimensions
        if orig_w < target_w or orig_h < target_h:
            print(
                f"::warning::[{spec_name}] Source image ({orig_w}x{orig_h}) is smaller than "
                f"recommended {target_w}x{target_h}. Upscaling with Lanczos—replace with a "
                f"native high-res master before commercial release."
            )

        # 3. Strip alpha / CMYK -> clean 24-bit RGB
        rgb_img = strip_alpha_and_convert_rgb(raw_img)

        # 4. Resize to exact store target dimensions
        if rgb_img.size != (target_w, target_h):
            rgb_img = rgb_img.resize((target_w, target_h), Image.Resampling.LANCZOS)

        # 5. Encode baseline RGB JPEG under store file size limit
        jpeg_bytes = encode_under_size_limit(rgb_img, spec["max_bytes"])

    for rel_out in spec["outputs"]:
        dest = out_dir / rel_out
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(jpeg_bytes)
        size_kb = len(jpeg_bytes) / 1024
        print(f"OK [{spec_name}] -> {dest} ({target_w}x{target_h} RGB JPEG, {size_kb:.0f} KB)")


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate and export Ordinix Press covers.")
    parser.add_argument("--vertical", required=True, type=Path, help="Path to 1600x2560 cover")
    parser.add_argument("--square", required=True, type=Path, help="Path to 3000x3000 cover")
    parser.add_argument("--out-dir", required=True, type=Path, help="Output dist directory")
    args = parser.parse_args()

    try:
        process_cover(args.vertical, "vertical", args.out_dir)
        process_cover(args.square, "square", args.out_dir)
    except Exception as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
