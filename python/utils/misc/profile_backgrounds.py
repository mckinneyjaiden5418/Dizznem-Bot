"""Deterministic textures for the two unlockable profile themes."""

from functools import lru_cache
from math import sin
from random import Random

from PIL import Image, ImageDraw, ImageFilter, ImageOps


@lru_cache(maxsize=2)
def background(theme: str) -> Image.Image:
    """Build each backdrop once. Callers draw on a copy of the cached image."""
    rng = Random(149)
    size = (600, 310)
    # Combine several scales of noise to bend the marble and shape the nebula.
    noise = Image.new("L", size, 128)
    for scale in (8, 16, 32, 64, 128, 256):
        layer = Image.frombytes("L", (scale, scale // 2), rng.randbytes(scale**2 // 2))
        noise = Image.blend(layer.resize(size, Image.Resampling.BICUBIC), noise, 0.65)
    pixels = noise.load()
    for y in range(size[1]):
        for x in range(size[0]):
            offset = pixels[x, y] - 128
            if theme == "Royal Gold":
                vein = abs(sin((x + 1.65 * y + offset + 35 * sin(y / 52)) / 74))
                pixels[x, y] = int(16 + abs(offset) + 190 * (1 - vein) ** 28)
            else:
                distance = abs(y + x * 0.39 - 256 + 32 * sin(x / 58))
                pixels[x, y] = int(max(0, 174 - distance * 1.55 + offset * 1.4))

    texture = noise.resize((1200, 620), Image.Resampling.BICUBIC)
    if theme == "Royal Gold":
        image = ImageOps.colorize(
            texture, "#060609", "#ffd472", "#403120", midpoint=104
        )
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((9, 9, 1190, 610), 30, outline="#bf9142", width=3)
        draw.ellipse((36, 31, 315, 310), outline="#edbd5e", width=4)
        return image

    image = ImageOps.colorize(texture, "#050720", "#305dab", "#441770", midpoint=160)
    draw = ImageDraw.Draw(image, "RGBA")
    for _ in range(1300):
        x, y = rng.randrange(1200), rng.randrange(620)
        radius = rng.choice((0, 1, 1, 2))
        draw.rectangle(
            (x, y, x + radius, y + radius), (230, 243, 255, rng.randrange(60, 220))
        )
    for x, y in ((28, 264), (313, 46), (827, 154), (901, 85), (1127, 315), (730, 486)):
        draw.polygon(
            [
                (x, y - 10),
                (x + 2, y - 2),
                (x + 9, y),
                (x + 2, y + 2),
                (x, y + 10),
                (x - 2, y + 2),
                (x - 9, y),
                (x - 2, y - 2),
            ],
            "#ecfaff",
        )
    glow = Image.new("L", image.size)
    ImageDraw.Draw(glow).ellipse((34, 29, 317, 312), fill=240)
    image.paste(
        "#7d9aff", (0, 0, *image.size), glow.filter(ImageFilter.GaussianBlur(16))
    )
    return image
