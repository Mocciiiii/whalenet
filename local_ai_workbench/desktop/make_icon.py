#!/usr/bin/env python3
"""Generate the JingWang desktop icon (PNG + multi-size ICO)."""
from pathlib import Path
from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent
S = 512
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)

# rounded dark tile
d.rounded_rectangle((24, 24, S - 24, S - 24), radius=112, fill=(11, 18, 26, 255),
                    outline=(37, 99, 235, 255), width=10)

# water spout
d.ellipse((250, 72, 272, 132), fill=(96, 165, 250, 255))
d.ellipse((226, 96, 246, 136), fill=(96, 165, 250, 220))
d.ellipse((276, 92, 296, 132), fill=(96, 165, 250, 220))

# whale body
d.ellipse((96, 176, 410, 392), fill=(59, 130, 246, 255))
# belly
d.ellipse((128, 270, 380, 388), fill=(147, 197, 253, 255))
# tail
d.polygon([(350, 275), (452, 205), (430, 292), (462, 330), (352, 318)], fill=(37, 99, 235, 255))
# fin
d.polygon([(210, 300), (250, 362), (286, 302)], fill=(29, 78, 216, 255))
# eye
d.ellipse((164, 244, 184, 264), fill=(15, 23, 42, 255))
d.ellipse((170, 248, 176, 254), fill=(255, 255, 255, 255))
# smile
d.arc((150, 262, 232, 320), start=10, end=100, fill=(15, 23, 42, 255), width=7)

img.save(OUT / "icon.png")
img.save(OUT / "icon.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("wrote", OUT / "icon.ico", "and icon.png")
