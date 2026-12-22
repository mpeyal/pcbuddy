"""Colours, fonts and text measuring for the decks Freefall makes."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

# dk1, lt1, dk2 (deep background), lt2 (soft panel), accent1 (main; white text
# is readable on it), accent2 (the one that stands out), accent3 to accent6.
PALETTES: dict[str, tuple[str, ...]] = {
    "midnight": ("1B2233", "FFFFFF", "111C44", "EEF1FB", "3654E0", "FFB224", "0BA5A0", "F0566A", "8257E6", "7C879F"),
    "forest": ("1C2A24", "FFFFFF", "113528", "ECF4EE", "2B7A4B", "F2A33A", "7DAE62", "C94F4F", "2A6B78", "85958A"),
    "ocean": ("16262E", "FFFFFF", "06304A", "E8F3F7", "0D7391", "FF8B3D", "1FA7A0", "E05263", "4C6FD1", "7F949E"),
    "coral": ("2A2036", "FFFFFF", "2C1F4A", "FCEFEE", "D03C38", "FFC145", "2D9C95", "7B4FC9", "F2844B", "93879E"),
    "berry": ("2B1826", "FFFFFF", "3C1033", "F9EEF5", "A3286B", "F3B02E", "4F7F6F", "DE5B49", "6C4AB6", "988591"),
    "terracotta": ("2C1F1A", "FFFFFF", "46190F", "FAF0EB", "B9472A", "F0B12D", "5B7F5E", "2F6D80", "8A4F7D", "9A8A82"),
    "graphite": ("1D2026", "FFFFFF", "1B1E25", "F1F2F5", "3A4356", "FF6A2B", "2B8C8C", "C8A13A", "6B7FD7", "8B919D"),
    "health": ("173036", "FFFFFF", "0A3A45", "E8F5F4", "0A7C80", "FF7A66", "58A65C", "3F78C9", "9063C4", "7F9699"),
    "violet": ("221C3A", "FFFFFF", "281858", "F2EFFC", "6746D2", "FFB61E", "0C9E86", "EA5475", "2F86D6", "8A84A3"),
    # Dark on every slide.
    "space": ("0A0F1F", "FFFFFF", "1A2340", "C9D2F0", "5468F0", "38E1C6", "FF7AB8", "FFC24B", "8E7CFF", "7E8AAB"),
    "neon": ("0E0E12", "FFFFFF", "1E1E28", "D9D9E6", "8A4DF5", "C6F432", "2FD4FF", "FF5C8A", "FFB02E", "85859A"),
}
DARK = frozenset({"space", "neon"})
# Heading font, body font: all come with Microsoft Office.
FONTS: dict[str, tuple[str, str]] = {
    "modern": ("Century Gothic", "Century Gothic"),
    "business": ("Franklin Gothic Demi", "Franklin Gothic Book"),
    "elegant": ("Georgia", "Calibri"),
    "friendly": ("Trebuchet MS", "Trebuchet MS"),
}
# Google Slides has no Franklin Gothic.
GOOGLE_FONTS = {**FONTS, "business": ("Arial", "Arial")}
_OFFICE = Path("/Applications/Microsoft PowerPoint.app/Contents/Resources/DFonts")
_MAC = Path("/System/Library/Fonts/Supplemental")
_FILES = {
    "Century Gothic": ("Century Gothic.ttf", "Century Gothic Bold.ttf"),
    "Franklin Gothic Demi": ("Franklin Gothic Demi.ttf", "Franklin Gothic Demi.ttf"),
    "Franklin Gothic Book": ("Franklin Gothic Book.ttf", "Franklin Gothic Demi.ttf"),
    "Georgia": ("Georgia.ttf", "Georgia Bold.ttf"),
    "Calibri": ("Calibri.ttf", "Calibrib.ttf"),
    "Trebuchet MS": ("Trebuchet MS.ttf", "Trebuchet MS Bold.ttf"),
    "Arial": ("Arial.ttf", "Arial Bold.ttf"),
}
LINE = 1.22  # height of a line, as a part of the letter size


def luminance(rgb: str) -> float:
    c = [int(rgb[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = (v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@lru_cache(maxsize=32)
def _font(name: str, bold: bool):
    """The font at 100 points and how much wider to take it (a stand-in is a guess)."""
    from PIL import ImageFont

    file = _FILES.get(name, _FILES["Arial"])[bold]
    for folder in (_OFFICE, _MAC):
        try:
            return ImageFont.truetype(str(folder / file), 100), 1.02
        except OSError:
            continue
    try:
        return ImageFont.truetype(str(_MAC / _FILES["Arial"][bold]), 100), 1.15
    except OSError:
        return None, 1.0


def width(text: str, font: str, size: float, bold: bool = False) -> float:
    """Width of one line, in points."""
    f, factor = _font(font, bold)
    return (f.getlength(text) / 100 * factor if f else len(text) * 0.6) * size


def lines(text: str, font: str, size: float, room: float, bold: bool = False) -> int:
    """How many lines the text takes in `room` points; 99 when a word does not fit."""
    n = 0
    for part in text.split("\n"):
        row = ""
        n += 1
        for word in part.split():
            if width(word, font, size, bold) > room:
                return 99
            longer = f"{row} {word}" if row else word
            if row and width(longer, font, size, bold) > room:
                n, row = n + 1, word
            else:
                row = longer
    return n


@dataclass(frozen=True)
class Look:
    palette: str = "midnight"
    font: str = "modern"
    google: bool = False

    @property
    def dark(self) -> bool:
        return self.palette in DARK

    @property
    def colors(self) -> tuple[str, ...]:
        return PALETTES[self.palette]

    @property
    def fonts(self) -> tuple[str, str]:
        return (GOOGLE_FONTS if self.google else FONTS)[self.font]

    def on(self, accent: int) -> str:
        """"page" or "text": the readable one of the two on accent 1 to 6."""
        dk, lt, fill = self.colors[0], self.colors[1], self.colors[3 + accent]
        light = contrast(lt, fill) >= 4.5 or contrast(lt, fill) >= contrast(dk, fill)
        return ("text" if light else "page") if self.dark else ("page" if light else "text")

    def fit(self, texts, w: float, h: float, sizes: tuple[float, float], *, head=False, bold=False, most=99) -> float:
        """The largest size (points) at which every one of `texts` fits in w x h inches."""
        big, small = sizes
        font = self.fonts[0 if head else 1]
        size = big
        while size > small:
            if all((n := lines(t, font, size, w * 72, bold)) <= most and n * size * LINE <= h * 72 for t in texts):
                return size
            size -= 1
        return small

    def tall(self, texts, w: float, size: float, *, head=False, bold=False) -> float:
        """Height in inches of the tallest of `texts` at this size."""
        font = self.fonts[0 if head else 1]
        return max((min(lines(t, font, size, w * 72, bold), 30) for t in texts if t), default=0) * size * LINE / 72
