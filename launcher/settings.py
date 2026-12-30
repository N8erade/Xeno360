"""The settings the launcher shows, and how they map to the ReXGlue runtime.

Each option writes one or more runtime settings into the game's settings.toml.
Anything else in that file, such as values saved from the in-game F4 menu, is kept.
"""
from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import pcinput


@dataclass(frozen=True)
class Option:
    id: str
    page: str
    label: str
    help: str
    keys: tuple[str, ...]          # runtime settings this option controls
    kind: str = "choice"           # choice, toggle, slider
    choices: tuple = ()            # (label, value or tuple of values, one per key)
    default: Any = None
    span: tuple = (0, 1, 0.05)     # slider minimum, maximum, step
    percent: bool = False
    needs: str = ""                # what the game has to support: "aim", "pacing", "no pacing", "wide", "weapon" or "pc",
                                   # several with a + between them
    unit: str = "×"                # after the number of a slider

    def fits(self, supports: set[str]) -> bool:
        return all(word in supports for word in self.needs.split("+")) if self.needs else True

    def values(self, value) -> tuple:
        return value if isinstance(value, tuple) else (value,) * len(self.keys)


SCALE = ("gpu.resolution_scale_x", "gpu.resolution_scale_y")
RATES = (30.0, 60.0, 72.0, 75.0, 90.0, 120.0, 144.0, 165.0, 240.0)

OPTIONS: tuple[Option, ...] = (
    # Display
    Option("scale", "Display", "Render resolution",
           "Multiplies the resolution the game draws at. The sizes are for a game that draws at 720p. "
           "With Vulkan, some graphics drivers cannot go above 2×.",
           SCALE, choices=(
               ("Original (1280 × 720)", 1), ("2× (2560 × 1440)", 2), ("3× (3840 × 2160, 4K)", 3),
               ("4× (5120 × 2880)", 4), ("6× (7680 × 4320, 8K)", 6)), default=1),
    Option("window", "Display", "Window",
           "Borderless is the safest choice when you switch between windows.",
           ("ui.fullscreen", "ui.fullscreen_exclusive"), choices=(
               ("Borderless fullscreen", (True, False)), ("Exclusive fullscreen", (True, True)),
               ("Windowed", (False, False))), default=(True, False)),
    Option("window_size", "Display", "Window size", "Used in windowed mode.",
           ("ui.window_width", "ui.window_height"), choices=(
               ("1280 × 720", (1280, 720)), ("1600 × 900", (1600, 900)), ("1920 × 1080", (1920, 1080)),
               ("2560 × 1440", (2560, 1440)), ("3840 × 2160", (3840, 2160))), default=(1280, 720)),
    Option("monitor", "Display", "Monitor", "Which screen the game opens on.",
           ("ui.monitor",), choices=tuple((f"Monitor {i + 1}", i) for i in range(4)), default=0),
    Option("wide", "Display", "Picture shape",
           "On an ultrawide screen the game really shows more at the sides. Menus and the screen elements "
           "keep their proportions. Films and full-screen images are stretched.",
           ("launcher.picture_shape",), choices=(
               ("Automatic: the shape of my screen", "auto"), ("16:9, as on the console", "16:9"),
               ("21:9 (3440 × 1440)", "3440:1440"), ("21:9 (2560 × 1080)", "2560:1080"), ("24:10 (3840 × 1600)", "3840:1600"),
               ("32:9 (5120 × 1440)", "32:9")), default="auto", needs="wide"),
    Option("video_mode", "Display", "TV mode the game sees",
           "Some games draw more detail or a wider picture when they detect a 1080p TV. Others ignore this or misplace menus.",
           ("ui.video_mode_width", "ui.video_mode_height"), choices=(
               ("720p TV (default)", (1280, 720)), ("1080p TV", (1920, 1080)),
               ("Ultrawide 21:9 (experimental)", (1720, 720))), default=(1280, 720), needs="no wide"),
    Option("letterbox", "Display", "Keep aspect ratio", "Adds black bars instead of stretching the picture.",
           ("gpu.xenos.present_letterbox",), kind="toggle", default=True),

    # Frame rate
    Option("pacing", "Frame rate", "Smooth frame pacing",
           "Shows every frame for the same time. If your PC cannot hold the full rate, the game settles on the next "
           "lower one it can hold, and tries again later.",
           ("launcher.pacing",), kind="toggle", default=True, needs="pacing"),
    Option("adaptive", "Frame rate", "My monitor has G-Sync or FreeSync",
           "Turn this on only if it is active in your graphics driver. Any frame rate looks smooth then, so the game can "
           "choose from many more. Otherwise it uses even fractions of your refresh rate, such as 165, 82 and 55.",
           ("launcher.adaptive_sync",), kind="toggle", default=False, needs="pacing"),
    Option("paced_cap", "Frame rate", "Frame rate cap",
           "The most frames shown per second. Without G-Sync or FreeSync, the nearest even fraction below it is used.",
           ("launcher.frame_cap",), choices=(
               ("No cap", 0.0), *((f"{int(r)} fps", r) for r in RATES)), default=0.0, needs="pacing"),
    Option("tick", "Frame rate", "Game refresh rate",
           "The TV refresh rate the game times itself against. Raising it unlocks games that sync to the TV. "
           "A 30 fps game usually shows half this number. Games that tie speed to frames will run too fast: "
           "go back to Original if that happens. Not used while Smooth frame pacing is on.",
           ("gpu.vblank_rate",), choices=(
               ("Original (60 Hz)", 0.0), *((f"{int(r)} Hz", r) for r in RATES if r > 60)), default=0.0),
    Option("cap", "Frame rate", "Frame rate cap", "The most frames shown per second. It cannot raise the frame rate.",
           ("gpu.frame_limit",), choices=(
               ("No cap", 0.0), *((f"{int(r)} fps", r) for r in RATES)), default=0.0, needs="no pacing"),
    Option("vsync", "Frame rate", "V-sync",
           "Prevents tearing. Leave it on for smooth frame pacing, also with G-Sync. Turning it off can change game speed.",
           ("gpu.vsync",), kind="toggle", default=True),

    # Detail
    Option("aniso", "Detail", "Texture filtering", "Keeps ground and wall textures sharp at a distance.",
           ("gpu.anisotropic_override",), choices=(
               ("Game's own", -1), ("Off", 0), ("2×", 2), ("4×", 3), ("8×", 4), ("16×", 5)), default=3),
    Option("aa", "Detail", "Anti-aliasing", "Smooths jagged edges on the final image.",
           ("gpu.xenos.swap_post_effect",), choices=(
               ("Off", "none"), ("FXAA", "fxaa"), ("FXAA, strong", "fxaa_extreme")), default="none"),
    Option("texmem", "Detail", "Texture memory",
           "How much video memory textures may use. Raise it with higher render resolutions.",
           ("gpu.xenos.texture_cache_memory_limit_soft", "gpu.xenos.texture_cache_memory_limit_hard",
            "gpu.xenos.texture_cache_memory_limit_render_to_texture"), choices=(
               ("Low (512 MB)", (256, 512, 24)), ("Normal (768 MB)", (384, 768, 24)),
               ("High (2 GB)", (1024, 2048, 64)), ("Very high (4 GB)", (2048, 4096, 128))),
           default=(384, 768, 24)),
    Option("accuracy", "Detail", "Shader accuracy",
           "Exact matches the console's rounding. Try it if you see flickering or cracks. It costs performance.",
           ("gpu.xenos.vertex_math", "gpu.xenos.texture_fetch"), choices=(
               ("Fast", "fast"), ("Exact", "exact")), default="fast"),
    Option("readback", "Detail", "Effects the game reads back",
           "Fixes missing or frozen effects such as auto exposure, mirrors or in-game photos. Full is the slowest.",
           ("gpu.xenos.readback_resolve",), choices=(
               ("Off", "none"), ("Fast", "fast"), ("Full", "full")), default="none"),
    Option("memexport", "Detail", "Wait for GPU results",
           "Some games need this for particles or crowds. Others only lose speed.",
           ("gpu.xenos.readback_memexport",), kind="toggle", default=True),
    Option("async", "Detail", "Compile shaders in the background",
           "Avoids stutter. Objects can appear a moment late the first time you see them.",
           ("gpu.xenos.async_shader_compilation",), kind="toggle", default=True),
    Option("driver", "Detail", "Graphics API", "Automatic uses Direct3D 12.",
           ("gpu.driver",), choices=(
               ("Automatic", "any"), ("Direct3D 12", "d3d12"), ("Vulkan", "vulkan")), default="any"),

    Option("memory", "Detail", "Game memory limit",
           "The console limit is the most accurate. Remove it if a game closes by itself during startup.",
           ("runtime.title_memory_mb",), choices=(
               ("Console (480 MB)", 480), ("Dev kit (512 MB)", 512), ("No limit", 0)), default=480),

    # Sound
    Option("volume", "Sound", "Volume", "", ("apu.gain",), kind="slider", default=1.0,
           span=(0.0, 2.0, 0.05), percent=True),
    Option("mute_bg", "Sound", "Mute in the background", "",
           ("apu.mute_unfocused",), kind="toggle", default=False),
    Option("stereo", "Sound", "Force stereo", "Use this if voices are missing on your speakers.",
           ("apu.force_stereo",), kind="toggle", default=False),
    Option("language", "Sound", "Game language", "Only works for languages included on your disc.",
           ("kernel.user_language",), choices=(
               ("English", 1), ("Japanese", 2), ("German", 3), ("French", 4), ("Spanish", 5), ("Italian", 6),
               ("Korean", 7), ("Traditional Chinese", 8), ("Portuguese", 9), ("Polish", 11), ("Russian", 12)),
           default=1),

    # Controls
    Option("mnk", "Controls", "Play with keyboard and mouse",
           "Uses the keys below. A connected controller keeps working.", ("hid.mnk_mode",), kind="toggle", default=False, needs="no pc"),
    Option("pc_input", "Controls", "Play with keyboard and mouse",
           "The same as in the PC version: its own keys and mouse aiming, and a pointer in the menus. A connected controller "
           "keeps working, and you can change between them at any time.", ("launcher.pc_input",), kind="toggle", default=True, needs="pc"),
    Option("pc_sensitivity", "Controls", "Mouse sensitivity", "The same numbers as in the PC version, which starts with 5.",
           ("launcher.pc_sensitivity",), kind="slider", default=5.0, span=(0.5, 20.0, 0.5), needs="pc", unit=""),
    Option("pc_hints", "Controls", "Show keys in the game's messages", "Such as \"Press F\" instead of a controller button, while you use the keyboard.",
           ("launcher.pc_hints",), kind="toggle", default=True, needs="pc"),
    Option("mouse_mode", "Controls", "Mouse aiming",
           "Direct turns the view exactly as far as you move the mouse, like a PC game. Right stick imitates a controller. "
           "Use it if the mouse does nothing in a vehicle or on a mounted gun.",
           ("hid.mnk_mouse",), choices=(("Direct", False), ("Right stick", True)), default=True, needs="aim+no pc"),
    Option("mouse", "Controls", "Mouse sensitivity", "", ("hid.mnk_sensitivity",), kind="slider",
           default=1.0, span=(0.1, 5.0, 0.1), needs="no pc"),
    Option("mouse_invert", "Controls", "Invert mouse up and down", "", ("launcher.mouse_invert",), kind="toggle",
           default=False, needs="aim"),
    Option("menu_key", "Controls", "Menu in the game", "Press this key while you play to change these settings without leaving the game.",
           ("ui.bind.menu",), choices=tuple((f"F{n}", f"F{n}") for n in (1, 2, 5, 6, 8, 9, 10, 11)), default="F1"),
    Option("rumble", "Controls", "Controller vibration", "",
           ("hid.vibration",), kind="toggle", default=True),
    Option("pad_speaker", "Controls", "PS5 controller: sounds from its speaker",
           "An empty weapon, the steps of a reload, and a grenade in your hand. Windows can only reach the speaker with the "
           "controller on its USB cable.", ("launcher.pad_speaker",), kind="toggle", default=True, needs="weapon"),
    Option("pad_volume", "Controls", "PS5 controller: speaker volume", "", ("launcher.pad_volume",), kind="slider", default=0.8,
           span=(0.0, 1.0, 0.05), percent=True, needs="weapon"),
    Option("pad_triggers", "Controls", "PS5 controller: triggers push back",
           "Fire has a pressure point that goes away when the weapon is empty. Aim is slightly heavier. Works with Bluetooth too.",
           ("launcher.pad_triggers",), kind="toggle", default=True, needs="weapon"),
    Option("pad_light", "Controls", "PS5 controller: light shows your health",
           "Green, then yellow, then a red pulse. It also flashes with a grenade in your hand. Works with Bluetooth too.",
           ("launcher.pad_light",), kind="toggle", default=True, needs="weapon"),
    Option("deadzone", "Controls", "Stick dead zone", "Raise this if the camera drifts by itself.",
           ("hid.left_stick_deadzone", "hid.right_stick_deadzone"), kind="slider", default=0.0,
           span=(0.0, 0.5, 0.01), percent=True),
)
BY_ID = {o.id: o for o in OPTIONS}
PAGES = tuple(dict.fromkeys(o.page for o in OPTIONS))

# Runtime setting, what the button does in most shooters, the controller button, and the keys the launcher starts with.
KEYS: tuple[tuple[str, str, str, str], ...] = (
    ("keybind_lstick_up", "Move forward", "Left stick up", "W"),
    ("keybind_lstick_down", "Move back", "Left stick down", "S"),
    ("keybind_lstick_left", "Move left", "Left stick left", "A"),
    ("keybind_lstick_right", "Move right", "Left stick right", "D"),
    ("keybind_right_trigger", "Fire", "Right trigger", "LMB"),
    ("keybind_left_trigger", "Aim", "Left trigger", "RMB"),
    ("keybind_a", "Jump, choose in menus", "A", "Space,Return"),
    ("keybind_b", "Crouch, back in menus", "B", "C,LCtrl,Backspace"),
    ("keybind_x", "Reload, use", "X", "R,F"),
    ("keybind_y", "Switch weapon", "Y", "Q,1"),
    ("keybind_lstick_press", "Sprint", "Left stick press", "LShift"),
    ("keybind_rstick_press", "Melee", "Right stick press", "V,MMB"),
    ("keybind_right_shoulder", "Grenade", "Right shoulder", "G,Mouse5"),
    ("keybind_left_shoulder", "Special grenade", "Left shoulder", "T,Mouse4"),
    ("keybind_dpad_up", "Menu up, action slot", "D-pad up", "Up,3"),
    ("keybind_dpad_down", "Menu down, action slot", "D-pad down", "Down,4"),
    ("keybind_dpad_left", "Menu left, action slot", "D-pad left", "Left,5"),
    ("keybind_dpad_right", "Menu right, action slot", "D-pad right", "Right,6"),
    ("keybind_start", "Pause", "Start", "Escape"),
    ("keybind_back", "Objectives, scores", "Back", "Tab"),
    ("keybind_rstick_up", "Look up", "Right stick up", "I"),
    ("keybind_rstick_down", "Look down", "Right stick down", "K"),
    ("keybind_rstick_left", "Look left", "Right stick left", "J"),
    ("keybind_rstick_right", "Look right", "Right stick right", "L"),
)
KEY_DEFAULTS = {name: keys for name, _, _, keys in KEYS}
PC_KEYS = tuple(pcinput.key_settings())          # for games that understand the PC version's own commands
PC_DEFAULTS = {name: keys for name, _, _, keys in PC_KEYS}

PRESETS: dict[str, dict[str, Any]] = {
    "Low": {"scale": 1, "aniso": 0, "aa": "none", "texmem": (256, 512, 24), "accuracy": "fast"},
    "Original": {"scale": 1, "aniso": -1, "aa": "none", "texmem": (384, 768, 24), "accuracy": "fast"},
    "High": {"scale": 2, "aniso": 5, "aa": "fxaa", "texmem": (1024, 2048, 64), "accuracy": "fast"},
    "Ultra": {"scale": 3, "aniso": 5, "aa": "fxaa_extreme", "texmem": (2048, 4096, 128), "accuracy": "fast"},
}


def _flatten(table: dict, prefix="") -> dict[str, Any]:
    flat = {}
    for key, value in table.items():
        name = f"{prefix}{key}"
        flat.update(_flatten(value, name + ".") if isinstance(value, dict) else {name: value})
    return flat


def _toml(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    return repr(value)


class SettingsFile:
    """One game's settings.toml."""

    def __init__(self, path: Path, defaults: dict[str, Any] | None = None):
        self.path = Path(path)
        self.defaults = defaults or {}     # option id -> value this particular game needs
        self.flat: dict[str, Any] = {}
        self.reload()

    def reload(self):
        try:
            self.flat = _flatten(tomllib.loads(self.path.read_text("utf-8")))
        except FileNotFoundError:
            self.flat = {}
        except (tomllib.TOMLDecodeError, UnicodeDecodeError):
            self.path.replace(self.path.with_suffix(".broken.toml"))
            self.flat = {}

    def get(self, option_id: str):
        o = BY_ID[option_id]
        defaults = o.values(self.defaults.get(option_id, o.default))
        current = tuple(self.flat.get(k, d) for k, d in zip(o.keys, defaults))
        return current if isinstance(o.default, tuple) else current[0]

    def set(self, option_id: str, value, save=True):
        o = BY_ID[option_id]
        self.flat.update(zip(o.keys, o.values(value)))
        if save:
            self.save()

    def reset(self):
        for o in OPTIONS:
            for key in o.keys:
                self.flat.pop(key, None)
        self.save()

    # -- keys ----------------------------------------------------------------
    @staticmethod
    def _keys_of(name: str) -> dict[str, str]:
        """The list a key belongs to. The PC version's keys have the full name of their setting."""
        return PC_DEFAULTS if name in PC_DEFAULTS else {f"hid.{n}": keys for n, keys in KEY_DEFAULTS.items()}

    def keys(self, name: str) -> list[str]:
        full = name if "." in name else f"hid.{name}"
        return [k for k in str(self.flat.get(full, self._keys_of(full)[full])).split(",") if k]

    def bind(self, name: str, key: str):
        """Gives a button one key, and takes that key away from any other button."""
        full = name if "." in name else f"hid.{name}"
        for other in self._keys_of(full):
            if other != full and key in (held := self.keys(other)):
                self.flat[other] = ",".join(k for k in held if k != key)
        self.flat[full] = key
        self.save()

    def reset_keys(self, pc=False):
        for name in PC_DEFAULTS if pc else [f"hid.{n}" for n in KEY_DEFAULTS]:
            self.flat.pop(name, None)
        self.save()

    def apply_preset(self, name: str):
        for option_id, value in PRESETS[name].items():
            self.set(option_id, value, save=False)
        self.save()

    def preset(self) -> str:
        for name, values in PRESETS.items():
            if all(self.get(k) == v for k, v in values.items()):
                return name
        return "Custom"

    def text(self) -> str:
        groups: dict[str, list[str]] = {}
        for name in sorted(self.flat):
            table, _, key = name.rpartition(".")
            value = self.flat[name]
            if isinstance(value, (bool, int, float, str)):
                groups.setdefault(table, []).append(f"{key} = {_toml(value)}")
        blocks = ["\n".join(([f"[{t}]"] if t else []) + lines) for t, lines in sorted(groups.items())]
        return "\n\n".join(blocks) + "\n"

    def save(self):
        for option_id, value in self.defaults.items():
            o = BY_ID[option_id]
            for key, v in zip(o.keys, o.values(value)):
                self.flat.setdefault(key, v)
        for name, keys in KEY_DEFAULTS.items():
            self.flat.setdefault(f"hid.{name}", keys)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text(self.text(), "utf-8")
        os.replace(temp, self.path)
