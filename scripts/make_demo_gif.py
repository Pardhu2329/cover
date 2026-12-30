"""Build docs/screenshots/demo.gif from the four UI screenshots (requires Pillow).

Run from project root:  python scripts/make_demo_gif.py
"""
from __future__ import annotations

import os

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOTS = os.path.join(ROOT, "docs", "screenshots")
ORDER = [("dashboard.png", 2600), ("reviews.png", 2600), ("deadline.png", 2600), ("policies.png", 2600)]


def main() -> None:
    frames = []
    for name, _ in ORDER:
        with Image.open(os.path.join(SHOTS, name)) as im:
            im = im.convert("RGB")
            width = 1200
            height = round(im.height * width / im.width)
            im = im.resize((width, height), Image.LANCZOS)
            frames.append(im.convert("P", palette=Image.ADAPTIVE, colors=128))
    out = os.path.join(SHOTS, "demo.gif")
    frames[0].save(
        out,
        save_all=True,
        append_images=frames[1:],
        duration=[d for _, d in ORDER],
        loop=0,
        optimize=True,
        disposal=2,
    )
    print(f"wrote {out} ({os.path.getsize(out) // 1024} KB, {len(frames)} frames)")


if __name__ == "__main__":
    main()
