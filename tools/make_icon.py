"""Draw the integration icon: a cooking pot with a small flame (original art).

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
LID = (30, 54, 79, 255)       # darker blue
FLAME = (255, 152, 0, 255)    # saffron
FLAME_CORE = (255, 213, 79, 255)  # yellow


def draw(size: int = 1024) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 1024

    def p(*xy):
        return [v * s for v in xy]

    # Flame above the pot: a teardrop built from a circle and a pointed top.
    d.polygon(p(512, 70, 410, 230, 614, 230), fill=FLAME)
    d.ellipse(p(400, 150, 624, 374), fill=FLAME)
    d.polygon(p(512, 190, 462, 285, 562, 285), fill=FLAME_CORE)
    d.ellipse(p(452, 240, 572, 360), fill=FLAME_CORE)

    # Lid and knob.
    d.rounded_rectangle(p(170, 440, 854, 520), radius=40 * s, fill=LID)
    d.ellipse(p(472, 396, 552, 476), fill=LID)

    # Pot body and side handles.
    d.rounded_rectangle(p(210, 520, 814, 880), radius=90 * s, fill=POT)
    d.rounded_rectangle(p(90, 580, 230, 650), radius=35 * s, fill=POT)
    d.rounded_rectangle(p(794, 580, 934, 650), radius=35 * s, fill=POT)
    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    base = draw()
    for name, px in (("icon.png", 256), ("icon@2x.png", 512)):
        base.resize((px, px), Image.LANCZOS).save(OUT / name, optimize=True)
        print(f"wrote {OUT / name} ({px}x{px})")


if __name__ == "__main__":
    main()
