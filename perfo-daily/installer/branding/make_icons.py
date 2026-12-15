"""Generuje ikony i grafiki instalatora z logo firmy.

Wejście:  installer/branding/logo.png  — logo (najlepiej kwadratowe PNG z przezroczystością, min. 512 px);
          gdy pliku nie ma, powstaje neutralny znak Perfo Daily.
Wyjście:  installer/branding/out/icon.ico, icon.png (512), tray.png (32), wizard.bmp (164x314), wizard-small.bmp (55x58)
          + kopie do desktop/build/.  Uruchomienie: python installer/branding/make_icons.py [--bg "#e30613"]
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # konsola Windows (cp1252) a polskie znaki

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
DESKTOP_BUILD = HERE.parent.parent / "desktop" / "build"


def _hex(c: str) -> tuple[int, int, int, int]:
    c = c.lstrip("#")
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), 255)


def fallback_logo(size: int, bg: str) -> Image.Image:
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=size // 5, fill=_hex(bg))
    m, w, lh = size * 0.22, size * 0.56, max(2, size // 12)
    for i, y in enumerate((size * 0.30, size * 0.50, size * 0.70)):
        d.rounded_rectangle([m, y - lh / 2, m + w * (0.8 if i == 2 else 1), y + lh / 2], radius=lh / 2, fill=(255, 255, 255, 230))
    cx, cy, cr = size * 0.74, size * 0.72, size * 0.17
    d.ellipse([cx - cr, cy - cr, cx + cr, cy + cr], fill=(22, 163, 74, 255))
    d.line([(cx - cr * 0.5, cy), (cx - cr * 0.12, cy + cr * 0.4), (cx + cr * 0.55, cy - cr * 0.4)], fill=(255, 255, 255, 255), width=max(2, size // 16), joint="curve")
    return im


def tile(logo: Image.Image, size: int, bg: str, pad: float = 0.14, square_bg: bool = True) -> Image.Image:
    """Logo na zaokrąglonym kafelku (ikona aplikacji) — logo wpasowane z marginesem, proporcje zachowane."""
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    if square_bg:
        ImageDraw.Draw(im).rounded_rectangle([0, 0, size - 1, size - 1], radius=size // 5, fill=_hex(bg))
    inner = int(size * (1 - 2 * pad))
    lg = logo.copy().convert("RGBA")
    lg.thumbnail((inner, inner), Image.LANCZOS)
    im.alpha_composite(lg, ((size - lg.width) // 2, (size - lg.height) // 2))
    return im


def wizard_image(logo: Image.Image, bg: str, w: int, h: int, title: str | None) -> Image.Image:
    im = Image.new("RGB", (w, h), _hex(bg)[:3])
    lg = logo.copy().convert("RGBA")
    lg.thumbnail((int(w * 0.7), int(w * 0.7)), Image.LANCZOS)
    im.paste(lg, ((w - lg.width) // 2, int(h * 0.18)), lg)
    if title:
        d = ImageDraw.Draw(im)
        try:
            font = ImageFont.truetype("DejaVuSans-Bold.ttf", 18)
        except OSError:
            font = ImageFont.load_default()
        tw = d.textlength(title, font=font)
        d.text(((w - tw) / 2, h * 0.62), title, fill=(255, 255, 255), font=font)
    return im


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--logo", default=str(HERE / "logo.png"))
    ap.add_argument("--bg", default="#1a1d23", help="kolor tła kafelka i obrazów instalatora (hex)")
    ap.add_argument("--no-tile", action="store_true", help="użyj logo bez kafelka w tle (gdy logo samo jest kwadratowe)")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    logo_path = Path(args.logo)
    if logo_path.exists():
        logo = Image.open(logo_path).convert("RGBA")
        print(f"Logo: {logo_path} ({logo.width}x{logo.height})")
        icon = lambda s: tile(logo, s, args.bg, square_bg=not args.no_tile)  # noqa: E731
    else:
        print("Brak installer/branding/logo.png — używam neutralnego znaku Perfo Daily")
        logo = fallback_logo(512, "#2563eb")
        icon = lambda s: fallback_logo(s, "#2563eb")  # noqa: E731
    icon(512).save(OUT / "icon.png")
    icon(256).save(OUT / "icon.ico", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    icon(32).save(OUT / "tray.png")
    wizard_image(logo, args.bg, 164, 314, "Perfo Daily").save(OUT / "wizard.bmp")
    wizard_image(logo, args.bg, 55, 58, None).save(OUT / "wizard-small.bmp")
    DESKTOP_BUILD.mkdir(parents=True, exist_ok=True)
    for f in ("icon.ico", "icon.png", "tray.png"):
        shutil.copy(OUT / f, DESKTOP_BUILD / f)
    print(f"Ikony zapisane w {OUT} i {DESKTOP_BUILD}")


if __name__ == "__main__":
    main()
