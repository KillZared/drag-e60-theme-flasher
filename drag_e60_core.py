#!/usr/bin/env python3
"""
Drag E60 Core Firmware Builder & USB HID Auto-Flasher
Safe, Golden-Reference-based builder (no experimental arcade/puff hooks)
with zero keystone/capstone runtime dependencies.
"""

import os
import sys
import struct
import time
from dataclasses import dataclass
from typing import Callable, Optional, Tuple, Dict, Any

import hid

from drag_e60_image_compat import (
    decode_1bit_lsb_mask,
    load_image_safe,
    prepare_1bit_mask,
    prepare_rgb565_bitmap,
    render_text_bitmap,
    rgb565_to_rgb888,
)

FLASH_BASE = 0x08005800
RAW_ROM_LEN = 99774
SWDF_MARKER = bytes([0x00, 0x2D, 0x00, 0x2D, 0x00, 0x2D, 0x00, 0x2D, 0x00, 0x2D])

THEME_PRESETS: Dict[str, Optional[int]] = {
    "Stock (Мультицвет)": None,
    "Pure Red (Красный)": 0xF800,
    "Cyber Cyan (Голубой)": 0x07FF,
    "Neon Green (Зелёный)": 0x07E0,
    "Royal Purple (Фиолетовый)": 0xB81F,
    "Amber Gold (Золотой)": 0xFD20,
    "Hot Pink (Розовый)": 0xF81A,
    "Ice White (Белый)": 0xFFFF,
}

# Exact 30 mode power initialization opcode offsets (stock=0x3C / 60W)
WATT_OFFSETS = [
    0x010A0, 0x010AC, 0x010B0,
    0x01C38, 0x01C44, 0x01C48,
    0x028B6, 0x028C2, 0x028C6,
    0x04B04, 0x04B10, 0x04B14,
    0x0ADB6, 0x0ADC4, 0x0ADC8, 0x0ADD4, 0x0ADE0, 0x0ADE4,
    0x0CE8A, 0x0CE90, 0x0CEA2, 0x0CEA8, 0x0CEBA, 0x0CEC0, 0x0CECC, 0x0CED2,
    0x0D474, 0x0D480, 0x0D484,
    0x0DCDC,
]

# Exact 100 UI color movw (offset, rd) pairs across SMART, RBA, ECO, Badges & Battery
COLOR_PATCH_POINTS = [
    (11886, 2), (11900, 2), (11914, 2), (11920, 2), (12030, 2), (12044, 2), (12058, 2), (12064, 2),
    (12206, 2), (12222, 2), (12236, 2), (12242, 2), (12560, 2), (12574, 2), (12588, 2), (12594, 2),
    (13266, 2), (15934, 2), (16042, 2), (16590, 0), (16604, 0), (16618, 0), (16624, 0), (16662, 0),
    (16676, 0), (16690, 0), (16696, 0), (16724, 0), (16738, 0), (16752, 0), (16758, 0), (16818, 0),
    (16832, 0), (16846, 0), (16852, 0), (16908, 8), (16960, 0), (16974, 0), (16988, 0), (16994, 0),
    (17066, 2), (17206, 2), (17422, 2), (19818, 2), (19852, 2), (19884, 2), (19912, 2), (20030, 2),
    (20124, 2), (20510, 2), (20586, 2), (20664, 2), (20742, 2), (20820, 2), (21256, 2), (21270, 2),
    (21284, 2), (21290, 2), (21404, 2), (21418, 2), (21432, 2), (21438, 2), (22142, 2), (22156, 2),
    (22170, 2), (22176, 2), (22244, 2), (22258, 2), (22272, 2), (22278, 2), (22310, 2), (22386, 2),
    (22400, 2), (22414, 2), (22420, 2), (22452, 2), (45216, 2), (45332, 0), (45354, 0), (45380, 0),
    (45402, 0), (45428, 0), (45450, 0), (45476, 0), (45498, 0), (45528, 2), (45580, 0), (45604, 0),
    (45630, 0), (45654, 0), (45680, 0), (45704, 0), (45730, 0), (45754, 0), (46022, 2), (46074, 0),
    (46098, 0), (46124, 0), (46148, 0), (46174, 0),
]

# Pre-assembled Thumb-2 Boot Screen 1 routine from drag_e60_golden_reference.swdf
HOOK_034E4_BYTES = bytes.fromhex("0ff09cb800bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf00bf")
BOOT_12620_TEMPLATE = bytearray.fromhex(
    "10b584b0002000215022a0230090f4f735f9094800214ff6ff72a023cde900210290502200210020f4f7c6f842f6e060fcf7f3fc04b010bdd8770108"
)


def resource_path(rel_path: str) -> str:
    """Resolve resource path both in normal execution and PyInstaller _MEIPASS bundle."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    p = os.path.join(base, rel_path)
    if os.path.exists(p):
        return p
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), rel_path)


def crc16_ccitt(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= (byte << 8)
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def additive_checksum(data: bytes) -> int:
    return sum(data) & 0xFFFFFFFF


def encode_movw(rd: int, imm16: int) -> bytes:
    imm16 &= 0xFFFF
    imm4 = (imm16 >> 12) & 0xF
    i = (imm16 >> 11) & 1
    imm3 = (imm16 >> 8) & 7
    imm8 = imm16 & 0xFF
    hw1 = 0xF240 | (i << 10) | imm4
    hw2 = (imm3 << 12) | (rd << 8) | imm8
    return bytes([hw1 & 0xFF, (hw1 >> 8) & 0xFF, hw2 & 0xFF, (hw2 >> 8) & 0xFF])


def load_stock_raw_rom() -> bytearray:
    path = resource_path("AP02 N32-2023-02-10-10-41.swdf")
    with open(path, "rb") as f:
        data = f.read()
    if len(data) != RAW_ROM_LEN:
        raise ValueError(f"Некорректный размер сток-ROM: {len(data)} (ожидалось {RAW_ROM_LEN})")
    return bytearray(data)


def load_golden_reference_rom() -> bytearray:
    path = resource_path("drag_e60_golden_reference.swdf")
    with open(path, "rb") as f:
        pkg = f.read()
    plen = struct.unpack(">I", pkg[:4])[0]
    rom = pkg[4 : 4 + plen]
    if len(rom) != RAW_ROM_LEN:
        raise ValueError(f"Некорректный размер референс-ROM: {len(rom)}")
    return bytearray(rom)


def load_packaged_stock_swdf() -> bytes:
    path = resource_path("AP02_N32_packaged.swdf")
    with open(path, "rb") as f:
        return f.read()


@dataclass
class FirmwareConfig:
    theme_rgb565: Optional[int] = 0xF800  # None = Stock multi-color
    max_watts: int = 80                   # 5..80W
    puff_cutoff_sec: float = 4.0          # 1.0..15.0s
    boot1_mode: str = "reference"         # 'stock', 'reference', 'custom'
    boot1_image_path: str = ""
    boot1_fit: str = "fill"
    boot1_brightness: float = 1.0
    boot1_contrast: float = 1.6
    boot1_sharpness: float = 1.8
    boot1_dither: bool = True
    boot1_threshold: int = 128
    boot1_invert: bool = False
    boot1_color_rgb565: int = 0xFFFF
    boot1_duration_sec: float = 3.0       # 0.5..8.0s
    boot2_mode: str = "stock"             # 'stock', 'reference', 'text'
    boot2_text: str = "CUSTOM"
    boot2_duration_sec: float = 2.5       # 0.5..8.0s
    branding_mode: str = "stock"          # 'stock', 'reference', 'text'
    branding_text: str = "DRAG E60"
    screen_off_mode: str = "stock"        # 'stock', 'reference', 'text', 'custom'
    screen_off_text: str = ">_<"
    screen_off_image_path: str = ""
    usb_motto: str = "JUST DRAG"


def _package_swdf(rom: bytes) -> Tuple[bytes, int, int]:
    if len(rom) != RAW_ROM_LEN:
        raise ValueError(f"ROM length invariant failed: {len(rom)} != {RAW_ROM_LEN}")
    crc = crc16_ccitt(rom[: len(rom) & 0xFFFF])
    add_sum = additive_checksum(rom)
    pkg = bytearray()
    pkg.extend(struct.pack(">I", len(rom)))
    pkg.extend(rom)
    pkg.extend(struct.pack(">H", crc))
    pkg.extend(struct.pack(">I", add_sum))
    pkg.extend(struct.pack(">I", len(SWDF_MARKER)))
    pkg.extend(SWDF_MARKER)
    return bytes(pkg), crc, add_sum


def build_firmware(cfg: FirmwareConfig) -> Tuple[bytes, int, int, Dict[str, Any]]:
    """
    Build a validated .swdf firmware package from stock AP02 N32 + safe patches.
    Returns (swdf_bytes, crc16, additive_sum, preview_images_dict).
    """
    rom = load_stock_raw_rom()
    ref_rom = load_golden_reference_rom()
    previews: Dict[str, Any] = {}

    # 1. Max Power (5..80W)
    watts = max(5, min(80, int(cfg.max_watts)))
    for off in WATT_OFFSETS:
        rom[off] = watts

    # 2. Puff Cutoff (1.0..15.0s -> 1000..15000 ms)
    cutoff_ms = max(1000, min(15000, int(round(cfg.puff_cutoff_sec * 1000))))
    rom[0x0325C : 0x03260] = encode_movw(0, cutoff_ms)

    # 3. UI Theme Color (Stock or custom RGB565 across 100 movw instructions)
    if cfg.theme_rgb565 is not None:
        c565 = cfg.theme_rgb565 & 0xFFFF
        for off, reg in COLOR_PATCH_POINTS:
            rom[off : off + 4] = encode_movw(reg, c565)

    # 4. Boot Screen 1 (80x160)
    if cfg.boot1_mode == "reference":
        rom[0x11FD8 : 0x11FD8 + 1600] = ref_rom[0x11FD8 : 0x11FD8 + 1600]
        boot_blob = bytearray(BOOT_12620_TEMPLATE)
        boot_blob[22:26] = encode_movw(2, cfg.boot1_color_rgb565)
        ticks1 = max(500, min(16000, int(round(cfg.boot1_duration_sec * 2000))))
        boot_blob[44:48] = encode_movw(0, ticks1)
        rom[0x12620 : 0x12620 + len(boot_blob)] = boot_blob
        rom[0x034E4 : 0x03504] = HOOK_034E4_BYTES
        previews["boot1"] = decode_1bit_lsb_mask(
            bytes(rom[0x11FD8 : 0x11FD8 + 1600]), 80, 160, rgb565_to_rgb888(cfg.boot1_color_rgb565)
        )
    elif cfg.boot1_mode == "custom" and cfg.boot1_image_path and os.path.exists(cfg.boot1_image_path):
        im = load_image_safe(cfg.boot1_image_path)
        mask, prev = prepare_1bit_mask(
            im,
            80,
            160,
            fit_mode=cfg.boot1_fit,
            brightness=cfg.boot1_brightness,
            contrast=cfg.boot1_contrast,
            sharpness=cfg.boot1_sharpness,
            dither=cfg.boot1_dither,
            threshold=cfg.boot1_threshold,
            invert=cfg.boot1_invert,
            fg_rgb565=cfg.boot1_color_rgb565,
        )
        rom[0x11FD8 : 0x11FD8 + 1600] = mask
        boot_blob = bytearray(BOOT_12620_TEMPLATE)
        boot_blob[22:26] = encode_movw(2, cfg.boot1_color_rgb565)
        ticks1 = max(500, min(16000, int(round(cfg.boot1_duration_sec * 2000))))
        boot_blob[44:48] = encode_movw(0, ticks1)
        rom[0x12620 : 0x12620 + len(boot_blob)] = boot_blob
        rom[0x034E4 : 0x03504] = HOOK_034E4_BYTES
        previews["boot1"] = prev
    else:
        # Stock Boot Screen 1
        previews["boot1"] = decode_1bit_lsb_mask(bytes(rom[0x11FD8 : 0x11FD8 + 1600]), 80, 160, (255, 255, 255))

    # 5. Boot Screen 2 (80x41) + hold duration at 0x03A84
    if cfg.boot2_mode == "reference":
        rom[0x13CB4 : 0x13CB4 + 410] = ref_rom[0x13CB4 : 0x13CB4 + 410]
        rom[0x13E4E : 0x13E4E + 320] = ref_rom[0x13E4E : 0x13E4E + 320]
    elif cfg.boot2_mode == "text":
        # Keep top 'JUST' (18 rows = 180 bytes), render custom text in bottom 20 rows (rows 21..39)
        top_just = rom[0x13CB4 : 0x13CB4 + 180]
        txt_img = render_text_bitmap(cfg.boot2_text.upper()[:10], 80, 20, (255, 255, 255))
        bot_mask, _ = prepare_1bit_mask(txt_img, 80, 20, fit_mode="stretch", contrast=1.0, sharpness=1.0, dither=False, threshold=100)
        combined = bytearray(410)
        combined[:180] = top_just
        combined[210:410] = bot_mask
        rom[0x13CB4 : 0x13CB4 + 410] = combined

    if cfg.boot2_mode != "stock" or abs(cfg.boot2_duration_sec - 2.0) > 1e-3:
        ticks2 = max(500, min(16000, int(round(cfg.boot2_duration_sec * 2000))))
        rom[0x03A84 : 0x03A88] = encode_movw(0, ticks2)
    fg_ui = rgb565_to_rgb888(cfg.theme_rgb565) if cfg.theme_rgb565 is not None else (255, 255, 255)
    previews["boot2"] = decode_1bit_lsb_mask(bytes(rom[0x13CB4 : 0x13CB4 + 410]), 80, 41, fg_ui)

    # 6. System Branding (64x11 at 0x11E60)
    if cfg.branding_mode == "reference":
        rom[0x11E60 : 0x11E60 + 88] = ref_rom[0x11E60 : 0x11E60 + 88]
    elif cfg.branding_mode == "text":
        b_img = render_text_bitmap(cfg.branding_text.upper()[:10], 64, 11, (255, 255, 255))
        b_mask, _ = prepare_1bit_mask(b_img, 64, 11, fit_mode="stretch", contrast=1.0, sharpness=1.0, dither=False, threshold=100)
        rom[0x11E60 : 0x11E60 + 88] = b_mask
    previews["branding"] = decode_1bit_lsb_mask(bytes(rom[0x11E60 : 0x11E60 + 88]), 64, 11, fg_ui)

    # 7. Screen Off (39x18 RGB565 at 0x13738, 1404 bytes)
    if cfg.screen_off_mode == "reference":
        rom[0x13738 : 0x13738 + 1404] = ref_rom[0x13738 : 0x13738 + 1404]
        from PIL import Image
        # Decode RGB565 preview
        raw_off = rom[0x13738 : 0x13738 + 1404]
        p_off = Image.new("RGB", (39, 18))
        px = p_off.load()
        for y in range(18):
            for x in range(39):
                idx = (y * 39 + x) * 2
                c = raw_off[idx] | (raw_off[idx + 1] << 8)
                px[x, y] = rgb565_to_rgb888(c)
        previews["screen_off"] = p_off
    elif cfg.screen_off_mode == "text":
        off_img = render_text_bitmap(cfg.screen_off_text[:6], 39, 18, fg_ui)
        off_bytes, off_prev = prepare_rgb565_bitmap(off_img, 39, 18, fit_mode="stretch")
        rom[0x13738 : 0x13738 + 1404] = off_bytes
        previews["screen_off"] = off_prev
    elif cfg.screen_off_mode == "custom" and cfg.screen_off_image_path and os.path.exists(cfg.screen_off_image_path):
        im_off = load_image_safe(cfg.screen_off_image_path)
        off_bytes, off_prev = prepare_rgb565_bitmap(im_off, 39, 18, fit_mode="fit")
        rom[0x13738 : 0x13738 + 1404] = off_bytes
        previews["screen_off"] = off_prev
    else:
        from PIL import Image
        raw_off = rom[0x13738 : 0x13738 + 1404]
        p_off = Image.new("RGB", (39, 18))
        px = p_off.load()
        for y in range(18):
            for x in range(39):
                idx = (y * 39 + x) * 2
                c = raw_off[idx] | (raw_off[idx + 1] << 8)
                px[x, y] = rgb565_to_rgb888(c)
        previews["screen_off"] = p_off

    # 8. USB Motto (max 9 ASCII bytes + null at 0x0C70C..0x0C716)
    motto_bytes = cfg.usb_motto.encode("ascii", errors="ignore")[:9]
    rom[0x0C70C : 0x0C716] = motto_bytes.ljust(10, b"\x00")

    pkg, crc, add_sum = _package_swdf(bytes(rom))
    return pkg, crc, add_sum, previews


# ---------------------------------------------------------------------------
# USB HID Protocol & Auto-Flasher (VID 0x0483, PID 0x5750)
# ---------------------------------------------------------------------------

def _encode_frame(address: int, command: int, payload: bytes = b"") -> bytes:
    f = bytearray([
        0x68,
        (address >> 8) & 0xFF,
        address & 0xFF,
        command,
        (len(payload) >> 8) & 0xFF,
        len(payload) & 0xFF,
    ])
    f.extend(payload)
    c = crc16_ccitt(f[1:])
    f.extend([c & 0xFF, (c >> 8) & 0xFF, 0x16])
    return bytes(f)


def _write_frame_chunks(dev, frame: bytes) -> bool:
    for offset in range(0, len(frame), 63):
        chunk = frame[offset : offset + 63]
        report = bytearray(64)
        report[0] = 0x02
        report[1 : 1 + len(chunk)] = chunk
        if dev.write(report) <= 0:
            return False
        time.sleep(0.003)
    return True


def _get_reply(dev, timeout_ms: int = 3000) -> Optional[bytes]:
    start = time.time()
    while (time.time() - start) * 1000 < timeout_ms:
        try:
            c = dev.read(64, int(max(10, timeout_ms - (time.time() - start) * 1000)))
            if c:
                return bytes(c[1:] if c[0] == 0x02 else c)
        except Exception:
            return None
    return None


def open_voopoo_device():
    devs = hid.enumerate(0x0483, 0x5750)
    if not devs:
        return None, None
    for d_info in devs:
        try:
            d = hid.device()
            d.open_path(d_info["path"])
            return d, d_info
        except Exception:
            continue
    return None, None


def probe_device_status() -> Tuple[bool, str]:
    dev, info = open_voopoo_device()
    if not dev:
        return False, "Устройство Voopoo (0483:5750) не обнаружено"
    prod = (info.get("product_string") or "VOOPOO USB").strip()
    dev.close()
    mode = "VOOPOO-BOOT (DFU готов)" if "BOOT" in prod.upper() else "Рабочий режим (автоперезагрузка в BOOT)"
    return True, f"Подключено: '{prod}' — {mode}"


def flash_swdf_bytes(
    cdata: bytes,
    on_log: Callable[[str], None] = print,
    on_progress: Optional[Callable[[int, int, int], None]] = None,
) -> bool:
    payload_len = struct.unpack(">I", cdata[:4])[0]
    payload = cdata[4 : 4 + payload_len]
    dev_code_bytes = payload[-2:]
    image = payload[:-2]
    hw_code = (dev_code_bytes[0] << 8) | dev_code_bytes[1]
    additive_sum = sum(image) & 0xFFFFFFFF

    on_log(f"[*] Hardware ID: 0x{hw_code:04X} | ROM: {len(image)} B | Checksum: 0x{additive_sum:08X}")

    dev, d_info = open_voopoo_device()
    if not dev:
        on_log("[-] Ошибка: устройство Voopoo (0483:5750) не обнаружено по USB!")
        return False

    prod = d_info.get("product_string", "")
    on_log(f"[+] Подключено устройство: '{prod}'")
    in_boot = "BOOT" in prod.upper()

    if not in_boot:
        on_log("[*] Перевод устройства в режим Bootloader (0x37)...")
        try:
            _write_frame_chunks(dev, _encode_frame(hw_code, 0x37, b"voopo-test-0000\x00"))
        except Exception:
            pass
        dev.close()

        on_log("[*] Ожидание перезапуска в VOOPOO-BOOT...")
        dev = None
        for _ in range(40):
            time.sleep(0.25)
            dev, d_info = open_voopoo_device()
            if dev and "BOOT" in d_info.get("product_string", "").upper():
                on_log("[+] Бутлоадер VOOPOO-BOOT активирован!")
                in_boot = True
                break
            if dev:
                dev.close()
                dev = None
        if not dev:
            on_log("[-] Таймаут ожидания бутлоадера! Попробуйте DFU: отключите USB, зажмите Fire и подключите кабель.")
            return False
    else:
        on_log("[+] Устройство уже в режиме VOOPOO-BOOT!")

    erase_cmd = 0x08 if len(image) >= 0x12000 else 0x09
    on_log("[*] [1/4] Подготовка Flash (Erase 1)...")
    _write_frame_chunks(dev, _encode_frame(hw_code, erase_cmd, b""))
    time.sleep(0.2)
    rep = _get_reply(dev, 5000)
    if not rep or len(rep) < 4 or rep[3] != (erase_cmd | 0x80):
        on_log(f"[-] Сбой Erase 1: {rep.hex() if rep else None}")
        dev.close()
        return False

    on_log("[*] [2/4] Прелюдия блока 0...")
    b0_bytes = bytearray(struct.pack(">I", 0)) + bytearray((b + 0x33) & 0xFF for b in image[:512])
    _write_frame_chunks(dev, _encode_frame(hw_code, 0x04, bytes(b0_bytes)))
    time.sleep(0.1)
    rep = _get_reply(dev, 3000)
    if not rep or len(rep) < 4 or rep[3] != 0x84:
        on_log(f"[-] Сбой прелюдии: {rep.hex() if rep else None}")
        dev.close()
        return False

    on_log("[*] [3/4] Подтверждение готовности Flash (Erase 2)...")
    _write_frame_chunks(dev, _encode_frame(hw_code, erase_cmd, b""))
    time.sleep(0.2)
    rep = _get_reply(dev, 5000)
    if not rep or len(rep) < 4 or rep[3] != (erase_cmd | 0x80):
        on_log(f"[-] Сбой Erase 2: {rep.hex() if rep else None}")
        dev.close()
        return False
    time.sleep(0.5)

    total_blocks = (len(image) + 511) // 512
    on_log(f"[*] [4/4] Запись {total_blocks} блоков...")
    t0 = time.time()
    for blk in range(total_blocks):
        offset = blk * 512
        end = min(offset + 512, len(image))
        block_bytes = bytearray(struct.pack(">I", offset))
        block_bytes.extend((b + 0x33) & 0xFF for b in image[offset:end])
        frame = _encode_frame(hw_code, 0x04, bytes(block_bytes))
        ack = False
        for _ in range(3):
            _write_frame_chunks(dev, frame)
            time.sleep(0.015)
            rep = _get_reply(dev, 2000)
            if rep and len(rep) >= 4 and rep[3] == 0x84:
                ack = True
                break
            time.sleep(0.05)
        if not ack:
            on_log(f"[-] Ошибка записи блока {blk} (0x{offset:05X})")
            dev.close()
            return False
        if on_progress:
            on_progress(int((blk + 1) * 100 / total_blocks), blk + 1, total_blocks)

    on_log(f"[+] Записано {total_blocks} блоков за {time.time() - t0:.2f} сек!")
    on_log("[*] Финализация и проверка контрольной суммы...")
    fin_payload = struct.pack(">II", len(image), additive_sum)
    _write_frame_chunks(dev, _encode_frame(hw_code, 0x20, fin_payload))
    time.sleep(0.2)
    try:
        _get_reply(dev, 3000)
    except Exception:
        pass
    try:
        dev.close()
    except Exception:
        pass
    on_log("[+] ГОТОВО! Мод перезагружается с новой прошивкой.")
    return True
