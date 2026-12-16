"""Draw the integration icon: a cooking pot over a small stove flame (original art).

Run (Pillow is a tool-only dependency, not a project one):

    uv run --with pillow python tools/make_icon.py

Writes brand/icon.png (256x256) and brand/icon@2x.png (512x512), transparent
background. The art is drawn at 1024 px and scaled down for smooth edges.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "custom_components" / "kitchen_kiosk" / "brand"

POT = (47, 79, 111, 255)      # slate blue
LID = (111, 143, 175, 255)    # lighter blue, visible on dark themes
FLAME = (255, 152, 0, 255)    # saffron
FLAME_CORE = (255, 213, 79, 255)  # yellow


def draw(size: int = 1024) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 1024

    def p(*xy):
        # Shift up so the art is centred vertically.
        return [(v - (140 if i % 2 else 0)) * s for i, v in enumerate(xy)]

    # Small stove flame under the pot base (pointing up at it).
    d.polygon(p(512, 850, 440, 960, 584, 960), fill=FLAME)
    d.ellipse(p(440, 900, 584, 990), fill=FLAME)
    d.polygon(p(512, 905, 485, 960, 539, 960), fill=FLAME_CORE)
    d.ellipse(p(485, 935, 539, 980), fill=FLAME_CORE)

    # Lid and knob.
    d.rounded_rectangle(p(170, 340, 854, 420), radius=40 * s, fill=LID)
    d.ellipse(p(472, 296, 552, 376), fill=LID)

    # Pot body and side handles.
    d.rounded_rectangle(p(210, 420, 814, 840), radius=90 * s, fill=POT)
    d.rounded_rectangle(p(90, 500, 230, 570), radius=35 * s, fill=POT)
    d.rounded_rectangle(p(794, 500, 934, 570), radius=35 * s, fill=POT)
    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    base = draw()
    for name, px in (("icon.png", 256), ("icon@2x.png", 512)):
        base.resize((px, px), Image.LANCZOS).save(OUT / name, optimize=True)
        print(f"wrote {OUT / name} ({px}x{px})")


if __name__ == "__main__":
    main()
