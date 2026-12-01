#!/usr/bin/env python3
"""
Drag E60 Image Compatibility & Preview Engine
Converts any PNG/JPG/WEBP/BMP/GIF image into hardware-accurate
1-bit LSB-first masks or 16-bit RGB565 bitmaps for Voopoo Drag E60,
with automatic aspect handling, dithering, contrast/brightness/sharpness
tuning, and live RGB preview generation.
"""

import os
from typing import Tuple, Optional
from PIL import Image, ImageEnhance, ImageOps, ImageDraw, ImageFont


def rgb888_to_rgb565(r: int, g: int, b: int) -> int:
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


def rgb565_to_rgb888(c: int) -> Tuple[int, int, int]:
    r = (((c >> 11) & 0x1F) * 255 + 15) // 31
    g = (((c >> 5) & 0x3F) * 255 + 31) // 63
    b = ((c & 0x1F) * 255 + 15) // 31
    return (r, g, b)


def hex_to_rgb565(hex_color: str) -> int:
    s = hex_color.strip().lstrip("#")
    if len(s) != 6:
        raise ValueError(f"Invalid hex color: {hex_color}")
    r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    return rgb888_to_rgb565(r, g, b)


def rgb565_to_hex(c: int) -> str:
    r, g, b = rgb565_to_rgb888(c)
    return f"#{r:02X}{g:02X}{b:02X}"


def load_image_safe(path: str) -> Image.Image:
    """Load any supported image format and composite transparency onto black."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"Файл не найден: {path}")
    im = Image.open(path)
    # Use first frame if animated GIF/WEBP
    try:
        im.seek(0)
    except Exception:
        pass
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
        im = Image.alpha_composite(bg, rgba).convert("RGB")
    else:
        im = im.convert("RGB")
    return im


def fit_image_to_screen(
    im: Image.Image,
    target_w: int,
    target_h: int,
    fit_mode: str = "fill",
) -> Image.Image:
    """
    Resize/crop image to exact (target_w, target_h) without distortion errors.
    fit_mode:
      - 'fill': aspect-preserving center crop (fills entire screen)
      - 'fit': aspect-preserving letterbox on black background
      - 'stretch': direct resize to (target_w, target_h)
    """
    if fit_mode == "stretch":
        return im.resize((target_w, target_h), Image.Resampling.LANCZOS)
    if fit_mode == "fit":
        contained = ImageOps.contain(im, (target_w, target_h), Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", (target_w, target_h), (0, 0, 0))
        ox = (target_w - contained.width) // 2
        oy = (target_h - contained.height) // 2
        canvas.paste(contained, (ox, oy))
        return canvas
    # Default: 'fill'
    return ImageOps.fit(im, (target_w, target_h), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))


def encode_1bit_lsb_mask(bw_img: Image.Image, width: int, height: int) -> bytes:
    """Pack 1-bit image into Drag E60 LSB-first row-major mask."""
    gray = bw_img.convert("L")
    if gray.size != (width, height):
        gray = gray.resize((width, height), Image.Resampling.NEAREST)
    stride = (width + 7) // 8
    out = bytearray(stride * height)
    px = gray.load()
    for y in range(height):
        row_off = y * stride
        for x in range(width):
            if px[x, y] >= 128:
                out[row_off + (x // 8)] |= (1 << (x % 8))
    return bytes(out)


def decode_1bit_lsb_mask(raw: bytes, width: int, height: int, fg_rgb: Tuple[int, int, int] = (255, 255, 255)) -> Image.Image:
    """Decode Drag E60 LSB-first 1-bit mask into an RGB preview image."""
    stride = (width + 7) // 8
    img = Image.new("RGB", (width, height), (0, 0, 0))
    px = img.load()
    for y in range(height):
        row_off = y * stride
        for x in range(width):
            if (raw[row_off + (x // 8)] >> (x % 8)) & 1:
                px[x, y] = fg_rgb
    return img


def prepare_1bit_mask(
    im: Image.Image,
    width: int,
    height: int,
    fit_mode: str = "fill",
    brightness: float = 1.0,
    contrast: float = 1.5,
    sharpness: float = 1.5,
    dither: bool = True,
    threshold: int = 128,
    invert: bool = False,
    fg_rgb565: int = 0xFFFF,
) -> Tuple[bytes, Image.Image]:
    """
    Convert any PIL image into (lsb_mask_bytes, colored_preview_rgb_image).
    """
    fitted = fit_image_to_screen(im, width, height, fit_mode=fit_mode)
    gray = fitted.convert("L")
    if invert:
        gray = ImageOps.invert(gray)
    if abs(brightness - 1.0) > 1e-3:
        gray = ImageEnhance.Brightness(gray).enhance(brightness)
    if abs(contrast - 1.0) > 1e-3:
        gray = ImageEnhance.Contrast(gray).enhance(contrast)
    if abs(sharpness - 1.0) > 1e-3:
        gray = ImageEnhance.Sharpness(gray).enhance(sharpness)

    if dither:
        bw = gray.convert("1", dither=Image.Dither.FLOYDSTEINBERG)
    else:
        bw = gray.point(lambda v: 255 if v >= threshold else 0, mode="1")

    mask = encode_1bit_lsb_mask(bw, width, height)
    preview = decode_1bit_lsb_mask(mask, width, height, fg_rgb=rgb565_to_rgb888(fg_rgb565))
    return mask, preview


def prepare_rgb565_bitmap(
    im: Image.Image,
    width: int,
    height: int,
    fit_mode: str = "fit",
    brightness: float = 1.0,
    contrast: float = 1.0,
    sharpness: float = 1.0,
    invert: bool = False,
) -> Tuple[bytes, Image.Image]:
    """Convert any PIL image into (little_endian_rgb565_bytes, preview_rgb_image)."""
    fitted = fit_image_to_screen(im, width, height, fit_mode=fit_mode).convert("RGB")
    if invert:
        fitted = ImageOps.invert(fitted)
    if abs(brightness - 1.0) > 1e-3:
        fitted = ImageEnhance.Brightness(fitted).enhance(brightness)
    if abs(contrast - 1.0) > 1e-3:
        fitted = ImageEnhance.Contrast(fitted).enhance(contrast)
    if abs(sharpness - 1.0) > 1e-3:
        fitted = ImageEnhance.Sharpness(fitted).enhance(sharpness)

    out = bytearray(width * height * 2)
    preview = Image.new("RGB", (width, height), (0, 0, 0))
    src_px = fitted.load()
    dst_px = preview.load()
    idx = 0
    for y in range(height):
        for x in range(width):
            r, g, b = src_px[x, y]
            c = rgb888_to_rgb565(r, g, b)
            out[idx] = c & 0xFF
            out[idx + 1] = (c >> 8) & 0xFF
            idx += 2
            dst_px[x, y] = rgb565_to_rgb888(c)
    return bytes(out), preview


def _find_bold_font(size: int) -> ImageFont.ImageFont:
    candidates = [
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\consolab.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arial.ttf",
    ]
    for p in candidates:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def render_text_bitmap(
    text: str,
    width: int,
    height: int,
    fg_rgb: Tuple[int, int, int] = (255, 255, 255),
) -> Image.Image:
    """Render centered, auto-sized crisp text onto a black (width, height) RGB image."""
    clean_text = (text or " ").strip() or " "
    img = Image.new("RGB", (width, height), (0, 0, 0))
    draw = ImageDraw.Draw(img)

    best_font = ImageFont.load_default()
    for sz in range(max(8, height), 6, -1):
        font = _find_bold_font(sz)
        bbox = draw.textbbox((0, 0), clean_text, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        if tw <= width - 2 and th <= height - 2:
            best_font = font
            break

    bbox = draw.textbbox((0, 0), clean_text, font=best_font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    x = (width - tw) // 2 - bbox[0]
    y = (height - th) // 2 - bbox[1]
    draw.text((x, y), clean_text, fill=fg_rgb, font=best_font)
    return img
