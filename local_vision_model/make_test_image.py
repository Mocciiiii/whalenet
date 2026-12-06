#!/usr/bin/env python3
"""Generate a simple test PNG using only the standard library."""
import math
import struct
import zlib

W = H = 256
pixels = bytearray()
for y in range(H):
    row = bytearray()
    for x in range(W):
        if (x - 80) ** 2 + (y - 128) ** 2 < 55 ** 2:
            rgb = (220, 40, 40)      # red circle
        elif 150 <= x <= 220 and 40 <= y <= 110:
            rgb = (40, 80, 220)      # blue square
        else:
            rgb = (245, 245, 240)    # off-white background
        row.extend(rgb)
    pixels.append(0)  # filter type
    pixels.extend(row)


def chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


png = b"\x89PNG\r\n\x1a\n"
png += chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
png += chunk(b"IDAT", zlib.compress(bytes(pixels), 9))
png += chunk(b"IEND", b"")

from pathlib import Path

out_path = Path(__file__).with_name("test_image.png")
out_path.write_bytes(png)
print(f"wrote {out_path}")
