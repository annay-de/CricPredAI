"""Render the landing floodlights the way a camera sees them at night.

Procedural, like render_stadium.py. Writes two images with transparency:

- static/flood_mast.webp: the dark lattice mast and the lamp head, lamps off;
- static/flood_glow.webp: the lit lamps only, blown out to white, with a
  layered soft glow, a faint horizontal lens streak and a haze cone below.

The page shows the mast and fades the glow in, so lighting up costs nothing
but an opacity change. The head aims left; the page mirrors it for the towers
on the right so all four point at the middle.

    python render_floodlights.py
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import gaussian_filter

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "static"
W, H = 640, 1100          # canvas; the head sits near the top, the mast runs to the bottom
CX, CY = 320, 250         # centre of the lamp head
ROWS, COLS = 5, 7
PITCH = 23.0              # lamp spacing
LAMP_R = 8.2
TILT = np.deg2rad(-7)     # the head leans a little, aimed down at the field
SS = 2                    # supersampling for clean edges


def lamp_centres() -> list[tuple[float, float]]:
    pts = []
    for r in range(ROWS):
        for c in range(COLS):
            # slight perspective: the head faces down and away, so lower rows sit a touch closer together
            x = (c - (COLS - 1) / 2) * PITCH * (1 - 0.03 * r)
            y = (r - (ROWS - 1) / 2) * PITCH * 0.86
            pts.append((CX + x * np.cos(TILT) - y * np.sin(TILT), CY + x * np.sin(TILT) + y * np.cos(TILT)))
    return pts


def head_corners(pad: float) -> list[tuple[float, float]]:
    hw, hh = (COLS - 1) / 2 * PITCH + pad, (ROWS - 1) / 2 * PITCH * 0.86 + pad
    out = []
    for x, y in [(-hw, -hh), (hw, -hh), (hw * 0.96, hh), (-hw * 0.96, hh)]:
        out.append((CX + x * np.cos(TILT) - y * np.sin(TILT), CY + x * np.sin(TILT) + y * np.cos(TILT)))
    return out


def mast() -> Image.Image:
    img = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = lambda pts: [(x * SS, y * SS) for x, y in pts]
    steel = (24, 26, 34, 255)
    lit = (58, 60, 70, 255)
    top, bottom = CY + 62, H
    # two legs narrowing upward, with lattice braces
    lx0, lx1, rx0, rx1 = CX - 10, CX - 26, CX + 10, CX + 26
    d.line(s([(lx0, top), (lx1, bottom)]), fill=steel, width=5 * SS)
    d.line(s([(rx0, top), (rx1, bottom)]), fill=steel, width=5 * SS)
    y, flip = top + 8, False
    while y < bottom - 10:
        t0, t1 = (y - top) / (bottom - top), (y + 34 - top) / (bottom - top)
        a = (lx0 + (lx1 - lx0) * t0, y)
        b = (rx0 + (rx1 - rx0) * t1, y + 34)
        if flip:
            a = (rx0 + (rx1 - rx0) * t0, y)
            b = (lx0 + (lx1 - lx0) * t1, y + 34)
        d.line(s([a, b]), fill=steel, width=2 * SS)
        d.line(s([(lx0 + (lx1 - lx0) * t0, y), (rx0 + (rx1 - rx0) * t0, y)]), fill=steel, width=2 * SS)
        y += 34
        flip = not flip
    # head: a dark frame with a lip, lamps set in it
    d.polygon(s(head_corners(16)), fill=(30, 32, 40, 255))
    d.polygon(s(head_corners(11)), fill=(16, 17, 22, 255))
    d.line(s(head_corners(16) + head_corners(16)[:1]), fill=lit, width=2 * SS)
    # bracket from mast to head
    d.polygon(s([(CX - 14, top), (CX + 14, top), (CX + 8, CY + 40), (CX - 8, CY + 40)]), fill=steel)
    for x, y in lamp_centres():
        r = LAMP_R
        d.ellipse([(x - r) * SS, (y - r) * SS, (x + r) * SS, (y + r) * SS], fill=(44, 46, 54, 255))
        d.ellipse([(x - r * 0.55) * SS, (y - r * 0.7) * SS, (x - r * 0.05) * SS, (y - r * 0.2) * SS], fill=(78, 80, 90, 255))
    return img.resize((W, H), Image.LANCZOS)


def glow(seed: int = 3) -> Image.Image:
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:H, 0:W].astype(float)
    hdr = np.zeros((H, W))
    for x, y in lamp_centres():
        disk = np.clip(LAMP_R + 0.5 - np.hypot(xx - x, yy - y), 0, 1)   # anti-aliased disk
        hdr += disk * rng.uniform(0.85, 1.1)
    hdr *= 6.0  # far brighter than white: the camera clips it

    # bloom: several widths of glow, as a lens and sensor spread a very bright light
    halo = (gaussian_filter(hdr, 1.4) * 0.22 + gaussian_filter(hdr, 5) * 0.20 + gaussian_filter(hdr, 16) * 0.24
            + gaussian_filter(hdr, 45) * 0.30 + gaussian_filter(hdr, 120) * 0.26)
    # one thin horizontal streak through the head (all its light gathered on
    # one line, as an anamorphic lens draws it), fading out sideways
    line = np.zeros_like(hdr)
    line[CY, :] = hdr.sum(axis=0)
    streak = (gaussian_filter(line, sigma=(3.5, 140)) * 0.010 + gaussian_filter(line, sigma=(1.5, 320)) * 0.006)
    streak *= np.exp(-((xx - CX) / 240) ** 2)
    # haze lit below the head, widening toward the ground
    t = np.clip((yy - CY) / (H - CY), 0, 1)
    width = 60 + 260 * t
    cone = np.exp(-((xx - CX + 90 * t) / width) ** 2) * (yy > CY) * (1 - t) ** 1.4
    cone = gaussian_filter(cone, 20) * 0.16

    core = np.clip(hdr, 0, None)
    cool = np.array([0.90, 0.95, 1.0])          # LED floodlights read slightly cool
    warm = np.array([1.0, 0.95, 0.86])
    # glow falls off in a circle around the head, so no edge of the image ever shows
    r = np.hypot((xx - CX) / 300.0, (yy - CY) / 340.0)
    window = np.clip(1 - r, 0, 1) ** 1.6
    rgb = (core[..., None] * np.array([1, 1, 1]) + (halo * window)[..., None] * cool + (streak * window)[..., None] * cool
           + (cone * np.clip(1 - r / 1.6, 0, 1) ** 2)[..., None] * warm)
    mapped = 1 - np.exp(-rgb * 1.6)            # filmic roll-off to white
    # fade out well before the canvas edge
    edge = np.clip(np.minimum.reduce([xx, W - 1 - xx, yy, H - 1 - yy]) / 70, 0, 1) ** 2
    mapped *= edge[..., None]
    alpha = mapped.max(axis=2)
    colour = np.where(alpha[..., None] > 1e-4, mapped / np.maximum(alpha[..., None], 1e-4), 0)
    out = np.dstack([np.clip(colour, 0, 1), np.clip(alpha, 0, 1)])
    return Image.fromarray((out * 255).round().astype(np.uint8), "RGBA")


def main() -> None:
    OUT.mkdir(exist_ok=True)
    mast().save(OUT / "flood_mast.webp", "WEBP", quality=86, method=6)
    glow().save(OUT / "flood_glow.webp", "WEBP", quality=82, method=6)
    for name in ("flood_mast.webp", "flood_glow.webp"):
        print(name, round((OUT / name).stat().st_size / 1024), "KB")


if __name__ == "__main__":
    main()
