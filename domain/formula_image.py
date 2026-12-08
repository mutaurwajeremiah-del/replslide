"""Formula image import (P3-27): a cropped picture of a formula, cleaned for a recogniser.
Qt-free; pixels are 8-bit grayscale bytes (the UI converts with Qt before handing them over).

It shares P2-9's recognition contract: ``Candidate``, ``RecognitionResult``,
``latex_problems`` and the same licence release gate. ``FormulaRecognizer`` is the image
twin of P2-9's ink ``Recogniser``. A model that does both implements both methods.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol, Sequence, Tuple, runtime_checkable

from domain.math_ink import Candidate

MIN_SIDE = 8
MAX_PIXELS = 4_000_000


@dataclass(frozen=True)
class FormulaImage:
    width: int
    height: int
    gray: bytes  # row-major, 1 byte per pixel, 0 = black

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0 or len(self.gray) != self.width * self.height:
            raise ValueError("pixel data does not match the size")

    def row(self, y: int) -> bytes:
        return self.gray[y * self.width:(y + 1) * self.width]

    def crop(self, x: int, y: int, w: int, h: int) -> "FormulaImage":
        # Intersect the requested box with the picture (a negative x shrinks w too).
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(self.width, x + w), min(self.height, y + h)
        x, y, w, h = x0, y0, x1 - x0, y1 - y0
        if w <= 0 or h <= 0:
            raise ValueError("the selection is outside the picture")
        return FormulaImage(w, h, b"".join(self.gray[(y + r) * self.width + x:(y + r) * self.width + x + w] for r in range(h)))

    def mean(self) -> float:
        return sum(self.gray) / len(self.gray)

    def inverted(self) -> "FormulaImage":
        return FormulaImage(self.width, self.height, self.gray.translate(bytes(255 - i for i in range(256))))

    def binarised(self, threshold: int) -> "FormulaImage":
        table = bytes(0 if i < threshold else 255 for i in range(256))
        return FormulaImage(self.width, self.height, self.gray.translate(table))

    def ink_bbox(self) -> Optional[Tuple[int, int, int, int]]:
        """(x, y, w, h) of the black pixels in a binarised image, or None if blank."""
        rows = [y for y in range(self.height) if 0 in self.row(y)]
        if not rows:
            return None
        xs0, xs1 = self.width, -1
        for y in rows:
            r = self.row(y)
            xs0 = min(xs0, r.find(0))
            xs1 = max(xs1, r.rfind(0))
        return xs0, rows[0], xs1 - xs0 + 1, rows[-1] - rows[0] + 1


MIN_CONTRAST = 32  # grey levels between the darkest and lightest pixel


def otsu_threshold(gray: bytes) -> int:
    hist = [0] * 256
    for v in gray:
        hist[v] += 1
    total = len(gray)
    sum_all = sum(i * h for i, h in enumerate(hist))
    w_b = sum_b = 0
    best, best_t = -1.0, 128
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * hist[t]
        m_b, m_f = sum_b / w_b, (sum_all - sum_b) / w_f
        between = w_b * w_f * (m_b - m_f) ** 2
        if between > best:
            best, best_t = between, t + 1
    return best_t


def clean_formula(img: FormulaImage, margin: int = 4) -> FormulaImage:
    """Dark text on light background, binarised (Otsu), trimmed to the ink plus a margin.
    Light-on-dark slides are inverted first. Raises ValueError for blank or tiny crops."""
    if img.width < MIN_SIDE or img.height < MIN_SIDE:
        raise ValueError("Select a larger area around the formula.")
    if img.width * img.height > MAX_PIXELS:
        raise ValueError("The selection is too large. Select just the formula.")
    if max(img.gray) - min(img.gray) < MIN_CONTRAST:  # one flat tone: nothing written
        raise ValueError("No formula found in the selection.")
    if img.mean() < 110:  # mostly dark: a dark-theme slide or a blackboard photo
        img = img.inverted()
    b = img.binarised(otsu_threshold(img.gray))
    box = b.ink_bbox()
    if box is None or box[2] * box[3] < 16:
        raise ValueError("No formula found in the selection.")
    x, y, w, h = box
    return b.crop(x - margin, y - margin, w + 2 * margin, h + 2 * margin)


@runtime_checkable
class FormulaRecognizer(Protocol):
    name: str

    def availability(self) -> Tuple[bool, str]:
        ...

    def recognise_image(self, image: FormulaImage) -> Sequence[Candidate]:
        ...


IMAGE_UNAVAILABLE_REASON = (
    "Formula recognition from pictures isn't installed. No offline formula-OCR model with a licence that "
    "allows redistribution has been cleared yet (same release gate as Math Ink). Use the Equation Editor instead."
)


@dataclass
class NullFormulaRecognizer:
    name: str = "none"
    reason: str = IMAGE_UNAVAILABLE_REASON

    def availability(self) -> Tuple[bool, str]:
        return False, self.reason

    def recognise_image(self, image: FormulaImage) -> Sequence[Candidate]:
        return ()
