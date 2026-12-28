"""Shared code of the Helios Interface Editor: folders, theme, settings, helpers and the data model that more than one tab uses."""

from importlib import import_module
import copy
import ctypes
import os
import re
import sys
import tkinter as tk

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except ImportError:
    DND_FILES = None
    TkinterDnD = None


try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except ImportError:
    DND_FILES = None
    TkinterDnD = None


# ---- Default folders of the file dialogs
# Everything is kept under the user's Documents\Helios folder: interfaces in Interfaces\
# HeliosInterfaces, and this editor's own files in Interface Editor (reference tables in
# Reference Tables, Monitor Removal results and packages in Profile Exports).  Generate
# starts in the DCS install's aircraft folder.
INTERFACE_FOLDER_UNDER_DOCUMENTS = ("Helios", "Interfaces", "HeliosInterfaces")


# The DCS install: <Program Files>\Eagle Dynamics\<DCS folder>\Mods\aircraft.  The DCS folder
# is usually "DCS World" but may be named differently (e.g. "DCS World OpenBeta").
DCS_PUBLISHER_FOLDER = r"C:\Program Files\Eagle Dynamics"


DCS_PREFERRED_INSTALL_NAME = "DCS World"


DCS_AIRCRAFT_UNDER_INSTALL = ("Mods", "aircraft")


def documents_folder():
    """The user's Documents folder - where Windows really keeps it (it may be moved, e.g.
    into OneDrive), asked from Windows itself (Known Folder 'Documents'); elsewhere, or when
    that fails, ~/OneDrive/Documents when it exists, else ~/Documents."""
    if sys.platform.startswith("win"):
        try:
            import ctypes.wintypes
            class KnownFolderId(ctypes.Structure):
                _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                            ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8)]
            documents_id = KnownFolderId(0xFDD39AD0, 0x238F, 0x46AF,
                                         (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7))
            path_pointer = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(documents_id), 0, None,
                                                          ctypes.byref(path_pointer)) == 0:
                folder_path = path_pointer.value
                ctypes.windll.ole32.CoTaskMemFree(path_pointer)
                if folder_path:
                    return folder_path
        except Exception:
            pass
    home_folder = os.path.expanduser("~")
    onedrive_documents = os.path.join(home_folder, "OneDrive", "Documents")
    return onedrive_documents if os.path.isdir(onedrive_documents) else os.path.join(home_folder, "Documents")


def ensure_folder(folder_path):
    """Create folder_path (and its parents) when it does not exist.  Returns the path, or
    None when it cannot be created (e.g. no permission)."""
    try:
        os.makedirs(folder_path, exist_ok=True)
        return folder_path
    except OSError:
        return None


def default_interface_folder():
    r"""Where Save / Save As of an interface (profile) starts: Documents\Helios\Interfaces\
    HeliosInterfaces, created when missing (None if even that fails)."""
    return ensure_folder(os.path.join(documents_folder(), *INTERFACE_FOLDER_UNDER_DOCUMENTS))


def dialog_start_folder(current_file_path, default_folder_function):
    """The folder a file dialog opens in: the current file's folder when there is one,
    otherwise the default folder (default_folder_function)."""
    if current_file_path and os.path.isdir(os.path.dirname(current_file_path)):
        return os.path.dirname(current_file_path)
    return default_folder_function()


def scaled_value_uses_base_scale(entry):
    """True when a ScaledNetworkValue keeps the legacy baseValue/scale form
    instead of calibration points."""
    if not isinstance(entry, dict):
        return False
    if "baseValue" in entry or "scale" in entry:
        return True
    calibration = entry.get("calibration")
    if isinstance(calibration, dict):
        points = calibration.get("points")
        if isinstance(points, list) and points:
            return False
    return False


def prettify_label(text):
    """Clean up a raw device/name string for display while preserving the
    user's original capitalization: take the trailing dotted leaf, turn
    underscores into spaces, and leave letter case untouched (e.g.
    'MAIN.gear_handle' -> 'gear handle', 'MY_DEVICE' -> 'MY DEVICE')."""
    raw_text = str(text or "").strip()
    if not raw_text:
        return ""
    leaf = raw_text.split(".")[-1]
    return leaf.replace("_", " ")


def device_names_as_shown(raw_names):
    """Device names the way JSON Controls shows them (prettify_label), alphabetical, without
    repeats - for the drop-downs of the dialogs that add or change devices."""
    shown = {prettify_label(name) for name in raw_names if str(name or "").strip()}
    shown.discard("")
    return sorted(shown, key=lambda name: (name.lower(), name))


def device_name_lookup(raw_names):
    """{lower-case name: stored name} so that a device name picked or typed as JSON Controls
    shows it ("ADI ARU 11 A") finds the stored name ("ADI_ARU_11_A").  A stored name always
    finds itself."""
    lookup = {}
    for raw_name in raw_names:
        raw_name = str(raw_name or "").strip()
        if raw_name:
            lookup.setdefault(prettify_label(raw_name).lower(), raw_name)
    for raw_name in raw_names:
        raw_name = str(raw_name or "").strip()
        if raw_name:
            lookup[raw_name.lower()] = raw_name
    return lookup


def get_monitor_workarea(window):
    """Return monitor work-area bounds (left, top, right, bottom) for window.

    On Windows this uses the monitor nearest to the supplied HWND so dialogs
    stay on the same display as their parent window.
    """
    try:
        if sys.platform.startswith("win"):
            user32 = ctypes.windll.user32

            class RECT(ctypes.Structure):
                _fields_ = [
                    ("left", ctypes.c_long),
                    ("top", ctypes.c_long),
                    ("right", ctypes.c_long),
                    ("bottom", ctypes.c_long),
                ]

            class MONITORINFO(ctypes.Structure):
                _fields_ = [
                    ("cbSize", ctypes.c_ulong),
                    ("rcMonitor", RECT),
                    ("rcWork", RECT),
                    ("dwFlags", ctypes.c_ulong),
                ]

            window.update_idletasks()
            monitor = user32.MonitorFromWindow(window.winfo_id(), 2)  # nearest monitor
            if monitor:
                info = MONITORINFO()
                info.cbSize = ctypes.sizeof(MONITORINFO)
                if user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                    work = info.rcWork
                    return work.left, work.top, work.right, work.bottom
    except Exception:
        pass

    # Fallback: Tk virtual-root geometry.
    try:
        window.update_idletasks()
        left = int(window.winfo_vrootx())
        top = int(window.winfo_vrooty())
        width = int(window.winfo_vrootwidth())
        height = int(window.winfo_vrootheight())
        if width > 0 and height > 0:
            return left, top, left + width, top + height
    except Exception:
        pass

    screen_width = int(window.winfo_screenwidth())
    screen_height = int(window.winfo_screenheight())
    return 0, 0, screen_width, screen_height


def clamp_rect_to_monitor(parent, position_x, position_y, width, height):
    """Clamp a child-window rectangle into the parent's monitor work area.
    Returns the (x, y) of the top-left corner after clamping."""
    left, top, right, bottom = get_monitor_workarea(parent)
    max_x = max(left, right - width)
    max_y = max(top, bottom - height)
    return max(left, min(position_x, max_x)), max(top, min(position_y, max_y))


def centered_position_on_parent(parent, width, height):
    """Center a child window over parent, then clamp to parent's monitor."""
    try:
        parent.update_idletasks()
        parent_width = parent.winfo_width()
        parent_height = parent.winfo_height()
        parent_x = parent.winfo_rootx()
        parent_y = parent.winfo_rooty()
    except Exception:
        parent_width = parent_height = 0
        parent_x = parent_y = 0

    if parent_width > 1 and parent_height > 1:
        position_x = parent_x + (parent_width - width) // 2
        position_y = parent_y + (parent_height - height) // 2
    else:
        left, top, right, bottom = get_monitor_workarea(parent)
        position_x = left + ((right - left - width) // 2)
        position_y = top + ((bottom - top - height) // 2)
    return clamp_rect_to_monitor(parent, position_x, position_y, width, height)


# ---- Constants
DCS_LEADER = "DCS.Common."


BALL_ROTATION_TYPE = DCS_LEADER + "DCSBallRotation"


HELIOS_TYPES = [
    DCS_LEADER + "PushButton",
    DCS_LEADER + "Switch",
    DCS_LEADER + "Axis",
    DCS_LEADER + "RotaryEncoder",
    DCS_LEADER + "NetworkValue",
    DCS_LEADER + "ScaledNetworkValue",
    DCS_LEADER + "FlagValue",
    DCS_LEADER + "Text",
    DCS_LEADER + "DrawingValue",
    BALL_ROTATION_TYPE,
]


# Generates the tab labels in order
TAB_LABELS = {helios_type: re.sub(r"(\w)([A-Z])", r"\1 \2", helios_type.split(".")[-1])
              for helios_type in HELIOS_TYPES}


TAB_LABELS[BALL_ROTATION_TYPE] = "3D Ball"


BALL_AXIS_DEFAULTS = {
    "calibration x": {
        "points": [
            {"value": -1.0, "mappedValue": 180.0},
            {"value": 1.0, "mappedValue": -180.0},
        ],
        "precision": 1,
    },
    "calibration y": {
        "points": [
            {"value": 0.0, "mappedValue": 0.0},
            {"value": 1.0, "mappedValue": 1.0},
        ],
        "precision": 1,
    },
    "calibration z": {
        "points": [
            {"value": -1.0, "mappedValue": -180.0},
            {"value": 1.0, "mappedValue": 180.0},
        ],
        "precision": 1,
    },
}


# Default export "format" strings for each helios type. These are the values
# the Add/Edit dialog pre-fills for a NEW entry (and the user can change).
DEFAULT_PUSHBUTTON_FORMAT = "%1d"


DEFAULT_FLAG_FORMAT = "%0.1f"


DEFAULT_SWITCH_FORMAT = "%0.1f"


DEFAULT_AXIS_FORMAT = "%0.3f"


DEFAULT_ROTARY_FORMAT = "%0.3f"


DEFAULT_NETWORK_FORMAT = "%0.3f"


DEFAULT_SCALED_FORMAT = "%0.4f"


DEFAULT_DRAWING_FORMAT = "%.2f"


# Standard description text applied per helios type by the "Set Descriptions"
# button. ScaledNetworkValue maps to None, meaning "leave the description
# exactly as it is" (it is intentionally left blank).
DESCRIPTION_BY_TYPE = {
    DCS_LEADER + "PushButton":         "Current State of This Button",
    DCS_LEADER + "Switch":             "Current Position of This Switch",
    DCS_LEADER + "FlagValue":          "Current State of This Indicator",
    DCS_LEADER + "Axis":               "Current Value of This Potentiometer",
    DCS_LEADER + "RotaryEncoder":      "Current Position of This Rotary Encoder",
    DCS_LEADER + "NetworkValue":       "Numeric Value Between 0 and 1",
    DCS_LEADER + "ScaledNetworkValue": "Mapped Output from lua min/max to desired range",
    BALL_ROTATION_TYPE:                 "Single value containing X, Y & Z movement of the ADI Ball.",
    DCS_LEADER + "Text":               "Text Value",
    DCS_LEADER + "DrawingValue":       "0.0 to 1.0",
}


# ---- Theming
# Three full colour palettes, chosen in Options > Color Scheme. apply_theme() copies a
# palette into the module-level colour names below; every widget reads those names at
# build time, so switching themes is a matter of re-applying a palette and rebuilding
# the UI.  The Default Palette is the Argument Logger's original look (the standard
# Windows colours) and is used when the editor starts.
DEFAULT_THEME = {
    "bg": "#f0f0f0", "mid": "#ffffff", "panel": "#f0f0f0",
    "row_odd": "#ffffff", "row_even": "#ffffff", "row_sel": "#0078d7", "row_sel_text": "#ffffff",
    "accent": "#0078d7", "accent2": "#c2560c",
    "text_pri": "#000000", "text_sec": "#555555", "text_head": "#000000",
    "border": "#adadad", "success": "#0b5e20", "warn": "#9a6700",
    "error": "#c42b1c", "danger_bg": "#fde7e9", "danger_fg": "#c42b1c",
}


DARK_THEME = {
    "bg": "#1a1f2e", "mid": "#252b3b", "panel": "#1e2436",
    "row_odd": "#252b3b", "row_even": "#2c3348", "row_sel": "#3a5a8c",
    "accent": "#4a9eff", "accent2": "#ff7c4a",
    "text_pri": "#e8eaf0", "text_sec": "#8b92a8", "text_head": "#b8c0d4",
    "border": "#363d52", "success": "#4aff8c", "warn": "#ffd24a",
    "error": "#ff4a6a", "danger_bg": "#4a1a2a", "danger_fg": "#ff4a6a",
}


GRAYSCALE_THEME = {
    "bg": "#202020", "mid": "#2b2b2b", "panel": "#242424",
    "row_odd": "#2b2b2b", "row_even": "#333333", "row_sel": "#505050",
    "accent": "#c4c4c4", "accent2": "#ff7c4a",
    "text_pri": "#e8e8e8", "text_sec": "#a0a0a0", "text_head": "#c8c8c8",
    "border": "#454545", "success": "#4aff8c", "warn": "#ffd24a",
    "error": "#ff4a6a", "danger_bg": "#4a1a2a", "danger_fg": "#ff4a6a",
}


# Theme name -> palette, and the names shown in Options > Color Scheme (in menu order).
THEMES = {"default": DEFAULT_THEME, "dark": DARK_THEME, "grayscale": GRAYSCALE_THEME}


THEME_MENU_LABELS = (("default", "Default Palette"), ("dark", "Dark Mode - Default"),
                     ("grayscale", "Dark Mode - Grayscale"))


# ---- Program folder and loading of the tab modules
APP_DIR = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))


def import_names(module_name, *names):
    """The named objects of another module of the program (the tab files have spaces in their names, so
    they are loaded with importlib rather than an import statement)."""
    module = import_module(module_name)
    return tuple(getattr(module, name) for name in names)


# ---- Theme names shared by every module
# apply_theme() sets the colour names below in this module and in every module that registered with
# register_theme_consumer(), so a switch of the colour scheme reaches all of them.
THEME_COLOUR_NAMES = ("DARK_BG", "MID_BG", "PANEL_BG", "ROW_ODD", "ROW_EVEN", "ROW_SELECTED", "ROW_SELECTED_TEXT",
                      "ACCENT", "ACCENT2", "TEXT_PRI", "TEXT_SEC", "TEXT_HEAD", "BORDER",
                      "SUCCESS", "WARN", "ERROR", "DANGER_BG", "DANGER_FG")
_THEME_CONSUMERS = []


def register_theme_consumer(namespace):
    """Keep the colour names of a module's namespace (globals()) up to date with the colour scheme."""
    _THEME_CONSUMERS.append(namespace)
    namespace.update({name: globals()[name] for name in THEME_COLOUR_NAMES if name in namespace})


# Colour names used throughout the UI (populated by apply_theme below).
DARK_BG = MID_BG = PANEL_BG = ROW_ODD = ROW_EVEN = ROW_SELECTED = ROW_SELECTED_TEXT = ""


ACCENT = ACCENT2 = TEXT_PRI = TEXT_SEC = TEXT_HEAD = BORDER = ""


SUCCESS = WARN = ERROR = DANGER_BG = DANGER_FG = ""


def apply_theme(palette):
    """Copy `palette` into the module-level colour names so the whole UI can
    read them. Call this before (re)building the window."""
    global DARK_BG, MID_BG, PANEL_BG, ROW_ODD, ROW_EVEN, ROW_SELECTED, ROW_SELECTED_TEXT
    global ACCENT, ACCENT2, TEXT_PRI, TEXT_SEC, TEXT_HEAD, BORDER
    global SUCCESS, WARN, ERROR, DANGER_BG, DANGER_FG
    DARK_BG   = palette["bg"]
    MID_BG    = palette["mid"]
    PANEL_BG  = palette["panel"]
    ROW_ODD   = palette["row_odd"]
    ROW_EVEN  = palette["row_even"]
    ROW_SELECTED   = palette["row_sel"]
    ROW_SELECTED_TEXT = palette.get("row_sel_text", palette["text_pri"])
    ACCENT    = palette["accent"]
    ACCENT2   = palette["accent2"]
    TEXT_PRI  = palette["text_pri"]
    TEXT_SEC  = palette["text_sec"]
    TEXT_HEAD = palette["text_head"]
    BORDER    = palette["border"]
    SUCCESS   = palette["success"]
    WARN      = palette["warn"]
    ERROR     = palette["error"]
    DANGER_BG = palette["danger_bg"]
    DANGER_FG = palette["danger_fg"]
    for namespace in _THEME_CONSUMERS:
        namespace.update({name: globals()[name] for name in THEME_COLOUR_NAMES if name in namespace})


apply_theme(DEFAULT_THEME)  # start with the Default Palette (the saved scheme is applied by HeliosEditor)


FONT_MONO = ("Consolas", 9)


FONT_UI   = ("Segoe UI", 9)


FONT_HEAD = ("Segoe UI", 9, "bold")


FONT_TITLE= ("Segoe UI", 11, "bold")


def blank_flag_value_fields():
    """Default fields of a new Flag Value."""
    return {"exports": [{"format": DEFAULT_FLAG_FORMAT, "id": ""}]}


def blank_text_fields():
    """Default fields of a new Text value."""
    return {"exports": [{"isExportedEveryFrame": True, "id": ""}]}


def blank_push_button_fields():
    """Default fields of a new Push Button (export and one button)."""
    return {"exports": [{"format": DEFAULT_PUSHBUTTON_FORMAT, "isExportedEveryFrame": False, "id": ""}],
            "buttons": [{"deviceId": "", "pushId": "", "pushValue": 1.0, "releaseId": "", "releaseValue": 0.0}]}


def blank_axis_fields():
    """Default fields of a new Axis (export, argument range and the Set action)."""
    return {"exports": [{"format": DEFAULT_AXIS_FORMAT, "isExportedEveryFrame": False, "id": ""}],
            "loop": False,
            "argumentValue": "0.025",
            "argumentMin": "0.0",
            "argumentMax": "1.0",
            "actions": {"set": {"deviceId": "", "actionId": ""}}}


def blank_network_value_fields():
    """Default fields of a new Network Value."""
    return {"exports": [{"format": DEFAULT_NETWORK_FORMAT, "id": ""}], "unit": "Numeric"}


def blank_scaled_network_value_fields():
    """Default fields of a new Scaled Network Value (with a two-point calibration)."""
    return {"exports": [{"format": DEFAULT_SCALED_FORMAT, "id": ""}],
            "unit": "Numeric",
            "valueDescription": "",
            "exposeunscaledvalue": True,
            "calibration": {
                "minValue": "0.0",
                "maxValue": "1.0",
                "minMappedValue": "0.0",
                "maxMappedValue": "1.0",
                "points": [{"value": "0.0", "mappedValue": "0.0"}, {"value": "1.0", "mappedValue": "1.0"}],
                "precision": 5
            }}


def blank_drawing_value_fields():
    """Default fields of a new Drawing Value."""
    return {"exports": [{"format": DEFAULT_DRAWING_FORMAT, "id": ""}],
            "unit": "Numeric",
            "valueDescription": "Number with 0 being closed",
            "aircraftDrawArgument": ""}


def blank_ball_rotation_fields():
    """Default fields of a new Ball Rotation (one block of defaults per axis)."""
    fields = {"exports": [{"id": ""}]}
    for axis_key, axis_defaults in BALL_AXIS_DEFAULTS.items():
        fields[axis_key] = copy.deepcopy(axis_defaults)
    return fields


def blank_rotary_encoder_fields():
    """Default fields of a new Rotary Encoder (increment and decrement actions)."""
    return {"exports": [{"format": DEFAULT_ROTARY_FORMAT, "isExportedEveryFrame": False, "id": ""}],
            "unit": "Numeric",
            "argumentValue": 0.025,
            "actions": {
                "increment": {"deviceId": "", "actionId": ""},
                "decrement": {"deviceId": "", "actionId": ""}
            }}


def blank_switch_fields():
    """Default fields of a new Switch (two positions with descending argument values)."""
    return {"exports": [{"format": DEFAULT_SWITCH_FORMAT, "isExportedEveryFrame": False, "id": ""}],
            "deviceId": "",
            "positions": [
                {"argumentValue": "1.0", "name": "", "actionId": ""},   # descending until
                {"argumentValue": "0.0", "name": "", "actionId": ""}    # Swap Argument Values is used
            ]}


def blank_field_builders():
    """{Helios type: function giving the fields that type needs beyond the common ones}."""
    return {
        DCS_LEADER + "FlagValue": blank_flag_value_fields,
        DCS_LEADER + "Text": blank_text_fields,
        DCS_LEADER + "PushButton": blank_push_button_fields,
        DCS_LEADER + "Axis": blank_axis_fields,
        DCS_LEADER + "NetworkValue": blank_network_value_fields,
        DCS_LEADER + "ScaledNetworkValue": blank_scaled_network_value_fields,
        DCS_LEADER + "DrawingValue": blank_drawing_value_fields,
        BALL_ROTATION_TYPE: blank_ball_rotation_fields,
        DCS_LEADER + "RotaryEncoder": blank_rotary_encoder_fields,
        DCS_LEADER + "Switch": blank_switch_fields,
    }


def make_blank_entry(helios_type):
    """Create a new, empty Helios function of the given type with every field that type needs
    (device, name, description, exports, buttons / positions / actions, calibration ...)
    filled with its defaults."""
    blank_entry = {
        "heliosType": helios_type,
        "device": "",
        "name": "",
        "description": DESCRIPTION_BY_TYPE.get(helios_type) or "",
    }
    field_builder = blank_field_builders().get(helios_type)
    if field_builder is not None:
        blank_entry.update(field_builder())
    return blank_entry


def _fill_missing_from_default(entry, default):
    """Recursively add any key present in `default` but absent from `entry`,
    without ever touching a key the entry already has (even if blank)."""
    for key, default_value in default.items():
        if key not in entry:
            entry[key] = copy.deepcopy(default_value)
            continue
        current_value = entry[key]
        if isinstance(default_value, dict) and isinstance(current_value, dict):
            _fill_missing_from_default(current_value, default_value)
        elif isinstance(default_value, list) and isinstance(current_value, list) and current_value:
            _fill_list_items_from_default(current_value, default_value)


def _fill_list_items_from_default(items, default_items):
    """Fill each dict in a list from the default list's item at the same position (the first
    default item for positions beyond the default list)."""
    template = default_items[0] if default_items else None
    for index, item in enumerate(items):
        item_default = default_items[index] if index < len(default_items) else template
        if isinstance(item, dict) and isinstance(item_default, dict):
            _fill_missing_from_default(item, item_default)


# ---- Utility
def first_export(entry):
    """Return the entry's first export dict, or {} when it has none.

    Real Helios profiles sometimes carry an empty ``exports`` list (some
    RotaryEncoders in some stock profiles do), so callers must never assume
    ``exports[0]`` exists."""
    exports = entry.get("exports")
    if isinstance(exports, list) and exports:
        first = exports[0]
        return first if isinstance(first, dict) else {}
    return {}


def to_int(value):
    """Coerce id-like fields to int for JSON output.
    - Whole numbers ("3001", "3001.0", 3001) -> int 3001
    - Blank/None -> "" (preserves the original blank-field behavior)
    - Non-numeric text -> returned unchanged so nothing is lost
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if text == "":
        return ""
    try:
        if text.lstrip("+-").isdigit():
            return int(text)
        as_float = float(text)
        if as_float.is_integer():
            return int(as_float)
    except (ValueError, TypeError):
        pass
    return value


def int_sort_value(value, missing=float("inf")):
    """Return an integer suitable for numeric sorting, or `missing` when the
    value isn't a (signed) integer so blanks/non-numerics sort consistently."""
    text = str(value).strip()
    if text.lstrip("+-").isdigit():
        return int(text)
    return missing


# ---- Helios type conversion
# Several helios types store a "primary" DCS device id, but in different places.
# When the user changes a function's type we keep that device id (along with the
# common device/name/description/export-id fields) and reset everything else to
# the new type's defaults, since the type-specific wiring doesn't map cleanly.
def _push_device_id(entry):
    """Device ID of a Push Button: the deviceId of its first button."""
    return entry.get("buttons", [{}])[0].get("deviceId", "")


def _switch_device_id(entry):
    """Device ID of a Switch: its top-level deviceId (Switch functions keep one device for all
    positions). Used by get_primary_device_id."""
    return entry.get("deviceId", "")


def _axis_device_id(entry):
    """Device ID of an Axis: the deviceId of its 'set' action (an Axis has one action). Used by
    get_primary_device_id."""
    return entry.get("actions", {}).get("set", {}).get("deviceId", "")


def _rotary_device_id(entry):
    """Device ID of a Rotary Encoder: the deviceId of its increment action, else of its
    decrement action."""
    actions = entry.get("actions", {})
    return (actions.get("increment", {}).get("deviceId", "")
            or actions.get("decrement", {}).get("deviceId", ""))


_DEVICE_ID_GETTERS = {
    DCS_LEADER + "PushButton":    _push_device_id,
    DCS_LEADER + "Switch":        _switch_device_id,
    DCS_LEADER + "Axis":          _axis_device_id,
    DCS_LEADER + "RotaryEncoder": _rotary_device_id,
}


def get_primary_device_id(entry):
    """Best-effort: pull the main DCS device id out of a function entry,
    wherever the entry's helios type happens to keep it. Returns "" if none."""
    getter = _DEVICE_ID_GETTERS.get(entry.get("heliosType", ""))
    return getter(entry) if getter else ""


def _push_action_id(entry):
    """Action ID of a Push Button: the pushId of its first button, else its releaseId."""
    button = entry.get("buttons", [{}])[0]
    return button.get("pushId", "") or button.get("releaseId", "")


def _switch_default_action_id(entry):
    """The switch's display/derived default action id: the persisted default
    Action ID when one is stored. Otherwise derive it from the positions,
    preferring Position 2 (index 1) — in Helios/DCS the second position is the
    one that stays on the shared default, while Position 1 is the most likely
    to carry an override — and falling back to Position 1 for single-position
    switches."""
    default = entry.get("_switchDefaultActionId")
    if default not in (None, ""):
        return str(default)
    positions = entry.get("positions", [])
    for index in ((1, 0) if len(positions) > 1 else (0,)):
        action_id = str(positions[index].get("actionId", "")).strip()
        if action_id:
            return action_id
    return ""


def _axis_action_id(entry):
    """Action ID of an Axis: the actionId of its 'set' action. Used by get_primary_action_id."""
    return entry.get("actions", {}).get("set", {}).get("actionId", "")


def _rotary_action_id(entry):
    """Action ID of a Rotary Encoder: the actionId of its increment action, else of its
    decrement action."""
    actions = entry.get("actions", {})
    return (actions.get("increment", {}).get("actionId", "")
            or actions.get("decrement", {}).get("actionId", ""))


_ACTION_ID_GETTERS = {
    DCS_LEADER + "PushButton":    _push_action_id,
    DCS_LEADER + "Switch":        _switch_default_action_id,
    DCS_LEADER + "Axis":          _axis_action_id,
    DCS_LEADER + "RotaryEncoder": _rotary_action_id,
}


def get_primary_action_id(entry):
    """Best-effort: pull the main DCS action id out of a function entry.
    Returns "" when the type has no single action id (network/text values)."""
    getter = _ACTION_ID_GETTERS.get(entry.get("heliosType", ""))
    return getter(entry) if getter else ""


def _as_id_str(value):
    """An id as clean text for comparisons and display: None and "" become "", anything else its
    text form."""
    return str(value) if value not in (None, "") else ""


def _scan_actions_for_ids(entry):
    """Return (device_id, action_id) gleaned from any of the entry's `actions`
    sub-objects (set / increment / decrement / ...)."""
    device_id = ""
    action_id = ""
    actions = entry.get("actions", {})
    if isinstance(actions, dict):
        for sub in actions.values():
            if isinstance(sub, dict):
                device_id = device_id or _as_id_str(sub.get("deviceId"))
                action_id = action_id or _as_id_str(sub.get("actionId"))
    return device_id, action_id


def _first_button_device_id(entry):
    """Device id of the entry's first button, or "" when there is none."""
    buttons = entry.get("buttons", [])
    if isinstance(buttons, list) and buttons and isinstance(buttons[0], dict):
        return _as_id_str(buttons[0].get("deviceId"))
    return ""


def best_effort_ids(entry):
    """Return (device_id, action_id) as strings for *any* function, including
    types this editor doesn't model (AbsoluteEncoder, the VHF encoders, etc.).
    Tries the type-aware getters first, then falls back to scanning the entry's
    `actions` sub-objects, a top-level deviceId, or the first button."""
    device_id = _as_id_str(get_primary_device_id(entry))
    action_id = _as_id_str(get_primary_action_id(entry))
    scanned_device, scanned_action = _scan_actions_for_ids(entry)
    device_id = device_id or scanned_device or _as_id_str(entry.get("deviceId"))
    action_id = action_id or scanned_action
    if not device_id:
        device_id = _first_button_device_id(entry)
    return device_id, action_id


def set_primary_device_id(entry, device_id):
    """Write a device id into the place the entry's helios type expects it.
    No-op for types that have no single primary device id (network/text values)."""
    if device_id in ("", None):
        return
    helios_type = entry.get("heliosType", "")
    if helios_type == DCS_LEADER + "PushButton":
        entry["buttons"][0]["deviceId"] = to_int(device_id)
    elif helios_type == DCS_LEADER + "Switch":
        entry["deviceId"] = to_int(device_id)
    elif helios_type == DCS_LEADER + "Axis":
        entry["actions"]["set"]["deviceId"] = to_int(device_id)
    elif helios_type == DCS_LEADER + "RotaryEncoder":
        entry["actions"]["increment"]["deviceId"] = to_int(device_id)
        entry["actions"]["decrement"]["deviceId"] = to_int(device_id)


def set_primary_action_id(entry, action_id):
    """Write an action id into the place the entry's helios type expects it.
    For a PushButton the action id maps to *both* pushId and releaseId; for a
    Switch it is written to every position. No-op for types that have no single
    primary action id (network/text values)."""
    if action_id in ("", None):
        return
    value = to_int(action_id)
    helios_type = entry.get("heliosType", "")
    if helios_type == DCS_LEADER + "PushButton":
        entry["buttons"][0]["pushId"] = value
        entry["buttons"][0]["releaseId"] = value
    elif helios_type == DCS_LEADER + "Switch":
        for position in entry.get("positions", []):
            position["actionId"] = value
    elif helios_type == DCS_LEADER + "Axis":
        entry["actions"]["set"]["actionId"] = value
    elif helios_type == DCS_LEADER + "RotaryEncoder":
        entry["actions"]["increment"]["actionId"] = value
        entry["actions"]["decrement"]["actionId"] = value


def device_action_sort_key(entry):
    """Sort key used for saving, the Full View, and the in-memory order after
    every add / load / import.

    Entries that have *neither* a device id nor an action id — the display
    values such as NetworkValue / FlagValue / ScaledNetworkValue / Text — are
    ordered first, alphabetically by device name and then by name.

    Entries that have a device id and/or action id are ordered after those
    display-only entries, by primary device id and then by primary action id
    (ids compare as integers; a missing id sorts last within its group via
    int_sort_value's +inf)."""
    device_value = int_sort_value(get_primary_device_id(entry))
    action_value = int_sort_value(get_primary_action_id(entry))
    if device_value == float("inf") and action_value == float("inf"):
        return (0,
                str(entry.get("device", "")).lower(),
                str(entry.get("name", "")).lower(),
                0.0, 0.0)
    return (1, device_value, action_value, "", "")


def device_name_sort_key(entry):
    """Sort key: alphabetical by device name, then by name (both
    case-insensitive). Used as the alternative save / Full View ordering."""
    return (str(entry.get("device", "")).lower(), str(entry.get("name", "")).lower())


# The two save / Full View ordering options the user can pick between.
# key -> (menu label, sort-key function)
SORT_METHODS = {
    "deviceaction": ("Device ID, then Action ID", device_action_sort_key),
    "devicename":   ("Device Name, then Name (alphabetical)", device_name_sort_key),
}


def function_signature(function):
    """What identifies a function independently of its Python object: type, device, name and
    Export IDs.  Used to find the starred function again when the profile's functions were
    rebuilt (live sync with the Text Editor, undo / document switches)."""
    return (function.get("heliosType"), str(function.get("device", "")), str(function.get("name", "")),
            tuple(str(export_entry.get("id", "")) for export_entry in function.get("exports", [])
                  if isinstance(export_entry, dict)))


# The canonical "axis" values that must keep a one-decimal form when saved or
# shown. Every other float is rounded to at most three decimal places.
SPECIAL_FLOAT_STRINGS = {
    -1.0: "-1.0",
    -0.5: "-0.5",
    0.0:  "0.0",
    0.5:  "0.5",
    1.0:  "1.0",
}


def format_float(value):
    """Format a float for saving / display.

    The canonical values -1.0, -0.5, 0.0, 0.5 and 1.0 are written exactly in
    that one-decimal form. Every other value is rounded to at most three
    decimal places, with any trailing zeros trimmed (e.g. 0.025 -> "0.025",
    0.100 -> "0.1", 3.14159 -> "3.142")."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    # Round first so values that drift onto a canonical value (e.g. 0.49996 or
    # a tiny 0.0001) still take the canonical one-decimal form. Adding 0.0
    # normalises a possible -0.0 before the lookup.
    rounded = round(number, 3) + 0.0
    if rounded in SPECIAL_FLOAT_STRINGS:
        return SPECIAL_FLOAT_STRINGS[rounded]
    text = f"{rounded:.3f}".rstrip("0").rstrip(".")
    if text in ("", "-", "-0"):
        return "0.0"
    return text


def _string_to_number(text):
    """Turn a numeric-looking string into an int or float; leave anything else
    (e.g. '%.3f', 'Initial', '') unchanged."""
    stripped = text.strip()
    if stripped == "":
        return text
    if re.fullmatch(r"[+-]?\d+", stripped):
        try:
            return int(stripped)
        except ValueError:
            return text
    if stripped.lower().lstrip("+-") in ("inf", "infinity", "nan"):
        return text  # don't let float() turn these into inf/nan
    try:
        return float(stripped)
    except (ValueError, TypeError):
        return text


TEXT_KEYS_KEPT_AS_TEXT = {"name", "description", "valueDescription"}


def cast_dict_values_to_numbers(value):
    """A copy of a dict with its numeric-looking strings cast, except under the text-only keys."""
    return {key: (item if key in TEXT_KEYS_KEPT_AS_TEXT else cast_strings_to_numbers(item))
            for key, item in value.items()}


def cast_strings_to_numbers(value):
    """Recursively convert every numeric-looking string into an int or float,
    walking dicts and lists. Non-numeric strings and all other types are left
    untouched. Used on open so numbers come back in as numbers."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return _string_to_number(value)
    if isinstance(value, dict):
        return cast_dict_values_to_numbers(value)
    if isinstance(value, list):
        return [cast_strings_to_numbers(item) for item in value]
    return value


# Some hand-edited/exported profiles (e.g. a .hif.json file) spell this
# key "actionID" instead of the "actionId" this editor reads everywhere, so
# Switch positions silently look empty on load. Normalize it on open.
def normalized_action_key(key):
    """"actionId" for any casing of actionid (a string key); every other key unchanged."""
    return "actionId" if isinstance(key, str) and key.lower() == "actionid" else key


def normalize_action_id_keys(value):
    """Recursively rename any dict key that case-insensitively matches
    "actionid" to "actionId", so mixed-casing in a profile's JSON (e.g.
    "actionID") doesn't hide values from the rest of the editor."""
    if isinstance(value, dict):
        return {normalized_action_key(key): normalize_action_id_keys(item) for key, item in value.items()}
    if isinstance(value, list):
        return [normalize_action_id_keys(item) for item in value]
    return value


JSON_FILE_TYPES = [("JSON files", "*.json"), ("All files", "*.*")]


def menu_state(enabled):
    """The state of a menu item: "normal" when `enabled` is true (or a non-empty collection), else "disabled"."""
    return "normal" if enabled else "disabled"


def chosen_folder_name(chosen_folder):
    """The last folder name of a chosen folder path (either path separator), with the
    characters Windows does not allow in file names replaced by "_"; "" for a drive root."""
    folder_path = (chosen_folder or "").replace("\\", "/").rstrip("/")     # either separator
    folder_name = folder_path.rsplit("/", 1)[-1].strip()
    if folder_name.endswith(":"):
        folder_name = ""                                  # a drive root such as C:/
    return re.sub(r'[<>:"/\\|?*]', "_", folder_name)


# COMMAND TABLE TAB
# The "Table" tab: an editable table of DCS clickable elements, arguments, devices and
# commands.  Its file actions live in the "Table" menu of the main window:
#   Table ▸ Generate…   build the table from an aircraft folder (see the engine above)
#   Table ▸ Load…       open a table saved earlier (JSON list of row objects)
#   Table ▸ Save / Save As…   write the table as JSON (every value is a string)
# Inside the tab: double-click a cell to edit (Enter keeps, Esc cancels, Tab moves on),
# double-click the empty area to add a row, Insert / Delete keys add / remove rows,
# right-click for Insert / Delete / Function Mapping, click a header to sort
# (again to reverse; sorting by Device # also sorts each device's rows by Command #).
# Main tabs, and the sub tabs they hold:
#   Devices           Push Button ... 3D Ball, Collisions
#   Tables            Current Data, Old References, Mismatched, Viewport, Source
#   Argument Logger   the argument logger (the Change Tracker's sub tabs)
#   Text Editor       standalone text editor tools embedded in the interface
DEVICES_TAB_LABEL = "JSON Controls"


TABLES_TAB_LABEL = "Reference Data"


ARGUMENT_LOGGING_TAB_LABEL = "Aircraft Data"


TEXT_EDITOR_TAB_LABEL = "Text Editor"


PROFILE_TAB_LABEL = "Profile"               # the Profile Explorer (Profile > Open Profile)


FULL_VIEW_TAB_LABEL = "Full View"


COLLISIONS_TAB_LABEL = "Warnings"            # collisions (top half) and formatting errors (bottom half)


def center_over(anchor_window, placed_window):
    """Move placed_window so its middle is over the middle of anchor_window (where that window
    is now), kept fully on the screen when it fits.  The size of placed_window is not changed."""
    placed_window.update_idletasks()                     # so the requested size is known
    anchor_window.update_idletasks()
    placed_width, placed_height = placed_window.winfo_reqwidth(), placed_window.winfo_reqheight()
    left = anchor_window.winfo_rootx() + (anchor_window.winfo_width() - placed_width) // 2
    top = anchor_window.winfo_rooty() + (anchor_window.winfo_height() - placed_height) // 2
    left = max(0, min(left, placed_window.winfo_screenwidth() - placed_width))
    top = max(0, min(top, placed_window.winfo_screenheight() - placed_height))
    placed_window.geometry(f"+{left}+{top}")


def place_beside(anchor_window, placed_window, side):
    """Put placed_window to the right of anchor_window (side "right") or below it ("below"),
    moved back inside the screen when it would not fit."""
    anchor_window.update_idletasks()
    placed_window.update_idletasks()
    if side == "right":
        position_x = anchor_window.winfo_x() + anchor_window.winfo_width() + 12
        position_y = anchor_window.winfo_y()
    else:
        position_x = anchor_window.winfo_x()
        position_y = anchor_window.winfo_y() + anchor_window.winfo_height() + 34
    placed_width = max(placed_window.winfo_width(), placed_window.winfo_reqwidth())
    placed_height = max(placed_window.winfo_height(), placed_window.winfo_reqheight())
    position_x = min(position_x, placed_window.winfo_screenwidth() - placed_width - 4)
    position_y = min(position_y, placed_window.winfo_screenheight() - placed_height - 40)
    placed_window.geometry(f"+{max(0, position_x)}+{max(0, position_y)}")


def keep_inside_main_window(window):
    """Move a sub window (once) so it lies inside the main window's area.  The size is not
    changed; a window larger than the main window lines up with its top-left corner.  Pop-up
    lists (override-redirect windows) and the main window itself are left alone."""
    try:
        main_window = window.nametowidget(".")
        if window is main_window or window.overrideredirect() or not window.winfo_exists():
            return
        if main_window.state() in ("iconic", "withdrawn") or window.state() == "withdrawn":
            return
        window.update_idletasks()
        width = max(window.winfo_width(), 1)
        height = max(window.winfo_height(), 1)
        if width <= 1 or height <= 1:
            width, height = window.winfo_reqwidth(), window.winfo_reqheight()
        main_left, main_top = main_window.winfo_rootx(), main_window.winfo_rooty()
        main_right = main_left + main_window.winfo_width()
        main_bottom = main_top + main_window.winfo_height()
        left, top = window.winfo_x(), window.winfo_y()
        new_left = max(main_left, min(left, main_right - width))
        new_top = max(main_top, min(top, main_bottom - height))
        if (new_left, new_top) != (left, top):
            window.geometry(f"+{new_left}+{new_top}")
    except tk.TclError:
        pass


_original_toplevel_init = tk.Toplevel.__init__


def _toplevel_init_inside_main(self, *args, **kwargs):
    """Every Toplevel of the editor opens inside the main window: once it has been built and
    placed, keep_inside_main_window pulls it in (again when it is first shown)."""
    _original_toplevel_init(self, *args, **kwargs)
    state = {"done": False}

    def place_once(_event=None):
        """Move a new window inside the main window, once, when it first appears."""
        if _event is not None and _event.widget is not self:
            return
        if _event is not None:
            state["done"] = True
        keep_inside_main_window(self)

    self.after_idle(place_once)
    self.bind("<Map>", lambda event: None if state["done"] else place_once(event), add="+")


tk.Toplevel.__init__ = _toplevel_init_inside_main
