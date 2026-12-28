"""Aircraft Data tab (Argument Logger) of the Helios Interface Editor."""

import bisect
import glob
import json
import math
import os
import re
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import ttk, messagebox
from typing import NamedTuple, Optional

from Common import (
    ACCENT, APP_DIR, ARGUMENT_LOGGING_TAB_LABEL, BORDER, DARK_BG, DCS_AIRCRAFT_UNDER_INSTALL,
    DCS_PREFERRED_INSTALL_NAME, DCS_PUBLISHER_FOLDER, FONT_HEAD, FONT_UI, MID_BG, PANEL_BG, TEXT_HEAD,
    TEXT_PRI, TEXT_SEC, center_over, chosen_folder_name, documents_folder, import_names,
    register_theme_consumer,
)
(ADDED_ROW_BACKGROUND, ARG_FILE_NAME_WORDS, ARG_VALUE_FIELD_NAMES, COMMAND_TABLE_TAB_LABEL, LOGGER_ORANGE, LuaExecutionContext, LuaFileLocator, SOURCE_FILES_MARKER, SOURCE_FILE_PATHS_KEY, SOURCE_LIST_SEPARATOR, TABLE_COLUMNS, TableRowBuilder, VEHICLE_ENTRY_FILE_NAME, find_aircraft_files, find_flyable_vehicle_names, format_number_text, is_lamps_file, is_lua_number, normalize_id_text, parse_number_or_none, table_row_match_key,) = import_names(
    "Tabs.Reference Data", "ADDED_ROW_BACKGROUND", "ARG_FILE_NAME_WORDS", "ARG_VALUE_FIELD_NAMES",
    "COMMAND_TABLE_TAB_LABEL", "LOGGER_ORANGE", "LuaExecutionContext", "LuaFileLocator",
    "SOURCE_FILES_MARKER", "SOURCE_FILE_PATHS_KEY", "SOURCE_LIST_SEPARATOR", "TABLE_COLUMNS",
    "TableRowBuilder", "VEHICLE_ENTRY_FILE_NAME", "find_aircraft_files", "find_flyable_vehicle_names",
    "format_number_text", "is_lamps_file", "is_lua_number", "normalize_id_text", "parse_number_or_none",
    "table_row_match_key")

register_theme_consumer(globals())


LOGGER_LUA_FILE_NAME = "Argument Logger.lua"            # the DCS exporter, kept next to the editor
LOGGER_CONTROL_FILE_NAME = "Argument Logger.control"   # written by the editor, read by the exporter


def is_logger_hook_line(line):
    """True for a line of Export.lua that is an Argument Logger hook, whatever folder or file path
    it names: it sets HELIOS_ARGUMENT_LOGGER_DIR or runs Argument Logger.lua (or its earlier name,
    ArgumentLogger_For_PythonGUI.lua)."""
    return ("HELIOS_ARGUMENT_LOGGER_DIR" in line or LOGGER_LUA_FILE_NAME in line
            or "ArgumentLogger_For_PythonGUI.lua" in line)


# Argument Logger
# The Argument Logger tab and its Logger menu: follows the log written by the DCS
# exporter Argument Logger.lua (kept next to this editor; its control file
# and Logs folder are in Documents/Helios/Interface Editor) and shows every value DCS passes, with grouping.

# Capture categories written to the control file and read by the Lua exporter.
# (key, label, enabled by default).  The labels are also the names of the
# sub tabs of the Aircraft Data tab.
CAPTURE_OPTIONS = [
    ("ARGS", "Cockpit Arguments", True),
    ("INDICATIONS", "Indications", True),
    ("FLIGHT", "Flight Data", True),
    ("SYSTEMS", "Engine / Systems", True),
    ("SENSORS", "Sensors", True),
    ("DEVICES", "Radio / Device State", True),
    ("COMMANDS", "Commands Received", True),
    ("DRAWARGS", "Draw Arguments", True),
    ("PROBE", "Deep Device Probe", True),
]


# The log line type each capture option produces.
CAPTURE_LINE_TYPES = {
    "ARGS": "argument",
    "INDICATIONS": "indication",
    "FLIGHT": "flight",
    "SYSTEMS": "systems",
    "SENSORS": "sensors",
    "DEVICES": "device",
    "COMMANDS": "command",
    "DRAWARGS": "draw",
    "PROBE": "probe",
}


DATA_TYPES = [(CAPTURE_LINE_TYPES[key], label) for key, label, _default in CAPTURE_OPTIONS]


# The name of each type in the Type columns, e.g. "Cockpit Argument".
TYPE_NAMES = {
    "argument": "Cockpit Argument",
    "indication": "Indication",
    "flight": "Flight Data",
    "systems": "Engine / Systems",
    "sensors": "Sensor",
    "device": "Radio / Device State",
    "command": "Command Received",
    "draw": "Draw Argument",
    "probe": "Deep Device Probe",
}


TRACKER_SUBTABS = [("all", "All")] + DATA_TYPES


INTERVAL_CHOICES = ("0.2", "0.5", "1", "2", "5", "10")


# Fill of the check / radio boxes in the Capture dialog, so the boxes stand out on the dark schemes.
CAPTURE_BOX_COLORS = {"dark": "#04060a", "grayscale": "#0a0a0a"}


# Device getters the exporter reads without the deep probe; any other
# getter in the log came from the deep probe.
SAFE_DEVICE_GETTERS = ("get_frequency", "is_on")


LINE_PREFIXES = [
    ("ARG CHANGE:", "argument"),
    ("ARG Marker", "argument"),
    ("DRAW CHANGE:", "draw"),
    ("DATA CHANGE: [FLIGHT]", "flight"),
    ("DATA REMOVED: [FLIGHT]", "flight"),
    ("DATA CHANGE: [SYSTEMS]", "systems"),
    ("DATA REMOVED: [SYSTEMS]", "systems"),
    ("DATA CHANGE: [SENSORS]", "sensors"),
    ("DATA REMOVED: [SENSORS]", "sensors"),
    ("DEV ", "device"),
    ("CMD IN:", "command"),
    ("[GUI]", "gui"),
]


MAX_MARKER_ROWS = 5000       # GUI Markers rows kept


MAX_ACTIVITY_PER_PARAMETER = 50


NO_PREVIOUS = "—"   # shown when the value was not known before the change


REMOVED = "(removed)"


# Line types whose numbers are formatted by the exporter.
NUMERIC_LINE_TYPES = ("argument", "draw", "flight", "systems", "sensors", "device", "probe", "command")


_NEGATIVE_ZERO = re.compile(r"(?<![\w.])-(0(?:\.0+)?)(?![\d.])")


_DEVICE_LINE = re.compile(r"^DEV (?:CHANGE|REMOVED): Dev \S+ (\S+)")


_CALL = re.compile(r"^(.*?)\(([^,()]*)(?:,\s*(.*))?\)$")


# Table layouts.  (column id, heading, width, stretch)
ARGUMENT_COLUMNS = (
    ("arg", "Arg #", 70, False),
    ("name", "Arg Name", 320, True),
    ("device", "Device", 200, True),
    ("command", "Command", 240, True),
    ("value", "Current Value", 110, False),
    ("difference", "Value Difference", 120, False),
)


INDICATOR_COLUMNS = (
    ("indicator", "Indicator #", 90, False),
    ("name", "Call Name", 320, True),
    ("last", "Last", 200, True),
    ("previous1", "Previous 1", 200, True),
    ("previous2", "Previous 2", 200, True),
)


CHANGE_COLUMNS = (
    ("type", "Type", 150, False),
    ("parameter", "Parameter", 320, True),
    ("previous", "Previous", 190, True),
    ("current", "Current", 190, True),
    ("change", "Change", 90, False),
)


MARKER_COLUMNS = (("message", "Message", 900, True),)


ACTIVITY_COLUMNS = (
    ("type", "Type", 150, False),
    ("parameter", "Parameter", 240, True),
    ("name", "Name", 220, True),
    ("current", "Current Value", 120, False),
    ("previous", "Previous Value", 120, False),
    ("difference", "Value Difference", 120, False),
)


GROUPED_COLUMNS = (
    ("type", "Type", 150, False),
    ("parameter", "Parameter", 200, True),
    ("name", "Name", 280, True),
    ("device", "Device", 180, True),
    ("command", "Command", 220, True),
)


# Cockpit and draw arguments share the Devices-tab layout and the reference table.
ARGUMENT_TYPES = ("argument", "draw")


# The column each table is sorted by until a heading is clicked: the
# parameter DCS passes.
DEFAULT_SORT = {"argument": "arg", "draw": "arg", "indication": "name", "gui": None}


def device_line_type(getter: str) -> str:
    """'device' for a getter known to be safe to read, else 'probe'."""
    return "device" if getter in SAFE_DEVICE_GETTERS else "probe"


def line_type_by_prefix(line: str):
    """The line type a log line's start gives it ("other" when no known prefix matches)."""
    for prefix, line_type in LINE_PREFIXES:
        if not line.startswith(prefix):
            continue
        device_match = _DEVICE_LINE.match(line) if line_type == "device" else None
        return device_line_type(device_match.group(1)) if device_match else line_type
    return "other"


def classify_line(line: str, in_indication_block: bool):
    """Return (line_type, in_indication_block) for one log line."""
    if line.startswith("indications Dump "):
        return "indication", True
    if in_indication_block:
        return "indication", line.strip() != ""
    if line.startswith("indications Removed "):
        return "indication", False
    return line_type_by_prefix(line), False


def build_control_text(enabled: bool, interval: float, options: dict, save_log: bool = True) -> str:
    """Control file contents: ON/OFF on the first line, then KEY=VALUE options.  SAVE=0 tells the
    exporter not to keep a log file (it writes only a live feed that it deletes when DCS stops)."""
    lines = ["ON" if enabled else "OFF", f"INTERVAL={interval:g}", f"SAVE={1 if save_log else 0}"]
    for key, _label, _default in CAPTURE_OPTIONS:
        lines.append(f"{key}={1 if options.get(key) else 0}")
    return "\n".join(lines) + "\n"


def strip_negative_zero(text: str) -> str:
    """Turn -0, -0.000 and similar into 0, 0.000."""
    return _NEGATIVE_ZERO.sub(r"\1", text)


def parse_number(text) -> Optional[float]:
    """The text as a finite float, or None when it is not a number."""
    try:
        number = float(text)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def parse_min_change(text: str) -> Optional[float]:
    """A threshold field's value: the absolute value of the number typed."""
    number = parse_number(text.strip().replace(",", "."))
    if number is None or number == 0:
        return None
    return abs(number)


def text_matches(filter_text: str, text: str) -> bool:
    """The Display Value filter: a case-insensitive match anywhere in the text."""
    return not filter_text or filter_text.lower() in text.lower()


def natural_key(value) -> tuple:
    """Sort numbers by value, then text alphabetically, then blanks."""
    text = str(value).strip()
    if text == "" or text == NO_PREVIOUS:
        return (2, "")
    number = parse_number(text)
    if number is not None:
        return (0, number)
    return (1, text.lower())


def aircraft_from_log(log_path: Optional[str]) -> str:
    """"A-10C_Argument_Log_2.log" -> "A-10C"."""
    if not log_path:
        return "Unknown Aircraft"
    name = os.path.basename(log_path)
    match = re.match(r"^(.+?)_Argument_Log(?:_\d+|_live)?\.(?:log|tmp)$", name, re.IGNORECASE)
    return match.group(1) if match else os.path.splitext(name)[0]


class LoggerChange(NamedTuple):
    """One logged value that changed: scan, type, item, previous and current text, and the numeric change."""
    scan: str
    line_type: str
    item: str
    previous: str
    current: str
    delta: Optional[float] = None   # current - previous when both are numbers
    extra: tuple = ()               # indications: (indicator #, call name, last, prev 1, prev 2)

    @property
    def delta_text(self) -> str:
        """The numeric change with its sign (empty when either value was not a number)."""
        return "" if self.delta is None else strip_negative_zero(f"{self.delta:+.3f}")

    @property
    def parameter(self) -> str:
        """The variable DCS passes: an argument number, a call name, a getter..."""
        if self.line_type == "indication" and self.extra:
            return self.extra[1]
        return self.item

    @property
    def key(self) -> tuple:
        """(type, parameter): what grouping works with."""
        return (self.line_type, self.parameter)

    @property
    def row_key(self) -> tuple:
        """Identifies the table row this value belongs to."""
        if self.line_type == "indication" and self.extra:
            return ("indication", self.extra[0], self.extra[1])
        return (self.line_type, self.item)


def change_passes_min(change: Optional[LoggerChange], min_change: Optional[float]) -> bool:
    """Rows are only hidden by a difference they have; rows without one stay."""
    if min_change is None or change is None or change.delta is None:
        return True
    return round(abs(change.delta), 9) >= min_change


class LoggerChangeTracker:
    """Turns log lines into Change records.

    feed() returns the changes: values that differ from the last value seen.
    The full listing DCS writes on the first scan after logging starts is
    remembered but not returned, because nothing changed yet.  Every value
    logged, changed or not, is also collected as a live record (see
    take_live_records).
    """

    _BASE = re.compile(r"^(ARG|DRAW) BASE: (?:Arg\s+(\d+)\s*=\s*(.*))?")
    _ARG = re.compile(r"^(ARG CHANGE|ARG Marker|DRAW CHANGE)\s*:\s*Arg\s+(\d+)\s*=\s*(.*)$")
    _DATA = re.compile(r"^DATA (CHANGE|REMOVED): \[(\w+)\] (.*)$")
    _DEV = re.compile(r"^DEV (CHANGE|REMOVED): (Dev \S+ (\S+))(?: = (.*))?$")
    _CMD = re.compile(r"^CMD IN: t=\S+ (.*)$")
    _IND_ROW = re.compile(r"^\s*\[(.*)\] = string: \"(.*)\"$")

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        """Forget every value seen and start over without a baseline."""
        self.values = {}
        self.indications = {}
        self.scan = ""
        self.baseline = False
        self.indication_id = None
        self.indication_rows = {}
        # Set once the exporter has listed the non-zero starting values of
        # cockpit ("argument") or draw ("draw") arguments: from then on an
        # argument never seen before is known to have been 0.
        self.start_at_zero = set()
        self._base_pending = set()
        # (indicator number, call name) -> up to three values, newest first.
        # Neighbouring values always differ, so [1] is the last value that
        # was different from [0], and [2] the last that differed from [1].
        self.indicator_history = {}
        self.indicator_updates = set()   # keys changed since the view last looked
        self.live_records = []

    def take_live_records(self) -> list:
        """Hand over the changes recorded since the last call, and empty the list."""
        records, self.live_records = self.live_records, []
        return records

    def _record_indicator(self, indication_id: str, name: str, value: str) -> tuple:
        """Keep the last three values of one indicator, newest first; mark it updated when the value changes."""
        key = (indication_id, name)
        history = self.indicator_history.setdefault(key, [])
        if not history or history[0] != value:
            history.insert(0, value)
            del history[3:]
            self.indicator_updates.add(key)
        padded = list(history) + [""] * (3 - len(history))
        return (indication_id, name, padded[0], padded[1], padded[2])

    def feed(self, line: str) -> list:
        """Handle one log line; returns the changes it caused (see the class description)."""
        text = line.rstrip("\r\n")
        if self.indication_id is not None:
            return self._feed_indication_row(text)
        for line_handler in (self._feed_scan_line, self._feed_base_line, self._feed_indication_start_line,
                             self._feed_arg_line, self._feed_data_line, self._feed_device_line,
                             self._feed_command_line):
            changes = line_handler(text)
            if changes is not None:                   # None = this handler does not know the line
                return changes
        return []

    def _feed_indication_row(self, text):
        """A line inside an indications listing: a blank line ends it, a row is remembered."""
        if text.strip() == "":
            return self._finish_indication()
        match = self._IND_ROW.match(text)
        if match:
            self.indication_rows[match.group(1)] = match.group(2)
        return []

    def _feed_scan_line(self, text):
        """The '=== Scan ===' header and the 'Suppressing Initial Values' marker."""
        if text.startswith("=== Scan ==="):
            self.scan = text[len("=== Scan ==="):].strip()
            self.baseline = False
            return []
        if text.startswith("=   Suppressing Initial Values"):
            self.baseline = True
            self._base_pending = {"argument", "draw"}
            return []
        return None

    def _feed_base_line(self, text):
        """'ARG BASE:' / 'DRAW BASE:' - a starting value of the first scan."""
        match = self._BASE.match(text)
        if not match:
            return None
        line_type = "argument" if match.group(1) == "ARG" else "draw"
        if line_type in self._base_pending:
            # A fresh starting list replaces whatever was remembered.
            self._base_pending.discard(line_type)
            self.values = {key: value for key, value in self.values.items() if key[0] != line_type}
        self.start_at_zero.add(line_type)
        if match.group(2):
            key = (line_type, str(int(match.group(2))))
            self.values[key] = strip_negative_zero(match.group(3).strip())
            # The starting value is kept as a live record (the latest value of the parameter).
            self.live_records.append(self._make_change(line_type, key[1], None, self.values[key]))
        return []

    def _feed_indication_start_line(self, text):
        """'indications Dump <id>' starts a listing; 'indications Removed <id>' ends one at once."""
        if text.startswith("indications Dump "):
            self.indication_id = text[len("indications Dump "):].strip()
            self.indication_rows = {}
            return []
        if text.startswith("indications Removed "):
            self.indication_id = text[len("indications Removed "):].strip()
            self.indication_rows = {}
            return self._finish_indication()
        return None

    def _feed_arg_line(self, text):
        """'ARG CHANGE' / 'ARG Marker' / 'DRAW CHANGE'; "ARG Marker" is the only line the
        exporter writes when argument 1352 changes."""
        match = self._ARG.match(text)
        if not match:
            return None
        # The parameter is just the argument number.
        line_type = "draw" if match.group(1) == "DRAW CHANGE" else "argument"
        return self._changed(line_type, str(int(match.group(2))), match.group(3))

    def _feed_data_line(self, text):
        """'DATA CHANGE: [type] item = value' and 'DATA REMOVED: [type] item'."""
        match = self._DATA.match(text)
        if not match:
            return None
        line_type = match.group(2).lower()
        if match.group(1) == "REMOVED":
            return self._removed(line_type, match.group(3))
        item, separator, value = match.group(3).partition(" = ")
        return self._changed(line_type, item, value) if separator else []

    def _feed_device_line(self, text):
        """'DEV CHANGE' / 'DEV REMOVED' lines."""
        match = self._DEV.match(text)
        if not match:
            return None
        line_type = device_line_type(match.group(3))
        if match.group(1) == "REMOVED":
            return self._removed(line_type, match.group(2))
        return self._changed(line_type, match.group(2), match.group(4) or "")

    def _feed_command_line(self, text):
        """'CMD IN:' - a command received.  "Dev 023 performClickableAction(3001, 1)": the
        parameter is "Dev 023 performClickableAction(3001)" and the value is 1."""
        match = self._CMD.match(text)
        if not match:
            return None
        call = strip_negative_zero(match.group(1).strip())
        call_match = _CALL.match(call)
        if call_match:
            parameter = f"{call_match.group(1)}({call_match.group(2).strip()})"
            value = (call_match.group(3) or "").strip()
        else:
            parameter, value = call, ""
        return self._event("command", parameter, value)

    def _make_change(self, line_type, item, previous, value, extra=()) -> LoggerChange:
        """Build a LoggerChange, working out the numeric change when both values are numbers."""
        number = parse_number(value)
        delta = None
        if previous is not None and number is not None:
            previous_number = parse_number(previous)
            if previous_number is not None:
                delta = number - previous_number
        return LoggerChange(
            self.scan,
            line_type,
            item,
            NO_PREVIOUS if previous is None else previous,
            value,
            delta,
            number is not None,
            extra,
        )

    def _event(self, line_type: str, item: str, value: str) -> list:
        """Commands: every one is reported, even during the first scan."""
        key = (line_type, item)
        previous = self.values.get(key)
        self.values[key] = value
        change = self._make_change(line_type, item, previous, value)
        self.live_records.append(change)
        return [change]

    def _changed(self, line_type: str, item: str, value: str) -> list:
        """Store the new value of an item and give the change when it differs from the previous one."""
        value = strip_negative_zero(value.strip())
        key = (line_type, item)
        previous = self.values.get(key)
        if previous is None and line_type in self.start_at_zero:
            previous = "0.000"
        self.values[key] = value
        change = self._make_change(line_type, item, previous, value)
        self.live_records.append(change)
        if self.baseline or previous == value:
            return []
        return [change]

    def _removed(self, line_type: str, item: str) -> list:
        """Forget an item that DCS stopped sending and give the removal as a change."""
        previous = self.values.pop((line_type, item), None)
        change = LoggerChange(self.scan, line_type, item, NO_PREVIOUS if previous is None else previous, REMOVED)
        self.live_records.append(change)
        return [] if self.baseline else [change]

    def _finish_indication(self) -> list:
        """Close the indication being read and compare its rows with the previous dump of it."""
        indication_id, rows = self.indication_id, self.indication_rows
        self.indication_id, self.indication_rows = None, {}
        previous_values = self.indications.get(indication_id) or {}
        self.indications[indication_id] = rows

        changes = []
        names = sorted(set(rows) | set(previous_values))
        for name in names:
            current = rows.get(name, REMOVED)
            record = self._record_indicator(indication_id, name, current)
            change = LoggerChange(
                self.scan,
                "indication",
                f"Indication {indication_id}: {name}",
                previous_values.get(name, NO_PREVIOUS),
                current,
                extra=record,
            )
            if name in rows or name in previous_values:
                self.live_records.append(change)
            if not self.baseline and previous_values.get(name) != current:
                changes.append(change)
        return changes


def _normalise_arg(value) -> str:
    """Argument numbers as plain text without padding: "007" and 7 -> "7"."""
    text = str(value).strip()
    try:
        return str(int(text))
    except ValueError:
        return text


def _name_with_number(name: str, number: str) -> str:
    """"UFC" + "25" -> "UFC (25)"; a single value when only one is known."""
    if name and number and name != number:
        return f"{name} ({number})"
    return name or number


def reference_from_rows(table_rows) -> dict:
    """{arg number: [(arg name, device, command), ...]} from reference table rows
    ([{"Arg #": ..., "Arg Name": ..., "Device": ..., ...}], as in Tables > Reference).  An
    argument can have more than one row, for example a rocker switch whose two directions
    send different commands."""
    def field(row, name):
        """A row's value as stripped text (empty when missing)."""
        value = row.get(name)
        return "" if value is None else str(value).strip()

    reference = {}
    for row in table_rows:
        arg = field(row, "Arg #")
        if arg == "":
            continue
        entry = (
            field(row, "Arg Name"),
            _name_with_number(field(row, "Device"), field(row, "Device #")),
            _name_with_number(field(row, "Command"), field(row, "Command #")),
        )
        matches = reference.setdefault(_normalise_arg(arg), [])
        if entry not in matches:
            matches.append(entry)
    return reference


# ---- Table addendum: names for the arguments a reference table leaves unnamed
# When a reference table is loaded into the Argument Logger, every Arg # in its Cockpit
# Arguments and Draw Arguments sub tabs without an Arg Name is looked up in the aircraft's
# Lua files with the table generator's own parsing (clickable elements, arg definition
# files and arg mentions).  What is found is written, in the reference table format, to
# "Documents\Helios\Interface Editor\Table Updates\<aircraft> Table Addendum.json".
TABLE_UPDATES_FOLDER_NAME = "Table Updates"


# The logger's own folder (Logs, the control file, Table Updates) under Documents.
LOGGER_FOLDER_UNDER_DOCUMENTS = ("Helios", "Interface Editor")


TABLE_ADDENDUM_FILE_SUFFIX = " Table Addendum.json"


STEAM_DCS_AIRCRAFT_FOLDER = os.path.join(r"C:\Program Files (x86)\Steam\steamapps\common\DCSWorld",
                                         *DCS_AIRCRAFT_UNDER_INSTALL)


def comparable_vehicle_name(name):
    """A vehicle name as the exporter writes it in log file names ('F-14B Tomcat' and
    "'F-14B_Tomcat'" -> "f-14b_tomcat"), for comparing names from both places."""
    name = str(name).strip().strip("'\"")
    return re.sub(r"_+", "_", re.sub(r"[^\w\-]", "_", name)).strip("_").lower()


def dcs_aircraft_roots(saved_games_folder=None):
    """Every Mods\\aircraft folder an aircraft can be installed in: each DCS install under
    DCS_PUBLISHER_FOLDER, the Steam install, and the DCS Saved Games folder (mods)."""
    roots = []
    try:
        install_names = sorted(os.listdir(DCS_PUBLISHER_FOLDER), key=str.lower)
    except OSError:
        install_names = []
    install_names.sort(key=lambda name: name != DCS_PREFERRED_INSTALL_NAME)   # preferred first
    for install_name in install_names:
        roots.append(os.path.join(DCS_PUBLISHER_FOLDER, install_name, *DCS_AIRCRAFT_UNDER_INSTALL))
    roots.append(STEAM_DCS_AIRCRAFT_FOLDER)
    if saved_games_folder:
        roots.append(os.path.join(saved_games_folder, "Mods", "aircraft"))
    return [root for root in roots if os.path.isdir(root)]


def aircraft_folders_with_entry_file(aircraft_root):
    """[(folder name, path of its entry.lua)] for the folders of aircraft_root that have one."""
    try:
        folder_names = sorted(os.listdir(aircraft_root), key=str.lower)
    except OSError:
        return []
    entries = [(name, os.path.join(aircraft_root, name, VEHICLE_ENTRY_FILE_NAME)) for name in folder_names]
    return [(name, entry_path) for name, entry_path in entries if os.path.isfile(entry_path)]


def entry_file_makes_flyable(entry_path, wanted_name):
    """True when the entry.lua makes a vehicle flyable whose comparable name is wanted_name
    (an unreadable entry.lua counts as no)."""
    try:
        vehicle_names = find_flyable_vehicle_names([entry_path])
    except Exception:
        return False
    return wanted_name in {comparable_vehicle_name(name) for name in vehicle_names}


def find_aircraft_module_folder(vehicle_name, aircraft_roots):
    """The aircraft folder whose entry.lua makes `vehicle_name` flyable
    (make_flyable('FA-18C_hornet', ...) -> ...\\Mods\\aircraft\\FA-18C), or None."""
    wanted_name = comparable_vehicle_name(vehicle_name)
    for aircraft_root in aircraft_roots:
        for folder_name, entry_path in aircraft_folders_with_entry_file(aircraft_root):
            if entry_file_makes_flyable(entry_path, wanted_name):
                return os.path.join(aircraft_root, folder_name)
    return None


def same_aircraft(table_aircraft, aircraft_label, vehicle_name=""):
    """True when a reference table's aircraft ('FA-18C', from its folder or file name) is the
    aircraft being flown (its folder name 'FA-18C', or its vehicle name 'FA-18C_hornet')."""
    table_name = comparable_vehicle_name(table_aircraft)
    if not table_name:
        return True
    names = {comparable_vehicle_name(aircraft_label), comparable_vehicle_name(vehicle_name)} - {""}
    return any(table_name == name or name.startswith(table_name + "_") or table_name.startswith(name + "_")
               for name in names)


def table_addendum_file_name(aircraft_label):
    """'FA-18C' -> 'FA-18C Table Addendum.json' (characters Windows forbids become '_')."""
    safe_label = re.sub(r'[<>:"/\\|?*]', "_", aircraft_label).strip() or "Aircraft"
    return safe_label + TABLE_ADDENDUM_FILE_SUFFIX


class ArgNameSearch:
    """Looks for the names of wanted Arg #s in one aircraft folder (see generate_arg_addendum)."""

    def __init__(self, aircraft_folder, wanted_args):
        self.aircraft_folder = os.path.abspath(aircraft_folder)
        self.wanted_args = wanted_args
        (self.lua_file_paths, self.clickabledata_paths,
         input_file_paths, _corrections) = find_aircraft_files(self.aircraft_folder)
        self.file_locator = LuaFileLocator(self.lua_file_paths)
        self.input_file_keys = {LuaExecutionContext.file_key(path) for path in input_file_paths}
        self.names_found = {}          # arg text -> (name, file path)
        self.element_rows_by_arg = {}  # arg text -> first element row (Type, Device, Command ...)
        self.warnings = []

    def run(self):
        """Search every clickabledata.lua (or the loose files when there is none); returns the rows."""
        for clickabledata_path in self.clickabledata_paths or [None]:
            self.search_one_aircraft(clickabledata_path)
        return self.build_rows()

    def relative_path(self, file_path):
        """A file path relative to the aircraft folder."""
        return os.path.relpath(file_path, self.aircraft_folder)

    def consider(self, number, name, file_path):
        """Remember a name for an arg that is wanted, has no name yet and gets a real name here."""
        arg_text = format_number_text(number) if is_lua_number(number) else str(number).strip()
        name_text = name if isinstance(name, str) else format_number_text(name)
        name_text = (name_text or "").strip()
        for field_name in ARG_VALUE_FIELD_NAMES:          # nav_light.arg = 3 -> nav_light
            if name_text.endswith("." + field_name):
                name_text = name_text[: -len(field_name) - 1]
        is_new_name = (arg_text in self.wanted_args and arg_text not in self.names_found
                       and name_text and name_text != arg_text)
        if is_new_name:
            self.names_found[arg_text] = (name_text, file_path)

    def search_one_aircraft(self, clickabledata_path):
        """Read one aircraft's clickabledata and arg definition files and collect the arg names."""
        context = LuaExecutionContext(self.aircraft_folder, self.file_locator)
        row_builder = TableRowBuilder(context)
        if clickabledata_path:
            self.read_clickabledata(context, row_builder, clickabledata_path)
            self.run_arg_files_nothing_includes(context)
            self.read_arg_definition_files(row_builder, clickabledata_path)
        self.read_other_files_with_arg_words(context, row_builder)
        self.use_hint_texts(row_builder, clickabledata_path)    # last resort
        self.warnings += context.warnings

    def read_clickabledata(self, context, row_builder, clickabledata_path):
        """Step 1: the elements of clickabledata.lua give Device / Command (and Type) and arg names."""
        try:
            context.run_lua_file(clickabledata_path)
            element_rows, _element_count = row_builder.build_element_rows(clickabledata_path)
        except Exception as error:                     # keep going with the other searches
            self.warnings.append(f"{self.relative_path(clickabledata_path)}: {error}")
            element_rows = []
        for element_row in element_rows:
            arg_text = element_row.get("Arg #", "").strip()
            if arg_text in self.wanted_args:
                self.element_rows_by_arg.setdefault(arg_text, element_row)
                self.consider(arg_text, element_row.get("Arg Name", ""), clickabledata_path)

    def run_arg_files_nothing_includes(self, context):
        """Step 2: every file whose name has an arg word is run, even when nothing includes it."""
        for lua_file_path in sorted(self.lua_file_paths):
            has_arg_word = is_lamps_file(lua_file_path) or any(
                word in os.path.basename(lua_file_path).lower() for word in ARG_FILE_NAME_WORDS)
            if LuaExecutionContext.file_key(lua_file_path) in self.input_file_keys or not has_arg_word:
                continue
            try:
                context.run_lua_file(lua_file_path)
            except Exception as error:
                self.warnings.append(f"{self.relative_path(lua_file_path)}: {error}")

    def read_arg_definition_files(self, row_builder, clickabledata_path):
        """Collect arg names from the arg definition files (a failure becomes a warning)."""
        try:
            definition_rows, _files = row_builder.build_definition_file_rows(clickabledata_path, [], "arg")
        except Exception as error:
            self.warnings.append(f"arg definition files: {error}")
            return
        for definition_row in definition_rows:
            source_file = (definition_row.get(SOURCE_FILES_MARKER) or (None,))[0]
            self.consider(definition_row.get("Arg #", ""), definition_row.get("Arg Name", ""), source_file)

    def read_other_files_with_arg_words(self, context, row_builder):
        """Step 3: every other .lua file that mentions an arg word is run and searched for args
        given to a variable (NAME.arg_number = 404, NAME = make_lamp{ arg = 404 })."""
        for _first_pass in range(2):       # run every file that defines or mentions args before reading calls
            for lua_file_path in sorted(self.lua_file_paths):
                if LuaExecutionContext.file_key(lua_file_path) not in self.input_file_keys:
                    self.arg_mentions_in_file(context, row_builder, lua_file_path)
        for lua_file_path in sorted(self.lua_file_paths):
            if LuaExecutionContext.file_key(lua_file_path) in self.input_file_keys:
                continue
            mentions = self.arg_mentions_in_file(context, row_builder, lua_file_path)
            for variable_name, arg_number in mentions:
                self.consider(arg_number, variable_name, lua_file_path)

    def arg_mentions_in_file(self, context, row_builder, lua_file_path):
        """[(variable name, arg number)] a file gives; [] for a file without an arg word or a bad file."""
        try:
            file_key = LuaExecutionContext.file_key(lua_file_path)
            parsed_file = context.parsed_files.get(file_key)
            source_text = parsed_file.source_text if parsed_file else row_builder.cached_source_text(lua_file_path)
            if not row_builder.source_may_pass_args(lua_file_path, source_text):
                return []                              # no arg word / arg function: never parsed or run
            context.run_lua_file(lua_file_path)        # skipped when it already ran
            parsed_file = context.parsed_files.get(file_key)
            if parsed_file is None:
                return []
            return row_builder.with_file_scope(lua_file_path, lambda: row_builder.collect_arg_mentions(parsed_file))
        except Exception as error:                     # one bad file never stops the search
            self.warnings.append(f"{self.relative_path(lua_file_path)}: {error}")
            return []

    def use_hint_texts(self, row_builder, clickabledata_path):
        """Step 4: an arg still without a name takes its element's hint text (the control's tooltip)."""
        for arg_text, element_row in self.element_rows_by_arg.items():
            detail = row_builder.element_details.get(element_row.get("Note", ""), {})
            hint_text = str(detail.get("parameters", {}).get("hint_", "") or "").strip()
            if hint_text:
                self.consider(arg_text, hint_text, clickabledata_path)

    def build_rows(self):
        """One reference-table row for every arg a name was found for, in Arg # order."""
        kind_notes = {"cockpit": "Cockpit argument", "draw": "Draw argument", "both": "Cockpit and draw argument"}
        rows = []
        for arg_text in sorted(self.names_found, key=lambda text: (parse_number_or_none(text) is None,
                                                                    parse_number_or_none(text) or 0, text)):
            name, file_path = self.names_found[arg_text]
            element_row = self.element_rows_by_arg.get(arg_text, {})
            found_in = self.relative_path(file_path) if file_path else ""
            note = kind_notes.get(self.wanted_args[arg_text], "")
            rows.append({
                "Type": element_row.get("Type", ""),
                "Arg #": arg_text,
                "Arg Name": name,
                "Note": f"{note}; found in {found_in}" if found_in else note,
                "Device": element_row.get("Device", ""),
                "Device #": element_row.get("Device #", ""),
                "Command": element_row.get("Command", ""),
                "Command #": element_row.get("Command #", ""),
            })
        return rows


def generate_arg_addendum(aircraft_folder, wanted_args):
    """Look for names of the Arg #s in wanted_args ({arg text: "cockpit" / "draw" / "both"})
    with the table generator's parsing:
      1. each clickabledata.lua is run and its elements give Device / Command (and Type);
      2. the arg definition files give names (cockpit_args.RADIO_Power = 404); every file
         whose name has an arg word is run for this, even when nothing includes it;
      3. every other .lua file that mentions an arg word is run and searched for args given
         to a variable (NAME.arg_number = 404, NAME = make_lamp{ arg = 404 });
      4. an arg still without a name takes its clickable element's hint (tooltip) text.
    Unlike Generate, an Arg # already known is not skipped: these are the ones without a name.
    Returns (rows in the reference table format, warnings); only args a name was found for
    get a row."""
    search = ArgNameSearch(aircraft_folder, wanted_args)
    rows = search.run()
    return rows, search.warnings


class LoggerRow(NamedTuple):
    """One row of a logger table: its cell values, grouping meta, update key and Treeview tags."""
    values: tuple
    meta: Optional[tuple] = None   # (line type, parameter) for grouping
    key: Optional[tuple] = None    # identifies a row that is updated in place
    tags: tuple = ()               # Treeview tags (e.g. a row colour)


class LoggerTable:
    """A Treeview with scroll bars that sorts by any column.

    Click a heading to sort by it; click again to reverse.  New rows are put
    straight into their sorted place and the view never scrolls by itself.
    Rows with a key are updated in place by upsert() and never move when
    their values change; clicking a heading sorts them again.
    """

    def __init__(self, parent, columns, sortable: bool = True, default_sort: Optional[str] = None) -> None:
        self.columns = columns
        self.column_ids = [column[0] for column in columns]
        self.sortable = sortable
        self.sort_column = default_sort if sortable and default_sort in self.column_ids else None
        self.sort_descending = False
        self._seq = 0
        self._keys = []      # sort keys, ascending
        self._iids = []      # row ids in the same order as _keys
        self._info = {}      # row id -> [values, meta, key, sort key]
        self._by_key = {}    # row key -> row id

        frame = ttk.Frame(parent)
        frame.pack(fill=tk.BOTH, expand=True)
        self.tree = ttk.Treeview(frame, columns=self.column_ids, show="headings", selectmode="extended")
        for name, heading, width, stretch in columns:
            if sortable:
                self.tree.heading(name, text=heading, anchor=tk.W, command=lambda c=name: self.sort_by(c))
            else:
                self.tree.heading(name, text=heading, anchor=tk.W)
            self.tree.column(name, width=width, anchor=tk.W, stretch=stretch)
        scroll_y = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=self.tree.yview)
        scroll_x = ttk.Scrollbar(frame, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set)
        scroll_y.pack(side=tk.RIGHT, fill=tk.Y)
        scroll_x.pack(side=tk.BOTTOM, fill=tk.X)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.tree.tag_configure("orange_row", background=LOGGER_ORANGE, foreground="#000000")
        self._update_headings()

    # ---- reading
    @property
    def headings(self) -> list:
        """The heading text of every column."""
        return [column[1] for column in self.columns]

    def rows(self) -> list:
        """Row values in the order shown."""
        return [tuple(self._info[row_id][0]) for row_id in self.tree.get_children() if row_id in self._info]

    def keys(self) -> list:
        """The update keys of the rows that have one."""
        return list(self._by_key)

    def selected_keys(self) -> list:
        """The keys of the selected rows, in the order shown."""
        return [self._info[row_id][2] for row_id in self.tree.get_children()
                if row_id in self.tree.selection() and row_id in self._info
                and self._info[row_id][2] is not None]

    def selected_metas(self) -> list:
        """The distinct meta values of the selected rows."""
        metas = []
        for row_id in self.tree.selection():
            info = self._info.get(row_id)
            if info is not None and info[1] is not None and info[1] not in metas:
                metas.append(info[1])
        return metas

    # ---- sorting
    def _sort_key(self, values, seq) -> tuple:
        """Sort key of a row: its natural-sorted value in the sort column, then its arrival order."""
        if self.sort_column is None:
            return (seq,)
        return (natural_key(values[self.column_ids.index(self.sort_column)]), seq)

    def _update_headings(self) -> None:
        """Show the sort arrow on the heading of the sorted column."""
        for name, heading, _width, _stretch in self.columns:
            if name == self.sort_column:
                heading += " ▼" if self.sort_descending else " ▲"
            self.tree.heading(name, text=heading)

    def sort_by(self, column: str) -> None:
        """Sort by a column; choosing the same column again reverses the order."""
        if column == self.sort_column:
            self.sort_descending = not self.sort_descending
        else:
            self.sort_column = column
            self.sort_descending = False
        self._update_headings()
        # Re-insert in the original arrival order so equal values keep it.
        ordered = sorted(self._info.values(), key=lambda info: info[3][-1])
        self.set_rows([LoggerRow(info[0], info[1], info[2], info[4]) for info in ordered])

    # ---- writing
    def _insert(self, row: LoggerRow) -> str:
        """Insert one row at its sorted position."""
        self._seq += 1
        sort_key = self._sort_key(row.values, self._seq)
        position = bisect.bisect_right(self._keys, sort_key)
        index = len(self._keys) - position if self.sort_descending else position
        row_id = self.tree.insert("", index, values=row.values, tags=tuple(row.tags))
        self._keys.insert(position, sort_key)
        self._iids.insert(position, row_id)
        self._info[row_id] = [tuple(row.values), row.meta, row.key, sort_key, tuple(row.tags)]
        if row.key is not None:
            self._by_key[row.key] = row_id
        return row_id

    def _remove(self, row_id) -> None:
        """Remove one row and its bookkeeping."""
        _values, _meta, key, sort_key, _tags = self._info.pop(row_id)
        position = bisect.bisect_left(self._keys, sort_key)
        del self._keys[position]
        del self._iids[position]
        if key is not None:
            self._by_key.pop(key, None)
        self.tree.delete(row_id)

    def append(self, rows) -> None:
        """Insert several rows at their sorted positions."""
        for row in rows:
            self._insert(row)

    def upsert(self, row: LoggerRow) -> None:
        """Add a keyed row, or update it where it is (it never moves)."""
        row_id = self._by_key.get(row.key)
        if row_id is None:
            self._insert(row)
            return
        info = self._info[row_id]
        values = tuple(row.values)
        if info[0] != values:
            self.tree.item(row_id, values=values)
            info[0] = values
        if info[4] != tuple(row.tags):
            self.tree.item(row_id, tags=tuple(row.tags))
            info[4] = tuple(row.tags)
        info[1] = row.meta

    def remove_key(self, key) -> None:
        """Remove the row with this update key, if there is one."""
        row_id = self._by_key.get(key)
        if row_id is not None:
            self._remove(row_id)

    def clear(self) -> None:
        """Remove every row."""
        self.tree.delete(*self.tree.get_children())
        self._keys, self._iids, self._info, self._by_key = [], [], {}, {}

    def set_rows(self, rows) -> None:
        """Replace every row, keeping the scroll position and keyed selections."""
        scroll_position = self.tree.yview()
        selected_keys = [self._info[row_id][2] for row_id in self.tree.selection()
                         if row_id in self._info and self._info[row_id][2] is not None]
        self.clear()
        sorted_entries = self._sorted_entries(rows)
        for sort_key, row in (reversed(sorted_entries) if self.sort_descending else sorted_entries):
            row_id = self.tree.insert("", tk.END, values=row.values, tags=tuple(row.tags))
            self._info[row_id] = [tuple(row.values), row.meta, row.key, sort_key, tuple(row.tags)]
            if row.key is not None:
                self._by_key[row.key] = row_id
        # _keys and _iids are kept in ascending order.
        self._keys = [sort_key for sort_key, _row in sorted_entries]
        ascending_row_ids = list(self.tree.get_children())
        if self.sort_descending:
            ascending_row_ids.reverse()
        self._iids = ascending_row_ids
        self._reselect_keys(selected_keys)
        if scroll_position:
            self.tree.yview_moveto(scroll_position[0])

    def _sorted_entries(self, rows) -> list:
        """[(sort key, row)] of the rows in ascending sort order (equal keys keep their order)."""
        entries = []
        for row in rows:
            self._seq += 1
            entries.append((self._sort_key(row.values, self._seq), row))
        entries.sort(key=lambda entry: entry[0])
        return entries

    def _reselect_keys(self, selected_keys) -> None:
        """Select again the rows that have these keys (those still present)."""
        for key in selected_keys:
            row_id = self._by_key.get(key)
            if row_id is not None:
                self.tree.selection_add(row_id)


ALL_FILES_OPTION = "All"       # File Filter choice that shows every value


class FileFilterBox(ttk.Frame):
    """A fillable "File Filter:" box.  Typing lists the file names that contain the typed
    text; Up / Down choose one, Tab (or Enter) completes it.  Only file names are shown,
    never paths.  The text lives in `variable` (shared by every box showing it) and
    `on_change` is called once a name is chosen, or the box is emptied."""

    MAX_LISTED = 10

    def __init__(self, parent, variable, get_names, on_change, width=28) -> None:
        super().__init__(parent)
        self.variable = variable
        self.get_names = get_names
        self.on_change = on_change
        self.popup = None
        self.listbox = None
        self.matches = []
        self.entry = ttk.Entry(self, textvariable=variable, width=width)
        self.entry.pack(side=tk.LEFT)
        self.button = ttk.Button(self, text="\u25bc", width=2, command=self.show_all)
        self.button.pack(side=tk.LEFT, padx=(2, 0))
        self.entry.bind("<KeyRelease>", self._key_release)
        self.entry.bind("<Down>", lambda _e: self._move(1))
        self.entry.bind("<Up>", lambda _e: self._move(-1))
        self.entry.bind("<Tab>", self._tab)
        self.entry.bind("<Return>", self._return)
        self.entry.bind("<Escape>", lambda _e: self.close_popup())
        self.entry.bind("<FocusOut>", lambda _e: self.after(150, self._focus_lost))
        self.bind("<Destroy>", lambda _e: self.close_popup(), add="+")

    # ---- list
    def _matching(self, text: str) -> list:
        """The file names to offer for the typed text: names starting with it first, then names containing it."""
        text = text.strip().lower()
        names = [ALL_FILES_OPTION] + list(self.get_names())
        if not text:
            return names
        starts = [name for name in names if name.lower().startswith(text)]
        contains = [name for name in names if text in name.lower() and name not in starts]
        return starts + contains

    def show_all(self) -> None:
        """Drop down the list of every file name."""
        self._open_popup(self._matching(""))
        self.entry.focus_set()

    def _open_popup(self, matches) -> None:
        """Show (or refresh) the drop-down list of matches under the entry."""
        self.matches = matches[:200]
        if not self.matches:
            self.close_popup()
            return
        if self.popup is None:
            self.popup = tk.Toplevel(self)
            self.popup.withdraw()
            self.popup.overrideredirect(True)
            self.listbox = tk.Listbox(self.popup, bg=MID_BG, fg=TEXT_PRI, selectbackground=ACCENT,
                                      selectforeground=DARK_BG, font=FONT_UI, activestyle="none",
                                      exportselection=False, relief=tk.SOLID, bd=1)
            self.listbox.pack(fill=tk.BOTH, expand=True)
            self.listbox.bind("<Button-1>", self._click)
            self.listbox.bind("<Double-Button-1>", self._click)
        self.listbox.delete(0, tk.END)
        for name in self.matches:
            self.listbox.insert(tk.END, name)
        self.listbox.configure(height=min(self.MAX_LISTED, len(self.matches)))
        self.update_idletasks()
        x = self.entry.winfo_rootx()
        y = self.entry.winfo_rooty() + self.entry.winfo_height()
        self.popup.geometry(f"{max(self.entry.winfo_width(), 220)}x{self.listbox.winfo_reqheight()}+{x}+{y}")
        self.popup.deiconify()
        self.popup.lift()

    def close_popup(self) -> None:
        """Close the drop-down list."""
        if self.popup is not None:
            try:
                self.popup.destroy()
            except tk.TclError:
                pass
        self.popup = None
        self.listbox = None
        self.matches = []

    def _pointer_in_popup(self) -> bool:
        """True when the mouse pointer is over the drop-down list."""
        if self.popup is None:
            return False
        try:
            x, y = self.popup.winfo_pointerxy()
            return (self.popup.winfo_rootx() <= x < self.popup.winfo_rootx() + self.popup.winfo_width()
                    and self.popup.winfo_rooty() <= y < self.popup.winfo_rooty() + self.popup.winfo_height())
        except tk.TclError:
            return False

    def _focus_lost(self) -> None:
        """Close the drop-down list when focus leaves the entry (unless the list itself is being clicked)."""
        if self._pointer_in_popup():
            return                             # a click on the list is on its way
        try:
            if self.focus_get() is not self.entry:
                self.close_popup()
        except (tk.TclError, KeyError):
            self.close_popup()

    # ---- keys
    def _key_release(self, event) -> None:
        """After a key press: refresh the list of matching file names (navigation keys are ignored)."""
        if event.keysym in ("Up", "Down", "Tab", "Return", "Escape", "Shift_L", "Shift_R", "Control_L",
                            "Control_R", "ISO_Left_Tab"):
            return
        text = self.variable.get().strip()
        if not text:
            self.close_popup()
            self.on_change()
            return
        self._open_popup(self._matching(text))
        exact = [name for name in [ALL_FILES_OPTION] + list(self.get_names()) if name.lower() == text.lower()]
        if exact:
            self.on_change()

    def _selected_index(self):
        """Position of the highlighted entry in the list, or None."""
        if self.listbox is None:
            return None
        selection = self.listbox.curselection()
        return selection[0] if selection else None

    def _move(self, step: int):
        """Move the highlight up or down the list (opening it first when closed)."""
        if self.popup is None:
            self._open_popup(self._matching(self.variable.get()))
        if self.listbox is None or not self.matches:
            return "break"
        current = self._selected_index()
        if current is None:
            new_index = 0 if step > 0 else len(self.matches) - 1
        else:
            new_index = max(0, min(len(self.matches) - 1, current + step))
        self.listbox.selection_clear(0, tk.END)
        self.listbox.selection_set(new_index)
        self.listbox.see(new_index)
        return "break"

    def _choose(self, name: str) -> None:
        """Take the chosen file name, close the list and apply the filter."""
        self.variable.set(name)
        self.entry.icursor(tk.END)
        self.close_popup()
        self.on_change()

    def _tab(self, _event):
        """Tab picks the highlighted (or first) match when the list is open."""
        if self.popup is None or not self.matches:
            return None                       # no list: Tab moves on as usual
        index = self._selected_index()
        self._choose(self.matches[0 if index is None else index])
        return "break"

    def _return(self, _event):
        """Return picks the highlighted match, or just applies the typed text."""
        if self.popup is not None and self.matches:
            index = self._selected_index()
            if index is not None:
                self._choose(self.matches[index])
                return "break"
        self.close_popup()
        self.on_change()
        return "break"

    def _click(self, event):
        """A click on a name chooses it at once (the pointer may leave the box before the
        button is released, so this does not wait for the release)."""
        if self.listbox is None:
            return "break"
        index = self.listbox.nearest(event.y)
        if 0 <= index < len(self.matches):
            self._choose(self.matches[index])
        return "break"


class ArgumentLoggerPanel:
    """The Argument Logger tab: follows the log the DCS exporter
    (Argument Logger.lua) writes and shows it in the Change Tracker and Live
    Viewer sub tabs, with grouping.

    The logger's data lives in this object for the whole session.  build_menu() adds the
    Logger menu to the editor's menu bar and build_ui() draws the tab; the editor calls both
    again whenever it rebuilds its window (a colour scheme change), and the tab is redrawn
    from the data kept here.  The exporter is kept next to the editor; its control file, the
    Logs folder and Table Updates are in Documents\\Helios\\Interface Editor.  The Arg Names, Devices
    and Commands come from the table in Tables > Reference (see use_reference_rows)."""

    def __init__(self, host) -> None:
        self.host = host
        self._init_paths()
        self._init_state()
        self._init_variables(host)
        try:
            self._ensure_control_file("OFF")
        except OSError as error:
            self._set_status(f"Could not write the control file: {error}")
        self.host.after(300, self._poll_log)

    def _init_paths(self):
        """Where the logger finds DCS Saved Games, its Lua exporter, its logs and its control file."""
        self.app_dir = APP_DIR
        # Without a DCS Saved Games folder the logger still shows logs, but cannot set the
        # Export.lua hook; the reason is shown when the tab is first opened.
        self.saved_games_error = None
        try:
            self.saved_games_dir = self._detect_saved_games_dir()
        except RuntimeError as error:
            self.saved_games_dir = None
            self.saved_games_error = str(error)
        self.scripts_dir = os.path.join(self.saved_games_dir, "Scripts") if self.saved_games_dir else None
        self.export_lua_path = os.path.join(self.scripts_dir, "Export.lua") if self.scripts_dir else None
        # The Lua exporter stays next to the editor; the logs and the control file DCS reads
        # live in Documents\\Helios\\Interface Editor (the folder is passed to the exporter by
        # the Export.lua hook line).
        self.logger_dir = os.path.join(documents_folder(), *LOGGER_FOLDER_UNDER_DOCUMENTS)
        self.lua_export_path = os.path.join(self.app_dir, LOGGER_LUA_FILE_NAME)
        self.log_dir = os.path.join(self.logger_dir, "Logs")
        self.log_path = None
        self.control_path = os.path.join(self.logger_dir, LOGGER_CONTROL_FILE_NAME)
        try:
            os.makedirs(self.log_dir, exist_ok=True)
        except OSError:
            pass
        for stale_path in glob.glob(os.path.join(self.log_dir, "*_Argument_Log_live.tmp")):
            try:                                   # a live feed left by a session that was not saving
                os.remove(stale_path)
            except OSError:
                pass

    def _init_state(self):
        """The logger's state: the tail of the log, the tables, the grouping windows and the widgets."""
        self.tail_fp = None
        self.tail_offset = 0
        self.follow_log = True
        self.pending_fragment = ""   # incomplete last line of the log
        self.in_indication_block = False
        self.logging_enabled = False
        self.tracker = LoggerChangeTracker()
        # One table row per parameter, updated in place.  Keyed by row key.
        self.live_state = {}         # latest value logged for each parameter (LoggerChange)
        self.tracker_state = {}      # latest change of each parameter that changed (LoggerChange)
        self.markers = []            # GUI markers (scan start / stop notes): list of LoggerRow
        self.reference = {}          # arg number -> [(arg name, device, command)]
        self.reference_path = None   # the Reference tab's file, when it has one
        self._reference_signature = None   # the Reference tab's rows last taken over
        # Grouping windows.
        self.activity_window = None
        self.activity_view = None
        self.activity_threshold_var = None
        self.activity_changes = {}   # (line type, parameter) -> recent changes
        self.grouped_window = None
        self.grouped_view = None
        self.grouped_keys = []       # (line type, parameter) in the order added
        self.grouped_removed = set() # Grouped Commands rows taken out with Remove
        self._filter_job = None
        self._last_poll_status = None
        self.hook_checked = False    # the Export.lua hook is checked when the tab is first opened
        # Table addendum (see generate_arg_addendum): searched on a worker thread.
        self._addendum_pending = False
        self._addendum_thread = None
        self._addendum_result = None
        self._aircraft_folders = {}  # vehicle name (from the log) -> aircraft folder
        self._addendum_table_aircraft = None   # the aircraft of the table the search waits for
        # The aircraft being flown (see _check_running_aircraft).
        self._session_start = time.time()      # logs written before this are from an earlier session
        self._detected_vehicle = None
        self._aircraft_check_busy = False
        self._locked_aircraft = None           # (folder name, vehicle) the logger generated the table for

        # Widgets: made by build_ui() (and made again when the editor rebuilds its tabs).
        self.views_built = False
        self.panel_frame = None
        self.notebook = None
        self.tracker_notebook = None
        self.tracker_subtab_keys = [key for key, _label in TRACKER_SUBTABS]
        self.tracker_views = {}
        self.logger_menu = None

    def _init_variables(self, host):
        """The Tk variables and readouts that outlive a rebuild of the tab."""
        # Settings and readouts that outlive a rebuild of the tab.
        self.capture_vars = {
            key: tk.BooleanVar(master=host, value=default) for key, _label, default in CAPTURE_OPTIONS
        }
        saved_interval = str(getattr(host, "editor_settings", {}).get("scan_interval", "1"))
        self.interval_var = tk.StringVar(master=host, value=saved_interval if saved_interval in INTERVAL_CHOICES else "1")
        self.save_log_var = tk.BooleanVar(      # Capture > Save log file; remembered between runs
            master=host, value=bool(getattr(host, "editor_settings", {}).get("save_log_files", True)))
        self.display_value_var = tk.StringVar(master=host)
        self.min_change_var = tk.StringVar(master=host)
        self.file_filter_var = tk.StringVar(master=host, value=ALL_FILES_OPTION)
        self.not_in_interface_var = tk.BooleanVar(master=host, value=False)
        self.file_hint_var = tk.StringVar(master=host, value="")
        self.file_names = []               # the source file names, as shown (no paths)
        self.file_ref_ids = {}             # lower-case file name -> {id(reference row)}
        self.reference_entry_rows = {}     # (arg, (name, device, command)) -> [reference rows]
        self.reference_rows_by_arg = {}
        self.reference_rows_by_command = {}
        self._seen_job = None
        self._reported_keys = set()
        self.status_var = tk.StringVar(master=host, value="Status: Waiting for log file")
        self.scan_var = tk.StringVar(master=host, value="Scan: —")
        self.tracker_count_var = tk.StringVar(master=host, value="No changes yet")
        self.logging_button_var = tk.StringVar(master=host, value="Start Logging")
        self.log_path_var = tk.StringVar(master=host, value="Log: waiting for session")
        self.control_path_var = tk.StringVar(master=host, value=f"Control: {self.control_path}")
        self.export_path_var = tk.StringVar(
            master=host,
            value=(f"Export.lua: {self.export_lua_path}" if self.export_lua_path
                   else "Export.lua: DCS Saved Games folder not found"),
        )
        self.reference_var = tk.StringVar(
            master=host, value="Reference: Tables > Reference is empty"
        )

    # Menu and layout
    def build_menu(self, menu_bar, menu_options) -> None:
        """Add the Logger menu to the editor's menu bar."""
        logger_menu = tk.Menu(menu_bar, **menu_options)
        self.logger_menu = logger_menu
        menu_bar.add_cascade(label="Logger", menu=logger_menu)

        # Capture opens a pop-up window with the capture options and an Apply button.
        self.capture_panel = None
        self.capture_click_binding = None
        self.capture_dirty = False
        self.capture_dialog = None
        logger_menu.add_command(label="Capture", command=self.open_capture_dialog)
        logger_menu.add_separator()

        logger_menu.add_command(label="Open Log Folder", command=self.open_log_folder)
        logger_menu.add_command(label="Set Export Hook", command=self.install_export_hook)

    def build_ui(self, parent) -> None:
        """Draw the tab inside `parent` (the Argument Logger tab's frame) and fill it from
        the data kept in this object."""
        self.views_built = False
        self.panel_frame = parent

        top = ttk.Frame(parent, padding=10)
        top.pack(fill=tk.X)

        ttk.Label(
            top,
            text=(
                "Start DCS and enter the cockpit, then click Start Logging. "
                "Logger > Capture chooses what DCS writes to the log. Click a column heading to sort."
            ),
        ).pack(anchor=tk.W, pady=(0, 8))

        buttons = ttk.Frame(top)
        buttons.pack(fill=tk.X)
        # One button starts and stops logging; its label says what a click will do.
        ttk.Button(buttons, textvariable=self.logging_button_var, command=self.toggle_logging,
                   width=14).pack(side=tk.LEFT)
        ttk.Button(buttons, text="Start Grouping", command=self.start_grouping).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(buttons, text="Generate Change Log", command=self.generate_change_log).pack(
            side=tk.LEFT, padx=(8, 0))
        ttk.Button(buttons, text="Clear View", command=self.clear_view).pack(side=tk.LEFT, padx=(8, 0))
        # The scan the latest values came from.
        ttk.Label(buttons, textvariable=self.scan_var, font=FONT_HEAD).pack(side=tk.LEFT, padx=(16, 0))
        ttk.Label(buttons, textvariable=self.tracker_count_var).pack(side=tk.LEFT, padx=(16, 0))

        # One filter for every table.
        filter_frame = ttk.LabelFrame(top, text="Entry Filter", padding=(10, 6))
        filter_frame.pack(fill=tk.X, pady=(8, 0))
        first_row = ttk.Frame(filter_frame)
        first_row.pack(fill=tk.X)
        ttk.Label(first_row, text="Display Value:").pack(side=tk.LEFT)
        display_entry = ttk.Entry(first_row, textvariable=self.display_value_var, width=32)
        display_entry.pack(side=tk.LEFT, padx=(6, 16))
        display_entry.bind("<KeyRelease>", self._schedule_filter)
        ttk.Label(first_row, text="Min Change (≥):").pack(side=tk.LEFT)
        min_change_entry = ttk.Entry(first_row, textvariable=self.min_change_var, width=10)
        min_change_entry.pack(side=tk.LEFT, padx=(6, 12))
        min_change_entry.bind("<KeyRelease>", self._schedule_filter)
        ttk.Label(first_row, text="Min Change applies to the Change Tracker.",
                  foreground=TEXT_SEC).pack(side=tk.LEFT)
        second_row = ttk.Frame(filter_frame)
        second_row.pack(fill=tk.X, pady=(6, 0))
        ttk.Label(second_row, text="File Filter:").pack(side=tk.LEFT)
        self.file_filter_box = FileFilterBox(second_row, self.file_filter_var, lambda: self.file_names,
                                             self._on_file_filter_changed)
        self.file_filter_box.pack(side=tk.LEFT, padx=(6, 16))
        ttk.Checkbutton(second_row, text="Only values not in the interface",
                        variable=self.not_in_interface_var,
                        command=self._on_file_filter_changed).pack(side=tk.LEFT)
        tk.Label(second_row, text=" orange ", bg=LOGGER_ORANGE, fg="#000000", font=FONT_UI).pack(
            side=tk.LEFT, padx=(12, 4))
        ttk.Label(second_row, text="= in the Reference table and the logger, not in the interface",
                  foreground=TEXT_SEC).pack(side=tk.LEFT)
        ttk.Label(second_row, textvariable=self.file_hint_var, foreground=TEXT_SEC).pack(
            side=tk.LEFT, padx=(12, 0))

        path_frame = ttk.Frame(parent, padding=(10, 8, 10, 8))
        path_frame.pack(fill=tk.X)
        for variable in (self.log_path_var, self.control_path_var, self.export_path_var, self.reference_var):
            ttk.Label(path_frame, textvariable=variable).pack(anchor=tk.W)

        self.notebook = ttk.Notebook(parent)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))

        # ---- The tracker's sub tabs sit directly in the Aircraft Data tab.
        self.tracker_notebook = self.notebook
        self.tracker_views = {}
        for key, label in TRACKER_SUBTABS:
            frame = ttk.Frame(self.tracker_notebook, padding=4)
            self.tracker_notebook.add(frame, text=label)
            self.tracker_views[key] = LoggerTable(
                frame, self._subtab_columns(key), default_sort=DEFAULT_SORT.get(key, "parameter"))

        self.views_built = True
        self._render_all_views()

    @staticmethod
    def _subtab_columns(key: str):
        # Cockpit / Draw Arguments use the argument layout (with the reference table) and
        # Indications the indicator layout.
        """The columns of a logger sub tab: argument layout for Cockpit / Draw Arguments, indicator layout for Indications."""
        if key in ARGUMENT_TYPES:
            return ARGUMENT_COLUMNS
        if key == "indication":
            return INDICATOR_COLUMNS
        if key == "gui":
            return MARKER_COLUMNS
        return CHANGE_COLUMNS

    def on_shown(self) -> None:
        """The tab was brought to the front: the first time, check the Export.lua hook."""
        if self.hook_checked:
            return
        self.hook_checked = True
        if self.saved_games_error:
            self._set_status("DCS Saved Games folder not found: the Export.lua hook cannot be set")
            messagebox.showwarning("Argument Logger", self.saved_games_error, parent=self.host)
            return
        self._check_export_hook_on_startup()

    def open_capture_dialog(self) -> None:
        """Logger > Capture: a pop-up with every capture option (the categories and the scan
        interval).  Ticking changes nothing yet; Apply puts the choices into effect (the control
        file is updated) and closes the pop-up; closing it any other way drops the choices."""
        existing = self.capture_dialog
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            return
        host = self.host.winfo_toplevel()
        dialog = tk.Toplevel(host)
        self.capture_dialog = dialog
        dialog.title("Capture")
        dialog.configure(bg=PANEL_BG)
        dialog.transient(host)
        dialog.resizable(False, False)
        box_color = self._check_box_color()            # contrasting boxes on the dark schemes
        staged = {key: tk.BooleanVar(master=dialog, value=self.capture_vars[key].get())
                  for key, _label, _default in CAPTURE_OPTIONS}
        staged_interval = tk.StringVar(master=dialog, value=self.interval_var.get())
        staged_save_log = tk.BooleanVar(master=dialog, value=self.save_log_var.get())

        content = tk.Frame(dialog, bg=PANEL_BG, padx=16, pady=12)
        content.pack(fill="both", expand=True)

        def style(widget):
            """Apply the dialog's colours and layout to one widget."""
            widget.configure(bg=PANEL_BG, fg=TEXT_PRI, activebackground=PANEL_BG, activeforeground=TEXT_PRI,
                             selectcolor=box_color, font=FONT_UI, anchor="w", highlightthickness=0, bd=0)
            widget.pack(fill="x", pady=1)

        tk.Label(content, text="Capture", bg=PANEL_BG, fg=TEXT_HEAD, font=FONT_HEAD, anchor="w").pack(fill="x", pady=(0, 4))
        for key, label, _default in CAPTURE_OPTIONS:
            style(tk.Checkbutton(content, text=label + " (slower)" if key == "PROBE" else label,
                                 variable=staged[key]))
        tk.Frame(content, bg=BORDER, height=1).pack(fill="x", pady=8)
        tk.Label(content, text="Log File", bg=PANEL_BG, fg=TEXT_HEAD, font=FONT_HEAD, anchor="w").pack(fill="x", pady=(0, 4))
        style(tk.Checkbutton(content, text="Save the log file (named for the aircraft)", variable=staged_save_log))
        tk.Label(content, text="Off: the logger still runs and shows its data, but no log file is kept.\n"
                               "Applies from the next DCS session.", bg=PANEL_BG, fg=TEXT_SEC, font=FONT_UI,
                 justify="left", anchor="w").pack(fill="x")
        tk.Frame(content, bg=BORDER, height=1).pack(fill="x", pady=8)
        tk.Label(content, text="Scan Interval", bg=PANEL_BG, fg=TEXT_HEAD, font=FONT_HEAD, anchor="w").pack(fill="x", pady=(0, 4))
        for value in INTERVAL_CHOICES:
            style(tk.Radiobutton(content, text=f"{value} s", value=value, variable=staged_interval))

        def apply_and_close():
            """Apply the staged capture choices and scan interval, then close the dialog."""
            for key, variable in staged.items():
                self.capture_vars[key].set(variable.get())
            self.interval_var.set(staged_interval.get())
            self.save_log_var.set(staged_save_log.get())
            save_setting = getattr(self.host, "save_editor_setting", None)
            if save_setting is not None:
                save_setting("save_log_files", bool(self.save_log_var.get()))
            self._on_capture_changed()
            self.close_capture_dialog()

        tk.Button(content, text="Apply", bg=ACCENT, fg=DARK_BG, font=FONT_HEAD, relief="flat", padx=18, pady=5,
                  cursor="hand2", command=apply_and_close).pack(anchor="e", pady=(12, 0))
        dialog.protocol("WM_DELETE_WINDOW", self.close_capture_dialog)
        dialog.bind("<Escape>", lambda _event: self.close_capture_dialog())
        center_over(host, dialog)
        dialog.focus_force()

    def close_capture_dialog(self) -> None:
        """Close the Capture dialog if it is open."""
        dialog, self.capture_dialog = self.capture_dialog, None
        if dialog is not None:
            try:
                dialog.destroy()
            except tk.TclError:
                pass

    def _check_box_color(self) -> str:
        """The fill of the check / radio boxes in the Capture dialog: a box that contrasts with the
        dialog on the two dark colour schemes, the panel colour on the light one."""
        theme_name = getattr(self.host, "_theme_name", "default")
        return CAPTURE_BOX_COLORS.get(theme_name, MID_BG)

    def close_capture_panel(self) -> None:
        """Close the Capture window; the choices made in it take effect now."""
        panel, self.capture_panel = self.capture_panel, None
        if self.capture_dirty:                        # the panel closed: all the picks take effect now
            self.capture_dirty = False
            self._on_capture_changed()
        binding, self.capture_click_binding = self.capture_click_binding, None
        if binding is not None:
            try:
                self.host.winfo_toplevel().unbind("<ButtonPress>", binding)
            except tk.TclError:
                pass
        if panel is not None:
            try:
                panel.destroy()
            except tk.TclError:
                pass

    def toggle_logging(self) -> None:
        """The Start Logging / Stop Logging button."""
        if self.logging_enabled:
            self.stop_logging()
        else:
            self.start_logging()
        self.logging_button_var.set("Stop Logging" if self.logging_enabled else "Start Logging")

    def close(self) -> None:
        """Stop following the log (the editor is closing)."""
        self.close_capture_panel()
        self.follow_log = False
        if self.tail_fp is not None:
            try:
                self.tail_fp.close()
            except OSError:
                pass

    def _grouping_anchor(self):
        """The grouping windows are centred on the Argument Logger tab."""
        if self.panel_frame is not None and self.panel_frame.winfo_exists():
            return self.panel_frame
        return self.host

    def _is_valid_dcs_saved_games_dir(self, folder: str) -> bool:
        """True when the folder looks like a DCS Saved Games folder (Scripts, Mods, Config and a Mission Editor folder)."""
        if not folder:
            return False
        required_dirs = ("Scripts", "Mods", "Config")
        if not all(os.path.isdir(os.path.join(folder, name)) for name in required_dirs):
            return False
        mission_editor_dirs = ("Mission Editor", "MissionEditor")
        return any(os.path.isdir(os.path.join(folder, name)) for name in mission_editor_dirs)

    def _detect_saved_games_dir(self) -> str:
        """The DCS Saved Games folder: DCS_SAVED_GAMES_DIR, else the profile this copy of the app
        sits in, else the one DCS-prefixed folder under Saved Games.  Raises RuntimeError when
        there is none or more than one."""
        # 1) Allow explicit override for advanced users.
        env_override = os.environ.get("DCS_SAVED_GAMES_DIR", "").strip()
        if self._is_valid_dcs_saved_games_dir(env_override):
            return os.path.abspath(env_override)
        # 2) Prefer a DCS profile above this copy if it is inside Scripts.
        profile_above_app = self._saved_games_dir_above_app()
        if profile_above_app:
            return profile_above_app
        # 3) Search DCS-prefixed Saved Games folders if the logger was launched elsewhere.
        candidates = self._saved_games_candidates()
        if len(candidates) == 1:
            return candidates[0]
        if candidates:
            folders = "\n".join(candidates)
            raise RuntimeError(
                "More than one DCS Saved Games folder contains the expected profile folders "
                "(Scripts, Mods, Config, and MissionEditor/Mission Editor):\n"
                f"{folders}\n\n"
                "This app can run from any folder. Set DCS_SAVED_GAMES_DIR "
                "to the intended Saved Games folder."
            )
        raise RuntimeError(
            "Could not find a DCS Saved Games folder containing Scripts, Mods, Config, "
            "and MissionEditor (or Mission Editor). "
            "Set DCS_SAVED_GAMES_DIR to the intended Saved Games folder. "
            "This app can run from any folder."
        )

    def _saved_games_dir_above_app(self) -> str:
        """The valid DCS profile folder that has this app inside its Scripts folder, or ''."""
        current_dir = APP_DIR
        while True:
            if os.path.basename(current_dir).casefold() == "scripts":
                candidate = os.path.dirname(current_dir)
                if self._is_valid_dcs_saved_games_dir(candidate):
                    return candidate
            parent_dir = os.path.dirname(current_dir)
            if parent_dir == current_dir:
                return ""
            current_dir = parent_dir

    def _saved_games_candidates(self) -> list:
        """Every valid DCS-prefixed folder under the user's Saved Games folder."""
        userprofile = os.environ.get("USERPROFILE") or os.path.expanduser("~")
        saved_games_root = os.path.join(userprofile, "Saved Games")
        if not os.path.isdir(saved_games_root):
            return []
        candidates = []
        for name in os.listdir(saved_games_root):
            folder = os.path.join(saved_games_root, name)
            if name.casefold().startswith("dcs") and self._is_valid_dcs_saved_games_dir(folder):
                candidates.append(os.path.abspath(folder))
        return candidates

    # Control file and Export.lua hook
    def _scan_interval(self) -> float:
        """The scan interval in seconds, kept between 0.2 and 60 (1 when the field is not a number)."""
        try:
            interval = float(self.interval_var.get())
        except (ValueError, tk.TclError):
            interval = 1.0
        return min(max(interval, 0.2), 60.0)

    def _ensure_control_file(self, state: str) -> None:
        """Write the control file that tells the DCS side whether logging is ON or OFF, with the capture options and interval."""
        enabled = state.strip().upper() == "ON"
        options = {key: var.get() for key, var in self.capture_vars.items()}
        text = build_control_text(enabled, self._scan_interval(), options, self.save_log_var.get())
        os.makedirs(os.path.dirname(self.control_path), exist_ok=True)
        # Write to a temporary file and swap it in so DCS never reads a
        # half-written control file.
        temp_path = self.control_path + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as opened_file:
            opened_file.write(text)
        try:
            os.replace(temp_path, self.control_path)
        except OSError:
            # DCS may have the file open for reading; fall back to rewriting it.
            with open(self.control_path, "w", encoding="utf-8") as opened_file:
                opened_file.write(text)
            try:
                os.remove(temp_path)
            except OSError:
                pass
        self.logging_enabled = enabled

    def _on_capture_changed(self, _event=None) -> None:
        """Save the scan interval and rewrite the control file after a capture option changed."""
        save_setting = getattr(self.host, "save_editor_setting", None)
        if save_setting is not None:
            save_setting("scan_interval", self.interval_var.get())   # remembered between runs
        try:
            self._ensure_control_file("ON" if self.logging_enabled else "OFF")
        except OSError as error:
            self._set_status(f"Could not update control file: {error}")

    @staticmethod
    def _lua_string(value: str) -> str:
        """The text as a quoted Lua string literal."""
        escaped = (
            value.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\r", "\\r")
            .replace("\n", "\\n")
        )
        return f'"{escaped}"'

    def _export_hook_line(self) -> str:
        """The one pcall line for Export.lua that points DCS at this app's logger script."""
        logger_dir = self._lua_string(os.path.abspath(self.logger_dir))
        lua_path = self._lua_string(os.path.abspath(self.lua_export_path))
        return (
            "pcall(function() "
            f"HELIOS_ARGUMENT_LOGGER_DIR = {logger_dir}; "
            f"dofile({lua_path}); "
            "end,nil)"
        )

    def _read_export_lua_for_check(self):
        """(text of Export.lua or None when the file does not exist yet, True); (None, False)
        after telling the person that the file could not be read."""
        try:
            with open(self.export_lua_path, "r", encoding="utf-8", errors="replace") as export_file:
                return export_file.read(), True
        except FileNotFoundError:
            return None, True
        except OSError as read_error:
            self._set_status("Could not check Export.lua hook")
            messagebox.showerror(
                "Check Export Hook",
                f"Could not read the DCS Export.lua file:\n{self.export_lua_path}\n\n{read_error}",
            )
            return None, False

    def _export_hook_problem(self, export_text) -> str:
        """What is wrong with the logger hook in Export.lua (None text: the file does not exist)."""
        if export_text is None:
            return "The DCS Export.lua file does not exist yet."
        if self._export_hook_line() in export_text:
            return "The Helios Argument Logger hook is not the only one, or is not the last line of Export.lua."
        if any(is_logger_hook_line(line) for line in export_text.splitlines()):
            return "The existing Helios Argument Logger hook does not point to this app folder."
        return "The Helios Argument Logger hook is missing."

    def _check_export_hook_on_startup(self) -> None:
        """At start-up: offer to install or repair the Export.lua hook when it is not in place."""
        if self.export_lua_path is None:
            return
        export_text, could_read = self._read_export_lua_for_check()
        if not could_read:
            return
        if export_text is not None and self.export_hook_in_place(export_text):
            self._set_status("Export hook is installed")
            return
        should_install = messagebox.askyesno(
            "Helios Argument Logger Export Hook",
            f"{self._export_hook_problem(export_text)}\n\n"
            f"Install or repair the hook in:\n{self.export_lua_path}\n\n"
            "This updates only the logger hook and preserves other Export.lua lines. "
            "Install/Repair now?",
        )
        if should_install:
            self.install_export_hook()
        else:
            self._set_status("Export hook needs installation or repair (Logger > Set Export Hook)")

    @staticmethod
    def export_with_single_hook(content: str, hook_line: str) -> str:
        """Export.lua text with every Argument Logger hook line removed and the one hook_line as
        the last line (other lines, their order and the file's line ends are kept; blank lines
        left at the end are dropped)."""
        newline = "\r\n" if "\r\n" in content else "\n"
        kept = [line for line in content.splitlines() if not is_logger_hook_line(line)]
        while kept and not kept[-1].strip():
            kept.pop()
        return newline.join(kept + [hook_line]) + newline

    def export_hook_in_place(self, content: str) -> bool:
        """True when Export.lua already has exactly one logger hook, this one, as its last line."""
        return self.export_with_single_hook(content, self._export_hook_line()).strip() == content.strip() \
            and content.rstrip().splitlines()[-1:] == [self._export_hook_line()]

    def install_export_hook(self) -> None:
        """Make the logger hook the only one, and the last line, of the DCS Export.lua file."""
        if self.export_lua_path is None:
            messagebox.showerror("Set Export Hook", self.saved_games_error or "DCS Saved Games folder not found.")
            return
        hook_line = self._export_hook_line()
        if not os.path.isfile(self.lua_export_path):
            messagebox.showerror(
                "Set Export Hook",
                f"Logger Lua exporter was not found:\n{self.lua_export_path}",
            )
            self._set_status("Logger Lua exporter missing")
            return

        try:
            os.makedirs(self.scripts_dir, exist_ok=True)

            if os.path.exists(self.export_lua_path):
                with open(self.export_lua_path, "r", encoding="utf-8", errors="replace") as opened_file:
                    content = opened_file.read()

                if self.export_hook_in_place(content):
                    self._set_status("Export hook already present")
                    self._append_raw_data("[GUI] Export hook already installed\n")
                    return

                # Exactly one hook line, and it is the last line of the file.
                content = self.export_with_single_hook(content, hook_line)
                self._set_status("Updated Export.lua hook")

                with open(self.export_lua_path, "w", encoding="utf-8") as opened_file:
                    opened_file.write(content)
            else:
                with open(self.export_lua_path, "w", encoding="utf-8") as opened_file:
                    opened_file.write(hook_line + "\n")

            self._set_status("Installed Export.lua hook")
            self._append_raw_data("[GUI] Installed Export.lua hook for Argument Logger.lua\n")
            messagebox.showinfo("Set Export Hook", "Export.lua hook installed successfully.")
        except OSError as error:
            messagebox.showerror("Set Export Hook", f"Failed to update Export.lua:\n{error}")

    # Filtering and row building
    def _display_filter(self) -> str:
        """The text typed in the display-value filter."""
        return self.display_value_var.get().strip()

    def _min_change(self) -> Optional[float]:
        """The smallest numeric change to show, or None for no limit."""
        return parse_min_change(self.min_change_var.get())

    def _schedule_filter(self, _event=None) -> None:
        # Wait for a pause in typing before redrawing every table.
        """Redraw the tables once typing in a filter has paused for a moment."""
        if self._filter_job is not None:
            self.host.after_cancel(self._filter_job)
        self._filter_job = self.host.after(250, self._apply_filters)

    def _apply_filters(self) -> None:
        """Redraw every table with the current filters."""
        self._filter_job = None
        self._render_all_views()

    def _references(self, line_type: str, parameter: str) -> list:
        """The (name, device, command) references of a parameter; one blank reference when it has none."""
        if line_type in ARGUMENT_TYPES:
            return self.reference.get(parameter) or [("", "", "")]
        return [("", "", "")]

    @staticmethod
    def _meta(key) -> tuple:
        """(type, parameter) for a row key."""
        if key[0] == "indication":
            return ("indication", key[2])
        return key

    def _all_views(self):
        """(mode, sub tab key, view) for every data table."""
        for key, view in self.tracker_views.items():
            yield "tracker", key, view

    def _view_keys(self, view_key: str) -> list:
        """The parameters a sub tab lists: every one seen, plus, for Cockpit
        Arguments, every argument in the reference table, so rows without
        data are still shown."""
        keys = [key for key in self.live_state if view_key == "all" or key[0] == view_key]
        if view_key == "argument":
            seen = set(keys)
            keys.extend(("argument", arg) for arg in self.reference if ("argument", arg) not in seen)
        return keys

    def _rows_for_key(self, key, view_key: str, mode: str) -> list:
        """All rows one parameter has in one sub tab, visible or not."""
        change = (self.tracker_state if mode == "tracker" else self.live_state).get(key)
        line_type = key[0]
        meta = self._meta(key)
        if view_key in ARGUMENT_TYPES:
            return self._argument_rows_for_key(key, change, meta)
        if view_key == "indication":
            values = tuple(change.extra) if change else (key[1], key[2], "", "", "")
            return [LoggerRow(values, meta, (key, 0))]
        if change is not None:
            values = (
                TYPE_NAMES.get(line_type, line_type),
                change.item,
                change.previous,
                change.current,
                change.delta_text,
            )
        else:
            item = f"Indication {key[1]}: {key[2]}" if line_type == "indication" else key[1]
            values = (TYPE_NAMES.get(line_type, line_type), item, "", "", "")
        orange = line_type != "indication" and self._status_visible(line_type, key[1])[1]
        return [LoggerRow(values, meta, (key, 0), ("orange_row",) if orange else ())]

    def _argument_rows_for_key(self, key, change, meta) -> list:
        """One row per Reference entry of an argument (name, device, command)."""
        line_type = key[0]
        current = change.current if change else ""
        difference = change.delta_text if change else ""
        rows = []
        for index, (name, device, command) in enumerate(self._references(line_type, key[1])):
            _shown, orange = self._status_visible(line_type, key[1], (name, device, command))
            rows.append(LoggerRow((key[1], name, device, command, current, difference), meta, (key, index),
                                  ("orange_row",) if orange else ()))
        return rows

    def _row_visible(self, row: LoggerRow, change: Optional[LoggerChange], mode: str) -> bool:
        """True when the row passes the minimum change, the file filter, 'not in the interface'
        and the text filter."""
        if mode == "tracker" and not change_passes_min(change, self._min_change()):
            return False
        if (self._file_filter() or self.not_in_interface_var.get()) and row.meta is not None:
            if not self._row_passes_status_filters(row):
                return False
        return text_matches(self._display_filter(), " ".join(str(value) for value in row.values))

    def _row_passes_status_filters(self, row: LoggerRow) -> bool:
        """The file filter and 'not in the interface' test for a row that has a parameter."""
        line_type, parameter = row.meta
        entry = None
        if line_type in ARGUMENT_TYPES and isinstance(row.key, tuple) and len(row.key) == 2 \
                and isinstance(row.key[1], int) and row.key[0][0] == line_type:
            entries = self._references(line_type, parameter)
            entry = entries[row.key[1]] if row.key[1] < len(entries) else None
        if line_type == "indication":
            return not self._file_filter()
        return bool(self._status_visible(line_type, parameter, entry)[0])

    def _render_view(self, mode: str, view_key: str, view: LoggerTable) -> None:
        """Refill one table with the rows of its keys that pass the filters."""
        state = self.tracker_state if mode == "tracker" else self.live_state
        rows = []
        for key in self._view_keys(view_key):
            change = state.get(key)
            rows.extend(row for row in self._rows_for_key(key, view_key, mode) if self._row_visible(row, change, mode))
        view.set_rows(rows)

    def _render_all_views(self) -> None:
        """Refill every table."""
        if not self.views_built:
            return
        for mode, view_key, view in self._all_views():
            self._render_view(mode, view_key, view)
        self._update_tracker_count()
        self._schedule_seen_notify()

    def _refresh_keys(self, keys) -> None:
        """Update the rows of these parameters where they are."""
        if not keys or not self.views_built:
            return
        self._report_new_keys(keys)
        for mode, view_key, view in self._all_views():
            state = self.tracker_state if mode == "tracker" else self.live_state
            for key in self._keys_shown_in_view(keys, view_key):
                self._refresh_key_in_view(key, mode, view_key, view, state.get(key))
        self._update_tracker_count()

    def _report_new_keys(self, keys) -> None:
        """Tell the editor about parameters seen for the first time."""
        new_keys = [key for key in keys if key not in self._reported_keys]
        if new_keys:
            self._reported_keys.update(new_keys)
            self._schedule_seen_notify()

    @staticmethod
    def _keys_shown_in_view(keys, view_key) -> list:
        """The keys a view shows: all of them in the "all" view, else those of its line type."""
        return [key for key in keys if view_key == "all" or key[0] == view_key]

    def _refresh_key_in_view(self, key, mode, view_key, view, change) -> None:
        """Show, update or remove the rows of one parameter in one view."""
        for row in self._rows_for_key(key, view_key, mode):
            if self._row_visible(row, change, mode):
                view.upsert(row)
            else:
                view.remove_key(row.key)

    def _update_tracker_count(self) -> None:
        """Show how many parameters have changed."""
        total = len(self.tracker_state)
        self.tracker_count_var.set("No changes yet" if total == 0 else f"{total} parameters changed")

    @staticmethod
    def _selected_subtab(notebook, keys) -> str:
        """The key of the sub tab selected in a notebook."""
        try:
            return keys[notebook.index(notebook.select())]
        except (tk.TclError, TypeError, IndexError):
            return keys[0]

    # Incoming log data
    def _append_raw_data(self, text: str) -> None:
        """Take in newly logged text: feed it to the change tracker, then show what changed."""
        if not text:
            return
        new_changes, new_markers = self._feed_log_lines(text)
        records = self.tracker.take_live_records()
        if self.tracker.scan:
            self.scan_var.set(f"Scan: {self.tracker.scan}")

        affected = set()
        for record in records:
            self.live_state[record.row_key] = record
            affected.add(record.row_key)
        active_changes = []
        for change in new_changes:
            self.tracker_state[change.row_key] = change
            affected.add(change.row_key)
            active_changes.append(change)

        self._refresh_keys(affected)
        self._add_markers(new_markers)
        self._add_activity(active_changes)

    def _feed_log_lines(self, text: str):
        """Feed each line of logged text to the tracker.  Returns (changes found, marker rows
        for GUI and other messages)."""
        new_changes = []
        new_markers = []
        for line in text.splitlines(keepends=True):
            if line.startswith(("ARG BASE: ", "DRAW BASE: ")):
                self.tracker.feed(line)   # starting values
                continue
            line_type, self.in_indication_block = classify_line(line, self.in_indication_block)
            if line_type in NUMERIC_LINE_TYPES:
                line = strip_negative_zero(line)
            message = line.strip()
            if line_type == "gui":
                new_markers.append(LoggerRow((message[len("[GUI]"):].strip(),)))
                continue
            if line_type == "other" and message and not message.startswith(("=== Scan ===", "=   ")):
                new_markers.append(LoggerRow((message,)))
            new_changes.extend(self.tracker.feed(line))
        return new_changes, new_markers

    def _add_markers(self, markers) -> None:
        """Keep scan markers (limited to MAX_MARKER_ROWS, oldest dropped first)."""
        if not markers:
            return
        self.markers.extend(markers)             # kept (capped) for the change log
        if len(self.markers) > MAX_MARKER_ROWS:
            del self.markers[: len(self.markers) - MAX_MARKER_ROWS // 2]

    def _set_status(self, text: str) -> None:
        """Show a status message."""
        self.status_var.set(f"Status: {text}")

    def _set_poll_status(self, text: str) -> None:
        # The log is polled twice a second; only a change of state is shown,
        # so messages from buttons and menus stay visible.
        """Show a status message from the log poll, only when it differs from the last one."""
        if text != self._last_poll_status:
            self._last_poll_status = text
            self._set_status(text)

    def start_logging(self) -> None:
        """Tell the DCS side to start logging."""
        try:
            self._ensure_control_file("ON")
            self._set_status("Logging enabled (control=ON)")
            self._append_raw_data("\n[GUI] Logging enabled\n")
        except OSError as error:
            messagebox.showerror("Start Logging", f"Failed to write control file:\n{error}")

    def stop_logging(self) -> None:
        """Tell the DCS side to pause logging."""
        try:
            self._ensure_control_file("OFF")
            self._set_status("Logging paused (control=OFF)")
            self._append_raw_data("\n[GUI] Logging paused\n")
        except OSError as error:
            messagebox.showerror("Stop Logging", f"Failed to write control file:\n{error}")

    def reset_all(self) -> None:
        """Profile > Reset: forget everything this tab holds - the followed log, every value
        and row, the Reference rows it was given, the grouping windows
        and the file filter.  Logs written before now are not picked up again."""
        try:
            self._ensure_control_file("OFF")
        except OSError:
            pass
        self._forget_followed_log()
        self._forget_logged_values()
        self.file_filter_var.set(ALL_FILES_OPTION)
        self.not_in_interface_var.set(False)
        self.display_value_var.set("")
        self.min_change_var.set("")
        self._reported_keys = set()
        self._reference_signature = None
        self.use_reference_rows([], None, [])
        self.log_path_var.set("Log: waiting for session")
        self.scan_var.set("Scan: —")
        self.logging_button_var.set("Start Logging")
        self._render_all_views()
        self._set_status("Reset: waiting for log file")

    def _forget_followed_log(self) -> None:
        """Close the followed log file and start waiting for a new session."""
        if self.tail_fp is not None:
            try:
                self.tail_fp.close()
            except OSError:
                pass
        self.tail_fp = None
        self.tail_offset = 0
        self.pending_fragment = ""
        self.in_indication_block = False
        self.log_path = None
        self._reset_time = time.time()
        self._detected_vehicle = None
        self._locked_aircraft = None
        self._addendum_pending = False
        self._addendum_result = None

    def _forget_logged_values(self) -> None:
        """Empty every value, row and grouping this tab holds."""
        self.tracker.reset()
        self.live_state, self.tracker_state, self.markers = {}, {}, []
        self.activity_changes = {}
        self.grouped_keys, self.grouped_removed = [], set()
        self._close_activity_window()
        self._close_grouped_window()

    def clear_view(self) -> None:
        # Clears the recorded changes and markers.  Every parameter keeps its
        # row and latest value: values that do not change are only logged
        # once, so they could not be shown again.
        """Forget the recorded changes and markers; every parameter keeps its row and latest value."""
        self.tracker_state = {}
        self.markers = []
        self._render_all_views()

    def _reset_session_views(self) -> None:
        """A new log is a new session, possibly a new aircraft."""
        self.live_state = {}
        self.tracker_state = {}
        self._render_all_views()

    # Grouping
    def start_grouping(self) -> None:
        """Open the Activity and Grouped Commands windows and place them."""
        if self.activity_window is None:
            self._open_activity_window()
        if self.grouped_window is None:
            self._open_grouped_window()
        self._place_grouping_windows()

    def _place_grouping_windows(self) -> None:
        """Stack Activity above Grouped Commands, centred on the panel they were opened from."""
        width, top_height, bottom_height = 900, 420, 320
        title_bar_gap = 40   # room for the lower window's title bar
        anchor = self._grouping_anchor()
        try:
            self.host.update_idletasks()
            centre_x = anchor.winfo_rootx() + anchor.winfo_width() // 2
            centre_y = anchor.winfo_rooty() + anchor.winfo_height() // 2
            screen_width = self.host.winfo_screenwidth()
            screen_height = self.host.winfo_screenheight()
        except (tk.TclError, TypeError):
            return
        total_height = top_height + title_bar_gap + bottom_height
        x = max(0, min(centre_x - width // 2, screen_width - width))
        y = max(0, min(centre_y - total_height // 2, screen_height - total_height))
        placements = (
            (self.activity_window, f"{width}x{top_height}+{x}+{y}"),
            (self.grouped_window, f"{width}x{bottom_height}+{x}+{y + top_height + title_bar_gap}"),
        )
        for window, geometry in placements:
            # Hidden while it is moved: some window managers ignore a new
            # position given to a window that is already showing.
            window.withdraw()
            window.geometry(geometry)
            window.deiconify()
            window.lift()

    def _open_activity_window(self) -> None:
        """Build the Activity window (changes per parameter, with a threshold)."""
        window = tk.Toplevel(self.host)
        window.configure(bg=PANEL_BG)
        window.title("Activity")
        header = ttk.Frame(window, padding=8)
        header.pack(side=tk.TOP, fill=tk.X)
        ttk.Label(header, text="Threshold:").pack(side=tk.LEFT)
        self.activity_threshold_var = tk.StringVar()
        threshold_entry = ttk.Entry(header, textvariable=self.activity_threshold_var, width=10)
        threshold_entry.pack(side=tk.LEFT, padx=(6, 0))
        threshold_entry.bind("<KeyRelease>", lambda _event: self._render_activity())
        ttk.Label(header, text="File Filter:").pack(side=tk.LEFT, padx=(16, 0))
        FileFilterBox(header, self.file_filter_var, lambda: self.file_names,
                      self._on_file_filter_changed, width=24).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Checkbutton(header, text="Only values not in the interface", variable=self.not_in_interface_var,
                        command=self._on_file_filter_changed).pack(side=tk.LEFT, padx=(12, 0))
        footer = ttk.Frame(window, padding=8)
        footer.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Button(footer, text="Add to Group", command=self.add_to_group).pack(side=tk.LEFT)
        body = ttk.Frame(window, padding=(8, 0, 8, 0))
        body.pack(fill=tk.BOTH, expand=True)
        self.activity_view = LoggerTable(body, ACTIVITY_COLUMNS, default_sort="parameter")
        self.activity_changes = {}   # activity is collected from now on
        self.activity_window = window
        window.protocol("WM_DELETE_WINDOW", self._close_activity_window)

    def _close_activity_window(self) -> None:
        """Close the Activity window and forget its changes."""
        if self.activity_window is not None:
            self.activity_window.destroy()
        self.activity_window = None
        self.activity_view = None
        self.activity_changes = {}

    def _activity_row(self, key) -> Optional[LoggerRow]:
        """The latest change of this parameter that meets the threshold."""
        threshold = parse_min_change(self.activity_threshold_var.get())
        shown, orange = self._status_visible(key[0], key[1])
        if not shown:
            return None
        for change in reversed(self.activity_changes.get(key, [])):
            # A change without a numeric difference is never hidden by the threshold.
            if threshold is None or change.delta is None or round(abs(change.delta), 9) >= threshold:
                values = (
                    TYPE_NAMES.get(change.line_type, change.line_type),
                    change.parameter,
                    self._parameter_name(change.line_type, change.parameter),
                    change.current,
                    change.previous,
                    change.delta_text,
                )
                return LoggerRow(values, key, key, ("orange_row",) if orange else ())
        return None

    def _render_activity(self) -> None:
        """Refill the Activity window."""
        if self.activity_view is None:
            return
        rows = [self._activity_row(key) for key in self.activity_changes]
        self.activity_view.set_rows([row for row in rows if row is not None])

    def _add_activity(self, changes) -> None:
        """Add new changes to the Activity window's history of each parameter."""
        if self.activity_view is None or not changes:
            return
        touched = []
        for change in changes:
            history = self.activity_changes.setdefault(change.key, [])
            history.append(change)
            del history[:-MAX_ACTIVITY_PER_PARAMETER]
            if change.key not in touched:
                touched.append(change.key)
        for key in touched:
            row = self._activity_row(key)
            if row is None:
                self.activity_view.remove_key(key)
            else:
                self.activity_view.upsert(row)

    def add_to_group(self) -> None:
        """Add the parameters of the selected Activity rows to the Grouped Commands list."""
        metas = self.activity_view.selected_metas() if self.activity_view is not None else []
        if not metas:
            self._set_status("Select one or more rows in Activity, then click Add to Group")
            return
        added = 0
        for meta in metas:
            if meta not in self.grouped_keys:
                self.grouped_keys.append(meta)
                added += 1
            # Adding a parameter again brings back rows of it that were removed.
            self.grouped_removed = {key for key in self.grouped_removed if key[:2] != meta}
        if self.grouped_window is None:
            self._open_grouped_window()
        self._render_grouped()
        self._set_status(f"Added {added} to Grouped Commands")

    def _open_grouped_window(self) -> None:
        """Build the Grouped Commands window."""
        window = tk.Toplevel(self.host)
        window.configure(bg=PANEL_BG)
        window.title("Grouped Commands")
        footer = ttk.Frame(window, padding=8)
        footer.pack(side=tk.BOTTOM, fill=tk.X)
        if hasattr(self, "add_devices_from_group"):
            ttk.Button(footer, text="Add Device(s)", command=self.add_devices_from_group).pack(side=tk.LEFT)
        ttk.Button(footer, text="Remove", command=self.remove_grouped_selection).pack(
            side=tk.LEFT, padx=(8, 0) if hasattr(self, "add_devices_from_group") else 0)
        body = ttk.Frame(window, padding=(8, 8, 8, 0))
        body.pack(fill=tk.BOTH, expand=True)
        # Rows stay in the order they were added; this table is not sorted.
        self.grouped_view = LoggerTable(body, GROUPED_COLUMNS, sortable=False)
        self._configure_grouped_tags()
        self.grouped_window = window
        window.protocol("WM_DELETE_WINDOW", self._close_grouped_window)
        self._render_grouped()

    def _close_grouped_window(self) -> None:
        """Close the Grouped Commands window."""
        if self.grouped_window is not None:
            self.grouped_window.destroy()
        self.grouped_window = None
        self.grouped_view = None

    def _render_grouped(self) -> None:
        """Refill the Grouped Commands window."""
        if self.grouped_view is None:
            return
        self.grouped_view.set_rows(self._grouped_rows())

    def remove_grouped_selection(self) -> None:
        """Remove button: take the selected rows out of Grouped Commands.  A parameter
        whose rows are all removed leaves the group."""
        keys = self.grouped_view.selected_keys() if self.grouped_view is not None else []
        if not keys:
            self._set_status("Select one or more rows in Grouped Commands, then click Remove")
            return
        self.grouped_removed.update(keys)
        remaining = {row.meta for row in self._grouped_rows()}
        self.grouped_keys = [meta for meta in self.grouped_keys if meta in remaining]
        self.grouped_removed = {key for key in self.grouped_removed if key[:2] in self.grouped_keys}
        self._render_grouped()
        self._set_status(f"Removed {len(keys)} from Grouped Commands")

    # Change log export
    def _filter_summary(self, view_key: str) -> str:
        """Text describing the filters in force, for the change log header."""
        parts = [f"sub tab {dict(TRACKER_SUBTABS)[view_key]}"]
        text = self._display_filter()
        if text:
            parts.append(f'display value "{text}"')
        min_change = self._min_change()
        if min_change is not None:
            parts.append(f"min change >= {min_change:g}")
        return "; ".join(parts)

    def generate_change_log(self) -> None:
        """Write the rows shown in the selected Change Tracker sub tab, in the order shown."""
        view_key = self._selected_subtab(self.tracker_notebook, self.tracker_subtab_keys)
        view = self.tracker_views[view_key]
        rows = view.rows()
        if not rows:
            messagebox.showinfo(
                "Generate Change Log",
                "There are no changes to export with the current filters.",
            )
            return

        # Kept in a subfolder so the viewer does not mistake it for a DCS log.
        change_log_dir = os.path.join(self.log_dir, "ChangeLogs")
        source_name = os.path.basename(self.log_path) if self.log_path else "Session.log"
        base_name = os.path.splitext(source_name)[0]
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(change_log_dir, f"{base_name}_Changes_{stamp}.log")

        headings = view.headings
        table = [headings] + [[str(value) for value in row] for row in rows]
        widths = [min(max(len(row[i]) for row in table), 60) for i in range(len(headings))]

        def format_row(values) -> str:
            """One row of the change log with its columns padded to their widths."""
            return "  ".join(value.ljust(width) for value, width in zip(values, widths)).rstrip()

        lines = [
            f"=== Change Log generated {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ===",
            f"=== Source: {source_name} ===",
            f"=== Filters: {self._filter_summary(view_key)} ===",
            f"=== {len(rows)} rows ===",
            format_row(headings),
        ]
        lines.extend(format_row(row) for row in table[1:])

        try:
            os.makedirs(change_log_dir, exist_ok=True)
            with open(path, "w", encoding="utf-8") as opened_file:
                opened_file.write("\n".join(lines) + "\n")
        except OSError as error:
            messagebox.showerror("Generate Change Log", f"Failed to write the change log:\n{error}")
            return

        self._set_status(f"Change log saved: {path}")
        messagebox.showinfo(
            "Generate Change Log",
            f"Saved {len(rows)} rows to:\n{path}",
        )

    # Log file tailing
    def open_log_folder(self) -> None:
        """Open the logger's log folder in the file explorer."""
        os.makedirs(self.log_dir, exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(self.log_dir)

    def _open_tail_file(self) -> None:
        """Follow the newest log file: switch to a new log when one appears, and open it for
        reading (starting near its end when it is already large)."""
        log_files = (glob.glob(os.path.join(self.log_dir, "*.log"))
                     + glob.glob(os.path.join(self.log_dir, "*_Argument_Log_live.tmp")))   # live feed when not saving
        reset_time = getattr(self, "_reset_time", None)
        if reset_time is not None:          # Reset: only a log written since then
            log_files = [path for path in log_files if os.path.getmtime(path) >= reset_time]
        latest_log_path = max(log_files, key=os.path.getmtime) if log_files else None
        if latest_log_path != self.log_path:
            self._switch_to_log(latest_log_path)
        if not self.log_path:
            return
        current_size = os.path.getsize(self.log_path)
        if self.tail_fp is None:
            self.tail_fp = open(self.log_path, "r", encoding="utf-8", errors="replace")
            self.tail_offset = max(current_size - 60000, 0)
            self.tail_fp.seek(self.tail_offset)
            if self.tail_offset > 0:
                self.tail_fp.readline()  # skip the partial first line
                self._append_raw_data("[GUI] Showing last part of existing log...\n")

    def _switch_to_log(self, latest_log_path) -> None:
        """Start following a different log: a new log is a new session (possibly a new aircraft)."""
        if self.tail_fp is not None:
            self.tail_fp.close()
            self.tail_fp = None
        self.log_path = latest_log_path
        self.tail_offset = 0
        self.pending_fragment = ""
        self.tracker.reset()
        self._reset_session_views()
        if self.log_path:
            self.log_path_var.set(f"Log: {self.log_path}")
            self._append_raw_data(f"\n[GUI] Following log: {os.path.basename(self.log_path)}\n")
        else:
            self.log_path_var.set("Log: waiting for session")

    def _poll_log(self) -> None:
        """Read new lines from the followed log and update the tables (runs twice a second)."""
        if not self.follow_log:
            return

        try:
            self._open_tail_file()
            if self.tail_fp is not None:
                data = self.pending_fragment + self.tail_fp.read()
                last_newline = data.rfind("\n")
                self.pending_fragment = data[last_newline + 1:]
                data = data[: last_newline + 1]
                if data:
                    self._append_raw_data(data)
                    self._set_poll_status("Reading log output")
                elif self.log_path and os.path.exists(self.log_path):
                    self._set_poll_status("Waiting for new log lines")
                else:
                    self._set_poll_status("Waiting for log file")
            else:
                self._set_poll_status("Waiting for log file")
        except OSError as error:
            self._set_poll_status(f"Log read error: {error}")

        self._check_table_addendum()      # a finished search is saved and shown
        self._check_running_aircraft()    # a new aircraft: check the reference table against it
        self.host.after(500, self._poll_log)

    # Table addendum
    @staticmethod
    def _has_arg_name(arg: str, references) -> bool:
        """True when a reference gives the Arg # a name other than the number itself."""
        return any(name.strip() and name.strip() != arg for name, _device, _command in references)

    @staticmethod
    def _arg_origin(arg, cockpit_args, draw_args) -> str:
        """"both", "cockpit" or "draw": which kinds of logged argument carry this Arg #."""
        if arg in cockpit_args and arg in draw_args:
            return "both"
        return "cockpit" if arg in cockpit_args else "draw"

    def _unnamed_args(self) -> dict:
        """Arg #s DCS is passing (logged as cockpit or draw arguments) whose number has no Arg
        Name in the reference table: {arg text: "cockpit" / "draw" / "both"}.  Arguments that
        are only in the table, with nothing received for them, are not searched for."""
        cockpit_args = {key[1] for key in self.live_state if key[0] == "argument"}
        draw_args = {key[1] for key in self.live_state if key[0] == "draw"}
        return {arg: self._arg_origin(arg, cockpit_args, draw_args) for arg in cockpit_args | draw_args
                if not self._has_arg_name(arg, self.reference.get(arg, []))}

    def on_reference_loaded(self, table_aircraft=None) -> None:
        """Tables > Reference was loaded or generated by the user: the parser looks once for
        the names of the arguments DCS is passing that the table leaves unnamed (as soon as
        the aircraft being flown is known)."""
        self._addendum_pending = True
        self._addendum_table_aircraft = table_aircraft
        self._start_table_addendum()

    def _start_table_addendum(self) -> None:
        """Start looking up the names of unnamed arguments in the flown aircraft's files, in a background thread."""
        if not self._addendum_pending or not self.log_path or self._addendum_thread is not None:
            return
        vehicle_name = aircraft_from_log(self.log_path)
        if (self._addendum_table_aircraft
                and not same_aircraft(self._addendum_table_aircraft, self._aircraft_label(vehicle_name), vehicle_name)):
            return       # the table is for another aircraft: it waits until that aircraft is flown
        self._addendum_pending = False
        unnamed = self._unnamed_args()
        if not unnamed:
            return
        aircraft_folder = self._aircraft_folders.get(vehicle_name)
        if aircraft_folder is None:
            aircraft_folder = find_aircraft_module_folder(vehicle_name, dcs_aircraft_roots(self.saved_games_dir))
        if aircraft_folder is None:           # never asked for: the current reference data is used as it is
            self._set_status(f"Table addendum skipped: the {vehicle_name} aircraft folder was not found")
            return
        self._aircraft_folders[vehicle_name] = aircraft_folder
        self._set_status(f"Searching {chosen_folder_name(aircraft_folder) or vehicle_name} for "
                         f"{len(unnamed)} unnamed arguments...")
        # The Lua is parsed on a worker thread so the window stays responsive; the result is
        # picked up by the log poll (Tk is only ever used from the main thread).
        self._addendum_result = None

        def work():
            """Background thread: look up the unnamed arguments and store the outcome for the main thread."""
            try:
                rows, warnings = generate_arg_addendum(aircraft_folder, unnamed)
                self._addendum_result = ("done", aircraft_folder, unnamed, rows, warnings)
            except Exception as error:                  # reported in the main thread
                self._addendum_result = ("error", aircraft_folder, unnamed, error, [])

        self._addendum_thread = threading.Thread(target=work, name="table-addendum", daemon=True)
        self._addendum_thread.start()

    def _check_table_addendum(self) -> None:
        """Called by the log poll: finish a search that has completed."""
        result = self._addendum_result
        if result is None:
            return
        self._addendum_result = None
        self._addendum_thread = None
        outcome, aircraft_folder, unnamed, payload, warnings = result
        if outcome == "error":
            self._set_status("Table addendum failed")
            messagebox.showerror("Table Addendum", f"Could not search {aircraft_folder}:\n\n{payload}",
                                 parent=self.host)
        else:
            self._save_table_addendum(aircraft_folder, unnamed, payload, warnings)
        self._start_table_addendum()                    # a table loaded meanwhile is searched next

    def _save_table_addendum(self, aircraft_folder, unnamed, rows, warnings) -> None:
        """A search finished: the names found go into Tables > Reference (by Arg #), and the
        Table Addendum file records only the arguments no name was found for."""
        vehicle_name = aircraft_from_log(self.log_path)
        found_args = {row["Arg #"] for row in rows}
        apply_names = getattr(self.host, "apply_found_arg_names", None)
        updated, added = apply_names(rows, unnamed) if apply_names is not None and rows else (0, 0)

        # The addendum: every argument searched for this aircraft that is still unnamed.  Each
        # search only covers the arguments DCS had passed by then, so the list builds up.
        searched = set(unnamed)
        kind_notes = {"cockpit": "Cockpit argument", "draw": "Draw argument", "both": "Cockpit and draw argument"}
        kinds = dict(unnamed)
        not_found_rows = []
        for arg in sorted(searched - found_args, key=natural_key):
            name, device, command = (self.reference.get(arg) or [("", "", "")])[0]
            not_found_rows.append({
                "Type": "", "Arg #": arg, "Arg Name": "",
                "Note": f"{kind_notes.get(kinds.get(arg), 'Argument')}; no name found",
                "Device": device, "Device #": "", "Command": command, "Command #": "",
            })
        label = chosen_folder_name(aircraft_folder) or vehicle_name
        folder = os.path.join(self.logger_dir, TABLE_UPDATES_FOLDER_NAME)
        path = os.path.join(folder, table_addendum_file_name(label))
        contents = {
            "aircraft": label,
            "aircraft_folder": aircraft_folder,
            "reference_table": self.reference_path or "",
            "generated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "table": not_found_rows,
        }
        try:
            os.makedirs(folder, exist_ok=True)
            with open(path, "w", encoding="utf-8") as json_file:
                json.dump(contents, json_file, indent=4, ensure_ascii=False)
        except OSError as error:
            messagebox.showerror("Table Addendum", f"Could not save:\n{path}\n\n{error}", parent=self.host)
            return
        message = (f"Names found for {len(rows)} of {len(unnamed)} unnamed arguments: Reference table "
                   f"updated ({updated} rows named, {added} rows added); "
                   f"{len(not_found_rows)} still unnamed in {os.path.basename(path)}")
        self._set_status(message)
        self._add_markers([LoggerRow((f"{message}: {path}",))])
        if warnings:
            self._add_markers([LoggerRow((f"Table addendum: {len(warnings)} Lua warnings while searching",))])

    def use_reference_rows(self, table_rows, source_path=None, source_rows=None) -> None:
        """Take over the rows of Tables > Reference ([{column: text}]); the editor calls this
        whenever that table changes (Generate, Load, an edit, Close).  Nothing is redrawn when
        the rows are the same as last time."""
        signature = (tuple(tuple(row.get(column, "") for column in TABLE_COLUMNS) for row in table_rows),
                     tuple(str(row.get("File Name", "")) for row in (source_rows or ())))
        if signature == self._reference_signature:
            return
        self._reference_signature = signature
        self.reference = reference_from_rows(table_rows)
        self.reference_path = source_path
        self._index_reference_rows(table_rows)
        self._index_source_files(table_rows, source_rows or ())
        self.reference_var.set(self._reference_summary_text(source_path))
        self._render_all_views()
        self._render_grouped()
        self._render_activity()

    def _reference_summary_text(self, source_path) -> str:
        """The "Reference: ..." line telling where the reference rows come from and how many."""
        if not self.reference:
            return "Reference: Tables > Reference is empty"
        entry_count = sum(len(matches) for matches in self.reference.values())
        source_prefix = f"{os.path.basename(source_path)}, " if source_path else ""
        return (f"Reference: Tables > Reference ({source_prefix}{entry_count} entries, "
                f"{len(self.reference)} arguments)")

    @staticmethod
    def _source_key(row) -> tuple:
        """The (Arg Name, Device, Command, Command #) texts that tie a Source tab row to a Reference row."""
        return tuple(str(row.get(column) or "").strip() for column in ("Arg Name", "Device", "Command", "Command #"))

    def _index_source_files(self, table_rows, source_rows) -> None:
        """Which source files each Reference row came from: the Source tab of the last Generate
        (matched on Arg Name, Device, Command and Command #) and the "found in" file of a row
        the table addendum added.  File names only; paths are never kept here."""
        shown_names = {}                             # lower-case -> shown name
        row_ids_by_file = {}
        rows_by_key = {}
        for row in table_rows:
            rows_by_key.setdefault(self._source_key(row), []).append(row)
        for source_row in source_rows:
            source_paths = self._source_row_paths(source_row)
            for row in self._table_rows_of_source_row(rows_by_key, source_row):
                for path in source_paths:
                    self._remember_source_file(shown_names, row_ids_by_file, path, row)
        self._index_found_in_notes(table_rows, shown_names, row_ids_by_file)
        self.file_names = sorted(shown_names.values(), key=str.lower)
        self.file_ref_ids = row_ids_by_file
        self._reset_unknown_file_filter()
        self.file_hint_var.set("" if self.file_names else
                               "(no source files known: Generate the Reference table to list them)")

    def _index_found_in_notes(self, table_rows, shown_names, row_ids_by_file) -> None:
        """Rows the table addendum added say in their Note which file they were "found in"."""
        for row in table_rows:
            found_in = re.search(r"found in (.+)$", str(row.get("Note") or ""))
            if found_in:
                self._remember_source_file(shown_names, row_ids_by_file, found_in.group(1).strip(), row)

    def _reset_unknown_file_filter(self) -> None:
        """Back to "all files" when the chosen file filter names a file no row came from."""
        chosen_file = self.file_filter_var.get().strip().lower()
        if chosen_file and chosen_file not in self.file_ref_ids:
            self.file_filter_var.set(ALL_FILES_OPTION)

    @staticmethod
    def _remember_source_file(names, ids, path_text, row) -> None:
        """Note that row came from the file at path_text (only its name is kept)."""
        base = os.path.basename(str(path_text).replace("\\", "/").rstrip("/"))
        if base:
            names.setdefault(base.lower(), base)
            ids.setdefault(base.lower(), set()).add(id(row))

    @staticmethod
    def _source_row_paths(source_row) -> list:
        """The source file paths (or names) a Source tab row lists."""
        paths = list(source_row.get(SOURCE_FILE_PATHS_KEY) or [])
        if not paths:
            paths = [name for name in str(source_row.get("File Name", "")).split(SOURCE_LIST_SEPARATOR) if name]
        return paths

    def _table_rows_of_source_row(self, rows_by_key, source_row) -> list:
        """The Reference rows a Source tab row belongs to (same key and, when it has one, Arg #)."""
        candidates = rows_by_key.get(self._source_key(source_row), [])
        source_arg = normalize_id_text(source_row.get("Arg #"))
        if source_arg:
            candidates = [row for row in candidates if normalize_id_text(row.get("Arg #")) == source_arg]
        return candidates

    # File filter, "not in the interface" and the orange rows
    def _file_filter(self) -> str:
        """The lower-case file name chosen in File Filter, or "" (partial text filters nothing)."""
        text = self.file_filter_var.get().strip().lower()
        return text if text in self.file_ref_ids else ""

    def _on_file_filter_changed(self) -> None:
        """Redraw the tables after the file filter changed."""
        self._render_all_views()
        self._render_activity()

    def _row_status(self, line_type, parameter, entry=None):
        """(Reference rows, held by the interface, orange) for one logged value.  The Reference
        rows are those of the argument / command (just the row of `entry` when it is given);
        the value is "held" when a device of the interface holds the ids of one of them (or,
        without Reference rows, its own Arg # / Device # / Command #); it is orange when it has
        Reference rows with ids and none is held."""
        rows = []
        if entry is not None and line_type in ARGUMENT_TYPES:
            rows = list(self.reference_entry_rows.get((_normalise_arg(parameter), tuple(entry)), []))
        if not rows:
            rows = self._reference_rows_for(line_type, parameter)
        match_keys = self._interface_match_keys()
        row_keys = self._match_keys_of_rows(rows)
        if row_keys:
            is_held = any(row_key in match_keys for row_key in row_keys)
            return rows, is_held, not is_held
        own_ids = None if rows else self._own_ids_of_parameter(line_type, parameter)
        if own_ids is None:
            return rows, False, False
        own_key = table_row_match_key(*own_ids)
        return rows, own_key is not None and own_key in match_keys, False

    @staticmethod
    def _match_keys_of_rows(rows) -> list:
        """The match keys of the Reference rows that have ids (rows without any are left out)."""
        row_keys = (table_row_match_key(row.get("Arg #"), row.get("Device #"), row.get("Command #"))
                    for row in rows)
        return [row_key for row_key in row_keys if row_key is not None]

    def _own_ids_of_parameter(self, line_type, parameter):
        """(Arg #, Device #, Command #) a logged value stands for on its own, or None."""
        if line_type in ARGUMENT_TYPES:
            return (parameter, "", "")
        if line_type == "command" and self._command_ids(parameter):
            return ("",) + self._command_ids(parameter)
        return None

    def _status_visible(self, line_type, parameter, entry=None):
        """(shown, orange) after File Filter and "Only values not in the interface"."""
        rows, held, orange = self._row_status(line_type, parameter, entry)
        file_name = self._file_filter()
        if file_name:
            wanted = self.file_ref_ids.get(file_name, ())
            if not any(id(row) in wanted for row in rows):
                return False, orange
        if self.not_in_interface_var.get() and held:
            return False, orange
        return True, orange

    def seen_ids(self):
        """(Arg #s, (Device #, Command #) pairs) of every value the logger has seen, for the
        orange rows of the Reference table."""
        args, commands = set(), set()
        for state in (self.live_state, self.tracker_state):
            for key in state:
                line_type, parameter = key[0], key[1]
                if line_type in ARGUMENT_TYPES:
                    args.add(normalize_id_text(parameter))
                elif line_type == "command" and self._command_ids(parameter):
                    commands.add(self._command_ids(parameter))
        args.discard("")
        return args, commands

    def refresh_interface_state(self) -> None:
        """The interface changed: redraw the logger's rows (their orange colour)."""
        if self.views_built:
            self._render_all_views()
        self._render_activity()

    def _schedule_seen_notify(self) -> None:
        """Tell the editor shortly (once) that the set of seen parameters changed."""
        if self._seen_job is None:
            try:
                self._seen_job = self.host.after(1500, self._notify_seen)
            except tk.TclError:
                self._seen_job = None

    def _notify_seen(self) -> None:
        """Ask the editor to refresh the Reference table highlights."""
        self._seen_job = None
        callback = getattr(self.host, "refresh_reference_highlight", None)
        if callback is not None:
            callback()

    # The aircraft being flown
    def _aircraft_folder_for(self, vehicle_name):
        """The aircraft folder of a vehicle (remembered, else found from entry.lua); None
        when it is not found."""
        folder = self._aircraft_folders.get(vehicle_name)
        if folder is None:
            folder = find_aircraft_module_folder(vehicle_name, dcs_aircraft_roots(self.saved_games_dir))
            if folder is not None:
                self._aircraft_folders[vehicle_name] = folder
        return folder

    def _aircraft_label(self, vehicle_name):
        """'FA-18C_hornet' -> 'FA-18C' (its aircraft folder's name), else the vehicle name."""
        folder = self._aircraft_folder_for(vehicle_name)
        return chosen_folder_name(folder) if folder else vehicle_name

    def _check_running_aircraft(self) -> None:
        """Called by the log poll once log lines arrive.  When DCS is writing a log for an
        aircraft the logger has not seen yet in this session, the reference table is checked
        against it (see _on_aircraft_detected).  A log left from an earlier session does not
        count until DCS writes to it again."""
        if not self.log_path or self._aircraft_check_busy:
            return
        try:
            if os.path.getmtime(self.log_path) < self._session_start:
                return
        except OSError:
            return
        vehicle_name = aircraft_from_log(self.log_path)
        if vehicle_name == self._detected_vehicle:
            return
        self._detected_vehicle = vehicle_name
        self._aircraft_check_busy = True
        try:
            self._on_aircraft_detected(vehicle_name)
        finally:
            self._aircraft_check_busy = False

    def _on_aircraft_detected(self, vehicle_name) -> None:
        """A new aircraft is being flown.  The logger never asks for an aircraft file or folder:
        it works with the reference data that is loaded (Reference Data > Current Data).  When a
        table is loaded and still waiting, the names of the arguments it leaves unnamed are looked
        for (on_reference_loaded), when the aircraft's folder is found by itself."""
        info = getattr(self.host, "current_reference_info", None)
        has_table = info()[0] if info is not None else bool(self.reference)
        if has_table:
            self._start_table_addendum()      # the reference data already loaded is used as it is

    def reference_load_allowed(self, table_aircraft) -> bool:
        """Asked before a table is loaded into Tables > Reference: once the logger generated the
        table for the aircraft being flown, a table of another aircraft is refused (and the
        current table kept).  A table whose aircraft cannot be told is allowed."""
        if not self._locked_aircraft or not table_aircraft:
            return True
        locked_label, vehicle_name = self._locked_aircraft
        if same_aircraft(table_aircraft, locked_label, vehicle_name):
            return True
        messagebox.showerror(
            "Load Reference Table",
            f"This reference table is for {table_aircraft}, but {locked_label} is being flown.\n\n"
            "The table was not loaded; the current table is kept.", parent=self.host)
        return False

    def refresh_colors(self) -> None:
        """The editor changed its colour scheme: recolour the logger's open windows (the tab
        itself is redrawn by build_ui)."""
        for window in (self.activity_window, self.grouped_window):
            if window is not None:
                try:
                    window.configure(bg=PANEL_BG)
                except tk.TclError:
                    pass

    # Grouped Commands and the interface (Add Device(s), green rows)
    _COMMAND_PARAMETER = re.compile(r"^(?:Dev\s+(\d+)\s+)?[A-Za-z_]\w*\(\s*([-+]?\d+(?:\.\d+)?)\s*\)$")

    def _index_entry_row(self, row):
        """Index a Reference row that has an Arg # by (Arg #, (Arg Name, device, command)) for the grouped parameters."""
        raw_arg = str(row.get("Arg #") or "").strip()
        if raw_arg:
            entry = (str(row.get("Arg Name") or "").strip(),
                     _name_with_number(str(row.get("Device") or "").strip(), str(row.get("Device #") or "").strip()),
                     _name_with_number(str(row.get("Command") or "").strip(), str(row.get("Command #") or "").strip()))
            self.reference_entry_rows.setdefault((_normalise_arg(raw_arg), entry), []).append(row)

    def _index_number_row(self, row):
        """Index a Reference row by its Arg # and by its (Device #, Command #)."""
        arg = normalize_id_text(row.get("Arg #"))
        device = normalize_id_text(row.get("Device #"))
        command = normalize_id_text(row.get("Command #"))
        if arg:
            self.reference_rows_by_arg.setdefault(arg, []).append(row)
        if command:
            self.reference_rows_by_command.setdefault((device, command), []).append(row)
            self.reference_rows_by_command.setdefault(("", command), []).append(row)

    def _index_reference_rows(self, table_rows) -> None:
        """Keep the Reference rows by Arg # and by (Device #, Command #), so a grouped
        parameter can be matched to its rows and to the devices of the interface."""
        self.reference_rows_by_arg = {}
        self.reference_rows_by_command = {}
        self.reference_entry_rows = {}
        for row in table_rows:
            self._index_entry_row(row)
            self._index_number_row(row)

    def _command_ids(self, parameter):
        """'Dev 023 performClickableAction(3001)' -> ('23', '3001'); 'LoSetCommand(71)' ->
        ('', '71'); None for anything else."""
        match = self._COMMAND_PARAMETER.match(str(parameter).strip())
        if not match:
            return None
        return normalize_id_text(match.group(1) or ""), normalize_id_text(match.group(2))

    def _reference_rows_for(self, line_type, parameter) -> list:
        """The Reference rows of a parameter: by Arg # for cockpit / draw arguments, by
        Device # and Command # for a command received."""
        if line_type in ARGUMENT_TYPES:
            return list(getattr(self, "reference_rows_by_arg", {}).get(normalize_id_text(parameter), []))
        if line_type == "command":
            ids = self._command_ids(parameter)
            if ids:
                return list(getattr(self, "reference_rows_by_command", {}).get(ids, []))
        return []

    def _parameter_name(self, line_type: str, parameter: str) -> str:
        """The Arg Name the reference table gives this parameter ("" when it has none)."""
        names = []
        for row in self._reference_rows_for(line_type, parameter):
            name = str(row.get("Arg Name") or "").strip()
            if name and name not in names:
                names.append(name)
        return " / ".join(names)

    def _interface_match_keys(self):
        """Every id combination held by a device of the interface (from the editor)."""
        match_keys = getattr(self.host, "table_added_match_keys", None)
        try:
            return match_keys() if match_keys else set()
        except Exception:
            return set()

    def _configure_grouped_tags(self) -> None:
        """Colour the rows already held by an interface device, using the theme's added-row colour."""
        theme_name = getattr(self.host, "_theme_name", "default")
        colour = ADDED_ROW_BACKGROUND.get(theme_name, ADDED_ROW_BACKGROUND.get("dark", "#1f4a2e"))
        self.grouped_view.tree.tag_configure("in_interface", background=colour)

    def _grouped_rows(self) -> list:
        """One row per Reference row of every grouped parameter (one plain row when it has
        none).  A row is green when its Arg # / Device # / Command # (whichever it has) are
        already held by a device in the interface."""
        match_keys = self._interface_match_keys()
        self.grouped_row_ids = {}       # row key -> (Arg #, Device #, Command #)
        rows = []
        for line_type, parameter in self.grouped_keys:
            for name, device, command, ids in self._grouped_entries(line_type, parameter):
                key = (line_type, parameter, name, device, command)
                if key in self.grouped_removed:
                    continue
                self.grouped_row_ids[key] = ids
                rows.append(self._grouped_row(key, ids, match_keys))
        return rows

    @staticmethod
    def _grouped_row(key, ids, match_keys) -> "LoggerRow":
        """The table row of one grouped entry; tagged "in_interface" when a device holds its ids."""
        line_type, parameter, name, device, command = key
        row_match_key = table_row_match_key(*ids) if any(ids) else None
        is_in_interface = row_match_key is not None and row_match_key in match_keys
        values = (TYPE_NAMES.get(line_type, line_type), parameter, name, device, command)
        return LoggerRow(values, (line_type, parameter), key, ("in_interface",) if is_in_interface else ())

    def _grouped_entries(self, line_type, parameter) -> list:
        """[(name, device, command, (Arg #, Device #, Command #))] for one grouped parameter: one
        per Reference row, or a single plain entry when it has none."""
        entries = []
        for row in self._reference_rows_for(line_type, parameter):
            ids = (normalize_id_text(row.get("Arg #")), normalize_id_text(row.get("Device #")),
                   normalize_id_text(row.get("Command #")))
            entries.append((
                str(row.get("Arg Name") or "").strip(),
                _name_with_number(str(row.get("Device") or "").strip(), ids[1]),
                _name_with_number(str(row.get("Command") or "").strip(), ids[2]),
                ids))
        if not entries:
            ids = self._ids_of_unlisted_parameter(line_type, parameter)
            entries.append(("", ids[1], ids[2], ids))
        return entries

    def _ids_of_unlisted_parameter(self, line_type, parameter) -> tuple:
        """(Arg #, Device #, Command #) of a parameter that has no Reference row."""
        if line_type in ARGUMENT_TYPES:
            return (normalize_id_text(parameter), "", "")
        if line_type == "command" and self._command_ids(parameter):
            return ("",) + self._command_ids(parameter)
        return ("", "", "")

    def add_devices_from_group(self) -> None:
        """Add Device(s): select the Reference rows of the chosen Grouped Commands rows (all
        rows when none is selected) in Tables > Reference and start Build Device on them."""
        if self.grouped_view is None:
            return
        keys = self.grouped_view.selected_keys() or self.grouped_view.keys()
        ids = [self.grouped_row_ids.get(key) for key in keys]
        ids = [row_ids for row_ids in ids if row_ids and any(row_ids)]
        if not ids:
            messagebox.showinfo("Add Device(s)", "There are no Grouped Commands rows with an Arg #, "
                                "Device # or Command # to build a device from.", parent=self.grouped_window)
            return
        build = getattr(self.host, "build_devices_for_logger", None)
        if build is None:
            return
        found = build(ids)
        if not found:
            messagebox.showinfo("Add Device(s)", "None of these rows are in the table in Tables > Reference, "
                                "so no device can be built from them.", parent=self.grouped_window)
            return
        self._render_grouped()


class AircraftDataTab:
    """The Aircraft Data tab (Argument Logger): the editor side of the logger and of the arg names it finds."""

    def _build_aircraft_data_tab(self):
        """Build the Argument Logger tab (drawn by the logger, which keeps its data across rebuilds)."""
        # ---- Argument Logger: drawn by the logger, which keeps its data across rebuilds.
        argument_logger_frame = tk.Frame(self._main_notebook, bg=PANEL_BG)
        self._main_notebook.add(argument_logger_frame, text=ARGUMENT_LOGGING_TAB_LABEL)
        self._argument_logger.build_ui(argument_logger_frame)


    # ---- Reference / Old References comparison
    def _send_reference_to_logger(self):
        """Give the Argument Logger the rows of Tables > Reference (its Arg Names, Devices and
        Commands).  Runs after every change of that table: it is part of the idle-time
        comparison that every change schedules."""
        panel = self._command_table_panel
        if panel is None or not panel.winfo_exists():
            return
        table_rows = [row for _row_id, row in panel.rows_with_ids()]
        self._argument_logger.use_reference_rows(table_rows, panel.current_file_path, self._source_rows)

    def logger_seen_ids(self):
        """(Arg #s, (Device #, Command #) pairs) the Argument Logger has seen."""
        logger = getattr(self, "_argument_logger", None)
        return logger.seen_ids() if logger is not None else (set(), set())

    def build_devices_for_logger(self, id_rows):
        """Add Device(s) in the logger's Grouped Commands: select the rows of Tables >
        Reference whose (Arg #, Device #, Command #) are in id_rows, show that tab and run
        Build Device on them.  Returns the number of rows selected (0: none were found)."""
        panel = self._command_table_panel
        if panel is None or not panel.winfo_exists():
            return 0
        wanted_ids = {tuple(normalize_id_text(value) for value in ids) for ids in id_rows}
        matched_row_ids = [row_id for row_id in panel.table_view.get_children()
                           if panel.row_id_texts(row_id) in wanted_ids]
        if not matched_row_ids:
            return 0
        self._select_tab_by_label(COMMAND_TABLE_TAB_LABEL)
        panel.table_view.selection_set(matched_row_ids)
        panel.table_view.see(matched_row_ids[0])
        self.update_idletasks()
        panel.build_device_from_selected_row()
        return len(matched_row_ids)

    def apply_found_arg_names(self, found_rows, arg_kinds):
        """The Argument Logger found names for arguments the Reference table leaves unnamed
        (found_rows in the table format; arg_kinds {Arg #: "cockpit" / "draw" / "both"}).
        Reference rows with that Arg # and no Arg Name (or only the number) get the name; an
        argument with no row gets a new row.  A draw-only argument never renames a cockpit row
        of the same number: it gets its own row.  The table is marked unsaved.  Returns
        (rows named, rows added)."""
        panel = self._command_table_panel
        if panel is None or not panel.winfo_exists():
            return 0, 0
        panel.finish_cell_edit(True)
        rows_by_arg = {}
        for row_id, table_row in panel.rows_with_ids():
            rows_by_arg.setdefault(normalize_id_text(table_row.get("Arg #", "")), []).append((row_id, table_row))
        named_count = added_count = 0
        for found_row in found_rows:
            arg_text = found_row["Arg #"]
            matching_rows = rows_by_arg.get(normalize_id_text(arg_text), [])
            if arg_kinds.get(arg_text) != "draw" and matching_rows:
                named_count += self._name_unnamed_rows(panel, matching_rows, arg_text, found_row["Arg Name"])
                continue
            panel.table_view.insert("", tk.END, values=panel.row_to_cell_texts(found_row))
            added_count += 1
        if named_count or added_count:
            panel.mark_unsaved()
        return named_count, added_count

    @staticmethod
    def _name_unnamed_rows(panel, matching_rows, arg_text, arg_name) -> int:
        """Give the rows with no Arg Name (or only the number) the found name; returns how many changed."""
        named_count = 0
        for row_id, table_row in matching_rows:
            current_name = table_row.get("Arg Name", "").strip()
            if (not current_name or current_name == arg_text) and panel.set_cell_text(row_id, "Arg Name", arg_name):
                named_count += 1
        return named_count
