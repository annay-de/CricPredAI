"""Render the landing image: a cricket stadium at night, in the site palette.

Procedural, so it needs no image model or licence. Writes static/stadium.jpg
(16:9) and static/stadium_tall.jpg (portrait, for phones).

    python render_stadium.py
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "static"

ASPHALT = np.array([0x0B, 0x0B, 0x0D], float)
NIGHT = np.array([0x10, 0x18, 0x34], float)      # Blue Sail, deep in shadow
BLUE = np.array([0x2A, 0x4C, 0x9E], float)       # Blue Sail
RED = np.array([0xBD, 0x1B, 0x1F], float)        # Red Inferno
BARBERA = np.array([0x8B, 0x01, 0x1A], float)    # Barbera
YELLOW = np.array([0xF6, 0xBB, 0x02], float)     # Decor Yellow
BELLE = np.array([0xDA, 0xD2, 0xC8], float)      # Ballroom Belle


def blur(layer: np.ndarray, radius: float) -> np.ndarray:
    image = Image.fromarray(np.clip(layer * 255, 0, 255).astype(np.uint8))
    return np.asarray(image.filter(ImageFilter.GaussianBlur(radius)), float) / 255.0


def render(width: int, height: int, seed: int = 7) -> Image.Image:
    rng = np.random.default_rng(seed)
    y, x = np.mgrid[0:height, 0:width].astype(float)
    u, v = x / width, y / height
    horizon = 0.50

    # sky: asphalt at the top, deep blue toward the bowl
    t = np.clip(v / horizon, 0, 1) ** 1.6
    img = ASPHALT[None, None] * (1 - t[..., None]) + NIGHT[None, None] * t[..., None]
    glow = np.exp(-(((u - 0.5) / 0.55) ** 2 + ((v - horizon) / 0.16) ** 2))
    img += (BLUE * 0.50)[None, None] * glow[..., None]

    # faint stars in the upper sky
    stars = np.zeros((height, width))
    n = int(width * height / 5000)
    sy = rng.integers(0, int(height * horizon * 0.8), n)
    sx = rng.integers(0, width, n)
    stars[sy, sx] = rng.uniform(0.15, 0.6, n)
    stars = blur(stars, 0.8) * 2.2
    img += (BELLE * 0.5)[None, None] * stars[..., None]

    towers = [(0.10, 0.27), (0.90, 0.27), (0.30, 0.34), (0.70, 0.34)]
    for tx, ty in towers:
        pole = (np.abs(u - tx) < 0.0014) & (v > ty)
        img[pole] = ASPHALT * 0.35

    # stadium bowl: an ellipse seen from a raised end, stands as a dark ring
    cx, cy = 0.5, 0.74
    rx_out, ry_out = 0.62, 0.30
    rx_in, ry_in = 0.43, 0.165
    d_out = ((u - cx) / rx_out) ** 2 + ((v - cy) / ry_out) ** 2
    d_in = ((u - cx) / rx_in) ** 2 + ((v - cy) / ry_in) ** 2
    stands = (d_out <= 1) & (d_in > 1)
    roof = (d_out <= 1.06) & (d_out > 1.0) & (v < cy)
    stand_shade = ASPHALT * 0.55 + BARBERA * 0.30
    img[stands] = stand_shade
    img[roof] = ASPHALT * 0.4
    # tiers: faint concentric rows and scattered crowd lights
    ring = np.sqrt(np.clip(d_in, 0, None))
    rows = (np.sin(ring * 120) > 0.92) & stands
    img[rows] += RED * 0.16
    crowd = (rng.random((height, width)) > 0.9965) & stands
    tones = np.stack([RED, YELLOW, BELLE, BLUE * 1.6])[rng.integers(0, 4, int(crowd.sum()))]
    img[crowd] = img[crowd] * 0.3 + tones * 0.7

    # field: lit oval, brightest near the pitch
    field = d_in <= 1
    lit = np.exp(-(((u - cx) / 0.30) ** 2 + ((v - cy) / 0.12) ** 2))
    field_col = ASPHALT * 0.6 + NIGHT * 0.7 + BLUE * 0.10
    img[field] = (field_col[None] * (0.55 + 0.60 * lit[field][:, None]))
    # mowing stripes
    stripes = (np.sin((u - cx) * 70 / (0.4 + (v - 0.55))) > 0) & field
    img[stripes] *= 1.07
    # pitch strip in perspective
    pw = 0.010 * (0.7 + (v - 0.6) * 2.0)
    pitch = field & (np.abs(u - cx) < pw) & (v > cy - 0.06) & (v < cy + 0.06)
    img[pitch] = img[pitch] * 0.55 + BELLE * 0.26
    # far stand rim catches the light
    rim = (np.abs(np.sqrt(d_out) - 1.0) < 0.006) & (v < cy)
    img[rim] = img[rim] * 0.4 + YELLOW * 0.55

    # floodlight towers
    light = np.zeros((height, width))
    beams = np.zeros((height, width))
    for tx, ty in towers:
        bank = (np.abs(u - tx) < 0.022) & (np.abs(v - ty) < 0.012)
        light[bank] = 1.0
        # haze beam from the bank toward the field centre
        dx, dy = cx - tx, cy - ty
        length = np.hypot(dx, dy)
        along = ((u - tx) * dx + (v - ty) * dy) / length
        across = np.abs((u - tx) * dy - (v - ty) * dx) / length
        spread = 0.02 + along * 0.22
        beam = np.exp(-(across / np.maximum(spread, 1e-3)) ** 2) * np.exp(-along * 1.6) * (along > 0)
        beams += beam
    img += (BELLE * 0.24)[None, None] * np.clip(beams, 0, 1.5)[..., None]
    bloom = blur(light, 6) * 1.4 + blur(light, 26) * 2.2 + blur(light, 90) * 2.6
    img += (BELLE * 0.9)[None, None] * np.clip(bloom, 0, 1.6)[..., None]
    img[light > 0.5] = BELLE * 1.08

    # drifting haze
    noise = rng.random((height // 16 + 1, width // 16 + 1))
    haze = np.asarray(Image.fromarray((noise * 255).astype(np.uint8)).resize((width, height), Image.BICUBIC), float) / 255.0
    haze = blur(haze, 40)
    haze_mask = np.exp(-((v - 0.48) / 0.18) ** 2)
    img += (BLUE * 0.22)[None, None] * (haze * haze_mask)[..., None]

    # vignette, fade to asphalt at the bottom for a seamless page join
    vignette = 1 - 0.55 * (((u - 0.5) / 0.75) ** 2 + ((v - 0.5) / 0.95) ** 2)
    img *= np.clip(vignette, 0.25, 1)[..., None]
    fade = np.clip((v - 0.80) / 0.20, 0, 1) ** 1.4
    img = img * (1 - fade[..., None]) + ASPHALT[None, None] * fade[..., None]

    # film grain
    img += rng.normal(0, 3.2, img.shape)
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))


def main() -> None:
    OUT.mkdir(exist_ok=True)
    render(2400, 1350).save(OUT / "stadium.jpg", quality=86, optimize=True, progressive=True)
    wide = render(2400, 1350, seed=11)
    # portrait crop for phones: centre of the scene
    left = (2400 - 900) // 2
    wide.crop((left, 0, left + 900, 1350)).resize((900, 1350)).save(
        OUT / "stadium_tall.jpg", quality=86, optimize=True, progressive=True
    )
    # Frosted versions: the landing's glass blur baked in (6 CSS px at a
    # 1440px-wide viewport is about 10 px on the 2400px render), so the page
    # does not re-blur the zooming image on every scroll frame.
    from PIL import ImageEnhance

    for name in ("stadium", "stadium_tall"):
        image = Image.open(OUT / f"{name}.jpg")
        frosted = ImageEnhance.Color(image.filter(ImageFilter.GaussianBlur(10))).enhance(1.25)
        frosted.save(OUT / f"{name}_frost.jpg", quality=86, optimize=True, progressive=True)
    print("wrote", OUT / "stadium.jpg", OUT / "stadium_tall.jpg", "and frosted versions")


if __name__ == "__main__":
    main()
