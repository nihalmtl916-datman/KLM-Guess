"""Make the site's images, resized and compressed. Run once, then commit the outputs.

    python scripts/prepare_images.py karunya path/to/karunya.jpg   # one lottery
    python scripts/prepare_images.py --default                     # site-wide share image

A lottery's photo (2:1, at least 1200x600) becomes, in static/img/lottery/:
  <slug>-600.webp, <slug>-1200.webp   shown above the title (2:1)
  <slug>-share.jpg                     1200x630 WhatsApp preview
--default writes static/img/share.jpg (plain black and white, site name).

Photos are centre-cropped to each shape. Needs Pillow (requirements-dev.txt);
the site build itself does not.
"""

import sys
import tomllib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parent.parent
IMG = ROOT / "static" / "img"


def save_lottery(slug: str, photo: Path) -> list:
    src = ImageOps.exif_transpose(Image.open(photo)).convert("RGB")
    if src.width < 1200 or src.height < 600:
        print(f"Warning: {photo.name} is {src.width}x{src.height}; 1200x600 or larger looks sharper.")
    out = IMG / "lottery"
    out.mkdir(parents=True, exist_ok=True)
    files = []
    for width in (600, 1200):
        f = out / f"{slug}-{width}.webp"
        ImageOps.fit(src, (width, width // 2), Image.LANCZOS).save(f, "WEBP", quality=75, method=6)
        files.append(f)
    f = out / f"{slug}-share.jpg"
    ImageOps.fit(src, (1200, 630), Image.LANCZOS).save(
        f, "JPEG", quality=80, optimize=True, progressive=True)
    return files + [f]


def save_default() -> list:
    name = tomllib.loads((ROOT / "site.toml").read_text())["site"]["name"]
    img = Image.new("RGB", (1200, 630), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, 1179, 609], outline="black", width=6)
    font = ImageFont.load_default(size=72)
    box = draw.textbbox((0, 0), name, font=font)
    draw.text(((1200 - box[2]) / 2, (630 - box[3]) / 2), name, fill="black", font=font)
    f = IMG / "share.jpg"
    img.save(f, "JPEG", quality=85, optimize=True)
    return [f]


def main() -> int:
    if sys.argv[1:] == ["--default"]:
        files = save_default()
    elif len(sys.argv) == 3:
        files = save_lottery(sys.argv[1], Path(sys.argv[2]))
    else:
        sys.exit(__doc__)
    for f in files:
        print(f"{f.relative_to(ROOT)}: {f.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
