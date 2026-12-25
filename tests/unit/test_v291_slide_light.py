"""v2.9.1: the background light takes the slide's main colour (Qt-free part)."""
from __future__ import annotations

import colorsys
import random

from application.slide_light import main_colour

WHITE, BLACK, GREY = (255, 255, 255), (0, 0, 0), (128, 128, 130)
BLUE, GREEN, YELLOW = (34, 68, 219), (18, 150, 105), (255, 208, 96)


def _hue(rgb) -> float:
    return colorsys.rgb_to_hsv(*(v / 255 for v in rgb))[0] * 360


def test_a_blue_slide_gives_blue_even_with_a_yellow_bar_and_white_text() -> None:
    light = main_colour([BLUE] * 800 + [YELLOW] * 90 + [WHITE] * 110)
    assert light is not None and 215 <= _hue(light) <= 240


def test_a_green_slide_gives_green() -> None:
    light = main_colour([GREEN] * 900 + [WHITE] * 100)
    assert light is not None and 145 <= _hue(light) <= 175


def test_white_grey_black_and_empty_slides_give_no_colour() -> None:
    for pixels in ([WHITE] * 950 + [BLACK] * 50, [GREY] * 1000, [BLACK] * 1000, []):
        assert main_colour(pixels) is None


def test_a_white_slide_with_a_tiny_coloured_logo_stays_neutral() -> None:
    assert main_colour([WHITE] * 985 + [BLUE] * 15) is None


def test_a_white_slide_with_a_clear_coloured_chart_takes_the_chart_colour() -> None:
    light = main_colour([WHITE] * 850 + [GREEN] * 150)
    assert light is not None and 145 <= _hue(light) <= 175


def test_a_photo_gives_the_colour_that_covers_most_of_it() -> None:
    rnd = random.Random(1)

    def near(rgb, spread=28):
        return tuple(max(0, min(255, v + rnd.randint(-spread, spread))) for v in rgb)

    sky, sand, wall = (70, 130, 210), (200, 170, 120), (120, 118, 116)
    pixels = [near(sky) for _ in range(500)] + [near(sand) for _ in range(250)] + [near(wall, 6) for _ in range(250)]
    light = main_colour(pixels)
    assert light is not None and 200 <= _hue(light) <= 230


def test_a_red_slide_is_not_split_where_the_colour_wheel_starts() -> None:
    light = main_colour([(210, 40, 60)] * 260 + [(210, 60, 40)] * 260 + [BLUE] * 300 + [WHITE] * 180)
    assert light is not None and (_hue(light) >= 345 or _hue(light) <= 15)


def test_a_very_dark_slide_colour_still_lights_the_window() -> None:
    light = main_colour([(12, 24, 70)] * 1000)
    assert light is not None and max(light) >= 180 and 215 <= _hue(light) <= 240
