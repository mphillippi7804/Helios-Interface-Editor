"""Helios Interface Editor: the main window and the launching point of the program."""

import copy
import ctypes
import hashlib
import json
import os
import re
import sys
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from Common import (
    ACCENT, ACCENT2, ARGUMENT_LOGGING_TAB_LABEL, BALL_AXIS_DEFAULTS, BORDER, COLLISIONS_TAB_LABEL,
    DARK_BG, DCS_LEADER, DEFAULT_THEME, DEVICES_TAB_LABEL, DND_FILES, ERROR, FONT_HEAD, FONT_MONO,
    FONT_UI, FULL_VIEW_TAB_LABEL, HELIOS_TYPES, MID_BG, PANEL_BG, PROFILE_TAB_LABEL, ROW_EVEN, ROW_ODD,
    ROW_SELECTED, ROW_SELECTED_TEXT, SORT_METHODS, SUCCESS, TABLES_TAB_LABEL, TAB_LABELS,
    TEXT_EDITOR_TAB_LABEL, TEXT_HEAD, TEXT_PRI, TEXT_SEC, THEMES, THEME_MENU_LABELS, TkinterDnD, WARN,
    _fill_missing_from_default, apply_theme, best_effort_ids, cast_strings_to_numbers,
    centered_position_on_parent, default_interface_folder, dialog_start_folder, documents_folder,
    first_export, format_float, get_primary_action_id, get_primary_device_id, import_names,
    make_blank_entry, normalize_action_id_keys, prettify_label, register_theme_consumer,
    scaled_value_uses_base_scale,
)
(AircraftDataTab, ArgumentLoggerPanel,) = import_names(
    "Tabs.Aircraft Data", "AircraftDataTab", "ArgumentLoggerPanel")
(JsonControlsTab,) = import_names(
    "Tabs.JSON Controls", "JsonControlsTab")
(OLD_REFERENCE_ROLE, ReferenceDataTab,) = import_names(
    "Tabs.Reference Data", "OLD_REFERENCE_ROLE", "ReferenceDataTab")
(ProfileTab, create_interface_script,) = import_names(
    "Tabs.Profile", "ProfileTab", "create_interface_script")
(TextEditorTab,) = import_names(
    "Tabs.Text Editor", "TextEditorTab")

register_theme_consumer(globals())


# Name of the window/taskbar icon file (kept next to this program).
APP_ICON_FILE = "Helios Interface Editor.ico"


def icon_search_base_folders():
    """Folders the window icon is looked for in, best first: the PyInstaller bundle folder, the
    folder of the .exe and the folder the script was started from (each with its _internal
    folder), then the folder of this file and the working folder."""
    base_folders = []
    for base_folder in (getattr(sys, "_MEIPASS", None),
                        os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False) else None,
                        os.path.dirname(os.path.abspath(sys.argv[0])) if sys.argv and sys.argv[0] else None):
        if base_folder:
            base_folders += [base_folder, os.path.join(base_folder, "_internal")]
    try:
        base_folders.append(os.path.dirname(os.path.abspath(__file__)))
    except NameError:
        pass
    base_folders.append(os.getcwd())
    return base_folders


def find_app_icon():
    """The window icon file, or "" when it cannot be found.  Looked for where a PyInstaller build
    puts it (the bundle folder sys._MEIPASS, its _internal folder, the folder of the .exe) and
    where the script runs from, both in an "assets" folder and loose beside the program, so the
    icon shows whether the build is one-file or one-folder and whether the icon was added with
    --add-data (assets) or just copied next to the .exe."""
    icon_name = os.path.basename(APP_ICON_FILE)
    icon_folder = os.path.dirname(APP_ICON_FILE)
    for base_folder in icon_search_base_folders():
        for candidate_path in (os.path.join(base_folder, icon_folder, icon_name), os.path.join(base_folder, icon_name)):
            if os.path.isfile(candidate_path):
                return candidate_path
    return ""


def strip_private_fields(value):
    """Return a copy of a profile value (dict / list / scalar) without the editor's private
    bookkeeping keys - every key that starts with an underscore - at any depth."""
    if isinstance(value, dict):
        return {
            key: strip_private_fields(item)
            for key, item in value.items()
            if not key.startswith("_")
        }
    if isinstance(value, list):
        return [strip_private_fields(item) for item in value]
    return value


SCALED_BASE_SCALE_UNUSED_KEYS = ("calibration", "points", "precision", "minValue", "maxValue",
                                 "minMappedValue", "maxMappedValue")


def rebuilt_scaled_calibration(calibration, existing_points, existing_precision):
    """The {"points", "precision"} calibration of a ScaledNetworkValue, taken from its calibration
    block, else from loose points / precision fields (default precision 5)."""
    precision = existing_precision if existing_precision not in (None, "") else 5
    points = None
    if isinstance(calibration, dict):
        if isinstance(calibration.get("points"), list):
            points = copy.deepcopy(calibration["points"])
        calibration_precision = calibration.get("precision", precision)
        if calibration_precision not in (None, ""):
            precision = calibration_precision
    if points is None and isinstance(existing_points, list):
        points = copy.deepcopy(existing_points)
    return {"points": points if isinstance(points, list) else [], "precision": precision}


def normalize_scaled_for_export(function):
    """Write ScaledNetworkValue in the schema it already uses.

    Standard entries store calibration.points + calibration.precision. Some
    HIF entries instead use baseValue + scale without any calibration.
    Preserve whichever shape is already present; never rewrite one into the
    other on save.
    """
    if function.get("heliosType") != DCS_LEADER + "ScaledNetworkValue":
        return
    if scaled_value_uses_base_scale(function):
        for unused_key in SCALED_BASE_SCALE_UNUSED_KEYS:
            function.pop(unused_key, None)
        return
    calibration = function.get("calibration")
    existing_points = function.pop("points", None)
    existing_precision = function.pop("precision", None)
    function["calibration"] = rebuilt_scaled_calibration(calibration, existing_points, existing_precision)


# ---- Settings kept between runs
# The colour scheme and the Argument Logger's scan interval, in
# Documents\Helios\Interface Editor\Interface Editor Settings.json.
EDITOR_SETTINGS_FILE_NAME = "Interface Editor Settings.json"


def editor_settings_path():
    """Full path of the editor's settings file (in the Documents/Helios/Interface Editor folder)."""
    return os.path.join(documents_folder(), "Helios", "Interface Editor", EDITOR_SETTINGS_FILE_NAME)


def load_editor_settings():
    """The saved settings ({} when there are none or the file cannot be read)."""
    try:
        with open(editor_settings_path(), "r", encoding="utf-8") as settings_file:
            settings = json.load(settings_file)
    except (OSError, ValueError):
        return {}
    return settings if isinstance(settings, dict) else {}


# ---- Autosave and version history
AUTOSAVE_INTERVAL_MS = 60_000          # open files are written again this often (when changed)


HISTORY_KEEP_SECONDS = 3600            # JSON > Restore offers the versions of the last hour only


def history_folder_for(file_path):
    """The folder holding the timed versions of one JSON file (Documents\\Helios\\Interface Editor\\History)."""
    full_path = os.path.normcase(os.path.abspath(file_path))
    short_id = hashlib.md5(full_path.encode("utf-8")).hexdigest()[:8]
    safe_name = re.sub(r"[^\w.\-]+", "_", os.path.basename(file_path))
    return os.path.join(documents_folder(), "Helios", "Interface Editor", "History", f"{safe_name}_{short_id}")


def history_versions(file_path, now=None):
    """[(time stamp as a float, path)] of the saved versions of a file from the last hour,
    newest first.  Older versions are deleted."""
    folder = history_folder_for(file_path)
    now = time.time() if now is None else now
    versions = []
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    for name in names:
        version_path = os.path.join(folder, name)
        match = re.fullmatch(r"(\d{8}_\d{6})(?:_\d+)?\.json", name)
        if not match:
            continue
        try:
            stamp = time.mktime(time.strptime(match.group(1), "%Y%m%d_%H%M%S"))
        except (ValueError, OverflowError):
            continue
        if now - stamp > HISTORY_KEEP_SECONDS:
            try:
                os.remove(version_path)
            except OSError:
                pass
            continue
        versions.append((stamp, version_path))
    return sorted(versions, reverse=True)


def add_history_version(file_path, text, now=None):
    """Keep `text` (what was just written to file_path) as a timed version, unless it is the same as
    the newest version; versions more than an hour old are deleted.  Never raises."""
    try:
        now = time.time() if now is None else now
        existing = history_versions(file_path, now)
        if existing:
            with open(existing[0][1], "r", encoding="utf-8") as newest_file:
                if newest_file.read() == text:
                    return
        folder = history_folder_for(file_path)
        os.makedirs(folder, exist_ok=True)
        base_name = time.strftime("%Y%m%d_%H%M%S", time.localtime(now))
        version_path, counter = os.path.join(folder, base_name + ".json"), 1
        while os.path.exists(version_path):
            counter += 1
            version_path = os.path.join(folder, f"{base_name}_{counter}.json")
        with open(version_path, "w", encoding="utf-8") as version_file:
            version_file.write(text)
    except Exception:
        pass


def write_file_atomically(path, text):
    """Write text to path through a temporary file, so a crash never leaves half a file."""
    temp_path = path + ".autosave.tmp"
    with open(temp_path, "w", encoding="utf-8") as temp_file:
        temp_file.write(text)
    os.replace(temp_path, path)


def ensure_default_fields(function):
    """Backfill any field this editor knows about for the entry's helios type
    but that is missing from the loaded JSON (e.g. a hand-edited or
    externally-authored file), so a re-saved file is always fully populated.
    Existing values — including blanks the user cleared on purpose — are never
    overwritten."""
    helios_type = function.get("heliosType", "")
    if helios_type not in HELIOS_TYPES:
        return
    _fill_missing_from_default(function, make_blank_entry(helios_type))


def get_all_ids(functions):
    """Every Export ID(Arg) used in the given functions, as a set of integers (blank or non-
    numeric ids are skipped)."""
    ids = set()
    for function in functions:
        for export in function.get("exports", []):
            export_id = str(export.get("id", "")).strip()
            if export_id:
                try:
                    ids.add(int(export_id))
                except ValueError:
                    pass
    return ids


def max_id(functions):
    """The highest Export ID(Arg) used in the given functions, or 0 when there is none."""
    ids = get_all_ids(functions)
    return max(ids) if ids else 0


def _coerce_to_float(value):
    """Turn an int or numeric string into a float; leave bools, blanks and
    non-numeric text untouched. Used to funnel a value into format_float so the
    canonical SPECIAL_FLOAT_STRINGS form is applied even when the source stored
    it as a bare integer (e.g. a switch position of "1" or a pushValue of 0)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return value
    if isinstance(value, int):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        if text == "":
            return value
        try:
            return float(text)
        except (ValueError, TypeError):
            return value
    return value


def _coerce_keys(mapping, keys):
    """Coerce the given keys of a dict in place to floats, when the dict has
    them. A no-op for non-dicts."""
    if not isinstance(mapping, dict):
        return
    for key in keys:
        if key in mapping:
            mapping[key] = _coerce_to_float(mapping[key])


def _coerce_keys_in_list(items, keys):
    """Coerce the given keys to floats in every dict found in `items`."""
    for item in items or []:
        _coerce_keys(item, keys)


def normalize_special_floats(entry):
    """Coerce the specific value fields that should use the canonical
    SPECIAL_FLOAT_STRINGS formatting to floats, so they are written and shown in
    that form even when stored as bare integers. Scoped to exactly:

    * ScaledNetworkValue : calibration.points[].value, .mappedValue
    * DCSBallRotation    : calibration x/y/z.points[].value, .mappedValue
      * PushButton         : buttons[].pushValue, .releaseValue
      * Switch             : positions[].argumentValue
      * Axis               : argumentMin, argumentMax

    ID fields and everything else are left untouched. Mutates and returns
    `entry`."""
    _coerce_keys(entry, ("argumentMin", "argumentMax"))
    _coerce_keys_in_list(entry.get("buttons"), ("pushValue", "releaseValue"))
    _coerce_keys_in_list(entry.get("positions"), ("argumentValue",))
    calibration = entry.get("calibration")
    if isinstance(calibration, dict):
        _coerce_keys_in_list(calibration.get("points"), ("value", "mappedValue"))
    for axis_key in BALL_AXIS_DEFAULTS:
        axis_calibration = entry.get(axis_key)
        if isinstance(axis_calibration, dict):
            _coerce_keys_in_list(axis_calibration.get("points"), ("value", "mappedValue"))
    return entry


def cast_numbers_to_strings(value):
    """Recursively convert every numeric value (int/float) to its string form,
    walking dicts and lists. Booleans and None are left untouched so flags such
    as isExportedEveryFrame keep their type. Used on save so the written file
    stores all numbers as strings. Floats are formatted by format_float so the
    canonical axis values keep their one-decimal form and all other floats are
    limited to three decimal places."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return format_float(value)
    if isinstance(value, dict):
        return {key: cast_numbers_to_strings(item) for key, item in value.items()}
    if isinstance(value, list):
        return [cast_numbers_to_strings(item) for item in value]
    return value


# Interface files: a new interface is saved as "DCS.<module>.hif.json" by default.
INTERFACE_FILE_EXTENSION = ".hif.json"


INTERFACE_FILE_PREFIX = "DCS."


HELIOS_FILE_PREFIX = "Helios."


INTERFACE_FILE_PREFIXES = (INTERFACE_FILE_PREFIX, HELIOS_FILE_PREFIX)


INTERFACE_FILE_TYPES = [("Helios interface files", "*.hif *.hif.json *.json"), ("All files", "*.*")]   # Open


INTERFACE_SAVE_FILE_TYPES = [("Helios interface files", "*.hif.json"), ("JSON files", "*.json"), ("All files", "*.*")]                             # Save


def interface_file_name(module_name, prefix=None):
    """The default file name of a new interface: "DCS.<module>.hif.json" (module MyJet ->
    "DCS.MyJet.hif.json"), with the characters Windows does not allow in file names replaced
    by "_"; "" when the module is blank.  `prefix` ("DCS." or "Helios.") replaces the default
    first part of the name."""
    module_name = re.sub(r'[<>:"/\\|?*]', "_", (module_name or "").strip())
    prefix = prefix or INTERFACE_FILE_PREFIX
    return f"{prefix}{module_name}{INTERFACE_FILE_EXTENSION}" if module_name else ""


def with_interface_extension(path):
    """End an interface file path with ".hif.json": "DCS.P-51D" / "DCS.P-51D.json" /
    "DCS.P-51D.hif" -> "DCS.P-51D.hif.json"; a path already ending ".hif.json" is unchanged."""
    lower = path.lower()
    if lower.endswith(".hif.json"):
        return path
    if lower.endswith(".json"):
        path = path[:-len(".json")]
    elif lower.endswith(".hif"):
        path = path[:-len(".hif")]
    return path + INTERFACE_FILE_EXTENSION


def swap_interface_prefix(file_name, prefix):
    """Change the first part of an interface file name to `prefix` ("DCS." or "Helios."):
    "DCS.MyJet.hif.json" -> "Helios.MyJet.hif.json" and back.  A name that starts with neither
    gets the prefix put in front.  "" stays ""."""
    if not file_name:
        return ""
    for known_prefix in INTERFACE_FILE_PREFIXES:
        if file_name.lower().startswith(known_prefix.lower()):
            file_name = file_name[len(known_prefix):]
            break
    return prefix + file_name



class HeliosEditor(JsonControlsTab, ReferenceDataTab, AircraftDataTab, TextEditorTab, ProfileTab,
                   TkinterDnD.Tk if TkinterDnD else tk.Tk):
    """Main window of the Helios Interface Editor: profile documents, header, menus and the five tabs."""

    # ---- Find
    FIND_ALL_COLUMNS = (("deviceType", "Device Type", 150), ("arg", "Arg", 80), ("name", "Name", 240),
                        ("deviceId", "Device ID", 90), ("actionId", "Action ID", 90))

    def __init__(self):
        """Build the main window: session state (open documents, undo history, clipboard, Table
        / Viewport tab state), theme and styles, menus, the document tab bar, header and
        tabs, then start with one empty profile."""
        super().__init__()
        self._last_saved_star_image = tk.PhotoImage(master=self, width=13, height=13)
        star_pixels = (
            "......#......",
            "......#......",
            ".....###.....",
            ".....###.....",
            "#############",
            ".###########.",
            "..#########..",
            "...#######...",
            "....#####....",
            "...##...##...",
            "..##.....##..",
            ".##.......##.",
            ".............",
        )
        for y, row in enumerate(star_pixels):
            for x, pixel in enumerate(row):
                if pixel == "#":
                    self._last_saved_star_image.put("#ffd24a", (x, y))
        # The colour scheme saved last time (Options > Color Scheme), applied before anything is built.
        self.editor_settings = load_editor_settings()
        saved_theme = self.editor_settings.get("color_scheme")
        self._saved_theme_name = saved_theme if saved_theme in THEMES else "default"
        apply_theme(THEMES[self._saved_theme_name])
        self.title("Helios Interface Editor")
        self._set_window_icon()
        self.configure(bg=DARK_BG)

        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        startup_scale = 0.8  # Open 20% smaller than the previous default size.
        base_width = max(900, (screen_width * 33) // 80)
        base_height = max(700, (screen_height * 3) // 4)
        window_width = int(base_width * startup_scale)
        window_height = int(base_height * startup_scale)
        position_x = max(0, (screen_width - window_width) // 2)
        position_y = max(0, (screen_height - window_height) // 2)
        self.geometry(f"{window_width}x{window_height}+{position_x}+{position_y}")
        self.state("normal")

        self._data = {
            "source": "User", "version": "Initial", "commit": "", "type": "DCS",
            "name": "", "module": "", "vehicles": [], "functions": []
        }
        self._documents = []
        self._document_tab_bars = []
        self._active_document_index = 0
        self._clipboard_functions = []
        self._clipboard_type = None
        self._undo_stack = []
        self._redo_stack = []
        self._current_file = None
        # Active save / Full View ordering: "deviceaction" or "devicename".
        self._sort_method = "devicename"
        # Remember the device of the most recently added entry so the next Add
        # dialog can pre-fill the same device name + id.
        self._last_added_device = ""
        self._last_added_device_id = ""
        self._last_added_function = None
        self._last_saved_function = None
        self._next_saved_session_index = 1
        self._next_created_session_index = 1
        self._trees = {}        # heliosType -> Treeview
        self._tab_count_labels = {}   # heliosType -> per-tab count Label
        self._sort_column_by_type = {}     # heliosType -> (col, reverse)
        self._theme_name = self._saved_theme_name
        # Options > Color Scheme's choice: one variable for the whole session (the menu is rebuilt
        # on every switch, the variable is not).
        self._theme_choice = tk.StringVar(master=self, value=self._theme_name)
        self._header_frame = None
        self._text_editor = None
        self._text_editor_frame = None
        self._text_editor_state = None
        self._pending_saved_editor_syncs = {}
        self._last_main_tab_label = None
        self._text_editor_menu_options = None
        # Baseline used to detect unsaved changes (set after the UI is built).
        self._clean_signature = None

        # Table tab: the panel, and its rows while the tabs are being rebuilt
        # (switching light / dark mode destroys and recreates every tab).
        self._command_table_panel = None
        self._command_table_state = None
        # Old References / Mismatched tabs (the old table's rows survive rebuilds the same way).
        self._old_reference_panel = None
        self._old_reference_state = None
        self._mismatched_panel = None
        self._reference_comparison_pending = False  # a comparison is queued for when the window is idle
        # Viewport tab: the calls found by Table ▸ Generate… (kept here so a tab
        # rebuild does not lose them).
        self._viewport_panel = None
        self._viewport_calls = []           # [(viewport text, file path)]
        self._source_panel = None
        self._source_rows = []              # Source tab rows of the last Generate
        self._source_file_variables = {}    # file path -> [(variable name, value text)] (Source tab)
        self._function_return_types = {}    # element function -> return classes (Build Device type)
        self._element_details = {}          # element name -> position count / step (Build Device)
        self._discovered_devices = {}       # device name -> device # text, from Generate (Build Device box)
        # Find results window (one at a time; replaced on every Find).
        self._find_all_window = None
        # Table tab "Added" check: keys of every id combination in the profile, built on
        # demand and thrown away whenever the profile changes (see _refresh_all).
        self._added_match_keys = None

        self._setup_styles()
        # The Argument Logger keeps its data for the whole session; its tab and Logger menu
        # are drawn by _build_tabs / _build_menu.
        self._logger_generating_reference = False   # set while the logger generates the table
        self._argument_logger = ArgumentLoggerPanel(self)
        self._build_menu()
        self._build_header()
        self._build_tabs()
        self._refresh_all()

        if DND_FILES is not None:
            self.drop_target_register(DND_FILES)
            self.dnd_bind("<<Drop>>", self._on_file_drop)

        # Closing the window (the X button) goes through the same unsaved-change
        # prompt as the application's close handler.
        self.protocol("WM_DELETE_WINDOW", self._on_exit)
        # The freshly-opened, empty profile is the initial clean baseline.
        self._mark_clean()
        self._documents.append(self._make_document_record(replace_on_open=True))
        self._render_document_tabs()
        self._autosave_started = False          # starts when a JSON is loaded or its first entry is made

    def _build_document_tabs(self, parent):
        """Add a profile-tab strip below the toolbar in a JSON subtab."""
        tab_bar = tk.Frame(parent, bg=PANEL_BG, height=34)
        tab_bar.pack(fill="x", padx=8, pady=(0, 4))
        tab_bar.pack_propagate(False)
        self._document_tab_bars.append(tab_bar)

    def _make_document_record(self, data=None, current_file=None, clean_signature=None,
                              replace_on_open=False):
        """Snapshot of one document for the document tabs: its profile data, file path, saved-
        state signature, sort method, last added / saved functions, session counters and
        undo history. `replace_on_open` marks the clean automatic Untitled placeholder; explicit
        New documents are not marked for replacement."""
        return {
            "data": copy.deepcopy(self._data if data is None else data),
            "current_file": current_file,
            "clean_signature": (self._clean_signature if clean_signature is None
                                 else clean_signature),
            "sort_method": self._sort_method,
            "last_added_device": self._last_added_device,
            "last_added_device_id": self._last_added_device_id,
            "last_added_function": copy.deepcopy(self._last_added_function),
            "last_saved_function": copy.deepcopy(self._last_saved_function),
            "next_saved_session_index": self._next_saved_session_index,
            "next_created_session_index": self._next_created_session_index,
            "undo_stack": copy.deepcopy(self._undo_stack),
            "redo_stack": copy.deepcopy(self._redo_stack),
            "replace_on_open": replace_on_open,
        }

    def _capture_active_document(self):
        """Store the active document's current state into its record (called before switching,
        opening, creating or closing a document)."""
        if not self._documents:
            return
        self._sync_header_to_data()
        current_document = self._documents[self._active_document_index]
        self._documents[self._active_document_index] = self._make_document_record(
            current_file=self._current_file,
            replace_on_open=current_document.get("replace_on_open", False))

    def _is_replaceable_auto_untitled(self):
        """Whether the sole document is an untouched automatic Untitled placeholder."""
        if len(self._documents) != 1 or self._active_document_index != 0:
            return False
        document = self._documents[0]
        return (document.get("replace_on_open", False)
                and document.get("current_file") is None
                and not self._document_is_dirty(0))

    def _restore_document(self, index):
        """Make document `index` the active one: load its stored state into the editor and
        refresh every view."""
        document = self._documents[index]
        self._active_document_index = index
        self._data = copy.deepcopy(document["data"])
        self._current_file = document["current_file"]
        self._clean_signature = document["clean_signature"]
        self._sort_method = document["sort_method"]
        sort_var = getattr(self, "_sort_method_var", None)
        if sort_var is not None:
            sort_var.set(self._sort_method)
        self._last_added_device = document["last_added_device"]
        self._last_added_device_id = document["last_added_device_id"]
        self._last_added_function = copy.deepcopy(document["last_added_function"])
        self._last_saved_function = copy.deepcopy(document["last_saved_function"])
        self._next_saved_session_index = document["next_saved_session_index"]
        self._next_created_session_index = document["next_created_session_index"]
        self._undo_stack = copy.deepcopy(document.get("undo_stack", []))
        self._redo_stack = copy.deepcopy(document.get("redo_stack", []))
        self._sync_data_to_header()
        self._refresh_all()
        self._update_window_title()
        self._render_document_tabs()
        self._select_text_document_of_active_json()

    def _update_active_file_path(self):
        """Show the active JSON file's full path (drive letter to file name) in the Active File
        Path bar; empty for a document that has no file yet."""
        path_variable = getattr(self, "_active_file_path_var", None)
        if path_variable is not None:
            path_variable.set(os.path.abspath(self._current_file) if getattr(self, "_current_file", None) else "")

    def _update_window_title(self):
        """Show the active document's file name (or 'Untitled') in the window title."""
        self._update_active_file_path()
        if self._current_file:
            self.title(f"Helios Interface Editor — {os.path.basename(self._current_file)}")
        else:
            self.title("Helios Interface Editor — Untitled")

    def _stored_document_signature(self, document):
        """Signature of a stored (inactive) document's data.  Stored data never changes -
        a document record is replaced as a whole when it is captured - so the JSON
        signature is worked out once and kept in the record ("data_signature").
        Before, every redraw of the document tab bar re-serialised every document."""
        data_signature = document.get("data_signature")
        if data_signature is None:
            data_signature = self._document_signature(document["data"])
            document["data_signature"] = data_signature
        return data_signature

    def _document_label(self, document, index):
        """Text for a document tab: the file name (or "Untitled n"), plus " *" when it has
        unsaved changes.  The active document is checked against the live profile."""
        if document["current_file"]:
            label = os.path.basename(document["current_file"])
        else:
            untitled_number = sum(
                1 for open_document in self._documents[:index + 1]
                if not open_document["current_file"])
            label = "Untitled" if untitled_number == 1 else f"Untitled {untitled_number}"
        if self._document_is_dirty(index):
            label += " *"
        return label

    @staticmethod
    def _document_signature(data):
        """Text fingerprint of a profile (JSON with private fields removed) used to tell
        whether it differs from its saved state."""
        try:
            return json.dumps(strip_private_fields(data), sort_keys=True)
        except Exception:
            return repr(data)

    def _render_document_tab(self, tab_bar, index, document):
        """One document's tab (label and close button) in a tab strip."""
        active = index == self._active_document_index
        tab_frame = tk.Frame(tab_bar, bg=PANEL_BG if active else MID_BG, highlightthickness=1,
                             highlightbackground=ACCENT if active else BORDER)
        tab_frame.pack(side="left", padx=(6 if index == 0 else 2, 0), pady=4)
        label = tk.Button(tab_frame, text=self._document_label(document, index),
                          bg=PANEL_BG if active else MID_BG, fg=ACCENT if active else TEXT_PRI,
                          activebackground=PANEL_BG, activeforeground=ACCENT, relief="flat", bd=0, padx=10, pady=2,
                          font=FONT_UI, command=lambda item=document: self._select_document(item))
        label.pack(side="left")
        close = tk.Button(tab_frame, text="x", bg=tab_frame.cget("bg"), fg=TEXT_SEC,
                          activebackground=tab_frame.cget("bg"), activeforeground=ERROR,
                          relief="flat", bd=0, padx=5, pady=2, font=FONT_UI,
                          command=lambda item=document: self._close_document(item))
        close.pack(side="left")
        close.bind("<ButtonRelease-1>", lambda event, item=document: self._close_document_from_tab(event, item))
        for widget in (tab_frame, label):
            widget.bind("<ButtonPress-1>", lambda event, tab_index=index: self._start_document_drag(tab_index))
            widget.bind("<B1-Motion>", self._drag_document)
            widget.bind("<ButtonRelease-1>",
                        lambda event, source_bar=tab_bar: self._finish_document_drag(event, source_bar))

    def _render_document_tabs(self):
        """Redraw the shared document list in every JSON subtab's tab strip."""
        for tab_bar in getattr(self, "_document_tab_bars", ()):
            if not tab_bar.winfo_exists():
                continue
            for child in tab_bar.winfo_children():
                child.destroy()
            for index, document in enumerate(self._documents):
                self._render_document_tab(tab_bar, index, document)

    def _close_document_from_tab(self, event, document):
        """Close from the tab's x button without routing its click through drag handling."""
        widget = event.widget
        if 0 <= event.x < widget.winfo_width() and 0 <= event.y < widget.winfo_height():
            self._close_document(document)
        return "break"

    def _document_index(self, document):
        """Position of a document record in the open-document list, or None."""
        for index, item in enumerate(self._documents):
            if item is document:
                return index
        return None

    def _select_document(self, document):
        """Document tab clicked: store the current document and switch to the clicked one."""
        index = self._document_index(document)
        if index is None:
            return
        if index == self._active_document_index:
            return
        self._capture_active_document()
        self._restore_document(index)

    def _start_document_drag(self, index):
        """Mouse pressed on a document tab: remember which tab may be dragged."""
        self._dragged_document_index = index
        self._document_drag_moved = False

    def _drag_document(self, _event):
        """Mouse moved with the button down: note that this is a drag, not a click."""
        self._document_drag_moved = True

    def _move_document(self, index, target):
        """Move a document from position index to position target, keeping the active document
        active, and redraw the tab bar."""
        if index == target:
            return
        document = self._documents.pop(index)
        self._documents.insert(target, document)
        if self._active_document_index == index:
            self._active_document_index = target
        elif index < self._active_document_index <= target:
            self._active_document_index -= 1
        elif target <= self._active_document_index < index:
            self._active_document_index += 1
        self._render_document_tabs()

    def _finish_document_drag(self, _event, tab_bar):
        """Mouse released: when the tab was dragged, drop it at the position under the pointer."""
        index = getattr(self, "_dragged_document_index", None)
        if index is None or index >= len(self._documents):
            return
        if not getattr(self, "_document_drag_moved", False):
            self._dragged_document_index = None
            return
        pointer_x = tab_bar.winfo_pointerx()
        target = index
        for candidate, tab in enumerate(tab_bar.winfo_children()):
            midpoint = tab.winfo_rootx() + tab.winfo_width() / 2
            if pointer_x < midpoint:
                target = candidate
                break
            target = candidate
        self._dragged_document_index = target
        self._move_document(index, target)
        self._dragged_document_index = None

    def _document_is_dirty(self, index):
        """True when document `index` has unsaved changes (the active one is compared
        live; stored ones use their cached signature)."""
        if index == self._active_document_index:
            return self._has_unsaved_changes()
        document = self._documents[index]
        return document["clean_signature"] != self._stored_document_signature(document)

    def _close_document(self, document):
        """Close a document (asking first when it has unsaved changes); closing the last one
        leaves a new empty document."""
        index = self._document_index(document)
        if index is None:
            return
        if self._document_is_dirty(index):
            if not messagebox.askyesno(
                    "Close File", "This file has unsaved changes.\n\nClose it anyway?",
                    parent=self):
                return
        self._capture_active_document()
        self._documents.pop(index)
        if not self._documents:
            self._reset_to_new_profile()
            self._mark_clean()
            self._documents.append(self._make_document_record(replace_on_open=True))
            self._active_document_index = 0
            self._restore_document(0)
        else:
            if index < self._active_document_index:
                self._active_document_index -= 1
            elif index == self._active_document_index:
                self._active_document_index = min(index, len(self._documents) - 1)
            self._restore_document(self._active_document_index)
        self._render_document_tabs()

    # ---- window icon
    def _set_window_icon(self):
        """Use Helios.ico for the title bar / taskbar instead of the default Tk
        feather. `default=` applies it to this window and every dialog opened
        afterwards. Silently keeps the default icon if the file isn't found
        (e.g. Helios.ico wasn't kept next to the script)."""
        if sys.platform == "win32":                 # lets the taskbar show this program's own icon
            try:
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("HeliosInterfaceEditor")
            except Exception:
                pass
        icon_path = find_app_icon()
        if not icon_path:
            return
        try:
            self.iconbitmap(default=icon_path)
        except Exception:
            try:
                self.iconbitmap(icon_path)
            except Exception:
                pass

    # ---- styles
    def _setup_styles(self):
        """Configure the ttk styles (notebook tabs, tables, scrollbars, combo boxes) for the
        current colour theme."""
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TNotebook",        background=DARK_BG, borderwidth=0)
        style.configure("TNotebook.Tab",    background=MID_BG,  foreground=TEXT_SEC,
                        font=FONT_UI, padding=[10, 6], borderwidth=1)   # 10: all 15 tabs fit ~1400 px
        style.map("TNotebook.Tab",
                  background=[("selected", ROW_SELECTED), ("active", ROW_EVEN)],
                  foreground=[("selected", ROW_SELECTED_TEXT)],
                  font=[("selected", FONT_HEAD)],
                  borderwidth=[("selected", 2)])
        style.configure("Treeview",         background=ROW_ODD, fieldbackground=ROW_ODD,
                        foreground=TEXT_PRI, font=FONT_MONO, rowheight=24, borderwidth=0)
        style.configure("Treeview.Heading", background=PANEL_BG, foreground=TEXT_HEAD,
                        font=FONT_HEAD, relief="flat")
        style.map("Treeview",
                  background=[("selected", ROW_SELECTED)],
                  foreground=[("selected", ROW_SELECTED_TEXT)])
        style.configure("Vertical.TScrollbar", background=MID_BG, troughcolor=DARK_BG,
                        arrowcolor=TEXT_SEC, borderwidth=0)
        style.configure("Dark.TCombobox", fieldbackground=MID_BG, background=MID_BG,
                        foreground=TEXT_PRI, arrowcolor=TEXT_PRI, bordercolor=BORDER,
                        lightcolor=MID_BG, darkcolor=MID_BG, selectbackground=MID_BG,
                        selectforeground=TEXT_PRI)
        style.map("Dark.TCombobox",
                  fieldbackground=[("readonly", MID_BG)],
                  background=[("readonly", MID_BG)],
                  foreground=[("readonly", TEXT_PRI)])
        self.option_add("*TCombobox*Listbox.background", MID_BG)
        self.option_add("*TCombobox*Listbox.foreground", TEXT_PRI)
        self.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.option_add("*TCombobox*Listbox.selectForeground", "white")
        # ttk widgets used by the Argument Logger tab and its windows.
        style.configure("TFrame", background=PANEL_BG)
        style.configure("TLabel", background=PANEL_BG, foreground=TEXT_PRI, font=FONT_UI)
        style.configure("TLabelframe", background=PANEL_BG, bordercolor=BORDER,
                        lightcolor=PANEL_BG, darkcolor=PANEL_BG)
        style.configure("TLabelframe.Label", background=PANEL_BG, foreground=TEXT_HEAD, font=FONT_UI)
        style.configure("TButton", background=MID_BG, foreground=TEXT_PRI, bordercolor=BORDER,
                        lightcolor=MID_BG, darkcolor=MID_BG, font=FONT_UI, padding=[8, 3])
        style.map("TButton", background=[("active", ROW_EVEN), ("pressed", ROW_SELECTED)],
                  foreground=[("pressed", ROW_SELECTED_TEXT)])
        style.configure("TEntry", fieldbackground=MID_BG, foreground=TEXT_PRI, bordercolor=BORDER,
                        lightcolor=MID_BG, darkcolor=MID_BG, insertcolor=TEXT_PRI)
        # Table, tab and scroll bar borders in the scheme's colours too.
        style.configure("Treeview", bordercolor=BORDER, lightcolor=ROW_ODD, darkcolor=ROW_ODD)
        style.configure("TNotebook", bordercolor=BORDER, lightcolor=PANEL_BG, darkcolor=PANEL_BG)
        style.configure("TNotebook.Tab", bordercolor=BORDER, lightcolor=ROW_EVEN, darkcolor=ROW_EVEN)
        style.configure("Main.TNotebook", background=DARK_BG, borderwidth=0)
        style.configure("Main.TNotebook.Tab", background=MID_BG, foreground=TEXT_PRI,
                        font=FONT_HEAD, padding=[14, 8], borderwidth=1,
                        bordercolor=ACCENT2, lightcolor=ACCENT2, darkcolor=ACCENT2)
        style.map("Main.TNotebook.Tab",
                  background=[("selected", ROW_SELECTED), ("active", ROW_EVEN)],
                  foreground=[("selected", ROW_SELECTED_TEXT)])
        # Scroll bars in the scheme's colours (both directions, every part of them).
        for scrollbar_style in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
            style.configure(scrollbar_style, background=MID_BG, troughcolor=DARK_BG,
                            bordercolor=BORDER, lightcolor=MID_BG, darkcolor=MID_BG,
                            arrowcolor=TEXT_SEC, gripcount=0, borderwidth=0)
            style.map(scrollbar_style, background=[("active", ROW_EVEN), ("pressed", ROW_SELECTED)],
                      arrowcolor=[("active", TEXT_PRI)])

    # ---- menu
    def _build_menu(self):
        """Build the menu bar: Profile (new, edit, save, package, monitor removal - interface
        and reference table together), JSON (new, open, save, save as), Options
        (colour scheme), Table (generate, load, load additional viewports, save, save as) and
        Logger (the Argument Logger tab). The Text Editor menu is attached when its tab is built."""
        menu_bar = tk.Menu(self, bg=MID_BG, fg=TEXT_PRI, activebackground=ACCENT,
                           activeforeground=DARK_BG, relief="flat", font=FONT_UI)
        self.configure(menu=menu_bar)
        previous_menu_bar = getattr(self, "_menu_bar", None)
        self._menu_bar = menu_bar
        if previous_menu_bar is not None:
            previous_menu_bar.destroy()
        # Profile menu (left-most): the interface and its reference table handled together.
        profile_menu = tk.Menu(menu_bar, tearoff=0, bg=MID_BG, fg=TEXT_PRI,
                               activebackground=ACCENT, activeforeground=DARK_BG, font=FONT_UI)
        menu_bar.add_cascade(label="Profile", menu=profile_menu)
        profile_menu.add_command(label="New",  command=self._profile_new,  accelerator="Ctrl+N")
        profile_menu.add_command(label="Open", command=self._profile_edit, accelerator="Ctrl+O")
        profile_menu.add_command(label="Save", command=self._profile_save, accelerator="Ctrl+S")
        profile_menu.add_command(label="Package", command=self._profile_package, accelerator="Ctrl+P")
        profile_menu.add_command(label="Monitor Removal", command=self._profile_monitor_removal,
                                 accelerator="Ctrl+M")
        profile_menu.add_command(label="Check Bindings", command=self._profile_check_bindings,
                                 accelerator="Ctrl+B")
        profile_menu.add_command(label="Open Profile", command=self._profile_open_profile, accelerator="Ctrl+D")
        profile_menu.add_command(label="Reset", command=self._profile_reset, accelerator="Ctrl+R")

        file_menu = tk.Menu(menu_bar, tearoff=0, bg=MID_BG, fg=TEXT_PRI,
                            activebackground=ACCENT, activeforeground=DARK_BG, font=FONT_UI)
        menu_bar.add_cascade(label="JSON", menu=file_menu)
        file_menu.add_command(label="New",        command=self._new)
        file_menu.add_command(label="Open…",      command=self._open)
        file_menu.add_command(label="Save",       command=self._save)
        file_menu.add_command(label="Save As…",   command=self._save_as)
        file_menu.add_command(label="Save As Helios Type…", command=self._save_as_helios_type)
        file_menu.add_command(label="Save As DCS Type…",    command=self._save_as_dcs_type)
        file_menu.add_command(label="Restore…",   command=self._restore_version)
        file_menu.add_separator()
        file_menu.add_command(label="View Devices…", command=self._show_device_viewer)
        options_menu = tk.Menu(menu_bar, tearoff=0, bg=MID_BG, fg=TEXT_PRI,
                             activebackground=ACCENT, activeforeground=DARK_BG, font=FONT_UI)
        self._options_menu = options_menu
        theme_menu = tk.Menu(options_menu, tearoff=0, bg=MID_BG, fg=TEXT_PRI,
                             activebackground=ACCENT, activeforeground=DARK_BG, font=FONT_UI)
        self._theme_choice.set(self._theme_name)
        for theme_name, theme_label in THEME_MENU_LABELS:
            # The switch rebuilds the menu bar, so it runs once this menu has closed: rebuilding
            # a menu from inside its own click can crash Tk on Windows.
            theme_menu.add_radiobutton(label=theme_label, value=theme_name, variable=self._theme_choice,
                                       selectcolor=TEXT_PRI,
                                       command=lambda chosen=theme_name: self.after(50, self._set_theme, chosen))
        options_menu.add_cascade(label="Color Scheme", menu=theme_menu)

        # Table menu: two drop-downs.
        #   Current Reference ▸ Generate / Load / Save / Save As   -> the Reference tab
        #   Old Reference     ▸ Load / Save / Save As              -> the Old References tab
        menu_options = dict(tearoff=0, bg=MID_BG, fg=TEXT_PRI, activebackground=ACCENT,
                            activeforeground=DARK_BG, font=FONT_UI)
        self._text_editor_menu_options = menu_options
        table_menu = tk.Menu(menu_bar, **menu_options)
        menu_bar.add_cascade(label="Reference Data", menu=table_menu)
        current_reference_menu = tk.Menu(table_menu, **menu_options)
        table_menu.add_cascade(label="Current Reference", menu=current_reference_menu)
        current_reference_menu.add_command(label="Generate…", accelerator="Ctrl+G",
                                           command=lambda: self._run_table_action("generate_table"))
        current_reference_menu.add_command(label="Load…", command=lambda: self._run_table_action("load_table"))
        current_reference_menu.add_command(label="Load additional viewports…", command=self.load_additional_viewports)
        current_reference_menu.add_command(label="Save", command=lambda: self._run_table_action("save_table"))
        current_reference_menu.add_command(label="Save As…", command=lambda: self._run_table_action("save_table_as"))
        old_reference_menu = tk.Menu(table_menu, **menu_options)
        table_menu.add_cascade(label="Old Reference", menu=old_reference_menu)
        old_reference_menu.add_command(label="Load…",
                                       command=lambda: self._run_table_action("load_table", OLD_REFERENCE_ROLE))
        old_reference_menu.add_command(label="Save",
                                       command=lambda: self._run_table_action("save_table", OLD_REFERENCE_ROLE))
        old_reference_menu.add_command(label="Save As…",
                                       command=lambda: self._run_table_action("save_table_as", OLD_REFERENCE_ROLE))

        # Logger menu: the Argument Logger tab's commands.
        self._argument_logger.build_menu(menu_bar, menu_options)

        self.bind_all("<Control-n>", lambda event: self._route_text_editor_shortcut(
            event, "new_document", fallback=self._profile_new))
        self.bind_all("<Control-s>", lambda event: self._route_text_editor_shortcut(
            event, "save_current", fallback=self._profile_save))
        self.bind_all("<Control-p>", lambda event: self._profile_package())
        self.bind_all("<Control-m>", lambda event: self._profile_monitor_removal())
        self.bind_all("<Control-b>", lambda event: self._profile_check_bindings())
        self.bind_all("<Control-r>", lambda event: self._profile_reset())
        self.bind_all("<Control-d>", lambda event: self._profile_open_profile())
        # Ctrl+D also deletes the next character in a text box: replace that so only the dialog opens
        for text_box_class in ("Text", "Entry", "TEntry", "Spinbox", "TSpinbox", "TCombobox"):
            self.bind_class(text_box_class, "<Control-d>", lambda event: (self._profile_open_profile(), "break")[1])
        self.bind_all("<Control-o>", lambda event: self._route_text_editor_shortcut(
            event, "open_files", fallback=self._profile_edit))
        self.bind_all("<Control-z>", lambda event: self._route_text_editor_shortcut(
            event, "_undo_current", fallback=self._undo))
        self.bind_all("<Control-x>", lambda event: self._route_text_editor_shortcut(
            event, "_cut", fallback=self._cut_selected_functions))
        self.bind_all("<Control-g>", lambda event: self._run_table_action("generate_table"))
        self.bind_all("<Control-c>", lambda event: self._route_text_editor_shortcut(
            event, "_text_event", "<<Copy>>", fallback=self._copy_selected_functions))
        self.bind_all("<Control-v>", lambda event: self._route_text_editor_shortcut(
            event, "_text_event", "<<Paste>>", fallback=self._paste_functions))
        self.bind_all("<Control-y>", lambda event: self._route_text_editor_shortcut(
            event, "_redo_current", fallback=self._redo))
        self.bind_all("<Control-Shift-s>", lambda event: self._route_text_editor_shortcut(
            event, "save_current_as"))
        self.bind_all("<Control-w>", lambda event: self._route_text_editor_shortcut(
            event, "close_current"))
        self.bind_all("<Control-a>", lambda event: self._route_text_editor_shortcut(
            event, "_select_all"))
        self.bind_all("<Control-f>", lambda event: self._route_text_editor_shortcut(
            event, "show_find"))
        self.bind_all("<F3>", lambda event: self._route_text_editor_shortcut(
            event, "_find_next"))
        self.bind_all("<Control-Tab>", lambda event: self._route_text_editor_shortcut(
            event, "_next_tab"))
        self.bind_all("<Control-Shift-Tab>", lambda event: self._route_text_editor_shortcut(
            event, "_previous_tab"))

    def _set_theme(self, name):
        """Switch the colour scheme and rebuild the chrome so every widget picks
        up the new palette. Field values and the active tab are preserved."""
        if name == self._theme_name:
            return
        self._sync_header_to_data()
        visible_main_tab_label = self._main_notebook.tab(self._main_notebook.select(), "text")
        visible_tab_label = self._visible_tab_label()   # reselected after the rebuild
        if self._text_editor is not None:
            self._text_editor_state = self._text_editor.export_state()

        self._theme_name = name
        apply_theme(THEMES.get(name, DEFAULT_THEME))
        self.save_editor_setting("color_scheme", name)        # remembered between runs

        self.configure(bg=DARK_BG)
        self._setup_styles()
        self._build_menu()

        # Rebuild header + tabs against the new palette.
        if self._header_frame is not None:
            self._header_frame.destroy()
        if self._command_table_panel is not None:
            self._command_table_state = self._command_table_panel.export_state()
        if self._old_reference_panel is not None:
            self._old_reference_state = self._old_reference_panel.export_state()
        self._main_notebook.destroy()
        self._text_editor = None
        self._text_editor_frame = None
        self._build_header()
        self._build_tabs()
        self._sync_data_to_header()
        self._refresh_all()
        self._argument_logger.refresh_colors()
        if visible_tab_label:
            self._last_main_tab_label = visible_main_tab_label
            self._select_tab_by_label(visible_tab_label, visible_main_tab_label)

    # ---- header
    def _build_header(self):
        """Build the header: profile fields (source, version, commit, type, module, vehicles),
        the generated name, max id and device counters, and the search strip (Find, Find
        All, Set Descriptions)."""
        header = tk.Frame(self, bg=PANEL_BG, pady=10)
        header.pack(fill="x", padx=0, pady=0)
        self._header_frame = header

        tk.Label(header, text="HELIOS INTERFACE EDITOR", bg=PANEL_BG, fg=ACCENT,
                 font=("Segoe UI", 13, "bold")).grid(row=0, column=0, columnspan=3,
                                                     sticky="w", padx=16, pady=(0, 8))

        self._header_vars = {}

        fields = [
            ("Source",  "source",  12),
            ("Version", "version", 10),
            ("Commit",  "commit",  12),
            ("Type",    "type",    12),
            ("Module",  "module",  14),
            ("Vehicles (comma-sep)", "vehicles_str", 20),
        ]
        grid_column = 0
        for label, key, width in fields:
            tk.Label(header, text=label, bg=PANEL_BG, fg=TEXT_SEC, font=FONT_UI
                     ).grid(row=1, column=grid_column, sticky="w", padx=(12, 2))
            var = tk.StringVar()
            entry = tk.Entry(header, textvariable=var, width=width, bg=MID_BG, fg=TEXT_PRI,
                             insertbackground=TEXT_PRI, relief="flat", font=FONT_MONO,
                             highlightthickness=1, highlightcolor=ACCENT, highlightbackground=BORDER)
            entry.grid(row=2, column=grid_column, sticky="ew", padx=(12, 2), pady=2)
            self._header_vars[key] = var
            grid_column += 1

        # Name (read-only derived)
        tk.Label(header, text="Name (auto)", bg=PANEL_BG, fg=TEXT_SEC, font=FONT_UI
                 ).grid(row=1, column=grid_column, sticky="w", padx=(12, 2))
        self._name_label = tk.Label(header, text="", bg=MID_BG, fg=WARN, font=FONT_MONO,
                                  width=22, anchor="w", relief="flat", padx=4)
        self._name_label.grid(row=2, column=grid_column, sticky="ew", padx=(12, 2), pady=2)
        grid_column += 1

        # Max ID
        tk.Label(header, text="Max id used", bg=PANEL_BG, fg=TEXT_SEC, font=FONT_UI
                 ).grid(row=1, column=grid_column, sticky="w", padx=(16, 2))
        self._max_id_label = tk.Label(header, text="0", bg=MID_BG, fg=SUCCESS, font=("Consolas", 13, "bold"),
                                    width=8, anchor="center", relief="flat", padx=4)
        self._max_id_label.grid(row=2, column=grid_column, padx=(16, 12), pady=2)
        grid_column += 1

        # Total devices (all types combined)
        tk.Label(header, text="Total devices", bg=PANEL_BG, fg=TEXT_SEC, font=FONT_UI
                 ).grid(row=1, column=grid_column, sticky="w", padx=(16, 2))
        self._total_count_label = tk.Label(header, text="0", bg=MID_BG, fg=ACCENT,
                                         font=("Consolas", 13, "bold"),
                                         width=8, anchor="center", relief="flat", padx=4)
        self._total_count_label.grid(row=2, column=grid_column, padx=(16, 12), pady=2)

        # Active File Path: where the active JSON file was loaded from / saved to, above Type.
        if getattr(self, "_active_file_path_var", None) is None:
            self._active_file_path_var = tk.StringVar(master=self)
        path_frame = tk.Frame(header, bg=PANEL_BG)
        path_frame.grid(row=0, column=3, columnspan=11, sticky="w", padx=(12, 2), pady=(0, 8))
        tk.Label(path_frame, text="Active File Path:", bg=PANEL_BG, fg=TEXT_SEC,
                 font=FONT_UI).pack(side="left", padx=(0, 4))
        tk.Label(path_frame, textvariable=self._active_file_path_var, bg=PANEL_BG, fg=TEXT_PRI,
                 font=FONT_MONO, anchor="w").pack(side="left")
        self._update_active_file_path()

        # Traces
        for key in ("type", "module"):
            self._header_vars[key].trace_add("write", self._update_name)

        # Search strip — find a function by name/device/id and jump to its tab.
        search_frame = tk.Frame(header, bg=PANEL_BG)
        search_frame.grid(row=3, column=0, columnspan=15, sticky="w", padx=12, pady=(8, 0))

        tk.Label(search_frame, text="🔍  Search", bg=PANEL_BG, fg=TEXT_SEC,
                 font=FONT_UI).pack(side="left", padx=(0, 6))

        self._search_var = tk.StringVar()
        search_entry = tk.Entry(search_frame, textvariable=self._search_var, width=36,
                                bg=MID_BG, fg=TEXT_PRI, insertbackground=TEXT_PRI,
                                relief="flat", font=FONT_MONO, highlightthickness=1,
                                highlightcolor=ACCENT, highlightbackground=BORDER)
        search_entry.pack(side="left")
        search_entry.bind("<Return>", lambda event: self._find_all())

        # Find (Enter too): every function and table row matching the search box, listed in
        # one results window (see _find_all).
        tk.Button(search_frame, text="Find", bg=ACCENT, fg=DARK_BG, font=FONT_HEAD,
                  relief="flat", padx=14, pady=3, cursor="hand2",
                  command=self._find_all).pack(side="left", padx=(6, 0))

        self._search_status = tk.Label(search_frame, text="", bg=PANEL_BG, fg=TEXT_SEC,
                                       font=FONT_UI)
        self._search_status.pack(side="left", padx=(10, 0))

        # Global action: stamp a standard description onto every function based
        # on its helios type (ScaledNetworkValue is intentionally left blank).
        tk.Button(search_frame, text="🏷  Set Descriptions", bg=ACCENT2, fg=DARK_BG,
                  font=FONT_HEAD, relief="flat", padx=14, pady=3, cursor="hand2",
                  command=self._apply_descriptions).pack(side="left", padx=(24, 0))

        # Populate
        self._header_vars["source"].set(self._data.get("source", "User"))

    # ---- search
    def _function_matches_query(self, function, query):
        """True when `query` (already lowercased) appears in any searchable
        field of `function`: name, device, description, export id, the
        prettified name/device, or the primary device/action ids."""
        haystack = [
            str(function.get("name", "")),
            str(function.get("device", "")),
            str(function.get("description", "")),
            prettify_label(function.get("name", "")),
            prettify_label(function.get("device", "")),
            str(get_primary_device_id(function)),
            str(get_primary_action_id(function)),
        ]
        for export in function.get("exports", []):
            haystack.append(str(export.get("id", "")))
        return any(query in field.lower() for field in haystack)

    def _find_all(self):
        """Find button (and Enter in the search box): every function (of every device type) that matches the
        search box - the same fields Find looks at (_function_matches_query) - and every
        row of the Reference, Old References, Mismatched, Viewport and Source tables (the
        Source tab's current table and each file's variables) containing the text, listed in
        a results window.  One pass over the functions and one over each
        table: O(functions + table rows)."""
        query = self._search_var.get().strip().lower()
        if not query:
            self._search_status.configure(text="Type something to find", fg=ERROR)
            return
        matching_functions = [(function_index, function)
                              for function_index, function in enumerate(self._data["functions"])
                              if self._function_matches_query(function, query)]
        matching_table_rows = self._find_in_tables(query)
        match_count = len(matching_functions) + len(matching_table_rows)
        self._search_status.configure(text=f"{match_count} match{'' if match_count == 1 else 'es'}",
                                      fg=SUCCESS if match_count else ERROR)
        self._show_find_all_results(query, matching_functions, matching_table_rows)

    @staticmethod
    def _find_all_row(function):
        """The five cells shown for one function: device type, arg, name, device id, action id."""
        helios_type = function.get("heliosType", "")
        device_id, action_id = best_effort_ids(function)
        return (TAB_LABELS.get(helios_type, helios_type.split(".")[-1]),
                str(first_export(function).get("id", "")),
                str(function.get("name", "")),
                device_id,
                action_id)

    def _show_find_all_results(self, query, matching_functions, matching_table_rows=()):
        """Open (or replace) the Find window: matching functions first, then matching
        table rows.  Double-click a row to jump to it (the function in its tab, or the row in
        its table)."""
        if self._find_all_window is not None and self._find_all_window.winfo_exists():
            self._find_all_window.destroy()      # recreated so it uses the current theme
        results_window = tk.Toplevel(self)
        self._find_all_window = results_window
        results_window.title(f"Find - '{query}'  ({len(matching_functions) + len(matching_table_rows)} found)")
        results_window.configure(bg=PANEL_BG)
        window_width, window_height = 760, 420
        position_x, position_y = centered_position_on_parent(self, window_width, window_height)
        results_window.geometry(f"{window_width}x{window_height}+{position_x}+{position_y}")
        results_view = self._build_find_results_view(results_window)
        for row_number, (function_index, function) in enumerate(matching_functions):
            results_view.insert("", "end", iid=str(function_index), values=self._find_all_row(function),
                                tags=("even" if row_number % 2 == 0 else "odd",))
        table_row_targets = {}                          # result row id -> (tab label, table view, row id)
        for row_number, (tab_label, table_view, table_row_id, cells) in enumerate(
                matching_table_rows, start=len(matching_functions)):
            result_row_id = results_view.insert("", "end", values=cells,
                                                tags=("even" if row_number % 2 == 0 else "odd",))
            table_row_targets[result_row_id] = (tab_label, table_view, table_row_id)

        def jump_to_selected_result(_event=None):
            """Double-click / Enter on a Find result."""
            self._jump_to_find_result(results_view, table_row_targets)

        results_view.bind("<Double-1>", jump_to_selected_result)
        results_view.bind("<Return>", jump_to_selected_result)
        tk.Label(results_window, text="Double-click a row to jump to it", bg=PANEL_BG, fg=TEXT_SEC,
                 font=FONT_UI).pack(side="left", padx=10, pady=(0, 8))

    def _build_find_results_view(self, results_window):
        """The empty results table (with its scroll bar) inside the Find window."""
        results_container = tk.Frame(results_window, bg=PANEL_BG)
        results_container.pack(fill="both", expand=True, padx=8, pady=8)
        vertical_scrollbar = ttk.Scrollbar(results_container, orient="vertical")
        column_ids = [column_id for column_id, _label, _width in self.FIND_ALL_COLUMNS]
        results_view = ttk.Treeview(results_container, columns=column_ids, show="headings",
                                    selectmode="browse", yscrollcommand=vertical_scrollbar.set)
        vertical_scrollbar.configure(command=results_view.yview)
        for column_id, column_label, column_width in self.FIND_ALL_COLUMNS:
            centered = column_id in ("arg", "deviceId", "actionId")
            results_view.heading(column_id, text=column_label, anchor="center" if centered else "w")
            results_view.column(column_id, width=column_width, minwidth=50, stretch=True,
                                anchor="center" if centered else "w")
        results_view.tag_configure("even", background=ROW_EVEN)
        results_view.tag_configure("odd", background=ROW_ODD)
        vertical_scrollbar.pack(side="right", fill="y")
        results_view.pack(side="left", fill="both", expand=True)
        return results_view

    def _jump_to_find_result(self, results_view, table_row_targets):
        """Show the selected Find result: that function in its tab, or that table row in its table."""
        selected_ids = results_view.selection()
        if not selected_ids:
            return
        if selected_ids[0] in table_row_targets:
            self._jump_to_table_row(*table_row_targets[selected_ids[0]])
            return
        function_index = int(selected_ids[0])
        if function_index >= len(self._data["functions"]):
            return                              # the profile changed since Find
        helios_type = self._data["functions"][function_index].get("heliosType", "")
        if helios_type not in TAB_LABELS:
            return                              # a type without its own tab
        self._select_tab(helios_type)
        self._select_function(helios_type, function_index)

    def _update_name(self, *_):
        """Show the profile name.  A name the file already has is never changed (opening and
        saving leave the "name" field as it was).  Only a profile with no name yet (a new one)
        gets '<type> <module>', which follows the type and module while it is being typed."""
        stored_name = self._data.get("name", "")
        profile_type = self._header_vars["type"].get().strip()
        module = self._header_vars["module"].get().strip()
        # A name that is empty, or only the Type ("DCS": made while the Module was still blank), is an
        # automatic one and follows the Type and Module - "DCS F-16C" once the F-16C folder is loaded.
        if (not stored_name or stored_name == getattr(self, "_last_auto_name", None)
                or stored_name == profile_type):
            stored_name = f"{profile_type} {module}".strip()
            self._data["name"] = stored_name
            self._last_auto_name = stored_name
        self._name_label.configure(text=stored_name)

    def _sync_header_to_data(self):
        """Copy the header fields into the profile data (vehicles split on commas)."""
        for key in ("source", "version", "commit", "type", "module"):
            self._data[key] = self._header_vars[key].get().strip()
        vehicles_str = self._header_vars["vehicles_str"].get().strip()
        self._data["vehicles"] = [vehicle.strip() for vehicle in vehicles_str.split(",") if vehicle.strip()]
        self._update_name(None)
        self._update_max_id()

    def _sync_data_to_header(self):
        """Show the active profile's header values (source, version, commit, type, module,
        vehicles) in the header fields, e.g. after opening a file or switching documents."""
        self._last_auto_name = None      # a name this profile already has is kept as it is
        for key in ("source", "version", "commit", "type", "module"):
            self._header_vars[key].set(self._data.get(key, ""))
        self._header_vars["vehicles_str"].set(", ".join(self._data.get("vehicles", [])))
        self._update_name()
        self._update_max_id()

    def _update_max_id(self):
        """Show "Max id used": the highest of the devices' Export IDs(Arg) and the Reference
        table's Arg # (the table works out its highest Arg # while it refreshes, so this
        costs one pass over the devices only)."""
        highest = max_id(self._data.get("functions", []))
        reference_panel = getattr(self, "_command_table_panel", None)
        if reference_panel is not None:
            highest = max(highest, reference_panel.highest_arg_number)
        max_id_label = getattr(self, "_max_id_label", None)
        if max_id_label is not None and max_id_label.winfo_exists():
            max_id_label.configure(text=str(highest))

    # ---- tabs
    def _build_tabs(self):
        """Build the main tabs and their sub tabs (each tab is built by its own module):
             Devices           one sub tab per Helios type, then Collisions and Full View
             Tables            Current Data, Old References, Mismatched, Viewport, Source
             Argument Logger   the Change Tracker's sub tabs (see ArgumentLoggerPanel)
             Text Editor       embedded multi-document text editor
        The Reference / Old References tables and the viewport list keep their contents
        when the tabs are rebuilt (theme switch)."""
        self._document_tab_bars = []
        self._main_notebook = ttk.Notebook(self, style="Main.TNotebook")
        self._main_notebook.pack(fill="both", expand=True, padx=0, pady=0)
        self._trees = {}
        self._tab_count_labels = {}
        self._full_view_texts = []
        self._sort_method_var = tk.StringVar(master=self, value=self._sort_method)
        self._build_json_controls_tab()
        self._build_reference_data_tab()
        self._build_aircraft_data_tab()
        self._build_text_editor_tab()
        self._build_profile_tab()
        self._menu_bar.add_cascade(label="Options", menu=self._options_menu)

        # Auto-refresh Collisions / Full View whenever they become the visible tab
        # (a change of main tab can reveal them too, so all three notebooks report changes).
        for notebook in (self._main_notebook, self._devices_notebook, self._tables_notebook):
            notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)
        self._render_document_tabs()
        try:
            self._last_main_tab_label = self._main_notebook.tab(
                self._main_notebook.select(), "text")
        except tk.TclError:
            self._last_main_tab_label = ""

    def _sub_notebooks(self):
        """(main tab label, its sub notebook) for the main tabs that hold sub tabs."""
        return ((DEVICES_TAB_LABEL, getattr(self, "_devices_notebook", None)),
                (TABLES_TAB_LABEL, getattr(self, "_tables_notebook", None)))

    def _select_tab_by_label(self, tab_label, main_tab_label=None):
        """Bring the tab called tab_label to the front: a main tab, or a sub tab (its main
        tab is selected as well).  Returns True when the tab was found."""
        for main_label, sub_notebook in self._sub_notebooks():
            if main_tab_label is not None and main_label != main_tab_label:
                continue
            sub_index = self._tab_index_by_label(sub_notebook, tab_label)
            if sub_index is not None:
                self._select_tab_by_label(main_label)
                sub_notebook.select(sub_index)
                return True
        main_index = self._tab_index_by_label(self._main_notebook, tab_label)
        if main_index is not None:
            self._main_notebook.select(main_index)
            return True
        return False

    @staticmethod
    def _tab_index_by_label(notebook, tab_label):
        """The index of the tab with this text in a notebook (None when there is none, or no notebook)."""
        if notebook is None:
            return None
        for tab_index in range(notebook.index("end")):
            if notebook.tab(tab_index, "text") == tab_label:
                return tab_index
        return None

    def _refresh_all(self):
        """Bring every view up to date after the profile changed.  The device tabs are
        filled from a single pass over the profile.  Full View (serialises the whole
        profile) and Collisions (draws a widget per collision) are only rebuilt when they
        are the visible tab; otherwise _on_tab_changed rebuilds them when they are opened."""
        self._added_match_keys = None          # the profile may have changed: rebuild on demand
        entries_by_type, latest_by_type = self._entries_and_latest_by_type()
        for helios_type in HELIOS_TYPES:
            self._refresh_tab(helios_type, entries_by_type[helios_type], latest_by_type.get(helios_type))
        visible_tab = self._visible_tab_label()
        if visible_tab == FULL_VIEW_TAB_LABEL:
            self._refresh_full_view()
        elif visible_tab == COLLISIONS_TAB_LABEL:
            self._refresh_collisions()
        self._update_max_id()
        self._update_total_count()
        if self._data.get("functions") and not getattr(self, "_autosave_started", True):
            self._start_autosave()             # a JSON with entries (loaded, or its first entry made)
        if getattr(self, "_command_table_panel", None) is not None:
            self._command_table_panel.refresh_status()     # Added column / green rows
        if getattr(self, "_old_reference_panel", None) is not None:
            self._old_reference_panel.refresh_status()
        if getattr(self, "_argument_logger", None) is not None:
            self._argument_logger._render_grouped()
            self._argument_logger.refresh_interface_state()
        self._schedule_json_to_text()                  # live sync: the Text Editor copy follows

    # ---- unsaved-change tracking
    def _compute_state_signature(self):
        """Serialise the current profile (header + functions, private bookkeeping
        fields stripped) so it can be compared against the last clean state to
        detect unsaved changes."""
        if getattr(self, "_header_vars", None):
            self._sync_header_to_data()
        try:
            return json.dumps(strip_private_fields(self._data), sort_keys=True)
        except Exception:
            return repr(self._data)

    def _mark_clean(self):
        """Record the current state as the saved baseline (call after new / open
        / save)."""
        self._clean_signature = self._compute_state_signature()
        if self._documents:
            self._documents[self._active_document_index]["clean_signature"] = self._clean_signature
            self._render_document_tabs()

    def _has_unsaved_changes(self):
        """True when the active profile differs from its last saved state."""
        return self._compute_state_signature() != getattr(self, "_clean_signature", None)

    def _ask_save_interface(self, title="Unsaved Interface Changes"):
        """The active interface has unsaved changes and something is about to replace or close
        it: ask Save first? (Yes saves it, No goes on without saving, Cancel stops).  Returns
        True to go on, False when cancelled or when the save did not happen."""
        if not self._has_unsaved_changes():
            return True
        name = os.path.basename(self._current_file) if self._current_file else "The new interface"
        answer = messagebox.askyesnocancel(
            title, f"{name} has unsaved changes.\n\nSave them first?", parent=self)
        if answer is None:
            return False
        if answer:
            self._save()
            return not self._has_unsaved_changes()
        return True

    def _on_exit(self):
        """Quit: the Table tab asks about its unsaved changes first, then one prompt
        covers every open document with unsaved changes."""
        if self._text_editor is not None and not self._text_editor.confirm_exit():
            return
        for reference_panel in (self._command_table_panel, self._old_reference_panel):
            if reference_panel is not None and not reference_panel.confirm_discard_changes(title="Exit"):
                return
        self._capture_active_document()
        if any(self._document_is_dirty(index) for index in range(len(self._documents))):
            proceed = messagebox.askyesno(
                "Exit",
                "One or more open files have unsaved changes.\n\nExit anyway?",
                parent=self)
            if not proceed:
                return
        self._argument_logger.close()
        self.destroy()

    def _on_tab_changed(self, _event=None):
        """Auto-refresh the Collisions / Full View tabs whenever
        they are brought to the front so they always reflect the current
        profile; the first time the Argument Logger tab is opened it checks its
        Export.lua hook."""
        try:
            main_label = self._main_notebook.tab(self._main_notebook.select(), "text")
        except tk.TclError:
            main_label = ""
        previous_main_label = self._last_main_tab_label
        self._last_main_tab_label = main_label
        if {previous_main_label, main_label} == {DEVICES_TAB_LABEL, TEXT_EDITOR_TAB_LABEL}:
            self._sync_saved_editor_changes()
        current = self._visible_tab_label()
        if current == COLLISIONS_TAB_LABEL:
            self._refresh_collisions()
        elif current == FULL_VIEW_TAB_LABEL:
            self._refresh_full_view()
        elif current == ARGUMENT_LOGGING_TAB_LABEL:
            self._argument_logger.on_shown()   # checks the Export.lua hook the first time
        elif current == PROFILE_TAB_LABEL and getattr(self, "_explorer_profile_path", None):
            if os.path.isfile(self._explorer_profile_path):       # the open interface may have changed
                self._load_profile_explorer(self._explorer_profile_path, select_tab=False, quiet=True)

    def apply_generated_header(self, aircraft_folder_name):
        """Called by Generate: make sure the header has a Type (DCS when blank) and a Module (the
        aircraft folder's name when blank), so the Name field - built from Type and Module - is
        filled in.  A Type, Module or Name the interface already has is left as it is."""
        self._sync_header_to_data()
        if not self._header_vars["type"].get().strip():
            self._header_vars["type"].set("DCS")
        if not self._header_vars["module"].get().strip() and aircraft_folder_name:
            self._header_vars["module"].set(aircraft_folder_name)
        self._sync_header_to_data()          # _update_name fills the Name from Type and Module

    def apply_generated_vehicles(self, vehicle_names):
        """Called by Generate: put the vehicles found (make_flyable calls of entry.lua) in the
        header's Vehicles field, comma separated.  A profile opened from a file keeps the
        Vehicles of its file: the file's values win over the generator's."""
        if not vehicle_names:
            return
        self._sync_header_to_data()
        if self._current_file and self._data.get("vehicles"):
            return
        self._data["vehicles"] = list(vehicle_names)
        self._header_vars["vehicles_str"].set(", ".join(vehicle_names))

    def save_editor_setting(self, key, value):
        """Remember one setting between runs (see load_editor_settings)."""
        self.editor_settings[key] = value
        settings_path = editor_settings_path()
        try:
            os.makedirs(os.path.dirname(settings_path), exist_ok=True)
            with open(settings_path, "w", encoding="utf-8") as settings_file:
                json.dump(self.editor_settings, settings_file, indent=4)
        except OSError as error:
            messagebox.showwarning(
                "Settings Not Saved",
                f"The setting could not be saved to:\n{settings_path}\n\n{error}",
                parent=self)

    # ---- file ops
    @staticmethod
    def _is_helios_interface_path(path):
        """True for a file named Helios.<name>.hif.json or DCS.<name>.hif.json."""
        name = os.path.basename(path).casefold()
        suffix = ".hif.json"
        for prefix in ("helios.", "dcs."):
            if name.startswith(prefix):
                return name.endswith(suffix) and bool(name[len(prefix):-len(suffix)])
        return False

    def _ask_yes_no_within_main_window(self, title, prompt):
        """A Yes / No question shown centred over the main window; True for Yes."""
        self.update_idletasks()
        parent_width = max(1, self.winfo_width())
        parent_height = max(1, self.winfo_height())
        dialog = tk.Toplevel(self)
        dialog.withdraw()
        dialog.transient(self)
        dialog.title(title)
        dialog.configure(bg=PANEL_BG)
        dialog.resizable(False, False)

        tk.Label(
            dialog,
            text=prompt,
            bg=PANEL_BG,
            fg=TEXT_PRI,
            font=FONT_UI,
            justify="left",
            wraplength=max(180, min(560, parent_width - 100)),
        ).pack(fill="x", padx=18, pady=(18, 12))

        result = {"answer": False}

        def finish(answer):
            """Store the answer and close the question."""
            result["answer"] = answer
            dialog.destroy()

        buttons = tk.Frame(dialog, bg=PANEL_BG)
        buttons.pack(fill="x", padx=18, pady=(0, 16))
        tk.Button(
            buttons,
            text="No",
            bg=MID_BG,
            fg=TEXT_SEC,
            activebackground=MID_BG,
            activeforeground=TEXT_PRI,
            relief="flat",
            padx=18,
            pady=5,
            command=lambda: finish(False),
        ).pack(side="right")
        yes_button = tk.Button(
            buttons,
            text="Yes",
            bg=ACCENT,
            fg=DARK_BG,
            activebackground=ACCENT,
            activeforeground=DARK_BG,
            relief="flat",
            padx=18,
            pady=5,
            command=lambda: finish(True),
        )
        yes_button.pack(side="right", padx=(0, 8))
        dialog.protocol("WM_DELETE_WINDOW", lambda: finish(False))
        dialog.bind("<Escape>", lambda _event: finish(False))
        dialog.bind("<Return>", lambda _event: finish(True))
        dialog.update_idletasks()

        margin = 24
        width = min(dialog.winfo_reqwidth(), max(1, parent_width - 2 * margin))
        height = min(dialog.winfo_reqheight(), max(1, parent_height - 2 * margin))
        position_x = self.winfo_rootx() + (parent_width - width) // 2
        position_y = self.winfo_rooty() + (parent_height - height) // 2
        dialog.geometry(f"{width}x{height}+{position_x}+{position_y}")
        dialog.deiconify()
        dialog.grab_set()
        yes_button.focus_set()
        self.wait_window(dialog)
        return result["answer"]

    def _new(self):
        """JSON > New: store the active document, add a new empty profile (source User, type DCS,
        no functions) as its own document tab, show it, and take it as the saved baseline so an
        untouched new document is not reported as unsaved. Reuse the clean automatic Untitled
        placeholder when possible."""
        self._capture_active_document()
        if self._is_replaceable_auto_untitled():
            self._documents[0]["replace_on_open"] = False
            self._mark_clean()
            return
        blank_data = {
            "source": "User", "version": "Initial", "commit": "", "type": "DCS",
            "name": "", "module": "", "vehicles": [], "functions": []
        }
        document = self._make_document_record(
            data=blank_data,
            current_file=None,
            clean_signature=self._document_signature(blank_data))
        document.update({
            "last_added_device": "",
            "last_added_device_id": "",
            "last_added_function": None,
            "last_saved_function": None,
            "next_saved_session_index": 1,
            "next_created_session_index": 1,
            "undo_stack": [],
            "redo_stack": [],
        })
        self._documents.append(document)
        self._restore_document(len(self._documents) - 1)
        # The header fills in the profile name ("DCS") when the document is shown, so the
        # blank document is only complete now: take it as the saved baseline (like Open
        # does) so an untouched new document is not reported as having unsaved changes.
        self._mark_clean()

    def _reset_to_new_profile(self):
        """Start a fresh, empty profile without prompting (the caller has
        already confirmed, e.g. the import-into-a-new-profile path)."""
        self._data = {"source": "User", "version": "Initial", "commit": "", "type": "DCS",
                      "name": "", "module": "", "vehicles": [], "functions": []}
        self._current_file = None
        self._last_added_device = ""
        self._last_added_device_id = ""
        self._last_added_function = None
        self._last_saved_function = None
        self._next_saved_session_index = 1
        self._next_created_session_index = 1
        self._undo_stack = []
        self._redo_stack = []
        self._update_window_title()
        self._sync_data_to_header()
        if self._documents:
            self._capture_active_document()
            self._render_document_tabs()

    def _open(self):
        r"""JSON > Open: choose a JSON profile and open it in a new document tab.  The dialog
        opens in Documents\Helios\Interfaces\HeliosInterfaces (default_interface_folder,
        created when missing) - the same folder Save starts in.  Returns True when a file was
        chosen."""
        path = filedialog.askopenfilename(
            title="Open Interface",
            filetypes=INTERFACE_FILE_TYPES,
            initialdir=default_interface_folder(),
            parent=self)
        if path and self._open_path(path):
            self._text_editor.open_path(path)           # also loaded into the Text Editor
        return bool(path)

    def _on_file_drop(self, event):
        """JSON files dropped on the window (drag and drop): open each in its own document tab."""
        paths = self.tk.splitlist(event.data)
        json_paths = [path for path in paths if path.lower().endswith(".json")]
        if not json_paths:
            messagebox.showerror("Open Failed", "Drop one or more JSON files.", parent=self)
            return
        for path in json_paths:
            if self._open_path(path):
                self._text_editor.open_path(path)       # also loaded into the Text Editor

    def _open_path(self, path):
        """Open a profile file as a new document tab: numeric text turned back into numbers,
        action-id keys normalised, missing vehicles / functions lists added, functions sorted
        by device and action id; the file becomes the saved baseline.  An untouched automatic
        Untitled document is replaced rather than retained. Errors are shown."""
        path_key = self._sync_path_key(path)
        reopen_index = next((index for index, document in enumerate(self._documents)
                             if document.get("current_file")
                             and self._sync_path_key(document.get("current_file")) == path_key), None)
        if reopen_index is not None and not self._confirm_reopen_dirty_document(path, reopen_index):
            return False
        try:
            loaded = self._read_profile_file(path)
            self._capture_active_document()
            document = self._make_opened_document(loaded, path)
            document_index = self._place_opened_document(document, reopen_index)
            self._restore_document(document_index)
            self._start_autosave()               # a loaded JSON starts autosaving (even one with no entries yet)
            # Auto-sort loaded items by device id then action id before display.
            self._sort_functions()
            self._refresh_all()
            # A just-opened profile is the new clean baseline.
            self._mark_clean()
            return True
        except Exception as error:
            messagebox.showerror("Open Failed", str(error), parent=self)
            return False

    def _confirm_reopen_dirty_document(self, path, reopen_index) -> bool:
        """The file is already open: opening it again reloads it from disk, which would overwrite
        unsaved changes made in that tab, so ask whether to save them first.  False = do not open."""
        self._capture_active_document()
        if not self._document_is_dirty(reopen_index):
            return True
        self._select_document(self._documents[reopen_index])
        answer = messagebox.askyesnocancel(
            "Unsaved Interface Changes",
            f"{os.path.basename(path)} is already open and has unsaved changes. Opening it again "
            "replaces them with the file on disk.\n\nSave them first?", parent=self)
        if answer is None:
            return False
        if answer:
            self._save()
            if self._has_unsaved_changes():
                return False
        return True

    @staticmethod
    def _read_profile_file(path):
        """The profile JSON in a file, with numeric text cast back to numbers, action-id keys
        normalised and the vehicles / functions lists present."""
        with open(path, "r", encoding="utf-8") as handle:
            loaded = json.load(handle)
        loaded = cast_strings_to_numbers(loaded)
        loaded = normalize_action_id_keys(loaded)
        if "vehicles" not in loaded:
            loaded["vehicles"] = []
        if "functions" not in loaded:
            loaded["functions"] = []
        for function in loaded["functions"]:
            if isinstance(function, dict) and function.get("heliosType") == DCS_LEADER + "ScaledNetworkValue":
                # Opening a file: a Scaled Network Value with no "exposeunscaledvalue" gets false; a value the
                # file has (true or false) is never changed.
                if "exposeunscaledvalue" not in function:
                    function["exposeunscaledvalue"] = False
        return loaded

    def _make_opened_document(self, loaded, path):
        """A fresh document record for a profile just read from path."""
        document = self._make_document_record(
            data=loaded,
            current_file=path,
            clean_signature=self._document_signature(loaded))
        document.update({
            "last_added_device": "",
            "last_added_device_id": "",
            "last_added_function": None,
            "last_saved_function": None,
            "next_created_session_index": 1,
            "undo_stack": [],
            "redo_stack": [],
        })
        return document

    def _place_opened_document(self, document, reopen_index) -> int:
        """Put the document where it belongs (replacing the one reopened, or an untouched automatic
        Untitled one, else appended); returns its index."""
        replace_placeholder = self._is_replaceable_auto_untitled()
        if reopen_index is not None:
            self._documents[reopen_index] = document
            return reopen_index
        if replace_placeholder:
            self._documents[self._active_document_index] = document
            return self._active_document_index
        self._documents.append(document)
        return len(self._documents) - 1

    def _save(self):
        """JSON > Save: ask for the sort order and save to the current file (Save As when there
        is none)."""
        if not self._current_file:
            self._save_as()
            return
        method = self._ask_save_sort_method()
        if method is None:
            return
        self._set_sort_method(method)
        self._write(self._current_file)

    # ---- Autosave and Restore
    def _start_autosave(self):
        """Begin autosaving (once): called when a JSON is loaded and when the first entry of a JSON
        is made.  The first autosave is one AUTOSAVE_INTERVAL_MS later, then repeats."""
        if getattr(self, "_autosave_started", False):
            return
        self._autosave_started = True
        try:
            self.after(AUTOSAVE_INTERVAL_MS, self._autosave_tick)
        except tk.TclError:
            pass

    def _autosave_tick(self):
        """Every AUTOSAVE_INTERVAL_MS: write each open file that has changed since it was last
        written (see _autosave_all).  Nothing is asked or shown; a failure waits for the next
        pass."""
        try:
            self._autosave_all()
        except Exception:
            pass
        try:
            self.after(AUTOSAVE_INTERVAL_MS, self._autosave_tick)
        except tk.TclError:
            pass

    def _autosave_all(self):
        """Autosave the JSON documents, the reference tables and the Text Editor files that already
        have a file of their own.  A new JSON with entries (no file yet) is first written to its
        default name in the interfaces folder (see _autosave_new_active_document)."""
        self._autosave_new_active_document()
        json_paths = set()
        for index, document in enumerate(self._documents):
            # (the active document is read live, so nothing is captured here)
            path = self._current_file if index == self._active_document_index else document.get("current_file")
            if path:
                json_paths.add(self._sync_path_key(path))
                self._autosave_json_document(index)
        for reference_panel in (self._command_table_panel, self._old_reference_panel):
            if reference_panel is not None and reference_panel.winfo_exists():
                reference_panel.autosave()
        if self._text_editor is not None:
            # A file open as JSON is saved by the JSON autosave above, never by the Text Editor's.
            self._text_editor.autosave_saved_documents(skip_path_keys=json_paths, path_key=self._sync_path_key)

    def _autosave_new_active_document(self):
        """The active JSON has entries but has never been saved: create its file, named
        "<Type>.<Module>.hif.json" in Documents\\Helios\\Interfaces\\HeliosInterfaces, then it is
        autosaved like any other.  Nothing is done when it has no Module (no name), or when a file
        of that name already exists (it is never overwritten; use Save As)."""
        if self._current_file or not self._data.get("functions"):
            return
        self._sync_header_to_data()
        module = self._header_vars["module"].get().strip()
        profile_type = self._header_vars["type"].get().strip()
        folder = default_interface_folder()
        file_name = interface_file_name(module, profile_type + "." if profile_type else None)
        if not (module and folder and file_name):
            return
        path = os.path.join(folder, file_name)
        if os.path.exists(path):
            return
        self._current_file = path
        self._documents[self._active_document_index]["current_file"] = path
        if not self._autosave_json_document(self._active_document_index, force=True):
            self._current_file = None
            self._documents[self._active_document_index]["current_file"] = None
            return
        self._update_window_title()
        self._render_document_tabs()

    def _autosave_path(self, index):
        """The file document `index` is written to, or "" when it has none (or its folder is missing)."""
        document = self._documents[index]
        path = self._current_file if index == self._active_document_index else document["current_file"]
        return path if path and os.path.isdir(os.path.dirname(path) or ".") else ""

    def _autosave_json_document(self, index, force=False):
        """Write document `index` to its file when it has unsaved changes.  Returns True when written.
        Silent: no sort-order, collision or "Saved" prompts (the sort order in use is kept)."""
        if not force and not self._document_is_dirty(index):
            return False
        document = self._documents[index]
        active = index == self._active_document_index
        path = self._autosave_path(index)
        if not path:
            return False
        try:
            payload = self._build_save_payload(
                data=None if active else document["data"],
                sort_method=self._sort_method if active else document.get("sort_method"))
            text = json.dumps(payload, indent=2)
            write_file_atomically(path, text)
        except Exception:
            return False
        add_history_version(path, text)
        if active:
            self._mark_clean()
            self._pending_saved_editor_syncs[self._sync_path_key(path)] = {
                "source": "json", "path": path, "content": text}
            self._sync_saved_editor_changes()
        else:
            document["clean_signature"] = self._stored_document_signature(document)
            self._render_document_tabs()
        return True

    def _restore_version(self):
        """JSON > Restore: choose one of the saved versions of the active JSON from the last hour and
        put it back.  Versions older than an hour are discarded; the state being replaced is
        kept as a version too, so a restore can itself be undone."""
        path = self._current_file
        if not path:
            messagebox.showinfo("Restore", "Save this JSON first.  Versions are kept for files that have "
                                "been saved.", parent=self)
            return
        versions = history_versions(path)
        if not versions:
            messagebox.showinfo("Restore", "No versions of this JSON from the last hour are stored yet.",
                                parent=self)
            return
        chosen_path = self._ask_restore_version(path, versions)
        if chosen_path is None:
            return
        try:
            restored = self._read_profile_file(chosen_path)
        except Exception as error:
            messagebox.showerror("Restore Failed", str(error), parent=self)
            return
        try:                                          # keep what is being replaced
            add_history_version(path, json.dumps(self._build_save_payload(), indent=2))
        except Exception:
            pass
        self._push_undo_state()
        self._data = restored
        self._sync_data_to_header()
        self._sort_functions()
        self._refresh_all()
        saved_payload = self._build_save_payload()
        try:
            text = json.dumps(saved_payload, indent=2)
            write_file_atomically(path, text)
        except OSError as error:
            messagebox.showerror("Restore Failed", f"The file could not be written:\n{error}", parent=self)
            return
        self._mark_clean()
        self._pending_saved_editor_syncs[self._sync_path_key(path)] = {"source": "json", "path": path, "content": text}
        self._sync_saved_editor_changes()
        history_versions(path)                        # discards the versions outside the last hour
        self._update_window_title()

    def _ask_restore_version(self, path, versions):
        """Modal list of the stored versions (time stamp, age, number of functions).  Returns the
        chosen version's file path, or None."""
        dialog = tk.Toplevel(self)
        dialog.transient(self)
        dialog.title("Restore — Choose a Time")
        dialog.configure(bg=DARK_BG)
        dialog.resizable(False, False)
        dialog.grab_set()
        tk.Label(dialog, text=f"Restore {os.path.basename(path)} to its state at:", bg=DARK_BG,
                 fg=TEXT_HEAD, font=FONT_HEAD).pack(anchor="w", padx=18, pady=(16, 6))
        tk.Label(dialog, text="Versions from the last hour.  Older versions are discarded.", bg=DARK_BG,
                 fg=TEXT_SEC, font=FONT_UI).pack(anchor="w", padx=18, pady=(0, 8))
        frame = tk.Frame(dialog, bg=DARK_BG)
        frame.pack(fill="both", expand=True, padx=18)
        scrollbar = ttk.Scrollbar(frame, orient="vertical")
        table = ttk.Treeview(frame, columns=("time", "age", "functions"), show="headings", height=12,
                             selectmode="browse", yscrollcommand=scrollbar.set)
        scrollbar.configure(command=table.yview)
        for column_id, heading, width in (("time", "Time", 150), ("age", "Age", 110), ("functions", "Functions", 90)):
            table.heading(column_id, text=heading, anchor="w")
            table.column(column_id, width=width, anchor="w")
        now = time.time()
        paths_by_item = {}
        for stamp, version_path in versions:
            try:
                with open(version_path, "r", encoding="utf-8") as version_file:
                    function_count = len(json.load(version_file).get("functions", []))
            except (OSError, ValueError, AttributeError):
                function_count = "?"
            minutes, seconds = divmod(int(max(now - stamp, 0)), 60)
            age = f"{minutes} min {seconds:02d} s ago" if minutes else f"{seconds} s ago"
            item = table.insert("", "end", values=(time.strftime("%H:%M:%S", time.localtime(stamp)), age, function_count))
            paths_by_item[item] = version_path
        table.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        first_item = table.get_children()[0]
        table.selection_set(first_item)
        table.focus(first_item)
        result = {"path": None}

        def confirm(_event=None):
            """Restore button: remember the selected version and close."""
            selected = table.selection()
            if selected:
                result["path"] = paths_by_item[selected[0]]
                dialog.destroy()

        table.bind("<Double-1>", confirm)
        buttons = tk.Frame(dialog, bg=DARK_BG)
        buttons.pack(fill="x", padx=18, pady=(12, 16))
        tk.Button(buttons, text="Restore", bg=ACCENT, fg=DARK_BG, font=FONT_HEAD, relief="flat", padx=16, pady=5,
                  cursor="hand2", command=confirm).pack(side="right", padx=(6, 0))
        tk.Button(buttons, text="Cancel", bg=MID_BG, fg=TEXT_SEC, font=FONT_UI, relief="flat", padx=16, pady=5,
                  cursor="hand2", command=dialog.destroy).pack(side="right")
        dialog.update_idletasks()
        position_x, position_y = centered_position_on_parent(self, dialog.winfo_reqwidth(), dialog.winfo_reqheight())
        dialog.geometry(f"+{position_x}+{position_y}")
        self.wait_window(dialog)
        return result["path"]

    def _save_as_helios_type(self):
        """JSON > Save As Helios Type: Save As with the file name starting "Helios."."""
        self._save_as(prefix=HELIOS_FILE_PREFIX)

    def _save_as_dcs_type(self):
        """JSON > Save As DCS Type: Save As with the file name starting "DCS."."""
        self._save_as(prefix=INTERFACE_FILE_PREFIX)

    def _suggested_interface_name(self, prefix):
        """The file name Save As offers: "DCS.<Module>.hif.json" for a new interface, else the current file's name;
        with `prefix` ("DCS." / "Helios.") its first part is swapped for it."""
        type_text = self._header_vars["type"].get().strip()
        type_prefix = prefix or (type_text + "." if type_text else None)        # "<Type>.<Module>.hif.json"
        suggested_name = "" if self._current_file else interface_file_name(self._header_vars["module"].get(), type_prefix)
        initial_file = suggested_name or (os.path.basename(self._current_file) if self._current_file else "")
        return swap_interface_prefix(initial_file, prefix) if prefix else initial_file

    def _interface_save_path(self, path, prefix):
        """The chosen path with its extension: a new interface is saved as <name>.hif.json, any other as .json."""
        if not self._current_file or prefix:
            return with_interface_extension(path)
        return path if path.lower().endswith(".json") else path + ".json"

    def _save_as(self, prefix=None):
        """JSON > Save As: ask for the sort order and a file name, then save.  The dialog opens in
        the profile's own folder, else Documents\\Helios\\Interfaces\\HeliosInterfaces
        (default_interface_folder, created when missing).  A new interface (one without a file)
        is offered the name "DCS.<Module>.hif.json" (interface_file_name) and is always saved with
        ".hif.json" at the end.  With `prefix` ("DCS." / "Helios.", from Save As DCS Type / Helios Type)
        the first part of the offered name is changed to it."""
        method = self._ask_save_sort_method()
        if method is None:
            return
        self._set_sort_method(method)
        path = filedialog.asksaveasfilename(
            title="Save Interface",
            defaultextension=".json",
            filetypes=INTERFACE_SAVE_FILE_TYPES,
            initialdir=dialog_start_folder(self._current_file, default_interface_folder),
            initialfile=self._suggested_interface_name(prefix),
            parent=self)
        if not path:
            return
        path = self._interface_save_path(path, prefix)
        was_new_interface = not self._current_file
        self._current_file = path
        self._write(path, new_interface=was_new_interface)
        self._update_window_title()

    def _set_sort_method(self, method):
        """Switch the active ordering, keep the Full View toggle in sync, and
        re-render the Full View."""
        if method not in SORT_METHODS:
            return
        self._sort_method = method
        var = getattr(self, "_sort_method_var", None)
        if var is not None and var.get() != method:
            var.set(method)
        self._refresh_full_view()

    def _ask_save_sort_method(self):
        """Modal prompt: how should functions be ordered in the saved file?
        Returns the chosen method key, or None if the user cancels."""
        dialog = tk.Toplevel(self)
        dialog.transient(self)
        dialog.title("Save — Sort Order")
        dialog.configure(bg=DARK_BG)
        dialog.resizable(False, False)
        dialog.grab_set()

        tk.Label(dialog, text="Order functions in the saved file by:", bg=DARK_BG,
                 fg=TEXT_HEAD, font=FONT_HEAD).pack(anchor="w", padx=18, pady=(16, 10))

        choice = tk.StringVar(value=self._sort_method)
        for key, (label, _sort_function) in SORT_METHODS.items():
            tk.Radiobutton(dialog, text=label, variable=choice, value=key,
                           bg=DARK_BG, fg=TEXT_PRI, selectcolor=MID_BG,
                           activebackground=DARK_BG, activeforeground=ACCENT,
                           font=FONT_UI, anchor="w").pack(anchor="w", padx=24, pady=2)

        result = {"method": None}

        def confirm():
            """Save button of the sort-order dialog: remember the choice and close."""
            result["method"] = choice.get()
            dialog.destroy()

        buttons = tk.Frame(dialog, bg=DARK_BG)
        buttons.pack(fill="x", padx=18, pady=(14, 16))
        tk.Button(buttons, text="✓  Save", bg=ACCENT, fg=DARK_BG, font=FONT_HEAD,
                  relief="flat", padx=16, pady=5, cursor="hand2",
                  command=confirm).pack(side="right", padx=(6, 0))
        tk.Button(buttons, text="✕  Cancel", bg=MID_BG, fg=TEXT_SEC, font=FONT_UI,
                  relief="flat", padx=16, pady=5, cursor="hand2",
                  command=dialog.destroy).pack(side="right")

        dialog.update_idletasks()
        width, height = dialog.winfo_reqwidth(), dialog.winfo_reqheight()
        position_x, position_y = centered_position_on_parent(self, width, height)
        dialog.geometry(f"+{position_x}+{position_y}")

        self.wait_window(dialog)
        return result["method"]

    def _build_save_payload(self, data=None, sort_method=None):
        """Build the exact dict written to disk on Save: prettified device/name
        labels, functions ordered by the active sort method, and every number
        cast to a string. Shared by the writer and the read-only Full View tab
        so the two always agree.  `data` / `sort_method` build the payload of a stored
        (not active) document, as autosave does."""
        if data is None:
            self._sync_header_to_data()
            data = self._data
        payload = strip_private_fields(copy.deepcopy(data))

        # Prettify the Device and Name of every function on the way out, so the
        # saved file carries the cleaned-up labels (matches what the grid shows).
        # Also coerce the designated value fields (Switch positions, Axis bounds,
        # PushButton push/release values, ScaledNetworkValue calibration points)
        # to floats so the canonical SPECIAL_FLOAT_STRINGS form is applied even
        # when the source stored them as bare integers.
        for function in payload["functions"]:
            function["device"] = prettify_label(function.get("device", ""))
            function["name"] = prettify_label(function.get("name", ""))
            ensure_default_fields(function)
            normalize_special_floats(function)
            normalize_scaled_for_export(function)

        # Order by whichever method is active (device/action, or device-name then
        # name) — the same ordering the Full View shows.
        sort_key = SORT_METHODS.get(sort_method or self._sort_method, SORT_METHODS["deviceaction"])[1]
        payload["functions"] = sorted(payload["functions"], key=sort_key)

        # On save, cast every numeric value to a string throughout the file.
        return cast_numbers_to_strings(payload)

    def _confirm_save_despite_collisions(self) -> bool:
        """True when the profile has no collisions or the person chose to save anyway."""
        groups = self._find_collisions(self._data.get("functions", []))
        if not groups:
            return True
        involved_count = sum(len(group["entries"]) for group in groups)
        return messagebox.askyesno(
            "Collisions Detected",
            f"This profile has {len(groups)} collision"
            f"{'' if len(groups) == 1 else 's'} "
            f"involving {involved_count} function"
            f"{'' if involved_count == 1 else 's'} "
            "(shared Export ID(Arg), or Device ID + Action ID).\n\n"
            "These are listed on the Warnings tab.\n\n"
            "Do you want to proceed with saving anyway?",
            parent=self)

    @staticmethod
    def _new_interface_script_note(path) -> str:
        """Create the .lua script of a new interface; the text telling how that went."""
        try:
            script_path = create_interface_script(path)
        except OSError as script_error:
            return f"\n\nThe script could not be created:\n{script_error}"
        return f"\n\nScript created:\n{script_path}" if script_path else ""

    def _write(self, path, new_interface=False):
        """Write the profile to path in Helios format, first asking whether to continue when
        collisions exist; marks the document saved."""
        if not self._confirm_save_despite_collisions():
            return False
        saved_payload = self._build_save_payload()
        try:
            with open(path, "w", encoding="utf-8") as profile_file:
                json.dump(saved_payload, profile_file, indent=2)
            add_history_version(path, json.dumps(saved_payload, indent=2))     # a version JSON > Restore can offer
            self._mark_clean()                   # a successful save makes the current state the clean baseline
            self._pending_saved_editor_syncs[self._sync_path_key(path)] = {
                "source": "json",
                "path": path,
                "content": json.dumps(saved_payload, indent=2),
            }
            self._sync_saved_editor_changes()    # the Text Editor copy takes the saved file at once
            script_note = self._new_interface_script_note(path) if new_interface else ""
            messagebox.showinfo("Saved", f"File saved:\n{path}{script_note}", parent=self)
        except Exception as error:
            messagebox.showerror("Save Failed", str(error), parent=self)
            return False
        self._offer_recently_added_devices(saved_payload)
        return True


if __name__ == "__main__":
    app = HeliosEditor()
    app.mainloop()
