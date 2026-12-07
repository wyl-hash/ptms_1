# -*- coding: utf-8 -*-
"""生成 PWA 图标（纯标准库，不依赖 Pillow）。

用法：python tools/make_icons.py
输出到 static/icons/：icon-192.png、icon-512.png、icon-maskable-512.png、apple-touch-icon.png
"""

import math
import os
import struct
import zlib

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(BASE_DIR, "static", "icons")

BG = (142, 156, 138)      # 莫兰迪绿 #8E9C8A
CHECK = (255, 255, 255)   # 白色对勾


def _dist_to_segment(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / float(dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _inside_rounded(x, y, left, top, right, bottom, radius):
    if x < left or x > right or y < top or y > bottom:
        return False
    cx = min(max(x, left + radius), right - radius)
    cy = min(max(y, top + radius), bottom - radius)
    return (x - cx) ** 2 + (y - cy) ** 2 <= radius ** 2


def render(size, margin_ratio, radius_ratio, check_scale):
    pixels = bytearray(size * size * 4)
    left = top = margin_ratio * size
    right = bottom = size - margin_ratio * size
    radius = radius_ratio * size

    # 对勾三个点（按画布比例）
    ax, ay = 0.30 * size, 0.53 * size
    bx, by = 0.45 * size, 0.68 * size
    cx, cy = 0.72 * size, 0.37 * size
    thickness = 0.095 * size * check_scale

    for y in range(size):
        for x in range(size):
            idx = (y * size + x) * 4
            if not _inside_rounded(x + 0.5, y + 0.5, left, top, right, bottom, radius):
                pixels[idx:idx + 4] = b"\x00\x00\x00\x00"
                continue
            d = min(
                _dist_to_segment(x + 0.5, y + 0.5, ax, ay, bx, by),
                _dist_to_segment(x + 0.5, y + 0.5, bx, by, cx, cy),
            )
            color = CHECK if d <= thickness / 2.0 else BG
            pixels[idx:idx + 3] = bytes(color)
            pixels[idx + 3] = 255
    return pixels


def write_png(path, pixels, width, height):
    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)  # filter type: None
        raw.extend(pixels[y * stride:(y + 1) * stride])

    def chunk(tag, data):
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)

    targets = [
        ("icon-192.png", 192, 0.06, 0.22, 1.0),
        ("icon-512.png", 512, 0.06, 0.22, 1.0),
        ("icon-maskable-512.png", 512, 0.0, 0.0, 0.85),
        ("apple-touch-icon.png", 180, 0.0, 0.0, 0.9),
    ]

    for name, size, margin, radius, scale in targets:
        pixels = render(size, margin, radius, scale)
        path = os.path.join(OUT_DIR, name)
        write_png(path, pixels, size, size)
        print("生成", path, os.path.getsize(path), "字节")


if __name__ == "__main__":
    main()
