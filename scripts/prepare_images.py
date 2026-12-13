"""Make the site's images from one photo, resized and compressed.

    python scripts/prepare_images.py path/to/photo.jpg   # your photo
    python scripts/prepare_images.py --placeholder       # plain placeholder

Writes:
  static/img/header-600.webp, header-1200.webp  (3:1, shown below the content)
  static/img/share.jpg                          (1200x630, WhatsApp preview)

The photo is centre-cropped to each shape. Run once, then commit the outputs.
Needs Pillow (in requirements-dev.txt); the site build itself does not.
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

OUT = Path(__file__).resolve().parent.parent / "static" / "img"


def placeholder(size) -> Image.Image:
    w, h = size
    img = Image.new("RGB", size, "#0b5d3b")
    draw = ImageDraw.Draw(img)
    for y in range(h):  # simple vertical gradient
        shade = int(40 * y / h)
        draw.line([(0, y), (w, y)], fill=(11 + shade, 93 + shade, 59 + shade))
    text = "Image placeholder"
    font = ImageFont.load_default(size=max(24, h // 8))
    box = draw.textbbox((0, 0), text, font=font)
    draw.text(((w - box[2]) / 2, (h - box[3]) / 2), text, fill="white", font=font)
    return img


def main() -> int:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    OUT.mkdir(parents=True, exist_ok=True)
    src = None if sys.argv[1] == "--placeholder" else Image.open(sys.argv[1]).convert("RGB")

    def shape(size):
        return placeholder(size) if src is None else ImageOps.fit(src, size, Image.LANCZOS)

    for width in (600, 1200):
        shape((width, width // 3)).save(OUT / f"header-{width}.webp", "WEBP", quality=72, method=6)
    shape((1200, 630)).save(OUT / "share.jpg", "JPEG", quality=80, optimize=True, progressive=True)

    for f in sorted(OUT.glob("header-*.webp")) + [OUT / "share.jpg"]:
        print(f"{f.relative_to(OUT.parent.parent)}: {f.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
