#!/usr/bin/env python3
"""
Voopoo Drag E60 — Theme & Auto-Flasher Studio (GUI)
Safe community customizer & USB HID flasher based on AP02 N32 & Golden Reference.
"""

import os
import threading
import tkinter as tk
from tkinter import ttk, filedialog, colorchooser, messagebox
from PIL import Image, ImageTk

from drag_e60_core import (
    FirmwareConfig,
    THEME_PRESETS,
    build_firmware,
    flash_swdf_bytes,
    load_packaged_stock_swdf,
    probe_device_status,
)
from drag_e60_image_compat import hex_to_rgb565, rgb565_to_hex

BG = "#121318"
PANEL = "#1B1D26"
CARD = "#232633"
FG = "#E8EAF0"
MUTED = "#9AA0B4"
ACCENT = "#E53935"
ACCENT_BLUE = "#3B82F6"
SUCCESS = "#22C55E"


class DragE60StudioApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Voopoo Drag E60 — Theme & Auto-Flasher Studio")
        self.geometry("1040x720")
        self.minsize(960, 660)
        self.configure(bg=BG)

        self._photo_refs = {}
        self._preview_job = None
        self._is_flashing = False

        self._init_vars()
        self._configure_styles()
        self._build_ui()
        self._schedule_preview()
        self._check_usb()

    def _init_vars(self):
        # Theme
        self.var_theme_preset = tk.StringVar(value="Cyber Cyan (Голубой)")
        self.var_custom_rgb565 = tk.IntVar(value=0x07FF)

        # Power & Cutoff
        self.var_max_watts = tk.IntVar(value=80)
        self.var_puff_cutoff = tk.DoubleVar(value=4.0)

        # Boot 1
        self.var_boot1_mode = tk.StringVar(value="stock")
        self.var_boot1_path = tk.StringVar(value="")
        self.var_boot1_fit = tk.StringVar(value="fill")
        self.var_boot1_contrast = tk.DoubleVar(value=1.6)
        self.var_boot1_brightness = tk.DoubleVar(value=1.0)
        self.var_boot1_sharpness = tk.DoubleVar(value=1.8)
        self.var_boot1_dither = tk.BooleanVar(value=True)
        self.var_boot1_threshold = tk.IntVar(value=128)
        self.var_boot1_invert = tk.BooleanVar(value=False)
        self.var_boot1_color_mode = tk.StringVar(value="white")  # white, theme, custom
        self.var_boot1_custom_rgb565 = tk.IntVar(value=0xFFFF)
        self.var_boot1_duration = tk.DoubleVar(value=3.0)

        # Boot 2 & Texts
        self.var_boot2_mode = tk.StringVar(value="stock")
        self.var_boot2_text = tk.StringVar(value="CUSTOM")
        self.var_boot2_duration = tk.DoubleVar(value=2.0)
        self.var_branding_mode = tk.StringVar(value="stock")
        self.var_branding_text = tk.StringVar(value="DRAG E60")
        self.var_off_mode = tk.StringVar(value="reference")
        self.var_off_text = tk.StringVar(value=">_<")
        self.var_off_path = tk.StringVar(value="")
        self.var_usb_motto = tk.StringVar(value="JUST DRAG")

        # Status
        self.var_usb_status = tk.StringVar(value="Проверка USB...")
        self.var_summary = tk.StringVar(value="")

        # Auto-refresh preview on variable changes
        for v in (
            self.var_theme_preset, self.var_custom_rgb565, self.var_max_watts,
            self.var_puff_cutoff, self.var_boot1_mode, self.var_boot1_path,
            self.var_boot1_fit, self.var_boot1_contrast, self.var_boot1_brightness,
            self.var_boot1_sharpness, self.var_boot1_dither, self.var_boot1_threshold,
            self.var_boot1_invert, self.var_boot1_color_mode, self.var_boot1_custom_rgb565,
            self.var_boot1_duration, self.var_boot2_mode, self.var_boot2_text,
            self.var_boot2_duration, self.var_branding_mode, self.var_branding_text,
            self.var_off_mode, self.var_off_text, self.var_off_path, self.var_usb_motto,
        ):
            v.trace_add("write", lambda *_: self._schedule_preview())

    def _configure_styles(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(".", background=BG, foreground=FG, fieldbackground=CARD, font=("Segoe UI", 9))
        style.configure("TFrame", background=BG)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("Card.TFrame", background=CARD)
        style.configure("TLabel", background=BG, foreground=FG)
        style.configure("Panel.TLabel", background=PANEL, foreground=FG)
        style.configure("Muted.TLabel", background=PANEL, foreground=MUTED, font=("Segoe UI", 8))
        style.configure("Header.TLabel", background=PANEL, foreground=FG, font=("Segoe UI", 11, "bold"))
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=CARD, foreground=MUTED, padding=(14, 7), font=("Segoe UI", 9, "bold"))
        style.map("TNotebook.Tab", background=[("selected", PANEL)], foreground=[("selected", FG)])
        style.configure("Accent.TButton", background=ACCENT, foreground="#FFFFFF", padding=(10, 6), font=("Segoe UI", 9, "bold"))
        style.map("Accent.TButton", background=[("active", "#EF5350")])
        style.configure("Blue.TButton", background=ACCENT_BLUE, foreground="#FFFFFF", padding=(10, 6), font=("Segoe UI", 9, "bold"))
        style.map("Blue.TButton", background=[("active", "#60A5FA")])
        style.configure("TCheckbutton", background=PANEL, foreground=FG)
        style.configure("TRadiobutton", background=PANEL, foreground=FG)

    def _build_ui(self):
        main = ttk.Frame(self)
        main.pack(fill="both", expand=True, padx=10, pady=10)

        # Left Preview Column
        left = ttk.Frame(main, style="Panel.TFrame", width=270)
        left.pack(side="left", fill="y", padx=(0, 10))
        left.pack_propagate(False)
        self._build_preview_panel(left)

        # Right Notebook
        right = ttk.Frame(main)
        right.pack(side="right", fill="both", expand=True)

        nb = ttk.Notebook(right)
        nb.pack(fill="both", expand=True)

        tab_theme = ttk.Frame(nb, style="Panel.TFrame")
        tab_tuning = ttk.Frame(nb, style="Panel.TFrame")
        tab_flash = ttk.Frame(nb, style="Panel.TFrame")
        tab_help = ttk.Frame(nb, style="Panel.TFrame")

        nb.add(tab_theme, text=" 🎨 Тема и Boot-Экран ")
        nb.add(tab_tuning, text=" ⚡ Мощность, Отсечка и Тексты ")
        nb.add(tab_flash, text=" 🔌 Прошивка и Откат ")
        nb.add(tab_help, text=" 📖 Инструкция и DFU ")

        self._build_theme_tab(tab_theme)
        self._build_tuning_tab(tab_tuning)
        self._build_flash_tab(tab_flash)
        self._build_help_tab(tab_help)

    def _build_preview_panel(self, parent):
        ttk.Label(parent, text="Превью экрана Drag E60", style="Header.TLabel").pack(pady=(12, 6))

        bezel = tk.Frame(parent, bg="#07080B", bd=3, relief="ridge")
        bezel.pack(pady=4)
        self.lbl_prev_boot1 = tk.Label(bezel, bg="#000000", width=160, height=320)
        self.lbl_prev_boot1.pack(padx=6, pady=6)

        row_small = ttk.Frame(parent, style="Panel.TFrame")
        row_small.pack(fill="x", padx=12, pady=6)
        self.lbl_prev_boot2 = tk.Label(row_small, bg="#000000")
        self.lbl_prev_boot2.pack(side="top", pady=2)

        row_mini = ttk.Frame(parent, style="Panel.TFrame")
        row_mini.pack(fill="x", padx=12, pady=2)
        self.lbl_prev_brand = tk.Label(row_mini, bg="#000000")
        self.lbl_prev_brand.pack(side="left", padx=4)
        self.lbl_prev_off = tk.Label(row_mini, bg="#000000")
        self.lbl_prev_off.pack(side="right", padx=4)

        ttk.Label(parent, textvariable=self.var_summary, style="Muted.TLabel", justify="center").pack(pady=6, padx=8)

        ttk.Label(parent, text="Быстрые пресеты:", style="Panel.TLabel", font=("Segoe UI", 9, "bold")).pack(pady=(6, 4))
        ttk.Button(parent, text="🔥 Golden Reference (80W Red)", command=self._apply_preset_golden).pack(fill="x", padx=14, pady=2)
        ttk.Button(parent, text="✨ Clean Overdrive (80W Stock)", command=self._apply_preset_clean_80w).pack(fill="x", padx=14, pady=2)
        ttk.Button(parent, text="🏭 Заводской Сток (60W 10s)", command=self._apply_preset_stock).pack(fill="x", padx=14, pady=2)

    def _build_theme_tab(self, parent):
        # Theme Color Section
        sec_col = ttk.LabelFrame(parent, text=" Цвет интерфейса (100 точек ROM: батарея, SMART/RBA/ECO) ", padding=10)
        sec_col.pack(fill="x", padx=12, pady=(12, 8))

        r1 = ttk.Frame(sec_col)
        r1.pack(fill="x")
        ttk.Label(r1, text="Пресет темы:").pack(side="left", padx=(0, 8))
        cb = ttk.Combobox(
            r1,
            textvariable=self.var_theme_preset,
            values=list(THEME_PRESETS.keys()) + ["Свой цвет (Color Picker)"],
            state="readonly",
            width=28,
        )
        cb.pack(side="left", padx=(0, 10))
        ttk.Button(r1, text="Выбрать свой цвет...", command=self._pick_theme_color).pack(side="left")
        self.lbl_theme_swatch = tk.Label(r1, text="  RGB565  ", bg="#FF0000", fg="#FFFFFF", font=("Consolas", 9, "bold"))
        self.lbl_theme_swatch.pack(side="right", padx=4)

        # Boot Screen 1 Section
        sec_b1 = ttk.LabelFrame(parent, text=" Экран загрузки №1 (80×160 OLED) и адаптация картинок ", padding=10)
        sec_b1.pack(fill="both", expand=True, padx=12, pady=8)

        rb_row = ttk.Frame(sec_b1)
        rb_row.pack(fill="x", pady=(0, 8))
        for val, txt in [("stock", "Сток (заводской)"), ("reference", "Eva Art (Reference)"), ("custom", "Своя картинка")]:
            ttk.Radiobutton(rb_row, text=txt, variable=self.var_boot1_mode, value=val).pack(side="left", padx=(0, 14))

        file_row = ttk.Frame(sec_b1)
        file_row.pack(fill="x", pady=4)
        ttk.Label(file_row, text="Файл (PNG/JPG/WEBP/BMP):").pack(side="left")
        ttk.Entry(file_row, textvariable=self.var_boot1_path).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(file_row, text="Обзор...", command=self._browse_boot1).pack(side="right")

        opt_row = ttk.Frame(sec_b1)
        opt_row.pack(fill="x", pady=6)
        ttk.Label(opt_row, text="Режим подгонки:").pack(side="left")
        ttk.Combobox(opt_row, textvariable=self.var_boot1_fit, values=["fill", "fit", "stretch"], state="readonly", width=10).pack(side="left", padx=6)
        ttk.Checkbutton(opt_row, text="Дизеринг (Floyd-Steinberg)", variable=self.var_boot1_dither).pack(side="left", padx=10)
        ttk.Checkbutton(opt_row, text="Инверсия", variable=self.var_boot1_invert).pack(side="left", padx=6)

        sliders = [
            ("Контраст:", self.var_boot1_contrast, 0.4, 3.0, 0.1),
            ("Яркость:", self.var_boot1_brightness, 0.4, 2.5, 0.1),
            ("Резкость:", self.var_boot1_sharpness, 0.0, 3.0, 0.1),
            ("Порог (без дизеринга):", self.var_boot1_threshold, 10, 245, 1),
            ("Длительность показа (сек):", self.var_boot1_duration, 0.5, 8.0, 0.5),
        ]
        for label, var, lo, hi, res in sliders:
            sr = ttk.Frame(sec_b1)
            sr.pack(fill="x", pady=2)
            ttk.Label(sr, text=label, width=24).pack(side="left")
            tk.Scale(
                sr, variable=var, from_=lo, to=hi, resolution=res, orient="horizontal",
                bg=PANEL, fg=FG, highlightthickness=0, troughcolor=CARD, length=260,
            ).pack(side="left", fill="x", expand=True, padx=6)

        c1_row = ttk.Frame(sec_b1)
        c1_row.pack(fill="x", pady=(8, 0))
        ttk.Label(c1_row, text="Цвет картинки Boot 1:").pack(side="left", padx=(0, 8))
        for val, txt in [("white", "Белый"), ("theme", "Как тема"), ("custom", "Свой")]:
            ttk.Radiobutton(c1_row, text=txt, variable=self.var_boot1_color_mode, value=val).pack(side="left", padx=6)
        ttk.Button(c1_row, text="Цвет...", command=self._pick_boot1_color).pack(side="left", padx=8)

    def _build_tuning_tab(self, parent):
        sec_pwr = ttk.LabelFrame(parent, text=" Мощность и отсечка затяжки (полная настройка) ", padding=10)
        sec_pwr.pack(fill="x", padx=12, pady=(12, 8))

        # Max Watts
        w_row = ttk.Frame(sec_pwr)
        w_row.pack(fill="x", pady=4)
        ttk.Label(w_row, text="Макс. мощность (Вт):", width=24).pack(side="left")
        tk.Scale(
            w_row, variable=self.var_max_watts, from_=20, to=80, resolution=1, orient="horizontal",
            bg=PANEL, fg=FG, highlightthickness=0, troughcolor=CARD,
        ).pack(side="left", fill="x", expand=True, padx=6)
        for w in (60, 70, 75, 80):
            ttk.Button(w_row, text=f"{w}W", width=5, command=lambda val=w: self.var_max_watts.set(val)).pack(side="left", padx=2)

        # Puff Cutoff
        p_row = ttk.Frame(sec_pwr)
        p_row.pack(fill="x", pady=4)
        ttk.Label(p_row, text="Отсечка затяжки (сек):", width=24).pack(side="left")
        tk.Scale(
            p_row, variable=self.var_puff_cutoff, from_=1.0, to=15.0, resolution=0.5, orient="horizontal",
            bg=PANEL, fg=FG, highlightthickness=0, troughcolor=CARD,
        ).pack(side="left", fill="x", expand=True, padx=6)
        for s in (4.0, 6.0, 8.0, 10.0, 12.0):
            ttk.Button(p_row, text=f"{s:g}s", width=5, command=lambda val=s: self.var_puff_cutoff.set(val)).pack(side="left", padx=2)

        # Boot 2 Hold
        b2d_row = ttk.Frame(sec_pwr)
        b2d_row.pack(fill="x", pady=4)
        ttk.Label(b2d_row, text="Удержание Boot 2 (сек):", width=24).pack(side="left")
        tk.Scale(
            b2d_row, variable=self.var_boot2_duration, from_=0.5, to=8.0, resolution=0.5, orient="horizontal",
            bg=PANEL, fg=FG, highlightthickness=0, troughcolor=CARD,
        ).pack(side="left", fill="x", expand=True, padx=6)

        # Texts & Branding
        sec_txt = ttk.LabelFrame(parent, text=" Тексты, брендинг и экран выключения ", padding=10)
        sec_txt.pack(fill="both", expand=True, padx=12, pady=8)

        # Boot 2
        r_b2 = ttk.Frame(sec_txt)
        r_b2.pack(fill="x", pady=5)
        ttk.Label(r_b2, text="Экран 2 (JUST ...):", width=22).pack(side="left")
        for val, txt in [("stock", "Сток"), ("reference", "Reference"), ("text", "Свой текст")]:
            ttk.Radiobutton(r_b2, text=txt, variable=self.var_boot2_mode, value=val).pack(side="left", padx=6)
        ttk.Entry(r_b2, textvariable=self.var_boot2_text, width=16).pack(side="right", padx=4)

        # Branding
        r_br = ttk.Frame(sec_txt)
        r_br.pack(fill="x", pady=5)
        ttk.Label(r_br, text="Верхняя плашка (64×11):", width=22).pack(side="left")
        for val, txt in [("stock", "Сток (VOOPOO)"), ("reference", "Reference"), ("text", "Свой текст")]:
            ttk.Radiobutton(r_br, text=txt, variable=self.var_branding_mode, value=val).pack(side="left", padx=6)
        ttk.Entry(r_br, textvariable=self.var_branding_text, width=16).pack(side="right", padx=4)

        # Screen Off
        r_off = ttk.Frame(sec_txt)
        r_off.pack(fill="x", pady=5)
        ttk.Label(r_off, text="Экран выключения (39×18):", width=22).pack(side="left")
        for val, txt in [("stock", "Сток (OFF)"), ("reference", ">_<"), ("text", "Текст"), ("custom", "Картинка")]:
            ttk.Radiobutton(r_off, text=txt, variable=self.var_off_mode, value=val).pack(side="left", padx=4)
        ttk.Entry(r_off, textvariable=self.var_off_text, width=10).pack(side="right", padx=4)

        r_off2 = ttk.Frame(sec_txt)
        r_off2.pack(fill="x", pady=3)
        ttk.Label(r_off2, text="Картинка выкл. (если выбрана):", width=26).pack(side="left")
        ttk.Entry(r_off2, textvariable=self.var_off_path).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(r_off2, text="Обзор...", command=self._browse_off_img).pack(side="right")

        # USB Motto
        r_usb = ttk.Frame(sec_txt)
        r_usb.pack(fill="x", pady=8)
        ttk.Label(r_usb, text="USB-имя (до 9 ASCII симв.):", width=24).pack(side="left")
        ttk.Entry(r_usb, textvariable=self.var_usb_motto, width=18).pack(side="left", padx=6)

    def _build_flash_tab(self, parent):
        top = ttk.LabelFrame(parent, text=" Статус подключения Voopoo Drag E60 (USB HID 0483:5750) ", padding=10)
        top.pack(fill="x", padx=12, pady=(12, 8))

        ttk.Label(top, textvariable=self.var_usb_status, font=("Segoe UI", 10, "bold")).pack(side="left")
        ttk.Button(top, text="🔄 Проверить USB", command=self._check_usb).pack(side="right")

        btn_row = ttk.Frame(parent, style="Panel.TFrame")
        btn_row.pack(fill="x", padx=12, pady=8)
        ttk.Button(btn_row, text="💾 Сохранить .swdf файл", style="Blue.TButton", command=self._save_swdf).pack(side="left", padx=(0, 8))
        ttk.Button(btn_row, text="⚡ Собрать и Прошить по USB", style="Accent.TButton", command=self._flash_custom).pack(side="left", padx=8)
        ttk.Button(btn_row, text="↩️ Откатить на Сток (AP02 N32)", command=self._flash_stock).pack(side="right")

        self.progress = ttk.Progressbar(parent, mode="determinate", maximum=100)
        self.progress.pack(fill="x", padx=12, pady=(4, 8))

        self.txt_log = tk.Text(parent, bg="#0D0F14", fg="#D1D5DB", font=("Consolas", 9), relief="flat", height=18)
        self.txt_log.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self._log("Готов к работе. Выберите настройки, проверьте превью и нажмите 'Сохранить' или 'Прошить'.")

    def _build_help_tab(self, parent):
        txt = tk.Text(parent, bg="#14161E", fg=FG, font=("Segoe UI", 10), wrap="word", relief="flat", padx=14, pady=14)
        txt.pack(fill="both", expand=True, padx=12, pady=12)
        guide = (
            "РУКОВОДСТВО ПОЛЬЗОВАТЕЛЯ — VOOPOO DRAG E60 THEME & AUTO-FLASHER STUDIO\n"
            "=========================================================================\n\n"
            "1. ЧТО ЭТА ПРОГРАММА ДЕЛАЕТ БЕЗОПАСНО:\n"
            "   • Работает строго поверх оригинального дампа AP02 N32 (0x08005800+).\n"
            "   • НЕ трогает загрузчик (0x08000000..0x080057FF) и экспериментальные игровые хуки.\n"
            "   • Автоматически пересчитывает обе контрольные суммы (CRC16-CCITT и Additive Checksum).\n\n"
            "2. СОВМЕСТИМОСТЬ КАРТИНОК:\n"
            "   • Поддерживаются PNG (включая прозрачность), JPG, WEBP, BMP и первый кадр GIF.\n"
            "   • Программа сама масштабирует картинку под 80×160 (Boot 1) или 39×18 (Screen Off).\n"
            "   • Совет: для аниме/фото включайте 'Дизеринг (Floyd-Steinberg)', для логотипов и текста — выключайте и крутите 'Порог'.\n\n"
            "3. НАСТРОЙКА МОЩНОСТИ И ОТСЕЧКИ:\n"
            "   • Макс. мощность: от 20W до 80W (сток — 60W, проверенный овердрайв — 80W).\n"
            "   • Отсечка затяжки: от 1.0 сек до 15.0 сек с шагом 0.5 сек (сток — 10.0с).\n\n"
            "4. КАК ПРОШИТЬ МОД:\n"
            "   • Вытащите картридж (рекомендуется для безопасности).\n"
            "   • Подключите Drag E60 кабелем Type-C (кабель должен передавать данные, не только зарядку!).\n"
            "   • Нажмите 'Проверить USB' → 'Собрать и Прошить по USB'. Программа сама переведёт мод в BOOT.\n\n"
            "5. АВАРИЙНОЕ ВОССТАНОВЛЕНИЕ (DFU RECOVERY):\n"
            "   Если мод не включается или завис после неудачной прошивки:\n"
            "   1) Отключите USB-кабель от мода.\n"
            "   2) Зажмите и УДЕРЖИВАЙТЕ кнопку Fire.\n"
            "   3) Не отпуская Fire, подключите USB-кабель к ПК.\n"
            "   4) Вкладка 'Прошивка' покажет 'VOOPOO-BOOT (DFU готов)'.\n"
            "   5) Нажмите 'Откатить на Сток (AP02 N32)' — мод вернётся в заводское состояние.\n"
        )
        txt.insert("1.0", guide)
        txt.configure(state="disabled")

    def _current_theme_rgb565(self):
        preset = self.var_theme_preset.get()
        if preset in THEME_PRESETS:
            return THEME_PRESETS[preset]
        return self.var_custom_rgb565.get()

    def _build_config(self) -> FirmwareConfig:
        theme_c = self._current_theme_rgb565()
        b1_mode_col = self.var_boot1_color_mode.get()
        if b1_mode_col == "white":
            b1_c = 0xFFFF
        elif b1_mode_col == "theme":
            b1_c = theme_c if theme_c is not None else 0xFFFF
        else:
            b1_c = self.var_boot1_custom_rgb565.get()

        return FirmwareConfig(
            theme_rgb565=theme_c,
            max_watts=self.var_max_watts.get(),
            puff_cutoff_sec=self.var_puff_cutoff.get(),
            boot1_mode=self.var_boot1_mode.get(),
            boot1_image_path=self.var_boot1_path.get(),
            boot1_fit=self.var_boot1_fit.get(),
            boot1_brightness=self.var_boot1_brightness.get(),
            boot1_contrast=self.var_boot1_contrast.get(),
            boot1_sharpness=self.var_boot1_sharpness.get(),
            boot1_dither=self.var_boot1_dither.get(),
            boot1_threshold=self.var_boot1_threshold.get(),
            boot1_invert=self.var_boot1_invert.get(),
            boot1_color_rgb565=b1_c,
            boot1_duration_sec=self.var_boot1_duration.get(),
            boot2_mode=self.var_boot2_mode.get(),
            boot2_text=self.var_boot2_text.get(),
            boot2_duration_sec=self.var_boot2_duration.get(),
            branding_mode=self.var_branding_mode.get(),
            branding_text=self.var_branding_text.get(),
            screen_off_mode=self.var_off_mode.get(),
            screen_off_text=self.var_off_text.get(),
            screen_off_image_path=self.var_off_path.get(),
            usb_motto=self.var_usb_motto.get(),
        )

    def _schedule_preview(self):
        if self._preview_job is not None:
            self.after_cancel(self._preview_job)
        self._preview_job = self.after(120, self._update_preview)

    def _update_preview(self):
        self._preview_job = None
        try:
            cfg = self._build_config()
            if cfg.theme_rgb565 is None:
                self.lbl_theme_swatch.configure(bg="#2563EB", text=" STOCK ")
            else:
                hx = rgb565_to_hex(cfg.theme_rgb565)
                self.lbl_theme_swatch.configure(bg=hx, text=f" 0x{cfg.theme_rgb565:04X} ")

            _, crc, add_sum, prevs = build_firmware(cfg)
            self._set_preview_img(self.lbl_prev_boot1, prevs["boot1"], (160, 320), "boot1")
            self._set_preview_img(self.lbl_prev_boot2, prevs["boot2"], (160, 82), "boot2")
            self._set_preview_img(self.lbl_prev_brand, prevs["branding"], (128, 22), "brand")
            self._set_preview_img(self.lbl_prev_off, prevs["screen_off"], (78, 36), "off")
            self.var_summary.set(
                f"Max: {cfg.max_watts}W | Отсечка: {cfg.puff_cutoff_sec:.1f}s\n"
                f"CRC16: 0x{crc:04X} | Sum: 0x{add_sum:08X}"
            )
        except Exception as e:
            self.var_summary.set(f"Ошибка превью: {e}")

    def _set_preview_img(self, widget, pil_img, size, key):
        scaled = pil_img.resize(size, Image.Resampling.NEAREST)
        tk_img = ImageTk.PhotoImage(scaled)
        self._photo_refs[key] = tk_img
        widget.configure(image=tk_img)

    def _pick_theme_color(self):
        res = colorchooser.askcolor(title="Выберите цвет темы интерфейса")
        if res and res[1]:
            self.var_custom_rgb565.set(hex_to_rgb565(res[1]))
            self.var_theme_preset.set("Свой цвет (Color Picker)")

    def _pick_boot1_color(self):
        res = colorchooser.askcolor(title="Выберите цвет картинки Boot 1")
        if res and res[1]:
            self.var_boot1_custom_rgb565.set(hex_to_rgb565(res[1]))
            self.var_boot1_color_mode.set("custom")

    def _browse_boot1(self):
        p = filedialog.askopenfilename(
            title="Выберите изображение для Boot Screen 1",
            filetypes=[("Изображения", "*.png *.jpg *.jpeg *.webp *.bmp *.gif"), ("Все файлы", "*.*")],
        )
        if p:
            self.var_boot1_path.set(p)
            self.var_boot1_mode.set("custom")

    def _browse_off_img(self):
        p = filedialog.askopenfilename(
            title="Выберите изображение для экрана выключения",
            filetypes=[("Изображения", "*.png *.jpg *.jpeg *.webp *.bmp *.gif"), ("Все файлы", "*.*")],
        )
        if p:
            self.var_off_path.set(p)
            self.var_off_mode.set("custom")

    def _apply_preset_golden(self):
        self.var_theme_preset.set("Pure Red (Красный)")
        self.var_max_watts.set(80)
        self.var_puff_cutoff.set(4.0)
        self.var_boot1_mode.set("reference")
        self.var_boot1_color_mode.set("white")
        self.var_boot1_duration.set(6.0)
        self.var_boot2_mode.set("reference")
        self.var_boot2_duration.set(4.0)
        self.var_branding_mode.set("reference")
        self.var_off_mode.set("reference")
        self.var_usb_motto.set("femboy")

    def _apply_preset_clean_80w(self):
        self.var_theme_preset.set("Cyber Cyan (Голубой)")
        self.var_max_watts.set(80)
        self.var_puff_cutoff.set(6.0)
        self.var_boot1_mode.set("stock")
        self.var_boot2_mode.set("stock")
        self.var_boot2_duration.set(2.0)
        self.var_branding_mode.set("stock")
        self.var_off_mode.set("stock")
        self.var_usb_motto.set("JUST DRAG")

    def _apply_preset_stock(self):
        self.var_theme_preset.set("Stock (Мультицвет)")
        self.var_max_watts.set(60)
        self.var_puff_cutoff.set(10.0)
        self.var_boot1_mode.set("stock")
        self.var_boot2_mode.set("stock")
        self.var_boot2_duration.set(2.0)
        self.var_branding_mode.set("stock")
        self.var_off_mode.set("stock")
        self.var_usb_motto.set("JUST DRAG")

    def _check_usb(self):
        ok, msg = probe_device_status()
        self.var_usb_status.set(msg)
        return ok

    def _log(self, msg: str):
        def _append():
            self.txt_log.insert("end", msg + "\n")
            self.txt_log.see("end")
        self.after(0, _append)

    def _set_progress(self, pct: int, blk: int, total: int):
        self.after(0, lambda: self.progress.configure(value=pct))

    def _save_swdf(self):
        try:
            cfg = self._build_config()
            pkg, crc, add_sum, _ = build_firmware(cfg)
        except Exception as e:
            messagebox.showerror("Ошибка сборки", str(e))
            return

        out = filedialog.asksaveasfilename(
            title="Сохранить прошивку .swdf",
            defaultextension=".swdf",
            initialfile=f"drag_e60_{cfg.max_watts}w_custom.swdf",
            filetypes=[("Voopoo Firmware", "*.swdf")],
        )
        if out:
            with open(out, "wb") as f:
                f.write(pkg)
            self._log(f"[+] Сохранено: {out} ({len(pkg)} B, CRC16=0x{crc:04X})")
            messagebox.showinfo("Готово", f"Прошивка сохранена:\n{out}")

    def _run_flash_thread(self, pkg_bytes: bytes, label: str):
        if self._is_flashing:
            return
        self._is_flashing = True
        self.progress.configure(value=0)
        self._log(f"\n=== Запуск прошивки: {label} ===")

        def worker():
            try:
                ok = flash_swdf_bytes(pkg_bytes, on_log=self._log, on_progress=self._set_progress)
                if ok:
                    self.after(0, lambda: messagebox.showinfo("Успех", f"{label} успешно завершена!"))
                else:
                    self.after(0, lambda: messagebox.showerror("Ошибка", "Прошивка не завершена. Проверьте лог и DFU-инструкцию."))
            except Exception as e:
                self._log(f"[-] Исключение: {e}")
            finally:
                self._is_flashing = False
                self.after(200, self._check_usb)

        threading.Thread(target=worker, daemon=True).start()

    def _flash_custom(self):
        if self._is_flashing:
            return
        try:
            cfg = self._build_config()
            pkg, crc, add_sum, _ = build_firmware(cfg)
        except Exception as e:
            messagebox.showerror("Ошибка сборки", str(e))
            return

        if not messagebox.askyesno(
            "Подтверждение прошивки",
            f"Прошить кастомную прошивку?\n\n"
            f"• Мощность: {cfg.max_watts}W\n"
            f"• Отсечка: {cfg.puff_cutoff_sec:.1f} сек\n"
            f"• CRC16: 0x{crc:04X}\n\n"
            f"Рекомендуется снять картридж перед прошивкой.",
        ):
            return
        self._run_flash_thread(pkg, "Кастомная прошивка Drag E60")

    def _flash_stock(self):
        if self._is_flashing:
            return
        if not messagebox.askyesno(
            "Откат на заводской сток",
            "Прошить оригинальный сток AP02 N32 (60W, 10s, заводские экраны)?",
        ):
            return
        try:
            pkg = load_packaged_stock_swdf()
        except Exception as e:
            messagebox.showerror("Ошибка", f"Не найден файл стока: {e}")
            return
        self._run_flash_thread(pkg, "Откат на заводской сток AP02 N32")


if __name__ == "__main__":
    app = DragE60StudioApp()
    app.mainloop()
