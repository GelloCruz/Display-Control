"""Tanghal Deck for Windows.

Send a timer, a black screen, a message, a PowerPoint show, a video / audio / image
file, or a copy of another display to a chosen monitor or projector, and watch every
display live from your main screen.

Run it with start.bat, or:  python display_control.py
"""
import copy
import json
import math
import os
import queue
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import remote_access
import scripture
import ndi_output
import remote_client
import lyrics_transfer
import midi_control
from collections import OrderedDict
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk
from tkinter import messagebox, simpledialog, filedialog

try:
    from app_version import APP_VERSION
except Exception:
    APP_VERSION = "1.0.0"

try:
    from updater import latest_release, version_tuple, download_installer, launch_installer_after_exit
except Exception:
    latest_release = version_tuple = download_installer = launch_installer_after_exit = None

try:
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        ctypes.windll.user32.SetProcessDPIAware()
except Exception:
    pass

try:
    import mss
    from PIL import Image, ImageChops, ImageDraw, ImageTk, ImageEnhance, ImageFilter, ImageStat, ImageOps
except ImportError:
    print("Missing packages. Run:  python -m pip install mss pillow")
    input("Press Enter to close...")
    raise SystemExit(1)

RESAMPLE = getattr(Image, "Resampling", Image).BILINEAR

import camera_live
from timer_styles import TimerFace, STYLES as TIMER_STYLES, COLORS as TIMER_COLORS, EFFECTS as TIMER_EFFECTS

THEMES = {
    "dark": dict(BG="#1c1d21", CARD="#272a31", FG="#e6e7ea", MUTED="#b0b5c0", ACCENT="#3864c8",
                 ACCENT_TXT="#8fb0ff", GOOD="#4ade80", BAD="#ff9292", BTN="#3b3f4a", BTN_HOVER="#4a4f5c",
                 INPUT="#191a1e", BORDER="#40444f", ON_ACCENT="#ffffff", PANEL="#20222a", ROW="#2e313a",
                 ROW_CUR="#2b3d68", THUMB_LINE="#4a4f5c", DANGER_HOVER="#6a2d33"),
    "light": dict(BG="#e5e6e9", CARD="#f7f7f8", FG="#1b1d22", MUTED="#585d68", ACCENT="#2f5bbd",
                  ACCENT_TXT="#2450a8", GOOD="#0f6a30", BAD="#a81d1d", BTN="#dcdee3", BTN_HOVER="#cbced5",
                  INPUT="#ffffff", BORDER="#c3c6ce", ON_ACCENT="#ffffff", PANEL="#e9eaee", ROW="#eeeff2",
                  ROW_CUR="#cfdcf7", THUMB_LINE="#b9bdc6", DANGER_HOVER="#f5d0d0"),
}


def _dark_theme(bg, card, panel, btn, hover, inp, border, accent, accent_txt, row_cur, on_accent="#ffffff"):
    return dict(THEMES["dark"], BG=bg, CARD=card, PANEL=panel, ROW=btn, BTN=btn, BTN_HOVER=hover, INPUT=inp,
                BORDER=border, THUMB_LINE=hover, ACCENT=accent, ACCENT_TXT=accent_txt, ROW_CUR=row_cur,
                ON_ACCENT=on_accent)


THEMES.update({
    "midnight": _dark_theme("#0f1624", "#182235", "#131c2d", "#25324a", "#32425f", "#0b111c", "#2e3d58",
                            "#2a6fc9", "#8cc2ff", "#1f3b63"),
    "purple": _dark_theme("#191523", "#251f33", "#1f1a2c", "#393050", "#483d64", "#120f1a", "#40365a",
                          "#7c4dce", "#c3a6ff", "#40296b"),
    "forest": _dark_theme("#131b17", "#1d2922", "#18221d", "#2c3d33", "#3a5043", "#0d130f", "#34483c",
                          "#24794f", "#7fdba8", "#1f4a34"),
    "crimson": _dark_theme("#1d1416", "#2b1d20", "#24181b", "#422b30", "#55383e", "#150e10", "#4a3137",
                           "#b83248", "#ff9aa8", "#5a222d"),
    "amber": _dark_theme("#14161a", "#1e2127", "#181b20", "#2b2f37", "#3a3f49", "#0d0e11", "#343942",
                         "#ffd400", "#ffd400", "#3b3318", on_accent="#14161a"),
    "contrast": _dark_theme("#000000", "#0d0d0d", "#000000", "#262626", "#404040", "#000000", "#8c8c8c",
                            "#ffd400", "#ffe45c", "#4d4000", on_accent="#000000"),
    # neutral blacks and greys only, no blue tint
    "black": _dark_theme("#0a0a0a", "#161616", "#101010", "#262626", "#363636", "#050505", "#303030",
                         "#525252", "#e5e5e5", "#333333"),
})
THEME_CHOICES = (("dark", "Dark"), ("black", "True dark"), ("light", "Light"), ("system", "Match Windows"),
                 ("midnight", "Midnight blue"), ("purple", "Purple"), ("forest", "Forest green"),
                 ("crimson", "Crimson"), ("amber", "Classic amber"), ("contrast", "High contrast"))
SCALE_CHOICES = ((90, "Small (90%)"), (100, "Normal (100%)"), (115, "Large (115%)"), (130, "Extra large (130%)"))
DEFAULT_UI_FONT = "Segoe UI"
DEFAULT_DIGITS_FONT = "Impact"


def set_theme(name):
    globals().update(THEMES.get(name, THEMES["dark"]))


set_theme("dark")
DIGITS_FONT = DEFAULT_DIGITS_FONT
UI_FONT = DEFAULT_UI_FONT


def system_theme():
    """'light' or 'dark', following the Windows app mode."""
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        return "light" if winreg.QueryValueEx(key, "AppsUseLightTheme")[0] else "dark"
    except Exception:
        return "dark"


def mix(c1, c2, t):
    """Blend two #rrggbb colours: t=0 gives c1, t=1 gives c2."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{int(x + (y - x) * t):02x}" for x, y in zip(a, b))


def apply_appearance(root, settings):
    """Theme, fonts and text size. Called once at start-up, before any widget is built."""
    global UI_FONT, DIGITS_FONT
    name = settings.get("theme")
    set_theme(system_theme() if name == "system" else name)
    try:
        families = set(tkfont.families(root))
    except Exception:
        families = set()
    ui, dg = settings.get("ui_font"), settings.get("digits_font")
    UI_FONT = ui if ui in families else DEFAULT_UI_FONT
    DIGITS_FONT = dg if dg in families else DEFAULT_DIGITS_FONT
    try:
        scale = max(80, min(150, int(settings.get("text_scale")))) / 100.0
        root.tk.call("tk", "scaling", float(root.tk.call("tk", "scaling")) * scale)
    except Exception as e:
        print("Could not set text size:", e)
    root.configure(bg=BG)
    try:  # themed dropdowns (font lists)
        st = ttk.Style(root)
        st.theme_use("clam")
        st.configure("TCombobox", fieldbackground=INPUT, background=BTN, foreground=FG, arrowcolor=FG,
                     bordercolor=BORDER, lightcolor=BTN, darkcolor=BTN, selectbackground=INPUT,
                     selectforeground=FG, padding=4)
        st.map("TCombobox", fieldbackground=[("readonly", INPUT)], foreground=[("readonly", FG)],
               selectbackground=[("readonly", INPUT)], selectforeground=[("readonly", FG)],
               background=[("active", BTN_HOVER)])
        for bar in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
            st.configure(bar, background=BTN, troughcolor=INPUT, bordercolor=BORDER, arrowcolor=MUTED,
                         lightcolor=BTN, darkcolor=BTN)
            # "disabled" = nothing to scroll; without it the theme falls back to light grey
            st.map(bar, background=[("disabled", INPUT), ("pressed", BTN_HOVER), ("active", BTN_HOVER)],
                   arrowcolor=[("disabled", BORDER)])
        root.option_add("*TCombobox*Listbox.background", INPUT)
        root.option_add("*TCombobox*Listbox.foreground", FG)
        root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        root.option_add("*TCombobox*Listbox.selectForeground", ON_ACCENT)
    except Exception as e:
        print("Could not style dropdowns:", e)
    icon = APP_DIR / "icon.ico"
    if icon.exists():
        try:
            root.iconbitmap(default=str(icon))
        except Exception:
            pass

if getattr(sys, "frozen", False):  # keep user data writable and safe across app upgrades
    APP_DIR = Path(sys.executable).resolve().parent
    DATA_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "DisplayControl"
    DATA_DIR.mkdir(parents=True, exist_ok=True)
else:
    APP_DIR = Path(__file__).resolve().parent
    DATA_DIR = APP_DIR
SETTINGS_FILE = DATA_DIR / "settings.json"
DEFAULT_SOUND = APP_DIR / "undertaker_entrance.mp3"
NAMES_FILE = DATA_DIR / "display_names.json"
LYRICS_FILE = DATA_DIR / "saved_lyrics.json"
LYRICS_FOLDERS_FILE = DATA_DIR / "lyrics_folders.json"
LYRICS_STYLE_FILE = DATA_DIR / "lyrics_style.json"
DASHBOARD_FILE = DATA_DIR / "dashboard.json"
SECTIONS = {"displays": "Displays", "timer": "Timer", "media": "Media"}
CARD_BUTTONS = ("Timer", "Black", "Message", "PowerPoint", "Media", "Copy of", "Show Current PPT",
                "Lyrics", "Bible", "NDI output", "Stop NDI", "Duplicate to…", "Rename", "Close")

# ----------------------------------------------------------------------------
# Settings
# ----------------------------------------------------------------------------
DEFAULT_FORMATS = {
    "presentation": "pptx, ppt, pptm, ppsx, pps, ppsm, potx, odp",
    "video": "mp4, m4v, mov, wmv, avi, mpg, mpeg",
    "audio": "mp3, wav, wma, m4a, aac",
    "image": "jpg, jpeg, png, bmp, gif",
}
FORMAT_LABELS = {
    "presentation": "Presentations",
    "video": "Video",
    "audio": "Audio",
    "image": "Images",
}
DEFAULT_SETTINGS = {
    "presentation_folder": "",
    "media_folder": "",
    "remember_last_folder": True,
    "last_presentation_dir": "",
    "last_media_dir": "",
    "formats": dict(DEFAULT_FORMATS),
    "media_autoplay": True,
    "media_loop": False,
    "ppt_loop": False,
    "show_nav_panel": True,
    "ppt_remote_layout": "presenter",
    "timer_sound": True,
    "timer_sound_file": "",
    "timer_volume": 80,
    "timer_style": TIMER_STYLES[0],
    "timer_color": "White",
    "timer_overtime": TIMER_EFFECTS[0],
    "timer_bg_media": "",
    "media_volume": 80,
    "media_muted": False,
    "theme": "dark",
    "ui_font": DEFAULT_UI_FONT,
    "digits_font": DEFAULT_DIGITS_FONT,
    "text_scale": 100,
}


def parse_exts(text):
    """'mp4, .MOV; *.avi' -> ['mp4', 'mov', 'avi']"""
    out = []
    for part in re.split(r"[,\s;]+", str(text).lower()):
        part = part.strip().lstrip("*").lstrip(".").strip()
        if part and re.fullmatch(r"[a-z0-9]+", part) and part not in out:
            out.append(part)
    return out




# Expanded presentation libraries. All theme names are available in both Praise and Worship;
# the selected mode changes the palette while preserving the user's chosen theme.
LYRICS_ENTRANCE_EFFECTS = ['Fade In', 'Fly In', 'Slide In', 'Zoom In', 'Typewriter', 'Wipe In', 'Bounce In', 'Glow In', 'Rise In', 'Drop In', 'Pop In', 'Flip In', 'Spin In', 'Rotate In', 'Blur In', 'Reveal In', 'Split In', 'Curtain In', 'Iris In', 'Elastic In', 'Swing In', 'Pulse In', 'Flash In', 'Drift In', 'Float In', 'Unfold In', 'Expand In', 'Roll In', 'Skew In', 'Diagonal In', 'Wave In', 'Ripple In', 'Pixelate In', 'Glitch In', 'Shimmer In', 'Focus In', 'Stretch In', 'Sweep In', 'Mask In', 'Letter Cascade In', 'Word Cascade In', 'Stagger In', 'Arc In', 'Zoom Bounce In', 'Soft Slide In', '3D Flip In', 'Light Sweep In', 'Sparkle In']
LYRICS_EXIT_EFFECTS = ['Fade Out', 'Fly Out', 'Slide Out', 'Zoom Out', 'Wipe Out', 'Dissolve', 'Shrink Out', 'Fall Out', 'Rise Out', 'Drop Out', 'Pop Out', 'Flip Out', 'Spin Out', 'Rotate Out', 'Blur Out', 'Reveal Out', 'Split Out', 'Curtain Out', 'Iris Out', 'Elastic Out', 'Swing Out', 'Pulse Out', 'Flash Out', 'Drift Out', 'Float Out', 'Unfold Out', 'Expand Out', 'Roll Out', 'Skew Out', 'Diagonal Out', 'Wave Out', 'Ripple Out', 'Pixelate Out', 'Glitch Out', 'Shimmer Out', 'Focus Out', 'Stretch Out', 'Sweep Out', 'Mask Out', 'Letter Cascade Out', 'Word Cascade Out', 'Stagger Out', 'Arc Out', 'Zoom Bounce Out', 'Soft Slide Out', '3D Flip Out', 'Light Sweep Out', 'Sparkle Out']
# 50 additional transition presets in each direction. Each is mapped to a distinct
# motion family in draw_animated_text so these are working effects, not label-only options.
LYRICS_EXTRA_TRANSITIONS = [
    "Orbit", "Spiral", "Pendulum", "Whirl", "Boomerang", "Swoop", "Glide", "Parallax", "Matrix", "Pixel Rain",
    "Neon Pulse", "Heartbeat", "Strobe", "Laser", "Comet", "Meteor", "Starburst", "Prism", "Kaleidoscope", "Vortex",
    "Accordion", "Book Open", "Page Turn", "Shutter", "Venetian", "Checkerboard", "Mosaic", "Shatter", "Scatter", "Assemble",
    "Magnetic", "Gravity", "Levitate", "Tumble", "Pendulum Swing", "Corkscrew", "Spiral Zoom", "Tunnel", "Warp", "Teleport",
    "Spotlight", "Stage Rise", "Curtain Reveal", "Ribbon", "Waveform", "Sound Pulse", "Echo", "Ghost", "Chromatic", "Prismatic",
]
LYRICS_ENTRANCE_EFFECTS.extend([name + " In" for name in LYRICS_EXTRA_TRANSITIONS])
LYRICS_EXIT_EFFECTS.extend([name + " Out" for name in LYRICS_EXTRA_TRANSITIONS])

LYRICS_EXTENDED_THEMES = ['Neon Aurora', 'Crimson Pulse', 'Golden Sunrise', 'Electric Violet', 'Sunset Horizon', 'Royal Purple Waves', 'Festival Lights', 'Radiant Gold', 'Fiery Motion', 'Amber Glow', 'Ocean Deep', 'Heavenly Blue', 'Celestial Drift', 'Soft Clouds', 'Blue Serenity', 'Moonlit Water', 'Gentle Rain', 'Silver Mist', 'Arctic Lights', 'Morning Dew', 'Starry Heaven', 'Milky Way', 'Cosmic Dust', 'Shooting Stars', 'Galaxy Spiral', 'Angelic Rays', 'Sacred Light', 'Cross of Light', 'Heavenly Glow', 'Peaceful Horizon', 'Emerald Flow', 'Turquoise Tide', 'Rose Petal Drift', 'Lavender Dreams', 'Pastel Bloom', 'Crystal Reflections', 'Northern Lights', 'Prismatic Flow', 'Diamond Dust', 'Velvet Night', 'Blue Flame', 'Radiant Waves', 'Golden Bokeh', 'Floating Lanterns', 'Glowing Orbs', 'Light Curtain', 'Aurora Rain', 'Ocean Reflections', 'Starlight Path', 'Ethereal Motion']
# 100 additional mode-specific animated backgrounds: 50 Praise + 50 Worship.
PRAISE_BACKGROUND_PRESETS = [
    "Praise - Revival Fire", "Praise - Celebration Burst", "Praise - Hallelujah Gold", "Praise - Joyful Confetti", "Praise - Ember River",
    "Praise - Scarlet Sunrise", "Praise - Royal Celebration", "Praise - Radiant Crown", "Praise - Golden Storm", "Praise - Festival Sparks",
    "Praise - Crimson Aurora", "Praise - Glory Beams", "Praise - Jubilee Lights", "Praise - Dancing Flames", "Praise - Victory Waves",
    "Praise - Amber Galaxy", "Praise - Radiant Ribbons", "Praise - Joyful Horizon", "Praise - Diamond Celebration", "Praise - Brilliant Dawn",
    "Praise - Firefly Praise", "Praise - Golden Rain", "Praise - Scarlet Tides", "Praise - Sunrise Glory", "Praise - Luminous Praise",
    "Praise - Royal Sparks", "Praise - Copper Sunset", "Praise - Radiant Petals", "Praise - Glory Bokeh", "Praise - Joyful Orbits",
    "Praise - Flame Curtain", "Praise - Golden Cascade", "Praise - Crimson Waves", "Praise - Celebration Rings", "Praise - Bright Horizon",
    "Praise - Firework Drift", "Praise - Amber Reflections", "Praise - Radiant Mosaic", "Praise - Victory Rays", "Praise - Sunset Ribbons",
    "Praise - Jubilee Glow", "Praise - Golden Haloes", "Praise - Scarlet Stardust", "Praise - Festival Horizon", "Praise - Glory Rain",
    "Praise - Royal Embers", "Praise - Sunrise Particles", "Praise - Dancing Orbs", "Praise - Triumphant Light", "Praise - Everlasting Joy",
]
WORSHIP_BACKGROUND_PRESETS = [
    "Worship - Still Waters", "Worship - Quiet Sanctuary", "Worship - Blue Reverence", "Worship - Gentle Presence", "Worship - Sacred Horizon",
    "Worship - Heavenly Veil", "Worship - Celestial Silence", "Worship - Ocean of Grace", "Worship - Silver Clouds", "Worship - Prayerful Dawn",
    "Worship - Peaceful Glory", "Worship - Soft Moonlight", "Worship - Divine Radiance", "Worship - Calm Aurora", "Worship - Holy Mist",
    "Worship - Sapphire Skies", "Worship - Graceful Tides", "Worship - Quiet Starlight", "Worship - Sanctuary Rays", "Worship - Gentle Cascade",
    "Worship - Morning Mercy", "Worship - Heavenly Drift", "Worship - Serene Reflections", "Worship - Whispering Clouds", "Worship - Eternal Blue",
    "Worship - Prayer Lights", "Worship - Tranquil Waters", "Worship - Soft Radiance", "Worship - Angelic Horizon", "Worship - Deep Serenity",
    "Worship - Sacred Ocean", "Worship - Cloud Sanctuary", "Worship - Luminous Stillness", "Worship - Blue Petals", "Worship - Peaceful Rain",
    "Worship - Gentle Starlight", "Worship - Heaven's Window", "Worship - Calm Refraction", "Worship - Graceful Light", "Worship - Midnight Prayer",
    "Worship - Heavenly Reflection", "Worship - Quiet Waves", "Worship - Soft Halo", "Worship - Sacred Blue", "Worship - Seraphic Glow",
    "Worship - Misty Mountains", "Worship - Silent Galaxy", "Worship - Stillness and Light", "Worship - Mercy Rays", "Worship - Eternal Peace",
]
LYRICS_EXTENDED_THEMES.extend(PRAISE_BACKGROUND_PRESETS + WORSHIP_BACKGROUND_PRESETS)
LYRICS_EXTENDED_THEME_SET = set(LYRICS_EXTENDED_THEMES)

# ---------------------------------------------------------------------------------------------
# Motion-background themes: live, looping, video-style backgrounds (golden bokeh, glitter dust,
# confetti, particle waves, light rays, hyperspace streaks, neon rings, vortex, mist, bubbles ...)
# drawn by the app itself, so no video files are needed. Each one is a (kind, top colour,
# bottom colour, palette, speed) recipe; the picture is rendered small with soft glow and
# scaled up, which is what gives it the blurred "stock footage" look.
# ---------------------------------------------------------------------------------------------
MOTION_PALETTES = {
    "gold":    ["#ffd76a", "#ffb52e", "#fff1b8"],
    "fire":    ["#ff6a2b", "#ffb02e", "#ff3b3b"],
    "festive": ["#ffd76a", "#ff5d73", "#7ad7ff", "#b983ff", "#7dffb2"],
    "royal":   ["#c58bff", "#ffd76a", "#ff7ad9"],
    "pink":    ["#ff7ad9", "#ffb36b", "#ffe38a"],
    "sunrise": ["#ffb347", "#ff7b54", "#ffe9a8"],
    "blue":    ["#6fb5ff", "#a9d4ff", "#3d7fe0"],
    "ice":     ["#d8ecff", "#9fc9ff", "#ffffff"],
    "teal":    ["#5ee0d0", "#8fd3ff", "#d5fff6"],
    "lavender": ["#cdb8ff", "#a9c4ff", "#ffd6f2"],
    "navygold": ["#ffd98a", "#e9b95a", "#fff0c4"],
    "emerald": ["#6dffb8", "#4fd1c5", "#c8ffe9"],
}

# name: (kind, top colour, bottom colour, palette, speed)
MOTION_THEME_DEFS = {
    "Praise - Motion Golden Confetti": ("confetti", "#2a0f3a", "#5a1630", "gold", 1.0),
    "Praise - Motion Festival Starlight on Red": ("starlight", "#4a0d1a", "#9b1c2c", "gold", 1.0),
    "Praise - Motion Glory Light Burst": ("rays", "#2b0f45", "#7a2a22", "gold", 0.8),
    "Praise - Motion Victory Hyperdrive": ("streaks", "#1a0a2e", "#3a0f1c", "fire", 1.2),
    "Praise - Motion Golden Particle Waves": ("particle_wave", "#1d0d30", "#4a1a22", "gold", 1.0),
    "Praise - Motion Blazing Neon Rings": ("rings", "#150a26", "#3a0f33", "pink", 1.0),
    "Praise - Motion Golden Vortex": ("vortex", "#0f1030", "#2a1740", "gold", 1.0),
    "Praise - Motion Golden Mandala": ("mandala", "#26103f", "#5a1b3a", "gold", 0.8),
    "Praise - Motion Crimson Gold Dust": ("dust", "#3a0b16", "#7a1626", "gold", 1.0),
    "Praise - Motion Celebration Bokeh": ("bokeh", "#2a0f3a", "#5a1f3a", "festive", 1.0),
    "Praise - Motion Royal Streaks": ("streaks", "#160a30", "#2d1050", "royal", 1.1),
    "Praise - Motion Joyful Ribbons": ("waves_lines", "#2a0f3a", "#6a1d3a", "pink", 1.0),
    "Praise - Motion Fire Liquid Glow": ("liquid", "#2a0a10", "#6a2410", "fire", 1.0),
    "Praise - Motion Confetti Rain": ("confetti", "#101a3a", "#2a1a4a", "festive", 1.2),
    "Praise - Motion Amber Sunburst": ("rays", "#3a1408", "#8a3a10", "sunrise", 0.9),
    "Praise - Motion Jubilee Pink Waves": ("particle_wave", "#2a0f3a", "#5a1a4a", "pink", 1.1),
    "Praise - Motion Dancing Gold Bubbles": ("bubbles", "#2a1030", "#5a2030", "gold", 1.0),
    "Praise - Motion Triumph Starburst": ("starlight", "#160a38", "#321058", "royal", 1.2),
    "Praise - Motion Radiant Tunnel": ("rings", "#2a1208", "#6a2a0c", "sunrise", 1.1),
    "Praise - Motion Hallelujah Mandala": ("mandala", "#1a0a34", "#44124a", "pink", 1.0),
    "Worship - Motion Blue Particle Waves": ("particle_wave", "#050d24", "#0e2850", "blue", 0.7),
    "Worship - Motion Golden Bokeh Night": ("bokeh", "#06122c", "#0c2348", "navygold", 0.6),
    "Worship - Motion Soft Mist Sanctuary": ("fog", "#0a1a34", "#27466e", "ice", 0.5),
    "Worship - Motion Flowing Light Streams": ("waves_lines", "#050f28", "#0f2c58", "blue", 0.6),
    "Worship - Motion Heavenly Gold Dust": ("dust", "#06132c", "#10284e", "navygold", 0.6),
    "Worship - Motion Still Waters": ("liquid", "#071a36", "#0f4a6a", "teal", 0.5),
    "Worship - Motion Bubbles of Grace": ("bubbles", "#07163a", "#123a6a", "ice", 0.6),
    "Worship - Motion Blue Spiral Glory": ("vortex", "#040b20", "#0e2650", "blue", 0.6),
    "Worship - Motion Peaceful Light Rays": ("rays", "#0b1a3a", "#31568a", "ice", 0.5),
    "Worship - Motion Silent Starlight": ("starlight", "#050c22", "#102a52", "ice", 0.6),
    "Worship - Motion Pastel Waves": ("waves_lines", "#1a1a44", "#3a3a78", "lavender", 0.6),
    "Worship - Motion Rings of Peace": ("rings", "#050e26", "#0e3050", "teal", 0.5),
    "Worship - Motion Violet Mist": ("fog", "#14102e", "#33276a", "lavender", 0.5),
    "Worship - Motion Emerald Dust": ("dust", "#041a1e", "#0a3a3e", "emerald", 0.6),
    "Worship - Motion Golden Mandala": ("mandala", "#08122c", "#14284e", "navygold", 0.5),
    "Worship - Motion Slow Hyperspace": ("streaks", "#040a1e", "#0a2048", "blue", 0.5),
    "Worship - Motion Falling Petals": ("confetti", "#0c1a3a", "#27467a", "lavender", 0.4),
    "Worship - Motion Silver Bokeh": ("bokeh", "#0a1430", "#1c3a64", "ice", 0.5),
    "Worship - Motion Aurora Veil": ("liquid", "#050f26", "#0e3a4e", "emerald", 0.5),
    "Worship - Motion Cloud Light Waves": ("particle_wave", "#0a1a3a", "#2a4e7e", "ice", 0.6),
}
MOTION_PRAISE_THEMES = [n for n in MOTION_THEME_DEFS if n.startswith("Praise -")]
MOTION_WORSHIP_THEMES = [n for n in MOTION_THEME_DEFS if n.startswith("Worship -")]
MOTION_THEME_SET = set(MOTION_THEME_DEFS)
_MOTION_SEEDS = {}


def _hex_rgb(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _dim(rgb, k):
    return tuple(max(0, min(255, int(v * k))) for v in rgb)


def _lerp_rgb(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _motion_seeds(name, count=170):
    seeds = _MOTION_SEEDS.get(name)
    if seeds is None:
        rng = random.Random(name)
        seeds = [(rng.random(), rng.random(), rng.uniform(.4, 1.6), rng.random(),
                  rng.uniform(0, 6.2832), rng.randrange(8)) for _ in range(count)]
        _MOTION_SEEDS[name] = seeds
    return seeds


def render_motion_theme(effect, w, h, phase, cfg=None):
    """Return one PIL frame (w x h) of a motion theme."""
    kind, top, bottom, pal_key, spd = MOTION_THEME_DEFS[effect]
    pal = [_hex_rgb(c) for c in MOTION_PALETTES[pal_key]]
    rw = max(2, min(560, w))
    rh = max(2, int(rw * h / max(1, w)))
    t = phase * spd
    seeds = _motion_seeds(effect)
    base = Image.new("RGB", (1, 2))
    base.putpixel((0, 0), _hex_rgb(top))
    base.putpixel((0, 1), _hex_rgb(bottom))
    base = base.resize((rw, rh), RESAMPLE)
    glow = Image.new("RGB", (rw, rh))
    gd = ImageDraw.Draw(glow)
    sharp = Image.new("RGB", (rw, rh))
    sd = ImageDraw.Draw(sharp)
    blur = 2.0
    sin, cos, pi = math.sin, math.cos, math.pi
    cx, cy = rw / 2, rh / 2
    maxr = math.hypot(cx, cy)

    if kind == "bokeh":
        blur = max(2.0, rw / 160)
        for x0, y0, s, r0, ph, ci in seeds[:34]:
            x = (x0 + .03 * sin(t * .3 + ph)) % 1 * rw
            y = (y0 - t * .018 * s) % 1 * rh
            r = (.018 + .05 * r0) * rh
            lit = .35 + .45 * (sin(t * .8 + ph) + 1) / 2
            gd.ellipse((x - r, y - r, x + r, y + r), fill=_dim(pal[ci % len(pal)], lit))
        for x0, y0, s, r0, ph, ci in seeds[34:70]:
            x = (x0 + .02 * sin(t * .4 + ph)) % 1 * rw
            y = (y0 - t * .01 * s) % 1 * rh
            sd.ellipse((x - 1, y - 1, x + 1, y + 1), fill=_dim(pal[ci % len(pal)], .5 + .4 * sin(t + ph) ** 2))
    elif kind == "dust":
        blur = 2.5
        for x0, y0, s, r0, ph, ci in seeds:
            x = (x0 + .02 * sin(t * .35 + ph)) % 1 * rw
            y = (y0 - t * .012 * s) % 1 * rh
            tw = .25 + .75 * (sin(t * 1.6 * s + ph) + 1) / 2
            col = _dim(pal[ci % len(pal)], tw)
            rr = 1 + 1.4 * r0
            sd.ellipse((x - rr, y - rr, x + rr, y + rr), fill=col)
            gd.ellipse((x - rr * 2.5, y - rr * 2.5, x + rr * 2.5, y + rr * 2.5), fill=_dim(col, .5))
        for x0, y0, s, r0, ph, ci in seeds[:7]:
            x, y = x0 * rw, (y0 - t * .006 * s) % 1 * rh
            r = (.06 + .05 * r0) * rh
            gd.ellipse((x - r, y - r, x + r, y + r), fill=_dim(pal[0], .18))
    elif kind == "confetti":
        blur = 1.6
        for x0, y0, s, r0, ph, ci in seeds[:55]:
            x = (x0 + .03 * sin(t * .7 + ph)) % 1 * rw
            y = (y0 + t * .06 * s) % 1 * rh
            ang = t * 1.6 * s + ph
            size = (.012 + .02 * r0) * rh
            flip = abs(cos(t * 2.2 * s + ph)) * .85 + .15
            pts = []
            for dx, dy in ((-1, -.5), (1, -.5), (1, .5), (-1, .5)):
                px, py = dx * size, dy * size * flip
                pts.append((x + px * cos(ang) - py * sin(ang), y + px * sin(ang) + py * cos(ang)))
            col = pal[ci % len(pal)]
            sd.polygon(pts, fill=_dim(col, .55 + .45 * flip))
            gd.polygon(pts, fill=_dim(col, .45))
    elif kind == "particle_wave":
        rows = 9
        for j in range(rows):
            f = j / (rows - 1)
            col = _lerp_rgb(pal[0], pal[1], f)
            for i in range(54):
                u = i / 53
                y = rh * (.42 + .30 * f) + sin(u * 6.2832 * 1.3 + t * .9 + j * .55) * rh * (.05 + .09 * f) \
                    + sin(u * 6.2832 * .6 - t * .5) * rh * .04
                x = u * rw
                rr = .8 + 1.6 * f
                lit = .45 + .55 * (sin(u * 9 + t * 1.4 + j) + 1) / 2
                sd.ellipse((x - rr, y - rr, x + rr, y + rr), fill=_dim(col, lit))
                gd.ellipse((x - rr * 2, y - rr * 2, x + rr * 2, y + rr * 2), fill=_dim(col, lit * .6))
    elif kind == "rays":
        blur = max(3.0, rw / 90)
        ox, oy = cx, rh * .30
        n = 11
        for i in range(n):
            a = i * 2 * pi / n + t * .12
            wdt = .085 + .035 * sin(t * .5 + i)
            far = maxr * 2.2
            pts = [(ox, oy), (ox + cos(a - wdt) * far, oy + sin(a - wdt) * far),
                   (ox + cos(a + wdt) * far, oy + sin(a + wdt) * far)]
            gd.polygon(pts, fill=_dim(pal[i % len(pal)], .26 + .12 * sin(t * .8 + i)))
        r = rh * .14
        gd.ellipse((ox - r, oy - r, ox + r, oy + r), fill=_dim(pal[2 % len(pal)], .42))
        for x0, y0, s, r0, ph, ci in seeds[:26]:
            x, y = x0 * rw, (y0 - t * .01 * s) % 1 * rh
            sd.ellipse((x - 1, y - 1, x + 1, y + 1), fill=_dim(pal[ci % len(pal)], .4 + .6 * sin(t * 1.5 + ph) ** 2))
    elif kind == "streaks":
        blur = 1.4
        for x0, y0, s, r0, ph, ci in seeds:
            ang = x0 * 2 * pi
            d = ((y0 + t * .16 * s) % 1) ** 1.7
            d2 = min(1.0, d + .03 + .13 * d)
            ax, ay = cx + cos(ang) * d * maxr * 1.1, cy + sin(ang) * d * maxr * 1.1
            bx, by = cx + cos(ang) * d2 * maxr * 1.1, cy + sin(ang) * d2 * maxr * 1.1
            col = _dim(pal[ci % len(pal)], .15 + .85 * d)
            sd.line((ax, ay, bx, by), fill=col, width=1 + int(d * 2))
            gd.line((ax, ay, bx, by), fill=_dim(col, .7), width=2 + int(d * 4))
    elif kind == "rings":
        blur = 1.8
        n = 10
        for k in range(n):
            u = (k / n + t * .07) % 1
            rr = (u ** 1.5) * maxr * 1.05
            col = _dim(pal[k % len(pal)], .25 + .75 * (1 - u * .6) * min(1, u * 5))
            wd = 1 + int(u * 3)
            sd.ellipse((cx - rr, cy - rr * .62, cx + rr, cy + rr * .62), outline=col, width=wd)
            gd.ellipse((cx - rr, cy - rr * .62, cx + rr, cy + rr * .62), outline=_dim(col, .8), width=wd + 3)
        r = rh * .06
        gd.ellipse((cx - r, cy - r, cx + r, cy + r), fill=_dim(pal[0], .6))
    elif kind == "vortex":
        blur = 2.2
        for x0, y0, s, r0, ph, ci in seeds:
            rr = .04 + .96 * ((x0 * .7 + y0 * .3) % 1)
            ang = ph + t * (.35 + .5 * s) / (.35 + rr)
            x = cx + cos(ang) * rr * rw * .48
            y = cy + sin(ang) * rr * rh * .44
            col = _lerp_rgb(pal[0], pal[1 % len(pal)], rr)
            lit = (.4 + .6 * (sin(t + ph) + 1) / 2) * (1 - rr * .35)
            sd.ellipse((x - 1.2, y - 1.2, x + 1.2, y + 1.2), fill=_dim(col, lit))
            gd.ellipse((x - 3, y - 3, x + 3, y + 3), fill=_dim(col, lit * .5))
        r = rh * .08
        gd.ellipse((cx - r, cy - r, cx + r, cy + r), fill=_dim(pal[2 % len(pal)], .22))
    elif kind == "waves_lines":
        blur = 2.4
        for j in range(7):
            col = pal[j % len(pal)]
            pts = []
            for i in range(0, rw + 8, 8):
                u = i / rw
                y = rh * (.22 + .09 * j) + sin(u * 5.2 + t * .7 + j * .9) * rh * .07 \
                    + sin(u * 11 - t * .5 + j) * rh * .02
                pts.append((i, y))
            gd.line(pts, fill=_dim(col, .75), width=3 + (j % 3))
            sd.line(pts, fill=_dim(col, .55), width=1)
    elif kind == "fog":
        blur = max(6.0, rw / 20)
        for x0, y0, s, r0, ph, ci in seeds[:9]:
            x = ((x0 + t * .012 * s) % 1.4 - .2) * rw
            y = (.2 + .65 * y0 + .04 * sin(t * .3 + ph)) * rh
            rx, ry = (.22 + .16 * r0) * rw, (.10 + .08 * r0) * rh
            gd.ellipse((x - rx, y - ry, x + rx, y + ry), fill=_dim(pal[ci % len(pal)], .30))
        for x0, y0, s, r0, ph, ci in seeds[10:40]:
            x, y = x0 * rw, (y0 - t * .006 * s) % 1 * rh
            sd.ellipse((x - 1, y - 1, x + 1, y + 1), fill=_dim(pal[ci % len(pal)], .25 + .5 * sin(t + ph) ** 2))
    elif kind == "bubbles":
        blur = 1.8
        for x0, y0, s, r0, ph, ci in seeds[:20]:
            x = (x0 + .025 * sin(t * .6 + ph)) % 1 * rw
            y = (y0 - t * .035 * s) % 1 * rh
            r = (.03 + .06 * r0) * rh
            col = pal[ci % len(pal)]
            sd.ellipse((x - r, y - r, x + r, y + r), outline=_dim(col, .8), width=1)
            gd.ellipse((x - r, y - r, x + r, y + r), outline=_dim(col, .7), width=3)
            gd.ellipse((x - r, y - r, x + r, y + r), fill=_dim(col, .08))
            hr = max(1.0, r * .22)
            sd.ellipse((x - r * .45 - hr, y - r * .45 - hr, x - r * .45 + hr, y - r * .45 + hr), fill=_dim(pal[-1], .9))
    elif kind == "liquid":
        blur = max(8.0, rw / 14)
        for i in range(6):
            x = cx + cos(t * (.22 + i * .05) + i * 1.7) * rw * .34
            y = cy + sin(t * (.18 + i * .04) + i * 2.3) * rh * .32
            r = rh * (.42 + .08 * sin(t * .3 + i))
            gd.ellipse((x - r, y - r, x + r, y + r), fill=_dim(pal[i % len(pal)], .55))
    elif kind == "starlight":
        blur = 2.0
        for x0, y0, s, r0, ph, ci in seeds[:60]:
            x, y = x0 * rw, (y0 + .004 * t * s) % 1 * rh
            tw = (sin(t * 1.4 * s + ph) + 1) / 2
            r = (1.5 + 5.5 * r0) * (.35 + .65 * tw)
            col = _dim(pal[ci % len(pal)], .35 + .65 * tw)
            sd.line((x - r, y, x + r, y), fill=col, width=1)
            sd.line((x, y - r, x, y + r), fill=col, width=1)
            sd.ellipse((x - 1, y - 1, x + 1, y + 1), fill=col)
            gd.ellipse((x - r * .8, y - r * .8, x + r * .8, y + r * .8), fill=_dim(col, .55))
    elif kind == "mandala":
        blur = 1.8
        for layer in range(3):
            petals = 8 + layer * 4
            rad = rh * (.20 + .13 * layer)
            rot = t * (.12 if layer % 2 == 0 else -.1) + layer
            col = pal[layer % len(pal)]
            for p in range(petals):
                a = rot + p * 2 * pi / petals
                side1, side2 = [], []
                for k in range(11):
                    u = k / 10
                    wdt = sin(pi * u) * rad * .26 * (1 + .12 * sin(t + p))
                    px, py = u * rad, wdt
                    side1.append((cx + px * cos(a) - py * sin(a), cy + px * sin(a) + py * cos(a)))
                    side2.append((cx + px * cos(a) + py * sin(a), cy + px * sin(a) - py * cos(a)))
                pts = side1 + side2[::-1]
                gd.line(pts, fill=_dim(col, .8), width=3)
                sd.line(pts, fill=_dim(col, .55), width=1)
        r = rh * .07
        gd.ellipse((cx - r, cy - r, cx + r, cy + r), fill=_dim(pal[0], .6))
        for x0, y0, s, r0, ph, ci in seeds[:24]:
            x, y = x0 * rw, y0 * rh
            sd.ellipse((x - 1, y - 1, x + 1, y + 1), fill=_dim(pal[ci % len(pal)], .3 + .5 * sin(t + ph) ** 2))

    glow = glow.filter(ImageFilter.GaussianBlur(blur))
    img = ImageChops.add(ImageChops.add(base, glow), sharp)
    img = _motion_adjust(img, cfg, w)
    if img.size != (w, h):
        img = img.resize((w, h), RESAMPLE)
    return img


def _motion_adjust(img, cfg, full_w):
    """Apply the dialog's brightness/contrast/saturation/softness/opacity sliders."""
    if not cfg:
        return img
    def num(key, default):
        try:
            return float(cfg.get(key, default))
        except (TypeError, ValueError):
            return float(default)
    bri, con, sat = num("brightness", 100), num("contrast", 100), num("saturation", 100)
    soft, opa = num("softness", 0), num("effect_opacity", 100)
    if bri != 100:
        img = ImageEnhance.Brightness(img).enhance(max(0.0, bri / 100.0))
    if con != 100:
        img = ImageEnhance.Contrast(img).enhance(max(0.0, con / 100.0))
    if sat != 100:
        img = ImageEnhance.Color(img).enhance(max(0.0, sat / 100.0))
    if soft:
        img = img.filter(ImageFilter.GaussianBlur(radius=max(0.0, soft / 25.0) * img.width / max(1, full_w) * 2))
    if opa < 100:
        try:
            solid = Image.new("RGB", img.size, cfg.get("background", "#000000"))
        except ValueError:
            solid = Image.new("RGB", img.size, "#000000")
        img = Image.blend(solid, img, max(0.0, min(1.0, opa / 100.0)))
    return img


def draw_motion_theme(owner, cv, effect, w, h, phase, cfg, photo_attr):
    """Paint one frame of a motion theme on a canvas."""
    try:
        key, now = (effect, w, h, repr(cfg)), time.time()
        old = getattr(owner, photo_attr + "_made", None)
        if old and old[0] == key and now - old[1] < 0.06:
            photo = getattr(owner, photo_attr)
        else:
            img = render_motion_theme(effect, w, h, phase, cfg)
            photo = ImageTk.PhotoImage(img)
            setattr(owner, photo_attr, photo)  # keep a reference so Tk does not discard it
            setattr(owner, photo_attr + "_made", (key, now))
        cv.create_image(0, 0, image=photo, anchor="nw")
    except Exception as e:
        print("Motion theme:", e)


# Moving background effects are split by presentation style: choosing Praise lists only
# the Praise effects and choosing Worship lists only the Worship effects.
_LEGACY_PRAISE_EFFECTS = ["Floating particles", "Light beams", "Golden particles", "Fire embers",
                          "Purple and blue waves"]
_LEGACY_WORSHIP_EFFECTS = ["Aurora", "Moving waves", "Starfield", "Heavenly clouds", "Worship lights",
                           "Soft waves", "Glowing cross", "Light rays", "Falling snow", "Floating bokeh"]
_PRAISE_EXTENDED_IDX = set(range(0, 10)) | {23, 24, 34, 37, 40, 41, 42, 43}
PRAISE_EFFECTS = (_LEGACY_PRAISE_EFFECTS
                  + [n for i, n in enumerate(LYRICS_EXTENDED_THEMES[:50]) if i in _PRAISE_EXTENDED_IDX]
                  + PRAISE_BACKGROUND_PRESETS + MOTION_PRAISE_THEMES)
WORSHIP_EFFECTS = (_LEGACY_WORSHIP_EFFECTS
                   + [n for i, n in enumerate(LYRICS_EXTENDED_THEMES[:50]) if i not in _PRAISE_EXTENDED_IDX]
                   + WORSHIP_BACKGROUND_PRESETS + MOTION_WORSHIP_THEMES)
DEFAULT_EFFECT_BY_MODE = {"Praise": PRAISE_BACKGROUND_PRESETS[0], "Worship": WORSHIP_BACKGROUND_PRESETS[0]}


def effects_for_mode(mode):
    """Background effects offered for 'Praise' or 'Worship' (plus None)."""
    return (PRAISE_EFFECTS if mode == "Praise" else WORSHIP_EFFECTS) + ["None"]


def draw_extended_lyrics_theme(canvas, effect, mode, width, height, phase, particles=None):
    """Draw one of the 50 additional animated themes on a Tk canvas."""
    try:
        idx = LYRICS_EXTENDED_THEMES.index(effect)
    except ValueError:
        return particles
    praise_palettes = [
        ("#3b145f", "#a52a52", "#f28c28"), ("#4b1028", "#d52d45", "#ff9f43"),
        ("#5a2b12", "#c87922", "#ffe08a"), ("#35105f", "#7d3cb5", "#e85dba"),
        ("#6b1d35", "#d94f70", "#ffbd69"), ("#32105f", "#6b2ca3", "#2876bd"),
        ("#5b174b", "#b42f62", "#f2a33a"), ("#70420e", "#d69b2d", "#fff0a6"),
        ("#52152a", "#c43b25", "#ff9b38"), ("#5b2b12", "#c47b27", "#f6cf70"),
    ]
    worship_palettes = [
        ("#102b4c", "#1e5274", "#7fa6c9"), ("#122e54", "#315b87", "#a5c9e8"),
        ("#152c50", "#365d86", "#9ab9df"), ("#334d70", "#8da9c8", "#dce9f7"),
        ("#102947", "#31577c", "#a4c8e8"), ("#102b48", "#1d5570", "#75b5c8"),
        ("#203b5c", "#547a9e", "#b8d0e8"), ("#394b65", "#8298b3", "#d7e3f0"),
        ("#16324d", "#416c8a", "#b3d5e8"), ("#23385b", "#667eaa", "#c5d6ef"),
    ]
    if effect.startswith("Praise -") or effect.startswith("Worship -"):
        # Give every new preset its own colour identity while retaining the mode palette.
        import colorsys
        local_idx = (PRAISE_BACKGROUND_PRESETS.index(effect) if effect in PRAISE_BACKGROUND_PRESETS
                     else WORSHIP_BACKGROUND_PRESETS.index(effect))
        if effect.startswith("Praise -"):
            hue = (0.015 + (local_idx * 0.037) % 0.16)
            sat = 0.72 + (local_idx % 3) * 0.08
            vals = (0.24, 0.52, 0.88)
        else:
            hue = (0.54 + (local_idx * 0.013) % 0.16)
            sat = 0.38 + (local_idx % 4) * 0.09
            vals = (0.20, 0.43, 0.78)
        palette = tuple("#%02x%02x%02x" % tuple(int(v * 255) for v in colorsys.hsv_to_rgb(hue, sat, value)) for value in vals)
    else:
        palette = (praise_palettes if mode == "Praise" else worship_palettes)[idx % 10]
    c1, c2, c3 = palette
    family = idx % 10
    w, h = max(1, width), max(1, height)
    # Soft, slowly moving colour fields underpin every theme.
    for layer, color in enumerate((c1, c2, c3)):
        offset = math.sin(phase * (0.35 + layer * .13) + idx + layer) * w * .12
        y = h * (.22 + layer * .27) + math.cos(phase * .7 + idx + layer) * h * .045
        canvas.create_oval(-w*.28 + offset, y-h*.20, w*.72 + offset, y+h*.20,
                           fill=color, outline="", stipple="gray50")
        canvas.create_oval(w*.34 - offset, y-h*.16, w*1.28 - offset, y+h*.18,
                           fill=color, outline="", stipple="gray50")
    if particles is None:
        import random
        rng = random.Random(4000 + idx)
        particles = [(rng.random(), rng.random(), rng.uniform(.7, 2.4)) for _ in range(52)]
    if family in (0, 1, 2, 3):
        # Glowing orbs / bokeh / celebratory particles.
        for px, py, speed in particles:
            drift = math.sin(phase * .6 + px * 9 + idx) * .018
            yy = (py - phase * speed * .006) % 1
            radius = 1.5 + speed * (1.5 if family in (2, 3) else 2.2)
            canvas.create_oval((px+drift)*w-radius, yy*h-radius,
                               (px+drift)*w+radius, yy*h+radius,
                               fill=c3 if family % 2 else c2, outline="")
    elif family in (4, 5, 6):
        # Layered moving ribbons, ripples and sweeping arcs.
        for band in range(7):
            y0 = h * (.18 + band * .12)
            points = []
            for step in range(13):
                x = w * step / 12
                y = y0 + math.sin(phase + step*.55 + band*.8) * h * (.025 + family*.003)
                points.extend((x, y))
            canvas.create_line(*points, fill=(c2, c3, c1)[band % 3],
                               width=2 + band % 3, smooth=True)
    elif family in (7, 8, 9):
        # Moving beams, rays, star trails and luminous vertical curtains.
        for ray in range(9):
            x = w * (ray / 8) + math.sin(phase*.55 + ray + idx) * w*.055
            spread = w * (.045 + (ray % 3) * .018)
            canvas.create_polygon(x-3, 0, x+3, 0, x+spread, h, x-spread, h,
                                  fill=(c3, c2, c1)[ray % 3], outline="", stipple="gray75")
        for px, py, speed in particles[:24]:
            twinkle = 1 + int((math.sin(phase*2 + speed + px*10)+1)*1.4)
            canvas.create_oval(px*w-twinkle, py*h-twinkle, px*w+twinkle, py*h+twinkle,
                               fill=c3, outline="")
    return particles


MOVING_BG_VIDEO_EXTS = (".mp4", ".m4v", ".mov", ".wmv", ".avi", ".mpg", ".mpeg", ".mkv", ".webm")
MOVING_BG_ANIM_EXTS = (".gif", ".webp", ".apng", ".png")


LOOP_FADE = 0.4   # seconds: the last picture melts into the first one, so a loop is not noticeable


def fine_timer(on):
    """Ask Windows for 1 ms timer accuracy while a video plays (the default 15.6 ms makes it judder)."""
    try:
        (ctypes.windll.winmm.timeBeginPeriod if on else ctypes.windll.winmm.timeEndPeriod)(1)
    except Exception:
        pass


def fast_adjust(im, bri, con, sat):
    """Brightness, contrast and saturation in a single colour-matrix pass (much faster than three)."""
    lum = (0.299, 0.587, 0.114)
    mean = sum(v * k for v, k in zip(ImageStat.Stat(im.resize((32, 18))).mean, lum)) * max(0.0, bri)
    gain, offset = max(0.0, bri) * max(0.0, con), mean * (1.0 - max(0.0, con))
    s = max(0.0, sat)
    matrix = []
    for row in range(3):
        matrix += [gain * ((1.0 - s) * lum[col] + (s if col == row else 0.0)) for col in range(3)] + [offset]
    return im.convert("RGB", tuple(matrix))


SHADE_LUT = [int(v * 0.75) for v in range(256)] * 3


class MovingBackground:
    """Plays a video or an animated picture (GIF/WebP) as a looping, silent lyrics background.

    Decoding, cropping and colour adjustments run on a background thread, so the control
    window stays smooth. The thread stops by itself a few seconds after the last request."""

    def __init__(self, path):
        self.path = path
        self.error = ""
        self.is_video = os.path.splitext(path)[1].lower() in MOVING_BG_VIDEO_EXTS
        self._req = (0, 0, (100, 100, 100, 0, 100, "#000000"))
        self._done_req = None
        self._raw = None
        self._latest = None
        self.shade = False
        self._speed = 1.0
        self._lock = threading.Lock()
        self._last_request = time.time()
        self._thread = None
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def frame(self, w, h, adj, speed=1.0):
        """Newest finished picture for a w x h canvas, or None while the file is loading.
        speed: 1.0 = normal, 2.0 = twice as fast, 0.5 = half speed."""
        self._last_request = time.time()
        self._req = (w, h, adj)
        self._speed = max(0.25, min(3.0, float(speed)))
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="moving-bg", daemon=True)
            self._thread.start()
        with self._lock:
            im = self._latest
        if im is not None and im.size != (w, h):
            im = im.resize((w, h), RESAMPLE)
        return im

    def _process(self, raw):
        w, h, (bri, con, sat, soft, opa, bg) = self._req
        if w < 2 or h < 2:
            return
        scale = max(w / raw.width, h / raw.height)
        adjust = (bri, con, sat) != (100, 100, 100)
        early = adjust and scale > 1.0          # adjust before enlarging: far fewer pixels to work on
        if early:
            raw = fast_adjust(raw, bri / 100.0, con / 100.0, sat / 100.0)
        size = (max(w, int(raw.width * scale)), max(h, int(raw.height * scale)))
        im = raw if size == raw.size else raw.resize(size, RESAMPLE)
        x, y = max(0, (im.width - w) // 2), max(0, (im.height - h) // 2)
        if im.size != (w, h):
            im = im.crop((x, y, x + w, y + h))
        if adjust and not early:
            im = fast_adjust(im, bri / 100.0, con / 100.0, sat / 100.0)
        if soft:
            im = im.filter(ImageFilter.GaussianBlur(radius=max(0.0, soft / 25.0)))
        opacity = max(0.0, min(1.0, opa / 100.0))
        if opacity < 1.0:
            im = Image.blend(Image.new("RGB", im.size, bg), im, opacity)
        if self.shade:                          # darker box behind the lyrics
            box = (int(w * .06), int(h * .22), int(w * .94), int(h * .80))
            if im is raw:
                im = im.copy()
            im.paste(im.crop(box).point(SHADE_LUT), box)
        with self._lock:
            self._latest = im
        self._done_req = self._req

    def _publish(self, raw):
        self._raw = raw
        self._process(raw)

    def _refresh_if_changed(self):
        """Window resized or sliders moved while the picture itself did not change."""
        if self._raw is not None and self._req != self._done_req:
            self._process(self._raw)

    def _idle(self):
        return self._stop.is_set() or time.time() - self._last_request > 3.0

    def _run(self):
        try:
            if self.is_video:
                self._run_video()
            else:
                self._run_anim()
        except Exception as e:
            self.error = str(e) or "Could not play this file."
            print("Moving background:", e)

    def _run_anim(self):
        im = Image.open(self.path)
        count = max(1, getattr(im, "n_frames", 1))
        while not self._idle():
            for i in range(count):
                if self._idle():
                    return
                im.seek(i)
                delay = max(0.02, float(im.info.get("duration", 100) or 100) / 1000.0 / self._speed)
                self._publish(im.convert("RGB"))
                end = time.time() + delay
                while time.time() < end:
                    if self._idle():
                        return
                    time.sleep(0.02)
                    self._refresh_if_changed()
            if count == 1:
                while not self._idle():
                    time.sleep(0.1)
                    self._refresh_if_changed()

    def _set_video_output_size(self, player):
        """Ask FFmpeg to scale frames before they reach Python/Pillow.

        The lyrics preview is small, but a presentation display can be 1080p, 1440p,
        or 4K. Resizing every full-resolution decoded frame with Pillow was a major
        avoidable CPU cost on the actual display. FFpyplayer already exposes set_size;
        use it to decode/convert at the target display size and keep the same cover-crop
        behavior in _process(). If metadata or scaling is unavailable, keep the old path.
        """
        try:
            w, h = self._req[:2]
            if w < 2 or h < 2:
                return
            if getattr(self, "_decode_request_size", None) == (w, h):
                return
            meta = player.get_metadata() or {}
            source = meta.get("src_vid_size") or meta.get("src_pix_fmt_size")
            if not source or len(source) < 2:
                return
            sw, sh = int(source[0]), int(source[1])
            if sw < 2 or sh < 2:
                return
            scale = max(w / sw, h / sh)
            # Even dimensions are broadly compatible with common YUV video formats.
            out_w = max(2, int(math.ceil(sw * scale / 2.0) * 2))
            out_h = max(2, int(math.ceil(sh * scale / 2.0) * 2))
            target = (out_w, out_h)
            if target != getattr(self, "_decode_size", None):
                player.set_size(out_w, out_h)
                self._decode_size = target
            self._decode_request_size = (w, h)
        except Exception as exc:
            # Scaling is an optimization, never a reason to stop playback.
            self._decode_request_size = (self._req[:2])
            print("FFmpeg output scaling unavailable:", exc)

    def _open_video(self, speed):
        from ffpyplayer.player import MediaPlayer as FFP
        opts = {"an": True, "sync": "video", "out_fmt": "rgb24", "loop": 0}   # FFmpeg loops by itself
        if abs(speed - 1.0) > 0.04:
            opts["vf"] = ["setpts=PTS/%.3f" % speed]   # >1 plays faster, <1 slower
        try:
            player = FFP(self.path, ff_opts=opts)
        except Exception:
            if "vf" in opts:   # this FFmpeg build refused the speed filter: play at normal speed
                opts.pop("vf")
                player = FFP(self.path, ff_opts=opts)
            else:
                raise
        self._decode_size = None
        self._decode_request_size = None
        # FFmpeg's metadata may not be ready immediately; retry briefly without blocking Tk.
        for _ in range(10):
            self._set_video_output_size(player)
            if self._decode_size is not None:
                break
            time.sleep(0.05)
        return player

    def _run_video(self):
        speed = round(self._speed, 2)
        player = self._open_video(speed)
        fine_timer(True)
        prev, prev_t, tail, fade_from = None, 0.0, None, 0.0
        shown_at = 0.0
        try:
            last_new = time.time()
            changed_at = None
            while not self._idle():
                # A display/window resize changes the requested frame size. Let FFmpeg
                # scale to the new target instead of repeatedly resizing large frames in Pillow.
                self._set_video_output_size(player)
                # the slider moved: reopen with the new speed once it has settled for a moment
                if abs(self._speed - speed) > 0.04:
                    changed_at = changed_at or time.time()
                    if time.time() - changed_at > 0.5:
                        speed = round(self._speed, 2)
                        try:
                            player.close_player()
                        except Exception:
                            pass
                        player = self._open_video(speed)
                        changed_at = None
                else:
                    changed_at = None
                frame, val = player.get_frame()
                if val == "eof":
                    player.seek(0, relative=False)
                    time.sleep(0.02)
                    continue
                if frame is None:
                    time.sleep(0.01 if not isinstance(val, str) else 0.03)
                    self._refresh_if_changed()
                    if time.time() - last_new > 8.0 and self._raw is None:
                        raise RuntimeError("FFmpeg could not read this video.")
                    continue
                img, t = frame
                size = img.get_size()
                raw = Image.frombuffer("RGB", size, img.to_bytearray()[0], "raw", "RGB", 0, 1)
                last_new = time.time()
                wait = max(0.0, float(val)) if not isinstance(val, str) else 0.0
                due = time.time() + wait
                # 50 and 60 FPS videos: show every other picture. Drawing all of them full screen
                # costs twice as much and slows the display, the preview and the recording.
                if self._raw is not None and due - shown_at < 0.030:
                    if wait and self._stop.wait(min(wait, 0.5)):
                        return
                    continue
                shown_at = due
                if prev is not None and t < prev_t - 0.5:   # it went back to the start: cross-fade
                    tail, fade_from = prev, time.time()
                prev, prev_t = raw, t
                if tail is not None:
                    a = (time.time() - fade_from) / LOOP_FADE
                    if a < 1.0 and tail.size == raw.size:
                        raw = Image.blend(tail, raw, max(0.0, a))
                    else:
                        tail = None
                # Slowed down, the file has only a few pictures a second: blend in-between
                # pictures so the motion stays at about 30 per second.
                shown, start = self._raw, time.time()
                span = due - start
                steps = round(span / 0.033)
                if steps > 1 and shown is not None and shown.size == raw.size:
                    for i in range(1, steps):
                        self._publish(Image.blend(shown, raw, i / steps))
                        pause = start + span * i / steps - time.time()
                        if pause > 0 and self._stop.wait(pause):
                            return
                    left = due - time.time()
                    if left > 0 and self._stop.wait(left):
                        return
                self._publish(raw)
                left = due - time.time()   # the time used to prepare the picture is not added on top
                if left > 0 and self._stop.wait(min(left, 0.5)):
                    return
        finally:
            fine_timer(False)
            try:
                player.close_player()
            except Exception:
                pass


def draw_moving_background(owner, cv, cfg, w, h, bg, photo_attr, shade=False, borrow=None):
    """Draw the user's own video/GIF background on a canvas. Returns True if it took over the
    background (so the built-in effect must not be drawn on top), False to use the normal one."""
    path = cfg.get("bg_media", "")
    if not path or not os.path.isfile(path):
        return False
    if borrow is not None and borrow.path == path:
        # the same video is already playing on a display: shrink that picture, do not decode it twice
        with borrow._lock:
            im = borrow._latest
        if im is not None:
            im = ImageOps.fit(im, (w, h), RESAMPLE)
    else:
        src = getattr(owner, "_moving_bg", None)
        if src is None or src.path != path:
            if src is not None:
                src.stop()
            src = owner._moving_bg = MovingBackground(path)
        if src.error:
            return False
        def num(key, default):
            try:
                return int(float(cfg.get(key, default)))
            except (TypeError, ValueError):
                return default
        adj = (num("brightness", 100), num("contrast", 100), num("saturation", 100),
               num("softness", 0), num("effect_opacity", 100), bg)
        src.shade = shade
        im = src.frame(w, h, adj, num("motion_speed", 100) / 100.0)
    if cv.cget("bg") != bg:
        cv.configure(bg=bg)
    if im is not None:
        # keep one Tk picture and one canvas item, and only repaint when there is a new frame
        photo = getattr(owner, photo_attr, None)
        if photo is None or (photo.width(), photo.height()) != im.size:
            photo = ImageTk.PhotoImage(im)
            setattr(owner, photo_attr, photo)
            cv.delete("movingbg")
        elif getattr(owner, photo_attr + "_src", None) is not im:
            photo.paste(im)
        setattr(owner, photo_attr + "_src", im)
        if not cv.find_withtag("movingbg"):
            cv.create_image(0, 0, image=photo, anchor="nw", tags="movingbg")
    return True


class LyricsEffectCanvas:
    """Canvas proxy that applies visual tuning to background shapes only."""
    def __init__(self, canvas, settings, background):
        self._canvas = canvas
        self._settings = settings or {}
        self._background = background

    def __getattr__(self, name):
        target = getattr(self._canvas, name)
        if not name.startswith("create_") or not callable(target):
            return target

        def adjusted(*args, **kwargs):
            for key in ("fill", "outline"):
                value = kwargs.get(key)
                if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                    kwargs[key] = self._adjust(value)
            return target(*args, **kwargs)
        return adjusted

    def _adjust(self, color):
        try:
            rgb = [int(color[i:i+2], 16) for i in (1, 3, 5)]
            bg = [int(self._background[i:i+2], 16) for i in (1, 3, 5)]
            brightness = float(self._settings.get("brightness", 100)) / 100.0
            contrast = float(self._settings.get("contrast", 100)) / 100.0
            saturation = float(self._settings.get("saturation", 100)) / 100.0
            opacity = float(self._settings.get("effect_opacity", 100)) / 100.0
            softness = float(self._settings.get("softness", 0)) / 100.0
            # Contrast around middle gray, then brightness and saturation.
            rgb = [((c - 127.5) * contrast + 127.5) * brightness for c in rgb]
            gray = sum(rgb) / 3.0
            rgb = [gray + (c - gray) * saturation for c in rgb]
            # Softness gently reduces harsh contrast; opacity blends with the base.
            blend = max(0.0, min(0.95, opacity * (1.0 - softness) + softness * 0.35))
            rgb = [bg[i] * (1.0 - blend) + rgb[i] * blend for i in range(3)]
            rgb = [max(0, min(255, int(round(c)))) for c in rgb]
            return "#{:02x}{:02x}{:02x}".format(*rgb)
        except Exception:
            return color

class Settings:
    def __init__(self, path):
        self.path = Path(path)
        self.data = copy.deepcopy(DEFAULT_SETTINGS)
        self.load()

    def load(self):
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return
        if not isinstance(raw, dict):
            return
        for key, value in raw.items():
            if key == "formats" and isinstance(value, dict):
                for fk, fv in value.items():
                    if fk in DEFAULT_FORMATS and isinstance(fv, str):
                        self.data["formats"][fk] = fv
            elif key in DEFAULT_SETTINGS and key != "formats" and type(value) is type(DEFAULT_SETTINGS[key]):
                self.data[key] = value

    def save(self):
        """Returns None on success, otherwise an error message."""
        try:
            self.path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
            return None
        except Exception as e:
            return str(e)

    def get(self, key):
        return self.data[key]

    def set(self, key, value):
        self.data[key] = value

    def reset(self):
        keep = {k: self.data[k] for k in ("last_presentation_dir", "last_media_dir")}
        self.data = copy.deepcopy(DEFAULT_SETTINGS)
        self.data.update(keep)

    def exts(self, kind):
        return parse_exts(self.data["formats"].get(kind, "")) or parse_exts(DEFAULT_FORMATS[kind])

    def patterns(self, *kinds):
        return " ".join(f"*.{e}" for k in kinds for e in self.exts(k))

    def pattern_list(self, *kinds):
        return tuple(f"*.{e}" for k in kinds for e in self.exts(k))

    def kind_of(self, path):
        ext = os.path.splitext(str(path))[1].lower().lstrip(".")
        for kind in ("presentation", "video", "audio", "image"):
            if ext in self.exts(kind):
                return kind
        return None


# ----------------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------------
def fmt(sec):
    negative = sec < 0
    sec = abs(math.ceil(sec - 1e-9)) if negative else math.ceil(sec - 1e-9)
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    value = f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
    return f"-{value}" if negative else value


def fmt_ms(ms):
    sec = max(0, int(ms // 1000))
    h, m, s = sec // 3600, sec % 3600 // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def draw_cursor(img, x, y, size):
    d = ImageDraw.Draw(img)
    pts = [(0, 0), (0, 1.0), (0.25, 0.78), (0.42, 1.18), (0.56, 1.12), (0.4, 0.74), (0.72, 0.74)]
    pts = [(x + px * size, y + py * size) for px, py in pts]
    r = size * 0.95
    d.ellipse((x - r, y - r, x + r, y + r), outline=(255, 212, 0), width=max(2, int(size / 8)))
    d.polygon(pts, fill=(255, 255, 255), outline=(0, 0, 0))


def mci(cmd):
    """Send a Windows MCI command. Returns (error_code, text)."""
    buf = ctypes.create_unicode_buffer(260)
    err = ctypes.windll.winmm.mciSendStringW(cmd, buf, 259, 0)
    return err, buf.value


def mci_error_text(err):
    try:
        buf = ctypes.create_unicode_buffer(260)
        ctypes.windll.winmm.mciGetErrorStringW(err, buf, 259)
        return buf.value or f"MCI error {err}"
    except Exception:
        return f"MCI error {err}"


class ScrollFrame(tk.Frame):
    """A frame whose content scrolls vertically and always matches the window width."""

    def __init__(self, parent, bg=None, on_width=None):
        bg = bg or BG
        super().__init__(parent, bg=bg)
        self.on_width = on_width
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, yscrollincrement=20, width=1, height=1)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)  # ttk follows the theme
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.vbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self._canvas_configure)

    def _canvas_configure(self, e):
        self.canvas.itemconfigure(self.win, width=e.width)
        if self.on_width:
            self.on_width(e.width)

    def scroll(self, steps):
        if self.inner.winfo_reqheight() > self.canvas.winfo_height():
            self.canvas.yview_scroll(steps, "units")


class Dragger:
    """Smooth dragging for the resize bars, the same way as in the Camera & Live window."""
    smooth_sashes = camera_live.CameraWindow.smooth_sashes
    repaint = camera_live.CameraWindow.repaint

    def __init__(self, win):
        self.win, self.dragging = win, None

    def grip(self, parent, value, apply, reset):
        """A bar to drag up or down. value() is the current size; double-click resets it."""
        bar = tk.Frame(parent, bg=BG, height=10, cursor="sb_v_double_arrow")
        line = tk.Frame(bar, bg=BORDER, height=4, width=60, cursor="sb_v_double_arrow")
        line.place(relx=0.5, rely=0.5, anchor="center")
        state = {"job": None}

        def press(e):
            self.dragging = state
            state.update(y=e.y_root, start=value(), to=None)

        def move():
            state["job"] = None
            if state["to"] is not None:
                apply(state["to"])
                self.repaint()

        def motion(e):
            state["to"] = state["start"] + e.y_root - state["y"]
            if state["job"] is None:
                state["job"] = bar.after(15, move)

        def release(e):
            if state["job"] is not None:
                bar.after_cancel(state["job"])
            move()
            self.dragging = None

        def double(e):
            reset()
            self.repaint()

        for w in (bar, line):
            w.bind("<Button-1>", press)
            w.bind("<B1-Motion>", motion)
            w.bind("<ButtonRelease-1>", release)
            w.bind("<Double-Button-1>", double)
        return bar


def wrap_buttons(row, buttons):
    """Lay buttons out in as many lines as the row's width needs, so none gets cut off."""
    last = [None]

    def arrange(event=None):
        width = row.winfo_width() if event else 10000
        lines, used = [[]], 0
        for b in buttons:
            need = b.winfo_reqwidth() + 4
            if lines[-1] and used + need > width:
                lines.append([])
                used = 0
            lines[-1].append(b)
            used += need
        shape = [len(line) for line in lines]
        if shape == last[0]:
            return
        last[0] = shape
        for b in buttons:
            b.pack_forget()
        for child in row.winfo_children():
            if getattr(child, "is_line", False):
                child.destroy()
        for line in lines:
            holder = tk.Frame(row, bg=CARD)
            holder.is_line = True
            holder.pack(fill="x", pady=1)
            holder.lower()                           # keep the buttons above their line
            for b in line:
                b.pack(in_=holder, side="left", padx=(0, 4), fill="x", expand=True)

    row.bind("<Configure>", arrange)
    arrange()


class SeekBar(tk.Canvas):
    """Flat slider. Click or drag to pick a position; value is 0..1.
    on_change is called while dragging, on_commit once when the mouse is released."""

    PAD = 9

    def __init__(self, parent, on_change=None, on_commit=None, height=26, bg=None, **kw):
        super().__init__(parent, height=height, bg=bg or CARD, highlightthickness=0, cursor="hand2", **kw)
        self.on_change, self.on_commit = on_change, on_commit
        self.value, self.enabled, self.dragging = 0.0, True, False
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Button-1>", self._down)
        self.bind("<B1-Motion>", self._move)
        self.bind("<ButtonRelease-1>", self._up)

    def set(self, value):
        """Set from the program; ignored while the user is dragging."""
        if self.dragging:
            return
        value = max(0.0, min(1.0, float(value)))
        if abs(value - self.value) > 0.0005:
            self.value = value
            self.redraw()

    def set_enabled(self, enabled):
        if enabled != self.enabled:
            self.enabled = enabled
            self.config(cursor="hand2" if enabled else "arrow")
            self.redraw()

    def _frac(self, x):
        width = max(1, self.winfo_width() - 2 * self.PAD)
        return max(0.0, min(1.0, (x - self.PAD) / width))

    def _down(self, e):
        if not self.enabled:
            return
        self.dragging = True
        self.value = self._frac(e.x)
        self.redraw()
        if self.on_change:
            self.on_change(self.value)

    def _move(self, e):
        if self.dragging:
            self.value = self._frac(e.x)
            self.redraw()
            if self.on_change:
                self.on_change(self.value)

    def _up(self, e):
        if not self.dragging:
            return
        self.dragging = False
        self.value = self._frac(e.x)
        self.redraw()
        if self.on_commit:
            self.on_commit(self.value)

    def redraw(self):
        self.delete("all")
        w, h, pad = self.winfo_width(), self.winfo_height(), self.PAD
        if w < 2 * pad + 2:
            return
        cy = h // 2
        self.create_line(pad, cy, w - pad, cy, width=5, fill=BORDER, capstyle="round")
        if not self.enabled:
            return
        x = pad + (w - 2 * pad) * self.value
        if x > pad + 1:
            self.create_line(pad, cy, x, cy, width=5, fill=ACCENT, capstyle="round")
        r = 8 if self.dragging else 7
        self.create_oval(x - r, cy - r, x + r, cy + r, fill=ACCENT, outline=CARD, width=2)


TEST_SIZES = {"Small (480\u00d7270)": (480, 270), "Medium (640\u00d7360)": (640, 360),
              "Large (960\u00d7540)": (960, 540)}


def grab_hidden_window(hwnd, w, h):
    """Picture of a window that is off the desktop (test screens), where a screenshot cannot see it."""
    try:
        from ctypes import wintypes as wt
        user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")   # private copies, own argtypes
        for fn, res, args in (
                (user32.GetDC, wt.HDC, [wt.HWND]), (user32.ReleaseDC, ctypes.c_int, [wt.HWND, wt.HDC]),
                (user32.PrintWindow, wt.BOOL, [wt.HWND, wt.HDC, wt.UINT]),
                (gdi32.CreateCompatibleDC, wt.HDC, [wt.HDC]),
                (gdi32.CreateCompatibleBitmap, wt.HBITMAP, [wt.HDC, ctypes.c_int, ctypes.c_int]),
                (gdi32.SelectObject, wt.HGDIOBJ, [wt.HDC, wt.HGDIOBJ]),
                (gdi32.GetDIBits, ctypes.c_int, [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p,
                                                 ctypes.c_void_p, wt.UINT]),
                (gdi32.DeleteObject, wt.BOOL, [wt.HGDIOBJ]), (gdi32.DeleteDC, wt.BOOL, [wt.HDC])):
            fn.restype, fn.argtypes = res, args
        screen = user32.GetDC(None)
        dc = gdi32.CreateCompatibleDC(screen)
        bmp = gdi32.CreateCompatibleBitmap(screen, w, h)
        old = gdi32.SelectObject(dc, bmp)
        try:
            ok = user32.PrintWindow(hwnd, dc, 2)   # 2 = PW_RENDERFULLCONTENT
            gdi32.SelectObject(dc, old)
            # BITMAPINFOHEADER: 32 bit, negative height = top row first
            head = ctypes.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 32, 0, 0, 0, 0, 0, 0), 44)
            buf = ctypes.create_string_buffer(w * h * 4)
            if not ok or not gdi32.GetDIBits(dc, bmp, 0, h, buf, head, 0):
                return None
            return Image.frombuffer("RGB", (w, h), buf.raw, "raw", "BGRX", 0, 1)
        finally:
            gdi32.DeleteObject(bmp)
            gdi32.DeleteDC(dc)
            user32.ReleaseDC(None, screen)
    except Exception as e:
        print("test screen preview:", e)
        return None


class Mon:
    virtual = False   # True for the pretend screens of Test mode
    live = True       # a pretend screen has a (hidden) window only while something is shown on it
    hwnd = None

    def __init__(self, idx, m):
        self.idx = idx
        self.left, self.top = m["left"], m["top"]
        self.w, self.h = m["width"], m["height"]

    @property
    def is_main(self):
        return not self.virtual and self.left == 0 and self.top == 0

    def contains(self, x, y):
        return self.left <= x < self.left + self.w and self.top <= y < self.top + self.h


# ----------------------------------------------------------------------------
# Media playback (Windows MCI - no extra packages needed)
# ----------------------------------------------------------------------------
class MediaPlayer:
    _counter = 0

    def __init__(self, path, kind, hwnd=None, box=(0, 0)):
        MediaPlayer._counter += 1
        self.alias = f"dcmedia{MediaPlayer._counter}"
        self.path, self.kind, self.hwnd, self.box = str(path), kind, hwnd, box
        self.opened = self.started = self.paused = False
        self.t0 = 0.0
        self.pause_pos = 0
        self.volume, self.muted = 100, False
        self.error = ""
        self._len = 0

    def open(self):
        p = self.path.replace('"', "")
        ext = os.path.splitext(p)[1].lower()
        if self.kind == "video" and self.hwnd:
            cmd = f'open "{p}" type mpegvideo alias {self.alias} parent {self.hwnd} style child'
        elif ext in (".mp3", ".mp4", ".m4a", ".aac", ".wma"):
            cmd = f'open "{p}" type mpegvideo alias {self.alias}'
        else:
            cmd = f'open "{p}" alias {self.alias}'
        err, _ = mci(cmd)
        if err:
            self.error = mci_error_text(err)
            return False
        self.opened = True
        mci(f"set {self.alias} time format milliseconds")
        if self.kind == "video" and self.hwnd:
            self._fit_video()
        self.apply_audio()
        return True

    def _fit_video(self):
        bw, bh = self.box
        try:
            err, text = mci(f"where {self.alias} source")
            nums = [int(n) for n in text.split()]
            sw, sh = nums[2] - nums[0], nums[3] - nums[1]
            if err or sw <= 0 or sh <= 0 or bw <= 0 or bh <= 0:
                raise ValueError
            scale = min(bw / sw, bh / sh)
            fw, fh = int(sw * scale), int(sh * scale)
            x, y = (bw - fw) // 2, (bh - fh) // 2
        except Exception:
            x, y, fw, fh = 0, 0, bw, bh
        mci(f"put {self.alias} window at {x} {y} {fw} {fh}")

    def set_volume(self, percent, muted):
        self.volume, self.muted = int(percent), bool(muted)
        self.apply_audio()

    def apply_audio(self):
        if self.opened:
            mci(f"setaudio {self.alias} volume to {0 if self.muted else self.volume * 10}")

    def play(self):
        if not self.opened:
            return
        mci(f"play {self.alias}")
        self.started, self.paused, self.t0 = True, False, time.time()

    def pause(self):
        if self.opened and self.started and not self.paused:
            self.pause_pos = self.position()
            mci(f"pause {self.alias}")
            self.paused = True

    def resume(self):
        """Continue from the paused spot. Some Windows codecs cannot 'resume', so in that case
        play again from the saved position instead of starting over."""
        if self.opened and self.paused:
            err, _ = mci(f"resume {self.alias}")
            if err or self.mode() == "stopped":
                mci(f"play {self.alias} from {max(0, int(self.pause_pos))}")
            self.paused = False
            self.t0 = time.time()

    def seek_to(self, ms):
        """Jump to a position (milliseconds) without changing whether it is playing or paused."""
        if not self.opened:
            return
        length = self.length()
        ms = max(0, int(ms))
        if length:
            ms = min(ms, max(0, length - 300))
        if self.started and not self.paused:
            mci(f"play {self.alias} from {ms}")
            self.t0 = time.time()
        elif self.started and self.paused:
            mci(f"play {self.alias} from {ms}")
            mci(f"pause {self.alias}")
            self.pause_pos = ms
        else:
            mci(f"seek {self.alias} to {ms}")
            self.pause_pos = ms

    def seek_relative(self, delta_ms):
        if self.opened:
            self.seek_to((self.pause_pos if self.paused else self.position()) + delta_ms)

    def restart(self):
        if self.opened:
            mci(f"seek {self.alias} to start")
            self.play()

    def rewind_and_stop(self):
        if self.opened:
            mci(f"stop {self.alias}")
            mci(f"seek {self.alias} to start")
            self.started = self.paused = False

    def seek_start(self):
        if self.opened:
            mci(f"seek {self.alias} to start")

    def mode(self):
        return mci(f"status {self.alias} mode")[1] if self.opened else ""

    def ended(self):
        return (self.opened and self.started and not self.paused
                and time.time() - self.t0 > 0.6 and self.mode() == "stopped")

    def _status(self, what):
        try:
            err, text = mci(f"status {self.alias} {what}")
            return 0 if err else int(text)
        except Exception:
            return 0

    def position(self):
        return self._status("position") if self.opened else 0

    def length(self):
        if not self._len and self.opened:
            self._len = self._status("length")  # the length never changes, so ask Windows only once
        return self._len

    def close(self):
        if self.opened:
            mci(f"stop {self.alias}")
            mci(f"close {self.alias}")
            self.opened = False


class FFMediaPlayer:
    """Fallback player (FFmpeg through the ffpyplayer package). Used when Windows' built-in
    MCI player cannot open a file, for example HEVC/H.265, AV1 or other unusual codecs.
    It has the same methods as MediaPlayer.

    Smoothness: decoding, colour conversion and scaling run on a background thread. Only the
    finished picture is handed to Tk, so moving the mouse or refreshing the previews in the
    control window cannot make the video stutter."""

    def __init__(self, path, kind, widget=None, box=(0, 0)):
        self.path, self.kind, self.widget, self.box = str(path), kind, widget, box
        self.alias = "ffplayer"
        self.opened = self.started = self.paused = False
        self.t0 = 0.0
        self.volume, self.muted = 100, False
        self.error = ""
        self.p = None
        self.label = None
        self._photo = None
        self._photo_size = None
        self._eof = False
        self._dur_ms = 0
        self._pts = 0.0
        self._job = None
        self._born = 0.0
        self._abase, self._at0 = 0.0, None  # own clock for audio files (ffpyplayer's clock is unreliable after seeking)
        self._lock = threading.RLock()       # ffpyplayer is only ever called by one thread at a time
        self._stop = threading.Event()
        self._latest = None                  # newest finished picture: (PIL image, pts)
        self._latest_lock = threading.Lock()
        self._thread = None
        self.loop = False
        self._last_t = None                  # time of the previous picture, to notice the loop point
        self._seek_at = 0.0
        self._tail = self._prev_pic = None
        self._fade_from = 0.0
        self._fine = False

    def _ready(self):
        """ffpyplayer can crash if its clock or metadata are read right after opening,
        so wait half a second before asking for position or length."""
        return self.opened and self.p is not None and time.time() - self._born > 0.5

    def open(self):
        try:
            from ffpyplayer.player import MediaPlayer as FFP
        except Exception as e:
            self.error = f"FFmpeg player is not installed ({e}). Run: python -m pip install ffpyplayer"
            return False
        try:
            opts = {"paused": True, "sync": "audio"}
            if self.kind == "video":
                opts["out_fmt"] = "rgb24"
                opts["loop"] = 0      # gapless loop inside FFmpeg; "Loop" off is handled in _decode_loop
            else:
                opts["vn"] = True
            self.p = FFP(self.path, ff_opts=opts)
        except Exception as e:
            self.error = f"FFmpeg could not open this file: {e}"
            return False
        # ffpyplayer opens files in the background and does not raise for bad files, so wait
        # until it reports a duration to be sure the file is really readable.
        time.sleep(0.5)  # reading metadata sooner than this can crash ffpyplayer
        meta, deadline = {}, time.time() + 2.5
        while time.time() < deadline:
            try:
                meta = self.p.get_metadata() or {}
            except Exception:
                meta = {}
            if meta.get("duration"):
                break
            time.sleep(0.1)
        if not meta.get("duration"):
            try:
                self.p.close_player()
            except Exception:
                pass
            self.p = None
            self.error = "FFmpeg could not read this file (it may be damaged or in an unsupported format)."
            return False
        self._dur_ms = int(float(meta["duration"]) * 1000)
        if self.kind == "video" and self.widget is not None:
            self.label = tk.Label(self.widget, bg="black", bd=0, highlightthickness=0, cursor="none")
            self.label.place(relx=0.5, rely=0.5, anchor="center")
            try:   # let FFmpeg scale to the display: much faster than resizing every picture here
                sw, sh = meta.get("src_vid_size") or (0, 0)
                bw, bh = self.box
                if sw > 0 and sh > 0 and bw > 0 and bh > 0:
                    scale = min(bw / sw, bh / sh)
                    self.p.set_size(max(2, int(sw * scale)), max(2, int(sh * scale)))
            except Exception as e:
                print("FFmpeg size:", e)
            fine_timer(True)
            self._fine = True
        self.opened = True
        self._born = time.time() - 1.0  # already waited above
        self.apply_audio()
        self._start()
        return True

    # ---- playback: a decoder thread prepares pictures, the Tk thread only shows them ----
    def _start(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._decode_loop, name="ffmpeg-decode", daemon=True)
        self._thread.start()
        if self.widget is not None:
            self._job = self.widget.after(10, self._show_tick)

    def _to_pic(self, img):
        w, h = img.get_size()
        pic = Image.frombuffer("RGB", (w, h), img.to_bytearray()[0], "raw", "RGB", 0, 1)
        bw, bh = self.box
        if bw > 0 and bh > 0:
            scale = min(bw / w, bh / h)
            if abs(scale - 1.0) > 0.01:
                resample = getattr(Image, "Resampling", Image).BILINEAR
                size = (max(1, int(w * scale)), max(1, int(h * scale)))
                pic = pic.resize(size, resample, reducing_gap=2.0) if scale < 1 else pic.resize(size, resample)
        return pic

    def _decode_loop(self):
        idle = 0.01 if self.kind == "video" else 0.03
        while not self._stop.is_set():
            pause_for = idle
            try:
                with self._lock:
                    p = self.p
                    if p is None or not self.opened:
                        return
                    frame, val = p.get_frame()
                if val == "eof":
                    self._eof = True
                    pause_for = 0.05
                elif frame is not None and not isinstance(val, str):
                    img, t = frame
                    due = time.time() + max(0.0, float(val))
                    pic = self._to_pic(img) if self.label is not None else None
                    if pic is not None:
                        t = float(t)
                        wrapped = (self._last_t is not None and t < 1.0 and self._last_t > self._dur_ms / 2000.0
                                   and t < self._last_t - 0.5 and time.time() - self._seek_at > 0.5)
                        self._last_t = t
                        if wrapped and not self.loop:     # play once: stop here, keep the last picture
                            with self._lock:
                                p.set_pause(True)
                            self._eof = True
                            continue
                        if wrapped:
                            self._tail, self._fade_from = self._prev_pic, time.time()
                        self._prev_pic = pic
                        if self._tail is not None:
                            a = (time.time() - self._fade_from) / LOOP_FADE
                            if a < 1.0 and self._tail.size == pic.size:
                                pic = Image.blend(self._tail, pic, max(0.0, a))
                            else:
                                self._tail = None
                    lag = due - time.time()
                    if lag > 0 and self._stop.wait(min(lag, 1.0)):
                        return
                    with self._latest_lock:
                        self._latest = (pic, float(t))
                    pause_for = 0.001
            except Exception as e:
                print("FFmpeg decode:", e)
                pause_for = 0.05
            if self._stop.wait(pause_for):
                return

    def _show_tick(self):
        if not self.opened or self.p is None:
            return
        try:
            with self._latest_lock:
                item, self._latest = self._latest, None
            if item is not None and self.label is not None and item[0] is not None:
                self._paint(item[0])
                self._pts = item[1]
            # audio files never report end of file, so compare position with length
            if self.started and not self.paused and not self._eof and self.kind != "video":
                dur = self.length()
                if dur and self._apos() >= dur - 100:
                    self._eof = True
        except Exception as e:
            print("FFmpeg show:", e)
        if self.widget is not None:
            self._job = self.widget.after(8 if self.kind == "video" else 100, self._show_tick)

    def _paint(self, pic):
        try:
            if self._photo is not None and self._photo_size == pic.size:
                self._photo.paste(pic)  # reuse the Tk image: no create / delete every frame
            else:
                self._photo = ImageTk.PhotoImage(pic)
                self._photo_size = pic.size
                self.label.config(image=self._photo)
        except Exception as e:
            print("FFmpeg draw:", e)

    def _apos(self):
        return self._abase if self._at0 is None else self._abase + (time.time() - self._at0) * 1000.0

    # ---- same interface as MediaPlayer ----
    def set_volume(self, percent, muted):
        self.volume, self.muted = int(percent), bool(muted)
        self.apply_audio()

    def apply_audio(self):
        if self.opened and self.p is not None:
            try:
                with self._lock:
                    self.p.set_volume(0.0 if self.muted else max(0, min(1, self.volume / 100.0)))
            except Exception:
                pass

    def play(self):
        if not self.opened:
            return
        self._eof = False
        with self._lock:
            self.p.set_pause(False)
        self.started, self.paused, self.t0 = True, False, time.time()
        self._at0 = time.time()

    def pause(self):
        if self.opened and self.started and not self.paused:
            with self._lock:
                self.p.set_pause(True)
            self.paused = True
            self._abase, self._at0 = self._apos(), None

    def resume(self):
        if self.opened and self.paused:
            with self._lock:
                self.p.set_pause(False)
            self.paused = False
            self._at0 = time.time()

    def seek_start(self):
        if self.opened:
            try:
                with self._lock:
                    self.p.seek(0, relative=False)
            except Exception as e:
                print("FFmpeg seek:", e)
            self._pts, self._eof = 0.0, False
            self._last_t, self._tail, self._seek_at = None, None, time.time()
            self._abase = 0.0
            self._at0 = time.time() if (self.started and not self.paused) else None

    def seek_to(self, ms):
        """Jump to a position (milliseconds) without changing whether it is playing or paused."""
        if not self._ready():
            return
        length = self.length()
        ms = max(0, int(ms))
        if length:
            ms = min(ms, max(0, length - 300))
        try:
            with self._lock:
                self.p.seek(ms / 1000.0, relative=False)
        except Exception as e:
            print("FFmpeg seek:", e)
        self._pts, self._eof = ms / 1000.0, False
        self._last_t, self._tail, self._seek_at = None, None, time.time()
        self._abase = float(ms)
        self._at0 = time.time() if (self.started and not self.paused) else None
        if self.started and self.paused and self.widget is not None:
            with self._lock:
                self.p.set_pause(False)  # let one frame through so the picture updates, then pause again
            self.widget.after(250, self._repause)

    def _repause(self):
        if self.opened and self.paused and self.p is not None:
            try:
                with self._lock:
                    self.p.set_pause(True)
            except Exception:
                pass

    def seek_relative(self, delta_ms):
        if self.opened:
            self.seek_to(self.position() + delta_ms)

    def restart(self):
        if self.opened:
            self.seek_start()
            self.play()

    def rewind_and_stop(self):
        if self.opened:
            with self._lock:
                self.p.set_pause(True)
            self.started = self.paused = False
            self.seek_start()

    def mode(self):
        if not self.opened:
            return ""
        return "stopped" if self._eof else ("paused" if self.paused else "playing")

    def ended(self):
        return self.opened and self.started and not self.paused and self._eof

    def position(self):
        if not self.opened:
            return 0
        if self.kind == "video":
            return int(self._pts * 1000)  # pts of the frame on screen
        return int(min(self._apos(), self.length() or self._apos()))

    def length(self):
        if not self._ready():
            return self._dur_ms
        if not self._dur_ms:
            try:
                with self._lock:
                    d = (self.p.get_metadata() or {}).get("duration")
                self._dur_ms = int(float(d) * 1000) if d else 0
            except Exception:
                self._dur_ms = 0
        return self._dur_ms

    def close(self):
        if self.opened:
            self.opened = False
            self._stop.set()
            if self._fine:
                fine_timer(False)
                self._fine = False
            try:
                if self._job and self.widget is not None:
                    self.widget.after_cancel(self._job)
            except Exception:
                pass
            try:
                with self._lock:
                    if self.p is not None:
                        self.p.close_player()
            except Exception:
                pass
            self.p = None


class DisplayWindow:
    """A borderless window that covers exactly one monitor."""

    def __init__(self, app, mon, mode, arg=None):
        self.app, self.mon, self.mode, self.arg = app, mon, mode, arg
        self.last = None
        self._color = None
        self._fs, self._fs_t = False, 0.0
        self.photo = None
        self.player = None
        self.media_error = ""
        w = self.win = tk.Toplevel(app.root)
        if mon.virtual:
            # hidden off the desktop: only the preview in the control window shows it
            w.configure(bg="black")
            w.overrideredirect(True)
            w.geometry(f"{mon.w}x{mon.h}+{mon.left}+{mon.top}")
            w.update()
            app.sync_test_mon(self)
        else:
            w.configure(bg="black", cursor="none")
            w.overrideredirect(True)
            geo = f"{mon.w}x{mon.h}{mon.left:+d}{mon.top:+d}"
            w.geometry(geo)
            w.attributes("-topmost", True)
            w.update_idletasks()
            w.geometry(geo)
        self.label = tk.Label(w, bg="black", fg="white", bd=0)
        self.lyrics_canvas = None
        self.lyrics_photo = None
        self.lyrics_items = []
        self.lyrics_tick = None
        if mode in ("mirror", "media"):
            self.label.place(x=0, y=0, relwidth=1, relheight=1)
        elif mode == "lyrics":
            self.lyrics_canvas = tk.Canvas(w, bg="#080d1c", highlightthickness=0, bd=0)
            self.lyrics_canvas.place(x=0, y=0, relwidth=1, relheight=1)
            self.label.place_forget()
        elif mode == "scripture":
            scripture.attach(self)
        elif mode == "timer":
            self.face = TimerFace(w, DIGITS_FONT)
            self.face.place(x=0, y=0, relwidth=1, relheight=1)
        else:
            self.label.place(relx=0.5, rely=0.5, anchor="center")
        self.measure = tkfont.Font(family=DIGITS_FONT, size=-100)
        w.bind("<Escape>", lambda e: app.close_display(mon.idx))
        if not mon.virtual:
            w.focus_force()   # a hidden test screen must not take the keyboard away
        if mode == "media":
            self.setup_media()
        elif mode == "lyrics":
            self.setup_lyrics()
        self.update()

    # ----- media -----
    def setup_media(self):
        path, kind = self.arg
        name = os.path.basename(path)
        if kind == "image":
            try:
                img = Image.open(path).convert("RGB")
                scale = min(self.mon.w / img.width, self.mon.h / img.height)
                img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), RESAMPLE)
                self.photo = ImageTk.PhotoImage(img)
                self.label.config(image=self.photo)
            except Exception as e:
                self.media_error = str(e)
            return
        video_hwnd = None
        frame = None
        if kind == "video":
            frame = tk.Frame(self.win, bg="black", cursor="none")
            frame.place(x=0, y=0, relwidth=1, relheight=1)
            self.win.update_idletasks()
            video_hwnd = frame.winfo_id()
        else:
            self.label.config(text=f"♪\n{name}", font=(UI_FONT, -max(30, self.mon.h // 14)), justify="center")
        # Video: FFmpeg first (smooth, gapless loop). Audio: Windows' player first. Each backs up the other.
        errors = {}
        for engine in (("ff", "mci") if kind == "video" else ("mci", "ff")):
            if engine == "ff":
                player = FFMediaPlayer(path, kind, frame if frame is not None else self.label, (self.mon.w, self.mon.h))
            else:
                player = MediaPlayer(path, kind, video_hwnd, (self.mon.w, self.mon.h))
            player.loop = bool(self.app.media_loop_var.get())
            if player.open():
                self.player = player
                return
            errors[engine] = player.error
        self.media_error = f"Windows player: {errors.get('mci', '')}\n{errors.get('ff', '')}"

    # ----- lyrics presentation -----
    def setup_lyrics(self):
        self.lyrics_page = 0
        self.lyrics_phase = 0.0
        self.lyrics_particles = []
        self.lyrics_bg_photo = None
        self.lyrics_bg_image = None
        self.lyrics_canvas.bind("<Configure>", lambda e: self.draw_lyrics())
        self.win.bind("<Right>", lambda e: self.app.lyrics_step(1))
        self.win.bind("<space>", lambda e: self.app.lyrics_step(1))
        self.win.bind("<Left>", lambda e: self.app.lyrics_step(-1))
        self.draw_lyrics()
        self.animate_lyrics()

    def draw_lyrics(self):
        if not self.lyrics_canvas or not self.exists():
            return
        cv = self.lyrics_canvas
        w, h = max(1, cv.winfo_width()), max(1, cv.winfo_height())
        cfg = self.arg.get("style", {})
        bg = cfg.get("background", "#081326")
        image_path = cfg.get("image", "")
        # Over a video, lyrics that are standing still are left alone: only the picture is repainted.
        still = (w, h, self.lyrics_page, repr(self.arg.get("pages")), repr([cfg.get(k) for k in SONG_BG_KEYS
                 + ("text_color", "font", "font_size")]))
        if still == getattr(self, "_still", None):
            if draw_moving_background(self, cv, cfg, w, h, bg, "lyrics_bg_media_photo", shade=True):
                return
        self._still = None
        cv.delete("!movingbg")   # keep the video picture, redraw everything on top of it
        media_drawn = draw_moving_background(self, cv, cfg, w, h, bg, "lyrics_bg_media_photo", shade=True)
        if not media_drawn:
            cv.delete("movingbg")
        if media_drawn:
            pass
        elif image_path and os.path.isfile(image_path):
            try:
                im = Image.open(image_path).convert("RGB")
                scale = max(w / im.width, h / im.height)
                im = im.resize((int(im.width * scale), int(im.height * scale)), RESAMPLE)
                x, y = max(0, (im.width-w)//2), max(0, (im.height-h)//2)
                im = im.crop((x, y, x+w, y+h))
                im = ImageEnhance.Brightness(im).enhance(max(0.0, float(cfg.get("brightness", 100))/100.0))
                im = ImageEnhance.Contrast(im).enhance(max(0.0, float(cfg.get("contrast", 100))/100.0))
                im = ImageEnhance.Color(im).enhance(max(0.0, float(cfg.get("saturation", 100))/100.0))
                blur_amount = max(0.0, float(cfg.get("softness", 0))/25.0)
                if blur_amount:
                    im = im.filter(ImageFilter.GaussianBlur(radius=blur_amount))
                opacity = max(0.0, min(1.0, float(cfg.get("effect_opacity", 100))/100.0))
                if opacity < 1.0:
                    base = Image.new("RGB", im.size, bg)
                    im = Image.blend(base, im, opacity)
                self.lyrics_bg_photo = ImageTk.PhotoImage(im)
                cv.create_image(0, 0, image=self.lyrics_bg_photo, anchor="nw")
            except Exception:
                cv.configure(bg=bg)
        else:
            cv.configure(bg=LyricsEffectCanvas(cv, cfg, bg)._adjust(bg))
        fx = LyricsEffectCanvas(cv, cfg, bg)
        effect = "None" if media_drawn else cfg.get("effect", "Aurora")
        mode = cfg.get("mode", "Praise")
        palette = (("#35104f", "#741b55", "#bd3e38", "#5a1b72", "#1c3b78") if mode == "Praise"
                   else ("#102b4c", "#183d62", "#244c70", "#172c50", "#30466a"))
        if effect in ("Aurora", "Moving waves"):
            for j in range(5):
                y = int(h * (0.20 + j * 0.15) + math.sin(self.lyrics_phase + j) * h * 0.035)
                color = palette[j]
                fx.create_oval(-w*.2, y-h*.12, w*1.2, y+h*.22, fill=color, outline="", stipple="gray50")
        elif effect == "Light beams":
            beam_color = "#ffb347" if mode == "Praise" else "#9bc8f5"
            for j in range(7):
                x = (j * w / 6 + math.sin(self.lyrics_phase + j) * w * .08)
                fx.create_polygon(x-18, 0, x+18, 0, x+w*.10, h, x-w*.10, h, fill=beam_color, outline="", stipple="gray75")
        elif effect == "Floating particles":
            import random
            if not self.lyrics_particles:
                self.lyrics_particles = [(random.random(), random.random(), random.uniform(.0004,.0015)) for _ in range(55)]
            for x, y, speed in self.lyrics_particles:
                yy = (y - self.lyrics_phase * speed * 18) % 1
                fx.create_oval(x*w-3, yy*h-3, x*w+3, yy*h+3, fill="#b7d9ff", outline="")
        elif effect == "Starfield":
            import random
            if not self.lyrics_particles:
                self.lyrics_particles = [(random.random(), random.random(), random.uniform(.5,2.5)) for _ in range(100)]
            for x, y, r in self.lyrics_particles:
                twinkle = 1 + int((math.sin(self.lyrics_phase*2+r)+1)*1.2)
                fx.create_oval(x*w-twinkle, y*h-twinkle, x*w+twinkle, y*h+twinkle, fill="#e8f2ff", outline="")
        elif effect in ("Heavenly clouds", "Soft waves", "Purple and blue waves"):
            cloud_colors = ("#d6e8ff", "#9dbbe8", "#718fc4") if effect == "Heavenly clouds" else (
                ("#153b68", "#245a83", "#397aa0") if effect == "Soft waves" else ("#32105f", "#174b91", "#54218b"))
            for j, color in enumerate(cloud_colors):
                x = math.sin(self.lyrics_phase * (0.45 + j * .12) + j * 1.7) * w * .18
                y = h * (.24 + j * .25) + math.cos(self.lyrics_phase + j) * h * .035
                fx.create_oval(-w*.25+x, y-h*.17, w*.72+x, y+h*.17, fill=color, outline="", stipple="gray50")
                fx.create_oval(w*.35-x, y-h*.12, w*1.25-x, y+h*.18, fill=color, outline="", stipple="gray50")
        elif effect in ("Golden particles", "Floating bokeh", "Falling snow", "Fire embers"):
            import random
            if not self.lyrics_particles:
                self.lyrics_particles = [(random.random(), random.random(), random.uniform(.6, 2.4)) for _ in range(85)]
            color = {"Golden particles": "#ffd66b", "Floating bokeh": "#b9d9ff", "Falling snow": "#ffffff", "Fire embers": "#ff7838"}[effect]
            for x, y, speed in self.lyrics_particles:
                yy = ((y + self.lyrics_phase * speed * .012) if effect == "Falling snow" else (y - self.lyrics_phase * speed * .009)) % 1
                r = 2 + speed * (2.2 if effect == "Floating bokeh" else 1.1)
                fx.create_oval(x*w-r, yy*h-r, x*w+r, yy*h+r, fill=color, outline="", stipple="gray50" if effect == "Floating bokeh" else "")
        elif effect in ("Worship lights", "Light rays"):
            colors = ("#ffd166", "#fff0b3", "#e7a83e") if effect == "Worship lights" else ("#b9d9ff", "#ffffff", "#8ebcff")
            for j in range(5):
                x = w * (.12 + j * .19) + math.sin(self.lyrics_phase * .7 + j) * w * .09
                fx.create_polygon(x-9, 0, x+9, 0, x+w*.12, h, x-w*.12, h,
                                  fill=colors[j % len(colors)], outline="", stipple="gray75")
        elif effect == "Glowing cross":
            cx, cy = w*.5, h*.48
            glow = "#f6d98a" if mode == "Praise" else "#c7ddff"
            for width in (34, 22, 12):
                fx.create_rectangle(cx-width/2, cy-h*.22, cx+width/2, cy+h*.23, fill=glow, outline="", stipple="gray75")
                fx.create_rectangle(cx-w*.12, cy-h*.10, cx+w*.12, cy-h*.02, fill=glow, outline="", stipple="gray75")
        elif effect == "None" and not image_path:
            cv.configure(bg=bg)
        elif effect in LYRICS_EXTENDED_THEME_SET:
            self.lyrics_particles = draw_extended_lyrics_theme(
                fx, effect, mode, w, h, self.lyrics_phase, self.lyrics_particles)
        elif effect in MOTION_THEME_SET:
            draw_motion_theme(self, cv, effect, w, h, self.lyrics_phase, cfg, "_lyrics_motion_photo")
        pages = self.arg.get("pages", [])
        page = pages[self.lyrics_page] if pages else ""
        fg = cfg.get("text_color", "#ffffff")
        size = int(cfg.get("font_size", 42))
        if not media_drawn:     # over a video the darker box is already part of the picture
            cv.create_rectangle(w*.06, h*.22, w*.94, h*.80, fill="#000000", stipple="gray25", outline="")
        base_size = max(8 if self.mon.virtual else 28, int(size*h/720))
        font_name = cfg.get("font", "Segoe UI")

        now = time.monotonic()
        if not hasattr(self, "_lyrics_anim_page"):
            self._lyrics_anim_page = self.lyrics_page
            self._lyrics_anim_text = page
            first_in = cfg.get("lyrics_in_effect", "Fade In")
            first_out = cfg.get("lyrics_out_effect", "Fade Out")
            if cfg.get("auto_transition", False):
                first_in = random.choice(LYRICS_ENTRANCE_EFFECTS)
                first_out = random.choice(LYRICS_EXIT_EFFECTS)
            self._lyrics_transition = {"old": "", "new": page, "started": now,
                                       "initial": True, "in_effect": first_in,
                                       "out_effect": first_out}
        elif self.lyrics_page != self._lyrics_anim_page:
            in_effect = cfg.get("lyrics_in_effect", "Fade In")
            out_effect = cfg.get("lyrics_out_effect", "Fade Out")
            if cfg.get("auto_transition", False):
                in_choices = [x for x in LYRICS_ENTRANCE_EFFECTS if x != "None"]
                out_choices = [x for x in LYRICS_EXIT_EFFECTS if x != "None"]
                in_effect = random.choice(in_choices) if in_choices else "None"
                out_effect = random.choice(out_choices) if out_choices else "None"
            self._lyrics_transition = {"old": self._lyrics_anim_text, "new": page,
                                       "started": now, "in_effect": in_effect,
                                       "out_effect": out_effect}
            self._lyrics_anim_page = self.lyrics_page
            self._lyrics_anim_text = page

        transition = getattr(self, "_lyrics_transition", None)
        in_effect = transition.get("in_effect", cfg.get("lyrics_in_effect", "Fade In")) if transition else cfg.get("lyrics_in_effect", "Fade In")
        out_effect = transition.get("out_effect", cfg.get("lyrics_out_effect", "Fade Out")) if transition else cfg.get("lyrics_out_effect", "Fade Out")
        in_ms = max(80, int(cfg.get("lyrics_in_duration", 650)))
        out_ms = max(80, int(cfg.get("lyrics_out_duration", 350)))
        delay_ms = max(0, int(cfg.get("lyrics_in_delay", 0)))
        out_delay_ms = max(0, int(cfg.get("lyrics_out_delay", 0)))

        def draw_animated_text(text, effect_name, progress, exiting=False):
            progress = max(0.0, min(1.0, progress))
            shown = text
            x, y = w/2, h*.51
            font_size = base_size
            color = fg
            if effect_name == "Typewriter":
                shown = text[:max(0, int(len(text)*progress))]
            elif effect_name in ("Fly In", "Fly Out", "Slide In", "Slide Out"):
                direction = cfg.get("lyrics_direction", "Left")
                sign = -1 if direction in ("Left", "Top") else 1
                distance = (1-progress) if not exiting else progress
                if direction in ("Left", "Right"):
                    x += sign*w*.9*distance
                else:
                    y += sign*h*.65*distance
            elif effect_name in ("Zoom In", "Zoom Out", "Shrink Out"):
                factor = progress if not exiting else (1-progress)
                font_size = max(1, int(base_size*max(.05,factor)))
            elif effect_name == "Bounce In":
                y -= h*.16*(1-progress)*abs(math.sin(progress*math.pi*2))
            elif effect_name in ("Fade In", "Fade Out", "Dissolve", "Glow In"):
                factor = progress if not exiting else (1-progress)
                try:
                    target = tuple(int(fg[i:i+2],16) for i in (1,3,5))
                    back = tuple(int(cfg.get("background","#081326")[i:i+2],16) for i in (1,3,5))
                    color = "#{:02x}{:02x}{:02x}".format(*[
                        max(0,min(255,int(back[j]*(1-factor)+target[j]*factor))) for j in range(3)
                    ])
                except Exception:
                    color = fg
                if effect_name == "Glow In" and not exiting and progress > .35:
                    cv.create_text(x,y,text=shown,fill="#fff2bd",
                                   font=(font_name,-max(1,int(font_size*1.05)),"bold"),
                                   width=int(w*.84),justify="center")
            elif effect_name in ("Wipe In", "Wipe Out"):
                shown = text[:max(0,int(len(text)*(progress if not exiting else 1-progress)))]

            # Extended entrance/exit library. Canvas text has no true alpha/blur
            # channel, so these use smooth position, scale, reveal and colour cues.
            angle = 0
            if effect_name in LYRICS_ENTRANCE_EFFECTS + LYRICS_EXIT_EFFECTS:
                base = effect_name.rsplit(" ", 1)[0]
                # Collapse multi-word preset names to their intended animation family.
                if base in LYRICS_EXTRA_TRANSITIONS:
                    family_name = base.split()[0]
                    if family_name in ("Orbit", "Whirl", "Vortex", "Corkscrew", "Spiral"):
                        angle = int((1.0 - (progress if not exiting else 1-progress)) * 300)
                        font_size = max(1, int(base_size * (0.35 + .65 * (progress if not exiting else 1-progress))))
                    elif family_name in ("Pendulum", "Swing", "Boomerang", "Tumble"):
                        vis = progress if not exiting else 1-progress
                        angle = int(math.sin(vis * math.pi * 2) * 35 * (1-vis))
                        x += math.sin(vis * math.pi * 2) * w * .10 * (1-vis)
                    elif family_name in ("Glide", "Swoop", "Parallax", "Comet", "Meteor", "Stage", "Levitate", "Gravity"):
                        vis = progress if not exiting else 1-progress
                        x += (1-vis) * w * (.55 if family_name in ("Swoop", "Comet", "Meteor") else .22)
                        y += math.sin(vis * math.pi) * h * .16
                    elif family_name in ("Matrix", "Pixel", "Mosaic", "Checkerboard", "Shatter", "Scatter", "Assemble", "Chromatic"):
                        vis = progress if not exiting else 1-progress
                        shown = text[:max(0, int(len(text) * vis))]
                        x += math.sin(vis * 31) * w * .018 * (1-vis)
                    elif family_name in ("Pulse", "Heartbeat", "Strobe", "Laser", "Starburst", "Prism", "Kaleidoscope", "Spotlight", "Sound", "Waveform", "Neon"):
                        vis = progress if not exiting else 1-progress
                        pulse = .65 + .5 * abs(math.sin(vis * math.pi * (4 if family_name != "Heartbeat" else 3)))
                        font_size = max(1, int(base_size * pulse * (.45 + .55*vis)))
                        color = mix(cfg.get("background", "#081326"), fg, min(1, vis * 1.8))
                    elif family_name in ("Accordion", "Book", "Page", "Shutter", "Venetian", "Curtain", "Ribbon"):
                        vis = progress if not exiting else 1-progress
                        shown = text[:max(0, int(len(text) * vis))]
                        x += (1-vis) * w * .14
                        angle = int((1-vis) * 12)
                    elif family_name in ("Warp", "Teleport", "Tunnel", "Spiral", "Echo", "Ghost"):
                        vis = progress if not exiting else 1-progress
                        font_size = max(1, int(base_size * (.2 + .8*vis)))
                        x += math.sin(vis * math.pi * 5) * w * .025 * (1-vis)
                        color = mix(cfg.get("background", "#081326"), fg, vis)
                    elif family_name in ("Boomerang", "Magnetic"):
                        vis = progress if not exiting else 1-progress
                        x += math.sin(vis * math.pi) * w * .25 * (1-vis)
                
                visible = progress if not exiting else 1.0 - progress
                distance = 1.0 - visible
                direction = cfg.get("lyrics_direction", "Left")
                sign = -1 if direction in ("Left", "Top") else 1
                if base in ("Rise", "Float", "Drift", "Arc"):
                    if direction != "None":
                        y += h * (.42 * distance if base != "Arc" else .22 * math.sin(distance * math.pi))
                    x += math.sin(visible * math.pi) * w * .12 if base == "Arc" else 0
                elif base in ("Drop", "Fall") and direction != "None":
                    y -= h * .42 * distance
                elif base in ("Pop", "Elastic", "Zoom Bounce"):
                    scale = (0.15 + .85 * visible) * (1 + .16 * math.sin(visible * math.pi * 3) * (1-visible))
                    font_size = max(1, int(base_size * scale))
                elif base in ("Flip", "3D Flip"):
                    font_size = max(1, int(base_size * max(.08, abs(math.cos((1-visible)*math.pi/2)))))
                    if visible < .5:
                        color = mix(cfg.get("background", "#081326"), fg, visible*2)
                elif base in ("Spin", "Rotate", "Swing", "Roll"):
                    angle = int((1-visible) * (360 if base in ("Spin", "Roll") else 80))
                elif base in ("Slide", "Fly", "Soft Slide") and direction != "None":
                    if direction in ("Left", "Right"):
                        x += sign * w * .82 * distance
                    else:
                        y += sign * h * .55 * distance
                elif base in ("Stretch", "Expand", "Unfold"):
                    font_size = max(1, int(base_size * (.12 + .88 * visible)))
                elif base in ("Typewriter", "Letter Cascade", "Stagger"):
                    shown = text[:max(0, int(len(text) * visible))]
                elif base in ("Word Cascade",):
                    words = text.split()
                    shown = " ".join(words[:max(0, int(len(words)*visible))])
                elif base in ("Curtain", "Split", "Iris", "Mask", "Reveal", "Sweep", "Light Sweep"):
                    shown = text[:max(0, int(len(text) * visible))]
                    x += (1-visible) * w * (.18 if base in ("Split", "Curtain") else .06)
                elif base in ("Bounce", "Zoom Bounce"):
                    y -= h * .10 * (1-visible) * abs(math.sin(visible * math.pi * 3))
                elif base in ("Pulse", "Flash", "Sparkle", "Shimmer"):
                    pulse = .72 + .28 * abs(math.sin(visible * math.pi * 5))
                    font_size = max(1, int(base_size * pulse))
                    if base in ("Flash", "Sparkle"):
                        color = mix(cfg.get("background", "#081326"), fg, min(1, visible * 1.6))
                elif base in ("Glitch", "Pixelate"):
                    x += math.sin(visible * 37) * w * .012 * distance
                    y += math.cos(visible * 29) * h * .012 * distance
                elif base in ("Blur", "Focus"):
                    font_size = max(1, int(base_size * (.65 + .35 * visible)))
                    color = mix(cfg.get("background", "#081326"), fg, visible)
                elif base in ("Wave", "Ripple"):
                    y += math.sin(visible * math.pi * 4) * h * .035 * distance
                elif base in ("Diagonal", "Skew") and direction != "None":
                    x += sign * w * .45 * distance
                    y -= h * .25 * distance
                    angle = int(-18 * distance)
                elif base == "Drift":
                    x += math.sin(visible * math.pi * 2) * w * .08 * distance
                elif base == "Glow":
                    color = mix(cfg.get("background", "#081326"), fg, visible)
                if exiting and base in ("Fade", "Dissolve", "Blur", "Focus"):
                    color = mix(cfg.get("background", "#081326"), fg, visible)
            if font_size != base_size:      # fewer different sizes and angles: Tk builds each one anew
                font_size = max(4, round(font_size / 4) * 4)
            angle = round(angle / 6) * 6
            cv.create_text(x+2,y+2,text=shown,fill="#101522",
                           font=(font_name,-font_size,"bold"),width=int(w*.84),justify="center",angle=angle)
            cv.create_text(x,y,text=shown,fill=color,
                           font=(font_name,-font_size,"bold"),width=int(w*.84),justify="center",angle=angle)

        if transition and in_effect == "None" and out_effect == "None":
            draw_animated_text(transition["new"], "None", 1.0)
            self._lyrics_transition = None
        elif transition:
            elapsed = (now-transition["started"])*1000
            if transition.get("initial"):
                if elapsed < delay_ms:
                    pass
                elif elapsed < delay_ms+in_ms:
                    draw_animated_text(transition["new"],in_effect,(elapsed-delay_ms)/in_ms)
                else:
                    draw_animated_text(transition["new"],in_effect,1.0)
                    self._lyrics_transition = None
            elif elapsed < out_delay_ms:
                draw_animated_text(transition["old"],in_effect,1.0)
            elif elapsed < out_delay_ms+out_ms:
                draw_animated_text(transition["old"],out_effect,(elapsed-out_delay_ms)/out_ms,True)
            elif elapsed < out_delay_ms+out_ms+delay_ms:
                pass
            elif elapsed < out_delay_ms+out_ms+delay_ms+in_ms:
                draw_animated_text(transition["new"],in_effect,(elapsed-out_delay_ms-out_ms-delay_ms)/in_ms)
            else:
                draw_animated_text(transition["new"],in_effect,1.0)
                self._lyrics_transition = None
        else:
            draw_animated_text(page,in_effect,1.0)
        if media_drawn and self._lyrics_transition is None and cv.find_withtag("movingbg"):
            self._still = still


    def animate_lyrics(self):
        if not self.exists() or self.mode != "lyrics":
            return
        style = self.arg.get("style", {})
        speed = max(0.1, min(3.0, float(style.get("motion_speed", 100)) / 100.0))
        began = time.time()
        step = min(0.2, began - getattr(self, "_last_tick", began - 0.065))
        self._last_tick = began
        self.lyrics_phase += 0.045 * speed * step / 0.065     # same effect speed at any frame rate
        self.draw_lyrics()
        # Target 60 FPS. Tk's event loop and the display's refresh rate remain the
        # practical limits; schedule from frame start to avoid accumulating drift.
        elapsed_ms = (time.time() - began) * 1000.0
        wait = max(1, int(16.667 - elapsed_ms))
        self.lyrics_tick = self.win.after(wait, self.animate_lyrics)

    def refresh_lyrics(self):
        if self.mode == "lyrics":
            self.lyrics_page = max(0, min(len(self.arg.get("pages", []))-1, self.app.lyrics_page))
            self.draw_lyrics()

    @property
    def title(self):
        if self.mode == "media":
            return f"Media: {os.path.basename(self.arg[0])}"
        if self.mode == "lyrics":
            return f"Lyrics: {self.arg.get('title', 'Song')}"
        if self.mode == "scripture":
            return f"Bible: {self.arg['slides'][self.arg['index']][1]}"
        return {"timer": "Timer", "black": "Black screen", "message": "Message",
                "identify": "Display number", "mirror": f"Copy of display {self.arg}"}[self.mode]

    def exists(self):
        try:
            return bool(self.win.winfo_exists())
        except Exception:
            return False

    def is_fullscreen(self):
        try:
            self.win.update_idletasks()
            m = self.mon
            return (abs(self.win.winfo_rootx() - m.left) <= 2 and abs(self.win.winfo_rooty() - m.top) <= 2
                    and abs(self.win.winfo_width() - m.w) <= 2 and abs(self.win.winfo_height() - m.h) <= 2)
        except Exception:
            return False

    def fit_digits(self, text):
        self.measure.config(size=-100)
        tw = max(1, self.measure.measure(text))
        th = max(1, self.measure.metrics("linespace"))
        scale = min(self.mon.w * 0.95 / tw, self.mon.h * 0.85 / th)
        return max(10, int(100 * scale))

    def set_text(self, text, digits=True):
        color = BAD if self.mode == "timer" and self.app.done else "white"
        if text == self.last:
            if color != self._color:
                self._color = color
                self.label.config(fg=color)
            return
        self.last = text
        self._color = color
        if not text:
            self.label.config(text="")
            return
        if digits:
            self.label.config(text=text, fg=color, font=(DIGITS_FONT, -self.fit_digits(text)), wraplength=0)
        else:
            size = int(max(10 if self.mon.virtual else 40, min(self.mon.h * 0.25, self.mon.w * 0.92 / (0.55 * max(1, len(text))))))
            self.label.config(text=text, font=(UI_FONT, -size, "bold"), wraplength=int(self.mon.w * 0.92),
                              justify="center")

    def update(self):
        if self.mode == "timer":
            self.app.draw_timer(self.face)
        elif self.mode == "message":
            self.set_text(self.arg, digits=False)
        elif self.mode == "identify":
            self.set_text(str(self.mon.idx))
        elif self.mode == "lyrics":
            self.refresh_lyrics()
        elif self.mode == "scripture":
            self.redraw_scripture()
        elif self.mode == "media":
            if self.media_error:
                self.label.config(text=f"Could not play this file:\n{self.media_error}", fg="white",
                                  font=(UI_FONT, -max(24, self.mon.h // 24)), wraplength=int(self.mon.w * 0.9))
        else:
            self.set_text("")

    def set_image(self, img):
        if self.photo is not None and (self.photo.width(), self.photo.height()) == img.size:
            self.photo.paste(img)  # reuse the Tk image instead of creating a new one every frame
            return
        self.photo = ImageTk.PhotoImage(img)
        self.label.config(image=self.photo)

    def close(self):
        if self.lyrics_tick:
            try: self.win.after_cancel(self.lyrics_tick)
            except Exception: pass
        if self.player:
            self.player.close()
            self.player = None
        try:
            self.win.destroy()
        except Exception:
            pass


class SlideExporter(threading.Thread):
    """Exports slide images in the background, using its own read-only PowerPoint
    instance, so the Tanghal Deck window never freezes while previews are built."""

    def __init__(self, path, folder, count):
        super().__init__(daemon=True)
        self.path, self.folder, self.count = path, folder, count
        self.results = queue.Queue()
        self.want = []
        self.lock = threading.Lock()
        self.stop_flag = threading.Event()
        self.wake = threading.Event()

    def hi_path(self, n):
        return os.path.join(self.folder, f"slide_{n}.jpg")

    def thumb_path(self, n):
        return os.path.join(self.folder, f"thumb_{n}.jpg")

    def set_want(self, numbers):
        with self.lock:
            self.want = list(numbers)
        self.wake.set()

    def stop(self):
        self.stop_flag.set()
        self.wake.set()

    @staticmethod
    def _export(slide, out, w, h):
        err = None
        for attempt in range(4):
            try:
                slide.Export(out, "JPG", w, h)
                return None
            except Exception as e:  # PowerPoint may be busy: wait and retry
                err = e
                time.sleep(0.25 * (attempt + 1))
        return str(err)

    def run(self):
        pythoncom = app = pres = None
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            app = win32com.client.DispatchEx("PowerPoint.Application")
            pres = app.Presentations.Open(FileName=self.path, ReadOnly=True, Untitled=False, WithWindow=False)
            next_thumb, failed = 1, set()
            while not self.stop_flag.is_set():
                with self.lock:
                    want = list(self.want)
                target = next((n for n in want if 1 <= n <= self.count and n not in failed
                               and not os.path.exists(self.hi_path(n))), None)
                if target:
                    err = self._export(pres.Slides(target), self.hi_path(target), 1024, 576)
                    if err:
                        failed.add(target)
                    self.results.put(("hi", target, err))
                    continue
                if next_thumb <= self.count:
                    n = next_thumb
                    next_thumb += 1
                    self.results.put(("thumb", n, self._export(pres.Slides(n), self.thumb_path(n), 320, 180)))
                    time.sleep(0.03)
                    continue
                self.wake.wait(0.25)
                self.wake.clear()
        except Exception as e:
            self.results.put(("error", 0, str(e)))
        finally:
            for fn in (lambda: pres.Close(), lambda: app.Quit(), lambda: pythoncom.CoUninitialize()):
                try:
                    fn()
                except Exception:
                    pass


class PptController(threading.Thread):
    """Owns the PowerPoint slide show. ALL PowerPoint calls happen on this thread, so the
    Tanghal Deck window never waits for PowerPoint (which is what caused the freezes)."""

    def __init__(self, path, mon, mon_name, loop):
        super().__init__(daemon=True)
        self.path, self.mon, self.mon_name, self.loop = path, mon, mon_name, loop  # mon = (idx, left, top, w, h)
        self.cmds = queue.Queue()
        self.events = queue.Queue()
        self.count = 0
        self.hwnd = 0

    @staticmethod
    def _com(fn, tries=4):
        """Run a COM call, retrying briefly when PowerPoint says it is busy."""
        err = None
        for attempt in range(tries):
            try:
                return fn()
            except Exception as e:
                err = e
                time.sleep(0.15 * (attempt + 1))
        raise err

    def _index(self, show):
        try:
            view = show.View
            try:
                if int(view.State) == 5:  # ppSlideShowDone
                    return None
            except Exception:
                pass
            return int(view.Slide.SlideIndex)
        except Exception:
            return None

    def _position(self, show, pres, wait=5.0):
        """Place the slide show window exactly on the chosen display and keep it above the
        Tanghal Deck windows (which are topmost). Waits until PowerPoint has created it."""
        try:
            import win32gui
            import win32con
        except Exception as e:
            print("Could not import win32gui:", e)
            return
        _, left, top, w, h = self.mon
        target = os.path.splitext(os.path.basename(self.path))[0].lower()
        deadline = time.time() + wait
        hwnd = 0
        while time.time() < deadline and not hwnd:
            try:
                hwnd = int(show.HWND)
            except Exception:
                hwnd = 0
            if not hwnd:
                matches = []

                def visit(candidate, _):
                    try:
                        if win32gui.IsWindowVisible(candidate) and target and \
                                "slide show" in win32gui.GetWindowText(candidate).lower() and \
                                target in win32gui.GetWindowText(candidate).lower():
                            matches.append(candidate)
                    except Exception:
                        pass
                try:
                    win32gui.EnumWindows(visit, None)
                except Exception:
                    pass
                if matches:
                    hwnd = matches[0]
            if not hwnd:
                time.sleep(0.2)
        if not hwnd:
            print("Could not find the PowerPoint slide show window")
            return
        self.hwnd = int(hwnd)
        try:
            for _ in range(3):  # PowerPoint sometimes re-places the window right after it opens
                win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST, int(left), int(top), int(w), int(h),
                                      win32con.SWP_SHOWWINDOW)
                time.sleep(0.25)
        except Exception as e:
            print("Could not move PowerPoint slideshow:", e)

    def _run_command(self, cmd, show, pres=None):
        try:
            kind = cmd[0]
            if kind == "restore":
                # Re-open the slide show if its window was closed, or restore it if
                # Windows merely minimized/covered it. Keep this on the COM owner thread.
                if self._index(show) is None and pres is not None:
                    show = self._com(lambda: pres.SlideShowSettings.Run())
                    self._position(show, pres)
                else:
                    try:
                        import win32gui, win32con
                        hwnd = int(getattr(show, "HWND", 0) or self.hwnd)
                        if hwnd and win32gui.IsWindow(hwnd):
                            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                            _, left, top, w, h = self.mon
                            win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST, int(left), int(top),
                                                  int(w), int(h), win32con.SWP_SHOWWINDOW)
                            try:
                                win32gui.SetForegroundWindow(hwnd)
                            except Exception:
                                pass
                        elif pres is not None:
                            show = self._com(lambda: pres.SlideShowSettings.Run())
                            self._position(show, pres)
                    except Exception:
                        if pres is not None:
                            show = self._com(lambda: pres.SlideShowSettings.Run())
                            self._position(show, pres)
                return show
            if kind == "next":
                idx = self._index(show)
                if idx is None:
                    return
                if idx >= self.count:
                    # Let remaining animation clicks run, but never step past the last slide:
                    # PowerPoint would close the show and show a black screen.
                    try:
                        more = int(show.View.GetClickIndex()) < int(show.View.GetClickCount())
                    except Exception:
                        more = False
                    if not more:
                        if self.loop:
                            self._com(lambda: show.View.GotoSlide(1))
                        else:
                            self.events.put(("note", "Last slide – press End show when you are finished"))
                        return
                self._com(lambda: show.View.Next())
            elif kind == "prev":
                self._com(lambda: show.View.Previous())
            elif kind == "goto":
                n = max(1, min(self.count, int(cmd[1])))
                self._com(lambda: show.View.GotoSlide(n))
        except Exception as e:
            self.events.put(("note", f"PowerPoint: {e}"[:110]))

    def run(self):
        stage = "connecting to Microsoft PowerPoint"
        pythoncom = app = pres = show = None
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            app = win32com.client.DispatchEx("PowerPoint.Application")
            # PowerPoint rejects app.Visible = False on some Office installations
            # ("Hiding the application window is not allowed"). Keep the COM
            # application visible to Office, but minimize its editor window after
            # launching the separate slide-show window.
            app.Visible = True
            stage = "opening the presentation"
            pres = app.Presentations.Open(FileName=self.path, ReadOnly=True, Untitled=False, WithWindow=False)
            stage = f"starting the slide show on {self.mon_name}"
            st = pres.SlideShowSettings
            for attr, value in (("ShowPresenterView", False), ("ShowType", 1),
                                ("LoopUntilStopped", -1 if self.loop else 0)):
                try:
                    setattr(st, attr, value)
                except Exception as e:
                    print(f"Could not set {attr}:", e)
            show = st.Run()
            # Minimize only the PowerPoint editor/application window. The slide-show
            # has its own window and is positioned/restored independently below.
            try:
                app.WindowState = 2  # ppWindowMinimized
            except Exception as e:
                print("Could not minimize PowerPoint editor window:", e)
            self._position(show, pres)
            self.count = int(pres.Slides.Count)
            self.events.put(("started", self.count))
            last, fail, ended = None, 0, False
            while True:
                try:
                    cmd = self.cmds.get(timeout=0.4)
                except queue.Empty:
                    cmd = None
                if cmd:
                    if cmd[0] == "end":
                        break
                    show = self._run_command(cmd, show, pres) or show
                idx = self._index(show)
                if idx is None:
                    fail += 1
                    if fail >= 3 and not ended:
                        ended = True
                        self.events.put(("state", 0, True))
                else:
                    fail, ended = 0, False
                    if idx != last:
                        last = idx
                        self.events.put(("state", idx, False))
        except ImportError:
            self.events.put(("start_error", "PowerPoint support missing",
                             "PowerPoint control needs Microsoft PowerPoint and pywin32. Run start.bat again, "
                             "or install pywin32 with: python -m pip install pywin32"))
        except Exception as e:
            self.events.put(("start_error", stage, str(e)))
        finally:
            for fn in (lambda: show.View.Exit(), lambda: pres.Close(), lambda: app.Quit(),
                       lambda: pythoncom.CoUninitialize()):
                try:
                    fn()
                except Exception:
                    pass
            self.events.put(("closed",))


# What a song can have for itself. Everything else (fonts, text colours, animation) is shared.
SONG_BG_KEYS = ("mode", "background", "effect", "image", "bg_media", "brightness", "contrast",
                "saturation", "softness", "effect_opacity", "motion_speed")


class PreviewWorker(threading.Thread):
    """Takes the screenshots for the live previews and builds the small pictures on a background
    thread, so Tk never waits for them.

    Captures active displays at a 60 FPS target. Actual capture rate depends on desktop
    compositor, display refresh, GPU, and the cost of reading/resizing each monitor."""

    SLOW, MOTION = 0.5, 1.0 / 60.0
    VIDEO = 1.0 / 60.0
    HOLD = 1.5                    # keep the fast rate this long after the last change

    def __init__(self, app):
        super().__init__(daemon=True, name="previews")
        self.app = app
        self.stop_flag = threading.Event()
        self.lock = threading.Lock()
        self.req = None
        self.result = None
        self._Point = None
        try:
            class _Point(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
            self._Point = _Point
        except Exception:
            pass

    def set_request(self, req):
        with self.lock:
            self.req = req

    def take_result(self):
        with self.lock:
            res, self.result = self.result, None
        return res

    def stop(self):
        self.stop_flag.set()

    def _cursor(self):
        try:
            pt = self._Point()
            if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
                return pt.x, pt.y
        except Exception:
            pass
        return None

    def run(self):
        try:
            sct = (getattr(mss, "MSS", None) or mss.mss)()  # must be created on this thread
        except Exception as e:
            print("Live previews unavailable:", e)
            return
        last, active_until, prev_small = {}, {}, {}
        try:
            while not self.stop_flag.is_set():
                with self.lock:
                    req = self.req
                if req is None:
                    self.stop_flag.wait(0.05)
                    continue
                now = time.time()
                due, soonest = [], 0.05
                for idx in req["capture"]:
                    fast = req["fast"].get(idx)
                    if fast is None:
                        fast = self.MOTION if now < active_until.get(idx, 0.0) else self.SLOW
                    remaining = last.get(idx, 0.0) + fast - now
                    if remaining <= 0:
                        due.append(idx)
                    else:
                        soonest = min(soonest, remaining)
                if not due:
                    self.stop_flag.wait(max(0.004, soonest))
                    continue
                try:
                    res = self._build(sct, req, due, last, active_until, prev_small)
                    if res["panels"] or res["mirrors"]:
                        with self.lock:
                            if self.result is None:
                                self.result = {"panels": {}, "mirrors": {}}
                            self.result["panels"].update(res["panels"])
                            self.result["mirrors"].update(res["mirrors"])
                except Exception as e:
                    print("preview error:", e)
                    self.stop_flag.wait(0.1)
        finally:
            try:
                sct.close()
            except Exception:
                pass

    def _build(self, sct, req, due, last, active_until, prev_small):
        pos = self._cursor() or req["pointer"]
        mons = {m.idx: m for m in req["mons"]}
        sizes = {idx: (pw, ph) for idx, pw, ph, is_here in req["panels"] if not is_here}
        here = {idx for idx, pw, ph, is_here in req["panels"] if is_here}
        panels, frames = {}, {}
        for idx in due:
            m = mons.get(idx)
            if m is None:
                last[idx] = time.time()
                continue
            if m.virtual:
                frame = self.app.test_frame(m)
                last[idx] = time.time()
            else:
                shot = sct.grab({"left": m.left, "top": m.top, "width": m.w, "height": m.h})
                last[idx] = time.time()
                frame = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
            frames[idx] = frame
            if idx in sizes:
                img = frame.resize(sizes[idx], RESAMPLE, reducing_gap=2.0)
                panels[idx] = img
                # motion detection on a tiny copy: anything changed -> refresh this display faster for a while
                small = img.resize((32, 18), RESAMPLE)
                before = prev_small.get(idx)
                prev_small[idx] = small
                if before is not None and ImageChops.difference(small, before).getbbox():
                    active_until[idx] = last[idx] + self.HOLD
        for idx in here:
            panels[idx] = None  # the control window's own display is drawn black by the app
        mirrors = {}
        for tidx, tw, th, src in req["mirrors"]:
            if src in frames and src in mons:
                mirrors[tidx] = self.app.mirror_frame(frames[src], mons[src], tw, th, pos)
        return {"panels": panels, "mirrors": mirrors}


def flow(box, items, right=0, gap=6, pady=3):
    """Place widgets (children of box) left to right, wrapping to new lines when the box is narrow.
    The last `right` widgets sit against the right edge. `items` may be a function returning the list."""
    def arrange(_=None):
        if not box.winfo_exists():
            return
        all_items = items() if callable(items) else items
        for child in box.winfo_children():
            if child not in all_items:
                child.place_forget()
        natural = sum(w.winfo_reqwidth() + gap for w in all_items) + gap
        width = box.winfo_width() if box.winfo_width() > 1 else natural
        lines, used = [[]], gap
        for w in all_items:
            need = min(w.winfo_reqwidth(), width - 2 * gap) + gap
            if lines[-1] and used + need > width:
                lines.append([])
                used = gap
            lines[-1].append(w)
            used += need
        first_right = all_items[len(all_items) - right:] if right else []
        y = pady
        for line in lines:
            height = max(w.winfo_reqheight() for w in line)
            x = gap
            tail = [w for w in line if w in first_right]
            tail_x = width - sum(w.winfo_reqwidth() + gap for w in tail)
            for w in line:
                if tail and w is tail[0]:
                    x = max(x, tail_x)
                size = min(w.winfo_reqwidth(), width - 2 * gap)
                w.place(x=x, y=y + (height - w.winfo_reqheight()) // 2, width=size)
                x += size + gap
            y += height + 2 * pady
        box.config(width=natural, height=y - pady)
    box.bind("<Configure>", arrange, add="+")
    box.after_idle(arrange)
    return arrange


def wrap_label(label, margin=8):
    """Keep a label's text wrapped to the width it actually has."""
    label.bind("<Configure>", lambda e: label.config(wraplength=max(80, e.width - margin)), add="+")


class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Tanghal Deck")
        self.settings = Settings(SETTINGS_FILE)
        apply_appearance(self.root, self.settings)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{min(1100, sw - 80)}x{min(780, sh - 120)}+40+30")
        self.root.minsize(min(360, sw), min(480, sh - 80))
        self.maximize(self.root)
        self.root.bind("<F11>", lambda e: self.root.attributes("-fullscreen", not self.root.attributes("-fullscreen")))
        self.root.bind("<Escape>", lambda e: self.root.attributes("-fullscreen", False))
        self._seek_hold_until = 0.0
        self.sct = (getattr(mss, "MSS", None) or mss.mss)()
        self.mons = [Mon(i + 1, m) for i, m in enumerate(self.sct.monitors[1:])]
        self.names_file = NAMES_FILE
        try:
            self.display_names = json.loads(self.names_file.read_text(encoding="utf-8"))
        except Exception:
            self.display_names = {}
        self.windows = {}
        self.ndi = {}                              # display number -> running NDI output
        self.test_count = 0                        # never saved: the app always starts in normal mode
        self.test_size = "Medium (640\u00d7360)"
        self.ppt_ctl = self.ppt_remote = None
        self._gal_region = None
        self._drawing = False
        self._gal_job = None
        self.ppt_mon = None
        self.ppt_token = 0
        self.exporter = None
        self.exporter_failed = False
        self.ppt_path = ""
        self.ppt_hi_ready = set()
        self.ppt_loaded = 0
        self.ppt_count = 0
        self.ppt_last_idx = 0
        self.ppt_fail = 0
        self.ppt_ended = False
        self.ppt_cur_src = self.ppt_next_src = None
        self.ppt_cur_photo = self.ppt_next_photo = None
        self.slide_cache = OrderedDict()
        self.ppt_thumbs = []
        self.thumb_photos = {}
        self.temp = []
        self.panels = {}
        self.dialog = None
        self.wheel_targets = {}
        self.cols, self.pw = 3, 280
        self.layout_key = None
        self.page_width = 1000
        self.wide = False                          # Displays on the left, Timer and Media on the right
        self._relayout_job = None
        self._rows_job = None
        self.total = self.remaining = 300
        self.running = self.done = False
        self.end_at = 0.0
        self.sound = tk.BooleanVar(value=self.settings.get("timer_sound"))
        self.hv, self.mv, self.sv = tk.StringVar(value="0"), tk.StringVar(value="5"), tk.StringVar(value="0")
        self.media_loop_var = tk.BooleanVar(value=self.settings.get("media_loop"))
        self.media_mute_var = tk.BooleanVar(value=self.settings.get("media_muted"))
        self.media_vol_var = tk.IntVar(value=self.settings.get("media_volume"))
        self._cfg_cache = {}
        # Keep a separate background decoder for each Timer canvas. The preview
        # and external displays can have different sizes; sharing one decoder lets
        # their frame-size requests overwrite each other and can cause flicker.
        self._timer_bg_owners = {}
        self._timer_bg_path_last = None
        self.lyrics_target = None
        self.lyrics_page = 0
        self.lyrics_style = {"mode": "Praise", "background": "#10091f", "effect": "Praise - Revival Fire", "text_color": "#ffffff",
                             "title_color": "#ffd166", "font_size": 42, "font": "Segoe UI", "image": "",
                             "brightness": 100, "contrast": 100, "saturation": 100,
                             "softness": 0, "effect_opacity": 100, "motion_speed": 100}
        try:
            style_source = LYRICS_STYLE_FILE
            legacy_style = APP_DIR / "lyrics_style.json"
            if not style_source.exists() and legacy_style.exists(): style_source = legacy_style
            saved_style = json.loads(style_source.read_text(encoding="utf-8"))
            if isinstance(saved_style, dict): self.lyrics_style.update(saved_style)
        except Exception: pass
        self.lyrics_songs = self.load_lyrics()
        self.lyrics_folders = self.load_folders()
        self.lyrics_open_folders = set()
        self.lyrics_current_folder = ""          # new songs go into the folder clicked last
        self._editing_song = self._default_bg = None
        self.lyrics_manager = None
        self._last_ptr = None
        self._ptr_dirty = True
        self.preview = PreviewWorker(self)
        self.build_ui()
        self.midi = midi_control.MIDIController(self._midi_action, DATA_DIR / "midi.json")
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self._update_check_running = False
        self._update_skipped_version = None
        self.root.after(900, self._startup_update_flow)
        self.root.bind("<space>", lambda e: self.hotkey(self.toggle))
        self.root.bind("<Key-r>", lambda e: self.hotkey(self.reset))
        self.root.bind_all("<MouseWheel>", self.on_wheel)
        self.preview.start()
        self.remote = remote_access.RemoteAccess(self, DATA_DIR)
        self.tick()
        self.pump_preview()
        self.timer_loop()
        self.media_loop()

    # ---------- shared helpers ----------
    def maximize(self, win):
        try:
            win.state("zoomed")                    # Windows
        except tk.TclError:
            win.attributes("-zoomed", True)        # Linux

    def cfg(self, widget, **kw):
        """widget.config(...) that does nothing when the values are already shown. Re-applying
        identical text or colours still makes Tk redraw the widget, and that adds up."""
        cache = self._cfg_cache.setdefault(str(widget), {})
        changed = {k: v for k, v in kw.items() if k not in cache or cache[k] != v}
        if changed:
            cache.update(changed)
            widget.config(**changed)

    def put_photo(self, p, img):
        ph = p.get("photo")
        if ph is not None and (ph.width(), ph.height()) == img.size:
            ph.paste(img)
        else:
            p["photo"] = ImageTk.PhotoImage(img)
            p["canvas"].itemconfig(p["item"], image=p["photo"])

    def on_wheel(self, e):
        try:
            target = self.wheel_targets.get(str(e.widget.winfo_toplevel()))
        except Exception:
            return
        if target:
            steps = -int(e.delta / 120) * 3 if e.delta else 0
            try:
                target(steps)
            except tk.TclError:
                pass

    def btn(self, parent, text, cmd, big=False, primary=False, small=False, danger=False, width=None):
        if primary:
            bg, fg, hover = ACCENT, ON_ACCENT, mix(ACCENT, "#000000" if ON_ACCENT == "#ffffff" else "#ffffff", 0.2)
        elif danger:
            bg, fg, hover = BTN, BAD, DANGER_HOVER
        else:
            bg, fg, hover = BTN, FG, BTN_HOVER
        b = tk.Button(parent, text=text, command=cmd, bg=bg, fg=fg, activebackground=hover, activeforeground=fg,
                      relief="flat", bd=0, cursor="hand2", highlightthickness=0,
                      font=(UI_FONT, 13 if big else 10, "bold" if big else "normal"),
                      padx=13 if small else 18, pady=10 if big else 6, width=width or 0)
        b.bind("<Enter>", lambda e: b.config(bg=hover))
        b.bind("<Leave>", lambda e: b.config(bg=bg))
        return b

    def card(self, parent, **pack):
        f = tk.Frame(parent, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        f.pack(**pack)
        return f

    def mark_button(self, b, on):
        """Highlight the button for what the screen is showing now."""
        if b is None or not b.winfo_exists():
            return
        bg, fg = (ACCENT, ON_ACCENT) if on else (BTN, FG)
        hover = ACCENT if on else BTN_HOVER
        b.config(bg=bg, fg=fg, activebackground=hover, activeforeground=fg)
        b.bind("<Enter>", lambda e: b.config(bg=hover))
        b.bind("<Leave>", lambda e: b.config(bg=bg))

    def section_head(self, box, title):
        """Title strip of a card, with a small accent marker."""
        head = tk.Frame(box, bg=PANEL)
        head.pack(fill="x")
        tk.Frame(head, bg=ACCENT, width=4).pack(side="left", fill="y")
        tk.Label(head, text=title, bg=PANEL, fg=FG, font=(UI_FONT, 11, "bold"), padx=12, pady=9).pack(side="left")
        return head

    def switch(self, parent, text, var, command):
        """An on/off switch that follows a BooleanVar."""
        f = tk.Frame(parent, bg=CARD)
        c = tk.Canvas(f, width=38, height=20, bg=CARD, cursor="hand2", takefocus=1,
                      highlightthickness=1, highlightbackground=CARD, highlightcolor=ACCENT)
        label = tk.Label(f, text=text, bg=CARD, fg=FG, font=(UI_FONT, 10), cursor="hand2")
        c.pack(side="left")
        label.pack(side="left", padx=(8, 0))

        def draw(*_):
            on = bool(var.get())
            color = ACCENT if on else BTN_HOVER
            c.delete("all")
            c.create_line(11, 11, 29, 11, width=18, capstyle="round", fill=color)
            x = 29 if on else 11
            c.create_oval(x - 7, 4, x + 7, 18, width=0, fill=ON_ACCENT if on else "white")

        def flip(_=None):
            var.set(not var.get())
            command()
        for widget in (c, label):
            widget.bind("<Button-1>", flip)
        c.bind("<Return>", flip)
        trace = var.trace_add("write", draw)
        c.bind("<Destroy>", lambda e: var.trace_remove("write", trace))
        draw()
        return f

    def stepper(self, parent, label, var, high):
        """A number box with large minus and plus buttons."""
        f = tk.Frame(parent, bg=CARD)
        tk.Label(f, text=label, bg=CARD, fg=MUTED, font=(UI_FONT, 9)).pack(anchor="w")
        row = tk.Frame(f, bg=INPUT, highlightthickness=1, highlightbackground=BORDER)
        row.pack(fill="x")

        def step(d):
            try:
                value = int(var.get() or 0)
            except (ValueError, tk.TclError):
                value = 0
            var.set(max(0, min(high, value + d)))
            self.apply_inputs()
        self.btn(row, "−", lambda: step(-1), small=True).pack(side="left", fill="y")
        self.btn(row, "+", lambda: step(1), small=True).pack(side="right", fill="y")
        entry = tk.Entry(row, textvariable=var, width=3, justify="center", font=(UI_FONT, 16), bg=INPUT, fg=FG,
                         insertbackground=FG, relief="flat", highlightthickness=0)
        entry.pack(side="left", fill="x", expand=True, ipady=3)
        entry.bind("<KeyRelease>", lambda e: self.apply_inputs())
        entry.bind("<Up>", lambda e: step(1))
        entry.bind("<Down>", lambda e: step(-1))
        return f

    # ---------- main window ----------
    def build_ui(self):
        r = self.root
        self.drag = Dragger(r)
        self.preview_h = self.timer_size = None     # sizes picked by dragging (None = automatic)
        self.media_extra = 0
        self.card_widths = {}
        self.section_columns = {"displays": "left", "timer": "right", "media": "right"}
        self.load_dashboard()
        self.page = ScrollFrame(r, on_width=self.on_page_width)
        self.page.pack(fill="both", expand=True)
        self.wheel_targets[str(r)] = self.page.scroll
        c = self.page.inner

        top = tk.Frame(c, bg=PANEL)
        top.pack(fill="x")
        brand = tk.Frame(top, bg=PANEL)
        logo = tk.Canvas(brand, width=38, height=38, bg=PANEL, highlightthickness=0)
        logo.pack(side="left", padx=(10, 10), pady=8)
        logo.create_rectangle(1, 4, 37, 30, fill=ACCENT, width=0)          # a screen on a stand
        logo.create_rectangle(16, 30, 22, 34, fill=ACCENT, width=0)
        logo.create_rectangle(9, 34, 29, 37, fill=ACCENT, width=0)
        logo.create_polygon(15, 10, 15, 24, 27, 17, fill=ON_ACCENT)
        name = tk.Frame(brand, bg=PANEL)
        name.pack(side="left")
        tk.Label(name, text="Tanghal Deck", font=(UI_FONT, 16, "bold"), bg=PANEL, fg=FG).pack(anchor="w")
        tk.Label(name, text="Control every screen from one place", font=(UI_FONT, 9), bg=PANEL,
                 fg=MUTED).pack(anchor="w")
        flow(top, [brand,
                   self.btn(top, "Check for updates", self.check_for_updates, small=True),
                   self.btn(top, "▦  Customize", self.open_customize, small=True),
                   self.btn(top, "⚙  Settings", self.open_settings, small=True)], right=3)
        tk.Frame(c, bg=ACCENT, height=2).pack(fill="x")

        # Modern section navigation: quick jumps without replacing existing tools.
        nav = tk.Frame(c, bg=PANEL)
        nav.pack(fill="x", padx=16, pady=(8, 10))
        extra, ends = [], []

        def show_panel(show):
            toggle.config(text="◀  Hide panel" if show else "▶  Open panel")
            nav.after_idle(arrange_nav)

        def toggle_panel():
            show = not self.settings.get("show_nav_panel")
            self.settings.set("show_nav_panel", show)
            self.settings.save()
            show_panel(show)

        toggle = self.btn(nav, "", toggle_panel, small=True)
        self.nav_buttons = {}
        for label, key in (("Overview", "overview"), ("Displays", "displays"),
                           ("Timer", "timer"), ("Media", "media")):
            b = self.btn(nav, label, lambda k=key: self.navigate_section(k), small=True)
            extra.append(b)
            self.nav_buttons[key] = b
        for label, command in (("Remote access", self.open_remote_access),
                               ("Remote control", self.open_remote_control),
                               ("MIDI Control", self.open_midi_control)):
            extra.append(self.btn(nav, label, command, small=True))
        ends.append(self.btn(nav, "Customize", self.open_customize, small=True))
        ends.append(self.btn(nav, "Settings", self.open_settings, small=True))
        arrange_nav = flow(nav, lambda: [toggle] + (extra if self.settings.get("show_nav_panel") else []) + ends,
                           right=2)
        show_panel(self.settings.get("show_nav_panel"))

        tk.Frame(c, bg=ACCENT, height=1).pack(fill="x", pady=(0, 10))

        bar = self.card(c, fill="x", padx=16)

        tools = []

        def group(title):
            tools.append(tk.Label(bar, text=title, bg=CARD, fg=MUTED, font=(UI_FONT, 10, "bold")))

        def add(text, command, **style):
            button = self.btn(bar, text, command, small=True, **style)
            tools.append(button)
            return button

        group("Displays")
        add("Identify", self.identify)
        add("Refresh", self.refresh)
        self.test_btn = add("Test mode", self.open_test_mode)
        group("Remote")
        add("Remote access", self.open_remote_access)
        add("Control another PC", self.open_remote_control)
        add("●  Camera & Live", lambda: open_camera(self), primary=True)
        add("Close all", self.close_all, danger=True)
        flow(bar, tools, right=1, pady=5)

        status = tk.Frame(c, bg=BG)
        status.pack(fill="x", padx=16, pady=(4, 0))
        self.bar_status = tk.Label(status, text="", bg=BG, fg=ACCENT_TXT, font=(UI_FONT, 9))
        self.mouse_lbl = tk.Label(status, text="", bg=BG, fg=MUTED, font=(UI_FONT, 9), anchor="e")
        flow(status, [self.bar_status, self.mouse_lbl], right=1, pady=0)

        # the columns for a wide window; made before the sections so that the sections draw on top
        self.columns = tk.Frame(c, bg=BG)
        self.columns.columnconfigure(0, weight=1)
        self.left_col, self.right_col = tk.Frame(self.columns, bg=BG), tk.Frame(self.columns, bg=BG)
        self.left_col.grid(row=0, column=0, sticky="nsew")
        self.right_col.grid(row=0, column=1, sticky="nsew")
        self.columns.rowconfigure(0, weight=1)
        self.columns.columnconfigure(0, weight=1)
        self.columns.columnconfigure(1, weight=0)
        # Bottom-docked sections share a full-width row; Timer and Media can sit side by side.
        self.bottom_col = tk.Frame(c, bg=BG)
        self.bottom_split = tk.PanedWindow(self.bottom_col, orient="horizontal", bg=BG,
                                           sashwidth=10, sashrelief="flat", bd=0,
                                           opaqueresize=True, showhandle=False)
        self.bottom_split.pack(fill="both", expand=True)
        self.bottom_left_col = tk.Frame(self.bottom_split, bg=BG)
        self.bottom_right_col = tk.Frame(self.bottom_split, bg=BG)
        self.bottom_split.add(self.bottom_left_col, minsize=260, stretch="always")
        self.bottom_split.add(self.bottom_right_col, minsize=260, stretch="always")
        self.sections = {key: tk.Frame(c, bg=BG) for key in SECTIONS}
        shows, timer, media = (self.sections[key] for key in SECTIONS)
        shows_head = self.section_head(self.card(shows, fill="x", padx=16, pady=(4, 0)), "Displays")
        self.bind_section_drag("displays", shows_head)
        self.panels_frame = tk.Frame(shows, bg=BG)
        self.panels_frame.pack(fill="x", padx=6)
        self.build_panels()
        self.drag.grip(shows, self.current_preview_height, self.set_preview_height,
                       self.reset_display_sizes).pack(fill="x", padx=16)

        box = self.card(timer, fill="x", padx=16, pady=(4, 0))
        timer_head = self.section_head(box, "Timer")
        self.bind_section_drag("timer", timer_head)
        body = tk.Frame(box, bg=CARD)
        body.pack(fill="x", padx=16, pady=16)
        screen = tk.Frame(body, bg="black")
        self.digits = TimerFace(screen, DIGITS_FONT, width=300, height=230)
        self.digits.pack(expand=True, fill="both", padx=8, pady=8)
        side = tk.Frame(body, bg=CARD)

        row = tk.Frame(side, bg=CARD)
        row.pack(fill="x")
        self.play_btn = self.btn(row, "Start", self.toggle, big=True, primary=True, width=8)
        self.play_btn.pack(side="left", expand=True, fill="x", padx=(0, 4))
        self.btn(row, "Reset", self.reset, big=True, width=8).pack(side="left", expand=True, fill="x", padx=(4, 0))

        row = tk.Frame(side, bg=CARD)
        row.pack(fill="x", pady=12)
        for n, (label, var, hi) in enumerate((("Hours", self.hv, 99), ("Minutes", self.mv, 59),
                                              ("Seconds", self.sv, 59))):
            self.stepper(row, label, var, hi)
        steppers = row.winfo_children()

        def arrange_time(e, cells=steppers, box=row):
            columns = 3 if e.width >= 370 else 1          # one under another on a narrow window
            for i in range(3):
                box.columnconfigure(i, weight=1 if i < columns else 0, uniform="time" if i < columns else "")
                cells[i].grid(row=i // columns, column=i % columns, sticky="ew",
                              padx=(0 if i % columns == 0 else 8, 0), pady=2)
        for i, cell in enumerate(steppers):
            cell.grid(row=0, column=i, sticky="ew")
        row.bind("<Configure>", arrange_time)

        row = tk.Frame(side, bg=CARD)
        row.pack(fill="x")
        for n, (label, sec) in enumerate((("1 min", 60), ("5 min", 300), ("10 min", 600), ("25 min", 1500),
                                          ("1 hour", 3600))):
            self.btn(row, label, lambda s=sec: self.set_time(s), small=True)
        flow(row, row.winfo_children(), gap=2)
        row = tk.Frame(side, bg=CARD)
        row.pack(fill="x", pady=(12, 0))
        self.timer_pickers = []
        for n, (label, key, choices) in enumerate((("Timer style", "timer_style", TIMER_STYLES),
                                                   ("Timer color", "timer_color", list(TIMER_COLORS)),
                                                   ("When time is up", "timer_overtime", TIMER_EFFECTS))):
            row.columnconfigure(n % 2, weight=1, uniform="look")
            cell = tk.Frame(row, bg=CARD)
            cell.grid(row=n // 2, column=n % 2, columnspan=2 if n == 2 else 1, sticky="ew",
                      padx=(8 if n == 1 else 0, 0), pady=(8 if n == 2 else 0, 0))
            tk.Label(cell, text=label, bg=CARD, fg=MUTED, font=(UI_FONT, 9)).pack(anchor="w")
            box = ttk.Combobox(cell, values=list(choices), state="readonly", width=14, font=(UI_FONT, 10))
            box.set(self.settings.get(key))
            box.pack(fill="x")

            def picked(_=None, key=key, box=box):
                self.settings.set(key, box.get())
                self.settings.save()
                self.root.focus_set()          # so Space and R work on the timer again
            box.bind("<<ComboboxSelected>>", picked)
            self.timer_pickers.append((key, box))
        looks = row.winfo_children()

        def arrange_looks(e, cells=looks):
            for i, cell in enumerate(cells):
                if e.width < 340:
                    cell.grid_configure(row=i, column=0, columnspan=2, padx=0, pady=(0 if i == 0 else 8, 0))
                else:
                    cell.grid_configure(row=i // 2, column=i % 2, columnspan=2 if i == 2 else 1,
                                        padx=(8 if i == 1 else 0, 0), pady=(8 if i == 2 else 0, 0))
        row.bind("<Configure>", arrange_looks)

        # Optional custom still / animated / video background for the timer.
        bg_row = tk.Frame(side, bg=CARD)
        bg_row.pack(fill="x", pady=(12, 0))
        tk.Label(bg_row, text="Timer background", bg=CARD, fg=MUTED,
                 font=(UI_FONT, 9)).pack(anchor="w")
        bg_actions = tk.Frame(bg_row, bg=CARD)
        bg_actions.pack(fill="x", pady=(3, 0))
        self.timer_bg_label = tk.Label(bg_actions, text="No background selected", bg=CARD, fg=FG,
                                       anchor="w", font=(UI_FONT, 9))
        wrap_label(self.timer_bg_label)
        self.btn(bg_actions, "Clear", self.clear_timer_background, small=True).pack(side="right", padx=(4, 0))
        self.btn(bg_actions, "Browse…", self.browse_timer_background, small=True).pack(side="right")
        self.timer_bg_label.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.refresh_timer_background_label()

        self.switch(side, "Alarm sound", self.sound, self.sound_toggled).pack(anchor="w", pady=(12, 0))

        def arrange(wide):
            screen.grid(row=0, column=0, sticky="nsew")
            side.grid(row=0 if wide else 1, column=1 if wide else 0, sticky="new",
                      padx=(16 if wide else 0, 0), pady=(0 if wide else 12, 0))
            body.columnconfigure(0, weight=1)
            body.columnconfigure(1, minsize=380 if wide else 0)
        arrange(True)
        self.arrange_timer = arrange
        body.bind("<Configure>", lambda e: arrange(not self.wide and e.width >= 860))

        self.drag.grip(timer, lambda: self.timer_size or self.auto_timer_size(),
                       self.set_timer_size, lambda: self.set_timer_size(None)).pack(fill="x", padx=16, pady=2)

        self.build_media_card(media)
        self.drag.grip(media, lambda: self.media_extra, self.set_media_extra,
                       lambda: self.set_media_extra(0)).pack(fill="x", padx=16, pady=(2, 4))
        self.tip = tk.Label(c, text="Space starts or pauses, R resets. Press Esc inside a display window to close it.",
                 bg=BG, fg=MUTED, font=(UI_FONT, 10), wraplength=600)
        c.bind("<Configure>", lambda e: self.tip.config(wraplength=max(200, e.width - 32)), add="+")
        self.apply_dashboard()
        self.set_media_extra(self.media_extra)

    def navigate_section(self, key):
        """Scroll to a dashboard section using the modern navigation strip."""
        if key == "overview":
            self.page.canvas.yview_moveto(0)
            return
        frame = self.sections.get(key)
        if frame is None or key in self.hidden:
            messagebox.showinfo("Section hidden", "This section is currently hidden. Use Customize to show it again.",
                                parent=self.root)
            return
        self.root.update_idletasks()
        canvas = self.page.canvas
        total = max(1, self.page.inner.winfo_height())
        y = frame.winfo_rooty() - canvas.winfo_rooty() + canvas.canvasy(0)
        canvas.yview_moveto(max(0.0, min(1.0, y / total)))

    # ---------- application updates ----------
    def check_for_updates(self, silent=False):
        if not getattr(sys, "frozen", False):
            if not silent:
                messagebox.showinfo("Updates", "Automatic installation is available in the installed Windows version.\n\nYou can download the latest installer from:\nhttps://github.com/GelloCruz/TanghalDeck/releases/latest", parent=self.root)
            return
        if latest_release is None:
            if not silent:
                messagebox.showerror("Updates", "The updater module is unavailable. Please reinstall Tanghal Deck.", parent=self.root)
            return
        if self._update_check_running:
            return
        self._update_check_running = True
        if not silent:
            self.bar_status.config(text="Checking for updates…")

        def worker():
            try:
                release = latest_release()
                error = None
            except Exception as exc:
                release, error = None, exc
            def finish():
                self._update_check_running = False
                self.bar_status.config(text="")
                if error:
                    if not silent:
                        messagebox.showwarning("Update check", f"Could not check GitHub for updates.\n\n{error}\n\nPlease check your internet connection or visit the Releases page.", parent=self.root)
                    return
                current = version_tuple(APP_VERSION)
                available = version_tuple(release["version"])
                if available <= current:
                    if not silent:
                        messagebox.showinfo("Tanghal Deck is up to date", f"You are using version {APP_VERSION}.\n\nNo newer version is available.", parent=self.root)
                    return
                if self._update_skipped_version == release["version"] and silent:
                    return
                self.show_update_dialog(release)
            try:
                self.root.after(0, finish)
            except tk.TclError:
                pass
        threading.Thread(target=worker, daemon=True).start()

    def _startup_update_flow(self):
        """Show post-update notes before starting the next background update check."""
        if not self.show_pending_update_notes():
            self.root.after(1800, lambda: self.check_for_updates(silent=True))

    def show_pending_update_notes(self):
        """Show release notes once after a successful in-app update."""
        pending_file = DATA_DIR / "pending_update.json"
        seen_version_file = DATA_DIR / "last_seen_version.txt"
        payload = {}
        if pending_file.exists():
            try:
                payload = json.loads(pending_file.read_text(encoding="utf-8-sig"))
            except Exception:
                # Leave malformed data for diagnosis rather than repeatedly showing
                # a broken dialog on every launch.
                try:
                    pending_file.rename(pending_file.with_suffix(".invalid"))
                except OSError:
                    pass
                payload = {}

        # Compatibility path: the v1.1.4 updater cannot write pending_update.json.
        # Bundle release notes with the new app and show them once per app version.
        if not payload:
            try:
                last_seen = seen_version_file.read_text(encoding="utf-8").strip()
            except OSError:
                last_seen = ""
            if last_seen == APP_VERSION:
                return False
            bundled_notes = APP_DIR / "RELEASE_NOTES.md"
            if not bundled_notes.exists():
                return False
            payload = {
                "version": APP_VERSION,
                "notes": bundled_notes.read_text(encoding="utf-8-sig").strip(),
                "url": f"https://github.com/GelloCruz/TanghalDeck/releases/tag/v{APP_VERSION}",
            }

        version = str(payload.get("version", "")).strip()
        notes = str(payload.get("notes", "") or "").strip()
        if not version:
            return False

        # Show only the section for the installed version. This works for future
        # releases automatically while preserving the complete history on GitHub.
        version_key = version[1:] if version.lower().startswith("v") else version
        heading_pattern = rf"(?m)^#\s+v?{re.escape(version_key)}\s*$"
        heading_match = re.search(heading_pattern, notes)

        if heading_match:
            section_start = heading_match.end()
            next_heading = re.search(r"(?m)^#{1,6}\s+", notes[section_start:])
            section_end = (
                section_start + next_heading.start()
                if next_heading else len(notes)
            )
            notes = notes[section_start:section_end].strip()
            if not notes:
                notes = "No changes were listed for this version."
        elif not notes:
            notes = "No release notes were provided."
        else:
            # If the release body is plain text without version headings, retain it.
            pass

        # Render common Markdown release-note syntax as clean readable text.
        notes = re.sub(r"(?m)^#{1,6}\s*", "", notes)
        notes = re.sub(r"(?m)^\s*[-*]\s+", "• ", notes)
        notes = notes.replace("**", "").replace("`", "")

        dialog = tk.Toplevel(self.root)
        dialog.title("What's New in Tanghal Deck")
        dialog.transient(self.root)
        dialog.resizable(True, True)
        dialog.configure(bg=CARD)
        dialog.geometry("540x480")
        dialog.minsize(440, 360)
        dialog.grab_set()

        tk.Label(
            dialog, text="Update successfully installed",
            bg=CARD, fg=GOOD, font=(UI_FONT, 10, "bold")
        ).pack(anchor="w", padx=22, pady=(20, 4))
        tk.Label(
            dialog, text=f"What's New in Tanghal Deck {version}",
            bg=CARD, fg=FG, font=(UI_FONT, 17, "bold")
        ).pack(anchor="w", padx=22, pady=(0, 8))
        tk.Label(
            dialog, text="Here are the improvements included in this update.",
            bg=CARD, fg=MUTED, font=(UI_FONT, 9)
        ).pack(anchor="w", padx=22, pady=(0, 12))

        notes_frame = tk.Frame(dialog, bg=CARD)
        notes_frame.pack(fill="both", expand=True, padx=22, pady=(0, 12))
        notes_text = tk.Text(
            notes_frame, wrap="word", height=12, bg=INPUT, fg=FG,
            insertbackground=FG, relief="flat", borderwidth=0,
            padx=12, pady=10, font=(UI_FONT, 10), spacing1=2, spacing3=5
        )
        notes_scroll = ttk.Scrollbar(notes_frame, orient="vertical", command=notes_text.yview)
        notes_text.configure(yscrollcommand=notes_scroll.set)
        notes_scroll.pack(side="right", fill="y")
        notes_text.pack(side="left", fill="both", expand=True)
        notes_text.insert("1.0", notes[:12000])
        notes_text.configure(state="disabled")

        buttons = tk.Frame(dialog, bg=CARD)
        buttons.pack(fill="x", padx=22, pady=(0, 18))

        def close_notes():
            try:
                seen_version_file.write_text(version, encoding="utf-8")
                pending_file.unlink(missing_ok=True)
            except OSError:
                pass
            dialog.destroy()
            self.root.after(1500, lambda: self.check_for_updates(silent=True))

        if payload.get("url"):
            def open_release():
                import webbrowser
                webbrowser.open(str(payload["url"]))
            self.btn(buttons, "View Release", open_release, small=True).pack(side="left")

        self.btn(buttons, "Got it", close_notes, small=True, primary=True).pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW", close_notes)
        dialog.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - dialog.winfo_width()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - dialog.winfo_height()) // 2
        dialog.geometry(f"+{max(0, x)}+{max(0, y)}")
        return True

    def show_update_dialog(self, release):
        version = release["version"]
        dialog = tk.Toplevel(self.root)
        dialog.title("Tanghal Deck Update")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.configure(bg=CARD)
        dialog.geometry("560x440")
        dialog.minsize(520, 420)
        dialog.grab_set()

        tk.Label(
            dialog, text="A new version is ready",
            bg=CARD, fg=FG, font=(UI_FONT, 16, "bold")
        ).pack(anchor="w", padx=22, pady=(18, 4))
        tk.Label(
            dialog, text=f"Installed: {APP_VERSION}     Available: {version}",
            bg=CARD, fg=MUTED, font=(UI_FONT, 9)
        ).pack(anchor="w", padx=22, pady=(0, 12))

        tk.Label(
            dialog, text="WHAT'S NEW",
            bg=CARD, fg=ACCENT_TXT, font=(UI_FONT, 9, "bold")
        ).pack(anchor="w", padx=22, pady=(0, 5))

        # Keep the action buttons and status visible at the bottom of the dialog.
        buttons = tk.Frame(dialog, bg=CARD)
        buttons.pack(side="bottom", fill="x", padx=20, pady=(8, 16))

        status = tk.Label(
            dialog,
            text=f"Ready to download Tanghal Deck {version}.",
            bg=CARD, fg=MUTED, font=(UI_FONT, 9)
        )
        status.pack(side="bottom", anchor="w", padx=22, pady=(8, 2))

        progress = ttk.Progressbar(
            dialog, mode="determinate", maximum=100, length=450
        )

        # Release notes use the remaining space above the fixed bottom controls.
        notes_frame = tk.Frame(dialog, bg=CARD)
        notes_frame.pack(side="top", fill="both", expand=True, padx=22)

        notes_text = tk.Text(
            notes_frame, wrap="word", height=5, bg=INPUT, fg=FG,
            insertbackground=FG, relief="flat", borderwidth=0,
            padx=10, pady=8, font=(UI_FONT, 9), spacing1=2, spacing3=4
        )
        notes_scroll = ttk.Scrollbar(
            notes_frame, orient="vertical", command=notes_text.yview
        )
        notes_text.configure(yscrollcommand=notes_scroll.set)
        notes_scroll.pack(side="right", fill="y")
        notes_text.pack(side="left", fill="both", expand=True)

        update_notes = str(
            release.get("notes") or "No release notes were provided."
        )[:12000]
        update_notes = re.sub(r"(?m)^#{1,6}\s*", "", update_notes)
        update_notes = re.sub(r"(?m)^\s*[-*]\s+", "• ", update_notes)
        update_notes = update_notes.replace("**", "").replace("`", "")
        notes_text.insert("1.0", update_notes)
        notes_text.configure(state="disabled")

        def skip():
            self._update_skipped_version = version
            dialog.destroy()

        def format_bytes(value):
            value = float(value)
            for unit in ("B", "KB", "MB", "GB"):
                if value < 1024 or unit == "GB":
                    return f"{value:.1f} {unit}"
                value /= 1024

        def set_buttons_enabled(enabled):
            for child in buttons.winfo_children():
                child.configure(state=("normal" if enabled else "disabled"))

        def download_failed(exc):
            try:
                progress.stop()
                status.config(text="Download failed. You can try again.")
                messagebox.showerror(
                    "Update failed", f"Could not download and verify the update.\n\n{exc}",
                    parent=dialog
                )
                set_buttons_enabled(True)
            except tk.TclError:
                pass

        def install_ready(installer):
            try:
                progress.stop()
                progress.configure(mode="determinate", maximum=100, value=100)
                status.config(text="Download verified. Closing Tanghal Deck and starting setup...")
                set_buttons_enabled(False)
                dialog.update_idletasks()

                def handoff():
                    try:
                        launch_installer_after_exit(
                            installer,
                            sys.executable,
                            os.getpid(),
                            version=release.get("version", ""),
                            notes=release.get("notes", ""),
                            release_url=release.get("html_url", ""),
                        )
                        dialog.destroy()
                        self.quit()
                    except Exception as exc:
                        messagebox.showerror(
                            "Update failed",
                            f"Could not start the installer.\n\n{exc}",
                            parent=dialog
                        )
                        set_buttons_enabled(True)

                dialog.after(500, handoff)
            except tk.TclError:
                pass

        def begin_download():
            set_buttons_enabled(False)
            progress.pack(fill="x", padx=22, pady=(8, 2))
            progress.configure(mode="indeterminate", value=0)
            progress.start(12)
            status.config(text="Connecting to GitHub...")

            def report(done, total):
                def update_progress():
                    try:
                        if total > 0:
                            progress.stop()
                            percent = min(100, int(done * 100 / total))
                            progress.configure(mode="determinate", maximum=100, value=percent)
                            status.config(
                                text=f"Downloading update... {format_bytes(done)} / "
                                     f"{format_bytes(total)} ({percent}%)"
                            )
                        else:
                            if progress.cget("mode") != "indeterminate":
                                progress.stop()
                                progress.configure(mode="indeterminate")
                                progress.start(12)
                            status.config(text=f"Downloading update... {format_bytes(done)} received")
                    except tk.TclError:
                        pass
                try:
                    self.root.after(0, update_progress)
                except tk.TclError:
                    pass

            def work():
                try:
                    installer = download_installer(
                        release["url"],
                        progress=report,
                        sha256=release.get("sha256"),
                        checksum_url=release.get("checksum_url"),
                    )
                    self.root.after(0, lambda: install_ready(installer))
                except Exception as exc:
                    try:
                        self.root.after(0, lambda error=str(exc): download_failed(error))
                    except tk.TclError:
                        pass

            threading.Thread(target=work, daemon=True).start()

        self.btn(buttons, "Download and Install", begin_download, small=True, primary=True).pack(side="right", padx=(6, 0))
        self.btn(buttons, "Later", skip, small=True).pack(side="right")
        dialog.protocol("WM_DELETE_WINDOW", skip)
        dialog.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - dialog.winfo_width()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - dialog.winfo_height()) // 2
        dialog.geometry(f"+{max(0, x)}+{max(0, y)}")

    def on_page_width(self, width):
        self.page_width = width
        if self._relayout_job:
            self.root.after_cancel(self._relayout_job)
        self._relayout_job = self.root.after(100, self.relayout)

    def side_width(self):
        """Width of the Timer and Media column: enough for the row of media buttons at any text size."""
        return max(520, self.media_buttons.winfo_reqwidth() + 72)

    def fits_two_columns(self):
        """Use the full dashboard layout when any section is docked beside/below Displays."""
        shown = [k for k in SECTIONS if k not in self.hidden]
        has_side = any(k != "displays" and self.section_columns.get(k, "right") == "right"
                       for k in shown)
        has_bottom = any(k != "displays" and self.section_columns.get(k, "right") == "bottom"
                         for k in shown)
        return ("displays" in shown and (has_side or has_bottom) and bool(self.shown_mons())
                and self.page_width >= 720)

    def displays_width(self):
        # Displays only shares horizontal space with a right-docked section when
        # Displays itself is in the left column. If Displays is bottom-docked,
        # it spans the full dashboard width.
        has_side = (self.section_columns.get("displays", "left") == "left" and
                    any(k != "displays" and k not in self.hidden
                        and self.section_columns.get(k, "right") == "right" for k in SECTIONS))
        return self.page_width - (self.side_width() if self.wide and has_side else 0)

    def auto_timer_size(self):
        return max(36, min(130, int((self.side_width() if self.wide else self.page_width) / 7)))

    def relayout(self):
        self._relayout_job = None
        if self.fits_two_columns() != self.wide:
            self.apply_dashboard()
            self.layout_key = None
        width = max(300, self.displays_width() - 24)
        cols = max(1, min(max(1, len(self.shown_mons())), width // 340))
        pw = max(180, min(460, width // cols - 44)) // 20 * 20
        size = self.auto_timer_size()
        self.digits.config(height=int((self.timer_size or size) * 1.7))
        if (cols, pw) != self.layout_key:
            self.layout_key = (cols, pw)
            self.cols, self.pw = cols, pw
            self.build_panels()

    # ---------- dashboard customizing ----------
    def load_dashboard(self):
        try:
            data = json.loads(DASHBOARD_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        order = [k for k in data.get("order", []) if k in SECTIONS]
        self.order = order + [k for k in SECTIONS if k not in order]
        self.hidden = set(data.get("hidden", []))       # sections, displays and card buttons
        self.preview_h = data.get("preview_h")
        self.timer_size = data.get("timer_size")
        self.media_extra = data.get("media_extra", 0)
        self.card_widths = {int(k): v for k, v in data.get("card_widths", {}).items()}
        saved_columns = data.get("section_columns", {})
        for key in SECTIONS:
            if saved_columns.get(key) in ("left", "right", "bottom"):
                self.section_columns[key] = saved_columns[key]

    def save_dashboard(self):
        data = dict(order=self.order, hidden=sorted(self.hidden), preview_h=self.preview_h,
                    timer_size=self.timer_size, media_extra=self.media_extra, card_widths=self.card_widths,
                    section_columns=self.section_columns)
        try:
            DASHBOARD_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError as e:
            print("could not save the dashboard:", e)

    def shown_mons(self):
        return [m for m in self.mons if f"display:{m.idx}" not in self.hidden]

    def apply_dashboard(self):
        for frame in self.sections.values():
            frame.pack_forget()
        self.columns.pack_forget()
        self.bottom_col.pack_forget()
        self.tip.pack_forget()
        self.wide = self.fits_two_columns()

        if self.wide:
            self.arrange_timer(False)
            self.arrange_media(False)
            has_side = any(k != "displays" and k not in self.hidden
                           and self.section_columns.get(k, "right") == "right" for k in SECTIONS)
            if self.section_columns.get("displays") == "bottom":
                # Timer and Media share the upper row with flexible widths.
                self.columns.columnconfigure(0, weight=1, minsize=260)
                self.columns.columnconfigure(1, weight=1, minsize=260)
            else:
                self.columns.columnconfigure(0, weight=1)
                self.columns.columnconfigure(1, weight=0, minsize=self.side_width() if has_side else 0)
            self.left_col.grid_configure(sticky="nsew")
            self.right_col.grid_configure(sticky="nsew")
            self.columns.pack(fill="both", expand=True)

        bottom_items = [k for k in self.order if k not in self.hidden
                        and self.section_columns.get(k, "right") == "bottom"]
        bottom_slots = {k: (self.bottom_left_col if i % 2 == 0 else self.bottom_right_col)
                        for i, k in enumerate(bottom_items)}

        for key in self.order:
            if key in self.hidden:
                continue
            dock = self.section_columns.get(key, "right")
            if self.wide and dock == "bottom":
                # Any section, including Displays, can occupy the full-width
                # bottom docking row.
                self.sections[key].pack(fill="both", expand=True, in_=bottom_slots[key], padx=0)
            elif self.wide:
                column = self.left_col if dock == "left" or key == "displays" else self.right_col
                self.sections[key].pack(fill="both" if key == "displays" else "x",
                                        expand=(key == "displays"), in_=column)
            else:
                self.sections[key].pack(fill="x", in_=self.page.inner)

        if self.wide and bottom_items:
            # Bottom row spans the available width. The sash is user-draggable,
            # so Timer and Media can have independent widths instead of fixed 50/50.
            panes = list(self.bottom_split.panes())
            if str(self.bottom_left_col) not in panes:
                self.bottom_split.add(self.bottom_left_col, minsize=260, stretch="always")
            if len(bottom_items) >= 2:
                if str(self.bottom_right_col) not in list(self.bottom_split.panes()):
                    self.bottom_split.add(self.bottom_right_col, minsize=260, stretch="always")
            elif str(self.bottom_right_col) in list(self.bottom_split.panes()):
                self.bottom_split.forget(self.bottom_right_col)
            bottom_has_displays = "displays" in bottom_items
            self.bottom_col.pack(fill="both" if bottom_has_displays else "x",
                                 expand=bottom_has_displays, pady=(0, 4))
        else:
            for pane in (self.bottom_left_col, self.bottom_right_col):
                if str(pane) in list(self.bottom_split.panes()):
                    self.bottom_split.forget(pane)
        self.tip.pack(pady=(0, 14))

    def bind_section_drag(self, key, handle):
        """Dock dashboard sections with a live, colored drop-zone preview."""
        handle.configure(cursor="fleur")
        for child in handle.winfo_children():
            try:
                child.configure(cursor="fleur")
            except tk.TclError:
                pass
        state = {"start": None, "target": None, "zone": None, "overlay": None}

        def hide_preview():
            overlay = state.get("overlay")
            if overlay is not None:
                try:
                    overlay.destroy()
                except tk.TclError:
                    pass
            state["overlay"] = None

        def preview(widget, zone):
            hide_preview()
            try:
                x, y = widget.winfo_rootx(), widget.winfo_rooty()
                w, h = max(80, widget.winfo_width()), max(60, widget.winfo_height())
                if zone == "left":
                    x, w = x, w // 2
                elif zone == "right":
                    x, w = x + w // 2, w - w // 2
                elif zone == "top":
                    h = h // 2
                else:  # bottom docking preview
                    y, h = y + h * 3 // 4, max(40, h // 4)
                overlay = tk.Toplevel(self.root)
                state["overlay"] = overlay
                overlay.overrideredirect(True)
                overlay.attributes("-topmost", True)
                try:
                    overlay.attributes("-disabled", True)  # keep the drag pointer events on the dashboard
                except tk.TclError:
                    pass
                try:
                    overlay.attributes("-alpha", 0.38)
                except tk.TclError:
                    pass
                overlay.configure(bg=ACCENT)
                overlay.geometry(f"{w}x{h}+{x}+{y}")
                tk.Frame(overlay, bg=ACCENT, highlightthickness=4,
                         highlightbackground=GOOD).pack(fill="both", expand=True)
            except tk.TclError:
                hide_preview()

        def locate(event):
            visible = [k for k in self.order if k not in self.hidden and k != key]
            for other in visible:
                widget = self.sections[other]
                if not widget.winfo_ismapped():
                    continue
                x, y = widget.winfo_rootx(), widget.winfo_rooty()
                w, h = widget.winfo_width(), widget.winfo_height()
                if x <= event.x_root <= x + w and y <= event.y_root <= y + h:
                    rx = (event.x_root - x) / max(1, w)
                    ry = (event.y_root - y) / max(1, h)
                    # Four colored docking zones: left, right, top, and bottom.
                    if other == "displays":
                        # Drop on the lower band of Displays to dock the dragged section
                        # in the full-width row beneath Displays.
                        if ry >= 0.68:
                            zone = "bottom"
                        elif ry <= 0.24:
                            zone = "top"
                        elif rx <= 0.22:
                            zone = "left"
                        elif rx >= 0.78:
                            zone = "right"
                        else:
                            zone = "top"
                    else:
                        # Side edges split columns; the lower band joins the bottom row.
                        if ry >= 0.72:
                            zone = "bottom"
                        elif rx <= 0.24:
                            zone = "left"
                        elif rx >= 0.76:
                            zone = "right"
                        elif ry <= 0.28:
                            zone = "top"
                        else:
                            zone = "bottom"
                    return other, zone
            return None, None

        def press(event):
            state["start"] = (event.x_root, event.y_root)
            state["target"] = state["zone"] = None
            handle.configure(relief="raised")

        def motion(event):
            if state["start"] is None:
                return
            # Ignore an ordinary click; activate docking after a small drag threshold.
            if abs(event.x_root - state["start"][0]) + abs(event.y_root - state["start"][1]) < 7:
                return
            target, zone = locate(event)
            state["target"], state["zone"] = target, zone
            if target:
                preview(self.sections[target], zone)
            else:
                hide_preview()

        def release(event):
            if state["start"] is None:
                return
            state["start"] = None
            handle.configure(relief="flat")
            hide_preview()
            target, zone = state["target"], state["zone"]
            if target is None:
                return
            if zone in ("left", "right", "bottom"):
                self.section_columns[key] = zone
            elif zone == "top":
                self.section_columns[key] = self.section_columns.get(target, "right")
            self.order.remove(key)
            if target == "displays" and zone == "bottom":
                # Displays remains the top/full-width section; bottom-docked sections
                # are laid out as a two-column row beneath it.
                self.section_columns["displays"] = "left"
                self.order.insert(0, "displays")
                bottom_order = [k for k in self.order if k != "displays"
                                and self.section_columns.get(k) == "bottom"]
                if key not in bottom_order:
                    bottom_order.append(key)
                self.order = ["displays"] + bottom_order + [k for k in self.order
                           if k != "displays" and k not in bottom_order]
            else:
                target_index = self.order.index(target)
                insert_at = target_index if zone == "top" else target_index + 1
                self.order.insert(insert_at, key)
            self.apply_dashboard()
            self.layout_key = None
            self.relayout()
            self.save_dashboard()

        for widget in (handle, *handle.winfo_children()):
            widget.bind("<ButtonPress-1>", press, add="+")
            widget.bind("<B1-Motion>", motion, add="+")
            widget.bind("<ButtonRelease-1>", release, add="+")

    def open_customize(self):
        old = getattr(self, "customize_win", None)
        if old is not None and old.winfo_exists():
            old.lift()
            return
        win = self.customize_win = tk.Toplevel(self.root)
        win.title("Customize dashboard")
        win.configure(bg=BG, padx=16, pady=12)
        win.transient(self.root)
        win.resizable(False, False)

        def changed():
            self.apply_dashboard()
            self.layout_key = None
            self.relayout()
            self.save_dashboard()

        def heading(parent, text):
            tk.Label(parent, text=text, bg=BG, fg=MUTED, font=(UI_FONT, 9, "bold")).pack(anchor="w", pady=(8, 2))

        def check(parent, text, key):
            var = tk.BooleanVar(win, value=key not in self.hidden)

            def toggle():
                self.hidden.discard(key) if var.get() else self.hidden.add(key)
                changed()

            box = tk.Checkbutton(parent, text=text, variable=var, command=toggle, bg=BG, fg=FG, selectcolor=INPUT,
                                 activebackground=BG, activeforeground=FG, anchor="w")
            box.var = var
            return box

        def move(key, step):
            i = self.order.index(key)
            j = max(0, min(len(self.order) - 1, i + step))
            self.order[i], self.order[j] = self.order[j], self.order[i]
            fill()
            changed()

        def reset():
            self.order, self.hidden = list(SECTIONS), set()
            self.section_columns = {"displays": "left", "timer": "right", "media": "right"}
            self.card_widths, self.preview_h = {}, None
            self.set_timer_size(None)
            self.set_media_extra(0)
            fill()
            changed()

        # Dashboard layout presets. These are applied immediately and saved, while
        # the existing drag-and-drop docking remains available for finer changes.
        layout_presets = {
            "Balanced — Displays left, Timer + Media right": {
                "displays": "left", "timer": "right", "media": "right",
            },
            "Presentation — Displays top, Media middle, Timer bottom": {
                # A compact, full-width vertical stack with Media between Displays and Timer.
                "displays": "left", "media": "left", "timer": "left",
            },
            "Presentation — Displays top, Timer middle, Media bottom": {
                # Same compact full-width stack, with Timer above Media.
                "displays": "left", "timer": "left", "media": "left",
            },
            "Timer focus — Displays left, Timer right, Media bottom": {
                "displays": "left", "timer": "right", "media": "bottom",
            },
            "Media focus — Displays left, Media right, Timer bottom": {
                "displays": "left", "timer": "bottom", "media": "right",
            },
            "Timer + Media — Timer and Media top, Displays bottom": {
                "displays": "bottom", "timer": "left", "media": "right",
            },
            "Timer + Media top, Displays bottom": {
                "displays": "bottom", "timer": "left", "media": "right",
            },
        }

        def current_layout_name():
            current = {key: self.section_columns.get(key, "right") for key in SECTIONS}
            for name, mapping in layout_presets.items():
                if current != mapping:
                    continue
                expected_order = ( ["displays", "media", "timer"]
                    if name == "Presentation — Displays top, Media middle, Timer bottom"
                    else ["displays", "timer", "media"] )
                if self.order == expected_order:
                    return name
            return "Custom layout"

        def apply_layout_preset(name):
            mapping = layout_presets.get(name)
            if not mapping:
                return
            self.section_columns = dict(mapping)
            # Keep the visual order predictable for preset layouts. Both
            # Presentation presets use a compact, full-width vertical stack.
            if name == "Presentation — Displays top, Media middle, Timer bottom":
                self.order = ["displays", "media", "timer"]
            else:
                self.order = ["displays", "timer", "media"]
            self.apply_dashboard()
            self.layout_key = None
            self.relayout()
            self.save_dashboard()
            self._layout_status.configure(text=f"Applied: {name.split(' — ', 1)[0]}")

        def fill():
            for w in win.winfo_children():
                w.destroy()
            heading(win, "CUSTOMIZE LAYOUT")
            layout_row = tk.Frame(win, bg=BG)
            layout_row.pack(fill="x", pady=(2, 4))
            layout_var = tk.StringVar(win, value=current_layout_name())
            layout_picker = ttk.Combobox(
                layout_row, textvariable=layout_var,
                values=list(layout_presets) + ["Custom layout"],
                state="readonly", width=48
            )
            layout_picker.pack(fill="x", pady=(2, 3))
            self._layout_status = tk.Label(
                layout_row, text="Choose a layout to arrange the dashboard automatically.",
                bg=BG, fg=MUTED, font=(UI_FONT, 8), anchor="w", wraplength=330, justify="left"
            )
            self._layout_status.pack(fill="x", pady=(2, 4))
            layout_picker.bind("<<ComboboxSelected>>", lambda _event: apply_layout_preset(layout_var.get()))
            heading(win, "SECTIONS (show and order)")
            tk.Label(win, text="Drag any section header to dock it on another section. Drag the divider between bottom sections to resize them. The layout reflows when the window is resized.",
                     bg=BG, fg=MUTED, font=(UI_FONT, 9), wraplength=260, justify="left").pack(anchor="w")
            for key in self.order:
                line = tk.Frame(win, bg=BG)
                line.pack(fill="x")
                check(line, SECTIONS[key], key).pack(side="left")
                self.btn(line, "▼", lambda k=key: move(k, 1), small=True).pack(side="right", padx=2)
                self.btn(line, "▲", lambda k=key: move(k, -1), small=True).pack(side="right", padx=2)
            heading(win, "DISPLAYS")
            for m in self.mons:
                check(win, self.display_name(m), f"display:{m.idx}").pack(anchor="w")
            heading(win, "BUTTONS ON EACH DISPLAY")
            grid = tk.Frame(win, bg=BG)
            grid.pack(fill="x")
            for n, name in enumerate(CARD_BUTTONS):
                check(grid, name, f"button:{name}").grid(row=n // 2, column=n % 2, sticky="w", padx=(0, 16))
            foot = tk.Frame(win, bg=BG)
            foot.pack(fill="x", pady=(12, 0))
            self.btn(foot, "Reset to default", reset, small=True).pack(side="left")
            self.btn(foot, "Done", win.destroy, small=True, primary=True).pack(side="right")

        fill()

    def current_preview_height(self):
        return max((p["ph"] for p in self.panels.values()), default=200)

    def set_preview_height(self, height):
        self.preview_h = max(90, min(700, int(height)))
        for idx in self.panels:
            self.fit_preview(idx)

    def reset_display_sizes(self):
        self.preview_h, self.card_widths = None, {}
        self.build_panels()

    def set_timer_size(self, size):
        self.timer_size = None if size is None else max(30, min(300, int(size)))
        auto = self.auto_timer_size()
        self.digits.config(height=int((self.timer_size or auto) * 1.7))

    def set_media_extra(self, extra):
        self.media_extra = max(0, min(80, int(extra)))
        self.media_seek.config(height=26 + self.media_extra // 2)
        for button in self.media_buttons.pack_slaves():
            button.pack_configure(ipady=self.media_extra // 2)

    def fit_rows_soon(self, _=None):
        if self._rows_job is None:
            self._rows_job = self.root.after(60, self.fit_rows)

    def fit_rows(self):
        """A PanedWindow does not grow by itself when its cards get taller (buttons wrapping onto
        more lines), which cuts off their bottom. Give each row the height its tallest card needs."""
        self._rows_job = None
        for row in self.panels_frame.winfo_children():
            if isinstance(row, tk.PanedWindow):
                need = max(row.nametowidget(str(card)).winfo_reqheight() for card in row.panes())
                if str(row.cget("height")) != str(need):
                    row.configure(height=need)

    def fit_preview(self, idx, width=None):
        """Scale a display's preview to the size of its card."""
        p = self.panels.get(idx)
        if not p:
            return
        self.fit_rows_soon()
        width = width or p["frame"].winfo_width()
        natural = self.pw * p["ratio"]
        limit = self.preview_h or (600 if self.card_widths else natural)
        room = width - 28 if self.preview_h or self.card_widths else min(width - 28, self.pw)
        pw = max(120, int(min(room, limit / p["ratio"])))
        ph = max(60, int(pw * p["ratio"]))
        p["status"].config(wraplength=max(120, width - 190))
        if (pw, ph) == (p["pw"], p["ph"]):
            return
        p.update(pw=pw, ph=ph, mode=None)
        p["canvas"].config(width=pw, height=ph)
        p["canvas"].coords(p["note"], pw // 2, ph // 2)
        self._ptr_dirty = True

    def card_resized(self, idx, width):
        if self.drag.dragging is not None:
            self.card_widths[idx] = width
        self.fit_preview(idx, width)

    def build_panels(self):
        for w in self.panels_frame.winfo_children():
            w.destroy()
        self.panels = {}
        self._ptr_dirty = True
        if len(self.mons) < 2:
            tk.Label(self.panels_frame, bg=PANEL, fg=BAD, font=(UI_FONT, 11), padx=14, pady=10, wraplength=max(200, self.page_width - 60),
                     justify="left",
                     text="Only one display was found. In Windows, press Win+P and choose Extend, then click Refresh."
                     ).pack(fill="x", padx=10, pady=(8, 0))
        cols = max(1, self.cols)
        pw = self.pw
        shown = self.shown_mons()
        for n, m in enumerate(shown):
            if n % cols == 0:                        # one row of cards, with bars between them
                row = tk.PanedWindow(self.panels_frame, orient="horizontal", bg=BG, bd=0, sashwidth=12,
                                     sashrelief="flat", sashcursor="sb_h_double_arrow")
                row.pack(fill="x", padx=10, pady=(8, 0))
                self.drag.smooth_sashes(row)
            f = tk.Frame(row, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
            room = max(300, self.displays_width()) - 32
            share = max(260, (room - 12 * (cols - 1)) // cols)
            mates = shown[n - n % cols:n - n % cols + cols]           # the cards on this row
            used = sum(self.card_widths.get(o.idx, share) for o in mates) + 12 * (len(mates) - 1)
            saved = self.card_widths.get(m.idx, share)
            width = max(260, int(saved * min(1.0, room / used)))      # dragged widths shrink to fit
            row.add(f, minsize=260, width=width, stretch="always")
            f.bind("<Configure>", lambda e, i=m.idx: self.card_resized(i, e.width))
            tk.Frame(f, bg=ACCENT if m.is_main else BORDER, height=3).pack(fill="x")
            hr = tk.Frame(f, bg=PANEL, padx=14, pady=8)
            hr.pack(fill="x")
            tk.Label(hr, text=self.display_name(m), bg=PANEL, fg=FG, font=(UI_FONT, 12, "bold")).pack(side="left")
            tk.Label(hr, text=f"{m.w}×{m.h}", bg=PANEL, fg=MUTED, font=(UI_FONT, 10)).pack(side="left", padx=8)
            if m.virtual:
                tk.Label(hr, text=" TEST ", bg=GOOD, fg=INPUT, font=(UI_FONT, 8, "bold")).pack(side="right")
            if m.is_main:
                tk.Label(hr, text=" MAIN ", bg=ACCENT, fg=ON_ACCENT, font=(UI_FONT, 8, "bold")).pack(side="right")
            ph = max(60, int(pw * m.h / m.w))
            cv = tk.Canvas(f, width=pw, height=ph, bg="black", highlightthickness=0)
            cv.pack(padx=10, pady=12)
            item = cv.create_image(0, 0, anchor="nw")
            note = cv.create_text(pw // 2, ph // 2, fill="white", font=(UI_FONT, 10), text="", justify="center")
            # the mouse pointer is drawn as canvas items (cheap, moves smoothly) instead of into the screenshots
            cur_ring = cv.create_oval(0, 0, 0, 0, outline="#ffd400", width=2, state="hidden")
            cur_poly = cv.create_polygon(0, 0, 0, 0, 0, 0, fill="white", outline="black", state="hidden")
            info = tk.Frame(f, bg=CARD)
            info.pack(fill="x", padx=12)
            badge = tk.Label(info, text="Nothing shown", bg=BTN, fg=MUTED, font=(UI_FONT, 10, "bold"), padx=10, pady=3)
            badge.pack(side="left")
            status = tk.Label(info, text="", bg=CARD, fg=MUTED, font=(UI_FONT, 10), anchor="w", justify="left",
                              wraplength=pw)
            status.pack(side="left", fill="x", expand=True, padx=10)
            status.bind("<Configure>", self.fit_rows_soon)
            actions = {}
            def caption(text):
                line = tk.Frame(f, bg=CARD)
                line.pack(fill="x", padx=12, pady=(10, 4))
                tk.Label(line, text=text, bg=CARD, fg=MUTED, font=(UI_FONT, 9, "bold")).pack(side="left")
                tk.Frame(line, bg=BORDER, height=1).pack(side="left", fill="x", expand=True, padx=(8, 0))

            def group(row, choices):
                buttons = []
                for text, cmd in choices:
                    if f"button:{text}" in self.hidden:
                        continue
                    if cmd is None:                        # the "Copy of" menu
                        b = tk.Menubutton(row, text="Copy of ▾", bg=BTN, fg=FG, activebackground=BTN_HOVER,
                                          activeforeground=FG, relief="flat", bd=0, highlightthickness=0,
                                          font=(UI_FONT, 10), padx=13, pady=6, cursor="hand2")
                        menu = tk.Menu(b, tearoff=0)
                        for other in self.mons:
                            if other.idx != m.idx:
                                menu.add_command(label=self.display_name(other),
                                                 command=lambda o=other, m=m: self.show(m, "mirror", o.idx))
                        b["menu"] = menu
                    else:
                        b = self.btn(row, text, cmd, small=True, danger=(text == "Close"))
                    actions[text] = b
                    buttons.append(b)
                wrap_buttons(row, buttons)
                row.bind("<Configure>", self.fit_rows_soon, add="+")

            caption("Show on this screen")
            r1 = tk.Frame(f, bg=CARD)
            r1.pack(fill="x", padx=12)
            group(r1, (("Timer", lambda m=m: self.show(m, "timer")), ("Black", lambda m=m: self.show(m, "black")),
                       ("Message", lambda m=m: self.show(m, "message")),
                       ("PowerPoint", lambda m=m: self.show_powerpoint(m)),
                       ("Show Current PPT", self.show_current_powerpoint),
                       ("Media", lambda m=m: self.show_media(m)),
                       ("Lyrics", lambda m=m: self.open_lyrics_library(m)),
                       ("Bible", lambda m=m: scripture.Library(self, m)), ("Copy of", None)))
            caption("Manage")
            r2 = tk.Frame(f, bg=CARD)
            r2.pack(fill="x", padx=12, pady=(0, 12))
            group(r2, (("Duplicate to…", lambda m=m: self.duplicate_to_multiple(m)),
                       ("Rename", lambda m=m: self.rename_display(m)),
                       ("Stop NDI" if m.idx in self.ndi else "NDI output", lambda m=m: ndi_output.toggle(self, m)),
                       ("Close", lambda m=m: self.close_display(m.idx))))
            self.panels[m.idx] = dict(badge=badge, actions=actions, active=None, frame=f, canvas=cv, item=item, note=note, status=status, photo=None, pw=pw, ph=ph,
                                      cur_ring=cur_ring, cur_poly=cur_poly, cur_vis=False,
                                      ratio=m.h / m.w)

    # ---------- saved lyrics library ----------
    def load_lyrics(self):
        try:
            source = LYRICS_FILE
            legacy = APP_DIR / "saved_lyrics.json"
            if not source.exists() and legacy.exists():
                source = legacy
            data = json.loads(source.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def save_lyrics(self):
        try:
            LYRICS_FILE.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps(self.lyrics_songs, ensure_ascii=False, indent=2)
            temp_file = LYRICS_FILE.with_suffix(".json.tmp")
            temp_file.write_text(payload, encoding="utf-8")
            temp_file.replace(LYRICS_FILE)
            return True
        except Exception as e:
            messagebox.showerror("Saved Lyrics", f"Could not save lyrics.\n\n{e}", parent=self.root)
            return False

    # ---------- lyric folders ----------
    # A song remembers its folder in its own "folder" field, so saved_lyrics.json stays a plain list.
    # The folder names are saved separately too, so that an empty folder is not lost.
    def load_folders(self):
        try:
            names = json.loads(LYRICS_FOLDERS_FILE.read_text(encoding="utf-8"))
            names = [n for n in names if isinstance(n, str) and n]
        except Exception:
            names = []
        for song in self.lyrics_songs:
            if song.get("folder") and song["folder"] not in names:
                names.append(song["folder"])
        return names

    def save_folders(self):
        try:
            LYRICS_FOLDERS_FILE.parent.mkdir(parents=True, exist_ok=True)
            temp = LYRICS_FOLDERS_FILE.with_suffix(".json.tmp")
            temp.write_text(json.dumps(self.lyrics_folders, ensure_ascii=False, indent=2), encoding="utf-8")
            temp.replace(LYRICS_FOLDERS_FILE)
            return True
        except Exception as e:
            messagebox.showerror("Saved Lyrics", f"Could not save folders.\n\n{e}", parent=self.root)
            return False

    def ask_folder_name(self, title, current=""):
        name = simpledialog.askstring(title, "Folder name (example: Sunday Service 12/27/2026):",
                                      initialvalue=current, parent=self.lyrics_manager)
        name = (name or "").strip()
        if not name or name == current:
            return None
        if any(n.casefold() == name.casefold() and n != current for n in self.lyrics_folders):
            messagebox.showinfo(title, "A folder with that name already exists.", parent=self.lyrics_manager)
            return None
        return name

    def new_folder(self):
        name = self.ask_folder_name("New Folder")
        if name:
            self.lyrics_folders.append(name)
            self.save_folders()
            self.lyrics_open_folders.add(name)
            self.lyrics_current_folder = name
            self.refresh_lyrics_list()

    def rename_folder(self, old):
        name = self.ask_folder_name("Rename Folder", old)
        if not name:
            return
        self.lyrics_folders[self.lyrics_folders.index(old)] = name
        for song in self.lyrics_songs:
            if song.get("folder") == old:
                song["folder"] = name
        self.save_folders()
        self.save_lyrics()
        if old in self.lyrics_open_folders:
            self.lyrics_open_folders.discard(old)
            self.lyrics_open_folders.add(name)
        if self.lyrics_current_folder == old:
            self.lyrics_current_folder = name
        self.refresh_lyrics_list()

    def delete_folder(self, name):
        if not messagebox.askyesno("Delete folder", f"Delete the folder '{name}'?\n\n"
                                   "Its songs are kept and moved out of the folder.", parent=self.lyrics_manager):
            return
        for song in self.lyrics_songs:
            if song.get("folder") == name:
                song.pop("folder")
        self.lyrics_folders.remove(name)
        self.save_lyrics()
        self.save_folders()
        self.lyrics_open_folders.discard(name)
        if self.lyrics_current_folder == name:
            self.lyrics_current_folder = ""
        self.refresh_lyrics_list()

    def toggle_folder(self, name):
        self.lyrics_open_folders ^= {name}
        self.lyrics_current_folder = name if name in self.lyrics_open_folders else ""
        page = self.lyrics_page
        self.refresh_lyrics_list()
        self.lyrics_page = page          # opening a folder must not move the song being presented
        self.draw_lyrics_manager_preview()

    def add_folder_row(self, name, count, is_open, searching):
        bg = BTN_HOVER if THEMES["light"]["BG"] == BG else BTN
        row = tk.Frame(self.lyrics_list_frame, bg=bg, cursor="hand2")
        row.pack(fill="x", pady=(4, 0))
        if not searching:
            for text, cmd, color in (("Delete", self.delete_folder, BAD), ("Rename", self.rename_folder, FG)):
                link = tk.Label(row, text=text, bg=bg, fg=color, font=(UI_FONT, 8), padx=5)
                link.pack(side="right")
                link.bind("<Button-1>", lambda e, c=cmd: (c(name), "break")[1])
        label = tk.Label(row, text=f"{'▼' if is_open else '▶'}  {name}  ({count})", bg=bg, fg=FG,
                         font=(UI_FONT, 10, "bold"), anchor="w", justify="left", padx=7, pady=6,
                         wraplength=max(120, self.lyrics_list_canvas.winfo_width() - 120))
        label.pack(side="left", fill="x", expand=True)
        if not searching:
            for widget in (row, label):
                widget.bind("<Button-1>", lambda e: (self.toggle_folder(name), "break")[1])

    # ---------- import / export ----------
    def export_lyrics_menu(self):
        menu = tk.Menu(self.lyrics_manager, tearoff=0)
        song = self.selected_song()
        if song:
            menu.add_command(label=f"Selected song: {song.get('title', 'Song')}",
                             command=lambda: self.export_lyrics([song], [], song.get("title", "Song")))
        for name in self.lyrics_folders:
            inside = [x for x in self.lyrics_songs if x.get("folder") == name]
            menu.add_command(label=f"Folder: {name} ({len(inside)})",
                             command=lambda n=name, i=inside: self.export_lyrics(i, [n], n))
        menu.add_separator()
        menu.add_command(label="Everything", command=lambda: self.export_lyrics(
            self.lyrics_songs, self.lyrics_folders, "All lyrics"))
        menu.tk_popup(*self.lyrics_manager.winfo_pointerxy())

    def export_lyrics(self, songs, folders, name):
        folders = list(folders) + [x["folder"] for x in songs if x.get("folder") and x["folder"] not in folders]
        folders = list(dict.fromkeys(folders))
        if not songs and not folders:
            messagebox.showinfo("Export", "There are no songs to export.", parent=self.lyrics_manager)
            return
        path = filedialog.asksaveasfilename(
            parent=self.lyrics_manager, title="Export lyrics", defaultextension=lyrics_transfer.EXTENSION,
            initialfile=re.sub(r'[<>:"/\\|?*]', "-", name).strip() or "Lyrics",
            filetypes=[("Lyrics export", "*" + lyrics_transfer.EXTENSION)])
        if not path:
            return
        try:
            self.lyrics_manager.configure(cursor="watch")
            self.lyrics_manager.update_idletasks()
            missing = lyrics_transfer.export_file(path, songs, folders, self.lyrics_style, SONG_BG_KEYS)
        except Exception as e:
            messagebox.showerror("Export", f"Could not export.\n\n{e}", parent=self.lyrics_manager)
            return
        finally:
            self.lyrics_manager.configure(cursor="")
        note = f"Exported {len(songs)} song(s).\n\n{path}"
        if missing:
            note += "\n\nThese background files were not found, so they are NOT included:\n" + "\n".join(missing[:8])
        messagebox.showinfo("Export", note, parent=self.lyrics_manager)

    def import_lyrics(self):
        path = filedialog.askopenfilename(
            parent=self.lyrics_manager, title="Import lyrics",
            filetypes=[("Lyrics export", "*" + lyrics_transfer.EXTENSION), ("All files", "*.*")])
        if not path:
            return
        try:
            self.lyrics_manager.configure(cursor="watch")
            self.lyrics_manager.update_idletasks()
            incoming = lyrics_transfer.read_file(path, DATA_DIR / "lyrics_media")
        except Exception as e:
            messagebox.showerror("Import", f"Could not import this file.\n\n{e}", parent=self.lyrics_manager)
            return
        finally:
            self.lyrics_manager.configure(cursor="")
        # Text style and transitions are shared by all songs, so ask before replacing them.
        use_style = not self.lyrics_songs or messagebox.askyesno(
            "Import", "Also use the text style, transitions and default background from this file?\n\n"
            "Yes: looks the same as on the other PC (this also affects songs already here).\n"
            "No: keep this PC's settings. Imported songs still keep their own backgrounds.",
            parent=self.lyrics_manager)
        old_songs, old_folders = self.lyrics_songs, self.lyrics_folders
        songs, folders, added, updated = lyrics_transfer.merge(old_songs, old_folders, incoming)
        self.lyrics_songs, self.lyrics_folders = songs, folders
        if not (self.save_lyrics() and self.save_folders()):
            self.lyrics_songs, self.lyrics_folders = old_songs, old_folders
            return
        if use_style:
            for key, value in {**incoming["style"], **incoming["default_bg"]}.items():
                if key in lyrics_transfer.PROFILE_KEYS:
                    self.lyrics_style.setdefault(key, {}).update(value)
                else:
                    self.lyrics_style[key] = value
            try:
                temp = LYRICS_STYLE_FILE.with_suffix(".json.tmp")
                temp.write_text(json.dumps(self.lyrics_style, indent=2), encoding="utf-8")
                temp.replace(LYRICS_STYLE_FILE)
            except Exception as e:
                messagebox.showerror("Import", f"Songs imported, but the style was not saved.\n\n{e}",
                                     parent=self.lyrics_manager)
        self.lyrics_open_folders.update(incoming["folders"])
        self.refresh_lyrics_list()
        self.refresh_lyrics_display()
        self.draw_lyrics_manager_preview()
        messagebox.showinfo("Import", f"Added {added} song(s), updated {updated}.", parent=self.lyrics_manager)

    def style_for(self, song):
        """The shared lyrics style, with this song's own background on top."""
        style = dict(self.lyrics_style)
        if self._editing_song is not None and song is self._editing_song:
            return style                          # open in the settings window: show it live
        if self._default_bg is not None:
            style.update(self._default_bg)        # the settings window holds another song's values
        if song:
            style.update(song.get("bg") or {})
        return style

    def selected_song(self):
        i = getattr(self, "lyrics_selected_index", None)
        return self.lyrics_songs[i] if i is not None and 0 <= i < len(self.lyrics_songs) else None

    def open_lyrics_library(self, mon):
        self.lyrics_target = mon
        if self.lyrics_manager is not None:
            try:
                if self.lyrics_manager.winfo_exists():
                    self.lyrics_manager.deiconify(); self.lyrics_manager.lift(); self.refresh_lyrics_list(); return
            except tk.TclError: pass
        win = self.lyrics_manager = tk.Toplevel(self.root)
        win.title(f"Saved Lyrics – {self.display_name(mon)}")
        win.update_idletasks()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        ww, wh = min(1100, max(640, sw - 60)), min(760, max(440, sh - 90))
        win.geometry(f"{ww}x{wh}+{max(0,(sw-ww)//2)}+{max(0,(sh-wh)//2)}")
        win.minsize(min(360, ww), min(520, wh)); win.configure(bg=BG)
        self.maximize(win)
        win.protocol("WM_DELETE_WINDOW", win.withdraw)
        head = tk.Frame(win, bg=CARD); head.pack(fill="x", padx=12, pady=12)
        flow(head, [tk.Label(head, text="SAVED LYRICS", bg=CARD, fg=FG, font=(UI_FONT, 16, "bold")),
                    tk.Label(head, text=f"Presenting to {self.display_name(mon)}", bg=CARD, fg=MUTED)],
             right=1, pady=8)
        body = tk.Frame(win, bg=BG); body.pack(fill="both", expand=True, padx=12, pady=(0,12))
        # The bar between the two panels can be dragged to resize them.
        panes = tk.PanedWindow(body, orient="horizontal", bg=BG, bd=0, sashwidth=8,
                               sashrelief="flat", sashcursor="sb_h_double_arrow", opaqueresize=True)
        panes.pack(fill="both", expand=True)
        left = tk.Frame(panes, bg=CARD)
        left.pack_propagate(False)
        panes.add(left, width=max(220, min(360, int(ww * .36))), minsize=220, stretch="never")
        tk.Label(left, text="Find a song", bg=CARD, fg=FG, font=(UI_FONT, 10, "bold")).pack(anchor="w", padx=10,pady=(10,4))
        self.lyrics_search_var = tk.StringVar()
        ent=tk.Entry(left,textvariable=self.lyrics_search_var,bg=INPUT,fg=FG,insertbackground=FG,relief="flat",font=(UI_FONT,11),width=28)
        ent.pack(fill="x", padx=10,pady=(0,8)); ent.bind("<KeyRelease>",lambda e:self.refresh_lyrics_list())
        # Scrollable saved-song accordion. Each expanded song reveals its lyric
        # sections as individual cards, while preserving the existing JSON format.
        self.lyrics_selected_index = None
        # Start with every saved song collapsed. Users can expand a song
        # manually when they want to browse its lyric sections.
        self.lyrics_expanded_index = None
        self._lyrics_accordion_initialized = True
        self.btn(left, "＋ New Folder", self.new_folder, small=True).pack(fill="x", padx=10, pady=(0, 4))
        transfer = tk.Frame(left, bg=CARD)
        transfer.pack(fill="x", padx=8, pady=(0, 4))
        for label, fn in (("Import…", self.import_lyrics), ("Export…", self.export_lyrics_menu)):
            self.btn(transfer, label, fn, small=True).pack(side="left", padx=2, expand=True, fill="x")
        list_shell = tk.Frame(left, bg=INPUT)
        list_shell.pack(fill="both", expand=True, padx=10, pady=4)
        self.lyrics_list_canvas = tk.Canvas(list_shell, bg=INPUT, highlightthickness=0, bd=0)
        list_scroll = ttk.Scrollbar(list_shell, orient="vertical", command=self.lyrics_list_canvas.yview)
        self.lyrics_list_canvas.configure(yscrollcommand=list_scroll.set)
        list_scroll.pack(side="right", fill="y")
        self.lyrics_list_canvas.pack(side="left", fill="both", expand=True)
        self.lyrics_list_frame = tk.Frame(self.lyrics_list_canvas, bg=INPUT)
        self._lyrics_list_window = self.lyrics_list_canvas.create_window(
            (0, 0), window=self.lyrics_list_frame, anchor="nw")
        def fit_lyrics_list_region(_e=None):
            """Scroll region is never smaller than the visible area, so a short list stays at the
            top instead of sliding into the middle when the mouse wheel is used."""
            try:
                c = self.lyrics_list_canvas
                view_h = max(1, c.winfo_height())
                content_h = self.lyrics_list_frame.winfo_reqheight()
                c.configure(scrollregion=(0, 0, max(1, c.winfo_width()), max(content_h, view_h)))
                if content_h <= view_h:
                    c.yview_moveto(0)
            except tk.TclError:
                pass

        def lyrics_list_wheel(steps):
            try:
                c = self.lyrics_list_canvas
                if self.lyrics_list_frame.winfo_reqheight() > c.winfo_height():
                    c.yview_scroll(steps, "units")
            except tk.TclError:
                pass

        self.lyrics_list_frame.bind("<Configure>", fit_lyrics_list_region)
        list_size = {"width": 0, "job": None}
        def rewrap_list():                # song names and lyrics wrap to the new panel width
            list_size["job"] = None
            if self.lyrics_list_canvas.winfo_exists():
                self.refresh_lyrics_list()
        def on_list_resize(e):
            self.lyrics_list_canvas.itemconfigure(self._lyrics_list_window, width=e.width)
            fit_lyrics_list_region()
            if e.width != list_size["width"]:
                list_size["width"] = e.width
                if list_size["job"]:
                    win.after_cancel(list_size["job"])
                list_size["job"] = win.after(150, rewrap_list)
        self.lyrics_list_canvas.bind("<Configure>", on_list_resize)
        self.wheel_targets[str(win)] = lyrics_list_wheel
        actions=tk.Frame(left,bg=CARD)
        actions.pack(fill="x",padx=8,pady=8,side="bottom",before=list_shell)   # keep visible when short
        for label,fn in (("＋ New",self.new_lyric),("Edit",self.edit_lyric),("Delete",self.delete_lyric)):
            self.btn(actions,label,fn,small=True).pack(side="left",padx=2,expand=True,fill="x")
        right=tk.Frame(panes,bg=CARD)
        panes.add(right, minsize=360, stretch="always")
        tk.Label(right,text="PRESENTATION PREVIEW",bg=CARD,fg=MUTED,font=(UI_FONT,10,"bold")).pack(anchor="w",padx=12,pady=(12,5))
        self.lyrics_preview=tk.Canvas(right,bg=self.lyrics_style.get("background","#081326"),highlightthickness=0,relief="flat",width=1,height=80)
        self.lyrics_preview.pack(fill="both",expand=True,padx=12,pady=5)
        self.lyrics_preview.bind("<Configure>",lambda e:self.draw_lyrics_manager_preview())
        self._lyrics_preview_phase = 0.0
        self._lyrics_preview_job = None
        ctr=tk.Frame(right,bg=CARD); ctr.pack(fill="x",padx=12,pady=8)
        controls = [
            self.btn(ctr,"◀ Previous",lambda:self.lyrics_step(-1),small=True),
            self.btn(ctr,"Next ▶",lambda:self.lyrics_step(1),small=True,primary=True),
            self.btn(ctr,"Present song",self.present_selected_lyrics,small=True,primary=True),
            self.btn(ctr,"Background & Effects",self.lyrics_background_settings,small=True)]

        def arrange_controls(e):
            columns = 4 if e.width >= 560 else 2
            for c in range(4):
                ctr.grid_columnconfigure(c, weight=1 if c < columns else 0,
                                         uniform="lyric-actions" if c < columns else "")
            for i, button in enumerate(controls):
                button.grid(row=i // columns, column=i % columns, sticky="ew", padx=3, pady=2)
        ctr.bind("<Configure>", arrange_controls)
        ctr.pack_configure(side="bottom", before=self.lyrics_preview)     # never pushed off screen

        def arrange_panes(e):
            narrow = e.width < 700
            if narrow == (str(panes.cget("orient")) == "vertical"):
                if narrow:
                    panes.paneconfigure(left, height=int(e.height * .55))
                return
            panes.configure(orient="vertical" if narrow else "horizontal")
            if narrow:
                panes.paneconfigure(left, minsize=220, height=int(e.height * .55))
                panes.paneconfigure(right, minsize=200)
            else:
                panes.paneconfigure(left, minsize=220, width=max(220, min(360, int(e.width * .36))))
                panes.paneconfigure(right, minsize=360)
        panes.bind("<Configure>", arrange_panes)
        self.refresh_lyrics_list()
        self.animate_lyrics_manager_preview()

    def draw_lyrics_manager_preview(self):
        cv=getattr(self,"lyrics_preview",None)
        if cv is None or not cv.winfo_exists(): return
        cv.delete("all")
        w,h=max(1,cv.winfo_width()),max(1,cv.winfo_height())
        style=self.style_for(self.selected_song()); bg=style.get("background","#081326"); effect=style.get("effect","Aurora")
        image_path=style.get("image","")
        live = next((getattr(d, "_moving_bg", None) for d in self.windows.values() if d.mode == "lyrics"
                     and all(d.arg.get("style", {}).get(k) == style.get(k) for k in SONG_BG_KEYS)), None)
        media_drawn=draw_moving_background(self,cv,style,w,h,bg,"_lyrics_preview_media_photo", borrow=live)
        if media_drawn: effect="None"
        if not media_drawn:
            cv.delete("movingbg")
        if media_drawn:
            pass
        elif image_path and os.path.isfile(image_path):
            try:
                im=Image.open(image_path).convert("RGB"); scale=max(w/im.width,h/im.height)
                im=im.resize((int(im.width*scale),int(im.height*scale)),RESAMPLE)
                x=max(0,(im.width-w)//2); y=max(0,(im.height-h)//2); im=im.crop((x,y,x+w,y+h))
                im=ImageEnhance.Brightness(im).enhance(max(0.0,float(style.get("brightness",100))/100.0))
                im=ImageEnhance.Contrast(im).enhance(max(0.0,float(style.get("contrast",100))/100.0))
                im=ImageEnhance.Color(im).enhance(max(0.0,float(style.get("saturation",100))/100.0))
                blur_amount=max(0.0,float(style.get("softness",0))/25.0)
                if blur_amount: im=im.filter(ImageFilter.GaussianBlur(radius=blur_amount))
                opacity=max(0.0,min(1.0,float(style.get("effect_opacity",100))/100.0))
                if opacity<1.0: im=Image.blend(Image.new("RGB",im.size,bg),im,opacity)
                self._lyrics_preview_photo=ImageTk.PhotoImage(im); cv.create_image(0,0,image=self._lyrics_preview_photo,anchor="nw")
            except Exception: cv.configure(bg=bg)
        else: cv.configure(bg=LyricsEffectCanvas(cv,style,bg)._adjust(bg))
        fx=LyricsEffectCanvas(cv,style,bg)
        phase=getattr(self,"_lyrics_preview_phase",0.0)
        mode=style.get("mode", "Praise")
        if effect in ("Aurora","Moving waves"):
            palette=(("#35104f","#741b55","#bd3e38","#5a1b72","#1c3b78") if mode == "Praise" else ("#102b4c","#183d62","#244c70","#172c50","#30466a"))
            for j,color in enumerate(palette):
                y=h*(.2+j*.15)+math.sin(phase+j)*h*.055
                fx.create_oval(-w*.2,y-h*.18,w*1.2,y+h*.2,fill=color,outline="",stipple="gray50")
        elif effect=="Light beams":
            beam_color="#ffb347" if mode == "Praise" else "#9bc8f5"
            for j in range(7):
                x=j*w/6+math.sin(phase+j)*w*.08
                fx.create_polygon(x-12,0,x+12,0,x+w*.10,h,x-w*.10,h,fill=beam_color,outline="",stipple="gray75")
        elif effect=="Floating particles":
            import random
            if not getattr(self,"_lyrics_preview_particles",None):
                self._lyrics_preview_particles=[(random.random(),random.random(),random.uniform(.5,2.0)) for _ in range(45)]
            for x,y,r in self._lyrics_preview_particles:
                yy=(y-phase*.012*r)%1; fx.create_oval(x*w-2,yy*h-2,x*w+2,yy*h+2,fill="#c5e5ff",outline="")
        elif effect=="Starfield":
            import random
            if not getattr(self,"_lyrics_preview_particles",None):
                self._lyrics_preview_particles=[(random.random(),random.random(),random.uniform(.5,3)) for _ in range(65)]
            for x,y,r in self._lyrics_preview_particles:
                rr=1+int((math.sin(phase*2+r)+1)*1.2); fx.create_oval(x*w-rr,y*h-rr,x*w+rr,y*h+rr,fill="#f1f6ff",outline="")
        elif effect in ("Heavenly clouds", "Soft waves", "Purple and blue waves"):
            cloud_colors = ("#d6e8ff", "#9dbbe8", "#718fc4") if effect == "Heavenly clouds" else (
                ("#153b68", "#245a83", "#397aa0") if effect == "Soft waves" else ("#32105f", "#174b91", "#54218b"))
            for j,color in enumerate(cloud_colors):
                x=math.sin(phase*(.45+j*.12)+j*1.7)*w*.18; y=h*(.24+j*.25)+math.cos(phase+j)*h*.035
                fx.create_oval(-w*.25+x,y-h*.17,w*.72+x,y+h*.17,fill=color,outline="",stipple="gray50")
                fx.create_oval(w*.35-x,y-h*.12,w*1.25-x,y+h*.18,fill=color,outline="",stipple="gray50")
        elif effect in ("Golden particles", "Floating bokeh", "Falling snow", "Fire embers"):
            import random
            if not getattr(self,"_lyrics_preview_particles",None):
                self._lyrics_preview_particles=[(random.random(),random.random(),random.uniform(.6,2.4)) for _ in range(65)]
            color={"Golden particles":"#ffd66b","Floating bokeh":"#b9d9ff","Falling snow":"#ffffff","Fire embers":"#ff7838"}[effect]
            for x,y,speed in self._lyrics_preview_particles:
                yy=((y+phase*speed*.012) if effect=="Falling snow" else (y-phase*speed*.009))%1
                r=1.5+speed*(2.0 if effect=="Floating bokeh" else 1.0)
                fx.create_oval(x*w-r,yy*h-r,x*w+r,yy*h+r,fill=color,outline="",stipple="gray50" if effect=="Floating bokeh" else "")
        elif effect in ("Worship lights", "Light rays"):
            colors=("#ffd166","#fff0b3","#e7a83e") if effect=="Worship lights" else ("#b9d9ff","#ffffff","#8ebcff")
            for j in range(5):
                x=w*(.12+j*.19)+math.sin(phase*.7+j)*w*.09
                fx.create_polygon(x-7,0,x+7,0,x+w*.12,h,x-w*.12,h,fill=colors[j%len(colors)],outline="",stipple="gray75")
        elif effect=="Glowing cross":
            cx,cy=w*.5,h*.48; glow="#f6d98a" if mode=="Praise" else "#c7ddff"
            fx.create_rectangle(cx-10,cy-h*.22,cx+10,cy+h*.23,fill=glow,outline="",stipple="gray75")
            fx.create_rectangle(cx-w*.12,cy-h*.10,cx+w*.12,cy-h*.02,fill=glow,outline="",stipple="gray75")
        elif effect in LYRICS_EXTENDED_THEME_SET:
            self._lyrics_preview_particles = draw_extended_lyrics_theme(
                fx, effect, mode, w, h, phase, getattr(self, "_lyrics_preview_particles", None))
        elif effect in MOTION_THEME_SET:
            draw_motion_theme(self, cv, effect, w, h, phase, style, "_lyrics_preview_motion_photo")
        idx=self.selected_lyric_index() if hasattr(self,"lyrics_selected_index") else None
        song=self.lyrics_songs[idx] if idx is not None else None
        pages=[x.strip() for x in re.split(r"\n\s*\n",song.get("lyrics","").strip()) if x.strip()] if song else []
        page=pages[min(self.lyrics_page,max(0,len(pages)-1))] if pages else ("Select a song or add a new song" if not song else "")
        if not (media_drawn and live):      # a borrowed display picture is already darkened
            cv.create_rectangle(w*.06,h*.18,w*.94,h*.86,fill="#000000",stipple="gray25",outline="")
        preview_size=max(20,int(min(w,h)*.075))
        now = time.monotonic()
        preview_page = getattr(self, "_lyrics_preview_anim_page", None)
        if preview_page != self.lyrics_page:
            self._lyrics_preview_anim_page = self.lyrics_page
            preview_in = style.get("lyrics_in_effect", "Fade In")
            preview_out = style.get("lyrics_out_effect", "Fade Out")
            if style.get("auto_transition", False):
                preview_in = random.choice(LYRICS_ENTRANCE_EFFECTS)
                preview_out = random.choice(LYRICS_EXIT_EFFECTS)
            self._lyrics_preview_anim = {"started": now, "old": getattr(self, "_lyrics_preview_anim_text", ""),
                                         "new": page, "in_effect": preview_in, "out_effect": preview_out}
            self._lyrics_preview_anim_text = page
        anim = getattr(self, "_lyrics_preview_anim", None)
        in_name = anim.get("in_effect", style.get("lyrics_in_effect", "Fade In")) if anim else style.get("lyrics_in_effect", "Fade In")
        out_name = anim.get("out_effect", style.get("lyrics_out_effect", "Fade Out")) if anim else style.get("lyrics_out_effect", "Fade Out")
        duration = max(80, int(style.get("lyrics_in_duration", 650)))
        out_duration = max(80, int(style.get("lyrics_out_duration", 350)))
        elapsed = (now - anim["started"]) * 1000 if anim else duration
        showing = page
        progress = min(1.0, max(0.0, elapsed / duration))
        effect_name = in_name
        if anim and anim.get("old") and elapsed < out_duration:
            showing = anim["old"]
            progress = min(1.0, max(0.0, elapsed / out_duration))
            effect_name = out_name
        elif anim:
            progress = min(1.0, max(0.0, (elapsed if not anim.get("old") else elapsed-out_duration) / duration))
        x, y, size_now = w/2, h*.53, preview_size
        direction = style.get("lyrics_direction", "Left")
        if effect_name in ("Typewriter", "Wipe In", "Wipe Out"):
            showing = showing[:max(0, int(len(showing)*progress))]
        if effect_name in ("Fly In", "Fly Out", "Slide In", "Slide Out") and direction != "None":
            distance = (1-progress) if "In" in effect_name else progress
            if direction in ("Left", "Right"):
                x += (-1 if direction == "Left" else 1) * w*.7*distance
            else:
                y += (-1 if direction == "Top" else 1) * h*.45*distance
        if effect_name in ("Zoom In", "Zoom Out", "Shrink Out"):
            size_now = max(1, int(preview_size * (progress if "In" in effect_name else 1-progress)))
        if effect_name in ("Rise In", "Float In", "Drop In", "Fall Out") and direction != "None":
            y += h*.25*(1-progress) * (-1 if direction == "Bottom" else 1)
        if effect_name in ("Fade In", "Fade Out", "Dissolve", "Glow In"):
            try:
                target = tuple(int(style.get("text_color", "#ffffff")[i:i+2],16) for i in (1,3,5))
                back = tuple(int(bg[i:i+2],16) for i in (1,3,5))
                factor = progress if "In" in effect_name else 1-progress
                color = "#{:02x}{:02x}{:02x}".format(*[int(back[j]*(1-factor)+target[j]*factor) for j in range(3)])
            except Exception:
                color = style.get("text_color", "#ffffff")
        else:
            color = style.get("text_color", "#ffffff")
        preview_font=(style.get("font","Segoe UI"),max(1,size_now),"bold")
        cv.create_text(x+1,y+1,text=showing,fill="#101522",font=preview_font,width=int(w*.84),justify="center")
        cv.create_text(x,y,text=showing,fill=color,font=preview_font,width=int(w*.84),justify="center")

    def animate_lyrics_manager_preview(self):
        if not self.lyrics_manager or not self.lyrics_manager.winfo_exists(): return
        style=self.style_for(self.selected_song())
        speed=max(0.1,min(3.0,float(style.get("motion_speed",100))/100.0))
        began = time.time()
        step = min(0.2, began - getattr(self, "_preview_tick", began - 0.08))
        self._preview_tick = began
        self._lyrics_preview_phase=getattr(self,"_lyrics_preview_phase",0.0)+.06*speed*step/0.08
        self.draw_lyrics_manager_preview()
        anim = getattr(self, "_lyrics_preview_anim", None)
        length = int(style.get("lyrics_in_duration", 650)) + int(style.get("lyrics_out_duration", 350))
        smooth = style.get("bg_media") or (anim and (time.monotonic() - anim["started"]) * 1000 < length)
        live = any(d.mode == "lyrics" for d in self.windows.values())
        goal = 50 if live else 33          # the audience display comes first
        wait = max(10, goal - int((time.time() - began) * 1000)) if smooth else 80
        self._lyrics_preview_job=self.lyrics_manager.after(wait,self.animate_lyrics_manager_preview)

    def refresh_lyrics_list(self):
        if not hasattr(self, "lyrics_list_frame") or not self.lyrics_list_frame.winfo_exists():
            return
        q = self.lyrics_search_var.get().strip().casefold()
        self.lyrics_filtered = []
        for i, song in enumerate(self.lyrics_songs):
            if q and q not in " ".join(song.get(k, "") for k in ("title", "lyrics", "folder")).casefold():
                continue
            self.lyrics_filtered.append(i)

        if self.lyrics_selected_index not in self.lyrics_filtered:
            self.lyrics_selected_index = next(
                (i for i in self.lyrics_filtered if q or not self.lyrics_songs[i].get("folder")
                 or self.lyrics_songs[i]["folder"] in self.lyrics_open_folders), None)
        # Songs remain collapsed on initial display. None is also preserved
        # during search/refresh unless the user explicitly expands a song.
        if self.lyrics_expanded_index is not None and self.lyrics_expanded_index not in self.lyrics_filtered:
            self.lyrics_expanded_index = None

        for child in self.lyrics_list_frame.winfo_children():
            child.destroy()

        if not self.lyrics_filtered and (q or not self.lyrics_folders):
            tk.Label(self.lyrics_list_frame, text="No saved songs found", bg=INPUT,
                     fg=MUTED, font=(UI_FONT, 10), pady=18).pack(fill="x")
        # folders first, then songs that are in no folder; a search opens every folder with a match
        rows = []
        for name in self.lyrics_folders:
            inside = [i for i in self.lyrics_filtered if self.lyrics_songs[i].get("folder") == name]
            if q and not inside:
                continue
            is_open = bool(q) or name in self.lyrics_open_folders
            rows.append((name, len(inside), is_open))
            if is_open:
                rows.extend(inside)
        loose = [i for i in self.lyrics_filtered if not self.lyrics_songs[i].get("folder")]
        if loose and self.lyrics_folders:
            rows.append(None)
        rows.extend(loose)
        for index in rows:
            if index is None:
                tk.Label(self.lyrics_list_frame, text="Not in a folder", bg=INPUT, fg=MUTED,
                         font=(UI_FONT, 9), anchor="w", padx=7).pack(fill="x", pady=(8, 0))
                continue
            if isinstance(index, tuple):
                self.add_folder_row(*index, bool(q))
                continue
            song = self.lyrics_songs[index]
            indent = (14, 0) if song.get("folder") else 0
            expanded = index == self.lyrics_expanded_index
            selected = index == self.lyrics_selected_index
            bar_bg = ACCENT if selected else BTN
            bar_fg = ON_ACCENT if selected else FG
            bar = tk.Frame(self.lyrics_list_frame, bg=bar_bg, cursor="hand2")
            bar.pack(fill="x", pady=(2, 0), padx=indent)
            title = tk.Label(bar, text=song.get("title", "Untitled song"), bg=bar_bg,
                             fg=bar_fg, font=(UI_FONT, 10, "bold"), anchor="w", padx=7, pady=5)
            title.pack(side="left", fill="x", expand=True)
            arrow = tk.Label(bar, text="▼" if expanded else "▶", bg=bar_bg, fg=bar_fg,
                             font=(UI_FONT, 9, "bold"), padx=8)
            arrow.pack(side="right")
            for widget in (bar, title, arrow):
                widget.bind("<Button-1>", lambda e, idx=index: (self.toggle_lyric_song(idx), "break")[1])
                widget.bind("<Double-Button-1>", lambda e, idx=index: (self.present_lyric_song(idx), "break")[1])

            if expanded:
                section_host = tk.Frame(self.lyrics_list_frame, bg=PANEL, padx=7, pady=6)
                section_host.pack(fill="x", pady=(0, 5), padx=indent)
                sections = [part.strip() for part in re.split(r"\n\s*\n", song.get("lyrics", "").strip()) if part.strip()]
                if not sections:
                    tk.Label(section_host, text="No lyric sections", bg=PANEL, fg=MUTED,
                             font=(UI_FONT, 9), pady=8).pack(fill="x")
                for page_no, section in enumerate(sections):
                    card = tk.Frame(section_host, bg=ROW, highlightthickness=1,
                                    highlightbackground="#a92727", cursor="hand2")
                    card.pack(fill="x", pady=4)
                    card_bg = ROW_CUR if (selected and page_no == self.lyrics_page) else ROW
                    card.configure(bg=card_bg)
                    card_label = tk.Label(card, text=section, bg=card_bg, fg=FG,
                                          font=(UI_FONT, 9), justify="left", anchor="w",
                                          wraplength=max(180, self.lyrics_list_canvas.winfo_width() - 65),
                                          padx=9, pady=9)
                    card_label.pack(fill="x")
                    for widget in (card, card_label):
                        widget.bind("<Button-1>", lambda e, idx=index, page=page_no:
                                    self.select_lyric_section(idx, page))

        self.lyrics_list_canvas.update_idletasks()
        self.lyrics_list_canvas.configure(scrollregion=self.lyrics_list_canvas.bbox("all"))
        self.preview_selected_lyrics()

    def toggle_lyric_song(self, index):
        self.lyrics_selected_index = index
        self.lyrics_expanded_index = None if self.lyrics_expanded_index == index else index
        self.lyrics_page = 0
        self.refresh_lyrics_list()
        self.draw_lyrics_manager_preview()

    def select_lyric_section(self, index, page):
        """Select a lyric card, preview it, and immediately update the target display."""
        self.lyrics_selected_index = index
        self.lyrics_expanded_index = index
        self.lyrics_page = page
        self.refresh_lyrics_list()
        self.lyrics_page = page
        self.draw_lyrics_manager_preview()
        self.send_lyric_section_to_display(index, page)

    def send_lyric_section_to_display(self, index, page):
        if index < 0 or index >= len(self.lyrics_songs):
            return
        song = self.lyrics_songs[index]
        pages = [x.strip() for x in re.split(r"\n\s*\n", song.get("lyrics", "").strip()) if x.strip()]
        if not pages:
            pages = [song.get("lyrics", "").strip()]
        if not pages:
            return
        page = max(0, min(page, len(pages) - 1))
        target = self.lyrics_target
        display = self.windows.get(target.idx) if target is not None else None
        if display is not None and display.mode == "lyrics":
            display.arg.update(title=song.get("title", "Song"), pages=pages,
                               song=song, style=self.style_for(song))
            display.lyrics_page = page
            display.draw_lyrics()
            self.lyrics_page = page
            return
        # If no lyrics window is active on the chosen monitor, launch it there.
        if target is not None:
            here = self.controller_monitor()
            if not here or here.idx != target.idx:
                self.show(target, "lyrics", {"title": song.get("title", "Song"),
                           "pages": pages, "song": song, "style": self.style_for(song)})
                display = self.windows.get(target.idx)
                if display is not None and display.mode == "lyrics":
                    display.lyrics_page = page
                    display.draw_lyrics()
            self.lyrics_page = page

    def present_lyric_song(self, index):
        self.lyrics_selected_index = index
        self.lyrics_expanded_index = index
        self.refresh_lyrics_list()
        self.present_selected_lyrics()

    def selected_lyric_index(self):
        return self.lyrics_selected_index if self.lyrics_selected_index in getattr(self, "lyrics_filtered", []) else None

    def preview_selected_lyrics(self):
        self.lyrics_page = 0
        self.draw_lyrics_manager_preview()

    def edit_lyric_dialog(self, song=None):
        win = tk.Toplevel(self.lyrics_manager)
        win.title("Edit Song" if song else "New Song")
        win.configure(bg=BG)
        win.transient(self.lyrics_manager)
        # Fit within the available screen so the action bar is always visible.
        win.update_idletasks()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        ww, wh = min(900, max(620, sw - 100)), min(720, max(480, sh - 100))
        x, y = max(0, (sw - ww) // 2), max(0, (sh - wh) // 2)
        win.geometry(f"{ww}x{wh}+{x}+{y}")
        win.minsize(min(600, ww), min(440, wh))
        win.grid_rowconfigure(3, weight=0)
        win.grid_columnconfigure(0, weight=1)

        tk.Label(win, text="Song title", bg=BG, fg=FG,
                 font=(UI_FONT, 10, "bold")).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 4))
        picker = tk.Frame(win, bg=BG)
        picker.grid(row=0, column=0, sticky="e", padx=14, pady=(8, 0))
        no_folder = "(No folder)"
        current = song.get("folder", "") if song else self.lyrics_current_folder
        folder_var = tk.StringVar(value=current or no_folder)
        tk.Label(picker, text="Folder", bg=BG, fg=FG, font=(UI_FONT, 10, "bold")).pack(side="left", padx=(0, 6))
        ttk.Combobox(picker, textvariable=folder_var, state="readonly", width=34,
                     values=[no_folder] + self.lyrics_folders).pack(side="left")
        title = tk.Entry(win, bg=INPUT, fg=FG, insertbackground=FG,
                         relief="flat", font=(UI_FONT, 12))
        title.grid(row=1, column=0, sticky="ew", padx=14)
        if song:
            title.insert(0, song.get("title", ""))

        tk.Label(win, text="Lyrics", bg=BG, fg=FG,
                 font=(UI_FONT, 10, "bold")).grid(row=2, column=0, sticky="w", padx=14, pady=(10, 4))

        # Formatting toolbar stays above the editor and remains available while scrolling.
        toolbar = tk.Frame(win, bg=CARD)
        toolbar.grid(row=3, column=0, sticky="new", padx=14, pady=(0, 5))
        editor_row = 4
        win.grid_rowconfigure(editor_row, weight=1)
        text_frame = tk.Frame(win, bg=BG)
        text_frame.grid(row=editor_row, column=0, sticky="nsew", padx=14, pady=(0, 8))
        text_frame.grid_rowconfigure(0, weight=1)
        text_frame.grid_columnconfigure(0, weight=1)

        txt = tk.Text(text_frame, bg=INPUT, fg=FG, insertbackground=FG,
                      relief="flat", font=(UI_FONT, 12), wrap="word", undo=True)
        yscroll = tk.Scrollbar(text_frame, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=yscroll.set)
        txt.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        if song:
            txt.insert("1.0", song.get("lyrics", ""))

        def transform_text(transform):
            try:
                first = txt.index("sel.first")
                last = txt.index("sel.last")
                selected = txt.get(first, last)
                txt.delete(first, last)
                txt.insert(first, transform(selected))
                txt.tag_add("sel", first, f"{first}+{len(transform(selected))}c")
            except tk.TclError:
                content = txt.get("1.0", "end-1c")
                cursor = txt.index("insert")
                txt.delete("1.0", "end")
                txt.insert("1.0", transform(content))
                txt.mark_set("insert", cursor)
            txt.focus_set()

        def uppercase():
            transform_text(str.upper)

        def lowercase():
            transform_text(str.lower)

        def auto_separate():
            raw = txt.get("1.0", "end-1c").replace("\r\n", "\n").replace("\r", "\n")
            section_re = re.compile(
                r"^\s*(?:\[?\s*(?:verse\s*\d*|chorus|pre[- ]?chorus|bridge|"
                r"intro|outro|tag|refrain|interlude)\s*\]?\s*:?)\s*$",
                re.IGNORECASE
            )
            # Preserve verse/chorus labels and existing blank-line breaks.
            # Split long blocks into two-line display sections for readability.
            sections, current = [], []

            def flush_section():
                nonlocal current
                cleaned = [re.sub(r"[ \t]+", " ", line).strip() for line in current if line.strip()]
                if cleaned:
                    sections.append(cleaned)
                current = []

            for raw_line in raw.split("\n"):
                line = raw_line.strip()
                if not line:
                    flush_section()
                else:
                    current.append(line)
            flush_section()

            slides = []
            for section in sections:
                heading = section[0] if section_re.match(section[0]) else ""
                lyrics_lines = section[1:] if heading else section
                if not lyrics_lines:
                    slides.append(heading)
                    continue
                for offset in range(0, len(lyrics_lines), 2):
                    block = lyrics_lines[offset:offset + 2]
                    if heading and offset == 0:
                        block.insert(0, heading)
                    slides.append("\n".join(block))

            if not slides:
                messagebox.showinfo("Auto Separate", "Enter some lyrics first.", parent=win)
                return
            result = "\n\n".join(slides)
            txt.delete("1.0", "end")
            txt.insert("1.0", result)
            txt.tag_remove("sel", "1.0", "end")
            txt.mark_set("insert", "end-1c")
            txt.see("1.0")
            txt.edit_modified(False)
            txt.focus_set()
            messagebox.showinfo(
                "Auto Separate",
                f"Done! Created {len(slides)} lyric slides (2 lines per slide).\\n"
                "You can add or remove blank lines manually to adjust slide breaks.",
                parent=win
            )

        def all_spaces():
            """Turn every non-empty lyric line into its own display slide/section."""
            raw = txt.get("1.0", "end-1c").replace("\r\n", "\n").replace("\r", "\n")
            lines = [line.strip() for line in raw.split("\n") if line.strip()]
            if not lines:
                messagebox.showinfo("All Spaces", "Enter some lyrics first.", parent=win)
                return
            result = "\n\n".join(lines)
            txt.delete("1.0", "end")
            txt.insert("1.0", result)
            txt.tag_remove("sel", "1.0", "end")
            txt.mark_set("insert", "end-1c")
            txt.see("1.0")
            txt.edit_modified(False)
            txt.focus_set()
            messagebox.showinfo(
                "All Spaces",
                f"Done! Separated {len(lines)} lines into individual lyric sections.",
                parent=win
            )

        def clean_formatting():
            raw = txt.get("1.0", "end-1c").replace("\r\n", "\n").replace("\r", "\n")
            # Normalize spaces and collapse 3+ newlines to one blank line.
            raw = "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in raw.split("\n"))
            cleaned = re.sub(r"\n{3,}", "\n\n", raw).strip()
            txt.delete("1.0", "end")
            txt.insert("1.0", cleaned)
            txt.tag_remove("sel", "1.0", "end")
            txt.mark_set("insert", "end-1c")
            txt.focus_set()
            slide_count = len([block for block in re.split(r"\n\s*\n", cleaned) if block.strip()])
            messagebox.showinfo(
                "Clean Spacing",
                f"Spacing cleaned. Found {slide_count} slide block(s).\\n"
                "Blank lines are preserved as slide breaks.",
                parent=win
            )

        # Text conversion and verse-spacing controls remain visible above the editor.
        self.btn(toolbar, "Uppercase Converter", uppercase, small=True).pack(side="left", padx=4, pady=5)
        self.btn(toolbar, "Lowercase Converter", lowercase, small=True).pack(side="left", padx=4, pady=5)
        self.btn(toolbar, "Auto Space Verse", auto_separate, small=True, primary=True).pack(side="left", padx=4, pady=5)
        self.btn(toolbar, "All Spaces", all_spaces, small=True).pack(side="left", padx=4, pady=5)

        # A dedicated bottom action bar is outside the expanding editor.
        footer = tk.Frame(win, bg=CARD)
        footer.grid(row=5, column=0, sticky="ew")
        footer.grid_columnconfigure(0, weight=1)

        def save():
            name = title.get().strip()
            lyrics = txt.get("1.0", "end-1c").strip()
            if not name or not lyrics:
                messagebox.showwarning("Saved Lyrics", "Enter a song title and lyrics.", parent=win)
                return
            record = {"title": name, "lyrics": lyrics}
            if song is not None and song.get("bg"):
                record["bg"] = song["bg"]
            folder = folder_var.get()
            if folder != no_folder:
                record["folder"] = folder
            previous = list(self.lyrics_songs)
            if song is None or song not in self.lyrics_songs:
                self.lyrics_songs.append(record)
            else:
                idx = self.lyrics_songs.index(song)
                self.lyrics_songs[idx] = record
            if self.save_lyrics():
                if "folder" in record:
                    self.lyrics_open_folders.add(record["folder"])   # show where the song went
                    self.save_folders()
                self.lyrics_selected_index = self.lyrics_songs.index(record)
                self.refresh_lyrics_list()
                win.destroy()
            else:
                self.lyrics_songs = previous

        self.btn(footer, "Cancel", win.destroy).pack(side="right", padx=(4, 14), pady=9)
        self.btn(footer, "Save Song", save, primary=True).pack(side="right", padx=4, pady=9)
        win.bind("<Control-Return>", lambda e: save())
        win.bind("<Escape>", lambda e: win.destroy())
        win.grab_set()
        title.focus_set()

    def new_lyric(self): self.edit_lyric_dialog()
    def edit_lyric(self):
        i=self.selected_lyric_index()
        if i is not None: self.edit_lyric_dialog(self.lyrics_songs[i])
    def delete_lyric(self):
        i=self.selected_lyric_index()
        if i is not None and messagebox.askyesno("Delete song",f"Delete '{self.lyrics_songs[i].get('title')}'?",parent=self.lyrics_manager):
            self.lyrics_songs.pop(i); self.save_lyrics(); self.refresh_lyrics_list()

    def lyrics_background_settings(self):
        song = self.selected_song()
        self._default_bg = {k: self.lyrics_style.get(k, "" if k in ("image", "bg_media") else 100)
                            for k in SONG_BG_KEYS}
        self._editing_song = song
        opened_style = json.loads(json.dumps(self.lyrics_style))     # for Cancel
        saved = [False]
        if song:
            self.lyrics_style.update(song.get("bg") or {})
        win = tk.Toplevel(self.lyrics_manager)
        win.title(f"Background for: {song.get('title', 'Song')}" if song else "Default Background & Effects")
        win.update_idletasks()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        ww, wh = min(620, max(390, sw - 80)), min(760, max(360, sh - 100))
        win.geometry(f"{ww}x{wh}+{max(0,(sw-ww)//2)}+{max(0,(sh-wh)//2)}")
        win.minsize(min(390, ww), min(360, wh))
        win.configure(bg=BG)
        win.transient(self.lyrics_manager)
        win.grab_set()

        # Keep the action buttons visible while allowing the settings to scroll.
        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True)
        canvas = tk.Canvas(body, bg=BG, highlightthickness=0, borderwidth=0)
        scrollbar = ttk.Scrollbar(body, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        content = tk.Frame(canvas, bg=BG)
        content_window = canvas.create_window((0, 0), window=content, anchor="nw")

        def update_scroll_region(_event=None):
            canvas.configure(scrollregion=canvas.bbox("all"))

        def fit_content(event):
            canvas.itemconfigure(content_window, width=event.width)

        content.bind("<Configure>", update_scroll_region)
        canvas.bind("<Configure>", fit_content)

        # Use the app's own per-window wheel handling. The old bind_all/unbind_all here replaced
        # and then removed the main window's mouse-wheel scrolling after the dialog was opened.
        def dialog_wheel(steps):
            if content.winfo_reqheight() > canvas.winfo_height():
                canvas.yview_scroll(steps, "units")

        self.wheel_targets[str(win)] = dialog_wheel

        def forget_dialog_wheel(event):
            if event.widget is win:
                self.wheel_targets.pop(str(win), None)
                if self._default_bg is not None:      # closed: put the shared default back
                    if not saved[0]:                  # drop every change that was only previewed
                        self.lyrics_style.clear()
                        self.lyrics_style.update(opened_style)
                    self.lyrics_style.update(self._default_bg)
                    self._default_bg = self._editing_song = None
                    self.refresh_lyrics_display()
                    self.draw_lyrics_manager_preview()

        win.bind("<Destroy>", forget_dialog_wheel)

        def field(label, var, values=None):
            tk.Label(content, text=label, bg=BG, fg=FG).pack(anchor="w", padx=16, pady=(10, 2))
            if values is not None:
                widget = ttk.Combobox(content, textvariable=var, values=values, state="readonly")
                widget.pack(fill="x", padx=16)
                return widget
            widget = tk.Entry(content, textvariable=var, bg=INPUT, fg=FG,
                              insertbackground=FG, relief="flat")
            widget.pack(fill="x", padx=16)
            return widget

        mode = tk.StringVar(value=self.lyrics_style.get("mode", "Praise"))
        bg = tk.StringVar(value=self.lyrics_style["background"])
        effect = tk.StringVar(value=self.lyrics_style["effect"])
        fg = tk.StringVar(value=self.lyrics_style["text_color"])
        titlec = tk.StringVar(value=self.lyrics_style["title_color"])
        size = tk.StringVar(value=str(self.lyrics_style["font_size"]))
        font = tk.StringVar(value=self.lyrics_style.get("font", "Segoe UI"))
        img = tk.StringVar(value=self.lyrics_style.get("image", ""))

        def current_mode_name():
            return "Praise" if mode.get().startswith("Praise") else "Worship"

        field("Presentation style", mode, ["Praise – energetic", "Worship – atmospheric"])
        field("Background color (hex, e.g. #081326)", bg)
        # Only effects that belong to the chosen presentation style are offered.
        if effect.get() not in effects_for_mode(current_mode_name()):
            effect.set(DEFAULT_EFFECT_BY_MODE[current_mode_name()])
        effect_search = tk.StringVar()
        search_entry = field("Search effects (type part of a name, e.g. fire, gold, ocean)", effect_search)
        match_label = tk.Label(content, text="", bg=BG, fg=MUTED, anchor="w", font=(UI_FONT, 8))
        match_label.pack(fill="x", padx=16)
        effect_combo = field("Moving background effect", effect, effects_for_mode(current_mode_name()))

        # Optional: use a video or animated GIF/WebP from this computer as the moving background.
        bgmedia = tk.StringVar(value=self.lyrics_style.get("bg_media", ""))
        media_row = tk.Frame(content, bg=BG)
        media_row.pack(fill="x", padx=16, pady=(8, 0))
        tk.Label(media_row, text="Or use your own file (video / GIF)", bg=BG, fg=FG).pack(side="left")
        media_name = tk.Label(media_row, bg=BG, fg=MUTED, anchor="e")
        media_name.pack(side="left", fill="x", expand=True, padx=6)

        def show_media_name(*_args):
            path = bgmedia.get()
            media_name.configure(text=os.path.basename(path) if path else "none chosen")
            media_hint.configure(text=("Your file replaces the effect selected above."
                                       if path else "Pick a file to use instead of the built-in effect."))

        def browse_media():
            start = os.path.dirname(bgmedia.get()) if bgmedia.get() else ""
            path = filedialog.askopenfilename(
                parent=win, title="Choose a moving background", initialdir=start or None,
                filetypes=[("Videos and animations",
                            "*.mp4 *.m4v *.mov *.wmv *.avi *.mpg *.mpeg *.mkv *.webm *.gif *.webp"),
                           ("All files", "*.*")])
            if path:
                bgmedia.set(path)

        self.btn(media_row, "Clear", lambda: bgmedia.set(""), small=True).pack(side="right", padx=(4, 0))
        self.btn(media_row, "Browse…", browse_media, small=True).pack(side="right")
        media_hint = tk.Label(content, text="", bg=BG, fg=MUTED, anchor="w", font=(UI_FONT, 8))
        media_hint.pack(fill="x", padx=16)
        bgmedia.trace_add("write", show_media_name)
        show_media_name()

        def refresh_effect_list(*_args):
            query = effect_search.get().strip().lower()
            names = effects_for_mode(current_mode_name())
            shown = [n for n in names if query in n.lower()] if query else names
            effect_combo.configure(values=shown)
            if query:
                match_label.configure(text=(f"{len(shown)} match(es) – press Enter to pick the first, "
                                            f"or open the list below" if shown else "No matching effect"))
            else:
                match_label.configure(text=f"{len(names)} {current_mode_name()} effects")
            return shown

        def pick_first_match(_event=None):
            shown = refresh_effect_list()
            if shown:
                bgmedia.set("")          # choosing a built-in effect replaces the browsed file
                effect.set(shown[0])
                load_bg_profile(shown[0])
            return "break"

        def on_mode_change(*_args):
            refresh_effect_list()
            names = effects_for_mode(current_mode_name())
            if effect.get() not in names:
                new_effect = DEFAULT_EFFECT_BY_MODE[current_mode_name()]
                effect.set(new_effect)
                load_bg_profile(new_effect)

        search_entry.bind("<Return>", pick_first_match)
        effect_search.trace_add("write", refresh_effect_list)
        mode.trace_add("write", on_mode_change)
        refresh_effect_list()
        field("Lyrics text color", fg)
        field("Song title color", titlec)
        field("Font size", size)

        # Offer the installed Windows font families, like the font picker in Word.
        try:
            font_families = sorted(
                {name for name in tkfont.families(self.root) if name and not name.startswith("@")},
                key=str.casefold,
            )
        except Exception:
            font_families = ["Arial", "Calibri", "Cambria", "Georgia", "Segoe UI", "Times New Roman", "Verdana"]
        if font.get() and font.get() not in font_families:
            font_families.insert(0, font.get())
        font_combo = field("Font family", font, font_families)
        font_combo.configure(height=18)

        # Each selected background effect owns an independent adjustment profile.
        adjustments = tk.LabelFrame(content, text="Background Visual Adjustments",
                                    bg=BG, fg=FG, padx=10, pady=6)
        adjustments.pack(fill="x", padx=16, pady=(12, 8))

        adjustment_defaults = {
            "brightness": 100, "contrast": 100, "saturation": 100,
            "softness": 0, "effect_opacity": 100, "motion_speed": 100,
        }
        bg_profiles = self.lyrics_style.setdefault("background_effect_profiles", {})
        initial_bg_effect = effect.get()
        current_bg_effect = [initial_bg_effect]
        def bg_profile(effect_name):
            profile = bg_profiles.setdefault(effect_name, {})
            legacy_values = {
                k: self.lyrics_style.get(k, v) for k, v in adjustment_defaults.items()
            } if effect_name == initial_bg_effect else adjustment_defaults
            return {k: profile.get(k, legacy_values.get(k, v))
                    for k, v in adjustment_defaults.items()}
        adjustment_vars = {k: tk.DoubleVar(value=self.lyrics_style.get(k, adjustment_defaults[k]))
                           for k in adjustment_defaults}
        adjustment_specs = [
            ("Brightness", "brightness", 0, 200, "100 = normal"),
            ("Contrast", "contrast", 0, 200, "100 = normal"),
            ("Saturation", "saturation", 0, 200, "100 = normal"),
            ("Softness / Blur", "softness", 0, 100, "0 = sharp"),
            ("Background opacity", "effect_opacity", 0, 100, "100 = full"),
            ("Motion speed", "motion_speed", 25, 200, "100 = normal"),
        ]
        def save_bg_profile():
            bg_profiles[current_bg_effect[0]] = {k: int(v.get()) for k, v in adjustment_vars.items()}
        def load_bg_profile(effect_name):
            save_bg_profile()
            current_bg_effect[0] = effect_name
            profile = bg_profile(effect_name)
            for key, var in adjustment_vars.items():
                var.set(profile[key])
        def effect_chosen(_e=None):
            bgmedia.set("")              # choosing a built-in effect replaces the browsed file
            load_bg_profile(effect.get())
        effect_combo.bind("<<ComboboxSelected>>", effect_chosen)
        for label_text, key, low, high, hint in adjustment_specs:
            line = tk.Frame(adjustments, bg=BG)
            line.pack(fill="x", pady=2)
            tk.Label(line, text=label_text, bg=BG, fg=FG, width=19, anchor="w").pack(side="left")
            value_label = tk.Label(line, textvariable=adjustment_vars[key], bg=BG, fg=MUTED, width=5)
            value_label.pack(side="right")
            tk.Scale(line, variable=adjustment_vars[key], from_=low, to=high,
                     orient="horizontal", showvalue=False, resolution=1, bg=BG, fg=FG,
                     troughcolor=INPUT, highlightthickness=0, length=230).pack(
                         side="right", fill="x", expand=True, padx=6)
            tk.Label(adjustments, text=hint, bg=BG, fg=MUTED,
                     font=(UI_FONT, 8)).pack(anchor="w", padx=(2, 0))
        def reset_bg_defaults():
            for key, value in adjustment_defaults.items():
                adjustment_vars[key].set(value)
            save_bg_profile()
        self.btn(adjustments, "Default Settings", reset_bg_defaults, small=True).pack(
            anchor="e", pady=(5, 0))

        # Each entrance and exit effect stores its own timing and direction values.
        lyric_anim = tk.LabelFrame(content, text="Lyrics Animation & Timing",
                                   bg=BG, fg=FG, padx=10, pady=8)
        lyric_anim.pack(fill="x", padx=16, pady=(8, 12))
        in_effect_var = tk.StringVar(value=self.lyrics_style.get("lyrics_in_effect", "Fade In"))
        out_effect_var = tk.StringVar(value=self.lyrics_style.get("lyrics_out_effect", "Fade Out"))
        direction_var = tk.StringVar(value=self.lyrics_style.get("lyrics_direction", "Left"))
        anim_defaults = {"lyrics_in_duration": 650, "lyrics_out_duration": 350,
                         "lyrics_in_delay": 0, "lyrics_out_delay": 0}
        anim_vars = {k: tk.IntVar(value=int(self.lyrics_style.get(k, v)))
                     for k, v in anim_defaults.items()}
        in_profiles = self.lyrics_style.setdefault("entrance_effect_profiles", {})
        out_profiles = self.lyrics_style.setdefault("exit_effect_profiles", {})
        active_in = [in_effect_var.get()]
        active_out = [out_effect_var.get()]
        def save_anim_profile(profiles, name, keys):
            profiles[name] = {k: int(anim_vars[k].get()) for k in keys}
            if name == active_in[0]:
                profiles[name]["direction"] = direction_var.get()
        def load_anim_profile(profiles, name, keys, active):
            save_anim_profile(profiles, active[0], keys)
            active[0] = name
            p = profiles.get(name, {})
            for key in keys:
                anim_vars[key].set(int(p.get(key, anim_defaults[key])))
            if "direction" in p:
                direction_var.set(p["direction"])
        in_keys = ("lyrics_in_duration", "lyrics_in_delay")
        out_keys = ("lyrics_out_duration", "lyrics_out_delay")
        anim_grid = tk.Frame(lyric_anim, bg=BG)
        anim_grid.pack(fill="x")
        anim_grid.columnconfigure(0, weight=1)
        anim_grid.columnconfigure(1, weight=1)
        def anim_choice(parent, label, variable, values, row, col, callback=None):
            cell = tk.Frame(parent, bg=BG)
            cell.grid(row=row, column=col, sticky="ew", padx=5, pady=5)
            tk.Label(cell, text=label, bg=BG, fg=FG).pack(anchor="w")
            combo = ttk.Combobox(cell, textvariable=variable, values=values, state="readonly")
            combo.pack(fill="x", pady=(3, 0))
            if callback:
                combo.bind("<<ComboboxSelected>>", callback)
            return combo
        anim_choice(anim_grid, "Entrance (In) effect", in_effect_var,
                    ["None"] + LYRICS_ENTRANCE_EFFECTS, 0, 0,
                    lambda _e: load_anim_profile(in_profiles, in_effect_var.get(), in_keys, active_in))
        anim_choice(anim_grid, "Exit (Out) effect", out_effect_var,
                    ["None"] + LYRICS_EXIT_EFFECTS, 0, 1,
                    lambda _e: load_anim_profile(out_profiles, out_effect_var.get(), out_keys, active_out))
        anim_choice(anim_grid, "Movement direction", direction_var,
                    ["None", "Left", "Right", "Top", "Bottom"], 1, 0)
        timing_specs = [
            ("Entrance duration (ms)", "lyrics_in_duration", 80, 10000),
            ("Exit duration (ms)", "lyrics_out_duration", 80, 10000),
            ("Delay before entrance (ms)", "lyrics_in_delay", 0, 10000),
            ("Delay before exit (ms)", "lyrics_out_delay", 0, 10000),
        ]
        for idx, (label_text, key, low, high) in enumerate(timing_specs):
            cell = tk.Frame(anim_grid, bg=BG)
            cell.grid(row=2+idx//2, column=idx%2, sticky="ew", padx=5, pady=5)
            tk.Label(cell, text=label_text, bg=BG, fg=FG).pack(anchor="w")
            tk.Spinbox(cell, from_=low, to=high, increment=50, textvariable=anim_vars[key],
                       bg=INPUT, fg=FG, insertbackground=FG, buttonbackground=CARD,
                       relief="flat", width=10).pack(anchor="w", fill="x", pady=(3,0))
        def reset_anim_defaults():
            in_effect_var.set("Fade In")
            out_effect_var.set("Fade Out")
            active_in[0], active_out[0] = "Fade In", "Fade Out"
            for key, value in anim_defaults.items():
                anim_vars[key].set(value)
            direction_var.set("Left")
            if auto_transition_var.get():
                toggle_auto_transition()
            save_anim_profile(in_profiles, active_in[0], in_keys)
            save_anim_profile(out_profiles, active_out[0], out_keys)
        anim_footer = tk.Frame(lyric_anim, bg=BG)
        anim_footer.pack(fill="x", pady=(5, 0))
        auto_transition_var = tk.BooleanVar(value=bool(self.lyrics_style.get("auto_transition", False)))
        def toggle_auto_transition():
            enabled = not auto_transition_var.get()
            auto_transition_var.set(enabled)
            self.lyrics_style["auto_transition"] = enabled
            auto_transition_btn.configure(text=("Auto Transition: ON" if enabled else "Auto Transition"),
                                          bg=(ACCENT if enabled else BTN), fg=(ON_ACCENT if enabled else FG))
            self.refresh_lyrics_display()
            self.draw_lyrics_manager_preview()
        auto_transition_btn = self.btn(anim_footer,
            "Auto Transition: ON" if auto_transition_var.get() else "Auto Transition",
            toggle_auto_transition, small=True, primary=auto_transition_var.get())
        auto_transition_btn.pack(side="right", padx=(5, 0))
        self.btn(anim_footer, "Default Settings", reset_anim_defaults, small=True).pack(side="right")

        # Quick colour picker inspired by the uploaded colour-wheel reference.
        color_tools = tk.LabelFrame(content, text="Color Palette & Suggestions",
                                    bg=BG, fg=FG, padx=10, pady=8)
        color_tools.pack(fill="x", padx=16, pady=(2, 8))
        color_target = tk.StringVar(value="Lyrics text")
        target_row = tk.Frame(color_tools, bg=BG)
        target_row.pack(fill="x")
        tk.Label(target_row, text="Apply palette to:", bg=BG, fg=FG).pack(side="left")
        ttk.Combobox(target_row, textvariable=color_target,
                     values=["Background", "Lyrics text", "Song title"],
                     state="readonly", width=18).pack(side="left", padx=8)
        palette_colors = [
            "#FFFFFF", "#F5F5F5", "#DCE6F1", "#B8D8F0", "#6FA8DC", "#1C4587",
            "#000000", "#333333", "#666666", "#999999", "#CCCCCC", "#E6E6E6",
            "#FFF2CC", "#FFD966", "#F6B26B", "#E69138", "#CC0000", "#990000",
            "#F4CCCC", "#EA9999", "#E06666", "#FF00FF", "#C27BA0", "#741B47",
            "#D9D2E9", "#B4A7D6", "#8E7CC3", "#674EA7", "#351C75", "#20124D",
            "#D9EAD3", "#B6D7A8", "#93C47D", "#6AA84F", "#38761D", "#274E13",
            "#D0E0E3", "#A2C4C9", "#76A5AF", "#45818E", "#134F5C", "#0C343D",
            "#CFE2F3", "#9FC5E8", "#6D9EEB", "#3C78D8", "#1155CC", "#073763",
        ]
        swatches = tk.Frame(color_tools, bg=BG)
        swatches.pack(fill="x", pady=5)
        def set_target_color(value):
            if color_target.get() == "Background":
                bg.set(value)
            elif color_target.get() == "Song title":
                titlec.set(value)
            else:
                fg.set(value)
        for i, color_value in enumerate(palette_colors):
            tk.Button(swatches, bg=color_value, activebackground=color_value,
                      relief="flat", width=2, height=1, bd=1,
                      command=lambda c=color_value: set_target_color(c)).grid(
                          row=i//12, column=i%12, padx=2, pady=2, sticky="nsew")
        def choose_custom_color():
            from tkinter import colorchooser
            current = bg.get() if color_target.get() == "Background" else (
                titlec.get() if color_target.get() == "Song title" else fg.get())
            chosen = colorchooser.askcolor(color=current, parent=win, title="Choose a custom color")
            if chosen and chosen[1]:
                set_target_color(chosen[1].upper())
        self.btn(target_row, "Custom color…", choose_custom_color, small=True).pack(side="left", padx=8)

        suggestion_label = tk.Label(color_tools, text="Choose a color to see complementary suggestions.",
                                    bg=BG, fg=MUTED, anchor="w")
        suggestion_label.pack(fill="x", pady=(3, 2))
        suggestion_swatches = tk.Frame(color_tools, bg=BG)
        suggestion_swatches.pack(fill="x")
        def suggest_colors():
            import colorsys
            try:
                chosen = bg.get().strip() if color_target.get() == "Background" else fg.get().strip()
                if not re.fullmatch(r"#[0-9a-fA-F]{6}", chosen):
                    return
                r, g, b = [int(chosen[i:i+2], 16)/255 for i in (1,3,5)]
                h, s, v = colorsys.rgb_to_hsv(r,g,b)
                candidates = []
                for offset, label in ((.5, "Complement"), (1/3, "Triad 1"), (2/3, "Triad 2"),
                                      (.0833, "Analogous 1"), (.9167, "Analogous 2")):
                    rr, gg, bb = colorsys.hsv_to_rgb((h+offset)%1, max(.35,s), max(.45,v))
                    candidates.append((label, "#{:02X}{:02X}{:02X}".format(int(rr*255),int(gg*255),int(bb*255))))
                for child in suggestion_swatches.winfo_children():
                    child.destroy()
                suggestion_label.configure(text=f"Suggestions based on {chosen}: click a swatch to apply it")
                for label, value in candidates:
                    cell=tk.Frame(suggestion_swatches,bg=BG)
                    cell.pack(side="left", padx=3)
                    tk.Button(cell,bg=value,activebackground=value,relief="flat",width=4,
                              command=lambda c=value:set_target_color(c)).pack()
                    tk.Label(cell,text=label,bg=BG,fg=MUTED,font=(UI_FONT,7)).pack()
            except Exception:
                pass
        self.btn(color_tools, "Suggest complementary colors", suggest_colors, small=True).pack(
            anchor="w", pady=(3, 0))

        # Fast font-size presets plus editable numeric size.
        size_row = tk.Frame(content, bg=BG)
        size_row.pack(fill="x", padx=16, pady=(0, 8))
        tk.Label(size_row, text="Font size presets:", bg=BG, fg=FG).pack(side="left")
        ttk.Combobox(size_row, values=["24", "28", "32", "36", "40", "44", "48", "52",
                                       "56", "60", "64", "72", "80", "96", "120"],
                     textvariable=size, width=8).pack(side="left", padx=8)
        row = tk.Frame(content, bg=BG)
        row.pack(fill="x", padx=16, pady=12)
        tk.Label(row, text="Custom background image", bg=BG, fg=FG).pack(side="left")
        tk.Label(row, textvariable=img, bg=BG, fg=MUTED, width=24, anchor="e").pack(side="left", padx=4)

        def choose():
            path = filedialog.askopenfilename(
                parent=win, title="Choose background image",
                filetypes=[("Images", "*.jpg *.jpeg *.png *.bmp *.gif")],
            )
            if path:
                img.set(path)

        self.btn(row, "Browse…", choose, small=True).pack(side="right")

        footer = tk.Frame(win, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        footer.pack(side="bottom", fill="x")

        def sync_live_preview(*_args):
            """Reflect uncommitted dialog values in both preview and active display."""
            try:
                n = int(size.get())
                if not 18 <= n <= 120:
                    return
                candidate = dict(self.lyrics_style)
                candidate.update(
                    mode="Praise" if mode.get().startswith("Praise") else "Worship",
                    background=bg.get().strip(), effect=effect.get(),
                    text_color=fg.get().strip(), title_color=titlec.get().strip(),
                    font_size=n, font=font.get().strip() or "Segoe UI", image=img.get(),
                    bg_media=bgmedia.get(),
                    **{key: int(value.get()) for key, value in adjustment_vars.items()},
                    lyrics_in_effect=in_effect_var.get(), lyrics_out_effect=out_effect_var.get(),
                    lyrics_direction=direction_var.get(), auto_transition=auto_transition_var.get(),
                    **{key: int(value.get()) for key, value in anim_vars.items()},
                )
                self.lyrics_style.update(candidate)
                self.refresh_lyrics_display()
                self.draw_lyrics_manager_preview()
            except (ValueError, tk.TclError):
                pass

        # Trace every editable setting so changes are visible immediately without
        # writing lyrics_style.json. Apply remains the explicit save-to-disk action.
        live_vars = [mode, bg, effect, fg, titlec, size, font, img, bgmedia,
                     in_effect_var, out_effect_var, direction_var, auto_transition_var,
                     *adjustment_vars.values(), *anim_vars.values()]
        for live_var in live_vars:
            live_var.trace_add("write", sync_live_preview)

        def apply(target="default"):
            try:
                n = int(size.get())
                if not 18 <= n <= 120:
                    raise ValueError("Font size must be between 18 and 120.")
                for color in (bg.get(), fg.get(), titlec.get()):
                    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color.strip()):
                        raise ValueError("Colors must use the #RRGGBB format.")
                if img.get() and not os.path.isfile(img.get()):
                    raise ValueError("The selected background image could not be found.")
                if bgmedia.get() and not os.path.isfile(bgmedia.get()):
                    raise ValueError("The selected moving background file could not be found.")
                chosen_mode = "Praise" if mode.get().startswith("Praise") else "Worship"
                save_bg_profile()
                save_anim_profile(in_profiles, active_in[0], in_keys)
                save_anim_profile(out_profiles, active_out[0], out_keys)
                self.lyrics_style.update(
                    mode=chosen_mode, background=bg.get().strip(), effect=effect.get(),
                    text_color=fg.get().strip(), title_color=titlec.get().strip(),
                    font_size=n, font=font.get().strip() or "Segoe UI", image=img.get(),
                    bg_media=bgmedia.get(),
                    **{key: int(value.get()) for key, value in adjustment_vars.items()},
                    lyrics_in_effect=in_effect_var.get(),
                    lyrics_out_effect=out_effect_var.get(),
                    lyrics_direction=direction_var.get(),
                    auto_transition=auto_transition_var.get(),
                    **{key: int(value.get()) for key, value in anim_vars.items()},
                )
                chosen_bg = {k: self.lyrics_style[k] for k in SONG_BG_KEYS if k in self.lyrics_style}
                if target == "all":
                    own = [(x, x["bg"]) for x in self.lyrics_songs if "bg" in x]
                    for x, _ in own:
                        del x["bg"]
                    if not self.save_lyrics():
                        for x, value in own:
                            x["bg"] = value
                        return
                    self._default_bg = chosen_bg
                elif song is not None and target == "song":
                    previous = song.get("bg")
                    song["bg"] = chosen_bg
                    if not self.save_lyrics():
                        if previous is None:
                            song.pop("bg", None)
                        else:
                            song["bg"] = previous
                        return
                    self.lyrics_style.update(self._default_bg)   # the default stays as it was
                else:
                    self._default_bg = chosen_bg
                    if song is not None:
                        song.pop("bg", None)
                        if not self.save_lyrics():
                            return
                LYRICS_STYLE_FILE.parent.mkdir(parents=True, exist_ok=True)
                tmp = LYRICS_STYLE_FILE.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(self.lyrics_style, indent=2), encoding="utf-8")
                tmp.replace(LYRICS_STYLE_FILE)
                saved[0] = True
                win.destroy()          # redraws the display and preview with the saved choice
            except ValueError as exc:
                messagebox.showwarning("Background settings", str(exc), parent=win)
            except Exception as exc:
                messagebox.showerror("Background settings", f"Could not apply settings: {exc}", parent=win)

        def apply_all():
            if messagebox.askyesno("Apply to all songs", "Use this background and these effects for ALL songs?\n\n"
                                   "Songs lose their own backgrounds.", parent=win):
                apply("all")

        self.btn(footer, "Apply to all songs", apply_all).pack(side="top", fill="x", padx=14, pady=(9, 0))
        self.btn(footer, "Cancel", win.destroy).pack(side="right", padx=(4, 14), pady=9)
        if song:
            self.btn(footer, "Apply to this song", lambda: apply("song"), primary=True).pack(side="right", padx=4, pady=9)
        else:
            self.btn(footer, "Apply background & effects", apply, primary=True).pack(side="right", padx=4, pady=9)

    def lyrics_options(self):
        """The choices in Background & Effects, for the remote page."""
        fonts = sorted({n for n in tkfont.families(self.root) if n and not n.startswith("@")}, key=str.casefold)
        return {"effects": {m: effects_for_mode(m) for m in ("Praise", "Worship")},
                "mode_defaults": DEFAULT_EFFECT_BY_MODE, "fonts": fonts,
                "in_effects": ["None"] + LYRICS_ENTRANCE_EFFECTS, "out_effects": ["None"] + LYRICS_EXIT_EFFECTS,
                "bg_keys": list(SONG_BG_KEYS), "style_file": LYRICS_STYLE_FILE}

    def refresh_lyrics_display(self):
        for d in self.windows.values():
            if d.mode=="lyrics":
                d.arg["style"] = self.style_for(d.arg.get("song"))
                d.draw_lyrics()

    def present_selected_lyrics(self):
        i=self.selected_lyric_index()
        if i is None: return
        song=self.lyrics_songs[i]
        pages=[x.strip() for x in re.split(r"\n\s*\n",song.get("lyrics", "").strip()) if x.strip()]
        if not pages: pages=[song.get("lyrics","")]
        self.lyrics_page=0
        self.show(self.lyrics_target,"lyrics",{"title":song.get("title","Song"),"pages":pages,"song":song,"style":self.style_for(song)})
        self.draw_lyrics_manager_preview()

    def lyrics_step(self, delta):
        active=[d for d in self.windows.values() if d.mode=="lyrics"]
        # Use the live presentation page count when presenting; otherwise navigate
        # the selected song in the library preview so Next/Previous are never inert.
        if active:
            total=len(active[0].arg.get("pages",[]))
        else:
            idx=self.selected_lyric_index() if getattr(self,"lyrics_manager",None) else None
            if idx is None:
                return
            song=self.lyrics_songs[idx]
            total=len([x for x in re.split(r"\n\s*\n",song.get("lyrics","").strip()) if x.strip()])
        if total <= 0:
            return
        self.lyrics_page=max(0,min(total-1,self.lyrics_page+delta))
        for display in active:
            display.lyrics_page=self.lyrics_page
            display.draw_lyrics()
        try:
            if self.lyrics_manager and self.lyrics_manager.winfo_exists():
                self.draw_lyrics_manager_preview()
        except Exception:
            pass

    # ---------- display labels ----------
    def display_name(self, mon):
        return self.display_names.get(str(mon.idx), f"Display {mon.idx}")

    def rename_display(self, mon):
        current = self.display_name(mon)
        new_name = simpledialog.askstring(
            "Rename display", f"Enter a label for Display {mon.idx}:",
            initialvalue=current, parent=self.root
        )
        if new_name is None:
            return
        new_name = new_name.strip()
        if not new_name:
            messagebox.showinfo("Rename display", "The display label cannot be empty.")
            return
        self.display_names[str(mon.idx)] = new_name
        try:
            self.names_file.write_text(json.dumps(self.display_names, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            messagebox.showwarning("Display label", f"Label changed for this session, but could not be saved:\n{e}")
        self.build_panels()

    # ---------- file pickers that follow the Settings ----------
    def pick_file(self, title, kinds, folder_key, last_key):
        s = self.settings
        folder = ""
        candidates = [s.get(last_key)] if s.get("remember_last_folder") else []
        candidates.append(s.get(folder_key))
        for c in candidates:
            if c and os.path.isdir(c):
                folder = c
                break
        # "All files" is listed first so it is the default view: the filtered views depend on the
        # Windows/Tk version and must never be able to hide a file the person is looking for.
        types = [("All files", ("*.*",)), ("All supported files", s.pattern_list(*kinds))]
        if len(kinds) > 1:
            types += [(FORMAT_LABELS[k], s.pattern_list(k)) for k in kinds]
        kwargs = dict(parent=self.root, title=title, filetypes=types)
        if folder:
            kwargs["initialdir"] = folder
        path = filedialog.askopenfilename(**kwargs)
        if not path:
            return None
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.isfile(path):
            messagebox.showerror("File not found", f"The selected file does not exist:\n{path}")
            return None
        kind = s.kind_of(path)
        if kind not in kinds:
            allowed = ", ".join(e for k in kinds for e in s.exts(k))
            if kinds == ("presentation",):
                if not messagebox.askyesno("Unsupported file type",
                                           f"This file type is not in your supported formats ({allowed}).\n\n"
                                           "Try to open it in PowerPoint anyway?", parent=self.root):
                    return None
            else:
                messagebox.showwarning("Unsupported file type",
                                       f"This file type is not in your supported formats.\n\nAllowed: {allowed}\n\n"
                                       "You can change the list in Settings.")
                return None
        if s.get("remember_last_folder"):
            s.set(last_key, os.path.dirname(path))
            s.save()
        return path

    # ---------- media ----------
    def show_media(self, mon):
        path = self.pick_file(f"Choose a file for {self.display_name(mon)}",
                              ("video", "audio", "image"), "media_folder", "last_media_dir")
        if not path:
            return
        kind = self.settings.kind_of(path)
        # One media item at a time: stop media on any other display first.
        for idx, w in list(self.windows.items()):
            if w.mode == "media" and idx != mon.idx:
                self.close_display(idx)
        self.show(mon, "media", (path, kind))
        w = self.windows.get(mon.idx)
        if not w or w.mode != "media":
            return
        if w.media_error:
            messagebox.showwarning(
                "Could not play file",
                f"{os.path.basename(path)}\n\n{w.media_error}\n\n"
                "Neither Windows' built-in player nor the FFmpeg player could open this file. "
                "Check that the file is not damaged, or convert it to .mp4 (H.264).")
            return
        if w.player:
            w.player.set_volume(self.media_vol_var.get(), self.media_mute_var.get())
            if self.settings.get("media_autoplay"):
                w.player.play()
            else:
                w.player.seek_start()

    def active_media(self):
        for w in self.windows.values():
            if w.mode == "media" and w.exists():
                return w
        return None

    def build_media_card(self, parent):
        box = self.card(parent, fill="x", padx=16, pady=(0, 14))
        head = self.section_head(box, "Media")
        self.media_status = tk.Label(head, text="Nothing playing – use the Media button on a display.",
                                     bg=PANEL, fg=MUTED, anchor="w", justify="left", font=(UI_FONT, 10),
                                     width=1, cursor="fleur")
        self.media_status.pack(side="left", padx=12, fill="x", expand=True)
        # Bind after the status label is added. Tk events do not bubble from child
        # widgets to the header, so the old order made most of the Media header
        # appear draggable while actually ignoring the pointer on its text area.
        self.bind_section_drag("media", head)

        srow = tk.Frame(box, bg=CARD)
        srow.pack(fill="x", padx=16, pady=(14, 0))
        self.media_cur = tk.Label(srow, text="0:00", width=7, anchor="w", bg=CARD, fg=ACCENT_TXT,
                                  font=(UI_FONT, 11, "bold"))
        self.media_cur.pack(side="left")
        self.media_seek = SeekBar(srow, on_change=self.media_seek_preview, on_commit=self.media_seek_to)
        self.media_seek.pack(side="left", fill="x", expand=True, padx=8)
        self.media_seek.set_enabled(False)
        self.media_total = tk.Label(srow, text="0:00", width=7, anchor="e", bg=CARD, fg=MUTED, font=(UI_FONT, 11))
        self.media_total.pack(side="left")

        row = tk.Frame(box, bg=CARD)
        row.pack(fill="x", padx=16, pady=(10, 16))
        options = tk.Frame(row, bg=CARD)
        for text, var in (("Loop", self.media_loop_var), ("Mute", self.media_mute_var)):
            self.switch(options, text, var, self.media_options_changed).pack(side="left", padx=(0, 18))
        crow = self.media_buttons = tk.Frame(row, bg=CARD)
        self.btn(crow, "↺  Restart", self.media_restart)
        self.btn(crow, "«  10s", lambda: self.media_skip(-10))
        self.media_play_btn = self.btn(crow, "►  Play", self.media_toggle, primary=True, width=12)
        self.btn(crow, "10s  »", lambda: self.media_skip(10))
        self.btn(crow, "■  Stop", self.media_stop)
        flow(crow, crow.winfo_children())
        volume = tk.Frame(row, bg=CARD)
        tk.Label(volume, text="Volume", bg=CARD, fg=MUTED).pack(side="left", padx=(0, 8))
        self.media_vol_lbl = tk.Label(volume, text=f"{self.media_vol_var.get()}%", width=5, anchor="e",
                                      bg=CARD, fg=FG, font=(UI_FONT, 10))
        self.media_vol_lbl.pack(side="right")
        self.media_vol_bar = SeekBar(volume, on_change=self.media_volume_dragged,
                                     on_commit=lambda v: self.media_options_changed(), height=22, width=170)
        self.media_vol_bar.value = self.media_vol_var.get() / 100.0
        self.media_vol_bar.pack(side="left", fill="x", expand=True)

        def arrange(wide):
            small = not wide and 1 < row.winfo_width() < 520
            crow.grid(row=0, column=1 if wide else 0, columnspan=1 if wide else 2, sticky="ew")
            options.grid(row=0 if wide else 1, column=0, sticky="w", pady=(0 if wide else 10, 0))
            volume.grid(row=0 if wide else 1, column=2 if wide else 1, sticky="e", pady=(0 if wide else 10, 0))
            row.columnconfigure(0, weight=1, uniform="side" if wide else "")
            row.columnconfigure(1, weight=0 if wide else 1)
            row.columnconfigure(2, weight=1 if wide else 0, uniform="side" if wide else "")
            if small:                      # phone width: volume gets its own line
                volume.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        arrange(True)
        self.arrange_media = arrange
        row.bind("<Configure>", lambda e: arrange(not self.wide and e.width >= 1080))

    def media_volume_dragged(self, fraction):
        self.media_vol_var.set(int(round(fraction * 100)))
        self.media_vol_lbl.config(text=f"{self.media_vol_var.get()}%")
        self.media_volume_live()

    def media_seek_preview(self, fraction):
        w = self.active_media()
        if w and w.player:
            self.cfg(self.media_cur, text=fmt_ms(fraction * w.player.length()))

    def media_seek_to(self, fraction):
        w = self.active_media()
        if w and w.player:
            w.player.seek_to(int(fraction * w.player.length()))
            self._seek_hold_until = time.time() + 0.7

    def media_skip(self, seconds):
        w = self.active_media()
        if w and w.player:
            w.player.seek_relative(seconds * 1000)
            self._seek_hold_until = time.time() + 0.7

    def media_volume_live(self):
        w = self.active_media()
        if w and w.player:
            w.player.set_volume(self.media_vol_var.get(), self.media_mute_var.get())

    def media_options_changed(self):
        self.settings.set("media_loop", bool(self.media_loop_var.get()))
        self.settings.set("media_muted", bool(self.media_mute_var.get()))
        self.settings.set("media_volume", int(self.media_vol_var.get()))
        self.settings.save()
        self.media_volume_live()
        w = self.active_media()
        if w and w.player:
            w.player.loop = bool(self.media_loop_var.get())

    def media_toggle(self):
        w = self.active_media()
        if not w or not w.player:
            return
        p = w.player
        if not p.started or p.ended():
            p.restart() if p.started else p.play()
        elif p.paused:
            p.resume()
        else:
            p.pause()

    def media_restart(self):
        w = self.active_media()
        if w and w.player:
            w.player.restart()

    def media_stop(self):
        w = self.active_media()
        if w and w.player:
            w.player.rewind_and_stop()

    def media_loop(self):
        try:
            w = self.active_media()
            seek, cur, total = self.media_seek, self.media_cur, self.media_total
            if not w:
                self.cfg(self.media_status, text="Nothing playing – use the Media button on a display.", fg=MUTED)
                self.cfg(self.media_play_btn, text="►  Play")
                seek.set_enabled(False)
                seek.set(0)
                self.cfg(cur, text="0:00")
                self.cfg(total, text="0:00")
            elif not w.player:
                what = "Showing image" if w.arg[1] == "image" else "Could not play"
                self.cfg(self.media_status, text=f"{what}: {os.path.basename(w.arg[0])} on {self.display_name(w.mon)}",
                                         fg=MUTED if w.arg[1] == "image" else BAD)
                self.cfg(self.media_play_btn, text="►  Play")
                seek.set_enabled(False)
                seek.set(0)
                self.cfg(cur, text="0:00")
                self.cfg(total, text="0:00")
            else:
                p = w.player
                if p.ended():
                    if self.media_loop_var.get():
                        p.restart()
                    else:
                        p.rewind_and_stop()
                if not p.started:
                    state, label = "Ready", "►  Play"
                elif p.paused:
                    state, label = "Paused", "►  Resume"
                else:
                    state, label = "Playing", "❚❚  Pause"
                self.cfg(self.media_status, 
                    text=f"{state}: {os.path.basename(p.path)} on {self.display_name(w.mon)}", fg=GOOD if state == "Playing" else MUTED)
                self.cfg(self.media_play_btn, text=label)
                length = p.length()
                seek.set_enabled(length > 0)
                if not seek.dragging and time.time() >= self._seek_hold_until:
                    pos = p.position()
                    seek.set(pos / length if length else 0)
                    self.cfg(cur, text=fmt_ms(pos))
                self.cfg(total, text=fmt_ms(length))
        except Exception as e:
            print("media loop:", e)
        finally:
            self.root.after(300, self.media_loop)

    # ---------- PowerPoint ----------
    def show_powerpoint(self, mon):
        path = self.pick_file(f"Choose PowerPoint for {self.display_name(mon)}",
                              ("presentation",), "presentation_folder", "last_presentation_dir")
        if not path:
            return
        self.stop_ppt()
        self.close_display(mon.idx)  # a black screen / timer / media window would sit on top of the slide show
        self.ppt_path = path
        self.ppt_mon = mon
        token = self.ppt_token
        self.ppt_ctl = PptController(path, (mon.idx, mon.left, mon.top, mon.w, mon.h), self.display_name(mon),
                                     self.settings.get("ppt_loop"))
        self.ppt_ctl.start()
        self.bar_status.config(text="Starting PowerPoint…")
        self.root.after(80, lambda: self.pump_ppt(token))

    def show_current_powerpoint(self):
        """Bring back the current PowerPoint remote and slide show without asking for the file again."""
        ctl = self.ppt_ctl
        if ctl is None:
            self.bar_status.config(text="No PowerPoint presentation is currently open.")
            return
        try:
            if self.ppt_remote is None or not self.ppt_remote.winfo_exists():
                self.open_powerpoint_remote(self.ppt_count or ctl.count)
            else:
                self.ppt_remote.deiconify()
                self.ppt_remote.lift()
                self.ppt_remote.focus_force()
            ctl.cmds.put(("restore",))
            self.bar_status.config(text="Showing current PowerPoint…")
        except tk.TclError as e:
            self.bar_status.config(text=f"Could not show PowerPoint: {e}")

    def stop_ppt(self):
        """Ask the controller thread to end the show and close PowerPoint (in the background)."""
        self.ppt_token += 1
        self.stop_exporter()
        ctl, self.ppt_ctl = self.ppt_ctl, None
        if ctl is not None:
            ctl.cmds.put(("end",))
        self.bar_status.config(text="")
        if self.ppt_remote is not None:
            try:
                if self.ppt_remote.winfo_exists():
                    self.ppt_remote.withdraw()
            except tk.TclError:
                self.ppt_remote = None
        return ctl

    def ppt_cmd(self, *cmd):
        if self.ppt_ctl is not None:
            self.ppt_ctl.cmds.put(cmd)

    def pump_ppt(self, token):
        ctl = self.ppt_ctl
        if token != self.ppt_token or ctl is None:
            return
        try:
            for _ in range(20):
                try:
                    ev = ctl.events.get_nowait()
                except queue.Empty:
                    break
                kind = ev[0]
                if kind == "started":
                    self.bar_status.config(text="")
                    self.open_powerpoint_remote(ev[1])
                elif kind == "state":
                    self.apply_ppt_state(ev[1], ev[2])
                elif kind == "note":
                    self.ppt_flash(ev[1])
                elif kind == "start_error":
                    stage, err = ev[1], ev[2]
                    mon = self.ppt_mon
                    self.stop_ppt()
                    messagebox.showerror(
                        "Could not start PowerPoint",
                        f"Failed while {stage}.\n\nFile: {self.ppt_path}\n"
                        + (f"Display: {self.display_name(mon)} (Display {mon.idx})\n\n" if mon else "\n")
                        + f"Error: {err}\n\nCheck that Microsoft PowerPoint is installed and activated, "
                        "and that the presentation file can be opened normally.")
                    return
                elif kind == "closed":
                    return
        except Exception as e:
            print("pump_ppt:", e)
        if token == self.ppt_token and self.ppt_ctl is ctl:
            self.root.after(80, lambda: self.pump_ppt(token))

    def stop_exporter(self, wait=False):
        if self.exporter is not None:
            self.exporter.stop()
            if wait:
                self.exporter.join(3)
        self.exporter = None

    # ----- remote window -----
    def ppt_folder(self):
        return os.path.join(tempfile.gettempdir(), "DisplayControlPPT", str(self.ppt_token))

    def open_powerpoint_remote(self, count):
        token = self.ppt_token
        shutil.rmtree(os.path.join(tempfile.gettempdir(), "DisplayControlPPT"), ignore_errors=True)
        os.makedirs(self.ppt_folder(), exist_ok=True)
        if self.ppt_remote is not None:
            try:
                self.ppt_remote.destroy()
            except tk.TclError:
                pass
            self.ppt_remote = None
        self.slide_cache.clear()
        self.thumb_photos.clear()
        self.ppt_last_idx, self.ppt_fail, self.ppt_ended = 0, 0, False
        self.ppt_cur_src = self.ppt_next_src = None
        self.ppt_count = int(count)
        self.ppt_thumbs = [None] * self.ppt_count
        self.ppt_hi_ready, self.ppt_loaded, self.exporter_failed = set(), 0, False
        self.stop_exporter()
        self.exporter = SlideExporter(self.ppt_path, self.ppt_folder(), self.ppt_count)
        self.exporter.start()

        win = self.ppt_remote = tk.Toplevel(self.root)
        win.title("PowerPoint Remote – Tanghal Deck")
        win.configure(bg=BG)
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        win.geometry(f"{min(1180, int(sw * 0.85))}x{min(780, int(sh * 0.85))}+80+60")
        win.minsize(min(360, sw), min(560, sh - 80))
        self.maximize(win)
        win.protocol("WM_DELETE_WINDOW", win.withdraw)
        self.wheel_targets[str(win)] = lambda steps: self.gallery_scroll(steps)

        top = tk.Frame(win, bg=CARD)
        top.pack(fill="x", padx=10, pady=10)
        title = tk.Label(top, text="POWERPOINT REMOTE", bg=CARD, fg=FG, font=(UI_FONT, 15, "bold"))
        self.ppt_position = tk.Label(top, text="Slide 1", bg=CARD, fg=ACCENT_TXT, font=(UI_FONT, 12, "bold"))
        self.ppt_note = tk.Label(top, text="", bg=CARD, fg=MUTED, font=(UI_FONT, 10), wraplength=300)
        end = self.btn(top, "End show", self.ppt_end)
        layout_btn = self.btn(top, "Customize Layout", self.customize_ppt_remote_layout)
        previous = self.btn(top, "◀ Previous", self.ppt_previous)
        self.ppt_next_btn = self.btn(top, "Next ▶", self.ppt_next, primary=True)
        flow(top, [title, self.ppt_position, self.ppt_note, end, layout_btn, previous, self.ppt_next_btn],
             right=4, pady=5)
        self.ppt_narrow = False

        def watch_width(e):
            if e.widget is win and (e.width < 700) != self.ppt_narrow:
                self.ppt_narrow = e.width < 700
                self.apply_ppt_remote_layout(self.settings.get("ppt_remote_layout"), save=False)
        win.bind("<Configure>", watch_width)

        body = self.ppt_body = tk.PanedWindow(win, orient="horizontal", bg=BG, sashwidth=8, sashrelief="flat", opaqueresize=True)
        body.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        left = self.ppt_left = tk.Frame(body, bg=CARD)
        tk.Label(left, text="CURRENT SLIDE", bg=CARD, fg=MUTED, font=(UI_FONT, 10, "bold")).pack(anchor="w", padx=10, pady=6)
        self.ppt_cur_canvas = tk.Canvas(left, bg="black", highlightthickness=0, width=1, height=1)
        self.ppt_cur_canvas.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        body.add(left, minsize=240, stretch="always")

        right = self.ppt_right = tk.Frame(body, bg=CARD)
        panes = self.ppt_panes = tk.PanedWindow(right, orient="vertical", bg=CARD, sashwidth=8, sashrelief="flat", opaqueresize=True)
        panes.pack(fill="both", expand=True, padx=6, pady=6)
        next_frame = self.ppt_next_frame = tk.Frame(panes, bg=CARD)
        tk.Label(next_frame, text="NEXT SLIDE", bg=CARD, fg=MUTED, font=(UI_FONT, 10, "bold")).pack(anchor="w", padx=8, pady=6)
        self.ppt_next_canvas = tk.Canvas(next_frame, bg="black", highlightthickness=0, width=1, height=1)
        self.ppt_next_canvas.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        panes.add(next_frame, minsize=100, height=190, stretch="never")

        gal = self.ppt_gal_frame = tk.Frame(panes, bg=CARD)
        head = tk.Frame(gal, bg=CARD)
        head.pack(fill="x", padx=8, pady=(8, 4))
        tk.Label(head, text="ALL SLIDES – CLICK TO JUMP", bg=CARD, fg=MUTED, font=(UI_FONT, 10, "bold")).pack(side="left")
        self.ppt_progress = tk.Label(head, text="", bg=CARD, fg=MUTED, font=(UI_FONT, 9))
        self.ppt_progress.pack(side="right")
        wrap = tk.Frame(gal, bg=CARD)
        wrap.pack(fill="both", expand=True, padx=4, pady=(0, 4))
        self.ppt_gallery = tk.Canvas(wrap, bg=PANEL, highlightthickness=0, width=1, height=1,
                                     yscrollincrement=24, cursor="hand2")
        self.ppt_gal_bar = tk.Scrollbar(wrap, orient="vertical", command=self.gallery_yview)
        self.ppt_gallery.configure(yscrollcommand=self.gallery_scroll_set)
        self.ppt_gal_bar.pack(side="right", fill="y")
        self.ppt_gallery.pack(side="left", fill="both", expand=True)
        panes.add(gal, minsize=140, stretch="always")
        body.add(right, minsize=200, width=340, stretch="never")

        self._redraw_job = None
        self._gal_job = None
        self._gal_region = None
        for cv in (self.ppt_cur_canvas, self.ppt_next_canvas):
            cv.bind("<Configure>", lambda e: self.schedule_remote_redraw())
        self.ppt_gallery.bind("<Configure>", lambda e: self.schedule_gallery_draw())
        self.ppt_gallery.bind("<Button-1>", self.gallery_click)
        for key, fn in (("<Right>", self.ppt_next), ("<space>", self.ppt_next), ("<Next>", self.ppt_next),
                        ("<Left>", self.ppt_previous), ("<Prior>", self.ppt_previous),
                        ("<Home>", lambda: self.ppt_goto(1)), ("<End>", lambda: self.ppt_goto(self.ppt_count))):
            win.bind(key, lambda e, fn=fn: fn())
        win.bind("<Up>", lambda e: self.gallery_scroll(-3))
        win.bind("<Down>", lambda e: self.gallery_scroll(3))

        self.apply_ppt_remote_layout(self.settings.get("ppt_remote_layout"), save=False)
        win.update_idletasks()
        self.root.after(50, lambda: self.pump_exporter(token))

    def customize_ppt_remote_layout(self):
        """Let the operator choose a saved arrangement for the PowerPoint remote."""
        if not self.remote_alive():
            return
        dialog = tk.Toplevel(self.ppt_remote)
        dialog.title("Customize PowerPoint Remote Layout")
        dialog.configure(bg=CARD)
        dialog.transient(self.ppt_remote)
        dialog.resizable(False, False)
        current = self.settings.get("ppt_remote_layout")
        selected = tk.StringVar(value=current if current in ("presenter", "current_next", "all_slides", "vertical", "top_grid") else "presenter")
        tk.Label(dialog, text="CUSTOMIZE LAYOUT", bg=CARD, fg=FG,
                 font=(UI_FONT, 12, "bold")).pack(anchor="w", padx=16, pady=(14, 8))
        options = [
            ("presenter", "Presenter View — Current slide left, Next slide and All Slides right"),
            ("current_next", "Current + Next — Two large side-by-side previews"),
            ("all_slides", "Slide Overview — All Slides gallery fills the workspace"),
            ("vertical", "Vertical Presenter — Current slide above Next and All Slides"),
            ("top_grid", "Main + Slide Cards — Main slide on top, responsive card grid below (5 per row by default)"),
        ]
        for value, label in options:
            tk.Radiobutton(dialog, text=label, variable=selected, value=value,
                           bg=CARD, fg=FG, selectcolor=INPUT, activebackground=CARD,
                           activeforeground=FG, wraplength=440, justify="left",
                           font=(UI_FONT, 9)).pack(anchor="w", padx=16, pady=5)
        tk.Label(dialog, text="You can still resize the panels by dragging their dividers.",
                 bg=CARD, fg=MUTED, font=(UI_FONT, 9)).pack(anchor="w", padx=16, pady=(6, 10))
        row = tk.Frame(dialog, bg=CARD)
        row.pack(fill="x", padx=12, pady=(0, 12))
        def apply():
            self.apply_ppt_remote_layout(selected.get(), save=True)
            dialog.destroy()
        self.btn(row, "Cancel", dialog.destroy).pack(side="right", padx=4)
        self.btn(row, "Apply layout", apply, primary=True).pack(side="right", padx=4)
        dialog.update_idletasks()
        x = self.ppt_remote.winfo_rootx() + max(10, (self.ppt_remote.winfo_width() - dialog.winfo_width()) // 2)
        y = self.ppt_remote.winfo_rooty() + max(10, (self.ppt_remote.winfo_height() - dialog.winfo_height()) // 2)
        dialog.geometry(f"+{x}+{y}")
        dialog.grab_set()

    def apply_ppt_remote_layout(self, layout, save=True):
        """Rearrange the existing preview widgets without recreating slide images."""
        if not self.remote_alive() and not hasattr(self, "ppt_body"):
            return
        layout = layout if layout in ("presenter", "current_next", "all_slides", "vertical", "top_grid") else "presenter"
        body, panes = self.ppt_body, self.ppt_panes
        try:
            for widget in (self.ppt_left, self.ppt_right):
                try:
                    body.remove(widget)
                except tk.TclError:
                    pass
            for widget in (self.ppt_next_frame, self.ppt_gal_frame):
                try:
                    panes.remove(widget)
                except tk.TclError:
                    pass
            if getattr(self, "ppt_narrow", False):   # phone width: stack everything
                body.configure(orient="vertical")
                panes.configure(orient="vertical")
                panes.add(self.ppt_next_frame, minsize=80, height=120, stretch="never")
                panes.add(self.ppt_gal_frame, minsize=100, stretch="always")
                body.add(self.ppt_left, minsize=120, height=200, stretch="always")
                body.add(self.ppt_right, minsize=200, stretch="always")
            elif layout == "presenter":
                body.configure(orient="horizontal")
                panes.configure(orient="vertical")
                panes.add(self.ppt_next_frame, minsize=100, height=190, stretch="never")
                panes.add(self.ppt_gal_frame, minsize=140, stretch="always")
                body.add(self.ppt_left, minsize=240, stretch="always")
                body.add(self.ppt_right, minsize=200, width=340, stretch="never")
            elif layout == "current_next":
                body.configure(orient="horizontal")
                panes.configure(orient="horizontal")
                panes.add(self.ppt_next_frame, minsize=180, stretch="always")
                body.add(self.ppt_left, minsize=240, stretch="always")
                body.add(self.ppt_right, minsize=240, stretch="always")
            elif layout == "all_slides":
                body.configure(orient="horizontal")
                panes.configure(orient="vertical")
                panes.add(self.ppt_gal_frame, minsize=180, stretch="always")
                body.add(self.ppt_right, minsize=300, stretch="always")
            elif layout == "vertical":  # current on top, next + gallery below
                body.configure(orient="vertical")
                panes.configure(orient="horizontal")
                panes.add(self.ppt_next_frame, minsize=180, stretch="always")
                panes.add(self.ppt_gal_frame, minsize=180, stretch="always")
                body.add(self.ppt_left, minsize=180, stretch="always")
                body.add(self.ppt_right, minsize=180, stretch="always")
            else:  # top_grid: large current slide above a full-width slide-card grid
                body.configure(orient="vertical")
                panes.configure(orient="vertical")
                panes.add(self.ppt_gal_frame, minsize=180, stretch="always")
                body.add(self.ppt_left, minsize=220, height=430, stretch="always")
                body.add(self.ppt_right, minsize=220, stretch="always")
            body.update_idletasks()
            self.schedule_remote_redraw()
            self.schedule_gallery_draw()
            if save:
                self.settings.set("ppt_remote_layout", layout)
                error = self.settings.save()
                if error:
                    self.ppt_flash(f"Layout applied, but preference could not be saved: {error}")
        except (tk.TclError, AttributeError) as exc:
            print("PowerPoint remote layout:", exc)

    def remote_alive(self):
        try:
            return self.ppt_remote is not None and bool(self.ppt_remote.winfo_exists())
        except tk.TclError:
            return False

    # ----- slide images -----
    def load_image(self, path):
        im = Image.open(path)
        im.load()
        return im.convert("RGB")

    def get_slide(self, number):
        """Best image available right now for a slide; never blocks on PowerPoint."""
        if number in self.slide_cache:
            self.slide_cache.move_to_end(number)
            return self.slide_cache[number]
        if number in self.ppt_hi_ready:
            try:
                im = self.load_image(self.exporter_path(number))
                self.slide_cache[number] = im
                while len(self.slide_cache) > 16:
                    self.slide_cache.popitem(last=False)
                return im
            except Exception:
                pass
        thumb = self.ppt_thumbs[number - 1] if 0 < number <= len(self.ppt_thumbs) else None
        return thumb or None

    def exporter_path(self, number):
        return os.path.join(self.ppt_folder(), f"slide_{number}.jpg")

    def update_sources(self):
        idx, count = self.ppt_last_idx, self.ppt_count
        if self.exporter:
            self.exporter.set_want([idx, idx + 1])
        self.ppt_cur_src = self.get_slide(idx) if idx else None
        self.ppt_next_src = self.get_slide(idx + 1) if 0 < idx < count else None
        self.redraw_remote_images()

    def draw_fit(self, canvas, src, attr, empty_text=""):
        canvas.delete("all")
        cw, ch = canvas.winfo_width(), canvas.winfo_height()
        if cw < 4 or ch < 4:
            return
        if src is None:
            setattr(self, attr, None)
            canvas.create_text(cw // 2, ch // 2, text=empty_text or "Loading preview…", fill=MUTED,
                               font=(UI_FONT, 11))
            return
        scale = min(cw / src.width, ch / src.height)
        nw, nh = max(1, int(src.width * scale)), max(1, int(src.height * scale))
        photo = ImageTk.PhotoImage(src.resize((nw, nh), RESAMPLE))
        setattr(self, attr, photo)
        canvas.create_image(cw // 2, ch // 2, image=photo)

    def schedule_remote_redraw(self):
        if getattr(self, "_redraw_job", None):
            self.root.after_cancel(self._redraw_job)
        self._redraw_job = self.root.after(40, self.redraw_remote_images)

    def redraw_remote_images(self):
        self._redraw_job = None
        if not self.remote_alive():
            return
        self.draw_fit(self.ppt_cur_canvas, self.ppt_cur_src, "ppt_cur_photo")
        last = self.ppt_last_idx >= self.ppt_count > 0
        self.draw_fit(self.ppt_next_canvas, self.ppt_next_src, "ppt_next_photo",
                      "Last slide" if last else "")

    # ----- thumbnail gallery (one canvas, only visible rows are drawn) -----
    def gallery_metrics(self):
        """Return responsive card-grid dimensions for the slide gallery."""
        w = max(1, self.ppt_gallery.winfo_width())
        gap = 12
        # At the normal remote-window width this targets five cards per row.
        # As the gallery narrows, columns reduce automatically; on wider
        # windows they can expand without forcing a horizontal scrollbar.
        cols = max(1, min(8, (w + gap) // (190 + gap)))
        card_w = max(110, (w - gap * (cols + 1)) // cols)
        image_w = max(90, card_w - 16)
        image_h = max(50, int(image_w * 9 / 16))
        card_h = image_h + 34
        row_h = card_h + gap
        return w, image_w, image_h, row_h, cols

    def pump_exporter(self, token):
        if token != self.ppt_token or not self.remote_alive() or self.exporter is None:
            return
        try:
            update = gal = False
            for _ in range(12):
                try:
                    kind, n, err = self.exporter.results.get_nowait()
                except queue.Empty:
                    break
                if kind == "error":
                    self.exporter_failed = True
                    self.ppt_note.config(text=f"Background previews unavailable: {err}"[:120], fg=BAD)
                    update = True
                elif kind == "thumb":
                    self.ppt_loaded += 1
                    gal = True
                    try:
                        if err:
                            raise RuntimeError(err)
                        self.ppt_thumbs[n - 1] = self.load_image(self.exporter.thumb_path(n))
                    except Exception:
                        self.ppt_thumbs[n - 1] = False
                    if n in (self.ppt_last_idx, self.ppt_last_idx + 1):
                        update = True
                elif kind == "hi" and not err:
                    self.ppt_hi_ready.add(n)
                    self.slide_cache.pop(n, None)
                    if n in (self.ppt_last_idx, self.ppt_last_idx + 1):
                        update = True
            if self.ppt_loaded < self.ppt_count and not self.exporter_failed:
                self.ppt_progress.config(text=f"Loading previews {self.ppt_loaded}/{self.ppt_count}")
            else:
                self.ppt_progress.config(text="")
            if update:
                self.update_sources()
            if gal:
                self.schedule_gallery_draw()
        except Exception as e:
            print("preview pump:", e)
        finally:
            self.root.after(60, lambda: self.pump_exporter(token))

    def schedule_gallery_draw(self):
        if getattr(self, "_gal_job", None) is None:
            self._gal_job = self.root.after_idle(self.draw_gallery)

    def set_gallery_region(self, w, total):
        region = (0, 0, int(w), int(total))
        if region != self._gal_region:
            self._gal_region = region
            self.ppt_gallery.configure(scrollregion=region)

    def draw_gallery(self):
        self._gal_job = None
        if not self.remote_alive():
            return
        self._drawing = True
        try:
            self._draw_gallery()
        finally:
            self._drawing = False

    def _draw_gallery(self):
        c = self.ppt_gallery
        w, image_w, image_h, row_h, cols = self.gallery_metrics()
        count = self.ppt_count
        rows = (count + cols - 1) // cols
        self.set_gallery_region(w, max(row_h * rows + 8, 1))
        if len(self.thumb_photos) > 250:
            self.thumb_photos.clear()
        top = c.canvasy(0)
        bottom = top + c.winfo_height()
        first_row = max(0, int(top // row_h))
        last_row = min(rows - 1, int(bottom // row_h) + 1)
        c.delete("all")
        cur = self.ppt_last_idx
        gap = 12
        card_w = max(110, (w - gap * (cols + 1)) // cols)
        for row in range(first_row, last_row + 1):
            for col in range(cols):
                n = row * cols + col + 1
                if n > count:
                    break
                x = gap + col * (card_w + gap)
                y = row * row_h + 5
                is_cur = n == cur
                x2, y2 = x + card_w, y + image_h + 30
                c.create_rectangle(x, y, x2, y2,
                                   fill=ROW_CUR if is_cur else ROW,
                                   outline=ACCENT if is_cur else THUMB_LINE,
                                   width=2 if is_cur else 1)
                im = self.ppt_thumbs[n - 1] if n - 1 < len(self.ppt_thumbs) else None
                if im:
                    key = (n, image_w, image_h)
                    photo = self.thumb_photos.get(key)
                    if photo is None:
                        photo = ImageTk.PhotoImage(im.resize((image_w, image_h), RESAMPLE))
                        self.thumb_photos[key] = photo
                    c.create_image(x + (card_w - image_w) // 2, y + 6,
                                   anchor="nw", image=photo)
                else:
                    c.create_rectangle(x + 8, y + 6, x + 8 + image_w, y + 6 + image_h,
                                       fill="#000000", outline=THUMB_LINE)
                    c.create_text(x + card_w // 2, y + 6 + image_h // 2,
                                  text="…" if im is None else "no preview", fill=MUTED)
                c.create_text(x + card_w // 2, y + image_h + 20,
                              text=f"Slide {n}", anchor="center", fill=FG,
                              font=(UI_FONT, 9, "bold"))

    def gallery_scroll_set(self, first, last):
        self.ppt_gal_bar.set(first, last)
        if not self._drawing:
            self.schedule_gallery_draw()

    def gallery_yview(self, *args):
        self.ppt_gallery.yview(*args)
        self.schedule_gallery_draw()

    def gallery_scroll(self, steps):
        if self.remote_alive():
            self.ppt_gallery.yview_scroll(int(steps), "units")

    def gallery_see(self, n):
        c = self.ppt_gallery
        _, _, _, rh, cols = self.gallery_metrics()
        rows = (self.ppt_count + cols - 1) // cols
        total = rh * rows
        if total <= 0:
            return
        self.set_gallery_region(max(1, c.winfo_width()), total)
        row = (n - 1) // cols
        row_top, row_bottom = row * rh, (row + 1) * rh
        view_top = c.canvasy(0)
        view_bottom = view_top + c.winfo_height()
        if row_top < view_top or row_bottom > view_bottom:
            c.yview_moveto(max(0.0, (row_top - max(0, (c.winfo_height() - rh) // 2)) / total))

    def gallery_click(self, e):
        w, _, _, rh, cols = self.gallery_metrics()
        gap = 12
        card_w = max(110, (w - gap * (cols + 1)) // cols)
        x = self.ppt_gallery.canvasx(e.x)
        y = self.ppt_gallery.canvasy(e.y)
        col = int(max(0, x - gap) // (card_w + gap))
        row = int(max(0, y - 5) // rh)
        # Ignore clicks in the gutters between cards.
        card_left = gap + col * (card_w + gap)
        if col >= cols or x < card_left or x > card_left + card_w:
            return
        n = row * cols + col + 1
        if 1 <= n <= self.ppt_count:
            self.ppt_goto(n)

    # ----- slide show control -----
    def ppt_goto(self, number):
        self.ppt_cmd("goto", max(1, min(max(1, self.ppt_count), int(number))))

    def ppt_next(self):
        self.ppt_cmd("next")

    def ppt_previous(self):
        self.ppt_cmd("prev")

    def ppt_end(self):
        self.stop_ppt()

    def apply_ppt_state(self, idx, ended, force=False):
        if not self.remote_alive():
            return
        if ended:
            self.ppt_ended = True
            self.ppt_position.config(text="Show ended")
            self.ppt_next_btn.config(state="disabled")
            return
        self.ppt_ended = False
        if idx == self.ppt_last_idx and not force:
            return
        self.ppt_last_idx = idx
        count = self.ppt_count
        self.ppt_position.config(text=f"Slide {idx} of {count}")
        at_end = idx >= count and not self.settings.get("ppt_loop")
        self.ppt_next_btn.config(state="normal", text="Last slide" if at_end else "Next ▶")
        self.update_sources()
        self.gallery_see(idx)
        self.schedule_gallery_draw()

    def ppt_flash(self, text):
        if self.remote_alive():
            self.ppt_note.config(text=text, fg=ACCENT_TXT)
            self.root.after(3500, lambda: self.remote_alive() and self.ppt_note.config(text=""))

    # ---------- duplicate ----------
    def duplicate_to_multiple(self, source_mon):
        dialog = tk.Toplevel(self.root)
        dialog.title("Duplicate display")
        dialog.configure(bg=CARD)
        dialog.transient(self.root)
        dialog.grab_set()
        tk.Label(dialog, text=f"Copy {self.display_name(source_mon)} to:",
                 bg=CARD, fg=FG, font=(UI_FONT, 11, "bold")).pack(anchor="w", padx=14, pady=(14, 8))
        choices = {}
        for target in self.mons:
            if target.idx == source_mon.idx:
                continue
            var = tk.BooleanVar(value=False)
            choices[target.idx] = var
            tk.Checkbutton(dialog, text=f"{self.display_name(target)}  ({target.w}×{target.h})",
                           variable=var, bg=CARD, fg=FG, selectcolor=INPUT,
                           activebackground=CARD, activeforeground=FG).pack(anchor="w", padx=14, pady=3)

        def apply():
            selected = [idx for idx, var in choices.items() if var.get()]
            if not selected:
                messagebox.showinfo("Duplicate display", "Select at least one destination display.", parent=dialog)
                return
            for idx in selected:
                target = next(m for m in self.mons if m.idx == idx)
                self.show(target, "mirror", source_mon.idx)
            dialog.destroy()

        row = tk.Frame(dialog, bg=CARD)
        row.pack(fill="x", padx=12, pady=12)
        self.btn(row, "Duplicate to selected", apply, primary=True).pack(side="left", padx=4)
        self.btn(row, "Cancel", dialog.destroy).pack(side="left", padx=4)

    # ---------- displays ----------
    def monitor_at(self, x, y):
        for m in self.mons:   # test screens sit on top of the real ones, so they win
            if m.virtual and m.live and m.contains(x, y):
                return m
        for m in self.mons:
            if not m.virtual and m.contains(x, y):
                return m
        return None

    def controller_monitor(self):
        r = self.root
        x, y = r.winfo_rootx() + r.winfo_width() // 2, r.winfo_rooty() + r.winfo_height() // 2
        return next((m for m in self.mons if not m.virtual and m.contains(x, y)), None)

    def show(self, m, mode, arg=None):
        here = self.controller_monitor()
        if here and here.idx == m.idx:
            messagebox.showinfo("Tanghal Deck", f"Display {m.idx} is the display this control window is on. "
                                "Pick another display, or move this window to a different display first.")
            return
        if mode == "message" and not arg:          # another PC sends the text along
            arg = simpledialog.askstring("Message", f"Text to show on display {m.idx}:", parent=self.root)
            if not arg:
                return
        if self.ppt_ctl is not None and self.ppt_mon is not None and self.ppt_mon.idx == m.idx:
            self.stop_ppt()  # the slide show owns this display; replace it
        self.close_display(m.idx)
        self.windows[m.idx] = DisplayWindow(self, m, mode, arg)

    def close_display(self, idx):
        w = self.windows.pop(idx, None)
        if w:
            w.close()

    def close_all(self):
        for idx in list(self.windows):
            self.close_display(idx)

    def identify(self):
        here = self.controller_monitor()
        for m in self.mons:
            if here and here.idx == m.idx:
                continue
            w = DisplayWindow(self, m, "identify")
            self.temp.append(w)
            self.root.after(3000, w.close)

    def refresh(self):
        self.close_all()
        ndi_output.stop_all(self)
        try:
            self.sct.close()
        except Exception:
            pass
        self.sct = (getattr(mss, "MSS", None) or mss.mss)()
        self.mons = [Mon(i + 1, m) for i, m in enumerate(self.sct.monitors[1:])]
        self.add_test_mons()
        self.layout_key = None
        self.relayout()

    # ---------- test mode (pretend screens, for trying the app without a monitor or projector) ----------
    def add_test_mons(self):
        w, h = TEST_SIZES[self.test_size]
        desktop = self.sct.monitors[0]      # all real screens together
        real = len(self.mons)
        for n in range(self.test_count):
            left = desktop["left"] - (n + 1) * (w + 100)   # beyond the left edge, out of sight
            m = Mon(real + n + 1, {"left": left, "top": desktop["top"], "width": w, "height": h})
            m.virtual, m.live = True, False
            self.mons.append(m)

    def sync_test_mon(self, window):
        """Remember which hidden window the preview of this test screen has to copy."""
        m = window.mon
        m.hwnd, m.live = window.win.winfo_id(), True
        try:
            m.hwnd = ctypes.windll.user32.GetAncestor(m.hwnd, 2) or m.hwnd   # the outer window
        except Exception:
            pass

    def test_frame(self, m):
        """What a test screen is showing (called from the preview thread)."""
        black = Image.new("RGB", (m.w, m.h), "black")
        if self.ppt_ctl is not None and self.ppt_mon is not None and self.ppt_mon.idx == m.idx:
            src = self.ppt_cur_src      # the slide show itself is hidden: show the current slide
            if src is not None:
                img = ImageOps.contain(src, black.size)
                black.paste(img, ((m.w - img.width) // 2, (m.h - img.height) // 2))
            return black
        return (m.live and grab_hidden_window(m.hwnd, m.w, m.h)) or black

    def set_test_mode(self, count, size):
        ctl = self.stop_ppt()
        if ctl is not None:
            ctl.join(4)
        for w in self.temp:
            w.close()
        self.temp = []
        self.close_all()
        self.test_count, self.test_size = count, size
        self.lyrics_target = None
        self.cfg(self.test_btn, text=f"Test mode: {count} ON" if count else "Test mode")
        self.refresh()

    def open_test_mode(self):
        d = tk.Toplevel(self.root)
        d.title("Test mode")
        d.configure(bg=CARD)
        d.transient(self.root)
        d.grab_set()
        tk.Label(d, text="Try the app without a monitor or projector.\nTest screens appear only in their Display panels.",
                 bg=CARD, fg=FG, font=(UI_FONT, 10), justify="left").pack(anchor="w", padx=14, pady=(14, 8))
        row = tk.Frame(d, bg=CARD)
        row.pack(fill="x", padx=14, pady=4)
        tk.Label(row, text="Number of test screens", bg=CARD, fg=FG).pack(side="left")
        count = tk.StringVar(value=str(self.test_count or 2))
        tk.Spinbox(row, from_=1, to=6, width=3, textvariable=count, font=(UI_FONT, 14), bg=INPUT, fg=FG,
                   buttonbackground=BTN, relief="flat").pack(side="left", padx=10)
        size = tk.StringVar(value=self.test_size)
        for name in TEST_SIZES:
            tk.Radiobutton(d, text=name, value=name, variable=size, bg=CARD, fg=FG, selectcolor=INPUT,
                           activebackground=CARD, activeforeground=FG).pack(anchor="w", padx=14)

        def apply(on):
            try:
                n = max(1, min(6, int(count.get()))) if on else 0
            except ValueError:
                messagebox.showinfo("Test mode", "Enter a number from 1 to 6.", parent=d)
                return
            d.destroy()
            self.set_test_mode(n, size.get())

        row = tk.Frame(d, bg=CARD)
        row.pack(fill="x", padx=12, pady=12)
        self.btn(row, "Start test", lambda: apply(True), primary=True).pack(side="left", padx=4)
        self.btn(row, "Turn off", lambda: apply(False)).pack(side="left", padx=4)
        self.btn(row, "Cancel", d.destroy).pack(side="left", padx=4)

    # ---------- live preview ----------
    def grab(self, m):
        shot = self.sct.grab({"left": m.left, "top": m.top, "width": m.w, "height": m.h})
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    def mirror_frame(self, src_img, src, tw, th, pointer):
        scale = min(tw / src.w, th / src.h)
        nw, nh = max(1, int(src.w * scale)), max(1, int(src.h * scale))
        img = src_img.resize((nw, nh), RESAMPLE, reducing_gap=2.0) if (nw, nh) != src_img.size else src_img.copy()
        if pointer and src.contains(*pointer):
            draw_cursor(img, (pointer[0] - src.left) * scale, (pointer[1] - src.top) * scale, max(18, tw // 70))
        out = Image.new("RGB", (tw, th), "black")
        out.paste(img, ((tw - nw) // 2, (th - nh) // 2))
        return out

    def tick(self):
        """Slow housekeeping (about 8 times a second): tells PreviewWorker what to capture and refreshes
        the status texts. The pictures themselves arrive through pump_preview()."""
        delay = 120
        try:
            if self.root.state() == "iconic":
                self.preview.set_request(None)  # nobody is looking: stop capturing
                delay = 500
                return
            now = time.time()
            px, py = self.root.winfo_pointerxy()
            at = self.monitor_at(px, py)
            here = self.controller_monitor()
            self.windows = {i: w for i, w in self.windows.items() if w.exists()}
            shown = {w.mon.idx: w for w in self.temp if w.exists()}   # "Identify displays" numbers
            shown = {**self.windows, **shown}
            for m in self.mons:
                if m.virtual:
                    if m.idx in shown:
                        self.sync_test_mon(shown[m.idx])
                    else:
                        m.live = False
            mirrors = [(w.mon.idx, w.mon.w, w.mon.h, w.arg) for w in self.windows.values() if w.mode == "mirror"]
            capture = {src for _, _, _, src in mirrors}
            fast = {src: PreviewWorker.MOTION for src in capture}
            for w in self.windows.values():  # a video that is playing needs smooth previews
                pl = w.player if w.mode == "media" else None
                if pl is not None and w.arg[1] == "video" and getattr(pl, "started", False) and not pl.paused:
                    fast.setdefault(w.mon.idx, PreviewWorker.VIDEO)
                elif w.mode == "lyrics" and w.arg.get("style", {}).get("bg_media"):
                    fast.setdefault(w.mon.idx, PreviewWorker.VIDEO)
            panels = []
            for m in self.mons:
                p = self.panels.get(m.idx)
                if not p:
                    continue
                is_here = bool(here and here.idx == m.idx)
                panels.append((m.idx, p["pw"], p["ph"], is_here))
                if not is_here:
                    capture.add(m.idx)
            self.preview.set_request(dict(mons=list(self.mons), panels=panels, capture=capture, mirrors=mirrors,
                                          fast=fast, pointer=(px, py)))
            for m in self.mons:
                p = self.panels.get(m.idx)
                if not p:
                    continue
                self.cfg(p["frame"], highlightbackground=ACCENT if (at and at.idx == m.idx) else BORDER)
                w = self.windows.get(m.idx)
                active = None
                if w:
                    if now - w._fs_t > 1.0:  # the fullscreen check is slow, once a second is plenty
                        w._fs, w._fs_t = w.is_fullscreen(), now
                    ok = w._fs
                    active = {"timer": "Timer", "black": "Black", "message": "Message", "media": "Media",
                              "lyrics": "Lyrics", "scripture": "Bible", "mirror": "Copy of"}.get(w.mode)
                    self.cfg(p["status"], text=f"{w.title}  •  {'Fullscreen ✔' if ok else 'Not fullscreen ✖'}",
                             fg=GOOD if ok else BAD)
                elif self.ppt_ctl is not None and self.ppt_mon is not None and self.ppt_mon.idx == m.idx:
                    active = "PowerPoint"
                    self.cfg(p["status"], text="Slide show", fg=GOOD)
                else:
                    self.cfg(p["status"], text="", fg=MUTED)
                live = bool(w) or active is not None
                self.cfg(p["badge"], text="●  On screen" if live else "Nothing shown",
                         bg=ACCENT if live else BTN, fg=ON_ACCENT if live else MUTED)
                if active != p["active"]:
                    self.mark_button(p["actions"].get(p["active"]), False)
                    self.mark_button(p["actions"].get(active), True)
                    p["active"] = active
        except Exception as e:
            print("tick error:", e)
        finally:
            self.root.after(delay, self.tick)

    def pump_preview(self):
        """Runs about 50 times a second. Cheap: shows pictures that are ready and moves the pointer."""
        try:
            res = self.preview.take_result()
            if res:
                self.apply_preview(res)
            self.update_pointer()
        except Exception as e:
            print("pump error:", e)
        finally:
            self.root.after(16, self.pump_preview)

    def update_pointer(self):
        px, py = self.root.winfo_pointerxy()
        if (px, py) == self._last_ptr and not self._ptr_dirty:
            return
        self._last_ptr, self._ptr_dirty = (px, py), False
        at = self.monitor_at(px, py)
        self.cfg(self.mouse_lbl, text=(f"Mouse: display {at.idx}  ({px - at.left}, {py - at.top})" if at
                                       else "Mouse: outside the displays"))
        for m in self.mons:
            p = self.panels.get(m.idx)
            if not p:
                continue
            cv = p["canvas"]
            if at is not None and at.idx == m.idx:
                x, y, size = (px - m.left) * p["pw"] / m.w, (py - m.top) * p["ph"] / m.h, 16
                flat = []
                for ux, uy in ((0, 0), (0, 1.0), (0.25, 0.78), (0.42, 1.18), (0.56, 1.12), (0.4, 0.74), (0.72, 0.74)):
                    flat += [x + ux * size, y + uy * size]
                r = size * 0.95
                cv.coords(p["cur_ring"], x - r, y - r, x + r, y + r)
                cv.coords(p["cur_poly"], *flat)
                if not p["cur_vis"]:
                    p["cur_vis"] = True
                    cv.itemconfigure(p["cur_ring"], state="normal")
                    cv.itemconfigure(p["cur_poly"], state="normal")
            elif p["cur_vis"]:
                p["cur_vis"] = False
                cv.itemconfigure(p["cur_ring"], state="hidden")
                cv.itemconfigure(p["cur_poly"], state="hidden")

    def apply_preview(self, res):
        for idx, img in res["panels"].items():
            p = self.panels.get(idx)
            if not p:
                continue
            if img is None:
                if p.get("mode") != "here":
                    p["mode"] = "here"
                    self.put_photo(p, Image.new("RGB", (p["pw"], p["ph"]), "black"))
                    p["canvas"].itemconfig(p["note"], text="Your control window\nis on this display")
            else:
                if img.size != (p["pw"], p["ph"]):
                    continue  # the layout changed while this picture was being made
                if p.get("mode") != "live":
                    p["mode"] = "live"
                    p["canvas"].itemconfig(p["note"], text="")
                self.put_photo(p, img)
        for tidx, img in res["mirrors"].items():
            w = self.windows.get(tidx)
            if w and w.mode == "mirror" and w.exists():
                w.set_image(img)

    # ---------- timer ----------
    def timer_text(self):
        return fmt(self.end_at - time.time() if self.running else self.remaining)

    def refresh_timer_background_label(self):
        label = getattr(self, "timer_bg_label", None)
        if label is None:
            return
        path = self.settings.get("timer_bg_media")
        name = os.path.basename(path) if path and os.path.isfile(path) else "No background selected"
        try:
            label.configure(text=name)
        except tk.TclError:
            pass

    def browse_timer_background(self):
        current = self.settings.get("timer_bg_media")
        path = filedialog.askopenfilename(
            parent=self.root, title="Choose timer background",
            initialdir=os.path.dirname(current) if current and os.path.isfile(current) else None,
            filetypes=[
                ("Images and video backgrounds",
                 "*.jpg *.jpeg *.png *.bmp *.gif *.webp *.apng *.mp4 *.m4v *.mov *.wmv *.avi *.mpg *.mpeg *.mkv *.webm"),
                ("Still images", "*.jpg *.jpeg *.png *.bmp"),
                ("Animated images", "*.gif *.webp *.apng"),
                ("Videos", "*.mp4 *.m4v *.mov *.wmv *.avi *.mpg *.mpeg *.mkv *.webm"),
                ("All files", "*.*"),
            ])
        if path:
            self.settings.set("timer_bg_media", os.path.abspath(path))
            self.settings.save()
            self._timer_bg_path_last = None
            self.refresh_timer_background_label()
            self.draw_timer(self.digits)

    def clear_timer_background(self):
        self.settings.set("timer_bg_media", "")
        self.settings.save()
        self._timer_bg_path_last = None
        self.refresh_timer_background_label()
        self.draw_timer(self.digits)

    def draw_timer(self, face):
        left = self.end_at - time.time() if self.running else self.remaining
        color = TIMER_COLORS.get(self.settings.get("timer_color"), "#ffffff") or ACCENT_TXT
        if color == ACCENT_TXT and BG == THEMES["light"]["BG"]:
            color = "#8fb0ff"          # the light theme's accent text is too dark on black
        effect = self.settings.get("timer_overtime")
        text = self.timer_text()
        if self.done and effect == "Count up with + sign":
            text = "+" + fmt(max(0, int(-left)))

        path = self.settings.get("timer_bg_media")
        if path and not os.path.isfile(path):
            path = ""
        if path != self._timer_bg_path_last:
            # Force TimerFace to repaint its base when a background is changed or cleared.
            self._timer_bg_path_last = path
            face.key = None

        face.show(self.settings.get("timer_style"), text, left, self.total, color, self.done, time.time(), effect)

        # Each canvas gets its own decoder/request size. The dashboard preview
        # and external displays often have different resolutions, so they must
        # never overwrite one another's frame-size requests.
        owner_key = id(face)
        owner = self._timer_bg_owners.get(owner_key)
        if owner is None:
            owner = type("TimerBackgroundOwner", (), {})()
            self._timer_bg_owners[owner_key] = owner

        if path:
            cfg = {"bg_media": path, "brightness": 100, "contrast": 100, "saturation": 100,
                   "softness": 0, "effect_opacity": 100, "motion_speed": 100}
            w, h = max(1, face.winfo_width()), max(1, face.winfo_height())
            attr = f"_timer_bg_photo_{owner_key}"
            if draw_moving_background(owner, face, cfg, w, h, "#000000", attr):
                # Keep the animated image below the timer graphics.
                face.tag_lower("movingbg")
        else:
            face.delete("movingbg")
            source = getattr(owner, "_moving_bg", None)
            if source is not None:
                source.stop()
                owner._moving_bg = None

    def timer_loop(self):
        if self.running:
            self.remaining = self.end_at - time.time()
            if self.remaining <= 0 and not self.done:
                self.done = True
                self.beep()
        self.draw_timer(self.digits)
        for w in list(self.windows.values()):
            if w.mode == "timer" and w.exists():
                w.update()
        self.root.after(50, self.timer_loop)

    def toggle(self):
        if self.running:
            self.remaining = self.end_at - time.time()
            self.running = False
            self.play_btn.config(text="Resume")
            return
        if self.total <= 0:
            return
        self.done, self.running = False, True
        self.end_at = time.time() + self.remaining
        self.play_btn.config(text="Pause")

    def set_time(self, sec, write=True):
        self.running = self.done = False
        self.total = self.remaining = sec
        self.play_btn.config(text="Start")
        if write:
            self.hv.set(str(sec // 3600))
            self.mv.set(str(sec % 3600 // 60))
            self.sv.set(str(sec % 60))

    def reset(self):
        self.set_time(self.total, write=False)

    def apply_inputs(self):
        try:
            h = min(99, max(0, int(self.hv.get() or 0)))
            m = min(59, max(0, int(self.mv.get() or 0)))
            s = min(59, max(0, int(self.sv.get() or 0)))
        except ValueError:
            return
        self.set_time(h * 3600 + m * 60 + s, write=False)

    def hotkey(self, fn):
        if isinstance(self.root.focus_get(), (tk.Spinbox, tk.Entry)):
            return
        fn()

    # ---------- timer sound ----------
    def sound_file(self):
        custom = self.settings.get("timer_sound_file")
        if custom and os.path.isfile(custom):
            return Path(custom)
        return DEFAULT_SOUND

    def sound_toggled(self):
        self.settings.set("timer_sound", bool(self.sound.get()))
        self.settings.save()
        self.stop_sound()

    def beep(self, force=False):
        if not force and not self.sound.get():
            return
        try:
            audio_file = self.sound_file()
            if not audio_file.exists():
                if audio_file == DEFAULT_SOUND:  # no sound file shipped: use a plain Windows beep
                    try:
                        import winsound
                        for _ in range(3):
                            winsound.Beep(1000, 300)
                            time.sleep(0.1)
                    except Exception as e:
                        print("Could not beep:", e)
                    return
                messagebox.showwarning("Sound file missing", f"The timer sound file was not found:\n{audio_file}")
                return
            mci("close dc_alarm")
            if mci(f'open "{audio_file}" type mpegvideo alias dc_alarm')[0] == 0:
                mci(f"setaudio dc_alarm volume to {int(self.settings.get('timer_volume')) * 10}")
                mci("play dc_alarm")
        except Exception as e:
            print("Could not play timer sound:", e)

    def stop_sound(self):
        if not self.sound.get():
            self.stop_alarm()

    def stop_alarm(self):
        try:
            mci("stop dc_alarm")
            mci("close dc_alarm")
        except Exception:
            pass

    # ---------- MIDI control ----------
    def _midi_action(self, action):
        """Run MIDI-triggered actions on Tk's main thread."""
        def run():
            try:
                if action == "lyrics_next": self.lyrics_step(1)
                elif action == "lyrics_previous": self.lyrics_step(-1)
                elif action == "timer_toggle": self.toggle()
                elif action == "timer_reset": self.reset()
            except Exception as exc:
                print("MIDI action:", exc)
        try:
            self.root.after(0, run)
        except Exception:
            pass

    def open_midi_control(self):
        if not hasattr(self, "midi"):
            return
        win = tk.Toplevel(self.root)
        win.title("MIDI Control – Tanghal Deck")
        win.configure(bg=CARD)
        win.transient(self.root)
        win.geometry("560x470")
        win.minsize(500, 420)
        pad = tk.Frame(win, bg=CARD)
        pad.pack(fill="both", expand=True, padx=18, pady=16)
        tk.Label(pad, text="MIDI CONTROL", bg=CARD, fg=FG, font=(UI_FONT, 15, "bold")).pack(anchor="w")
        tk.Label(pad, text="Connect a MIDI keyboard or pad controller and assign its buttons to Tanghal Deck actions.",
                 bg=CARD, fg=MUTED, wraplength=510, justify="left").pack(anchor="w", pady=(4, 14))
        device = tk.StringVar()
        status = tk.StringVar(value="Disconnected")
        devices = midi_control.MIDIController.available_ports()
        row = tk.Frame(pad, bg=CARD); row.pack(fill="x", pady=4)
        combo = ttk.Combobox(row, textvariable=device, values=devices, state="readonly", width=20)
        if devices: combo.current(0)
        def refresh():
            values = midi_control.MIDIController.available_ports()
            combo["values"] = values
            if values: combo.current(0)
            else: device.set("")
            status.set(f"Found {len(values)} MIDI input device(s)." if values else "No MIDI input devices found.")
        def connect():
            if not device.get():
                status.set("Select a MIDI input device first."); return
            ok, message = self.midi.connect(device.get())
            status.set(message)
            connect_btn.config(text="Disconnect" if ok else "Connect")
        def toggle_connection():
            if self.midi.port:
                self.midi.disconnect(); status.set("Disconnected"); connect_btn.config(text="Connect")
            else: connect()
        connect_btn = self.btn(row, "Connect", toggle_connection, primary=True, small=True, width=11)
        connect_btn.pack(side="right")                 # buttons are placed first so they are never squeezed
        self.btn(row, "Refresh", refresh, small=True).pack(side="right", padx=6)
        combo.pack(side="left", fill="x", expand=True)
        tk.Label(pad, textvariable=status, bg=CARD, fg=MUTED, wraplength=510, justify="left").pack(anchor="w", pady=(6, 12))
        tk.Label(pad, text="ACTION MAPPING", bg=CARD, fg=FG, font=(UI_FONT, 11, "bold")).pack(anchor="w", pady=(4, 6))
        actions = {"Next lyrics slide": "lyrics_next", "Previous lyrics slide": "lyrics_previous",
                   "Start / pause timer": "timer_toggle", "Reset timer": "timer_reset"}
        action_var = tk.StringVar(value="lyrics_next")
        action_box = ttk.Combobox(pad, state="readonly", values=list(actions.values()))
        action_box.pack(fill="x", pady=3)
        # Human-readable action labels in the selector.
        action_box["values"] = list(actions.keys())
        action_box.set("Next lyrics slide")
        learned = tk.StringVar(value="No MIDI button learned yet")
        tk.Label(pad, textvariable=learned, bg=CARD, fg=MUTED).pack(anchor="w", pady=6)
        learn_state = {"active": False}
        def learn_callback(key):
            if learn_state["active"]:
                chosen = actions.get(action_box.get(), "lyrics_next")
                self.midi.assign(key, chosen)
                learn_state["active"] = False
                self.midi.learner = None
                self.root.after(0, lambda: learned.set(f"Saved {key} → {action_box.get()}"))
        def learn():
            if not self.midi.port:
                status.set("Connect a MIDI device before learning a button."); return
            learn_state["active"] = True
            self.midi.learner = learn_callback
            learned.set("Waiting… press the MIDI button or key you want to assign.")
        self.btn(pad, "Learn MIDI button", learn, primary=True).pack(anchor="w", pady=5)
        mapping_frame = tk.Frame(pad, bg=CARD); mapping_frame.pack(fill="both", expand=True, pady=(8, 4))
        tk.Label(mapping_frame, text="Saved mappings", bg=CARD, fg=FG, font=(UI_FONT, 10, "bold")).pack(anchor="w")
        mapping_text = tk.Text(mapping_frame, height=5, bg=INPUT, fg=FG, relief="flat", wrap="word")
        mapping_text.pack(fill="both", expand=True, pady=4)
        def update_mappings():
            mapping_text.delete("1.0", "end")
            names = {v:k for k,v in actions.items()}
            for key, value in sorted(self.midi.mappings.items()):
                mapping_text.insert("end", f"{key}  →  {names.get(value, value)}\n")
        update_mappings()
        self.btn(pad, "Refresh mappings", update_mappings, small=True).pack(anchor="e")
        def close():
            self.midi.learner = None
            win.destroy()
        win.protocol("WM_DELETE_WINDOW", close)
        win.update_idletasks()      # big enough for everything at any Windows scaling, within the screen
        width = min(max(560, win.winfo_reqwidth()), win.winfo_screenwidth() - 40)
        height = min(max(470, win.winfo_reqheight()), win.winfo_screenheight() - 100)
        win.geometry(f"{width}x{height}")

    # ---------- settings dialog ----------
    def open_settings(self):
        if self.dialog is not None:
            try:
                if self.dialog.winfo_exists():
                    self.dialog.lift()
                    self.dialog.focus_force()
                    return
            except tk.TclError:
                pass
        s = self.settings
        dlg = self.dialog = tk.Toplevel(self.root)
        dlg.title("Settings – Tanghal Deck")
        dlg.configure(bg=BG)
        dlg.transient(self.root)
        sw, sh = dlg.winfo_screenwidth(), dlg.winfo_screenheight()
        dlg.geometry(f"640x{min(760, sh - 120)}+{max(0, (sw - 640) // 2)}+40")
        dlg.minsize(min(360, sw), min(380, sh - 80))

        bottom = tk.Frame(dlg, bg=BG)
        bottom.pack(side="bottom", fill="x", padx=12, pady=10)
        def rewrap(width, parent=None):
            for w in (parent or page.inner).winfo_children():
                if w.winfo_class() in ("Label", "Checkbutton") and int(str(w.cget("wraplength"))) > 0:
                    w.config(wraplength=max(200, min(540, width - 80)))
                rewrap(width, w)

        page = ScrollFrame(dlg, on_width=lambda width: dlg.after_idle(rewrap, width))
        page.pack(fill="both", expand=True)
        self.wheel_targets[str(dlg)] = page.scroll
        c = page.inner

        v = dict(
            presentation_folder=tk.StringVar(value=s.get("presentation_folder")),
            media_folder=tk.StringVar(value=s.get("media_folder")),
            remember=tk.BooleanVar(value=s.get("remember_last_folder")),
            autoplay=tk.BooleanVar(value=s.get("media_autoplay")),
            media_loop=tk.BooleanVar(value=s.get("media_loop")),
            ppt_loop=tk.BooleanVar(value=s.get("ppt_loop")),
            timer_sound=tk.BooleanVar(value=s.get("timer_sound")),
            timer_file=tk.StringVar(value=s.get("timer_sound_file")),
            timer_vol=tk.IntVar(value=s.get("timer_volume")),
            media_vol=tk.IntVar(value=s.get("media_volume")),
            muted=tk.BooleanVar(value=s.get("media_muted")),
            theme=tk.StringVar(value=s.get("theme")),
            ui_font=tk.StringVar(value=s.get("ui_font")),
            digits_font=tk.StringVar(value=s.get("digits_font")),
            scale=tk.StringVar(value=dict(SCALE_CHOICES).get(s.get("text_scale"), "Normal (100%)")),
        )
        fmts = {k: tk.StringVar(value=s.get("formats")[k]) for k in DEFAULT_FORMATS}

        def section(title):
            f = tk.Frame(c, bg=CARD)
            f.pack(fill="x", padx=12, pady=(12, 0))
            tk.Label(f, text=title, bg=CARD, fg=ACCENT_TXT, font=(UI_FONT, 12, "bold")).pack(anchor="w", padx=10, pady=(8, 4))
            return f

        def check(parent, text, var, hint=None):
            tk.Checkbutton(parent, text=text, variable=var, bg=CARD, fg=FG, selectcolor=INPUT,
                           activebackground=CARD, activeforeground=FG, anchor="w").pack(fill="x", padx=10)
            if hint:
                tk.Label(parent, text=hint, bg=CARD, fg=MUTED, font=(UI_FONT, 9), anchor="w", justify="left",
                         wraplength=540).pack(fill="x", padx=34, pady=(0, 4))

        def path_row(parent, label, var, browse):
            tk.Label(parent, text=label, bg=CARD, fg=MUTED, anchor="w").pack(fill="x", padx=10)
            row = tk.Frame(parent, bg=CARD)
            row.pack(fill="x", padx=10, pady=(0, 6))
            tk.Entry(row, textvariable=var, bg=INPUT, fg=FG, insertbackground=FG,
                     relief="flat", font=(UI_FONT, 10)).pack(side="left", fill="x", expand=True, ipady=4)
            self.btn(row, "Browse…", browse, small=True).pack(side="left", padx=(6, 0))
            return row

        def browse_dir(var):
            d = filedialog.askdirectory(parent=dlg, initialdir=var.get() or None)
            if d:
                var.set(os.path.abspath(d))

        def browse_sound():
            p = filedialog.askopenfilename(parent=dlg, title="Choose a timer sound",
                                           filetypes=[("Audio", s.pattern_list("audio")), ("All files", ("*.*",))])
            if p:
                v["timer_file"].set(os.path.abspath(p))

        f = section("Appearance")
        tk.Label(f, text="Theme", bg=CARD, fg=MUTED, anchor="w").pack(fill="x", padx=10)
        trow = tk.Frame(f, bg=CARD)
        trow.pack(fill="x", padx=10, pady=(0, 8))
        for i, (key, label) in enumerate(THEME_CHOICES):
            cell = tk.Frame(trow, bg=CARD)
            cell.grid(row=i // 3, column=i % 3, sticky="w", padx=(0, 18), pady=1)
            colors = THEMES.get(key)
            tk.Frame(cell, bg=colors["ACCENT"] if colors else CARD, width=10, height=10).pack(side="left")
            tk.Radiobutton(cell, text=label, value=key, variable=v["theme"], bg=CARD, fg=FG, selectcolor=INPUT,
                           activebackground=CARD, activeforeground=FG).pack(side="left")
        try:
            families = sorted({n for n in tkfont.families(self.root) if not n.startswith("@")}, key=str.lower)
        except Exception:
            families = [DEFAULT_UI_FONT, DEFAULT_DIGITS_FONT]
        tk.Label(f, text="Interface font", bg=CARD, fg=MUTED, anchor="w").pack(fill="x", padx=10)
        ui_combo = ttk.Combobox(f, textvariable=v["ui_font"], values=families, state="readonly", width=34)
        ui_combo.pack(anchor="w", padx=10, pady=(0, 8))
        tk.Label(f, text="Timer digits font (also used on the displays)", bg=CARD, fg=MUTED, anchor="w").pack(fill="x", padx=10)
        dg_combo = ttk.Combobox(f, textvariable=v["digits_font"], values=families, state="readonly", width=34)
        dg_combo.pack(anchor="w", padx=10, pady=(0, 8))
        tk.Label(f, text="Text size", bg=CARD, fg=MUTED, anchor="w").pack(fill="x", padx=10)
        ttk.Combobox(f, textvariable=v["scale"], values=[label for _, label in SCALE_CHOICES],
                     state="readonly", width=34).pack(anchor="w", padx=10, pady=(0, 8))
        prev = tk.Frame(f, bg=INPUT, highlightthickness=1, highlightbackground=BORDER)
        prev.pack(fill="x", padx=10, pady=(0, 6))
        prev_text = tk.Label(prev, text="The quick brown fox jumps over the lazy dog 0123456789", bg=INPUT, fg=FG,
                             anchor="w", wraplength=520, justify="left")
        prev_text.pack(fill="x", padx=10, pady=(8, 0))
        prev_digits = tk.Label(prev, text="5:00", bg=INPUT, fg=FG, anchor="w")
        prev_digits.pack(fill="x", padx=10, pady=(0, 8))

        def update_preview(*_):
            try:
                prev_text.config(font=(v["ui_font"].get(), 13))
                prev_digits.config(font=(v["digits_font"].get(), 30))
            except tk.TclError:
                pass
        ui_combo.bind("<<ComboboxSelected>>", update_preview)
        dg_combo.bind("<<ComboboxSelected>>", update_preview)
        update_preview()
        tk.Label(f, text="Theme, fonts and text size apply after the app restarts. You will be asked when you save.",
                 bg=CARD, fg=MUTED, font=(UI_FONT, 9), anchor="w", justify="left", wraplength=540).pack(fill="x", padx=10, pady=(0, 10))

        f = section("Files & folders")
        path_row(f, "Default folder for presentations", v["presentation_folder"], lambda: browse_dir(v["presentation_folder"]))
        path_row(f, "Default folder for video, audio and images", v["media_folder"], lambda: browse_dir(v["media_folder"]))
        check(f, "Reopen the last folder I used", v["remember"],
              "When on, the file picker opens where you last picked a file. The default folders above are used "
              "when there is no last folder.")
        tk.Frame(f, bg=CARD, height=6).pack()

        f = section("Supported formats")
        tk.Label(f, text="Separate extensions with commas. These control what the file pickers show and accept.",
                 bg=CARD, fg=MUTED, font=(UI_FONT, 9), anchor="w", wraplength=540, justify="left").pack(fill="x", padx=10)
        for kind in DEFAULT_FORMATS:
            row = tk.Frame(f, bg=CARD)
            row.pack(fill="x", padx=10, pady=3)
            tk.Label(row, text=FORMAT_LABELS[kind], width=13, anchor="w", bg=CARD, fg=FG).pack(side="left")
            tk.Entry(row, textvariable=fmts[kind], bg=INPUT, fg=FG, insertbackground=FG,
                     relief="flat", font=(UI_FONT, 10)).pack(side="left", fill="x", expand=True, ipady=4)
            self.btn(row, "Default", lambda k=kind: fmts[k].set(DEFAULT_FORMATS[k]), small=True).pack(side="left", padx=(6, 0))
        tk.Label(f, text="Video and audio play through Windows' built-in player, so formats Windows can't decode "
                         "(for example .mkv or .flac without a codec) won't play even if listed.",
                 bg=CARD, fg=MUTED, font=(UI_FONT, 9), anchor="w", wraplength=540, justify="left").pack(fill="x", padx=10, pady=(4, 10))

        f = section("Playback")
        check(f, "Start video and audio automatically when opened", v["autoplay"],
              "When off, the file opens ready and you press Play in the Media section.")
        check(f, "Loop video and audio", v["media_loop"])
        check(f, "Loop PowerPoint presentations (go back to slide 1 after the last slide)", v["ppt_loop"],
              "Applies to the next presentation you open; the Next button also wraps around right away.")
        tk.Frame(f, bg=CARD, height=6).pack()

        f = section("Audio")
        check(f, "Play a sound when the timer ends", v["timer_sound"])
        row = path_row(f, "Timer sound file (leave empty to use the built-in sound)", v["timer_file"], browse_sound)
        self.btn(row, "Test", lambda: (self.settings.set("timer_volume", int(v["timer_vol"].get())),
                                       self.settings.set("timer_sound_file", v["timer_file"].get().strip()),
                                       self.beep(force=True)), small=True).pack(side="left", padx=(6, 0))
        self.btn(row, "Stop", self.stop_alarm, small=True).pack(side="left", padx=(6, 0))
        for label, key in (("Timer sound volume", "timer_vol"), ("Media volume", "media_vol")):
            row = tk.Frame(f, bg=CARD)
            row.pack(fill="x", padx=10, pady=2)
            tk.Label(row, text=label, width=18, anchor="w", bg=CARD, fg=FG).pack(side="left")
            tk.Scale(row, from_=0, to=100, orient="horizontal", variable=v[key], showvalue=True, bg=CARD, fg=FG,
                     troughcolor=INPUT, highlightthickness=0, activebackground=ACCENT
                     ).pack(side="left", fill="x", expand=True)
        check(f, "Start media muted", v["muted"])
        tk.Frame(f, bg=CARD, height=6).pack()
        tk.Frame(c, bg=BG, height=12).pack()

        def save():
            new_formats = {}
            for kind, var in fmts.items():
                exts = parse_exts(var.get())
                if not exts:
                    messagebox.showwarning("Supported formats",
                                           f"Enter at least one extension for {FORMAT_LABELS[kind]}.", parent=dlg)
                    return
                new_formats[kind] = ", ".join(exts)
            for label, key in (("presentations", "presentation_folder"), ("media", "media_folder")):
                p = v[key].get().strip()
                if p and not os.path.isdir(p):
                    if not messagebox.askyesno("Folder not found",
                                               f"The default folder for {label} does not exist:\n{p}\n\nSave anyway?",
                                               parent=dlg):
                        return
            sound_path = v["timer_file"].get().strip()
            if sound_path and not os.path.isfile(sound_path):
                if not messagebox.askyesno("Sound file not found",
                                           f"The timer sound file does not exist:\n{sound_path}\n\n"
                                           "The built-in sound will be used instead. Save anyway?", parent=dlg):
                    return
            s.set("formats", new_formats)
            s.set("presentation_folder", v["presentation_folder"].get().strip())
            s.set("media_folder", v["media_folder"].get().strip())
            s.set("remember_last_folder", bool(v["remember"].get()))
            s.set("media_autoplay", bool(v["autoplay"].get()))
            s.set("media_loop", bool(v["media_loop"].get()))
            s.set("ppt_loop", bool(v["ppt_loop"].get()))
            s.set("timer_sound", bool(v["timer_sound"].get()))
            s.set("timer_sound_file", sound_path)
            s.set("timer_volume", int(v["timer_vol"].get()))
            s.set("media_volume", int(v["media_vol"].get()))
            s.set("media_muted", bool(v["muted"].get()))
            before = (s.get("theme"), s.get("ui_font"), s.get("digits_font"), s.get("text_scale"))
            scale_value = next((n for n, label in SCALE_CHOICES if label == v["scale"].get()), 100)
            s.set("theme", v["theme"].get())
            s.set("ui_font", v["ui_font"].get() or DEFAULT_UI_FONT)
            s.set("digits_font", v["digits_font"].get() or DEFAULT_DIGITS_FONT)
            s.set("text_scale", scale_value)
            appearance_changed = before != (s.get("theme"), s.get("ui_font"), s.get("digits_font"), s.get("text_scale"))
            err = s.save()
            self.apply_settings()
            if err:
                messagebox.showwarning("Settings", f"Applied for this session, but could not be saved:\n{err}", parent=dlg)
            self.close_settings()
            if appearance_changed and not err:
                if messagebox.askyesno("Restart to apply",
                                       "The new look will be used the next time the app starts.\n\n"
                                       "Restart Tanghal Deck now? Anything shown on the displays will close.",
                                       parent=self.root):
                    self.restart_app()

        def reset_all():
            if messagebox.askyesno("Reset settings", "Restore every setting to its default value?", parent=dlg):
                s.reset()
                s.save()
                self.apply_settings()
                self.close_settings()
                self.open_settings()

        self.btn(bottom, "Save", save, primary=True).pack(side="right", padx=(6, 0))
        self.btn(bottom, "Cancel", self.close_settings).pack(side="right")
        self.btn(bottom, "Reset to defaults", reset_all).pack(side="left")
        dlg.protocol("WM_DELETE_WINDOW", self.close_settings)
        dlg.bind("<Escape>", lambda e: self.close_settings())

    def close_settings(self):
        self.stop_alarm()
        if self.dialog is not None:
            self.wheel_targets.pop(str(self.dialog), None)
            try:
                self.dialog.destroy()
            except tk.TclError:
                pass
        self.dialog = None

    def apply_settings(self):
        s = self.settings
        self.sound.set(s.get("timer_sound"))
        for key, box in getattr(self, "timer_pickers", []):
            box.set(s.get(key))
        self.media_loop_var.set(s.get("media_loop"))
        self.media_mute_var.set(s.get("media_muted"))
        self.media_vol_var.set(s.get("media_volume"))
        try:
            self.media_vol_bar.value = self.media_vol_var.get() / 100.0
            self.media_vol_bar.redraw()
            self.media_vol_lbl.config(text=f"{self.media_vol_var.get()}%")
        except Exception:
            pass
        self.media_volume_live()
        if self.ppt_ctl is not None:
            self.ppt_ctl.loop = s.get("ppt_loop")
            self.apply_ppt_state(self.ppt_last_idx, False, force=True)

    def restart_app(self):
        try:
            cmd = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, str(Path(__file__).resolve())]
            subprocess.Popen(cmd, cwd=str(APP_DIR), close_fds=True,
                             creationflags=0x00000008 | 0x00000200)  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        except Exception as e:
            messagebox.showwarning("Restart", f"Could not restart automatically:\n{e}\n\nPlease close and open the app again.")
            return
        self.quit()

    def open_remote_control(self):
        colors = dict(bg=BG, card=CARD, fg=FG, muted=MUTED, input=INPUT, accent=ACCENT,
                      on_accent=ON_ACCENT, bad=BAD, font=UI_FONT)
        remote_client.open_window(self, DATA_DIR, colors)

    def open_remote_access(self):
        remote = self.remote
        d = tk.Toplevel(self.root)
        d.title("Remote access")
        d.configure(bg=CARD)
        d.transient(self.root)
        d.grab_set()

        def copy(text):
            self.root.clipboard_clear()
            self.root.clipboard_append(text)

        def draw():
            for child in d.winfo_children():
                child.destroy()

            def label(text, color=FG, bold=False):
                tk.Label(d, text=text, bg=CARD, fg=color, justify="left", wraplength=430,
                         font=(UI_FONT, 10, "bold" if bold else "normal")).pack(anchor="w", padx=16, pady=3)

            label("Let a phone, a web browser or Tanghal Deck on another PC control this one, using Tailscale.")
            on = remote.server is not None
            label("Remote access is ON" if on else "Remote access is OFF", bold=True)
            if remote.error:
                label(remote.error, "#ff7b7b")
            if on:
                ip = remote_access.tailscale_ip()
                if ip:
                    address = f"http://{ip}:{remote_access.PORT}"
                    for name, value in (("Address", address), ("Access key", remote.config["key"])):
                        row = tk.Frame(d, bg=CARD)
                        row.pack(fill="x", padx=16, pady=3)
                        tk.Label(row, text=f"{name}:  {value}", bg=CARD, fg=FG,
                                 font=(UI_FONT, 11)).pack(side="left")
                        self.btn(row, "Copy", lambda v=value: copy(v), small=True).pack(side="right")
                    label("Keep the key private. This PC must stay on, awake and running Tanghal Deck.", MUTED)
                else:
                    label("Tailscale is not connected. Install it, sign in, then click Check again.", "#ff7b7b")
            row = tk.Frame(d, bg=CARD)
            row.pack(fill="x", padx=12, pady=12)
            self.btn(row, "Turn off" if on else "Turn on",
                     lambda: (remote.set_enabled(not on), draw()), primary=True).pack(side="left", padx=4)
            self.btn(row, "Check again", draw).pack(side="left", padx=4)
            self.btn(row, "New key", lambda: (remote.new_key(), draw())).pack(side="left", padx=4)
            self.btn(row, "Close", d.destroy).pack(side="left", padx=4)
        draw()

    def quit(self):
        ndi_output.stop_all(self)
        self.save_dashboard()                        # remembers the sizes you dragged
        self.remote.stop()
        if hasattr(self, "midi"): self.midi.stop()
        self.preview.stop()
        self.stop_alarm()
        for owner in self._timer_bg_owners.values():
            timer_bg = getattr(owner, "_moving_bg", None)
            if timer_bg is not None:
                timer_bg.stop()
        self.close_all()
        ctl = self.stop_ppt()
        if ctl is not None:
            ctl.join(4)
        self.root.destroy()


def share_test_screens(app, proc, shown):
    """Once a second, tell the camera window where the test screens are."""
    if proc.poll() is not None:
        return
    try:
        screens = []
        for m in app.mons:
            if not m.virtual:
                continue
            entry = dict(name=app.display_name(m), w=m.w, h=m.h, hwnd=m.hwnd if m.live else 0, image="")
            src = app.ppt_cur_src
            if app.ppt_ctl is not None and app.ppt_mon is not None and app.ppt_mon.idx == m.idx and src is not None:
                path = DATA_DIR / f"test_slide_{m.idx}.png"      # the hidden slide show is only a picture
                if shown.get(m.idx) is not src:
                    src.save(path)
                    shown[m.idx] = src
                entry["image"] = str(path)
            screens.append(entry)
        temp = DATA_DIR / "test_screens.tmp"
        temp.write_text(json.dumps(screens), encoding="utf-8")
        os.replace(temp, DATA_DIR / "test_screens.json")
    except Exception as e:
        print("test screen share:", e)          # try again next time
    app.root.after(1000, share_test_screens, app, proc, shown)


def open_camera(app):
    """The camera window runs as its own program, so neither window can freeze the other."""
    program = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, os.path.abspath(__file__)]
    proc = subprocess.Popen(program + ["--camera", str(DATA_DIR)])
    share_test_screens(app, proc, {})


if __name__ == "__main__":
    if sys.argv[1:2] == ["--camera"]:
        import camera_qt
        name = Settings(SETTINGS_FILE).get("theme")
        colors = THEMES.get(system_theme() if name == "system" else name, THEMES["dark"])
        camera_qt.main(sys.argv[2], grab_hidden_window, colors)
    try:
        App().root.mainloop()
    except BaseException:
        import traceback
        text = traceback.format_exc()
        print(text)
        try:
            (DATA_DIR / "error_log.txt").write_text(text, encoding="utf-8")
        except Exception:
            pass
        raise SystemExit(1)
