"""JSON Controls tab of the Helios Interface Editor."""

import copy
import json
import re
import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox

from Common import (
    ACCENT, ACCENT2, BALL_AXIS_DEFAULTS, BALL_ROTATION_TYPE, BORDER, COLLISIONS_TAB_LABEL, DANGER_BG,
    DANGER_FG, DARK_BG, DCS_LEADER, DEFAULT_AXIS_FORMAT, DEFAULT_DRAWING_FORMAT, DEFAULT_FLAG_FORMAT,
    DEFAULT_NETWORK_FORMAT, DEFAULT_PUSHBUTTON_FORMAT, DEFAULT_ROTARY_FORMAT, DEFAULT_SCALED_FORMAT,
    DEFAULT_SWITCH_FORMAT, DESCRIPTION_BY_TYPE, DEVICES_TAB_LABEL, FONT_HEAD, FONT_MONO, FONT_TITLE,
    FONT_UI, FULL_VIEW_TAB_LABEL, HELIOS_TYPES, MID_BG, PANEL_BG, ROW_EVEN, ROW_ODD, SORT_METHODS,
    SUCCESS, TAB_LABELS, TEXT_HEAD, TEXT_PRI, TEXT_SEC, WARN, _as_id_str, _switch_default_action_id,
    best_effort_ids, center_over, centered_position_on_parent, clamp_rect_to_monitor,
    device_action_sort_key, device_name_lookup, device_names_as_shown, first_export, format_float,
    function_signature, get_monitor_workarea, get_primary_action_id, get_primary_device_id,
    import_names, make_blank_entry, menu_state, place_beside, prettify_label, register_theme_consumer,
    scaled_value_uses_base_scale, set_primary_action_id, set_primary_device_id, to_int,
)
(CommandTablePanel, SelectionWindow, build_added_match_keys, parse_number_or_none,) = import_names(
    "Tabs.Reference Data", "CommandTablePanel", "SelectionWindow", "build_added_match_keys",
    "parse_number_or_none")

register_theme_consumer(globals())


UNIT_GROUPS = [
    ("Generic Units", ["NoValue", "Numeric", "Text", "Boolean"]),
    ("Angle Units", ["Radians", "Degrees"]),
    ("Temperature Units", ["Celsius"]),
    ("Distance Units", ["Meters", "Kilometers", "Feet", "Miles", "NauticalMiles"]),
    ("Revolution Units", ["RPMPercent"]),
    ("Time Units", ["Seconds", "Minutes", "Hours"]),
    ("Mass Units", ["Pounds", "Kilograms"]),
    ("Area Units", ["SquareInch", "SquareFoot", "SquareCentimeter"]),
    ("Speed Units", ["MetersPerSecond", "FeetPerSecond", "FeetPerMinute", "MilesPerHour", "Knots", "KilometersPerHour"]),
    ("Mass Flow Units", ["PoundsPerHour"]),
    ("Pressure Units", ["PoundsPerSquareInch", "PoundsPerSquareFoot", "InchesOfMercury", "MilimetersOfMercury", "Millibar", "Bar", "KilgramsForcePerSquareCentimeter"]),
    ("Volume Units", ["Liters"]),
    ("Electrical Units", ["Volts"]),
]


# Columns that hold DCS IDs. They are validated as positive integers and sorted
# numerically (not as strings) when the user clicks a column header.
ID_COLUMNS = {
    "id",
    "btn_deviceId", "pushId", "releaseId",
    "set_deviceId", "set_actionId",
    "inc_deviceId", "inc_actionId", "dec_deviceId", "dec_actionId",
    "deviceId", "actionId",
}


# Grid columns whose cell values are centred within their column. Covers every
# ID-type column plus the axis bounds, switch positions and calibration-point
# counts. Text columns (device, name, description) stay left-aligned.
CENTERED_COLUMNS = set(ID_COLUMNS) | {"argumentMin", "argumentMax", "positions", "points"}


# Optional (key, label) id fields validated per helios type by the entry dialog,
# in addition to the always-required Export ID(Arg).
_OPTIONAL_ID_CHECKS_BY_TYPE = {
    DCS_LEADER + "PushButton": [
        ("btn_deviceId", "Device ID"), ("pushId", "Push ID"), ("releaseId", "Release ID")],
    DCS_LEADER + "Axis": [
        ("set_deviceId", "Set Device ID"), ("set_actionId", "Set Action ID")],
    DCS_LEADER + "RotaryEncoder": [
        ("inc_deviceId", "Increment Device ID"), ("inc_actionId", "Increment Action ID"),
        ("dec_deviceId", "Decrement Device ID"), ("dec_actionId", "Decrement Action ID")],
    DCS_LEADER + "Switch": [
        ("deviceId", "Device ID"), ("switch_actionId", "Action ID (default)")],
}


# Entry-save dispatch. The methods stay separate for clarity, but the lookup
# table is shared instead of being rebuilt every time a row is saved.
ENTRY_FIELD_SAVER_NAMES = {
    DCS_LEADER + "PushButton": "_save_pushbutton",
    DCS_LEADER + "Axis": "_save_axis",
    DCS_LEADER + "NetworkValue": "_save_network",
    DCS_LEADER + "ScaledNetworkValue": "_save_scaled",
    BALL_ROTATION_TYPE: "_save_ball",
    DCS_LEADER + "RotaryEncoder": "_save_rotary",
    DCS_LEADER + "Switch": "_save_switch",
    DCS_LEADER + "DrawingValue": "_save_drawing",
}


def positive_int_or_none(value):
    """Interpret an ID-field value.
    Returns:
      None        -> the field was blank
      int (> 0)   -> a valid positive integer ID
      False       -> the field held something that is not a positive integer
    """
    text = str(value).strip()
    if text == "":
        return None
    try:
        if text.lstrip("+").isdigit():
            number = int(text)
            return number if number > 0 else False
        as_float = float(text)
        if as_float.is_integer() and as_float > 0:
            return int(as_float)
    except (ValueError, TypeError):
        pass
    return False


def convert_entry_type(entry, new_type):
    """Build a fresh entry of `new_type` that preserves the common fields and the
    export id from `entry`, carrying the primary device id where it maps cleanly.
    All other type-specific fields are reset to the new type's defaults."""
    new_entry = make_blank_entry(new_type)
    new_entry["device"]      = entry.get("device", "")
    new_entry["name"]        = entry.get("name", "")
    # Always re-stamp the description with the destination type's default.
    new_entry["description"] = DESCRIPTION_BY_TYPE.get(new_type) or entry.get("description", "")
    # Preserve the export id (first export) so existing wiring/links stay intact.
    old_exports = entry.get("exports", [{}])
    old_id = old_exports[0].get("id", "") if old_exports else ""
    if new_entry.get("exports"):
        new_entry["exports"][0]["id"] = to_int(old_id)
    # Best-effort device-id and action-id carryover between the two types.
    set_primary_device_id(new_entry, get_primary_device_id(entry))
    set_primary_action_id(new_entry, get_primary_action_id(entry))
    return new_entry


def matching_function(functions, remembered):
    """The function in `functions` with the same signature as `remembered` (or None)."""
    if remembered is None:
        return None
    wanted = function_signature(remembered)
    for function in functions:
        if function_signature(function) == wanted:
            return function
    return None


def find_last_saved_function(editor, helios_type):
    """The function of this type that was saved most recently in this session (highest
    _saved_session_index), falling back to the editor's remembered last-saved function. That
    row is shown with a star."""
    best = None
    best_index = -1
    for function in editor._data.get("functions", []):
        if function.get("heliosType") != helios_type:
            continue
        saved_index = function.get("_saved_session_index", -1)
        if saved_index > best_index:
            best = function
            best_index = saved_index

    if best is not None:
        return best

    last_saved = getattr(editor, "_last_saved_function", None)
    if last_saved is not None and last_saved.get("heliosType") == helios_type:
        return matching_function(editor._data.get("functions", []), last_saved) or last_saved
    return None


def duplicate_last(editor, helios_type):
    """Duplicate the most recently saved device of `helios_type` within
    the given `editor` instance. Clears export ids and refreshes the UI.
    """
    last_saved = find_last_saved_function(editor, helios_type)
    if last_saved is None:
        messagebox.showinfo("No Entry", "No previous saved entry to duplicate for this tab.", parent=editor)
        return

    entry = copy.deepcopy(last_saved)
    for export_entry in entry.get("exports", []):
        export_entry["id"] = ""
    entry["name"] = (entry.get("name", "") or "") + " (copy)"
    entry[ADDED_FLAG] = True
    editor._push_undo_state()
    editor._data["functions"].append(entry)
    editor._last_added_device = entry.get("device", "")
    editor._last_added_device_id = get_primary_device_id(entry)
    editor._last_added_function = entry
    editor._mark_saved(entry)                    # the copy now carries the star of its category
    editor._sort_functions()
    editor._refresh_all()
    editor._update_max_id()

    # Select the duplicated entry and immediately open it for editing.
    for index, function in enumerate(editor._data["functions"]):
        if function is entry:
            editor._select_tab(helios_type)
            editor._select_function(helios_type, index)
            editor._edit_entry(helios_type)
            break


def duplicate_selected(editor, helios_type):
    """Duplicate the currently selected row in the given `editor` tab.
    Clears export ids and opens the duplicate for editing."""
    tree = editor._trees.get(helios_type)
    if tree is None:
        return
    selection = tree.selection()
    if not selection:
        messagebox.showinfo("No Selection", "Select a row to duplicate.", parent=editor)
        return
    if len(selection) > 1:
        messagebox.showinfo("Select One",
                            "Duplicate Selected works on a single row — select just one.",
                            parent=editor)
        return
    item_id = selection[0]
    tags = tree.item(item_id, "tags")
    function_index = int(tags[0]) if tags else -1
    if function_index < 0:
        return

    original = editor._data["functions"][function_index]
    entry = copy.deepcopy(original)
    entry["_created_session_index"] = editor._next_created_session_index
    editor._next_created_session_index += 1
    for export_entry in entry.get("exports", []):
        export_entry["id"] = ""
    entry["name"] = (entry.get("name", "") or "") + " (copy)"
    entry[ADDED_FLAG] = True
    editor._push_undo_state()
    editor._data["functions"].append(entry)
    editor._last_added_device = entry.get("device", "")
    editor._last_added_device_id = get_primary_device_id(entry)
    editor._last_added_function = entry
    editor._mark_saved(entry)                    # the copy now carries the star of its category
    editor._sort_functions()
    editor._refresh_all()
    editor._update_max_id()

    for index, function in enumerate(editor._data["functions"]):
        if function is entry:
            editor._select_tab(helios_type)
            editor._select_function(helios_type, index)
            editor._edit_entry(helios_type)
            break


# ---- Dialog base
class EntryDialog(tk.Toplevel):
    """Modal dialog for adding or editing one Helios function of any type."""
    def __init__(self, parent, title, helios_type, existing=None, functions=None, edit_index=None):
        """Build the modal Add / Edit dialog for one Helios function of helios_type. existing
        pre-fills the fields (an entry being edited, or a seed for a new one); functions is
        the whole profile, used for the duplicate-id checks; edit_index is the edited
        function's position (None when adding). result is the finished entry, or None when
        cancelled."""
        super().__init__(parent)
        self.withdraw()
        self._parent = parent
        self.transient(parent)
        self.title(title)
        self.helios_type = helios_type
        self.functions = functions or []
        self.edit_index = edit_index
        self.result = None
        if helios_type == DCS_LEADER + "ScaledNetworkValue":
            self._prepare_scaled_format(existing)

        self.configure(bg=DARK_BG)
        self.resizable(True, True)
        self.grab_set()

        self._vars = {}
        self._position_vars = []
        # Last shared switch Action ID actually set by the user via the shared
        # field, used by the propagation trace to tell "still following the
        # default" from a manually typed value. Starts unset (None) so the
        # first real edit propagates to every position field.
        self._switch_action_prev = None
        self._position_count_var = tk.IntVar(value=2)
        self._min_var = tk.DoubleVar(value=0.0)
        self._max_var = tk.DoubleVar(value=1.0)
        # When True the auto-generated switch position values are assigned in
        # reverse (decreasing) order (toggled by the "Swap Position Values"
        # button); names stay anchored to their rows. Defaults to True so new
        # switches, and newly added positions on them, list argument values in
        # decreasing order by default.
        self._positions_reversed = True
        # Per-position Action ID sub-rows are hidden by default; the Positions
        # header button toggles them on.
        self._show_position_actions = False
        self._position_action_button = None
        # ScaledNetworkValue calibration points (dynamic, like switch positions)
        self._calibration_point_vars = []
        self._calibration_point_count_var = tk.IntVar(value=2)
        self._ball_axis_enabled_vars = {}
        self._ball_axis_point_counts = {}
        # Debounce timers: rebuild the position / point rows only once the user
        # has paused typing, so a multi-digit count (e.g. "12") doesn't rebuild
        # at "1" first and throw away rows in between.
        self._position_rebuild_after = None
        self._calibration_rebuild_after = None

        self._build_ui(existing)
        self._auto_fit_dialog_to_content(center_on_parent=True, force_recenter=True)
        self.deiconify()

    def _label(self, parent, text, sub=False):
        """A dialog label; sub=True uses the secondary (dimmer) text colour."""
        colour = TEXT_SEC if sub else TEXT_HEAD
        return tk.Label(parent, text=text, bg=DARK_BG, fg=colour, font=FONT_UI)

    def _entry(self, parent, width=28):
        """A text box in the dialog's style (flat, monospace, accent outline when focused)."""
        return tk.Entry(parent, width=width, bg=MID_BG, fg=TEXT_PRI, insertbackground=TEXT_PRI,
                        relief="flat", font=FONT_MONO,
                        highlightthickness=1, highlightcolor=ACCENT, highlightbackground=BORDER)

    def _row(self, parent, label, key, default="", sub=False, row=None):
        """Add a 'label + text box' row for field key with a default value, remember its
        StringVar in self._vars, and return the next free grid row."""
        row_index = row if row is not None else len(self._vars)
        self._label(parent, label, sub).grid(row=row_index, column=0, sticky="w", padx=(8, 4), pady=3)
        var = tk.StringVar(value=str(default))
        entry_widget = self._entry(parent)
        entry_widget.configure(textvariable=var)
        entry_widget.grid(row=row_index, column=1, sticky="ew", padx=(0, 8), pady=3)
        self._vars[key] = var
        return row_index + 1

    def _bool_dropdown_row(self, parent, label, key, default=False, row=None):
        """A label + readonly True/False dropdown, stored in self._vars like
        a normal text row ("True"/"False" strings)."""
        row_index = row if row is not None else len(self._vars)
        self._label(parent, label).grid(row=row_index, column=0, sticky="w", padx=(8, 4), pady=3)
        var = tk.StringVar(value="True" if self._coerce_bool_value(default) else "False")
        combo = ttk.Combobox(parent, textvariable=var, values=["False", "True"],
                             state="readonly", width=6, font=FONT_MONO, style="Dark.TCombobox")
        combo.grid(row=row_index, column=1, sticky="w", padx=(0, 8), pady=3)
        self._vars[key] = var
        return row_index + 1

    def _prepare_scaled_format(self, existing):
        """Remember both ways a Scaled Network Value can be written (base value + scale, or
        calibration points) so switching between them in the dialog loses nothing, and which one
        the entry uses now."""
        existing = existing or {}
        blank_scaled = make_blank_entry(self.helios_type)
        self._scaled_format_cache = copy.deepcopy(existing.get("_scaledFormatCache"))
        if not isinstance(self._scaled_format_cache, dict):
            self._scaled_format_cache = {
                "base": {"baseValue": str(existing.get("baseValue", "0.0")), "scale": str(existing.get("scale", "1.0"))},
                "calibration": copy.deepcopy(existing.get("calibration")) or copy.deepcopy(blank_scaled["calibration"]),
            }
        self._scaled_format = existing.get("_scaledFormatActive")
        if self._scaled_format not in {"base", "calibration"}:
            self._scaled_format = "base" if scaled_value_uses_base_scale(existing) else "calibration"
        self._scaled_entry_seed = copy.deepcopy(existing or blank_scaled)

    def _auto_fit_dialog_to_content(self, center_on_parent=False, force_recenter=False):
        """Resize the dialog to fit content (grow or shrink) as dynamic rows
        are added or removed."""
        self.update_idletasks()
        monitor_left, monitor_top, monitor_right, monitor_bottom = get_monitor_workarea(self._parent)
        monitor_width = max(300, monitor_right - monitor_left)
        monitor_height = max(300, monitor_bottom - monitor_top)
        new_width, new_height = self._fitting_size(monitor_width, monitor_height)
        current_width = self.winfo_width()
        current_height = self.winfo_height()
        if (new_width == current_width and new_height == current_height) and not force_recenter:
            return

        if center_on_parent or not self.winfo_ismapped():
            try:
                position_x, position_y = centered_position_on_parent(self._parent, new_width, new_height)
            except Exception:  # noqa
                position_x, position_y = monitor_left, monitor_top
        else:
            position_x = self.winfo_x() - (new_width - current_width) // 2
            position_y = self.winfo_y() - (new_height - current_height) // 2
            position_x, position_y = clamp_rect_to_monitor(self._parent, position_x, position_y, new_width, new_height)
        self.geometry(f"{new_width}x{new_height}+{position_x}+{position_y}")

    def _fitting_size(self, monitor_width, monitor_height):
        """(width, height) that shows all the content, including the Save / Cancel row, and
        still fits the monitor."""
        requested_width = self._dialog_inner.winfo_reqwidth()
        requested_height = self._dialog_inner.winfo_reqheight()
        # Include non-scroll content (notably the bottom action button row) in
        # the fit budget so short dialogs still show Save/Cancel at high DPI.
        full_requested_width = self.winfo_reqwidth()
        full_requested_height = self.winfo_reqheight()
        needed_width_visual = requested_width + 80
        # Two-column form budget: left label + gap + right entry + paddings.
        needed_width_text = self._widest_label_pixels() + self._widest_value_pixels() + 240
        needed_width = min(max(needed_width_visual, needed_width_text, full_requested_width + 16),
                           max(320, monitor_width - 40))
        needed_height = min(max(requested_height + 80, full_requested_height + 16), max(240, monitor_height - 40))

        # Keep short value dialogs comfortably tall enough that their action
        # buttons remain visible on aggressive Windows DPI scaling.
        min_height_by_type = {
            DCS_LEADER + "NetworkValue": 360,
            DCS_LEADER + "FlagValue": 360,
        }
        target_min_height = min_height_by_type.get(self.helios_type)
        if target_min_height is not None:
            needed_height = max(needed_height, min(target_min_height, max(240, monitor_height - 40)))
        return needed_width, needed_height

    def _widest_label_pixels(self):
        """The widest label text anywhere in the dialog (used to size the label column)."""
        label_font = tkfont.Font(font=FONT_UI)
        widest = 0
        pending_widgets = [self._dialog_inner]
        while pending_widgets:
            widget = pending_widgets.pop()
            if isinstance(widget, tk.Label) and widget.cget("text"):
                widest = max(widest, label_font.measure(str(widget.cget("text"))))
            pending_widgets.extend(widget.winfo_children())
        return widest

    def _widest_value_pixels(self):
        """The widest value text among the dialog's entry fields."""
        value_font = tkfont.Font(font=FONT_MONO)
        value_vars = list(self._vars.values())
        value_vars += [var for position_vars in self._position_vars for var in position_vars]
        value_vars += [value_var for value_var, _mapped_var in self._calibration_point_vars]
        value_vars += [mapped_var for _value_var, mapped_var in self._calibration_point_vars]
        widest = 0
        for var in value_vars:
            try:
                text = str(var.get())
            except Exception:  # noqa
                text = ""
            if text:
                widest = max(widest, value_font.measure(text))
        return widest

    # ---- build
    def _section(self, parent, text, row):
        """Render a section header + divider; returns the next free grid row."""
        tk.Label(parent, text=text, bg=DARK_BG, fg=ACCENT, font=FONT_HEAD
                 ).grid(row=row, column=0, columnspan=2, sticky="w", padx=8, pady=(10, 2))
        tk.Frame(parent, bg=BORDER, height=1).grid(
            row=row + 1, column=0, columnspan=2, sticky="ew", padx=8)
        return row + 2

    def _build_pushbutton_fields(self, inner, entry, export, existing, row):
        """Push Button fields: export format, exported-every-frame, and the button mapping
        (device id, push / release ids and values). Returns the next free grid row."""
        row = self._section(inner, "Export Format", row)
        row = self._row(inner, "Format", "format",
                        export.get("format") or DEFAULT_PUSHBUTTON_FORMAT, row=row)
        row = self._bool_dropdown_row(inner, "Exported Every Frame", "isExportedEveryFrame",
                                      export.get("isExportedEveryFrame", False), row=row)
        row = self._section(inner, "Button Mapping", row)
        button = entry.get("buttons", [{}])[0]
        row = self._row(inner, "Device ID", "btn_deviceId", button.get("deviceId", ""), row=row)
        row = self._row(inner, "Push ID", "pushId", button.get("pushId", ""), row=row)
        row = self._row(inner, "Push Value", "pushValue", button.get("pushValue", 1.0), row=row)
        row = self._row(inner, "Release ID", "releaseId", button.get("releaseId", ""), row=row)
        row = self._row(inner, "Release Value", "releaseValue", button.get("releaseValue", 0.0), row=row)
        return row

    def _build_axis_fields(self, inner, entry, export, existing, row):
        """Axis fields: export format, exported-every-frame, loop, argument min / max and the
        'set' action's device / action ids. Returns the next free grid row."""
        row = self._section(inner, "Export Format", row)
        row = self._row(inner, "Format", "format",
                        export.get("format") or DEFAULT_AXIS_FORMAT, row=row)
        row = self._bool_dropdown_row(inner, "Exported Every Frame", "isExportedEveryFrame",
                                      export.get("isExportedEveryFrame", False), row=row)
        row = self._section(inner, "Axis Config", row)
        row = self._bool_dropdown_row(inner, "Loop", "loop", entry.get("loop", False), row=row)
        row = self._row(inner, "Argument Min",   "argumentMin",   entry.get("argumentMin", "0.0"), row=row)
        row = self._row(inner, "Argument Max",   "argumentMax",   entry.get("argumentMax", "1.0"), row=row)
        row = self._section(inner, "Set Action", row)
        set_action = entry.get("actions", {}).get("set", {})
        row = self._row(inner, "Device ID",  "set_deviceId",  set_action.get("deviceId", ""), row=row)
        row = self._row(inner, "Action ID",  "set_actionId",  set_action.get("actionId", ""), row=row)
        return row

    def _build_network_fields(self, inner, entry, export, existing, row):
        """Network Value fields: just the export format. Returns the next free grid row."""
        row = self._section(inner, "Export Format", row)
        return self._row(inner, "Format", "format",
                         export.get("format") or DEFAULT_NETWORK_FORMAT, row=row)

    def _build_flag_fields(self, inner, entry, export, existing, row):
        """Flag Value fields: just the export format. Returns the next free grid row."""
        row = self._section(inner, "Export Format", row)
        return self._row(inner, "Format", "format",
                         export.get("format") or DEFAULT_FLAG_FORMAT, row=row)

    def _build_drawing_fields(self, inner, entry, export, existing, row):
        """Drawing Value fields: export format, unit (same dropdown as Scaled Network Value),
        value description, and the aircraft draw argument. aircraftDrawArgument is its own
        editable field (defaulting to the Export ID(Arg) for a new entry, same as before, but
        changeable independently of it from then on). Returns the next free grid row."""
        row = self._section(inner, "Export Format", row)
        row = self._row(inner, "Format", "format",
                        export.get("format") or DEFAULT_DRAWING_FORMAT, row=row)
        self._add_drawing_unit_dropdown(inner, row, existing)
        row += 1
        row = self._row(inner, "Value Description", "valueDescription",
                        (existing or {}).get("valueDescription") or "Number with 0 being closed", row=row)
        default_draw_arg = (existing or {}).get("aircraftDrawArgument")
        if default_draw_arg in (None, ""):
            default_draw_arg = export.get("id", "")
        return self._row(inner, "Aircraft Draw Argument", "aircraftDrawArgument", default_draw_arg, row=row)

    def _add_drawing_unit_dropdown(self, inner, row, existing):
        """The Unit label and its drop-down button (a menu of the units, grouped) in a grid row;
        the chosen unit is kept in self._unit_var."""
        self._label(inner, "Unit").grid(row=row, column=0, sticky="w", padx=(8, 4), pady=3)
        initial_unit = (existing or {}).get("unit") or "Numeric"
        if initial_unit not in {unit for _, units in UNIT_GROUPS for unit in units}:
            initial_unit = "Numeric"
        self._unit_var = tk.StringVar(value=initial_unit)
        unit_button = tk.Frame(inner, bg=MID_BG, bd=0, highlightthickness=1,
                               highlightcolor=ACCENT, highlightbackground=BORDER)
        unit_button.grid(row=row, column=1, sticky="ew", padx=(0, 8), pady=3)
        unit_button.columnconfigure(0, weight=1)
        unit_text = tk.Label(unit_button, text=initial_unit, bg=MID_BG, fg=TEXT_PRI,
                             font=FONT_MONO, anchor="w")
        unit_text.grid(row=0, column=0, sticky="ew", padx=(4, 0), pady=2)
        unit_arrow = tk.Label(unit_button, text="▼", bg=MID_BG, fg=TEXT_HEAD,
                              font=FONT_UI, anchor="e")
        unit_arrow.grid(row=0, column=1, sticky="e", padx=(0, 4), pady=2)
        unit_menu = tk.Menu(unit_button, tearoff=False, bg=MID_BG, fg=TEXT_PRI)

        def open_unit_menu(event=None):
            """Unit button clicked: drop the list of units down just below the button."""
            unit_menu.tk_popup(unit_button.winfo_rootx(), unit_button.winfo_rooty() + unit_button.winfo_height())

        def set_unit(value):
            """Unit picked from the list: store it and show it on the button."""
            self._unit_var.set(value)
            unit_text.configure(text=value)

        for widget in (unit_button, unit_text, unit_arrow):
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", open_unit_menu)
        for group_name, units in UNIT_GROUPS:
            unit_menu.add_separator()
            unit_menu.add_command(
                label=group_name,
                command=lambda: None,
                font=(FONT_UI[0], FONT_UI[1] + 1, "bold"),
                foreground=TEXT_SEC,
                background=MID_BG,
                activebackground=MID_BG,
                activeforeground=TEXT_SEC,
            )
            for unit_name in units:
                unit_menu.add_command(label=unit_name, command=lambda value=unit_name: set_unit(value))

    def _debounce_calibration_points(self):
        """Rebuild the calibration point rows 0.5 s after the user stops typing a point count,
        instead of on every keystroke."""
        if self._calibration_rebuild_after is not None:
            try:
                self.after_cancel(self._calibration_rebuild_after)
            except Exception:  # noqa
                pass
        self._calibration_rebuild_after = self.after(500, lambda: self._build_calibration_points(None))

    @staticmethod
    def _coerce_bool_value(value, default=False):
        """Read a true / false setting that may be stored as a bool or as text ('1', 'true',
        'yes', 'on' ...); anything unrecognised gives default."""
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            text = value.strip().lower()
            if text in {"1", "true", "yes", "on"}:
                return True
            if text in {"0", "false", "no", "off", ""}:
                return False
        if value in (None, ""):
            return default
        return bool(value)

    def _build_scaled_fields(self, inner, entry, export, existing, row):
        """Scaled Network Value fields: export format, unit, value description, expose-
        unscaled, and either base value / scale or a table of calibration points (switchable
        with the format toggle button). Returns the next free grid row."""
        row = self._section(inner, "Export Format", row)
        row = self._row(inner, "Format", "format",
                        export.get("format") or DEFAULT_SCALED_FORMAT, row=row)
        row = self._add_scaled_format_toggle(inner, row)
        row = self._add_unit_dropdown(inner, existing, row)
        row = self._row(inner, "Value Description", "valueDescription",
                        (existing or {}).get("valueDescription", ""), row=row)

        self._expose_unscaled_var = tk.BooleanVar(
            value=self._coerce_bool_value((existing or {}).get("exposeunscaledvalue", existing is None), True)
        )
        expose_text_var = tk.StringVar(value="true" if self._expose_unscaled_var.get() else "false")
        self._expose_unscaled_var.trace_add(
            "write",
            lambda *_: expose_text_var.set("true" if self._expose_unscaled_var.get() else "false")
        )

        if self._scaled_format == "base":
            row = self._row(inner, "Base Value", "baseValue",
                            (existing or {}).get("baseValue", "0.0"), row=row)
            row = self._row(inner, "Scale", "scale",
                            (existing or {}).get("scale", "1.0"), row=row)
            return row
        return self._build_calibration_fields(inner, existing, row, expose_text_var)

    def _add_scaled_format_toggle(self, inner, row):
        """The button that switches between base value / scale and calibration points."""
        toggle_text = ("Use Calibration Points" if self._scaled_format == "base"
                       else "Use Base Value / Scale")
        tk.Button(
            inner,
            text=f"⇄  {toggle_text}",
            bg=ACCENT2,
            fg=DARK_BG,
            font=FONT_UI,
            relief="flat",
            padx=10,
            pady=3,
            cursor="hand2",
            command=self._toggle_scaled_format,
        ).grid(row=row, column=1, sticky="w", padx=(0, 8), pady=(2, 6))
        return row + 1

    def _add_unit_dropdown(self, inner, existing, row):
        """The Unit row: a button that drops down the list of units, grouped. Returns the next row."""
        self._label(inner, "Unit").grid(row=row, column=0, sticky="w", padx=(8, 4), pady=3)
        initial_unit = (existing or {}).get("unit") or "Numeric"
        if initial_unit not in {unit for _, units in UNIT_GROUPS for unit in units}:
            initial_unit = "Numeric"
        self._unit_var = tk.StringVar(value=initial_unit)
        unit_button = tk.Frame(inner, bg=MID_BG, bd=0, highlightthickness=1,
                               highlightcolor=ACCENT, highlightbackground=BORDER)
        unit_button.grid(row=row, column=1, sticky="ew", padx=(0, 8), pady=3)
        unit_button.columnconfigure(0, weight=1)

        unit_text = tk.Label(unit_button, text=initial_unit, bg=MID_BG, fg=TEXT_PRI,
                             font=FONT_MONO, anchor="w")
        unit_text.grid(row=0, column=0, sticky="ew", padx=(4, 0), pady=2)
        unit_arrow = tk.Label(unit_button, text="▼", bg=MID_BG, fg=TEXT_HEAD,
                              font=FONT_UI, anchor="e")
        unit_arrow.grid(row=0, column=1, sticky="e", padx=(0, 4), pady=2)

        unit_menu = tk.Menu(unit_button, tearoff=False, bg=MID_BG, fg=TEXT_PRI)
        for widget in (unit_button, unit_text, unit_arrow):
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", lambda _event: self._open_unit_menu(unit_button, unit_menu))
        self._fill_unit_menu(unit_menu, unit_text)
        return row + 1

    @staticmethod
    def _open_unit_menu(unit_button, unit_menu):
        """Unit button clicked in the Scaled Network Value fields: drop the list of units down
        just below the button so one can be picked."""
        unit_menu.tk_popup(unit_button.winfo_rootx(), unit_button.winfo_rooty() + unit_button.winfo_height())

    def _fill_unit_menu(self, unit_menu, unit_text):
        """Add each group heading and its units to the unit list."""
        for group_name, units in UNIT_GROUPS:
            unit_menu.add_separator()
            unit_menu.add_command(
                label=group_name,
                command=lambda: None,
                font=(FONT_UI[0], FONT_UI[1] + 1, "bold"),
                foreground=TEXT_SEC,
                background=MID_BG,
                activebackground=MID_BG,
                activeforeground=TEXT_SEC,
            )
            for unit_name in units:
                unit_menu.add_command(
                    label=unit_name,
                    command=lambda value=unit_name: self._set_unit(value, unit_text),
                )

    def _set_unit(self, value, unit_text):
        """Unit picked from the list: store it and show it on the button."""
        self._unit_var.set(value)
        unit_text.configure(text=value)

    def _build_calibration_fields(self, inner, existing, row, expose_text_var):
        """Calibration-point mode: the Expose Unscaled check box, Precision, the Min / Max range,
        the point count with its arrange / swap buttons, and the point table. Returns the next row."""
        self._label(inner, "Expose Unscaled Value").grid(
            row=row, column=0, sticky="w", padx=(8, 4), pady=3
        )
        tk.Checkbutton(
            inner,
            variable=self._expose_unscaled_var,
            textvariable=expose_text_var,
            bg=DARK_BG,
            fg=TEXT_PRI,
            selectcolor=MID_BG,
            activebackground=DARK_BG,
            activeforeground=TEXT_PRI,
            highlightthickness=0,
            relief="flat",
        ).grid(row=row, column=1, sticky="w", padx=(0, 8), pady=3)
        row += 1

        calibration = (existing or {}).get("calibration", {})
        precision_default = calibration.get("precision", (existing or {}).get("precision", 5))
        row = self._row(inner, "Precision", "cal_precision", precision_default, row=row)

        row = self._section(inner, "Calibration Points", row)
        self._add_calibration_range_fields(inner, existing, row)
        row += 1

        row = self._section(inner, "Calibration Points", row)
        self._label(inner, "Point Count (≥2)").grid(row=row, column=0, sticky="w", padx=(8, 4), pady=3)
        point_count_entry = self._entry(inner, width=8)
        point_count_entry.configure(textvariable=self._calibration_point_count_var)
        point_count_entry.grid(row=row, column=1, sticky="w", padx=(0, 8), pady=3)
        row += 1

        # Load existing point count if editing.
        if existing:
            existing_points = existing.get("calibration", {}).get("points", [])
            if not existing_points:
                existing_points = existing.get("points", [])
            if existing_points:
                self._calibration_point_count_var.set(len(existing_points))

        self._add_calibration_buttons(inner, row)
        row += 1

        self._calibration_point_frame = tk.Frame(inner, bg=DARK_BG)
        self._calibration_point_frame.grid(row=row, column=0, columnspan=2, sticky="ew", padx=8)
        row += 1
        self._calibration_point_frame.columnconfigure(1, weight=1)
        self._calibration_point_frame.columnconfigure(2, weight=1)
        self._build_calibration_points(existing)
        for key in ("cal_minValue", "cal_maxValue", "cal_minMappedValue", "cal_maxMappedValue"):
            self._vars[key].trace_add("write", lambda *_: self._debounce_calibration_points())
        self._calibration_point_count_var.trace_add("write", lambda *_: self._debounce_calibration_points())
        return row

    def _add_calibration_range_fields(self, inner, existing, row):
        """The Min / Max Value and Min / Max Mapped Value entry fields in a two-by-two grid."""
        range_frame = tk.Frame(inner, bg=DARK_BG)
        range_frame.grid(row=row, column=0, columnspan=2, sticky="ew", padx=8)
        range_frame.columnconfigure(1, weight=1)
        range_frame.columnconfigure(3, weight=1)
        # (grid row, label column, label, variable key, entry padx, saved key, point key, default, from last point)
        range_fields = (
            (0, 0, "Min Value", "cal_minValue", (0, 8), "minValue", "value", "0.0", False),
            (0, 2, "Min Mapped Value", "cal_minMappedValue", (0, 0), "minMappedValue", "mappedValue", "0.0", False),
            (1, 0, "Max Value", "cal_maxValue", (0, 8), "maxValue", "value", "1.0", True),
            (1, 2, "Max Mapped Value", "cal_maxMappedValue", (0, 0), "maxMappedValue", "mappedValue", "1.0", True),
        )
        for grid_row, label_column, label_text, variable_key, entry_padx, saved_key, point_key, default, from_last \
                in range_fields:
            self._label(range_frame, label_text).grid(row=grid_row, column=label_column, sticky="w",
                                                      padx=(0, 4), pady=3)
            field_var = tk.StringVar(value=self._calibration_field_default(
                existing, saved_key, point_key, default, from_last=from_last))
            field_entry = self._entry(range_frame, width=10)
            field_entry.configure(textvariable=field_var)
            field_entry.grid(row=grid_row, column=label_column + 1, sticky="ew", padx=entry_padx, pady=3)
            self._vars[variable_key] = field_var

    def _add_calibration_buttons(self, inner, row):
        """The Arrange Values / Swap Values / Swap Mapped Values buttons."""
        button_row = tk.Frame(inner, bg=DARK_BG)
        button_row.grid(row=row, column=0, columnspan=2, sticky="ew", padx=8, pady=(2, 4))
        button_row.columnconfigure(0, weight=1)
        button_row.columnconfigure(4, weight=1)
        buttons = (
            ("↺  Arrange Values", ACCENT, self._arrange_calibration_points),
            ("⇅  Swap Values", ACCENT2, self._swap_calibration_points),
            ("⇅  Swap Mapped Values", ACCENT2, self._swap_calibration_mapped_points),
        )
        for column, (button_text, button_color, button_command) in enumerate(buttons, start=1):
            tk.Button(
                button_row,
                text=button_text,
                bg=button_color,
                fg=DARK_BG,
                font=FONT_UI,
                relief="flat",
                padx=10,
                pady=3,
                cursor="hand2",
                command=button_command,
            ).grid(row=0, column=column, padx=(0, 6))

    def _capture_scaled_format(self):
        """Keep the currently edited scaled-value representation in memory."""
        if self._scaled_format == "base":
            self._scaled_format_cache["base"] = {
                "baseValue": self._vars.get("baseValue", tk.StringVar(value="0.0")).get(),
                "scale": self._vars.get("scale", tk.StringVar(value="1.0")).get(),
            }
            return

        calibration = {
            "minValue": self._vars.get("cal_minValue", tk.StringVar(value="0.0")).get(),
            "maxValue": self._vars.get("cal_maxValue", tk.StringVar(value="1.0")).get(),
            "minMappedValue": self._vars.get("cal_minMappedValue", tk.StringVar(value="0.0")).get(),
            "maxMappedValue": self._vars.get("cal_maxMappedValue", tk.StringVar(value="1.0")).get(),
            "precision": self._vars.get("cal_precision", tk.StringVar(value="5")).get(),
            "points": [
                {"value": value_var.get(), "mappedValue": mapped_var.get()}
                for value_var, mapped_var in self._calibration_point_vars
            ],
        }
        self._scaled_format_cache["calibration"] = calibration

    def _scaled_entry_for_format(self):
        """Build the dialog seed used when switching the visible format."""
        entry = copy.deepcopy(self._scaled_entry_seed)
        for key in ("id", "device", "name", "description"):
            if key in self._vars:
                value = self._vars[key].get().strip()
                if key == "id":
                    entry["exports"][0]["id"] = value
                else:
                    entry[key] = value
        if "format" in self._vars:
            entry["exports"][0]["format"] = self._vars["format"].get().strip()
        entry["unit"] = self._unit_var.get()
        entry["valueDescription"] = self._vars.get(
            "valueDescription", tk.StringVar(value="")
        ).get()
        entry["exposeunscaledvalue"] = bool(self._expose_unscaled_var.get())

        if self._scaled_format == "base":
            entry.pop("calibration", None)
            entry.update(copy.deepcopy(self._scaled_format_cache["base"]))
        else:
            entry.pop("baseValue", None)
            entry.pop("scale", None)
            entry["calibration"] = copy.deepcopy(self._scaled_format_cache["calibration"])
        return entry

    def _toggle_scaled_format(self):
        """Switch a Scaled Network Value between 'base value / scale' and 'calibration points',
        keeping what was typed, and rebuild the dialog body in the other format."""
        self._capture_scaled_format()
        self._scaled_format = "calibration" if self._scaled_format == "base" else "base"
        entry = self._scaled_entry_for_format()

        self._dialog_outer.destroy()
        self._dialog_buttons.destroy()
        self._vars = {}
        self._calibration_point_vars = []
        self._calibration_rebuild_after = None
        self._build_ui(entry)
        self._auto_fit_dialog_to_content(center_on_parent=False, force_recenter=False)

    @staticmethod
    def _ball_axis_points(existing, axis_key):
        """Calibration points of one 3D Ball axis from the existing entry, or that axis's
        default points."""
        axis_calibration = (existing or {}).get(axis_key)
        if isinstance(axis_calibration, dict):
            points = axis_calibration.get("points", [])
            if isinstance(points, list) and points:
                return points
        return copy.deepcopy(BALL_AXIS_DEFAULTS[axis_key]["points"])

    @staticmethod
    def _ball_axis_precision(existing, axis_key):
        """Precision of one 3D Ball axis from the existing entry, or that axis's default
        precision."""
        axis_calibration = (existing or {}).get(axis_key)
        if isinstance(axis_calibration, dict):
            return axis_calibration.get("precision", BALL_AXIS_DEFAULTS[axis_key]["precision"])
        return BALL_AXIS_DEFAULTS[axis_key]["precision"]

    def _build_ball_axis_fields(self, inner, existing, axis_key, axis_label, row):
        """Fields for one 3D Ball axis: an enabled switch, precision, point count and the
        calibration points. Returns the next free grid row."""
        row = self._section(inner, f"{axis_label} Calibration", row)
        axis_calibration = (existing or {}).get(axis_key) if existing else None
        enabled_default = True if not existing else axis_calibration is not None
        enabled_var = tk.BooleanVar(value=enabled_default)
        self._ball_axis_enabled_vars[axis_key] = enabled_var
        enabled_text_var = tk.StringVar(value="true" if enabled_var.get() else "false")
        enabled_var.trace_add(
            "write",
            lambda *_: enabled_text_var.set("true" if enabled_var.get() else "false")
        )
        self._label(inner, "Enabled").grid(row=row, column=0, sticky="w", padx=(8, 4), pady=3)
        tk.Checkbutton(
            inner,
            variable=enabled_var,
            textvariable=enabled_text_var,
            bg=DARK_BG,
            fg=TEXT_PRI,
            selectcolor=MID_BG,
            activebackground=DARK_BG,
            activeforeground=TEXT_PRI,
            highlightthickness=0,
            relief="flat",
        ).grid(row=row, column=1, sticky="w", padx=(0, 8), pady=3)
        row += 1

        points = self._ball_axis_points(existing, axis_key)
        self._ball_axis_point_counts[axis_key] = len(points)
        for index, point in enumerate(points):
            point_label = "Min" if index == 0 else "Max" if index == 1 else f"Point {index + 1}"
            row = self._row(inner, f"{point_label} Value", f"{axis_key}_value_{index}",
                            point.get("value", ""), row=row)
            row = self._row(inner, f"{point_label} Mapped Value", f"{axis_key}_mapped_{index}",
                            point.get("mappedValue", ""), row=row)
        row = self._row(inner, "Precision", f"{axis_key}_precision",
                        self._ball_axis_precision(existing, axis_key), row=row)
        return row

    def _build_ball_fields(self, inner, entry, export, existing, row):
        """3D Ball fields: the X, Y and Z axis sections. Returns the next free grid row."""
        for axis_key, axis_label in (("calibration x", "X"), ("calibration y", "Y"), ("calibration z", "Z")):
            row = self._build_ball_axis_fields(inner, existing, axis_key, axis_label, row)
        return row

    def _build_rotary_fields(self, inner, entry, export, existing, row):
        """Rotary Encoder fields: export format, exported-every-frame, step (argument value)
        and the increment / decrement device and action ids. Returns the next free grid row."""
        row = self._section(inner, "Export Format", row)
        row = self._row(inner, "Format", "format",
                        export.get("format") or DEFAULT_ROTARY_FORMAT, row=row)
        row = self._bool_dropdown_row(inner, "Exported Every Frame", "isExportedEveryFrame",
                                      export.get("isExportedEveryFrame", False), row=row)
        row = self._section(inner, "Rotary Config", row)
        row = self._row(inner, "Argument Value", "argumentValue",
                        entry.get("argumentValue", 0.025), row=row)
        row = self._section(inner, "Actions", row)
        increment = entry.get("actions", {}).get("increment", {})
        decrement = entry.get("actions", {}).get("decrement", {})
        row = self._row(inner, "Increment Device ID", "inc_deviceId", increment.get("deviceId", ""), row=row)
        row = self._row(inner, "Increment Action ID", "inc_actionId", increment.get("actionId", ""), row=row)
        row = self._row(inner, "Decrement Device ID", "dec_deviceId", decrement.get("deviceId", ""), row=row)
        row = self._row(inner, "Decrement Action ID", "dec_actionId", decrement.get("actionId", ""), row=row)
        return row

    def _build_switch_config(self, inner, entry, existing, row):
        """Switch settings: device id, the default action id shared by the positions, position
        count, argument range and whether each position gets its own action id. Returns the
        next free grid row."""
        row = self._section(inner, "Switch Config", row)
        self._label(inner, "Device ID *").grid(row=row, column=0, sticky="w", padx=(8, 4), pady=3)
        device_id_var = tk.StringVar(value=entry.get("deviceId", ""))
        device_id_entry = self._entry(inner)
        device_id_entry.configure(textvariable=device_id_var)
        device_id_entry.grid(row=row, column=1, sticky="ew", padx=(0, 8), pady=3)
        self._vars["deviceId"] = device_id_var
        row += 1

        # Shared Action ID: assigned to every position by default. Each
        # position can override it with its own Action ID in the Positions
        # table below.
        self._label(inner, "Action ID (default)").grid(row=row, column=0, sticky="w", padx=(8, 4), pady=3)
        action_id_var = tk.StringVar(value="")
        action_id_entry = self._entry(inner)
        action_id_entry.configure(textvariable=action_id_var)
        action_id_entry.grid(row=row, column=1, sticky="ew", padx=(0, 8), pady=3)
        self._vars["switch_actionId"] = action_id_var
        action_id_var.trace_add("write", lambda *_: self._propagate_switch_action_id())
        row += 1

        # The default Action ID is independent of any single position. Restore
        # it from the editor-only `_switchDefaultActionId` persisted on the
        # entry; when that's absent (a legacy / externally-saved file), derive
        # it from the positions (Position 2 preferred) so the field matches
        # what the main grid shows. Setting it applies to every position;
        # editing a position never writes back. The trace seeds
        # `_switch_action_prev` (init as None) so a restored value becomes the
        # propagation baseline.
        if existing:
            stored_default = existing.get("_switchDefaultActionId", "")
            if stored_default in (None, ""):
                stored_default = _switch_default_action_id(existing)
            if stored_default not in (None, ""):
                action_id_var.set(str(stored_default))

        self._label(inner, "Min Value").grid(row=row, column=0, sticky="w", padx=(8, 4), pady=3)
        min_entry = self._entry(inner, width=14)
        min_entry.configure(textvariable=self._min_var)
        min_entry.grid(row=row, column=1, sticky="w", padx=(0, 8), pady=3)
        row += 1

        self._label(inner, "Max Value").grid(row=row, column=0, sticky="w", padx=(8, 4), pady=3)
        max_entry = self._entry(inner, width=14)
        max_entry.configure(textvariable=self._max_var)
        max_entry.grid(row=row, column=1, sticky="w", padx=(0, 8), pady=3)
        row += 1

        self._label(inner, "Position Count (≥2)").grid(row=row, column=0, sticky="w", padx=(8, 4), pady=3)
        count_entry = self._entry(inner, width=8)
        count_entry.configure(textvariable=self._position_count_var)
        count_entry.grid(row=row, column=1, sticky="w", padx=(0, 8), pady=3)
        row += 1
        return row

    def _load_switch_bounds(self, existing):
        """Seed Min/Max/Count and the reversed flag from an existing switch's
        stored position values."""
        position_list = existing.get("positions", [])
        if not position_list:
            return
        try:
            first_value = float(position_list[0].get("argumentValue", 0.0))
            last_value = float(position_list[-1].get("argumentValue", 1.0))
        except (ValueError, TypeError):
            first_value, last_value = 0.0, 1.0
        # Keep the Min/Max bounds ascending and record whether the stored values
        # run high→low (a previously swapped switch).
        self._positions_reversed = first_value > last_value
        self._min_var.set(min(first_value, last_value))
        self._max_var.set(max(first_value, last_value))
        self._position_count_var.set(len(position_list))

    def _propagate_switch_action_id(self):
        """Apply the default Action ID to every position field. This is the
        one-way "set all" action: populating/changing the default overwrites
        all per-position values, while editing a position never writes back to
        the default field. No-op unless the default value actually changed, so
        rebuilds/swaps that re-fire the trace don't clobber anything."""
        shared_var = self._vars.get("switch_actionId")
        if shared_var is None:
            return
        new_value = shared_var.get().strip()
        if new_value == getattr(self, "_switch_action_prev", None):
            return
        self._switch_action_prev = new_value
        for _value_var, _name_var, action_var in self._position_vars:
            action_var.set(new_value)

    def _toggle_position_actions(self):
        """Show/hide the per-position Action ID sub-rows and rebuild the table
        so rows re-pack (typed values are preserved across the rebuild)."""
        self._show_position_actions = not self._show_position_actions
        if self._position_action_button is not None:
            self._position_action_button.config(
                text="⚯  Hide Action IDs" if self._show_position_actions else "⚯  Show Action IDs")
        self._build_positions(None)

    def _debounce_positions(self):
        """Rebuild the switch position rows 0.5 s after the user stops typing (count / range
        changes), instead of on every keystroke."""
        if self._position_rebuild_after is not None:
            try:
                self.after_cancel(self._position_rebuild_after)
            except Exception:  # noqa
                pass
        self._position_rebuild_after = self.after(500, lambda: self._build_positions(None))

    def _build_switch_positions(self, inner, existing, row):
        """The switch Positions section: arrange / reverse buttons and the frame that holds one
        row per position. Returns the next free grid row."""
        row = self._section(inner, "Positions", row)
        button_row = tk.Frame(inner, bg=DARK_BG)
        button_row.grid(row=row, column=0, columnspan=2, sticky="ew", padx=8, pady=(2, 4))
        button_row.columnconfigure(0, weight=1)
        button_row.columnconfigure(4, weight=1)
        tk.Button(
            button_row,
            text="↺  Arrange Argument Values",
            bg=ACCENT,
            fg=DARK_BG,
            font=FONT_UI,
            relief="flat",
            padx=10,
            pady=3,
            cursor="hand2",
            command=self._auto_arrange_positions,
        ).grid(row=0, column=1, padx=(0, 6))
        tk.Button(
            button_row,
            text="⇅  Swap Argument Values",
            bg=ACCENT2,
            fg=DARK_BG,
            font=FONT_UI,
            relief="flat",
            padx=10,
            pady=3,
            cursor="hand2",
            command=self._swap_positions,
        ).grid(row=0, column=2, padx=(0, 6))
        tk.Button(
            button_row,
            text="⇅  Swap Position Names",
            bg=ACCENT2,
            fg=DARK_BG,
            font=FONT_UI,
            relief="flat",
            padx=10,
            pady=3,
            cursor="hand2",
            command=self._swap_position_names,
        ).grid(row=0, column=3, padx=(0, 6))
        self._position_action_button = tk.Button(
            button_row,
            text="⚯  Show Action IDs",
            bg=MID_BG,
            fg=TEXT_SEC,
            font=FONT_UI,
            relief="flat",
            padx=10,
            pady=3,
            cursor="hand2",
            command=self._toggle_position_actions,
        )
        self._position_action_button.grid(row=0, column=4, padx=(0, 6))
        row += 1
        self._position_frame = tk.Frame(inner, bg=DARK_BG)
        self._position_frame.grid(row=row, column=0, columnspan=2, sticky="ew", padx=8)
        row += 1
        self._position_frame.columnconfigure(1, weight=1)
        self._build_positions(existing)
        for var in (self._min_var, self._max_var, self._position_count_var):
            var.trace_add("write", lambda *_: self._debounce_positions())
        return row

    def _build_switch_fields(self, inner, entry, export, existing, row):
        """Switch fields: export format, exported-every-frame, switch settings and positions.
        Returns the next free grid row."""
        row = self._section(inner, "Export Format", row)
        row = self._row(inner, "Format", "format",
                        export.get("format") or DEFAULT_SWITCH_FORMAT, row=row)
        row = self._bool_dropdown_row(inner, "Exported Every Frame", "isExportedEveryFrame",
                                      export.get("isExportedEveryFrame", False), row=row)
        row = self._build_switch_config(inner, entry, existing, row)
        if existing:
            self._load_switch_bounds(existing)
        return self._build_switch_positions(inner, existing, row)

    def _build_dialog_buttons(self):
        """The Save Entry and Cancel buttons at the bottom of the dialog."""
        button_row = tk.Frame(self, bg=DARK_BG)
        button_row.pack(fill="x", padx=12, pady=(0, 12))
        self._dialog_buttons = button_row
        tk.Button(button_row, text="✓  Save Entry", bg=ACCENT, fg=DARK_BG, font=FONT_HEAD,
                  relief="flat", padx=16, pady=6, cursor="hand2",
                  command=self._save).pack(side="right", padx=(4, 0))
        tk.Button(button_row, text="✕  Cancel", bg=MID_BG, fg=TEXT_SEC, font=FONT_UI,
                  relief="flat", padx=16, pady=6, cursor="hand2",
                  command=self.destroy).pack(side="right")

    def _build_ui(self, existing):
        """Build the scrollable dialog body: the common fields (export id, device, name,
        description) followed by the fields of this function's type."""
        outer = tk.Frame(self, bg=DARK_BG)
        outer.pack(fill="both", expand=True, padx=12, pady=12)
        self._dialog_outer = outer

        canvas = tk.Canvas(outer, bg=DARK_BG, highlightthickness=0)
        scrollbar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        inner = tk.Frame(canvas, bg=DARK_BG)
        self._dialog_inner = inner
        window_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfig(window_id, width=event.width))
        canvas.bind_all("<MouseWheel>",
                        lambda event: canvas.yview_scroll(int(-1 * (event.delta / 120)), "units"))
        inner.columnconfigure(1, weight=1)

        entry = existing or {}
        export = first_export(entry)

        row = self._section(inner, "Core", 0)
        row = self._row(inner, "Export ID(Arg) *", "id", export.get("id", ""), row=row)
        row = self._row(inner, "Device *",    "device", entry.get("device", ""), row=row)
        row = self._row(inner, "Name *",      "name",   entry.get("name", ""), row=row)
        # Default the description to the per-type text when none is set yet.
        default_description = entry.get("description") or DESCRIPTION_BY_TYPE.get(self.helios_type) or ""
        row = self._row(inner, "Description", "description", default_description, row=row)

        # Per-type fields, dispatched by helios type.
        builders = {
            DCS_LEADER + "PushButton":         self._build_pushbutton_fields,
            DCS_LEADER + "Axis":               self._build_axis_fields,
            DCS_LEADER + "NetworkValue":       self._build_network_fields,
            DCS_LEADER + "ScaledNetworkValue": self._build_scaled_fields,
            DCS_LEADER + "FlagValue":          self._build_flag_fields,
            DCS_LEADER + "DrawingValue":       self._build_drawing_fields,
            BALL_ROTATION_TYPE:                self._build_ball_fields,
            DCS_LEADER + "RotaryEncoder":      self._build_rotary_fields,
            DCS_LEADER + "Switch":             self._build_switch_fields,
        }
        builder = builders.get(self.helios_type)
        if builder:
            builder(inner, entry, export, existing, row)

        self._build_dialog_buttons()

    def _read_position_params(self):
        """Parse (count, minimum, maximum) from the position controls, clamping
        the count to at least 2. Returns None if any field doesn't parse."""
        try:
            count = int(self._position_count_var.get())
            minimum = float(self._min_var.get())
            maximum = float(self._max_var.get())
        except (ValueError, tk.TclError):
            return None
        return max(2, count), minimum, maximum

    @staticmethod
    def _position_values(count, minimum, maximum, reverse):
        """Ascending argument values spanning minimum..maximum (the last pinned
        exactly to maximum so float drift can't push it off the bound), reversed
        when the switch has been swapped."""
        delta = ((maximum - minimum) / (count - 1)) if count > 1 else 0
        values = [round(maximum if position == count - 1 else minimum + position * delta, 3)
                  for position in range(count)]
        return values[::-1] if reverse else values

    @staticmethod
    def _position_names(existing, prior_names):
        """Names come from the existing entry on first build, otherwise from
        whatever the user has already typed (captured before the rebuild)."""
        if existing:
            return [position.get("name", "") for position in existing.get("positions", [])]
        return prior_names

    @staticmethod
    def _position_action_ids(existing, prior_actions):
        """Per-position Action IDs, mirroring _position_names: from the
        existing entry on first build, otherwise whatever the user has already
        typed (captured before the rebuild)."""
        if existing:
            return [_as_id_str(position.get("actionId"))
                    for position in existing.get("positions", [])]
        return prior_actions

    def _render_position_row(self, index, arg_value, name0, action0):
        # Each position uses one grid row, or two when its Action ID sub-row
        # is shown (the sub-row sits beneath, offset under the Argument Value).
        """Draw one switch position row (argument value, position name and, when enabled, its
        own action id) and remember its variables."""
        show_action = getattr(self, "_show_position_actions", False)
        row_base = index * 2 + 1 if show_action else index + 1
        value_var = tk.StringVar(value=format_float(arg_value))
        value_entry = self._entry(self._position_frame, width=16)
        value_entry.configure(textvariable=value_var)
        value_entry.grid(row=row_base, column=1, padx=4, pady=2, sticky="ew")

        name_var = tk.StringVar(value=name0)
        name_entry = self._entry(self._position_frame, width=20)
        name_entry.configure(textvariable=name_var)
        name_entry.grid(row=row_base, column=2, padx=4, pady=2, sticky="ew")

        index_label = tk.Label(self._position_frame, text=str(index + 1), bg=DARK_BG, fg=TEXT_SEC,
                               font=FONT_UI)
        index_label.grid(row=row_base, column=0, padx=4, pady=2)

        action_var = tk.StringVar(value=action0)
        if show_action:
            # Action ID sits beneath the position's Argument Value, indented a
            # touch so it reads as belonging to that row.
            action_label = self._label(self._position_frame, "↳ Action ID", sub=True)
            action_label.grid(row=row_base + 1, column=0, padx=(14, 4), pady=(0, 2), sticky="e")
            action_entry = self._entry(self._position_frame, width=12)
            action_entry.configure(textvariable=action_var)
            action_entry.grid(row=row_base + 1, column=1, padx=4, pady=(0, 2), sticky="w")

        self._position_vars.append((value_var, name_var, action_var))

    def _render_position_rows(self, count, values, names, actions, default_action=""):
        """Draw the position table: a header row, then one row per position, pre-filled from
        the given values, names and action ids."""
        headers = ["Pos", "Argument Value", "Position Name"]
        for column_index, header in enumerate(headers):
            tk.Label(self._position_frame, text=header, bg=DARK_BG, fg=ACCENT, font=FONT_HEAD,
                     ).grid(row=0, column=column_index, sticky="w", padx=4, pady=(0, 4))
        for index in range(count):
            name0 = names[index] if index < len(names) else ""
            # Rows without a stored/typed Action ID default to the shared one.
            action0 = actions[index] if index < len(actions) else default_action
            self._render_position_row(index, values[index], name0, action0)

    def _arrange_position_values(self):
        """Arrange button: spread the position values evenly between the argument min and max
        (reversed when the switch is reversed)."""
        params = self._read_position_params()
        if params is None:
            return
        count, minimum, maximum = params
        values = self._position_values(count, minimum, maximum, self._positions_reversed)
        for index, (value_var, _name_var, _action_var) in enumerate(self._position_vars):
            if index < len(values):
                value_var.set(format_float(values[index]))

    def _swap_position_names(self):
        """Reverse the switch's position names while keeping the values in place."""
        reversed_names = [name_var.get() for (_value_var, name_var, _action_var) in self._position_vars][::-1]
        for (_value_var, name_var, _action_var), new_name in zip(self._position_vars, reversed_names):
            name_var.set(new_name)

    def _build_positions(self, existing=None):
        """(Re)build the switch position rows from the current count and range, keeping any
        names and action ids already typed."""
        self._position_rebuild_after = None
        # A debounced rebuild can fire after the dialog has closed; bail out if
        # the frame is gone.
        if not self._position_frame.winfo_exists():
            return
        # Preserve names already typed so a rebuild (count/min/max change, or a
        # value swap) keeps each name anchored to its row; same for Action IDs.
        prior_names = [name_var.get() for (_value_var, name_var, _action_var) in self._position_vars]
        prior_actions = [action_var.get() for (_value_var, _name_var, action_var) in self._position_vars]
        for child in self._position_frame.winfo_children():
            child.destroy()
        self._position_vars = []

        position_params = self._read_position_params()
        if position_params is None:
            return
        count, minimum, maximum = position_params
        values = self._initial_position_values(existing, count, minimum, maximum)
        names = self._position_names(existing, prior_names)
        # Per-position Action IDs come only from the existing entry (first
        # build) or what the user typed (rebuilds). They never fall back to the
        # default field here, so reopening a saved switch shows each position's
        # own stored value without the default overwriting them.
        actions = self._position_action_ids(existing, prior_actions)
        self._render_position_rows(count, values, names, actions)
        self._auto_fit_dialog_to_content()

    def _initial_position_values(self, existing, count, minimum, maximum):
        """The argument value of each position: the saved ones of an entry being edited (the rest
        generated), else all generated - in reverse order when the switch has been swapped."""
        generated_values = self._position_values(count, minimum, maximum, self._positions_reversed)
        if not existing:
            return generated_values
        saved_values = [format_float(position.get("argumentValue", ""))
                        for position in existing.get("positions", [])[:count]]
        return saved_values + generated_values[len(saved_values):]

    def _swap_positions(self):
        """Reverse the switch's positions in place: each argument value carries
        its name and Action ID with it. The reversal is sticky, so it survives
        later count or min/max edits until swapped back."""
        self._positions_reversed = not self._positions_reversed
        rows = [(value_var.get(), name_var.get(), action_var.get())
                for (value_var, name_var, action_var) in self._position_vars][::-1]
        for (value_var, name_var, action_var), (value, name, action) in zip(self._position_vars, rows):
            value_var.set(value)
            name_var.set(name)
            action_var.set(action)

    def _auto_arrange_positions(self):
        """Evenly space the current position values without changing names."""
        self._arrange_position_values()

    @staticmethod
    def _parse_float_or_none(value):
        """A number from text, or None when the text is blank or not a number."""
        try:
            text = str(value).strip()
            if text == "":
                return None
            return float(text)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _calibration_values(count, minimum, maximum):
        """count evenly spaced calibration values from minimum to maximum (the last one is
        exactly maximum)."""
        delta = ((maximum - minimum) / (count - 1)) if count > 1 else 0
        values = [round(maximum if position == count - 1 else minimum + position * delta, 3)
                  for position in range(count)]
        return values

    @staticmethod
    def _calibration_field_default(existing, key, point_key, default, from_last=False):
        """Default for a calibration setting: the stored setting when present, otherwise taken
        from the first (or last) calibration point."""
        calibration = (existing or {}).get("calibration", {})
        if key in calibration:
            return calibration.get(key, default)
        points = calibration.get("points", [])
        if not points:
            points = (existing or {}).get("points", [])
        if points:
            point = points[-1] if from_last else points[0]
            value = point.get(point_key, default)
            if value not in (None, ""):
                return value
        return default

    def _calibration_range_values(self):
        """The calibration range currently typed in the dialog, with defaults for anything
        blank or invalid."""
        def read(key, default):
            """A calibration range field as a number, or default when blank / invalid."""
            var = self._vars.get(key)
            value = self._parse_float_or_none(var.get()) if var is not None else None
            return value if value is not None else default

        return (
            read("cal_minValue", 0.0),
            read("cal_maxValue", 1.0),
            read("cal_minMappedValue", 0.0),
            read("cal_maxMappedValue", 1.0),
        )

    def _arrange_calibration_points(self):
        """Evenly space both calibration columns using the range fields."""
        count = max(2, len(self._calibration_point_vars))
        minimum, maximum, mapped_minimum, mapped_maximum = self._calibration_range_values()
        values = self._calibration_values(count, minimum, maximum)
        mapped_values = self._calibration_values(count, mapped_minimum, mapped_maximum)
        for index, (value_var, _mapped_var) in enumerate(self._calibration_point_vars):
            if index < len(values):
                value_var.set(format_float(values[index]))
        for index, (_value_var, mapped_var) in enumerate(self._calibration_point_vars):
            if index < len(mapped_values):
                mapped_var.set(format_float(mapped_values[index]))

    def _swap_calibration_points(self):
        """Reverse the Value column while leaving the Mapped Value column in place."""
        reversed_values = [value_var.get() for (value_var, _mapped_var) in self._calibration_point_vars][::-1]
        for (value_var, _mapped_var), new_value in zip(self._calibration_point_vars, reversed_values):
            value_var.set(new_value)

    def _swap_calibration_mapped_points(self):
        """Reverse the Mapped Value column while leaving the Value column in place."""
        reversed_values = [mapped_var.get() for (_value_var, mapped_var) in self._calibration_point_vars][::-1]
        for (_value_var, mapped_var), new_value in zip(self._calibration_point_vars, reversed_values):
            mapped_var.set(new_value)

    def _build_calibration_points(self, existing=None):
        """Build N calibration-point rows (Value / Mapped Value), mirroring the
        dynamic switch positions table. Typed values survive a count change."""
        self._calibration_rebuild_after = None
        # A debounced rebuild can fire after the dialog has closed; bail out if
        # the frame is gone.
        if not self._calibration_point_frame.winfo_exists():
            return
        try:
            count = int(self._calibration_point_count_var.get())
        except (ValueError, tk.TclError):
            return
        count = max(2, count)

        # Capture currently-typed values so they aren't lost when the count changes
        current = [(value_var.get(), mapped_var.get()) for (value_var, mapped_var) in self._calibration_point_vars]

        for child in self._calibration_point_frame.winfo_children():
            child.destroy()
        self._calibration_point_vars = []

        headers = ["Pt", "Value", "Mapped Value"]
        for column_index, header in enumerate(headers):
            tk.Label(self._calibration_point_frame, text=header, bg=DARK_BG, fg=ACCENT, font=FONT_HEAD,
                     ).grid(row=0, column=column_index, sticky="w", padx=4, pady=(0, 4))

        for index, (value_text, mapped_text) in enumerate(self._calibration_point_start_values(existing, count, current)):
            self._add_calibration_point_row(index, value_text, mapped_text)

        self._auto_fit_dialog_to_content()

    def _calibration_point_start_values(self, existing, count, current):
        """[(value, mapped value)] for each of the count rows: the saved points of the entry being
        edited, then what is typed now; for a new entry an even spread over the range fields."""
        if not existing:
            minimum, maximum, mapped_minimum, mapped_maximum = self._calibration_range_values()
            values = self._calibration_values(count, minimum, maximum)
            mapped_values = self._calibration_values(count, mapped_minimum, mapped_maximum)
            return [(format_float(values[index]), format_float(mapped_values[index])) for index in range(count)]
        points = existing.get("calibration", {}).get("points", [])
        if not points:
            points = existing.get("points", [])
        start_values = []
        for index in range(count):
            if index < len(points):
                start_values.append((points[index].get("value", ""), points[index].get("mappedValue", "")))
            elif index < len(current):
                start_values.append(current[index])
            else:
                start_values.append(("", ""))
        return start_values

    def _add_calibration_point_row(self, index, value_text, mapped_text):
        """One row of the calibration table: its number and its two entry fields."""
        frame = self._calibration_point_frame
        index_label = tk.Label(frame, text=str(index + 1), bg=DARK_BG, fg=TEXT_SEC, font=FONT_UI)
        index_label.grid(row=index + 1, column=0, padx=4)

        value_var = tk.StringVar(value=value_text)
        value_entry = self._entry(frame, width=20)
        value_entry.configure(textvariable=value_var)
        value_entry.grid(row=index + 1, column=1, padx=4, pady=2, sticky="ew")

        mapped_var = tk.StringVar(value=mapped_text)
        mapped_entry = self._entry(frame, width=20)
        mapped_entry.configure(textvariable=mapped_var)
        mapped_entry.grid(row=index + 1, column=2, padx=4, pady=2, sticky="ew")

        self._calibration_point_vars.append((value_var, mapped_var))

    @staticmethod
    def _check_id_value(value, label, required):
        """Return an error string for one id field, or None when it's valid.
        Blank is allowed unless the field is required; a non-blank value must be
        a positive integer."""
        parsed = positive_int_or_none(value)
        if parsed is None:
            return f"{label} is required and must be a positive integer." if required else None
        if parsed is False:
            return f"{label} must be a positive integer."
        return None

    def _validate_id_fields(self, values):
        """Ensure every ID field is a positive integer. The Export ID(Arg) is
        required; the rest are optional but must be positive integers when
        filled in. Returns an error string, or None when everything is valid."""
        checks = [("id", "Export ID(Arg)", True)]
        checks += [(key, label, False)
                   for key, label in _OPTIONAL_ID_CHECKS_BY_TYPE.get(self.helios_type, [])]
        for key, label, required in checks:
            error = self._check_id_value(values.get(key, ""), label, required)
            if error:
                return error
        return None

    def _validate_required(self, values):
        """Return an error message for the first missing required text field, or
        None when Export ID(Arg), Device and Name are all present."""
        for key, label in (("id", "Export ID(Arg)"), ("device", "Device"), ("name", "Name")):
            if not values.get(key, ""):
                return f"{label} is required."
        return None

    def _validate_type_specific_fields(self, values):
        """Check the fields only some types have before saving: Push Button push / release values
        must be numbers; every Switch position's action id must be a positive whole number when
        given; a Scaled Network Value needs numeric base value and scale (or valid calibration
        points). Returns the first problem as a message for the user, or None when everything is
        valid."""
        if self.helios_type == DCS_LEADER + "PushButton":
            return self._first_non_number_message(values, (("pushValue", "Push Value"), ("releaseValue", "Release Value")))
        if self.helios_type == DCS_LEADER + "Switch":
            return self._check_switch_action_ids()
        if self.helios_type == DCS_LEADER + "ScaledNetworkValue":
            return self._check_scaled_network_value(values)
        if self.helios_type == BALL_ROTATION_TYPE:
            return self._check_ball_rotation_precisions(values)
        return None

    @staticmethod
    def _first_non_number_message(values, key_and_label_pairs):
        """The message for the first field that is empty or not a number, or None."""
        for key, label in key_and_label_pairs:
            text = values.get(key, "").strip()
            if not text:
                return f"{label} is required and must be a number."
            try:
                float(text)
            except ValueError:
                return f"{label} must be a number."
        return None

    def _check_switch_action_ids(self):
        """Per-position Action IDs are optional but must be positive ints."""
        for index, (_value_var, _name_var, action_var) in enumerate(self._position_vars):
            error = self._check_id_value(action_var.get(), f"Position {index + 1} Action ID", False)
            if error:
                return error
        return None

    def _check_scaled_network_value(self, values):
        """Base Value and Scale must be numbers; with calibration points instead, Precision
        must be a positive whole number."""
        if "baseValue" in self._vars or "scale" in self._vars:
            return self._first_non_number_message(values, (("baseValue", "Base Value"), ("scale", "Scale")))
        text = values.get("cal_precision", "").strip()
        if not text:
            return "Precision is required and must be a positive integer."
        if not text.lstrip("+").isdigit() or int(text) <= 0:
            return "Precision must be a positive integer."
        return None

    def _check_ball_rotation_precisions(self, values):
        """Each enabled axis needs a positive whole-number Precision."""
        for axis_key, axis_label in (("calibration x", "X"), ("calibration y", "Y"), ("calibration z", "Z")):
            enabled_var = self._ball_axis_enabled_vars.get(axis_key)
            if enabled_var is not None and not enabled_var.get():
                continue
            text = values.get(f"{axis_key}_precision", "").strip()
            if not text:
                return f"{axis_label} Precision is required and must be a positive integer."
            if not text.lstrip("+").isdigit() or int(text) <= 0:
                return f"{axis_label} Precision must be a positive integer."
        return None

    def _is_edit_index(self, index):
        """True when `index` is the function currently being edited (so it is
        skipped by the duplicate scans)."""
        return self.edit_index is not None and index == self.edit_index

    @staticmethod
    def _function_uses_id(function, export_id):
        """True when a function has export_id among its Export IDs(Arg)."""
        for export in function.get("exports", []):
            if str(export.get("id", "")).strip() == export_id:
                return True
        return False

    def _find_entry_collisions(self, entry):
        """Every existing function the entry-to-be-saved would collide with, and
        why — matching the Warnings tab collision rules: a shared Export ID(Arg), a shared
        Device ID + Action ID, or a shared Device + Name (both must match).
        Returns a list of (other_function, [reason, ...])."""
        new_ids = (str(first_export(entry).get("id", "")).strip(),
                   str(get_primary_device_id(entry)).strip(),
                   str(get_primary_action_id(entry)).strip(),
                   str(entry.get("device", "")).strip(),
                   str(entry.get("name", "")).strip())
        collisions = []
        for index, other in enumerate(self.functions):
            if self._is_edit_index(index):
                continue
            reasons = self._collision_reasons(other, *new_ids)
            if reasons:
                collisions.append((other, reasons))
        return collisions

    def _collision_reasons(self, other, new_export, new_device_id, new_action_id, new_device, new_name):
        """Why another function collides with the entry: shared Export ID(Arg), shared
        Device ID + Action ID, or shared Device + Name."""
        reasons = []
        if new_export and self._function_uses_id(other, new_export):
            reasons.append(f"Export ID(Arg) {new_export}")
        if new_device_id and new_action_id \
                and str(get_primary_device_id(other)).strip() == new_device_id \
                and str(get_primary_action_id(other)).strip() == new_action_id:
            reasons.append(
                f"Device ID {new_device_id} + Action ID {new_action_id}")
        if new_name \
                and str(other.get("device", "")).strip() == new_device \
                and str(other.get("name", "")).strip() == new_name:
            reasons.append(f"Device + Name '{new_device} · {new_name}'")
        return reasons

    def _confirm_collisions(self, collisions):
        """Tell the user exactly what this entry collides with (and why) before it
        lands on the Warnings tab; return True to add it anyway."""
        lines = ["Heads up — this entry will be listed on the Warnings tab.",
                 "", "It collides with:"]
        for other, reasons in collisions[:12]:
            other_type = TAB_LABELS.get(other.get("heliosType", ""),
                                        other.get("heliosType", "").split(".")[-1])
            label = " · ".join(part for part in
                               (str(other.get("device", "")).strip(),
                                str(other.get("name", "")).strip()) if part) or "(unnamed)"
            lines.append(f"  • {label} ({other_type}) — shares {'; '.join(reasons)}")
        if len(collisions) > 12:
            lines.append(f"  …and {len(collisions) - 12} more.")
        lines += ["", "Collisions are allowed but flagged for review.",
                  "", "Add this entry anyway?"]
        return messagebox.askyesno("Collision Detected", "\n".join(lines), parent=self)

    def _save_pushbutton(self, entry, values):
        """Copy the Push Button fields from the dialog into the entry (ids as numbers, values
        as formatted floats)."""
        entry["buttons"][0]["deviceId"]     = to_int(values.get("btn_deviceId", ""))
        entry["buttons"][0]["pushId"]       = to_int(values.get("pushId", ""))
        entry["buttons"][0]["releaseId"]    = to_int(values.get("releaseId", ""))
        entry["buttons"][0]["pushValue"]    = format_float(values.get("pushValue", "1.0"))
        entry["buttons"][0]["releaseValue"] = format_float(values.get("releaseValue", "0.0"))

    def _save_axis(self, entry, values):
        """Copy the Axis fields from the dialog into the entry (loop, argument range, set
        action ids)."""
        entry["loop"] = values.get("loop") == "True"
        entry["argumentMin"] = values.get("argumentMin", "")
        entry["argumentMax"] = values.get("argumentMax", "")
        entry["actions"]["set"]["deviceId"] = to_int(values.get("set_deviceId", ""))
        entry["actions"]["set"]["actionId"] = to_int(values.get("set_actionId", ""))

    def _save_network(self, entry, values):
        """Copy the export format from the dialog into the entry (left unchanged when blank)."""
        export_format = values.get("format", "").strip()
        if export_format:
            entry["exports"][0]["format"] = export_format

    def _save_scaled(self, entry, values):
        """Copy the Scaled Network Value fields into the entry, in whichever format (base value
        / scale or calibration points) is active."""
        self._save_network(entry, values)  # identical export-format handling
        self._capture_scaled_format()
        entry["unit"] = self._unit_var.get().strip() or "Numeric"
        entry["valueDescription"] = values.get("valueDescription", "")
        entry["exposeunscaledvalue"] = bool(self._expose_unscaled_var.get())

        if "baseValue" in self._vars or "scale" in self._vars:
            entry["baseValue"] = format_float(values.get("baseValue", "0.0"))
            entry["scale"] = format_float(values.get("scale", "1.0"))
            entry.pop("calibration", None)
            entry.pop("points", None)
            entry.pop("precision", None)
            entry.pop("minValue", None)
            entry.pop("maxValue", None)
            entry.pop("minMappedValue", None)
            entry.pop("maxMappedValue", None)
            entry["_scaledFormatCache"] = copy.deepcopy(self._scaled_format_cache)
            entry["_scaledFormatActive"] = self._scaled_format
            return

        entry["calibration"]["minValue"] = format_float(values.get("cal_minValue", "0.0"))
        entry["calibration"]["maxValue"] = format_float(values.get("cal_maxValue", "1.0"))
        entry["calibration"]["minMappedValue"] = format_float(values.get("cal_minMappedValue", "0.0"))
        entry["calibration"]["maxMappedValue"] = format_float(values.get("cal_maxMappedValue", "1.0"))
        entry["calibration"]["precision"] = int(values.get("cal_precision", "5").strip().lstrip("+"))
        entry["calibration"]["points"] = [
            {"value": value_var.get().strip(), "mappedValue": mapped_var.get().strip()}
            for (value_var, mapped_var) in self._calibration_point_vars
        ]
        entry["_scaledFormatCache"] = copy.deepcopy(self._scaled_format_cache)
        entry["_scaledFormatActive"] = self._scaled_format

    def _save_drawing(self, entry, values):
        """Copy the Drawing Value fields into the entry. aircraftDrawArgument is its own
        editable field (defaulted to the Export ID(Arg) when the dialog opened, but the
        user may have changed it since), so it's saved as entered rather than re-derived."""
        self._save_network(entry, values)  # identical export-format handling
        entry["unit"] = self._unit_var.get().strip() or "Numeric"
        entry["valueDescription"] = values.get("valueDescription", "").strip() or "Number with 0 being closed"
        entry["aircraftDrawArgument"] = to_int(values.get("aircraftDrawArgument", ""))

    def _save_ball(self, entry, values):
        """Copy each enabled 3D Ball axis's precision and calibration points into the entry;
        disabled axes are stored as None."""
        for axis_key, axis_defaults in BALL_AXIS_DEFAULTS.items():
            enabled_var = self._ball_axis_enabled_vars.get(axis_key)
            if enabled_var is not None and not enabled_var.get():
                entry[axis_key] = None
                continue
            point_count = self._ball_axis_point_counts.get(axis_key, len(axis_defaults["points"]))
            entry[axis_key] = {
                "points": [
                    {
                        "value": values.get(f"{axis_key}_value_{index}", ""),
                        "mappedValue": values.get(f"{axis_key}_mapped_{index}", ""),
                    }
                    for index in range(point_count)
                ],
                "precision": int(values.get(f"{axis_key}_precision", str(axis_defaults["precision"])).strip().lstrip("+")),
            }

    def _save_rotary(self, entry, values):
        """Copy the Rotary Encoder fields from the dialog into the entry (step, increment /
        decrement ids)."""
        entry["argumentValue"] = format_float(values.get("argumentValue", "0.025"))
        entry["actions"]["increment"]["deviceId"] = to_int(values.get("inc_deviceId", ""))
        entry["actions"]["increment"]["actionId"] = to_int(values.get("inc_actionId", ""))
        entry["actions"]["decrement"]["deviceId"] = to_int(values.get("dec_deviceId", ""))
        entry["actions"]["decrement"]["actionId"] = to_int(values.get("dec_actionId", ""))

    def _save_switch(self, entry, values):
        """Copy the Switch fields into the entry: device id, the shared default action id, and
        each position's value, name and action id (a blank one inherits the default)."""
        entry["deviceId"] = to_int(values.get("deviceId", ""))
        shared_action = to_int(values.get("switch_actionId", ""))
        # Persist the default in an editor-only field so it survives a
        # save/reopen. Leading-underscore keys are stripped from the saved file.
        entry["_switchDefaultActionId"] = shared_action
        # Each position keeps its own Action ID; a blank one inherits the
        # shared Action ID from the Switch Config section.
        positions = []
        for value_var, name_var, action_var in self._position_vars:
            action_text = action_var.get().strip()
            positions.append({
                "argumentValue": format_float(value_var.get().strip()),
                "name": name_var.get().strip(),
                "actionId": to_int(action_text) if action_text else shared_action,
            })
        entry["positions"] = positions

    def _populate_entry_fields(self, helios_type, entry, values):
        """Fill the type-specific fields of a freshly built entry from the form
        values, dispatched by helios type."""
        saver_name = ENTRY_FIELD_SAVER_NAMES.get(helios_type)
        if saver_name:
            getattr(self, saver_name)(entry, values)
        # Every type with an editable "Format" field shares this same
        # export[0].format save path (NetworkValue/ScaledNetworkValue already
        # set it via their own savers above; this covers the rest).
        export_format = values.get("format", "").strip()
        if export_format:
            entry["exports"][0]["format"] = export_format
        # Shared save path for the Axis/RotaryEncoder/PushButton/Switch
        # "Exported Every Frame" dropdown.
        if "isExportedEveryFrame" in values:
            entry["exports"][0]["isExportedEveryFrame"] = values.get("isExportedEveryFrame") == "True"

    def _save(self):
        """Save Entry button: check required fields and ids (asking about duplicates), build
        the finished entry from the dialog, store it in result and close."""
        values = {key: var.get().strip() for key, var in self._vars.items()}

        # Validate required text fields, then that every ID field is a positive int.
        error = self._validate_required(values)
        if error:
            messagebox.showerror("Missing Field", error, parent=self)
            return
        id_error = self._validate_id_fields(values)
        if id_error:
            messagebox.showerror("Invalid ID", id_error, parent=self)
            return
        type_error = self._validate_type_specific_fields(values)
        if type_error:
            messagebox.showerror("Invalid Value", type_error, parent=self)
            return

        export_id = values.get("id", "")
        device = values.get("device", "")
        name = values.get("name", "")

        helios_type = self.helios_type
        entry = make_blank_entry(helios_type)
        entry["device"] = device
        entry["name"] = name
        entry["description"] = values.get("description", "")
        entry["exports"][0]["id"] = to_int(export_id)
        self._populate_entry_fields(helios_type, entry, values)

        # Alert on anything that would put this entry on the Warnings tab —
        # a shared Export ID(Arg), Device ID + Action ID, or Name — naming each
        # colliding function and the cause. Collisions are allowed, so the user
        # can proceed or cancel.
        collisions = self._find_entry_collisions(entry)
        if collisions and not self._confirm_collisions(collisions):
            return

        self.result = entry
        self.destroy()


# ---- Change-type dialog
class ChangeTypeDialog(tk.Toplevel):
    """Small dialog to pick a new helios type for an existing function.
    Sets self.result to the chosen full helios type string (e.g.
    'DCS.Common.Switch'), or leaves it None on cancel / no change."""
    # Map friendly tab labels back to their full helios type strings.
    LABEL_TO_TYPE = {label: helios_type for helios_type, label in TAB_LABELS.items()}

    def __init__(self, parent, entry, count=1):
        """Build the modal Change Type dialog: shows the selected function(s) and a list of the
        other Helios types to convert to. result stays None unless a new type is confirmed."""
        super().__init__(parent)
        self.transient(parent)
        self.title("Change Helios Type")
        self.configure(bg=DARK_BG)
        self.resizable(False, False)
        self.grab_set()
        self.result = None
        self._entry = entry
        self._count = count

        current_type = entry.get("heliosType", "")
        self._label_var = tk.StringVar(value=TAB_LABELS.get(current_type, current_type))

        outer = tk.Frame(self, bg=DARK_BG)
        outer.pack(fill="both", expand=True, padx=18, pady=16)
        outer.columnconfigure(1, weight=1)

        tk.Label(outer, text="Change Helios Type", bg=DARK_BG, fg=ACCENT,
                 font=FONT_TITLE).grid(row=0, column=0, columnspan=2,
                                       sticky="w", pady=(0, 12))

        name = entry.get("name", "") or "(unnamed)"
        device = entry.get("device", "") or "(no device)"
        export_id = first_export(entry).get("id", "")
        if self._count > 1:
            function_text = f"Functions:  {self._count} selected (showing '{name}')"
        else:
            function_text = f"Function:   {name}"
        tk.Label(outer, text=function_text, bg=DARK_BG, fg=TEXT_PRI,
                 font=FONT_UI).grid(row=1, column=0, columnspan=2, sticky="w")
        tk.Label(outer, text=f"Device:     {device}", bg=DARK_BG, fg=TEXT_SEC,
                 font=FONT_UI).grid(row=2, column=0, columnspan=2, sticky="w")
        tk.Label(outer, text=f"Export ID(Arg):  {export_id}", bg=DARK_BG, fg=TEXT_SEC,
                 font=FONT_UI).grid(row=3, column=0, columnspan=2, sticky="w",
                                    pady=(0, 12))

        tk.Label(outer, text="Current type", bg=DARK_BG, fg=TEXT_SEC,
                 font=FONT_UI).grid(row=4, column=0, sticky="w", pady=3)
        tk.Label(outer, text=TAB_LABELS.get(current_type, current_type), bg=DARK_BG, fg=WARN,
                 font=FONT_MONO).grid(row=4, column=1, sticky="w", padx=(8, 0), pady=3)

        tk.Label(outer, text="New type", bg=DARK_BG, fg=TEXT_SEC,
                 font=FONT_UI).grid(row=5, column=0, sticky="w", pady=3)
        combo = ttk.Combobox(outer, textvariable=self._label_var,
                             values=[TAB_LABELS[helios_type] for helios_type in HELIOS_TYPES],
                             state="readonly", width=26, font=FONT_UI)
        combo.grid(row=5, column=1, sticky="ew", padx=(8, 0), pady=3)

        note = ("Keeps device, name and Export ID(Arg) (plus the device "
                "ID where it maps).\nDescription is reset to the new type's "
                "default. All other type-specific fields reset to the "
                "new type's defaults — open\nthe entry with Edit afterwards to "
                "fill them in.")
        tk.Label(outer, text=note, bg=DARK_BG, fg=TEXT_SEC, font=FONT_UI,
                 justify="left").grid(row=6, column=0, columnspan=2,
                                      sticky="w", pady=(12, 0))

        button_row = tk.Frame(self, bg=DARK_BG)
        button_row.pack(fill="x", padx=18, pady=(0, 14))
        tk.Button(button_row, text="✓  Change Type", bg=ACCENT, fg=DARK_BG,
                  font=FONT_HEAD, relief="flat", padx=16, pady=6, cursor="hand2",
                  command=self._confirm).pack(side="right", padx=(4, 0))
        tk.Button(button_row, text="✕  Cancel", bg=MID_BG, fg=TEXT_SEC, font=FONT_UI,
                  relief="flat", padx=16, pady=6, cursor="hand2",
                  command=self.destroy).pack(side="right")

        self.update_idletasks()
        window_width, window_height = self.winfo_reqwidth(), self.winfo_reqheight()
        position_x, position_y = centered_position_on_parent(parent, window_width, window_height)
        self.geometry(f"{window_width}x{window_height}+{position_x}+{position_y}")

    def _confirm(self):
        """OK button: store the chosen type in result and close; tells the user when the chosen
        type is the one the function already has."""
        new_type = self.LABEL_TO_TYPE.get(self._label_var.get())
        if not new_type:
            self.destroy()
            return
        if new_type == self._entry.get("heliosType", ""):
            messagebox.showinfo("No Change",
                                "That's already this function's type.",
                                parent=self)
            return
        self.result = new_type
        self.destroy()


# ---- Column definitions per type
def get_columns(helios_type):
    """The grid columns shown for a Helios type, as (field id, heading, width): the common
    Export ID / Device / Name / Description columns plus the fields that only that type has."""
    base = [("id", "Export ID(Arg)", 60), ("device", "Device", 100),
            ("name", "Name", 120), ("description", "Description", 180)]
    if helios_type == DCS_LEADER + "PushButton":
        return base + [("btn_deviceId", "Btn DeviceID", 90), ("pushId", "Push ID", 80),
                       ("releaseId", "Release ID", 80)]
    if helios_type == DCS_LEADER + "Axis":
        return base + [("argumentMin", "Arg Min", 70), ("argumentMax", "Arg Max", 70),
                       ("set_deviceId", "Set DevID", 80), ("set_actionId", "Set ActID", 80)]
    if helios_type == DCS_LEADER + "ScaledNetworkValue":
        return base + [("points", "Calibration Points", 130)]
    if helios_type == DCS_LEADER + "DrawingValue":
        return base + [("unit", "Unit", 90), ("valueDescription", "Value Description", 220)]
    if helios_type == BALL_ROTATION_TYPE:
        return base + [("x_points", "X Points", 80), ("y_points", "Y Points", 80),
                       ("z_points", "Z Points", 80)]
    if helios_type == DCS_LEADER + "RotaryEncoder":
        return base + [("inc_deviceId", "Inc DevID", 80), ("inc_actionId", "Inc ActID", 80),
                       ("dec_deviceId", "Dec DevID", 80), ("dec_actionId", "Dec ActID", 80)]
    if helios_type == DCS_LEADER + "Switch":
        return base + [("deviceId", "DeviceID", 80), ("actionId", "Action ID", 80),
                       ("positions", "Positions", 120)]
    return base


def flatten_push_button(entry, flat):
    """Add the Push Button columns (device, push and release ids) to the flat grid row."""
    button = entry.get("buttons", [{}])[0]
    flat["btn_deviceId"] = str(button.get("deviceId", ""))
    flat["pushId"] = str(button.get("pushId", ""))
    flat["releaseId"] = str(button.get("releaseId", ""))


def flatten_axis(entry, flat):
    # Profiles written by Helios or by hand use the "argumentMin" / "argumentMax" keys.
    """Add the Axis columns (argument range, Set device and action) to the flat grid row."""
    flat["argumentMin"] = format_float(entry.get("argumentMin", ""))
    flat["argumentMax"] = format_float(entry.get("argumentMax", ""))
    set_action = entry.get("actions", {}).get("set", {})
    flat["set_deviceId"] = str(set_action.get("deviceId", ""))
    flat["set_actionId"] = str(set_action.get("actionId", ""))


def flatten_scaled_network_value(entry, flat):
    """Add the Scaled Network Value column (calibration point count) to the flat grid row."""
    points = entry.get("calibration", {}).get("points", [])
    flat["points"] = f"{len(points)} points"


def flatten_drawing_value(entry, flat):
    """Add the Drawing Value columns (unit and value description) to the flat grid row."""
    flat["unit"] = entry.get("unit", "")
    flat["valueDescription"] = entry.get("valueDescription", "")


def flatten_ball_rotation(entry, flat):
    """Add the Ball Rotation columns (point count per axis, or Off) to the flat grid row."""
    for axis_key, flat_key in (("calibration x", "x_points"), ("calibration y", "y_points"), ("calibration z", "z_points")):
        axis_calibration = entry.get(axis_key)
        if isinstance(axis_calibration, dict):
            point_count = len(axis_calibration.get("points", []) or [])
            flat[flat_key] = f"{point_count} points"
        else:
            flat[flat_key] = "Off"


def flatten_rotary_encoder(entry, flat):
    """Add the Rotary Encoder columns (increment and decrement device and action) to the flat grid row."""
    increment = entry.get("actions", {}).get("increment", {})
    decrement = entry.get("actions", {}).get("decrement", {})
    flat["inc_deviceId"] = str(increment.get("deviceId", ""))
    flat["inc_actionId"] = str(increment.get("actionId", ""))
    flat["dec_deviceId"] = str(decrement.get("deviceId", ""))
    flat["dec_actionId"] = str(decrement.get("actionId", ""))


def flatten_switch(entry, flat):
    """Add the Switch columns (device, position count and default action id) to the flat grid row."""
    flat["deviceId"] = str(entry.get("deviceId", ""))
    positions = entry.get("positions", [])
    flat["positions"] = f"{len(positions)} positions"
    # The grid shows the switch's default Action ID (falling back to
    # Position 2, then Position 1, only when no default is stored).
    flat["actionId"] = _switch_default_action_id(entry)


def flatten_entry(entry):
    """Turn one profile function into a flat {column: text} dict for its device tab: the common
    columns (Export ID, device, name, description) plus the fields of its type - button ids for
    a Push Button, argument range and set action for an Axis, calibration points for a Scaled
    Network Value, positions for a Switch, and so on. Reads both spellings of the argument keys
    so imported and hand-written profiles display alike. One pass over the function's own data."""
    export = first_export(entry)
    flat = {
        "id":          str(export.get("id", "")),
        "device":      entry.get("device", ""),
        "name":        entry.get("name", ""),
        "description": entry.get("description", ""),
    }
    type_fields = {
        DCS_LEADER + "PushButton": flatten_push_button,
        DCS_LEADER + "Axis": flatten_axis,
        DCS_LEADER + "ScaledNetworkValue": flatten_scaled_network_value,
        DCS_LEADER + "DrawingValue": flatten_drawing_value,
        BALL_ROTATION_TYPE: flatten_ball_rotation,
        DCS_LEADER + "RotaryEncoder": flatten_rotary_encoder,
        DCS_LEADER + "Switch": flatten_switch,
    }
    add_type_fields = type_fields.get(entry.get("heliosType", ""))
    if add_type_fields is not None:
        add_type_fields(entry, flat)
    return flat


# ---- Editing several rows at once (right-click > Edit…)
# One row opens the full Edit dialog.  Several rows open BulkEditDialog, which lists only the fields that
# every selected row has; only the fields that were changed in the dialog are written to the rows.
def _bulk_nested(entry, *path):
    """entry[path[0]][path[1]]… when every step is a dict (a list step uses its first item), else None."""
    node = entry
    for key in path:
        if isinstance(node, list):
            node = node[0] if node else None
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def _bulk_set_nested(entry, path, value):
    """Set entry[path…] = value, creating the dicts (and the first item of a list) on the way."""
    node = entry
    for key in path[:-1]:
        child = node.get(key)
        if isinstance(child, list):
            if not child or not isinstance(child[0], dict):
                child[:] = [{}]
            child = child[0]
        elif not isinstance(child, dict):
            child = {}
            node[key] = child
        node = child
    node[path[-1]] = value


# field id -> (label, where it lives in the entry, kind); kind is "text", "int" or "number"
BULK_EDIT_FIELDS = (
    ("device", "Device", ("device",), "text"),
    ("name", "Name", ("name",), "text"),
    ("description", "Description", ("description",), "text"),
    ("format", "Format (all exports)", ("exports", "format"), "text"),
    ("unit", "Unit", ("unit",), "text"),
    ("valueDescription", "Value Description", ("valueDescription",), "text"),
    ("btn_deviceId", "Btn DeviceID", ("buttons", "deviceId"), "int"),
    ("pushId", "Push ID", ("buttons", "pushId"), "int"),
    ("releaseId", "Release ID", ("buttons", "releaseId"), "int"),
    ("argumentMin", "Arg Min", ("argumentMin",), "number"),
    ("argumentMax", "Arg Max", ("argumentMax",), "number"),
    ("set_deviceId", "Set DevID", ("actions", "set", "deviceId"), "int"),
    ("set_actionId", "Set ActID", ("actions", "set", "actionId"), "int"),
    ("inc_deviceId", "Inc DevID", ("actions", "increment", "deviceId"), "int"),
    ("inc_actionId", "Inc ActID", ("actions", "increment", "actionId"), "int"),
    ("dec_deviceId", "Dec DevID", ("actions", "decrement", "deviceId"), "int"),
    ("dec_actionId", "Dec ActID", ("actions", "decrement", "actionId"), "int"),
    ("deviceId", "DeviceID", ("deviceId",), "int"),
)


BULK_DIRECT_FIELDS = ("unit", "valueDescription", "argumentMin", "argumentMax", "deviceId")


def bulk_format_text(entry):
    """The format of an entry's first export, or None when it has no exports."""
    exports = entry.get("exports")
    return str(first_export(entry).get("format", "")) if isinstance(exports, list) and exports else None


def bulk_field_value(entry, field_id):
    """The text of one editable field of an entry, or None when this entry does not have the field."""
    definition = next((item for item in BULK_EDIT_FIELDS if item[0] == field_id), None)
    if definition is None:
        return None
    if field_id == "format":
        return bulk_format_text(entry)
    if field_id in ("device", "name", "description"):
        value = entry.get(field_id, "")
    elif field_id not in {column[0] for column in get_columns(entry.get("heliosType", ""))}:
        return None
    elif field_id in BULK_DIRECT_FIELDS:
        value = entry.get(field_id, "")
    else:
        value = _bulk_nested(entry, *definition[2])
    return "" if value is None else str(value)


def bulk_common_fields(entries):
    """The editable fields every entry has: [(field id, label, kind, common text or None when they differ)]."""
    fields = []
    for field_id, label, _path, kind in BULK_EDIT_FIELDS:
        values = [bulk_field_value(entry, field_id) for entry in entries]
        if any(value is None for value in values):
            continue
        fields.append((field_id, label, kind, values[0] if len(set(values)) == 1 else None))
    return fields


def bulk_convert(text, kind, label):
    """The value to store for text typed in the bulk-edit dialog; ValueError names the field when it is not valid."""
    text = text.strip() if kind != "text" else text
    if kind == "text":
        return text
    if kind == "int":
        if re.fullmatch(r"-?\d+", text):
            return int(text)
        raise ValueError(f"{label} must be a whole number.")
    try:
        number = float(text)
    except ValueError:
        raise ValueError(f"{label} must be a number.") from None
    return int(number) if re.fullmatch(r"-?\d+", text) else number


def bulk_apply(entry, field_id, value):
    """Write one converted value into an entry."""
    definition = next(item for item in BULK_EDIT_FIELDS if item[0] == field_id)
    if field_id == "format":
        for export in entry.get("exports", []):
            if isinstance(export, dict):
                export["format"] = value
        return
    existing = _bulk_nested(entry, *definition[2])
    if isinstance(existing, str) and not isinstance(value, str):
        value = str(value)                  # the file keeps this value as text (ids are often "37"): keep it so
    _bulk_set_nested(entry, definition[2], value)


class BulkEditDialog(tk.Toplevel):
    """Edit the fields that all the selected rows have in common.  result is {field id: text} for the
    fields that were changed, or None when cancelled."""

    def __init__(self, parent, row_count, fields):
        super().__init__(parent)
        self.withdraw()
        self.transient(parent)
        self.title(f"Edit {row_count} rows")
        self.configure(bg=DARK_BG)
        self.resizable(False, False)
        self.result = None
        self._fields = fields
        self._initial = {}
        self._vars = {}
        body = tk.Frame(self, bg=DARK_BG, padx=16, pady=12)
        body.pack(fill="both", expand=True)
        tk.Label(body, text=f"{row_count} rows selected \u2014 these are the fields they all have.\n"
                            "Only the fields you change are applied to every selected row.",
                 bg=DARK_BG, fg=TEXT_PRI, font=FONT_UI, justify="left").grid(
                     row=0, column=0, columnspan=3, sticky="w", pady=(0, 10))
        for row_number, (field_id, label, _kind, common) in enumerate(fields, 1):
            tk.Label(body, text=label, bg=DARK_BG, fg=TEXT_PRI, font=FONT_UI, anchor="w").grid(
                row=row_number, column=0, sticky="w", padx=(0, 10), pady=3)
            variable = tk.StringVar(master=self, value=common if common is not None else "")
            self._vars[field_id] = variable
            self._initial[field_id] = variable.get()
            tk.Entry(body, textvariable=variable, width=44, bg=MID_BG, fg=TEXT_PRI, insertbackground=TEXT_PRI,
                     relief="flat", font=FONT_UI).grid(row=row_number, column=1, sticky="ew", pady=3, ipady=2)
            if common is None:
                tk.Label(body, text="(values differ)", bg=DARK_BG, fg=TEXT_SEC, font=FONT_UI).grid(
                    row=row_number, column=2, sticky="w", padx=(8, 0))
        if not fields:
            tk.Label(body, text="These rows have no field in common.", bg=DARK_BG, fg=TEXT_SEC, font=FONT_UI).grid(
                row=1, column=0, columnspan=3, sticky="w")
        buttons = tk.Frame(body, bg=DARK_BG)
        buttons.grid(row=len(fields) + 2, column=0, columnspan=3, sticky="e", pady=(12, 0))
        tk.Button(buttons, text="Apply", bg=ACCENT, fg=DARK_BG, font=FONT_UI, relief="flat", padx=16, pady=4,
                  cursor="hand2", command=self._apply).pack(side="left", padx=(0, 8))
        tk.Button(buttons, text="Cancel", bg=MID_BG, fg=TEXT_PRI, font=FONT_UI, relief="flat", padx=16, pady=4,
                  cursor="hand2", command=self.destroy).pack(side="left")
        self.bind("<Escape>", lambda event: self.destroy())
        self.bind("<Return>", lambda event: self._apply())
        center_over(parent, self)
        self.deiconify()
        self.grab_set()

    def _apply(self):
        changed = {}
        for field_id, label, kind, _common in self._fields:
            text = self._vars[field_id].get()
            if text == self._initial[field_id]:
                continue
            try:
                bulk_convert(text, kind, label)
            except ValueError as error:
                messagebox.showwarning("Edit", str(error), parent=self)
                return
            changed[field_id] = text
        if not changed:
            messagebox.showinfo("Edit", "Nothing was changed.", parent=self)
            return
        self.result = changed
        self.destroy()


ADDED_FLAG = "_added_since_save"   # private: device added since the last save (stripped on save)


FORMAT_ERROR_ROW_BACKGROUND = "#8b1a1a"      # a device row whose "format" is wrong (its tab and the Warnings list)


FORMAT_ERROR_ROW_FOREGROUND = "#ffffff"


def function_format_errors(function):
    """The "format" values of a device that are not a printf-style number format: every value of
    an exports[].format (and of a top-level "format") that does not start with % or does not end
    in f or d (%0.1f, %.3f, %1d are fine; 0.1f, %.3 and a blank format are errors)."""
    candidates = []
    exports = function.get("exports")
    if isinstance(exports, list):
        candidates += [export["format"] for export in exports if isinstance(export, dict) and "format" in export]
    if "format" in function:
        candidates.append(function["format"])
    bad_formats = []
    for candidate in candidates:
        text = "" if candidate is None else str(candidate)
        if not (text.startswith("%") and text.endswith(("f", "d"))):
            bad_formats.append(text)
    return bad_formats


def function_missing_fields(function):
    """The identifying fields a device lacks: "Device" and/or "Name" when blank or missing."""
    missing = []
    for key, label in (("device", "Device"), ("name", "Name")):
        value = function.get(key)
        if value is None or not str(value).strip():
            missing.append(label)
    return missing


# FILE ▸ VIEW DEVICES
DEVICE_VIEWER_COLUMNS = ("Arg", "Name", "Device Type", "Device ID", "Action ID")


DEVICE_VIEWER_COLUMN_WIDTHS = (70, 260, 170, 90, 90)


class DeviceViewerWindow(tk.Toplevel):
    """JSON ▸ View Devices: pick (or type) a device name and see every function of that
    device: Arg, Name, Device Type, Device ID and Action ID.  Rows start sorted by
    Device ID, then Action ID, then Arg (blank numbers last); any header re-sorts by its
    column (again to reverse).  Double-click a row to show that function in its tab.
    The list always reflects the active document at the moment it is shown."""

    def __init__(self, host_window):
        """Build the window: the device name box (a drop-down you can also type in), a
        count, and the table; then fill the drop-down from the active profile."""
        super().__init__(host_window)
        self.host_window = host_window
        self.title("View Devices")
        self.configure(bg=PANEL_BG)
        window_width, window_height = 760, 460
        position_x, position_y = centered_position_on_parent(host_window, window_width, window_height)
        self.geometry(f"{window_width}x{window_height}+{position_x}+{position_y}")
        self.all_device_names = []
        self.sorted_column = None                      # None = the default Device ID / Action ID / Arg order
        self.sort_descending = False

        chooser_row = tk.Frame(self, bg=PANEL_BG, pady=8)
        chooser_row.pack(fill="x", padx=10)
        tk.Label(chooser_row, text="Device", bg=PANEL_BG, fg=TEXT_SEC, font=FONT_UI).pack(side="left")
        self.device_name_variable = tk.StringVar()
        self.device_chooser = ttk.Combobox(chooser_row, textvariable=self.device_name_variable, width=40)
        self.device_chooser.pack(side="left", padx=(8, 0))
        self.device_chooser.bind("<<ComboboxSelected>>", lambda event: self.show_device_functions())
        self.device_chooser.bind("<KeyRelease>", self.on_device_text_typed)
        self.device_chooser.bind("<Return>", lambda event: self.show_device_functions())
        self.count_label = tk.Label(chooser_row, text="", bg=PANEL_BG, fg=ACCENT2, font=FONT_HEAD)
        self.count_label.pack(side="right")

        table_container = tk.Frame(self, bg=PANEL_BG)
        table_container.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        vertical_scrollbar = ttk.Scrollbar(table_container, orient="vertical")
        self.functions_view = ttk.Treeview(table_container, columns=DEVICE_VIEWER_COLUMNS, show="headings",
                                           selectmode="browse", yscrollcommand=vertical_scrollbar.set)
        vertical_scrollbar.configure(command=self.functions_view.yview)
        for column_name, column_width in zip(DEVICE_VIEWER_COLUMNS, DEVICE_VIEWER_COLUMN_WIDTHS):
            centered = column_name in ("Arg", "Device ID", "Action ID")
            self.functions_view.heading(column_name, text=column_name, anchor="center" if centered else "w",
                                        command=lambda clicked_column=column_name: self.sort_by_column(clicked_column))
            self.functions_view.column(column_name, width=column_width, minwidth=50, stretch=True,
                                       anchor="center" if centered else "w")
        self.functions_view.tag_configure("even_row", background=ROW_EVEN)
        self.functions_view.tag_configure("odd_row", background=ROW_ODD)
        vertical_scrollbar.pack(side="right", fill="y")
        self.functions_view.pack(side="left", fill="both", expand=True)
        self.functions_view.bind("<Double-1>", self.jump_to_selected_function)
        self.functions_view.bind("<Return>", self.jump_to_selected_function)
        tk.Label(self, text="Double-click a row to show it in its tab", bg=PANEL_BG, fg=TEXT_SEC,
                 font=FONT_UI).pack(side="left", padx=10, pady=(0, 8))
        self.reload_device_names()
        self.device_chooser.focus_set()

    def reload_device_names(self):
        """Fill the drop-down with every device name of the active profile (sorted, each once).
        O(functions)."""
        self.host_window._sync_header_to_data()
        device_names = {str(function.get("device", "")).strip() for function in self.host_window._data.get("functions", [])}
        device_names.discard("")
        self.all_device_names = sorted(device_names, key=str.lower)
        self.device_chooser.configure(values=self.all_device_names)
        self.show_device_functions()

    def on_device_text_typed(self, event):
        """While typing: narrow the drop-down list to the names containing the text, and show
        the matching functions."""
        if event.keysym in ("Up", "Down", "Return", "Escape", "Tab"):
            return
        typed_text = self.device_name_variable.get().strip().lower()
        matching_names = [name for name in self.all_device_names if typed_text in name.lower()] if typed_text \
            else self.all_device_names
        self.device_chooser.configure(values=matching_names)
        self.show_device_functions()

    def chosen_device_names(self):
        """The device(s) to show: the name typed / picked (ignoring upper / lower case); when no
        name matches exactly, every name containing the text.  Empty text -> none."""
        typed_text = self.device_name_variable.get().strip().lower()
        if not typed_text:
            return set()
        exact_names = {name for name in self.all_device_names if name.lower() == typed_text}
        return exact_names or {name for name in self.all_device_names if typed_text in name.lower()}

    @staticmethod
    def number_or_last(cell_text):
        """A cell as a number for sorting; blanks and non-numbers sort after every number."""
        number = parse_number_or_none(cell_text)
        return (0, number) if number is not None else (1, 0.0)

    def default_sort_key(self, row_values):
        """Default order: Device ID, then Action ID, then Arg (blank numbers last), then Name."""
        arg_text, name_text, _type_text, device_id_text, action_id_text = row_values
        return (self.number_or_last(device_id_text), self.number_or_last(action_id_text),
                self.number_or_last(arg_text), name_text.lower())

    def show_device_functions(self):
        """(Re)fill the table with the chosen device's functions from the active profile, in
        the current sort order.  O(functions + shown rows x log shown rows)."""
        chosen_names = self.chosen_device_names()
        rows = self.sorted_function_rows(self.function_rows_of_devices(chosen_names))
        self.functions_view.delete(*self.functions_view.get_children())
        for row_number, (function_index, row_values) in enumerate(rows):
            self.functions_view.insert("", tk.END, iid=str(function_index), values=row_values,
                                       tags=("odd_row" if row_number % 2 else "even_row",))
        device_count = len(chosen_names)
        self.count_label.configure(
            text=(f"{len(rows)} function{'' if len(rows) == 1 else 's'}"
                  + (f" in {device_count} devices" if device_count > 1 else "")) if chosen_names else "")
        for column_name in DEVICE_VIEWER_COLUMNS:
            arrow = ("  ▼" if self.sort_descending else "  ▲") if column_name == self.sorted_column else ""
            self.functions_view.heading(column_name, text=column_name + arrow)

    def function_rows_of_devices(self, chosen_names):
        """[(function index, (Arg, Name, Device Type, Device ID, Action ID))] of the functions of the chosen devices."""
        rows = []
        for function_index, function in enumerate(self.host_window._data.get("functions", [])):
            if str(function.get("device", "")).strip() not in chosen_names:
                continue
            helios_type = function.get("heliosType", "")
            device_id, action_id = best_effort_ids(function)
            rows.append((function_index, (str(first_export(function).get("id", "")), str(function.get("name", "")),
                                          TAB_LABELS.get(helios_type, helios_type.split(".")[-1]),
                                          device_id, action_id)))
        return rows

    def sorted_function_rows(self, rows):
        """The rows in the current sort order (the default order until a header is clicked);
        rows with a blank value in the sorted column come last."""
        if self.sorted_column is None:
            return sorted(rows, key=lambda row: self.default_sort_key(row[1]))
        column_position = DEVICE_VIEWER_COLUMNS.index(self.sorted_column)
        filled = [row for row in rows if row[1][column_position].strip()]
        blank = [row for row in rows if not row[1][column_position].strip()]
        filled.sort(key=lambda row: CommandTablePanel.natural_sort_key(row[1][column_position]),
                    reverse=self.sort_descending)
        return filled + blank

    def sort_by_column(self, column_name):
        """Header clicked: sort by that column (again to reverse); blanks stay last."""
        if self.sorted_column == column_name:
            self.sort_descending = not self.sort_descending
        else:
            self.sorted_column, self.sort_descending = column_name, False
        self.show_device_functions()

    def jump_to_selected_function(self, _event=None):
        """Show the selected function in its tab (Devices ▸ its type) and select it."""
        selected_ids = self.functions_view.selection()
        if not selected_ids:
            return
        function_index = int(selected_ids[0])
        functions = self.host_window._data.get("functions", [])
        if function_index >= len(functions):
            return                                      # the profile changed since it was shown
        helios_type = functions[function_index].get("heliosType", "")
        if helios_type in TAB_LABELS:
            self.host_window._select_tab(helios_type)
            self.host_window._select_function(helios_type, function_index)


CHANGE_DEVICE_COLUMNS = ("Arg#", "Name", "Device", "Device ID", "Type", "Action ID")


CHANGE_DEVICE_COLUMN_WIDTHS = (60, 170, 130, 80, 110, 80)


class ChangeDeviceIdDialog(tk.Toplevel):
    """Change Device ID: shows the Current Device / Current Device ID of the entry picked in the
    Selection window, and takes a New Device Name (a drop-down you can type in, listing the
    profile's devices) and a New Device ID (starts as the Current Device ID).  Apply to Selection
    changes the entries selected in the Selection window; Apply to All changes every entry in
    it.  Changed entries leave the Selection window; the dialog closes with it."""

    def __init__(self, editor, selection_window, device_names):
        """editor: the main window (it does the changing); selection_window: a SelectionWindow
        whose entries are (key, row dict with "Device" and "Device ID"); device_names: the
        profile's device names for the drop-down."""
        super().__init__(editor)
        self.editor = editor
        self.selection_window = selection_window
        self.title("Change Device ID")
        self.configure(bg=DARK_BG)
        self.transient(editor)
        self.resizable(False, False)
        self.current_device = tk.StringVar()
        self.current_device_id = tk.StringVar()
        self.new_device_name = tk.StringVar()
        self.new_device_id = tk.StringVar()

        outer = tk.Frame(self, bg=DARK_BG)
        outer.pack(fill="both", expand=True, padx=18, pady=16)
        outer.columnconfigure(1, weight=1)
        for row_number, (label_text, text_variable) in enumerate((
                ("Current Device", self.current_device), ("Current Device ID", self.current_device_id))):
            tk.Label(outer, text=label_text, bg=DARK_BG, fg=TEXT_PRI, font=FONT_UI).grid(
                row=row_number, column=0, sticky="w", pady=3)
            tk.Label(outer, textvariable=text_variable, bg=MID_BG, fg=ACCENT2, font=FONT_MONO, anchor="w",
                     width=34, padx=4).grid(row=row_number, column=1, sticky="ew", padx=(10, 0), pady=3)
        tk.Label(outer, text="New Device Name", bg=DARK_BG, fg=TEXT_PRI, font=FONT_UI).grid(
            row=2, column=0, sticky="w", pady=3)
        self.name_box = ttk.Combobox(outer, textvariable=self.new_device_name, values=device_names_as_shown(device_names), width=36)
        self.name_box.grid(row=2, column=1, sticky="ew", padx=(10, 0), pady=3)
        tk.Label(outer, text="New Device ID", bg=DARK_BG, fg=TEXT_PRI, font=FONT_UI).grid(
            row=3, column=0, sticky="w", pady=3)
        tk.Entry(outer, textvariable=self.new_device_id, bg=MID_BG, fg=TEXT_PRI, insertbackground=TEXT_PRI,
                 relief="flat", font=FONT_MONO, width=36).grid(row=3, column=1, sticky="ew", padx=(10, 0), pady=3)

        buttons = tk.Frame(self, bg=DARK_BG)
        buttons.pack(fill="x", padx=18, pady=(0, 14))
        tk.Button(buttons, text="Apply to Selection", bg=ACCENT, fg=DARK_BG, font=FONT_HEAD, relief="flat",
                  padx=14, pady=5, cursor="hand2", command=lambda: self.apply(False)).pack(side="left")
        tk.Button(buttons, text="Apply to All", bg=ACCENT2, fg=DARK_BG, font=FONT_HEAD, relief="flat",
                  padx=14, pady=5, cursor="hand2", command=lambda: self.apply(True)).pack(side="left", padx=(8, 0))
        tk.Button(buttons, text="Close", bg=MID_BG, fg=TEXT_SEC, font=FONT_UI, relief="flat",
                  padx=14, pady=5, cursor="hand2", command=self.close).pack(side="right")

        view = selection_window.selection_view
        view.bind("<<TreeviewSelect>>", lambda event: self.show_current(), add="+")
        selection_window.bind("<Destroy>", self.on_selection_window_destroyed, add="+")
        self.protocol("WM_DELETE_WINDOW", self.close)
        first_keys = view.get_children()
        if first_keys:
            view.selection_set(first_keys[0])
        self.show_current()

    def show_current(self):
        """Fill Current Device / Current Device ID (and the New Device fields) from the first entry
        selected in the Selection window; the New Device ID starts as the Current Device ID."""
        selected = self.selection_window.selection_view.selection()
        if not selected:
            return
        row = self.selection_window.rows_by_key[selected[0]]
        self.current_device.set(prettify_label(row.get("Device", "")))
        self.current_device_id.set(str(row.get("Device ID", "")))
        self.new_device_name.set(prettify_label(row.get("Device", "")))
        self.new_device_id.set(str(row.get("Device ID", "")))

    def apply(self, to_all):
        """Apply to All / Apply to Selection: give those Selection entries the New Device Name and
        New Device ID, then take them out of the Selection window."""
        view = self.selection_window.selection_view
        keys = list(view.get_children()) if to_all else list(view.selection())
        if not keys:
            messagebox.showinfo("Change Device ID", "Select one or more entries in the Selection window first.",
                                parent=self)
            return
        new_name, new_id = self.new_device_name.get().strip(), self.new_device_id.get().strip()
        if not new_name:
            messagebox.showerror("Change Device ID", "Enter or choose a New Device Name.", parent=self)
            return
        if new_id and not (new_id.isdigit() and int(new_id) > 0):
            messagebox.showerror("Change Device ID", "The New Device ID must be a positive whole number.",
                                 parent=self)
            return
        new_name = device_name_lookup(self.editor.profile_device_names()).get(new_name.lower(), new_name)
        self.editor.apply_device_change(
            [self.selection_window.rows_by_key[key]["_function"] for key in keys], new_name, new_id)
        for key in keys:
            self.selection_window.remove_entry(key)
        self.name_box.configure(values=device_names_as_shown(self.editor.profile_device_names()))
        if not view.get_children():
            self.close()
            return
        view.selection_set(view.get_children()[0])
        self.show_current()

    def on_selection_window_destroyed(self, event):
        """The Selection window was closed: close this dialog with it."""
        if event.widget is self.selection_window and self.winfo_exists():
            self.destroy()

    def close(self):
        """Close button: close this dialog and the Selection window."""
        if self.selection_window.winfo_exists():
            self.selection_window.destroy()
        if self.winfo_exists():
            self.destroy()


class JsonControlsTab:
    """The JSON Controls tab (Devices): one list per Helios type, Warnings, Full View, and editing, copying, undo and descriptions of the entries."""

    def _build_json_controls_tab(self):
        """Build the Devices tab: one sub tab per Helios type, then Warnings and Full View."""
        # ---- Devices: one sub tab per Helios type, then Collisions
        devices_frame = tk.Frame(self._main_notebook, bg=PANEL_BG)
        self._main_notebook.add(devices_frame, text=DEVICES_TAB_LABEL)
        self._devices_notebook = ttk.Notebook(devices_frame)
        self._devices_notebook.pack(fill="both", expand=True, padx=0, pady=(4, 0))
        for helios_type in HELIOS_TYPES:
            frame = tk.Frame(self._devices_notebook, bg=PANEL_BG)
            self._devices_notebook.add(frame, text=TAB_LABELS[helios_type])
            self._build_tab(frame, helios_type)
        # Collisions flags functions sharing an Export ID(Arg), or a Device ID + Action ID,
        # and highlights the shared value.
        collisions_frame = tk.Frame(self._devices_notebook, bg=PANEL_BG)
        self._devices_notebook.add(collisions_frame, text=COLLISIONS_TAB_LABEL)
        self._build_collisions_tab(collisions_frame)
        devices_full_view_frame = tk.Frame(self._devices_notebook, bg=PANEL_BG)
        self._devices_notebook.add(devices_full_view_frame, text=FULL_VIEW_TAB_LABEL)
        self._build_full_view_tab(devices_full_view_frame, document_tabs=True)


    def _build_collisions_tab(self, frame):
        """Build the Warnings tab: a description, a count and a scrollable area listing
        groups of functions that share ids or names."""
        toolbar = tk.Frame(frame, bg=PANEL_BG, pady=6)
        toolbar.pack(fill="x", padx=8)
        tk.Label(toolbar,
                 text="Functions sharing an Export ID(Arg), a Device ID + Action ID, or a Device + Name"
                      "   (double-click a row to go to it)",
                 bg=PANEL_BG, fg=TEXT_HEAD, font=FONT_HEAD).pack(side="left")
        tk.Button(toolbar, text="⟳  Refresh", bg=ACCENT, fg=DARK_BG, font=FONT_UI,
                  relief="flat", padx=12, pady=4, cursor="hand2",
                  command=self._refresh_collisions).pack(side="left", padx=(12, 0))
        self._collision_count_label = tk.Label(toolbar, text="", bg=PANEL_BG,
                                              fg=TEXT_SEC, font=FONT_UI)
        self._collision_count_label.pack(side="right")

        self._build_document_tabs(frame)
        # Only the warnings that are active are shown, stacked and sharing the height equally (drag a bar to
        # resize): Collisions, Formatting Error, and devices with no Device or Name.
        split = tk.PanedWindow(frame, orient="vertical", bg=BORDER, sashwidth=6, sashrelief="flat", bd=0)
        container = tk.Frame(split, bg=PANEL_BG)
        format_frame = tk.Frame(split, bg=PANEL_BG)
        missing_frame = tk.Frame(split, bg=PANEL_BG)
        collision_header = tk.Frame(container, bg=PANEL_BG)
        collision_header.pack(fill="x", pady=(6, 4))
        tk.Label(collision_header, text="Collisions", bg=PANEL_BG, fg=TEXT_HEAD, font=FONT_HEAD).pack(side="left")
        collision_body = tk.Frame(container, bg=PANEL_BG)
        collision_body.pack(fill="both", expand=True)
        self._build_format_error_list(format_frame)
        self._build_missing_list(missing_frame)
        self._warning_split = split
        self._warning_panes = (container, format_frame, missing_frame)
        self._warning_shown = None
        self._no_warnings_label = tk.Label(frame, text="\u2713  No warnings.", bg=PANEL_BG, fg=SUCCESS,
                                           font=FONT_UI, anchor="w", padx=16, pady=12)

        def equalize(event=None, paned=split):
            """Share the height equally between the panes shown (once the tab has a size)."""
            count = len(paned.panes())
            if paned.winfo_height() > 100:
                for number in range(count - 1):
                    paned.sash_place(number, 0, paned.winfo_height() * (number + 1) // count)
                self._warning_shown_changed = False       # done until the set of sections changes again

        self._equalize_warning_panes = equalize
        split.bind("<Configure>", lambda event: equalize() if self._warning_shown_changed else None)
        self._warning_shown_changed = False
        canvas = tk.Canvas(collision_body, bg=PANEL_BG, highlightthickness=0)
        vertical_sb = ttk.Scrollbar(collision_body, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=vertical_sb.set)
        vertical_sb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(canvas, bg=PANEL_BG)
        window_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfig(window_id, width=event.width))
        self._collision_inner = inner
        self._refresh_collisions()

    def _build_format_error_list(self, frame):
        """The bottom half of the Warnings tab: "Formatting Error", the devices that have a
        "format" not starting with % or not ending in f or d.  Double-click goes to the device."""
        header = tk.Frame(frame, bg=PANEL_BG)
        header.pack(fill="x", pady=(6, 4))
        tk.Label(header, text="Formatting Error", bg=PANEL_BG, fg=TEXT_HEAD, font=FONT_HEAD).pack(side="left")
        tk.Label(header, text="   format must start with % and end in f or d   (double-click a row to go to it)",
                 bg=PANEL_BG, fg=TEXT_SEC, font=FONT_UI).pack(side="left")
        self._format_error_count_label = tk.Label(header, text="", bg=PANEL_BG, fg=TEXT_SEC, font=FONT_UI)
        self._format_error_count_label.pack(side="right")
        holder = tk.Frame(frame, bg=PANEL_BG)
        holder.pack(fill="both", expand=True)
        columns = (("type", "Device Type", 140), ("device", "Device", 200), ("name", "Name", 280),
                   ("id", "ID", 70), ("format", "Format", 140))
        scrollbar = ttk.Scrollbar(holder, orient="vertical")
        table = ttk.Treeview(holder, columns=[column[0] for column in columns], show="headings",
                             selectmode="extended", yscrollcommand=scrollbar.set)
        scrollbar.configure(command=table.yview)
        for column_id, heading, width in columns:
            table.heading(column_id, text=heading, anchor="w")
            table.column(column_id, width=width, anchor="w", stretch=column_id == "name")
        table.tag_configure("format_error", background=FORMAT_ERROR_ROW_BACKGROUND,
                            foreground=FORMAT_ERROR_ROW_FOREGROUND)
        scrollbar.pack(side="right", fill="y")
        table.pack(side="left", fill="both", expand=True)
        table.bind("<Button-2>" if sys.platform == "darwin" else "<Button-3>",
                   lambda event, chosen=table: self._show_warning_row_menu(event, chosen))
        table.bind("<Double-1>", self._go_to_format_error)
        self._format_error_table = table

    def _build_missing_list(self, frame):
        """A Warnings section: devices that have no Device or no Name.  Double-click goes to the device."""
        header = tk.Frame(frame, bg=PANEL_BG)
        header.pack(fill="x", pady=(6, 4))
        tk.Label(header, text="Missing Device / Name", bg=PANEL_BG, fg=TEXT_HEAD, font=FONT_HEAD).pack(side="left")
        tk.Label(header, text="   every device needs a Device and a Name   (double-click a row to go to it)",
                 bg=PANEL_BG, fg=TEXT_SEC, font=FONT_UI).pack(side="left")
        self._missing_count_label = tk.Label(header, text="", bg=PANEL_BG, fg=TEXT_SEC, font=FONT_UI)
        self._missing_count_label.pack(side="right")
        holder = tk.Frame(frame, bg=PANEL_BG)
        holder.pack(fill="both", expand=True)
        columns = (("type", "Device Type", 140), ("device", "Device", 200), ("name", "Name", 280),
                   ("id", "ID", 70), ("missing", "Missing", 140))
        scrollbar = ttk.Scrollbar(holder, orient="vertical")
        table = ttk.Treeview(holder, columns=[column[0] for column in columns], show="headings",
                             selectmode="extended", yscrollcommand=scrollbar.set)
        scrollbar.configure(command=table.yview)
        for column_id, heading, width in columns:
            table.heading(column_id, text=heading, anchor="w")
            table.column(column_id, width=width, anchor="w", stretch=column_id == "name")
        table.tag_configure("format_error", background=FORMAT_ERROR_ROW_BACKGROUND,
                            foreground=FORMAT_ERROR_ROW_FOREGROUND)
        scrollbar.pack(side="right", fill="y")
        table.pack(side="left", fill="both", expand=True)
        table.bind("<Button-2>" if sys.platform == "darwin" else "<Button-3>",
                   lambda event, chosen=table: self._show_warning_row_menu(event, chosen))
        table.bind("<Double-1>", lambda event: self._go_to_table_row(self._missing_table, event))
        self._missing_table = table

    def _show_warning_row_menu(self, event, table):
        """Right-click on a Warnings row: Edit… the selected rows (one: full dialog; several: common fields)."""
        row = table.identify_row(event.y)
        if row and row not in table.selection():
            table.selection_set(row)
        selected = table.selection()
        menu = tk.Menu(self, tearoff=False, bg=MID_BG, fg=TEXT_PRI, activebackground=ACCENT,
                       activeforeground=DARK_BG, font=FONT_UI)
        menu.add_command(label="Edit\u2026" if len(selected) <= 1 else f"Edit {len(selected)} rows\u2026",
                         state="normal" if selected else "disabled",
                         command=lambda: self._edit_functions([int(item) for item in table.selection()]))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    def _refresh_missing_list(self):
        """Rebuild the Missing Device / Name list; returns how many devices are listed."""
        table = getattr(self, "_missing_table", None)
        if table is None:
            return 0
        table.delete(*table.get_children())
        count = 0
        for function_index, function in enumerate(self._data.get("functions", [])):
            missing = function_missing_fields(function)
            if not missing:
                continue
            count += 1
            table.insert("", "end", iid=str(function_index), tags=("format_error",), values=(
                TAB_LABELS.get(function.get("heliosType", ""), function.get("heliosType", "")),
                function.get("device", ""), function.get("name", ""),
                first_export(function).get("id", ""), " + ".join(missing)))
        plural = "s" if count != 1 else ""
        self._missing_count_label.configure(text=f"{count} device{plural}")
        return count

    def _show_active_warnings(self, collisions_active, format_count, missing_count):
        """Show only the Warnings sections that have something to report (or "No warnings")."""
        split = getattr(self, "_warning_split", None)
        if split is None:
            return
        wanted = tuple(pane for pane, active in zip(self._warning_panes,
                                                    (collisions_active, format_count > 0, missing_count > 0)) if active)
        if wanted != self._warning_shown:
            for pane in split.panes():
                split.forget(pane)
            for pane in wanted:
                split.add(pane, stretch="always")
            self._warning_shown = wanted
            self._warning_shown_changed = True
            self.after_idle(self._equalize_warning_panes)
        if wanted:
            self._no_warnings_label.pack_forget()
            if not split.winfo_ismapped():
                split.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        else:
            split.pack_forget()
            self._no_warnings_label.pack(fill="x", padx=8)

    def _go_to_format_error(self, event):
        """Double-click on a Formatting Error row: show that device in its tab."""
        table = self._format_error_table
        row = table.identify_row(event.y)
        if row:
            self._go_to_function(int(row))

    def _refresh_format_errors(self):
        """Rebuild the Formatting Error list from the current profile."""
        table = getattr(self, "_format_error_table", None)
        if table is None:
            return 0
        table.delete(*table.get_children())
        error_count = 0
        for function_index, function in enumerate(self._data.get("functions", [])):
            bad_formats = function_format_errors(function)
            if not bad_formats:
                continue
            error_count += 1
            table.insert("", "end", iid=str(function_index), tags=("format_error",), values=(
                TAB_LABELS.get(function.get("heliosType", ""), function.get("heliosType", "")),
                function.get("device", ""), function.get("name", ""),
                first_export(function).get("id", ""), " | ".join(bad_formats) or "(blank)"))
        plural = "s" if error_count != 1 else ""
        self._format_error_count_label.configure(text=f"{error_count} device{plural}")
        return error_count

    @staticmethod
    def _collision_cells(entry):
        """The collision columns: ID, Name, Device Type, DeviceID, ActionID, plus
        a trailing Function label so each colliding row is identifiable."""
        export_id = first_export(entry).get("id", "")
        name = str(entry.get("name", "")).strip()
        device_type = TAB_LABELS.get(entry.get("heliosType", ""),
                                     entry.get("heliosType", "").split(".")[-1])
        device_id = get_primary_device_id(entry)
        action_id = get_primary_action_id(entry)
        function = " · ".join(part for part in (str(entry.get("device", "")).strip(),
                                                str(entry.get("name", "")).strip()) if part)
        return [str(export_id), name, str(device_type), str(device_id),
                str(action_id), function]

    @staticmethod
    def _group_by(functions, key_func):
        """Bucket functions by key_func(function), skipping falsy keys."""
        buckets = {}
        for function in functions:
            key = key_func(function)
            if key:
                buckets.setdefault(key, []).append(function)
        return buckets

    @staticmethod
    def _export_key(function):
        """Collision key for 'shared Export ID(Arg)': the function's first export id as text (''
        when it has none, which never collides)."""
        return str(first_export(function).get("id", "")).strip()

    @staticmethod
    def _device_action_key(function):
        """Collision key: a function's (Device ID, Action ID), or None when either is blank."""
        device_id = str(get_primary_device_id(function)).strip()
        action_id = str(get_primary_action_id(function)).strip()
        return (device_id, action_id) if device_id and action_id else None

    @staticmethod
    def _name_key(function):
        """The (Device, Name) pair. Two functions are treated as a duplicate-name
        collision only when BOTH their device and their name match."""
        device = str(function.get("device", "")).strip()
        name = str(function.get("name", "")).strip()
        return (device, name) if name else None

    @staticmethod
    def _find_collisions(functions):
        """Return collision groups. A group is 2+ functions that share either the
        same Export ID(Arg), the same (Device ID, Action ID) pair, or the same
        Device + Name (both must match). Each group names which column indices are
        shared so they can be highlighted."""
        def shared_device_name(device_and_name):
            """The device and name joined for display (empty parts left out)."""
            return " · ".join(part for part in device_and_name if part)

        collision_kinds = (                # (key function, label text of a key, highlighted columns)
            (JsonControlsTab._export_key, lambda export_id: f"Shared Export ID(Arg): {export_id}", {0}),
            (JsonControlsTab._device_action_key,
             lambda key: f"Shared Device ID + Action ID: {key[0]} / {key[1]}", {3, 4}),
            (JsonControlsTab._name_key, lambda key: f"Shared Device + Name: {shared_device_name(key)}", {1}),
        )
        groups = []
        for key_function, label_of_key, highlighted_columns in collision_kinds:
            for shared_key, members in JsonControlsTab._group_by(functions, key_function).items():
                if len(members) > 1:
                    groups.append({
                        "label": f"⚠  {label_of_key(shared_key)}   ({len(members)} functions)",
                        "entries": members,
                        "highlight": highlighted_columns,
                    })
        return groups

    @staticmethod
    def _collision_cell_style(shared):
        """(bg, fg, font) for a collision cell, emphasised when it's a shared
        (colliding) column."""
        if shared:
            return WARN, DARK_BG, FONT_HEAD
        return DARK_BG, TEXT_PRI, FONT_MONO

    def _render_collision_headers(self, inner, headers):
        """Draw the Collisions list's column headings (ID, Name, Device Type, DeviceID, ActionID,
        Function) in its first grid row."""
        for column, header in enumerate(headers):
            tk.Label(inner, text=header, bg=PANEL_BG, fg=ACCENT, font=FONT_HEAD,
                     anchor="w", padx=8, pady=4).grid(row=0, column=column, sticky="ew")
        inner.columnconfigure(len(headers) - 1, weight=1)

    def _render_collision_entry(self, inner, grid_row, entry, highlight, function_index=None):
        """Draw one function of a collision group; the shared columns are highlighted.
        Double-clicking any cell of the row goes to that function (see _go_to_function)."""
        for column, value in enumerate(self._collision_cells(entry)):
            cell_background, cell_foreground, cell_font = self._collision_cell_style(column in highlight)
            cell_label = tk.Label(inner, text=value, bg=cell_background, fg=cell_foreground, font=cell_font,
                                  anchor="w", padx=8, pady=2, cursor="hand2" if function_index is not None else "")
            cell_label.grid(row=grid_row, column=column, sticky="ew")
            if function_index is not None:
                cell_label.bind("<Double-1>", lambda event, index=function_index: self._go_to_function(index))

    def _go_to_function(self, function_index):
        """Show a function in its tab (Devices ▸ its type) and select it - used by the
        Collisions rows."""
        functions = self._data.get("functions", [])
        if not 0 <= function_index < len(functions):
            return                                     # the profile changed since the list was drawn
        helios_type = functions[function_index].get("heliosType", "")
        if helios_type in TAB_LABELS:
            self._select_tab(helios_type)
            self._select_function(helios_type, function_index)

    def _render_collision_group(self, inner, grid_row, group, header_count, index_by_function=None):
        """Draw a collision group's heading and its functions; returns the next free grid row.
        index_by_function (id(function) -> its position in the profile) lets each row jump."""
        tk.Label(inner, text=group["label"], bg=MID_BG, fg=WARN, font=FONT_HEAD,
                 anchor="w", padx=8, pady=3).grid(
                     row=grid_row, column=0, columnspan=header_count, sticky="ew", pady=(8, 0))
        grid_row += 1
        for entry in group["entries"]:
            self._render_collision_entry(inner, grid_row, entry, group["highlight"],
                                         (index_by_function or {}).get(id(entry)))
            grid_row += 1
        return grid_row

    def _warning_summary(self, group_count, format_count, missing_count):
        """The count label of the Warnings tab, e.g. "1 collision group  ·  2 formatting errors"."""
        summary = []
        if group_count:
            summary.append(f"{group_count} collision group{'s' if group_count != 1 else ''}")
        if format_count:
            summary.append(f"{format_count} formatting error{'s' if format_count != 1 else ''}")
        if missing_count:
            summary.append(f"{missing_count} missing device/name")
        return "  \u00b7  ".join(summary) if summary else "0 warnings"

    def _refresh_collisions(self):
        """Rebuild the Collisions list from the current profile (only called while that tab is
        visible or being opened)."""
        inner = getattr(self, "_collision_inner", None)
        if inner is None:
            return
        format_count = self._refresh_format_errors() or 0
        missing_count = self._refresh_missing_list()
        for child in inner.winfo_children():
            child.destroy()
        headers = ["ID", "Name", "Device Type", "DeviceID", "ActionID", "Function"]
        groups = self._find_collisions(self._data["functions"])
        self._show_active_warnings(bool(groups), format_count, missing_count)
        if groups:
            self._render_collision_headers(inner, headers)
            # each function's position in the profile (one pass), so a double-click can go to it
            index_by_function = {id(function): function_index
                                 for function_index, function in enumerate(self._data["functions"])}
            grid_row = 1
            for group in groups:
                grid_row = self._render_collision_group(inner, grid_row, group, len(headers), index_by_function)
        self._collision_count_label.configure(text=self._warning_summary(len(groups), format_count, missing_count))

    def _build_full_view_tab(self, frame, document_tabs=False):
        """Build the Full View tab: a read-only text box showing the profile exactly as it
        would be saved, with a refresh button and, in JSON Controls, the profile tabs."""
        toolbar = tk.Frame(frame, bg=PANEL_BG, pady=6)
        toolbar.pack(fill="x", padx=8)
        tk.Label(toolbar, text="All devices in save-file format (read-only)",
                 bg=PANEL_BG, fg=TEXT_HEAD, font=FONT_HEAD).pack(side="left")
        tk.Button(toolbar, text="⟳  Refresh", bg=ACCENT, fg=DARK_BG, font=FONT_UI,
                  relief="flat", padx=12, pady=4, cursor="hand2",
                  command=self._refresh_full_view).pack(side="left", padx=(12, 0))

        # Sort-method toggle (also drives the order used when saving).
        tk.Label(toolbar, text="Sort:", bg=PANEL_BG, fg=TEXT_SEC,
                 font=FONT_UI).pack(side="left", padx=(18, 4))
        def on_toggle():
            """A sort-order option was picked in the Save dialog: remember it as the profile's sort
            method for this save."""
            self._set_sort_method(self._sort_method_var.get())

        short_labels = {"deviceaction": "Device ID + Action ID",
                        "devicename": "Device Name + Name (A→Z)"}
        for key in SORT_METHODS:
            tk.Radiobutton(toolbar, text=short_labels.get(key, key),
                           variable=self._sort_method_var, value=key, command=on_toggle,
                           bg=PANEL_BG, fg=TEXT_PRI, selectcolor=MID_BG,
                           activebackground=PANEL_BG, activeforeground=ACCENT,
                           font=FONT_UI).pack(side="left", padx=(0, 4))

        if document_tabs:
            self._build_document_tabs(frame)
        container = tk.Frame(frame, bg=PANEL_BG)
        container.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        vertical_sb = ttk.Scrollbar(container, orient="vertical")
        horizontal_sb = ttk.Scrollbar(container, orient="horizontal")
        text = tk.Text(container, wrap="none", bg=MID_BG, fg=TEXT_PRI,
                       insertbackground=TEXT_PRI, relief="flat", font=FONT_MONO,
                       yscrollcommand=vertical_sb.set, xscrollcommand=horizontal_sb.set,
                       highlightthickness=0, borderwidth=0)
        vertical_sb.configure(command=text.yview)
        horizontal_sb.configure(command=text.xview)
        vertical_sb.pack(side="right", fill="y")
        horizontal_sb.pack(side="bottom", fill="x")
        text.pack(side="left", fill="both", expand=True)

        self._full_view_texts.append(text)
        self._refresh_full_view()

    def _refresh_full_view(self):
        """Render the current profile in save-file JSON format into the Full
        View tabs' read-only text boxes."""
        texts = getattr(self, "_full_view_texts", ())
        if not texts:
            return
        try:
            content = json.dumps(self._build_save_payload(), indent=2)
        except Exception as error:                       # never let the view crash
            content = f"// Unable to render save view: {error}"
        for text in texts:
            if not text.winfo_exists():
                continue
            text.configure(state="normal")
            text.delete("1.0", "end")
            text.insert("1.0", content)
            text.configure(state="disabled")

    def _build_tab(self, frame, helios_type):
        """Build one Helios type's tab: its toolbar (add, edit, duplicate, delete, change
        type), shared profile tabs below the toolbar, a device count and a sortable table with
        double-click editing and a right-click menu."""
        toolbar = tk.Frame(frame, bg=PANEL_BG, pady=6)
        toolbar.pack(fill="x", padx=8)

        tk.Button(toolbar, text="＋  Add Entry", bg=ACCENT, fg=DARK_BG, font=FONT_HEAD,
                  relief="flat", padx=12, pady=4, cursor="hand2",
                  command=lambda chosen_type=helios_type: self._add_entry(chosen_type)).pack(side="left", padx=(0, 6))
        tk.Button(toolbar, text="✎  Edit", bg=MID_BG, fg=TEXT_PRI, font=FONT_UI,
              relief="flat", padx=12, pady=4, cursor="hand2",
              command=lambda chosen_type=helios_type: self._edit_entry(chosen_type)).pack(side="left", padx=(0, 6))
        tk.Button(toolbar, text="#  Change Device ID", bg=MID_BG, fg=TEXT_PRI, font=FONT_UI,
              relief="flat", padx=12, pady=4, cursor="hand2",
              command=lambda chosen_type=helios_type: self._change_device_id(chosen_type)).pack(side="left", padx=(0, 6))
        tk.Button(toolbar, text="⎘  Duplicate Last", image=self._last_saved_star_image, compound="right",
              bg=MID_BG, fg=TEXT_PRI, font=FONT_UI,
              relief="flat", padx=12, pady=4, cursor="hand2",
              activeforeground=TEXT_PRI, command=lambda chosen_type=helios_type: duplicate_last(self, chosen_type)).pack(side="left", padx=(0, 6))
        tk.Button(toolbar, text="⎘  Duplicate Selected", bg=MID_BG, fg=TEXT_PRI, font=FONT_UI,
              relief="flat", padx=12, pady=4, cursor="hand2",
              command=lambda chosen_type=helios_type: duplicate_selected(self, chosen_type)).pack(side="left", padx=(0, 6))
        tk.Button(toolbar, text="✕  Delete", bg=DANGER_BG, fg=DANGER_FG, font=FONT_UI,
                  relief="flat", padx=12, pady=4, cursor="hand2",
                  command=lambda chosen_type=helios_type: self._delete_entry(chosen_type)).pack(side="left", padx=(0, 6))
        tk.Button(toolbar, text="⇄  Change Type", bg=MID_BG, fg=ACCENT2, font=FONT_UI,
                  relief="flat", padx=12, pady=4, cursor="hand2",
                  command=lambda chosen_type=helios_type: self._change_type(chosen_type)).pack(side="left", padx=(0, 6))

        tk.Label(toolbar, text="Click a column header to sort by value", bg=PANEL_BG, fg=TEXT_SEC,
                 font=FONT_UI).pack(side="left", padx=(16, 4))

        # Count of how many functions of this type (updated on every refresh).
        count_label = tk.Label(toolbar, text="", bg=PANEL_BG, fg=ACCENT2, font=FONT_HEAD)
        count_label.pack(side="right", padx=(8, 8))
        self._tab_count_labels[helios_type] = count_label

        self._build_document_tabs(frame)
        # Treeview
        columns = get_columns(helios_type)
        column_ids = [column[0] for column in columns]
        display_column_ids = ["device"] + [column_id for column_id in column_ids if column_id != "device"]

        container = tk.Frame(frame, bg=PANEL_BG)
        container.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        vertical_sb = ttk.Scrollbar(container, orient="vertical")
        horizontal_sb = ttk.Scrollbar(container, orient="horizontal")

        tree = ttk.Treeview(container, columns=column_ids, displaycolumns=display_column_ids,
                            show="tree headings",
                            yscrollcommand=vertical_sb.set, xscrollcommand=horizontal_sb.set,
                            selectmode="extended")
        tree.heading("#0", text="")
        tree.column("#0", width=24, minwidth=24, stretch=False, anchor="center")
        vertical_sb.configure(command=tree.yview)
        horizontal_sb.configure(command=tree.xview)

        for column_id, column_label, column_width in columns:
            centered = column_id in CENTERED_COLUMNS
            heading_kwargs = {
                "text": column_label,
                "command": lambda sort_column=column_id, chosen_type=helios_type: self._sort_by_column(chosen_type, sort_column),
            }
            column_kwargs = {"width": column_width, "minwidth": 50, "stretch": True}
            if centered:
                heading_kwargs["anchor"] = "center"
                column_kwargs["anchor"] = "center"
            tree.heading(column_id, **heading_kwargs)
            tree.column(column_id, **column_kwargs)

        tree.tag_configure("even", background=ROW_EVEN)
        tree.tag_configure("odd",  background=ROW_ODD)
        tree.tag_configure("format_error", background=FORMAT_ERROR_ROW_BACKGROUND,
                           foreground=FORMAT_ERROR_ROW_FOREGROUND)     # wrong "format": see the Warnings tab

        tree.bind("<Double-1>", lambda event, chosen_type=helios_type: self._edit_entry(chosen_type))
        tree.bind("<FocusIn>", lambda event, chosen_type=helios_type: self._remember_tree_focus(chosen_type))
        tree.bind("<Button-3>",
              lambda event, chosen_type=helios_type, chosen_tree=tree: self._show_tree_context_menu(event, chosen_type, chosen_tree))

        vertical_sb.pack(side="right",  fill="y")
        horizontal_sb.pack(side="bottom", fill="x")
        tree.pack(side="left",  fill="both", expand=True)

        self._trees[helios_type] = tree

    def _remember_tree_focus(self, helios_type):
        """Remember which type's table was used last (for copy / paste)."""

    def _tree_for_focus(self):
        """Which device table the keyboard focus (or the last click) is in, as (type, table), for
        Copy / Paste; (None, None) when it is not in a device table."""
        focused = self.focus_get()
        for helios_type, tree in self._trees.items():
            if focused is tree:
                return helios_type, tree
        return None, None

    def _copy_selected_functions(self, _event=None, helios_type=None, tree=None):
        """Copy the selected functions of a table to the editor's clipboard."""
        if tree is None:
            helios_type, tree = self._tree_for_focus()
        if tree is None:
            return
        indices = self._selected_indices(tree)
        if not indices:
            return
        self._clipboard_functions = [
            copy.deepcopy(self._data["functions"][index]) for index in indices
        ]
        self._clipboard_type = helios_type

    def _cut_selected_functions(self, _event=None, helios_type=None, tree=None):
        """Copy the selected functions, then remove them with one undoable change."""
        if tree is None:
            helios_type, tree = self._tree_for_focus()
        if tree is None:
            return
        indices = self._selected_indices(tree)
        if not indices:
            return "break"
        self._clipboard_functions = [
            copy.deepcopy(self._data["functions"][index]) for index in indices
        ]
        self._clipboard_type = helios_type
        self._push_undo_state()
        for index in sorted(indices, reverse=True):
            self._data["functions"].pop(index)
        self._refresh_all()
        return "break"

    def _paste_functions(self, _event=None, target_type=None):
        """Paste the copied functions (as new functions, with an undo step); ignored while
        typing in a text box."""
        focused = self.focus_get()
        if target_type is None and isinstance(focused, (tk.Entry, tk.Text, ttk.Entry, ttk.Combobox)):
            return
        if not self._clipboard_functions:
            return
        helios_type = self._clipboard_type
        if helios_type not in self._trees:
            return
        pasted = self._renamed_copies_of_clipboard()
        for function in pasted:
            function[ADDED_FLAG] = True
        self._push_undo_state()
        self._data["functions"].extend(pasted)
        self._sort_functions()
        self._refresh_all()
        self._select_tab(helios_type)
        pasted_indices = [
            index for index, function in enumerate(self._data["functions"])
            if any(function is pasted_function for pasted_function in pasted)
        ]
        self._select_functions(helios_type, pasted_indices)

    def _renamed_copies_of_clipboard(self):
        """Copies of the clipboard functions; a name already used by the same device gets ': copy N'."""
        pasted = copy.deepcopy(self._clipboard_functions)
        existing_names = {
            (str(function.get("device", "")), str(function.get("name", "")))
            for function in self._data["functions"]
        }
        for function in pasted:
            base_name = str(function.get("name", ""))
            device = str(function.get("device", ""))
            candidate = base_name
            copy_number = 1
            while (device, candidate) in existing_names and base_name:
                candidate = f"{base_name}: copy {copy_number}"
                copy_number += 1
            if base_name:
                function["name"] = candidate
            existing_names.add((device, candidate))
        return pasted

    def _make_undo_snapshot(self):
        """A copy of everything an undo step must restore."""
        self._sync_header_to_data()
        return {
            "data": copy.deepcopy(self._data),
            "last_added_device": self._last_added_device,
            "last_added_device_id": self._last_added_device_id,
            "last_added_function": copy.deepcopy(self._last_added_function),
            "last_saved_function": copy.deepcopy(self._last_saved_function),
            "next_saved_session_index": self._next_saved_session_index,
            "next_created_session_index": self._next_created_session_index,
            "sort_method": self._sort_method,
        }

    def _push_undo_state(self):
        """Record the current profile and session state before a new change."""
        self._undo_stack.append(self._make_undo_snapshot())
        self._redo_stack.clear()

    def _restore_undo_snapshot(self, snapshot):
        """Put back the state saved by _make_undo_snapshot."""
        self._data = copy.deepcopy(snapshot["data"])
        self._last_added_device = snapshot["last_added_device"]
        self._last_added_device_id = snapshot["last_added_device_id"]
        self._last_added_function = copy.deepcopy(snapshot["last_added_function"])
        self._last_saved_function = copy.deepcopy(snapshot["last_saved_function"])
        self._next_saved_session_index = snapshot["next_saved_session_index"]
        self._next_created_session_index = snapshot["next_created_session_index"]
        self._sort_method = snapshot["sort_method"]
        sort_method_var = getattr(self, "_sort_method_var", None)
        if sort_method_var is not None and sort_method_var.get() != self._sort_method:
            sort_method_var.set(self._sort_method)
        self._sync_data_to_header()
        self._refresh_all()
        self._capture_active_document()
        self._render_document_tabs()

    def _undo(self, _event=None):
        """Undo the last profile change; ignored while typing in a text box."""
        focused = self.focus_get()
        if isinstance(focused, (tk.Entry, tk.Text, ttk.Entry, ttk.Combobox)):
            return
        if not self._undo_stack:
            return
        self._redo_stack.append(self._make_undo_snapshot())
        self._restore_undo_snapshot(self._undo_stack.pop())

    def _redo(self, _event=None):
        """Redo the most recently undone profile change; ignored while typing in a text box."""
        focused = self.focus_get()
        if isinstance(focused, (tk.Entry, tk.Text, ttk.Entry, ttk.Combobox)):
            return
        if not self._redo_stack:
            return
        self._undo_stack.append(self._make_undo_snapshot())
        self._restore_undo_snapshot(self._redo_stack.pop())

    @staticmethod
    def _tree_menu_style(text_widget):
        """The options that make a menu look like the Text Editor's context menu."""
        text_context_menu = text_widget.master.context_menu
        return {option: text_context_menu.cget(option)
                for option in ("bg", "fg", "activebackground", "activeforeground", "disabledforeground", "font",
                               "relief", "borderwidth", "activeborderwidth")}

    def _show_tree_context_menu(self, event, helios_type, tree):
        """Show the device actions in a menu styled like the Text Editor context menu."""
        item_id = tree.identify_row(event.y)
        if item_id and item_id not in tree.selection():
            tree.selection_set(item_id)
        tree.focus_set()
        selected = len(tree.selection())
        text_widget = self._text_editor._active_text()
        if text_widget is None:
            return "break"
        menu = tk.Menu(text_widget, tearoff=False, **self._tree_menu_style(text_widget))
        menu.add_command(label="Edit\u2026" if selected <= 1 else f"Edit {selected} rows\u2026",
                         state=menu_state(selected), command=lambda: self._edit_entry(helios_type))
        menu.add_separator()
        menu.add_command(label="Cut", accelerator="Ctrl+X", state=menu_state(selected),
                         command=lambda: self._cut_selected_functions(helios_type=helios_type, tree=tree))
        menu.add_command(label="Copy", accelerator="Ctrl+C", state=menu_state(selected),
                         command=lambda: self._copy_selected_functions(helios_type=helios_type, tree=tree))
        menu.add_command(label="Paste", accelerator="Ctrl+V", state=menu_state(self._clipboard_functions),
                         command=lambda: self._paste_functions(target_type=helios_type))
        menu.add_separator()
        menu.add_command(label="Undo", accelerator="Ctrl+Z", state=menu_state(self._undo_stack), command=self._undo)
        menu.add_command(label="Redo", accelerator="Ctrl+Y", state=menu_state(self._redo_stack), command=self._redo)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    # ---- data ops
    def _entries_for(self, helios_type):
        """(index, function) for every function of one type, in profile order."""
        return [(index, function) for index, function in enumerate(self._data["functions"])
                if function.get("heliosType") == helios_type]

    def _sort_functions(self):
        """Sort the in-memory functions by device id then action id (the same
        order used when saving), so the grids stay ordered as soon as anything
        is added. Re-sorting renumbers every function's index, so callers must
        rebuild all tabs (not just one) afterward."""
        self._data["functions"].sort(key=device_action_sort_key)

    def _ask_description_scope(self):
        """Set Descriptions: ask whether to set the open device sub tab only or the full profile.
        Returns "device", "full" or None (cancelled)."""
        dialog = tk.Toplevel(self)
        dialog.transient(self)
        dialog.title("Set Descriptions")
        dialog.configure(bg=DARK_BG)
        dialog.resizable(False, False)
        dialog.grab_set()
        tk.Label(dialog, text="Set the descriptions for:", bg=DARK_BG, fg=TEXT_HEAD,
                 font=FONT_HEAD).pack(anchor="w", padx=18, pady=(16, 10))
        result = {"scope": None}

        def choose(scope):
            """A scope button was clicked: remember it and close."""
            result["scope"] = scope
            dialog.destroy()

        buttons = tk.Frame(dialog, bg=DARK_BG)
        buttons.pack(fill="x", padx=18, pady=(0, 16))
        tk.Button(buttons, text="Device Only", bg=ACCENT, fg=DARK_BG, font=FONT_HEAD, relief="flat",
                  padx=16, pady=6, cursor="hand2", command=lambda: choose("device")).pack(side="left")
        tk.Button(buttons, text="Full Profile", bg=ACCENT2, fg=DARK_BG, font=FONT_HEAD, relief="flat",
                  padx=16, pady=6, cursor="hand2", command=lambda: choose("full")).pack(side="left", padx=(8, 0))
        tk.Button(buttons, text="Cancel", bg=MID_BG, fg=TEXT_SEC, font=FONT_UI, relief="flat",
                  padx=16, pady=6, cursor="hand2", command=dialog.destroy).pack(side="left", padx=(8, 0))
        dialog.update_idletasks()
        position_x, position_y = centered_position_on_parent(self, dialog.winfo_reqwidth(), dialog.winfo_reqheight())
        dialog.geometry(f"+{position_x}+{position_y}")
        self.wait_window(dialog)
        return result["scope"]

    def _open_device_sub_tab_type(self):
        """The Helios type of the open Devices sub tab, or None when the open sub tab is not a
        device type (e.g. Collisions)."""
        notebook = getattr(self, "_devices_notebook", None)
        if notebook is None:
            return None
        try:
            open_label = notebook.tab(notebook.select(), "text")
        except tk.TclError:
            return None
        return next((helios_type for helios_type, label in TAB_LABELS.items() if label == open_label), None)

    def _apply_descriptions(self):
        """Set Descriptions button: ask Device Only (the open device sub tab) or Full Profile
        (every device), then set the descriptions from DESCRIPTION_BY_TYPE for that scope."""
        scope = self._ask_description_scope()
        if scope is None:
            return
        only_type = None
        if scope == "device":
            only_type = self._open_device_sub_tab_type()
            if only_type is None:
                messagebox.showinfo("Set Descriptions",
                                    "Open a device sub tab (for example Push Button) first, or choose Full Profile.",
                                    parent=self)
                return
        self._set_descriptions(only_type)

    def _set_descriptions(self, only_type=None):
        """Set every function's description from DESCRIPTION_BY_TYPE, keyed by its helios type
        (only the functions of only_type when it is given). ScaledNetworkValue (mapped to
        None) is left untouched, so it stays blank as before."""
        self._sync_header_to_data()
        self._push_undo_state()
        changed = 0
        for function in self._data["functions"]:
            if only_type is not None and function.get("heliosType", "") != only_type:
                continue
            desc = DESCRIPTION_BY_TYPE.get(function.get("heliosType", ""))
            if desc is None:                 # ScaledNetworkValue / unknown: leave as-is
                continue
            if function.get("description", "") != desc:
                function["description"] = desc
                changed += 1
        self._refresh_all()
        where = f"the {TAB_LABELS[only_type]} tab" if only_type is not None else "the full profile"
        messagebox.showinfo(
            "Set Descriptions",
            f"Updated {changed} description"
            f"{'s' if changed != 1 else ''} in {where}.",
            parent=self)

    def profile_device_names(self):
        """Every device name used in the profile, alphabetically, without repeats."""
        names = {str(function.get("device", "")).strip() for function in self._data.get("functions", [])}
        return sorted((name for name in names if name), key=str.lower)

    def _change_device_id(self, helios_type):
        """Change Device ID button: list the devices selected in this tab (all of the tab's devices
        when none is selected) in a Selection window, and open the Change Device ID dialog."""
        existing_window = getattr(self, "_change_device_dialog", None)
        if existing_window is not None and existing_window.winfo_exists():
            existing_window.close()
        tree = self._trees[helios_type]
        indices = self._selected_indices(tree)
        if not indices:
            indices = [int(tree.item(item_id, "tags")[0]) for item_id in tree.get_children()
                       if tree.item(item_id, "tags")]
        functions = [self._data["functions"][index] for index in indices]
        if not functions:
            messagebox.showinfo("Change Device ID", "There are no devices in this tab.", parent=self)
            return
        entries = []
        for position, function in enumerate(functions):
            entries.append((str(position), {
                "Arg#": str(first_export(function).get("id", "")), "Name": function.get("name", ""),
                "Device": function.get("device", ""), "Device ID": str(get_primary_device_id(function)),
                "Type": TAB_LABELS.get(function.get("heliosType", ""), ""),
                "Action ID": str(get_primary_action_id(function)), "_function": function}))
        selection_window = SelectionWindow(self, entries, CHANGE_DEVICE_COLUMNS, CHANGE_DEVICE_COLUMN_WIDTHS)
        dialog = ChangeDeviceIdDialog(self, selection_window, self.profile_device_names())
        self._change_device_dialog = dialog
        center_over(self, dialog)
        place_beside(dialog, selection_window, "right")

    def apply_device_change(self, functions, new_name, new_id):
        """Give each of `functions` the device name new_name and (when not blank) the device ID
        new_id, as one undo step; entries that are no longer in the profile are skipped.
        Returns how many were changed."""
        live = [function for function in functions
                if any(function is current for current in self._data["functions"])]
        if not live:
            return 0
        self._push_undo_state()
        for function in live:
            function["device"] = new_name
            if new_id:
                set_primary_device_id(function, new_id)
        self._sort_functions()
        self._refresh_all()
        self._update_max_id()
        return len(live)

    def _mark_saved(self, function):
        """`function` was just added or edited: it gets the star of its device category (the star
        stays on it until another function of that category is added or edited)."""
        function["_saved_session_index"] = self._next_saved_session_index
        self._next_saved_session_index += 1
        self._last_saved_function = function

    def _add_entry(self, helios_type):
        """Add Entry: open the Add dialog (pre-filled with the last device used) and add the
        result with an undo step."""
        self._sync_header_to_data()
        # Pre-fill the device name + id with whatever was on the last entry added
        # this session, so a run of additions to the same device doesn't require
        # retyping it each time.
        seed = None
        if self._last_added_device or self._last_added_device_id:
            seed = make_blank_entry(helios_type)
            seed["device"] = self._last_added_device
            set_primary_device_id(seed, self._last_added_device_id)
        dialog = EntryDialog(self, f"Add — {TAB_LABELS[helios_type]}", helios_type,
                             existing=seed, functions=self._data["functions"])
        self.wait_window(dialog)
        if dialog.result:
            self._push_undo_state()
            self._data["functions"].append(dialog.result)
            dialog.result[ADDED_FLAG] = True
            self._mark_saved(dialog.result)
            # Remember this entry for future Add / Duplicate actions.
            self._last_added_device = dialog.result.get("device", "")
            self._last_added_device_id = get_primary_device_id(dialog.result)
            self._last_added_function = dialog.result
            # Re-sort by device id then action id on every add. This reorders the
            # whole list, so refresh all tabs to rebuild their row indices.
            self._sort_functions()
            self._refresh_all()

    def _edit_entry(self, helios_type):
        """Edit the selected row(s) of a device tab (double-click / right-click > Edit…): one row opens
        the Edit dialog, several rows open the dialog for the fields they have in common."""
        indices = self._selected_indices(self._trees[helios_type])
        if not indices:
            messagebox.showinfo("No Selection", "Select a row to edit.", parent=self)
            return
        self._edit_functions(indices)

    def _edit_functions(self, indices):
        """Edit the functions at these positions of the profile (one: full dialog; several: common fields)."""
        indices = sorted(set(indices))
        if len(indices) == 1:
            self._edit_function_at(indices[0])
            return
        entries = [self._data["functions"][index] for index in indices]
        dialog = BulkEditDialog(self, len(entries), bulk_common_fields(entries))
        self.wait_window(dialog)
        if not dialog.result:
            return
        kinds = {field_id: kind for field_id, _label, kind, _common in bulk_common_fields(entries)}
        labels = {field_id: label for field_id, label, _kind, _common in bulk_common_fields(entries)}
        self._push_undo_state()
        for entry in entries:
            for field_id, text in dialog.result.items():
                bulk_apply(entry, field_id, bulk_convert(text, kinds[field_id], labels[field_id]))
            self._mark_saved(entry)
        self._refresh_all()

    def _edit_function_at(self, function_index):
        """Edit one function in the Edit dialog and store the changes with an undo step."""
        entry = self._data["functions"][function_index]
        helios_type = entry.get("heliosType", "")
        dialog = EntryDialog(self, f"Edit \u2014 {TAB_LABELS.get(helios_type, helios_type)}", helios_type, existing=entry,
                             functions=self._data["functions"], edit_index=function_index)
        self.wait_window(dialog)
        if dialog.result:
            self._push_undo_state()
            if entry.get(ADDED_FLAG):            # still added since the last save after an edit
                dialog.result[ADDED_FLAG] = True
            self._mark_saved(dialog.result)
            self._data["functions"][function_index] = dialog.result
            self._refresh_all()

    @staticmethod
    def _selected_indices(tree):
        """Function indices behind the currently selected rows of `tree`
        (each row stores its index as its first tag)."""
        indices = []
        for item_id in tree.selection():
            tags = tree.item(item_id, "tags")
            index = int(tags[0]) if tags else -1
            if index >= 0:
                indices.append(index)
        return indices

    def _delete_prompt(self, indices):
        """The confirmation question for Delete: names the function when one is selected, or gives
        the count when several are."""
        if len(indices) == 1:
            entry = self._data["functions"][indices[0]]
            return (f"Delete '{entry.get('name','')}' ({entry.get('device','')})?"
                    "\nThis cannot be undone.")
        return f"Delete {len(indices)} selected function(s)?\nThis cannot be undone."

    def _delete_entry(self, helios_type):
        """Delete the selected functions after confirmation (with an undo step)."""
        indices = self._selected_indices(self._trees[helios_type])
        if not indices:
            messagebox.showinfo("No Selection", "Select one or more rows to delete.",
                                parent=self)
            return
        if messagebox.askyesno("Confirm Delete", self._delete_prompt(indices), parent=self):
            self._push_undo_state()
            # Pop from the highest index down so earlier indices stay valid.
            for index in sorted(indices, reverse=True):
                self._data["functions"].pop(index)
            # Removal renumbers every function, so rebuild all tabs.
            self._refresh_all()

    def _ask_new_type(self, indices):
        """Prompt for the destination type for the selected rows; returns the
        chosen helios type, or None if the dialog was cancelled."""
        first_entry = self._data["functions"][indices[0]]
        dialog = ChangeTypeDialog(self, first_entry, count=len(indices))
        self.wait_window(dialog)
        return dialog.result

    @staticmethod
    def _carried_device_kept(carried_device, new_entry):
        """Change Type: True when the converted function still has the device id it had before, so
        the message can say the id was carried over."""
        return (carried_device not in ("", None)
                and get_primary_device_id(new_entry) not in ("", None))

    @staticmethod
    def _carried_action_kept(carried_action, new_entry):
        """Change Type: True when the converted function still has the action id it had before, so
        the message can say the id was carried over."""
        return (carried_action not in ("", None)
                and get_primary_action_id(new_entry) not in ("", None))

    def _convert_indices_to_type(self, indices, new_type):
        """Convert each function at `indices` to `new_type` in place, skipping
        ones already of that type. Returns (converted, kept_device, kept_action)."""
        converted = 0
        kept_device = False
        kept_action = False
        for index in indices:
            entry = self._data["functions"][index]
            if entry.get("heliosType", "") == new_type:
                continue
            carried_device = get_primary_device_id(entry)
            carried_action = get_primary_action_id(entry)
            new_entry = convert_entry_type(entry, new_type)
            self._mark_saved(new_entry)          # new in its category: it takes that category's star
            self._data["functions"][index] = new_entry
            converted += 1
            if self._carried_device_kept(carried_device, new_entry):
                kept_device = True
            if self._carried_action_kept(carried_action, new_entry):
                kept_action = True
        return converted, kept_device, kept_action

    @staticmethod
    def _carried_ids_note(kept_device, kept_action):
        """Change Type: the sentence telling which ids (device id, action id, both or none) the
        converted functions kept, for the confirmation message."""
        if kept_device and kept_action:
            return ", plus the device and action IDs.\n\n"
        if kept_device:
            return ", plus the device ID.\n\n"
        if kept_action:
            return ", plus the action ID.\n\n"
        return ".\n\n"

    def _show_type_changed(self, converted, new_type, indices, kept_device, kept_action):
        """Tell the user what Change Type did (how many functions, and which ids were kept)."""
        if converted == 1:
            head = (f"'{self._data['functions'][indices[0]].get('name','')}' "
                    f"is now a {TAB_LABELS[new_type]}.")
        else:
            head = f"Changed {converted} function(s) to {TAB_LABELS[new_type]}."
        note = self._carried_ids_note(kept_device, kept_action)
        messagebox.showinfo(
            "Type Changed",
            head + "\n\nKept: device, name and Export ID(Arg)" + note
            + "Description was reset to the new type's default. Other fields were reset to defaults — use Edit to fill them in.",
            parent=self)

    def _change_type(self, helios_type):
        """Change the helios type of every selected function. Preserves common
        fields + export id, resets type-specific fields, then moves the rows to
        the destination type's tab and selects them there."""
        indices = self._selected_indices(self._trees[helios_type])
        if not indices:
            messagebox.showinfo("No Selection",
                                "Select one or more rows to change their type.",
                                parent=self)
            return

        new_type = self._ask_new_type(indices)
        if not new_type:
            return

        self._push_undo_state()
        converted, kept_device, kept_action = self._convert_indices_to_type(indices, new_type)
        if converted == 0:
            messagebox.showinfo("No Change",
                                "The selected function(s) are already that type.",
                                parent=self)
            return

        # The rows leave the old tab and appear in the new type's tab.
        self._refresh_tab(helios_type)
        self._refresh_tab(new_type)
        # Surface the converted entries where the user can see them.
        self._select_tab(new_type)
        self._select_functions(new_type, indices)
        self._show_type_changed(converted, new_type, indices, kept_device, kept_action)

    def _select_tab(self, helios_type):
        """Bring the tab for helios type `helios_type` to the front (Devices ▸ that type)."""
        self._select_tab_by_label(TAB_LABELS[helios_type])

    def _select_function(self, helios_type, function_index):
        """Select (and scroll to) the row whose function index is `function_index`
        in the tree for helios type `helios_type`."""
        tree = self._trees.get(helios_type)
        if tree is None:
            return
        for item_id in tree.get_children():
            tags = tree.item(item_id, "tags")
            if tags and tags[0] == str(function_index):
                tree.selection_set(item_id)
                tree.focus(item_id)
                tree.see(item_id)
                return

    def _select_functions(self, helios_type, function_indices):
        """Select (and scroll to) every row whose function index is in
        `function_indices`, in the tree for helios type `helios_type`."""
        tree = self._trees.get(helios_type)
        if tree is None:
            return
        wanted = {str(index) for index in function_indices}
        to_select = []
        for item_id in tree.get_children():
            tags = tree.item(item_id, "tags")
            if tags and tags[0] in wanted:
                to_select.append(item_id)
        if to_select:
            tree.selection_set(to_select)
            tree.focus(to_select[0])
            tree.see(to_select[0])

    def _sort_by_column(self, helios_type, column):
        """Column header clicked: sort that type's table by the column (again to reverse)."""
        previous = self._sort_column_by_type.get(helios_type, (None, False))
        reverse = (not previous[1]) if previous[0] == column else False
        self._sort_column_by_type[helios_type] = (column, reverse)
        self._refresh_tab(helios_type)

    # ---- refresh
    @staticmethod
    def _tab_sort_key(function, sort_column):
        """Sort key for a flattened entry within a type tab. ID columns sort
        numerically (blank / non-numeric last); other columns sort
        case-insensitively; with no sort column, sort by device then name."""
        flat = flatten_entry(function)
        if not sort_column:
            return (
                0,
                0,
                f"{str(flat.get('device', '')).lower()}\x00{str(flat.get('name', '')).lower()}",
            )
        raw_text = flat.get(sort_column, "")
        if sort_column not in ID_COLUMNS:
            return (0, 0, str(raw_text).lower())
        text = str(raw_text).strip()
        if text.lstrip("+-").isdigit():
            return (0, int(text), "")
        return (1, 0, text.lower())

    def _update_tab_count(self, helios_type, count):
        """Show in a type's tab toolbar how many functions of that type the profile holds (e.g. "12
        Switches"), called whenever the tab is refreshed."""
        count_label = self._tab_count_labels.get(helios_type)
        if count_label is None:
            return
        plural = "" if count == 1 else "s"
        count_label.configure(text=f"{count} {TAB_LABELS[helios_type]}{plural}")

    def _row_values(self, function, latest_entry, column_ids):
        """Build the display tuple for one grid row. Device/Name are prettified
        for display only; the stored values are left untouched, and the most
        recently saved function gets a ★ marker."""
        flat = flatten_entry(function)
        display = dict(flat)
        device_label = prettify_label(flat.get("device", ""))
        if function is latest_entry:
            device_label = f"  {device_label}"
        display["device"] = device_label
        display["name"] = prettify_label(flat.get("name", ""))
        return tuple(display.get(column_id, "") for column_id in column_ids)

    def _refresh_tab(self, helios_type, entries=None, latest_entry=None):
        """Rebuild one device tab's rows.  `entries` / `latest_entry` are passed in by
        _refresh_all (worked out for every type in a single pass); when called on its own
        (e.g. after a header click) the tab finds its own entries."""
        tree = self._trees[helios_type]
        if entries is None:
            entries = self._entries_for(helios_type)
            latest_entry = find_last_saved_function(self, helios_type)
        self._update_tab_count(helios_type, len(entries))

        sort_column, reverse = self._sort_column_by_type.get(helios_type, (None, False))
        entries_sorted = sorted(
            entries, key=lambda index_and_function: self._tab_sort_key(index_and_function[1], sort_column),
            reverse=reverse)

        tree.delete(*tree.get_children())
        column_ids = [column[0] for column in get_columns(helios_type)]
        for row_number, (function_index, function) in enumerate(entries_sorted):
            values = self._row_values(function, latest_entry, column_ids)
            shade = "format_error" if (function_format_errors(function) or function_missing_fields(function)) else ("even" if row_number % 2 == 0 else "odd")
            tree.insert("", "end", values=values,
                        image=self._last_saved_star_image if function is latest_entry else "",
                        tags=(str(function_index), shade))

    def table_added_match_keys(self):
        """For the Table tab's Added column: every id combination held by a device of the
        profile (build_added_match_keys), built once and reused until the profile changes."""
        if self._added_match_keys is None:
            self._added_match_keys = build_added_match_keys(self._data.get("functions", []))
        return self._added_match_keys

    def add_built_device(self, new_function, review_first):
        """Add a device made by Build Device.  review_first opens the normal Add dialog
        pre-filled with it (all the usual checks); otherwise it is added as it is.
        Returns True when a device was added."""
        helios_type = new_function.get("heliosType", "")
        added_function = new_function
        if review_first:
            dialog = EntryDialog(self, f"Add — {TAB_LABELS[helios_type]}", helios_type,
                                 existing=new_function, functions=self._data["functions"])
            self.wait_window(dialog)
            added_function = dialog.result
        if not added_function:
            return False
        # same bookkeeping as _add_entry (including an Undo step)
        self._push_undo_state()
        self._data["functions"].append(added_function)
        added_function[ADDED_FLAG] = True
        self._mark_saved(added_function)
        self._last_added_device = added_function.get("device", "")
        self._last_added_device_id = get_primary_device_id(added_function)
        self._last_added_function = added_function
        self._sort_functions()
        self._refresh_all()                    # also turns the table row green
        return True

    def _entries_and_latest_by_type(self):
        """One pass over the profile: every function grouped by its type (with its index),
        and each type's most recently saved function (the one shown with a star).
        Replaces one full scan per type for the entries plus one per type for the star.
        The star rule matches find_last_saved_function: highest _saved_session_index,
        else the editor's last saved function when it has that type."""
        entries_by_type = {helios_type: [] for helios_type in HELIOS_TYPES}
        latest_by_type, latest_session_index = {}, {}
        for function_index, function in enumerate(self._data.get("functions", [])):
            helios_type = function.get("heliosType")
            type_entries = entries_by_type.get(helios_type)
            if type_entries is None:
                continue
            type_entries.append((function_index, function))
            saved_session_index = function.get("_saved_session_index", -1)
            if saved_session_index > latest_session_index.get(helios_type, -1):
                latest_session_index[helios_type] = saved_session_index
                latest_by_type[helios_type] = function
        last_saved_function = getattr(self, "_last_saved_function", None)
        if last_saved_function is not None:
            last_saved_type = last_saved_function.get("heliosType")
            if last_saved_type in entries_by_type and last_saved_type not in latest_by_type:
                latest_by_type[last_saved_type] = matching_function(
                    [function for _index, function in entries_by_type[last_saved_type]],
                    last_saved_function) or last_saved_function
        return entries_by_type, latest_by_type

    def _visible_tab_label(self):
        """The label of the innermost tab currently shown: a sub tab (e.g. 'Collisions',
        'Reference') when the main tab holds sub tabs, else the main tab ('' when none)."""
        try:
            main_label = self._main_notebook.tab(self._main_notebook.select(), "text")
        except Exception:
            return ""
        for holder_label, sub_notebook in self._sub_notebooks():
            if main_label == holder_label and sub_notebook is not None:
                try:
                    return sub_notebook.tab(sub_notebook.select(), "text")
                except Exception:
                    return main_label
        return main_label

    def _update_total_count(self):
        """Header readout of how many functions exist across all types."""
        label = getattr(self, "_total_count_label", None)
        if label is not None:
            label.configure(text=str(len(self._data.get("functions", []))))

    def _show_device_viewer(self):
        """JSON ▸ View Devices: open the device viewer (or bring the open one to the front,
        refreshed from the active profile)."""
        viewer = getattr(self, "_device_viewer_window", None)
        if viewer is not None and viewer.winfo_exists():
            viewer.reload_device_names()
            viewer.lift()
            return
        self._device_viewer_window = DeviceViewerWindow(self)

    def _offer_recently_added_devices(self, saved_payload=None):
        """After a successful save: when devices were added since the last save, ask whether to
        list them (popup table), then start counting again from this save."""
        added = [function for function in self._data.get("functions", []) if function.get(ADDED_FLAG)]
        if added and messagebox.askyesno(
                "Recently Added Devices",
                f"{len(added)} device{'' if len(added) == 1 else 's'} added since the last save.\n\n"
                "Would you like a list of them?", parent=self):
            self._show_recently_added_devices(added)
        for function in self._data.get("functions", []):
            function.pop(ADDED_FLAG, None)

    @staticmethod
    def recently_added_rows(added_functions):
        """(Device Name, Name, Device Type) for each added device, sorted by device type and
        then name (then device name), the labels as the saved file shows them."""
        rows = [(prettify_label(function.get("device", "")),
                 prettify_label(function.get("name", "")),
                 TAB_LABELS.get(function.get("heliosType", ""), function.get("heliosType", "")))
                for function in added_functions]
        return sorted(rows, key=lambda row: (row[2].lower(), row[1].lower(), row[0].lower()))

    def _show_recently_added_devices(self, added_functions):
        """Popup with a table of the devices added since the last save."""
        rows = self.recently_added_rows(added_functions)
        window = tk.Toplevel(self)
        window.transient(self)
        window.title(f"Recently Added Devices  ({len(rows)})")
        window.configure(bg=PANEL_BG)
        width, height = 640, 380
        position_x, position_y = centered_position_on_parent(self, width, height)
        window.geometry(f"{width}x{height}+{position_x}+{position_y}")
        container = tk.Frame(window, bg=PANEL_BG)
        container.pack(fill="both", expand=True, padx=8, pady=8)
        scrollbar = ttk.Scrollbar(container, orient="vertical")
        table = ttk.Treeview(container, columns=("device", "name", "type"), show="headings",
                             selectmode="browse", yscrollcommand=scrollbar.set)
        scrollbar.configure(command=table.yview)
        for column_id, heading, column_width in (("device", "Device Name", 190),
                                                 ("name", "Name", 270), ("type", "Device Type", 140)):
            table.heading(column_id, text=heading, anchor="w")
            table.column(column_id, width=column_width, minwidth=60, stretch=True, anchor="w")
        table.tag_configure("even", background=ROW_EVEN)
        table.tag_configure("odd", background=ROW_ODD)
        scrollbar.pack(side="right", fill="y")
        table.pack(side="left", fill="both", expand=True)
        for row_number, row in enumerate(rows):
            table.insert("", "end", values=row, tags=("even" if row_number % 2 == 0 else "odd",))
        tk.Button(window, text="Close", bg=ACCENT, fg=DARK_BG, font=FONT_HEAD, relief="flat",
                  padx=16, pady=4, cursor="hand2", command=window.destroy).pack(side="bottom", pady=(0, 8))
