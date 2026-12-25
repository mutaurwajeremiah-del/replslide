"""Which colour of light a slide throws on the window (v2.9.1). No Qt here.

The slide's pixels are grouped by hue, near-white, near-grey and near-black ones left out, and
the largest group wins. A slide with no clear colour gives None: a faint neutral light.
"""
from __future__ import annotations

import colorsys
from typing import Iterable, Optional

RGB = tuple[int, int, int]

_HUES = 24  # 15 degrees each
_LEAST_CHROMA = 38  # below this a pixel reads as white, grey or black
_LEAST_SHARE = 0.05  # a small logo does not colour the room
_DARKEST_LIGHT = 0.72  # a navy slide still has to be seen as blue light


def main_colour(pixels: Iterable[RGB]) -> Optional[RGB]:
    """The slide's main colour, bright enough to be a light; None for a white, grey or black slide."""
    total = 0
    count = [0] * _HUES
    sums = [[0, 0, 0] for _ in range(_HUES)]
    for r, g, b in pixels:
        total += 1
        if max(r, g, b) - min(r, g, b) < _LEAST_CHROMA:
            continue
        slot = int(colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)[0] * _HUES) % _HUES
        count[slot] += 1
        for i, value in enumerate((r, g, b)):
            sums[slot][i] += value
    if not total:
        return None
    # Two neighbours together, so one colour lying across a boundary is not halved.
    best = max(range(_HUES), key=lambda s: count[s] + count[(s + 1) % _HUES])
    pair = (best, (best + 1) % _HUES)
    found = sum(count[s] for s in pair)
    if found < total * _LEAST_SHARE:
        return None
    r, g, b = (sum(sums[s][i] for s in pair) / found / 255 for i in range(3))
    hue, sat, value = colorsys.rgb_to_hsv(r, g, b)
    value = max(_DARKEST_LIGHT, min(1.0, value * 1.15))
    r, g, b = colorsys.hsv_to_rgb(hue, sat, value)
    return round(r * 255), round(g * 255), round(b * 255)
