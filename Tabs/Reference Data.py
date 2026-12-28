"""Reference Data tab of the Helios Interface Editor."""

import itertools
import json
import math
import os
import re
import sys
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from Common import (
    ACCENT, ACCENT2, BORDER, DARK_BG, DCS_AIRCRAFT_UNDER_INSTALL, DCS_LEADER,
    DCS_PREFERRED_INSTALL_NAME, DCS_PUBLISHER_FOLDER, FONT_HEAD, FONT_MONO, FONT_TITLE, FONT_UI,
    HELIOS_TYPES, JSON_FILE_TYPES, MID_BG, PANEL_BG, ROW_EVEN, ROW_ODD, TABLES_TAB_LABEL, TAB_LABELS,
    TEXT_HEAD, TEXT_PRI, TEXT_SEC, centered_position_on_parent, chosen_folder_name, device_name_lookup,
    device_names_as_shown, dialog_start_folder, documents_folder, ensure_folder, first_export,
    make_blank_entry, menu_state, place_beside, prettify_label, register_theme_consumer,
    set_primary_action_id, set_primary_device_id, to_int,
)

register_theme_consumer(globals())


REFERENCE_TABLE_FOLDER_UNDER_DOCUMENTS = ("Helios", "Interface Editor", "Reference Tables")


def default_reference_table_folder():
    r"""Where saving and loading reference tables (Reference and Old References) start:
    Documents\Helios\Interface Editor\Reference Tables, created when missing (None when it
    cannot be created)."""
    return ensure_folder(os.path.join(documents_folder(), *REFERENCE_TABLE_FOLDER_UNDER_DOCUMENTS))


def default_aircraft_folder():
    r"""Where Generate's folder picker starts: <DCS_PUBLISHER_FOLDER>\<DCS folder>\Mods\aircraft.
    The DCS folder named DCS_PREFERRED_INSTALL_NAME is used when present, otherwise any folder
    of DCS_PUBLISHER_FOLDER that has Mods\aircraft (alphabetically).  None when DCS is not
    found - the install folder is never created.  One listing of the publisher folder."""
    preferred = os.path.join(DCS_PUBLISHER_FOLDER, DCS_PREFERRED_INSTALL_NAME, *DCS_AIRCRAFT_UNDER_INSTALL)
    if os.path.isdir(preferred):
        return preferred
    try:
        install_names = sorted(os.listdir(DCS_PUBLISHER_FOLDER), key=str.lower)
    except OSError:
        return None
    for install_name in install_names:
        aircraft_folder = os.path.join(DCS_PUBLISHER_FOLDER, install_name, *DCS_AIRCRAFT_UNDER_INSTALL)
        if os.path.isdir(aircraft_folder):
            return aircraft_folder
    return None


# ---- Command Table engine (the DCS Cockpit Command Table Editor, embedded)
#
# A Tkinter program that shows and edits a table with the columns
#
#     Type | Arg # | Arg Name | Note | Device | Device # | Command | Command #
#
# and can GENERATE that table from the Lua files of a DCS World aircraft
# (for example  C:\\Program Files\\Eagle Dynamics\\DCS World\\Mods\\aircraft\\<aircraft>).
#
# Where it appears in this program
#   The "Table" tab (the last tab) shows the table; the "Table" menu holds
#   Generate... (Ctrl+G), Load..., Save and Save As....  In the tab: double-click a cell
#   to edit, Insert / Delete keys add / remove rows, right-click for Insert / Delete /
#   Function Mapping..., click a column header to sort (sorting by Device # also sorts
#   each device's rows by Command #).
#
# How Generate works (the pipeline, in the order it runs)
#   1. find_aircraft_files()          walk the chosen folder once: every .lua file, every
#                                     clickabledata.lua, every file under an "Input" folder.
#   2. LuaExecutionContext.run_lua_file(clickabledata.lua)
#                                     tokenize + parse each file ONCE into a syntax tree, then
#                                     run it.  dofile() pulls in devices.lua, command_defs.lua,
#                                     draw_args.lua ... exactly like DCS does.  Running the Lua
#                                     (instead of pattern matching) is what gives the numbers:
#                                     counters, reset_counter(), local helper functions,
#                                     loops, metatables, string building, etc.
#   3. TableRowBuilder.build_element_rows()      one or more rows per elements[...] entry
#   4. TableRowBuilder.build_input_binding_rows() rows for key bindings in the Input folder
#                                     (keyboard folder first, then the other Input folders)
#   5. TableRowBuilder.build_definition_file_rows() every arg # / command # defined in an
#                                     arg file (draw_args.lua) or command file (command_defs.lua)
#      TableRowBuilder.build_arg_mention_rows()   args given to variables in the aircraft's
#                                     other .lua files (NAME = f{arg = 404}, NAME.arg = 404 ...)
#   6. fill_devices_of_command_only_rows()  a row with just a command gets the device that
#                                     uses that command, when exactly one device does;
#                                     commands with no device found are still shown
#      remove_duplicate_device_commands()   one row per (Device #, Command #)
#   7. apply_row_corrections()        optional hand corrections from a table_corrections.json
#                                     placed in the aircraft folder (see TABLE_CORRECTIONS_FILE_NAME)
#   8. order_generated_rows()         rows with an Arg # (by Arg #), then the rest by
#                                     Device # / Command #
#   9. find_viewport_calls()          every try_find_assigned_viewport("...") call in the
#                                     folder's .lua files, for the Viewport tab
#      find_flyable_vehicle_names()   the first parameter of every make_flyable(...) call in
#                                     entry.lua, for the Vehicles field of the interface header
#  10. build_source_rows()            where each row's arg, device and command were found,
#                                     for the Source tab (same order as the Reference table)
#      (also: every device name discovered, kept alphabetically for Build Device's Device box)
#
# WHERE TO EDIT TO TEACH THE PROGRAM NEW WAYS OF FINDING THE COMMAND # VALUE
# The Command # of a row is simply the VALUE the Lua code gives the command expression
# (e.g. device_commands.Button_1) after the aircraft's files have been run.  So almost
# everything comes down to "can the interpreter run this Lua?".  In order of how often
# you will need them:
#
#   A. A command file uses a Lua library function the interpreter does not know yet
#      (for example string.gsub, bit.band, math.pow ...)
#        -> add it to LUA_STANDARD_LIBRARY (section "Lua standard library").  Each entry is
#           a small Python function  f(context, argument_values) -> result  .  Return
#           UNKNOWN when it cannot be worked out.  Nothing else has to change.
#
#   B. Commands are grouped in a new way (per device, per panel, nested tables ...)
#        -> TableRowBuilder.device_for_definition_path()  decides which device a command
#           defined at a variable path such as  per_device_commands.RADIO.X  belongs to.
#
#   C. An aircraft stores its command tables under unusual names, so command_defs.lua is
#      not recognised as a command file
#        -> COMMAND_FILE_NAME_WORDS / ARG_FILE_NAME_WORDS (file names that always count), or
#           TableRowBuilder.find_definition_files() (files whose variables the elements use).
#
#   D. The element functions (default_button, multiposition_switch ...) are defined in a
#      file that is not in the chosen folder, so their parameters are guessed
#        -> TableRowBuilder.guess_parameter_roles()  (order: hint, device, command(s), arg(s)).
#           ELEMENT_FIELD_ROLES lists which table fields mean hint/device/command/arg when
#           the function definition IS available (analyze_parameter_roles()).
#
#   E. Key bindings in the Input folder use other field names for commands
#        -> INPUT_BINDING_COMMAND_FIELDS.
#
#   F. A value in the finished table deliberately differs from what the Lua gives
#      (renamed device text, re-numbered command, rows removed / added by hand)
#        -> put the edits in a table_corrections.json in that aircraft's folder (format
#           next to TABLE_CORRECTIONS_FILE_NAME).  Nothing aircraft-specific is written
#           into the program itself.
#
#   G. Very large command files hit a safety limit
#        -> MAX_LOOP_ITERATIONS, MAX_CALL_DEPTH, MAX_EXECUTED_STATEMENTS.
#
# Computational cost (n = number of Lua tokens, r = rows)
#   * every file is tokenized, block-matched and parsed exactly once:   O(n)
#   * running the Lua costs what the Lua itself costs (loops really loop)
#   * repeated metatable __index lookups (some aircraft look every command up this way) are
#     cached until a table or variable changes
#   * elements[...] scan, Input scan: one pass over the tokens:          O(n)
#   * finding arg / command definition files: prefix index               O(definitions)
#   * duplicates: hash set O(r);  overrides: hash lookups O(r);  ordering O(r log r)

# Table layout and general settings
TABLE_COLUMNS = ["Type", "Arg #", "Arg Name", "Note", "Device", "Device #", "Command", "Command #"]


TREEVIEW_COLUMN_WIDTHS = [170, 60, 220, 180, 140, 70, 230, 85]


# Which table column each generated value is written to.  Change the right-hand side to
# rearrange the table (the left-hand side names are used throughout the generator).
GENERATED_VALUE_COLUMN = {
    "element_name": "Note",            # text between elements[ ]
    "arg_name": "Arg Name",            # arg variable name (cockpit_args.RADIO_Power_Switch -> RADIO_Power_Switch)
    "arg_number": "Arg #",             # arg evaluated to a number
    "element_type": "Type",            # function called (default_button) or class value
    "device_name": "Device",           # device name exactly as in the Lua (underscores kept)
    "device_number": "Device #",       # device id from devices.lua
    "command_name": "Command",         # command variable name (device_commands.X -> X)
    "command_number": "Command #",     # command evaluated to a number
}


# True: rows with an Arg # first (sorted by Arg #), then the rest by Device # / Command #.
# False: rows stay in the order they were found in the Lua files.
SORT_GENERATED_ROWS = True


# Clicking this column header also sorts ties by the second column.
SECONDARY_SORT_COLUMN = {"Device #": "Command #"}


# Internal marker on every generated row: the files its arg, device and command were found
# in, as (arg file, device file, command file) - None where it has none.  It becomes the
# row's Source tab entry and is removed before the rows are shown.
SOURCE_FILES_MARKER = "\0source_files"


# The Source tab (Tables ▸ Source): one row per Reference row, in the same order.
SOURCE_COLUMNS = ["Folder Path", "File Name", "Arg #", "Arg Name", "Device", "Command", "Command #"]


SOURCE_LIST_SEPARATOR = "; "          # between files / folders when a row came from several


SOURCE_FILE_PATHS_KEY = "\0file_paths"  # internal: a Source row's full file paths (not shown)


# The Source tab's file view (one file chosen in its drop-down).
SOURCE_FILE_COLUMNS = ["Folder Path", "Variable Name", "Variable Value"]


SOURCE_ALL_FILES_OPTION = "(All files - current table)"


# Internal marker put on rows that come from Input key bindings (removed before display).
INPUT_ROW_MARKER = "\0input_binding"


# Table fields that reveal what a function parameter is, when the function that builds a
# clickable element is available, e.g.  return { hint = hint_, action = {command_}, arg = {arg_} }
ELEMENT_FIELD_ROLES = {"hint": "hint", "device": "device", "action": "command",
                       "stop_action": "command", "arg": "arg"}


# Fields of an Input key binding that hold a command:
#   { down = device_commands.X, up = ..., cockpit_device_id = devices.Y, name = _('...') }
INPUT_BINDING_COMMAND_FIELDS = ("down", "pressed", "up", "action")


# Functions that only translate text, e.g. _("Master Arm") -> "Master Arm".
TRANSLATION_FUNCTION_NAMES = {"_", "gettext", "translate", "tr", "localize", "LOCALIZE"}


# File names that always count as arg files / command files (in addition to files whose
# variables are used by the elements).
ARG_FILE_NAME_WORDS = ("arg",)


# "Arg mentions" (TableRowBuilder.build_arg_mention_rows): every other .lua file of the
# aircraft that mentions one of these words is examined for args given to a variable:
#     NAME = make_lamp{ arg = 404, external_arg = 1404 }   (the 'arg' field, never 'external_arg')
#     NAME = make_lamp(404, 1404)                          (when make_lamp's parameter is named 'arg')
#     NAME = { arg = 404 }        NAME.arg = 404        NAME.arg_number = 404
# Each gives a row: Arg # = the arg value, Arg Name = NAME.
ARG_MENTION_PATTERN = re.compile(r"\b(?:external_)?arg(?:_number)?\b")


ARG_VALUE_FIELD_NAMES = ("arg", "arg_number")       # fields / parameters whose value is an Arg #


COMMAND_FILE_NAME_WORDS = ("command", "cmd")


# Any file with this name, anywhere in the aircraft's folder, is always run and searched for args,
# whether or not it mentions an arg word or anything includes it (lamp lists often give an
# arg to every lamp in a table:  { name = "MASTER_CAUTION", arg = 404 } ).
LAMPS_FILE_NAME = "lamps.lua"


# A function with a parameter named like an arg  (function create_caution_lamp(arg_, param_)):
# its file is run so calls to it in other files can be read by its parameter roles.
ARG_FUNCTION_DEFINITION_PATTERN = re.compile(
    r"function\s+[\w.:]+\s*\([^)]*\barg(?:ument)?_?\d*\s*[,)]|function\s+[\w.:]+\s*\(\s*arg\w*", re.IGNORECASE)


def default_name_choice(help_text, arg_name, command_name):
    """The name Build Device selects on its own: the help text, else the Arg Name, else the Command, else a typed one."""
    if help_text:
        return "help"
    if arg_name:
        return "arg_name"
    return "command" if command_name else "manual"


def add_new_paths(known_paths, paths):
    """Append the paths that are not in known_paths yet."""
    known_paths += [path for path in paths if path not in known_paths]


def record_number_change(changes, old_text, new_text):
    """changes[old] = new when both numbers are there and differ."""
    old_number, new_number = normalize_id_text(old_text), normalize_id_text(new_text)
    if old_number and new_number and old_number != new_number:
        changes[old_number] = new_number


def is_lamps_file(file_path):
    """True for a lamps.lua file (any folder, any letter case)."""
    return os.path.basename(file_path).lower() == LAMPS_FILE_NAME


# Safety limits for running Lua.
MAX_LOOP_ITERATIONS = 10000        # per loop


MAX_CALL_DEPTH = 120               # nested Lua function calls


MAX_EXECUTED_STATEMENTS = 2_000_000  # per clickabledata.lua and everything it includes


# Optional table corrections file  (no aircraft values are built into the program)
# Everything in a generated table comes from the aircraft's own Lua files.  When a
# finished table deliberately differs from what the Lua gives (renamed device text,
# re-numbered commands, rows removed or added by hand), those edits can be kept in a
# JSON file named TABLE_CORRECTIONS_FILE_NAME next to the aircraft, e.g.
#     ...\Mods\aircraft\<aircraft>\table_corrections.json
# Generate finds it during its single folder walk and applies it to that aircraft only.
# A corrections file applies to an aircraft when it sits in the aircraft folder (the
# folder that contains "Cockpit" / "Input"), anywhere inside it, or in a folder above
# it; when several apply, the most specific (deepest) one wins.  File format:
#
#   {
#     "add_rows":    [ {all 8 columns}, ... ],            added next to the Input key
#                                                           bindings unless an identical
#                                                           row was generated already
#     "remove_rows": [ {column: value, ...}, ... ],       every row whose listed columns
#                                                           ALL match is removed
#     "change_rows": [ {"where": {column: value, ...},    every row matching "where"
#                       "set":   {column: value, ...}} ]    gets the "set" values
#   }
#
# Matching uses exact text.  Corrections run after duplicate removal and before sorting,
# so a changed Command # also moves the row to its sorted position.
TABLE_CORRECTIONS_FILE_NAME = "table_corrections.json"


TABLE_CORRECTION_SECTIONS = ("add_rows", "remove_rows", "change_rows")


# Small text / number helpers
def format_number_text(number_value):
    """Text for a number in the table: 3.0 -> "3", 0.5 -> "0.5", None -> ""."""
    if number_value is None:
        return ""
    if isinstance(number_value, float) and number_value.is_integer() and abs(number_value) < 1e15:
        return str(int(number_value))
    return str(number_value)


def parse_number_or_none(text_value):
    """"3016" -> 3016.0 ; "" or "abc" -> None.  Used for ordering rows."""
    try:
        return float(text_value)
    except (TypeError, ValueError):
        return None


# Lua tokenizer
# The source text is split into tokens ONCE per file.  Everything later (parsing, the
# elements[...] scan, the Input scan, parameter-role analysis) works on this list.
class LuaParseError(Exception):
    """Raised when some Lua cannot be parsed; the parser skips a token and carries on."""


class LuaToken:
    """One token.  kind is "name", "number", "string", "operator" or "end_of_file"."""
    __slots__ = ("kind", "value", "start_offset", "end_offset")

    def __init__(self, kind, value, start_offset, end_offset):
        """Store one token: its kind (name / number / string / operator / end_of_file), its
        value and where it starts and ends in the source text."""
        self.kind = kind
        self.value = value
        self.start_offset = start_offset
        self.end_offset = end_offset


LUA_KEYWORDS = {
    "and", "break", "do", "else", "elseif", "end", "false", "for", "function", "goto", "if",
    "in", "local", "nil", "not", "or", "repeat", "return", "then", "true", "until", "while",
}


NAME_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


NUMBER_PATTERN = re.compile(
    r"0[xX][0-9a-fA-F]*(?:\.[0-9a-fA-F]*)?(?:[pP][+-]?\d+)?|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")


LONG_BRACKET_OPEN_PATTERN = re.compile(r"\[(=*)\[")


MULTI_CHARACTER_OPERATORS = ("...", "..", "==", "~=", "<=", ">=", "//", "::", "<<", ">>")


STRING_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v",
                  "\\": "\\", '"': '"', "'": "'", "\n": "\n", "\r": "\n"}


def convert_lua_number_text(number_text):
    """Lua number literal -> Python int / float ("0x10" -> 16, "1e3" -> 1000.0)."""
    lowered_text = number_text.lower()
    try:
        if lowered_text.startswith("0x"):
            if "." in lowered_text or "p" in lowered_text:
                return float.fromhex(lowered_text)
            return int(lowered_text, 16)
        if "." in lowered_text or "e" in lowered_text:
            return float(lowered_text)
        return int(lowered_text)
    except ValueError:
        return 0


def skip_white_space(source_text, position):
    """The offset of the first character at or after position that is not white space."""
    while position < len(source_text) and source_text[position].isspace():
        position += 1
    return position


def read_hex_escape(source_text, position):
    """\\xNN: (character, offset after it); a bad escape gives the letter x."""
    try:
        return chr(int(source_text[position + 2:position + 4], 16)), position + 4
    except ValueError:
        return "x", position + 2


def read_decimal_escape(source_text, position):
    """\\ddd (up to three digits): (character, offset after it)."""
    digits = re.match(r"[0-9]{1,3}", source_text[position + 1:position + 4]).group()
    return chr(int(digits) % 256), position + 1 + len(digits)


def read_unicode_escape(source_text, position):
    """\\u{XXXX}: (character, offset after it); a bad escape gives the letter u."""
    closing_brace = source_text.find("}", position + 3)
    try:
        return chr(int(source_text[position + 3:closing_brace], 16)), closing_brace + 1
    except (ValueError, OverflowError):
        return "u", position + 2


def read_string_escape(source_text, position):
    """The escape sequence whose backslash is at position: (text it stands for, offset after it)."""
    escape_letter = source_text[position + 1]
    if escape_letter in STRING_ESCAPES:
        return STRING_ESCAPES[escape_letter], position + 2
    if escape_letter == "z":                       # \z skips following white space
        return "", skip_white_space(source_text, position + 2)
    if escape_letter == "x":
        return read_hex_escape(source_text, position)
    if "0" <= escape_letter <= "9":
        return read_decimal_escape(source_text, position)
    if escape_letter == "u" and source_text.startswith("{", position + 2):
        return read_unicode_escape(source_text, position)
    return escape_letter, position + 2


def read_short_string(source_text, opening_offset):
    """Read a '...' or "..." string starting at opening_offset.
    Returns (string value, offset just after the closing quote)."""
    quote_character = source_text[opening_offset]
    source_length = len(source_text)
    position = opening_offset + 1
    collected_characters = []
    while position < source_length:
        character = source_text[position]
        if character == quote_character:
            return "".join(collected_characters), position + 1
        if character == "\n":                      # unterminated: stop at the line end
            break
        if character == "\\" and position + 1 < source_length:
            escaped_text, position = read_string_escape(source_text, position)
            collected_characters.append(escaped_text)
            continue
        collected_characters.append(character)
        position += 1
    return "".join(collected_characters), position


def read_comment(source_text, position, tokens):
    """A -- comment (line or long): the offset after it, or None when none starts here."""
    if not source_text.startswith("--", position):
        return None
    long_bracket = LONG_BRACKET_OPEN_PATTERN.match(source_text, position + 2)
    if long_bracket:
        closing_text = "]" + long_bracket.group(1) + "]"
        closing_offset = source_text.find(closing_text, long_bracket.end())
        return len(source_text) if closing_offset < 0 else closing_offset + len(closing_text)
    line_end = source_text.find("\n", position)
    return len(source_text) if line_end < 0 else line_end + 1


def read_name_token(source_text, position, tokens):
    """A name or keyword: adds its token and returns the offset after it, or None."""
    name_match = NAME_PATTERN.match(source_text, position)
    if not name_match:
        return None
    tokens.append(LuaToken("name", name_match.group(), position, name_match.end()))
    return name_match.end()


def read_number_token(source_text, position, tokens):
    """A number: adds its token and returns the offset after it, or None."""
    character = source_text[position]
    starts_number = "0" <= character <= "9" or (
        character == "." and position + 1 < len(source_text) and "0" <= source_text[position + 1] <= "9")
    if not starts_number:
        return None
    number_match = NUMBER_PATTERN.match(source_text, position)
    tokens.append(LuaToken("number", convert_lua_number_text(number_match.group()), position, number_match.end()))
    return number_match.end()


def read_quoted_string_token(source_text, position, tokens):
    """A '...' or "..." string: adds its token and returns the offset after it, or None."""
    if source_text[position] not in "\"'":
        return None
    string_value, end_position = read_short_string(source_text, position)
    tokens.append(LuaToken("string", string_value, position, end_position))
    return end_position


def read_long_string_token(source_text, position, tokens):
    """A [[long string]]: adds its token and returns the offset after it, or None."""
    if source_text[position] != "[":
        return None
    long_bracket = LONG_BRACKET_OPEN_PATTERN.match(source_text, position)
    if not long_bracket:
        return None
    source_length = len(source_text)
    closing_text = "]" + long_bracket.group(1) + "]"
    closing_offset = source_text.find(closing_text, long_bracket.end())
    end_position = source_length if closing_offset < 0 else closing_offset + len(closing_text)
    string_body = source_text[long_bracket.end():(source_length if closing_offset < 0 else closing_offset)]
    if string_body.startswith("\r\n"):
        string_body = string_body[2:]
    elif string_body.startswith("\n"):
        string_body = string_body[1:]
    tokens.append(LuaToken("string", string_body, position, end_position))
    return end_position


def read_operator_token(source_text, position, tokens):
    """An operator or punctuation mark (the longest match): adds its token and returns the
    offset after it."""
    for operator_text in MULTI_CHARACTER_OPERATORS:
        if source_text.startswith(operator_text, position):
            tokens.append(LuaToken("operator", operator_text, position, position + len(operator_text)))
            return position + len(operator_text)
    tokens.append(LuaToken("operator", source_text[position], position, position + 1))
    return position + 1


TOKEN_READERS = (read_comment, read_name_token, read_number_token, read_quoted_string_token,
                 read_long_string_token, read_operator_token)


def tokenize_lua_source(source_text):
    """Lua source text -> list of LuaToken (comments and white space removed).  O(n)."""
    tokens = []
    position = 0
    source_length = len(source_text)
    while position < source_length:
        if source_text[position].isspace():
            position += 1
            continue
        for token_reader in TOKEN_READERS:           # the first reader that recognises the text wins
            next_position = token_reader(source_text, position, tokens)
            if next_position is not None:
                position = next_position
                break
    tokens.append(LuaToken("end_of_file", None, source_length, source_length))
    return tokens


def name_words_with_index(tokens):
    """[(token index, word)] of every name token (keywords included)."""
    return [(token_index, token.value) for token_index, token in enumerate(tokens) if token.kind == "name"]


def match_lua_blocks(tokens):
    """One pass with a stack over the tokens.  Returns
         block_end_index[opener index]     -> index of its 'end' (or 'until' for repeat)
         if_branch_indices[if index]       -> indices of that if's own 'elseif' / 'else'
    Openers are function / if / do / repeat ('while' and 'for' open with their 'do').
    Knowing every block's end up front makes parsing robust: one bad statement can never
    make the parser lose track of where a function or loop ends.  O(n)."""
    block_end_index = {}
    if_branch_indices = {}
    open_block_stack = []
    for token_index, word in name_words_with_index(tokens):
        if word in ("function", "if", "do", "repeat"):
            open_block_stack.append(token_index)
            if word == "if":
                if_branch_indices[token_index] = []
        elif word in ("elseif", "else"):
            note_if_branch(tokens, token_index, open_block_stack, if_branch_indices)
        elif word in ("end", "until") and open_block_stack:
            block_end_index[open_block_stack.pop()] = token_index
    return block_end_index, if_branch_indices


def note_if_branch(tokens, token_index, open_block_stack, if_branch_indices):
    """An 'elseif' / 'else' belongs to the innermost open block when that is an 'if'."""
    if open_block_stack and tokens[open_block_stack[-1]].value == "if":
        if_branch_indices[open_block_stack[-1]].append(token_index)


# Lua parser: tokens -> syntax tree (built once per file, executed as often as needed)
class SyntaxNode:
    """An expression in the syntax tree.  kind is one of
        number, string, constant, vararg, name, index, call, table, function, unary,
        binary, parenthesized
    Only the attributes that belong to the kind are set, e.g. a "binary" node has
    operator / left / right, an "index" node has table_expression / key_expression."""

    def __init__(self, kind, source_text, start_offset, end_offset,
                 first_token_index, after_last_token_index, **node_fields):
        """Store one expression node: its kind, where it is in the source (characters and
        tokens) and the fields of that kind."""
        self.kind = kind
        self.source_text = source_text
        self.start_offset = start_offset
        self.end_offset = end_offset
        self.first_token_index = first_token_index
        self.after_last_token_index = after_last_token_index
        self.__dict__.update(node_fields)

    @property
    def raw_text(self):
        """The expression as written in the file, white space collapsed."""
        return " ".join(self.source_text[self.start_offset:self.end_offset].split())


class LuaStatement:
    """A statement in the syntax tree.  kind is one of
        local, assign, call, local_function, function, if, while, numeric_for,
        generic_for, repeat, do, return, break"""

    def __init__(self, kind, **statement_fields):
        """Store one statement node: its kind and the fields of that kind."""
        self.kind = kind
        self.__dict__.update(statement_fields)


class FunctionDefinition:
    """A function as written in the source (parsed once).  Running code creates
    LuaFunction closures that point at a FunctionDefinition."""

    def __init__(self, name, parameter_names, body_statements, body_first_token_index,
                 body_end_token_index, tokens, source_text, source_path):
        """Store a parsed function: name, parameters, body, token range and source; also finds
        whether it is a counter() helper. Roles are worked out later, on demand."""
        self.name = name                                  # e.g. "default_button" (None if anonymous)
        self.parameter_names = parameter_names            # e.g. ["hint_", "device_", "command_", "arg_"]
        self.body_statements = body_statements
        self.body_first_token_index = body_first_token_index
        self.body_end_token_index = body_end_token_index  # index of the closing 'end'
        self.tokens = tokens
        self.source_text = source_text
        self.source_path = source_path
        self.parameter_roles = None                       # cache for analyze_parameter_roles()
        self.roles_being_analyzed = False
        self.counter_variable_name = find_counter_variable(self)  # "count" for counter()-style functions
        self.first_closure_scope = None                   # where it was first defined at run time
        self.return_classes = None                        # cache for analyze_return_classes()
        self.return_classes_being_analyzed = False


def is_counter_increment(five_tokens):
    """True for the token pattern   v = v + 1   (or -)."""
    target, equals, source, operator, amount = five_tokens
    return (target.kind == "name" and equals.kind == "operator" and equals.value == "="
            and source.kind == "name" and source.value == target.value
            and operator.kind == "operator" and operator.value in ("+", "-") and amount.kind == "number")


def returns_variable_after(body_tokens, first_position, variable_name):
    """True when   return <variable_name>   appears in body_tokens from first_position on."""
    return any(body_tokens[position].kind == "name" and body_tokens[position].value == "return"
               and body_tokens[position + 1].kind == "name" and body_tokens[position + 1].value == variable_name
               for position in range(first_position, len(body_tokens) - 1))


def find_counter_variable(function_definition):
    """If a function has no parameters and looks like   v = v + 1 ... return v
    (the usual DCS counter()), return v.  Such variables are helper counters, never
    commands or args, so they are left out of the table."""
    if function_definition.parameter_names:
        return None
    body_tokens = function_definition.tokens[function_definition.body_first_token_index:
                                             function_definition.body_end_token_index]
    for position in range(len(body_tokens) - 4):
        if not is_counter_increment(body_tokens[position:position + 5]):
            continue
        counter_name = body_tokens[position].value
        if returns_variable_after(body_tokens, position + 5, counter_name):
            return counter_name
    return None


# Binary operator priorities (left, right) exactly as in the Lua reference parser.
BINARY_OPERATOR_PRIORITY = {
    "or": (1, 1), "and": (2, 2),
    "<": (3, 3), ">": (3, 3), "<=": (3, 3), ">=": (3, 3), "~=": (3, 3), "==": (3, 3),
    "|": (4, 4), "~": (5, 5), "&": (6, 6), "<<": (7, 7), ">>": (7, 7),
    "..": (9, 8), "+": (10, 10), "-": (10, 10),
    "*": (11, 11), "/": (11, 11), "//": (11, 11), "%": (11, 11), "^": (14, 13),
}


UNARY_OPERATOR_PRIORITY = 12


BLOCK_CLOSING_WORDS = ("end", "else", "elseif", "until")


class LuaSyntaxParser:
    """Recursive-descent parser for one file.  parse_chunk() returns the file's statements;
    parse_expression_at(token_index) is used by the scanners to read one expression."""

    def __init__(self, tokens, source_text, source_path, block_end_index, if_branch_indices,
                 function_registry):
        """Prepare to parse one file's tokens; block_end_index / if_branch_indices come from
        match_lua_blocks, and every function parsed is added to function_registry."""
        self.tokens = tokens
        self.source_text = source_text
        self.source_path = source_path
        self.block_end_index = block_end_index
        self.if_branch_indices = if_branch_indices
        self.function_registry = function_registry   # every FunctionDefinition parsed is added here
        self.position = 0
        self.last_token_index = len(tokens) - 1

    # ---- token helpers
    def current_token(self):
        """The token at the read position (the end-of-file token once past the end)."""
        return self.tokens[min(self.position, self.last_token_index)]

    def token_at_offset(self, offset=0):
        """The token offset places after the read position (clamped to end of file)."""
        return self.tokens[min(self.position + offset, self.last_token_index)]

    def token_is(self, expected_value, offset=0):
        """True when the token at offset is the name or operator expected_value."""
        token = self.token_at_offset(offset)
        return token.kind in ("name", "operator") and token.value == expected_value

    def expect(self, expected_value):
        """Step over expected_value, or raise LuaParseError when something else is there."""
        if not self.token_is(expected_value):
            raise LuaParseError(f"expected '{expected_value}'")
        self.position += 1

    def read_name(self):
        """Read a variable / field name (not a keyword) and step past it."""
        token = self.current_token()
        if token.kind != "name" or token.value in LUA_KEYWORDS:
            raise LuaParseError("expected a name")
        self.position += 1
        return token.value

    def make_node(self, kind, first_token_index, **node_fields):
        """Create an expression node that starts at first_token_index and ends just before the
        read position."""
        last_token = self.tokens[self.position - 1] if self.position > first_token_index else self.tokens[first_token_index]
        return SyntaxNode(kind, self.source_text, self.tokens[first_token_index].start_offset,
                          last_token.end_offset, first_token_index, self.position, **node_fields)

    # ---- statements
    def parse_chunk(self):
        """Parse a whole file: statement after statement until the end of the tokens. Returns the
        file's top-level statements (the syntax tree run by execute_block)."""
        return self.parse_block(self.last_token_index)

    def parse_block(self, stop_token_index):
        """Statements up to (not including) stop_token_index.  A statement that cannot be
        parsed is skipped one token at a time, like the original DCS-tolerant behaviour."""
        statements = []
        while self.position < stop_token_index and self.current_token().kind != "end_of_file":
            statement_start = self.position
            try:
                statement = self.parse_statement(stop_token_index)
                if statement is not None:
                    statements.append(statement)
            except (LuaParseError, RecursionError):
                self.position = statement_start + 1
            if self.position <= statement_start:
                self.position = statement_start + 1
        return statements

    def block_end_for(self, opener_index):
        """Index of the 'end' / 'until' that closes the block opened at opener_index (from the
        block map)."""
        end_index = self.block_end_index.get(opener_index)
        if end_index is None:
            raise LuaParseError("block without 'end'")
        return end_index

    def parse_statement(self, stop_token_index):
        """Parse one statement at the read position: local / function / if / while / do / for /
        repeat / return / break / goto, an assignment or a call. Returns None for things
        that do nothing (';', labels)."""
        token = self.current_token()
        if self.token_is(";"):
            self.position += 1
            return None
        if self.token_is("::"):                                    # label: ignored
            self.position += 1
            self.read_name()
            self.expect("::")
            return None
        if token.kind == "name" and token.value in self.KEYWORD_STATEMENT_PARSERS:
            keyword_parser = getattr(self, self.KEYWORD_STATEMENT_PARSERS[token.value])
            return keyword_parser(self.position, stop_token_index)
        return self.parse_assignment_or_call()

    KEYWORD_STATEMENT_PARSERS = {
        "local": "parse_local_statement", "function": "parse_function_statement",
        "if": "parse_if_keyword_statement", "while": "parse_while_statement",
        "do": "parse_do_statement", "for": "parse_for_keyword_statement",
        "repeat": "parse_repeat_statement", "return": "parse_return_statement",
        "break": "parse_break_statement", "goto": "parse_goto_statement",
    }

    def parse_local_statement(self, statement_index, stop_token_index):
        """local function name ... end   or   local a, b = values."""
        self.position += 1
        if self.token_is("function"):
            function_keyword_index = self.position
            self.position += 1
            function_name = self.read_name()
            definition = self.parse_function_body(function_name, False, function_keyword_index)
            return LuaStatement("local_function", name=function_name, definition=definition)
        target_nodes = [self.parse_local_name()]
        while self.token_is(","):
            self.position += 1
            target_nodes.append(self.parse_local_name())
        value_nodes = []
        if self.token_is("="):
            self.position += 1
            value_nodes = self.parse_expression_list()
        return LuaStatement("local", targets=target_nodes, values=value_nodes)

    def parse_function_statement(self, statement_index, stop_token_index):
        """function a.b.c(...) ... end   or   function a.b:method(...) ... end."""
        self.position += 1
        name_parts, is_method = [self.read_name()], False
        while self.token_is("."):
            self.position += 1
            name_parts.append(self.read_name())
        if self.token_is(":"):
            self.position += 1
            name_parts.append(self.read_name())
            is_method = True
        definition = self.parse_function_body(".".join(name_parts), is_method, statement_index)
        return LuaStatement("function", name_parts=name_parts, definition=definition)

    def parse_if_keyword_statement(self, statement_index, stop_token_index):
        """Parse an if statement (entry of the keyword dispatch table)."""
        return self.parse_if_statement(statement_index)

    def parse_while_statement(self, statement_index, stop_token_index):
        """while condition do ... end."""
        self.position += 1
        condition = self.parse_expression()
        do_index = self.position
        self.expect("do")
        end_index = self.block_end_for(do_index)
        body = self.parse_block(end_index)
        self.position = end_index + 1
        return LuaStatement("while", condition=condition, body=body)

    def parse_do_statement(self, statement_index, stop_token_index):
        """do ... end."""
        end_index = self.block_end_for(statement_index)
        self.position += 1
        body = self.parse_block(end_index)
        self.position = end_index + 1
        return LuaStatement("do", body=body)

    def parse_for_keyword_statement(self, statement_index, stop_token_index):
        """Parse a for statement (entry of the keyword dispatch table)."""
        return self.parse_for_statement()

    def parse_repeat_statement(self, statement_index, stop_token_index):
        """repeat ... until condition."""
        until_index = self.block_end_for(statement_index)
        self.position += 1
        body = self.parse_block(until_index)
        self.position = until_index + 1
        condition = self.parse_expression()
        return LuaStatement("repeat", body=body, condition=condition)

    def parse_return_statement(self, statement_index, stop_token_index):
        """return [values]."""
        self.position += 1
        value_nodes = []
        next_token = self.current_token()
        if not (next_token.kind == "end_of_file" or self.position >= stop_token_index or self.token_is(";")
                or (next_token.kind == "name" and next_token.value in BLOCK_CLOSING_WORDS)):
            value_nodes = self.parse_expression_list()
        return LuaStatement("return", values=value_nodes)

    def parse_break_statement(self, statement_index, stop_token_index):
        """Parse a break statement (entry of the keyword dispatch table)."""
        self.position += 1
        return LuaStatement("break")

    def parse_goto_statement(self, statement_index, stop_token_index):
        """goto label: ignored."""
        self.position += 1
        self.read_name()
        return None

    def parse_assignment_or_call(self):
        """a, b = values   or a call used as a statement."""
        first_expression = self.parse_suffixed_expression()
        if self.token_is("=") or self.token_is(","):
            target_nodes = [first_expression]
            while self.token_is(","):
                self.position += 1
                target_nodes.append(self.parse_suffixed_expression())
            self.expect("=")
            return LuaStatement("assign", targets=target_nodes, values=self.parse_expression_list())
        if first_expression.kind == "call":
            return LuaStatement("call", expression=first_expression)
        raise LuaParseError("unexpected expression")

    def parse_local_name(self):
        """One name of a local declaration (a Lua 5.4 <const> / <close> attribute is skipped)."""
        name_token_index = self.position
        variable_name = self.read_name()
        name_node = self.make_node("name", name_token_index, name=variable_name)
        if self.token_is("<"):                        # Lua 5.4:  local x <const> = ...
            self.position += 1
            self.read_name()
            self.expect(">")
        return name_node

    def parse_if_statement(self, if_index):
        """Parse if / elseif / else: each branch's condition (None for else) and its
        statements, using the block map for where each branch ends."""
        end_index = self.block_end_for(if_index)
        branch_boundaries = self.if_branch_indices.get(if_index, []) + [end_index]
        branches = []                                   # [(condition or None for else, statements)]
        self.position = if_index + 1
        condition = self.parse_expression()
        self.expect("then")
        for boundary_index in branch_boundaries:
            branches.append((condition, self.parse_block(boundary_index)))
            self.position = boundary_index
            boundary_word = self.tokens[boundary_index].value
            if boundary_word == "elseif":
                self.position += 1
                condition = self.parse_expression()
                self.expect("then")
            elif boundary_word == "else":
                self.position += 1
                condition = None
        self.position = end_index + 1
        return LuaStatement("if", branches=branches)

    def parse_for_statement(self):
        """Parse a numeric for (for i = a, b, step) or a generic for (for k, v in pairs(t))."""
        self.position += 1
        variable_names = [self.read_name()]
        if self.token_is("="):                           # for i = start, stop [, step] do
            self.position += 1
            bound_nodes = self.parse_expression_list()
            do_index = self.position
            self.expect("do")
            end_index = self.block_end_for(do_index)
            body = self.parse_block(end_index)
            self.position = end_index + 1
            return LuaStatement("numeric_for", variable_name=variable_names[0],
                                start_expression=bound_nodes[0],
                                stop_expression=bound_nodes[1] if len(bound_nodes) > 1 else None,
                                step_expression=bound_nodes[2] if len(bound_nodes) > 2 else None,
                                body=body)
        while self.token_is(","):                        # for k, v in pairs(t) do
            self.position += 1
            variable_names.append(self.read_name())
        self.expect("in")
        iterator_nodes = self.parse_expression_list()
        do_index = self.position
        self.expect("do")
        end_index = self.block_end_for(do_index)
        body = self.parse_block(end_index)
        self.position = end_index + 1
        return LuaStatement("generic_for", variable_names=variable_names, iterator_expressions=iterator_nodes,
                            body=body)

    def parse_function_body(self, function_name, is_method, function_keyword_index):
        """Parses '(parameters) body end'.  The end is taken from the block map."""
        end_index = self.block_end_for(function_keyword_index)
        self.expect("(")
        parameter_names = ["self"] if is_method else []
        while not self.token_is(")"):
            if self.token_is("..."):
                self.position += 1
                parameter_names.append("...")
            else:
                parameter_names.append(self.read_name())
            if self.token_is(","):
                self.position += 1
            elif not self.token_is(")"):
                raise LuaParseError("bad parameter list")
        self.position += 1
        body_first_token_index = self.position
        body_statements = self.parse_block(end_index)
        self.position = end_index + 1
        definition = FunctionDefinition(function_name, parameter_names, body_statements,
                                        body_first_token_index, end_index, self.tokens,
                                        self.source_text, self.source_path)
        self.function_registry.append(definition)
        return definition

    # ---- expressions
    def parse_expression_at(self, token_index):
        """Read one expression starting at token_index (used by the table scanners)."""
        self.position = token_index
        return self.parse_expression()

    def parse_expression(self, priority_limit=0):
        """Parse an expression with operator priorities (precedence climbing): unary operators,
        operands, then binary operators stronger than priority_limit."""
        first_token_index = self.position
        if self.token_is("not") or self.token_is("-") or self.token_is("#") or self.token_is("~"):
            operator = self.current_token().value
            self.position += 1
            operand = self.parse_expression(UNARY_OPERATOR_PRIORITY)
            left_node = self.make_node("unary", first_token_index, operator=operator, operand=operand)
        else:
            left_node = self.parse_simple_expression()
        while True:
            token = self.current_token()
            if (token.kind in ("name", "operator") and token.value in BINARY_OPERATOR_PRIORITY
                    and BINARY_OPERATOR_PRIORITY[token.value][0] > priority_limit):
                self.position += 1
                right_node = self.parse_expression(BINARY_OPERATOR_PRIORITY[token.value][1])
                left_node = self.make_node("binary", first_token_index, operator=token.value,
                                           left=left_node, right=right_node)
            else:
                return left_node

    def parse_expression_list(self):
        """Parse expressions separated by commas (the right-hand side of an assignment, return
        values, call arguments) and return them in order."""
        expressions = [self.parse_expression()]
        while self.token_is(","):
            self.position += 1
            expressions.append(self.parse_expression())
        return expressions

    def parse_simple_expression(self):
        """Parse an operand: number, string, nil / true / false, '...', a table constructor, a
        function expression or a name / call / index chain."""
        token, first_token_index = self.current_token(), self.position
        if token.kind == "number":
            self.position += 1
            return self.make_node("number", first_token_index, value=token.value)
        if token.kind == "string":
            self.position += 1
            return self.make_node("string", first_token_index, value=token.value)
        if token.kind == "name" and token.value in ("nil", "true", "false"):
            self.position += 1
            return self.make_node("constant", first_token_index,
                                  value={"nil": None, "true": True, "false": False}[token.value])
        if self.token_is("..."):
            self.position += 1
            return self.make_node("vararg", first_token_index)
        if self.token_is("{"):
            return self.parse_table_constructor()
        if self.token_is("function"):
            self.position += 1
            definition = self.parse_function_body(None, False, first_token_index)
            return self.make_node("function", first_token_index, definition=definition)
        return self.parse_suffixed_expression()

    def parse_primary_expression(self):
        """The start of a name / call / index chain: a variable name, or an expression in
        parentheses. parse_simple_expression then adds any .field, [key], :method() and (...)
        suffixes."""
        token, first_token_index = self.current_token(), self.position
        if token.kind == "name" and token.value not in LUA_KEYWORDS:
            self.position += 1
            return self.make_node("name", first_token_index, name=token.value)
        if self.token_is("("):
            self.position += 1
            inner_expression = self.parse_expression()
            self.expect(")")
            return self.make_node("parenthesized", first_token_index, inner=inner_expression)
        raise LuaParseError("unexpected symbol")

    def parse_suffixed_expression(self):
        """name / (expr) followed by any number of  .key  [key]  :method(args)  (args)"""
        first_token_index = self.position
        expression = self.parse_primary_expression()
        while True:
            if self.token_is("."):
                self.position += 1
                key_token_index = self.position
                key_name = self.read_name()
                key_token = self.tokens[key_token_index]
                key_node = SyntaxNode("string", self.source_text, key_token.start_offset, key_token.end_offset,
                                      key_token_index, key_token_index + 1, value=key_name)
                expression = self.make_node("index", first_token_index, table_expression=expression,
                                            key_expression=key_node, key_written_as_name=True)
            elif self.token_is("["):
                self.position += 1
                key_node = self.parse_expression()
                self.expect("]")
                expression = self.make_node("index", first_token_index, table_expression=expression,
                                            key_expression=key_node, key_written_as_name=False)
            elif self.token_is(":"):
                self.position += 1
                method_name = self.read_name()
                expression = self.make_node("call", first_token_index, function_expression=expression,
                                            method_name=method_name, arguments=self.parse_call_arguments())
            elif self.token_is("(") or self.token_is("{") or self.current_token().kind == "string":
                expression = self.make_node("call", first_token_index, function_expression=expression,
                                            method_name=None, arguments=self.parse_call_arguments())
            else:
                return expression

    def parse_call_arguments(self):
        """Call arguments: (a, b, ...), a single table constructor, or a single string."""
        if self.token_is("("):
            self.position += 1
            argument_nodes = [] if self.token_is(")") else self.parse_expression_list()
            self.expect(")")
            return argument_nodes
        if self.token_is("{"):
            return [self.parse_table_constructor()]
        if self.current_token().kind == "string":
            string_token_index = self.position
            self.position += 1
            return [self.make_node("string", string_token_index, value=self.tokens[string_token_index].value)]
        raise LuaParseError("expected call arguments")

    def parse_table_constructor(self):
        """{ value, name = value, [key] = value, ... }  ->  node.fields = [(key node or None, value node)]
        node.name_keyed_fields holds the keys written as  name = value  (used for roles)."""
        first_token_index = self.position
        self.expect("{")
        fields = []
        name_keyed_field_positions = []
        while not self.token_is("}"):
            if self.token_is("["):
                self.position += 1
                key_node = self.parse_expression()
                self.expect("]")
                self.expect("=")
                fields.append((key_node, self.parse_expression()))
            elif (self.current_token().kind == "name" and self.current_token().value not in LUA_KEYWORDS
                  and self.token_is("=", 1)):
                key_token_index = self.position
                key_token = self.tokens[key_token_index]
                self.position += 2
                key_node = SyntaxNode("string", self.source_text, key_token.start_offset, key_token.end_offset,
                                      key_token_index, key_token_index + 1, value=key_token.value)
                name_keyed_field_positions.append(len(fields))
                fields.append((key_node, self.parse_expression()))
            else:
                fields.append((None, self.parse_expression()))
            if self.token_is(",") or self.token_is(";"):
                self.position += 1
            elif not self.token_is("}"):
                raise LuaParseError("expected '}'")
        self.position += 1
        return self.make_node("table", first_token_index, fields=fields,
                              name_keyed_field_positions=name_keyed_field_positions)


# Lua values while running
#   Lua nil      -> Python None          Lua boolean -> bool       Lua number -> int / float
#   Lua string   -> str                  Lua table   -> LuaTable   Lua function -> LuaFunction
#   library function -> BuiltinFunction
#   UNKNOWN      -> a value the program cannot know (DCS engine functions, missing files ...)
class UnknownValue:
    """Type of UNKNOWN, the marker for a value the interpreter cannot work out."""
    def __repr__(self):
        """How UNKNOWN prints in messages and while debugging: <unknown>. UNKNOWN is the
        interpreter's marker for a value it cannot work out (DCS engine functions, missing
        files)."""
        return "<unknown>"


UNKNOWN = UnknownValue()


class LuaTable(dict):
    """A Lua table: a dict plus an optional metatable.
    shadowed_entries keeps values that a repeated key overwrote inside one table
    constructor ({ A = 1, A = 2 }): Lua keeps the last, but both numbers were handed out,
    and the finished tables list both."""
    __slots__ = ("metatable", "shadowed_entries", "key_order_cache")

    def __init__(self, *dict_arguments, **dict_keywords):
        """An empty table (dict arguments are accepted) without a metatable."""
        super().__init__(*dict_arguments, **dict_keywords)
        self.metatable = None
        self.shadowed_entries = None
        self.key_order_cache = None          # (keys in order, key -> position) for next(); see key_after

    def key_after(self, previous_key):
        """The key that follows previous_key in this table's order (the first key for nil),
        None at the end or for an unknown key - what Lua's next() walks.  The key order and
        each key's position are kept and rebuilt only when the table's size changed or an
        unknown key is asked for, so walking a whole table costs O(n), not O(n^2)."""
        cache = self.key_order_cache
        if cache is None or len(cache[0]) != len(self) or (previous_key is not None and previous_key not in cache[1]):
            ordered_keys = list(self.keys())
            cache = (ordered_keys, {key: position for position, key in enumerate(ordered_keys)})
            self.key_order_cache = cache
        ordered_keys, position_of_key = cache
        if previous_key is None:
            return ordered_keys[0] if ordered_keys else None
        key_position = position_of_key.get(previous_key)
        if key_position is None or key_position + 1 >= len(ordered_keys):
            return None
        return ordered_keys[key_position + 1]

    __hash__ = object.__hash__          # tables are compared and hashed by identity, like Lua
    __eq__ = object.__eq__


class BuiltinFunction:
    """A Lua library function implemented in Python:  python_function(context, argument_values)."""
    __slots__ = ("name", "python_function")

    def __init__(self, name, python_function):
        """Wrap a Python function as a Lua library function called name."""
        self.name = name
        self.python_function = python_function

    def __repr__(self):
        """How a library function prints in messages and while debugging: <builtin name>."""
        return f"<builtin {self.name}>"


class LuaFunction:
    """A closure: the parsed definition plus the scope it was created in."""
    __slots__ = ("definition", "captured_scope")

    def __init__(self, definition, captured_scope):
        """A closure: the function's definition plus the scope it was created in."""
        self.definition = definition
        self.captured_scope = captured_scope


class VariableScope:
    """One level of local variables: a file, a function call, a block or one loop pass."""
    __slots__ = ("variables", "parent_scope", "variable_arguments", "is_function_scope")

    def __init__(self, parent_scope=None, variable_arguments=None, is_function_scope=False):
        """An empty scope inside parent_scope; variable_arguments holds '...' for a function
        called with extra values."""
        self.variables = {}
        self.parent_scope = parent_scope
        self.variable_arguments = variable_arguments   # tuple for a function called with '...'
        self.is_function_scope = is_function_scope


class PairsIteration:
    """What pairs() / ipairs() return; a generic for loop walks through its items."""
    __slots__ = ("items",)

    def __init__(self, items):
        """The (key, value) pairs a generic for loop will walk through."""
        self.items = items


class ReturnSignal(Exception):
    """Raised by 'return' to leave a function (or a file run by dofile)."""

    def __init__(self, returned_values):
        """Carry the values of a 'return' up to the function (or file) being left."""
        super().__init__()
        self.returned_values = returned_values


class BreakSignal(Exception):
    """Raised by 'break' to leave the innermost loop."""


def is_lua_number(value):
    """True for a Lua number: a Python int or float, but not a bool (Python treats True as 1, Lua
    does not)."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_lua_truthy(value):
    """Lua truth: everything except nil (None) and false counts as true."""
    return value is not None and value is not False


def normalise_table_key(key):
    """Make a key usable as a dict key the way Lua uses it: Lua treats 3.0 and 3 as the same table
    key, so whole-number floats become ints. Other keys are returned unchanged."""
    if isinstance(key, float) and key.is_integer():
        return int(key)
    return key


def lua_value_to_text(value):
    """tostring() for strings and numbers (Lua 5.1 prints 3.0 as "3")."""
    if isinstance(value, str):
        return value
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else "%.14g" % value
    return str(value)


def lua_table_length(table_value):
    """Lua's # operator on a table: the count of consecutive integer keys 1, 2, 3 ... (the array
    part). Stops at the first missing key, as a Lua border does."""
    length = 0
    while (length + 1) in table_value:
        length += 1
    return length


def lua_type_name(value):
    """Lua's type() of a value: nil, boolean, number, string, table or function (UNKNOWN for
    values the interpreter cannot know)."""
    if value is None:
        return "nil"
    if isinstance(value, bool):
        return "boolean"
    if is_lua_number(value):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, dict):
        return "table"
    if isinstance(value, (LuaFunction, BuiltinFunction)):
        return "function"
    return UNKNOWN


# Lua standard library   (EXTENSION POINT A: add missing library functions here)
# Every entry:   "name" or "library.name"  ->  python_function(context, argument_values)
# Return UNKNOWN whenever the result cannot be worked out.  Functions that change a
# table must call context.note_state_change() (it keeps the lookup cache correct).
def library_tostring(context, argument_values):
    """Lua tostring(): text of a string or number (Lua 5.1 style, 3.0 -> '3'); 'nil' for nil."""
    if not argument_values:
        return UNKNOWN
    value = argument_values[0]
    if isinstance(value, str) or is_lua_number(value):
        return lua_value_to_text(value)
    return "nil" if value is None else UNKNOWN


def text_to_number(stripped_text, argument_values):
    """The number a Lua string stands for (honouring tonumber's optional base); ValueError
    when the text is not a number."""
    if len(argument_values) > 1 and is_lua_number(argument_values[1]):
        return int(stripped_text, int(argument_values[1]))
    if stripped_text.lower().startswith("0x"):
        return int(stripped_text, 16)
    return float(stripped_text) if re.search(r"[.eE]", stripped_text) else int(stripped_text)


def library_tonumber(context, argument_values):
    """Lua tonumber(): a number from a number or numeric text, with an optional base; nil when
    the text is not a number."""
    if not argument_values:
        return UNKNOWN
    value = argument_values[0]
    if is_lua_number(value):
        return value
    if not isinstance(value, str):
        return UNKNOWN
    try:
        return text_to_number(value.strip(), argument_values)
    except ValueError:
        return None


def library_pairs(context, argument_values):
    """Lua pairs(t): every key / value of a table (nil values skipped), for a generic for loop."""
    if argument_values and isinstance(argument_values[0], dict):
        return PairsIteration([(key, value) for key, value in list(argument_values[0].items())
                               if value is not None])
    return UNKNOWN


def library_ipairs(context, argument_values):
    """Lua ipairs(t): the values at keys 1, 2, 3 ... up to the first gap, for a generic for
    loop."""
    if argument_values and isinstance(argument_values[0], dict):
        table_value = argument_values[0]
        return PairsIteration([(position, table_value[position])
                               for position in range(1, lua_table_length(table_value) + 1)])
    return UNKNOWN


def key_after_in_plain_dict(table_value, previous_key):
    """The key after previous_key in a plain dict (the first key for None), by linear search."""
    all_keys = list(table_value.keys())
    if previous_key is None:
        return all_keys[0] if all_keys else None
    try:
        key_position = all_keys.index(previous_key)
    except ValueError:
        return None
    return all_keys[key_position + 1] if key_position + 1 < len(all_keys) else None


def library_next(context, argument_values):
    """Lua next(t, key) -> the key that follows key in t (the first key for nil); only the
    key is returned (multiple results are not modelled).  O(1) per call for Lua tables
    (LuaTable.key_after keeps the key order); plain dicts fall back to a linear search."""
    if not argument_values or not isinstance(argument_values[0], dict):
        return UNKNOWN
    previous_key = argument_values[1] if len(argument_values) > 1 else None
    if isinstance(argument_values[0], LuaTable):
        return argument_values[0].key_after(previous_key)
    return key_after_in_plain_dict(argument_values[0], previous_key)


def library_select(context, argument_values):
    """Lua select('#', ...) -> number of extra arguments; select(n, ...) -> the n-th of them."""
    if not argument_values:
        return UNKNOWN
    selector = argument_values[0]
    if selector == "#":
        return len(argument_values) - 1
    if is_lua_number(selector):
        return argument_values[int(selector)] if int(selector) < len(argument_values) else None
    return UNKNOWN


def library_setmetatable(context, argument_values):
    """Lua setmetatable(t, mt): attach a metatable (its __index can supply missing keys) and
    return t."""
    if not argument_values:
        return UNKNOWN
    table_value = argument_values[0]
    metatable = argument_values[1] if len(argument_values) > 1 else None
    if isinstance(table_value, LuaTable):
        table_value.metatable = metatable if isinstance(metatable, dict) else None
        context.note_state_change()
    return table_value


def library_getmetatable(context, argument_values):
    """Lua getmetatable(t): the metatable set on table t (by setmetatable), or nil when it has none
    or t is not a table."""
    if not argument_values:
        return UNKNOWN
    return argument_values[0].metatable if isinstance(argument_values[0], LuaTable) else None


def library_rawget(context, argument_values):
    """Lua rawget(t, k): the value stored at t[k] without consulting the metatable's __index (nil
    when the key is missing)."""
    if len(argument_values) > 1 and isinstance(argument_values[0], dict):
        return argument_values[0].get(normalise_table_key(argument_values[1]))
    return UNKNOWN


def library_rawset(context, argument_values):
    """Lua rawset(t, k, v): store without consulting the metatable; returns t."""
    if len(argument_values) > 2 and isinstance(argument_values[0], dict):
        argument_values[0][normalise_table_key(argument_values[1])] = argument_values[2]
        context.note_state_change()
        return argument_values[0]
    return UNKNOWN


def library_unpack(context, argument_values):
    """unpack(t) -> first element only (multiple results are not modelled)."""
    if argument_values and isinstance(argument_values[0], dict):
        return argument_values[0].get(1)
    return UNKNOWN


def library_table_insert(context, argument_values):
    """Lua table.insert(t, v) appends v; table.insert(t, pos, v) inserts v at pos and moves
    later entries up."""
    if len(argument_values) == 2 and isinstance(argument_values[0], dict):
        table_value = argument_values[0]
        table_value[lua_table_length(table_value) + 1] = argument_values[1]
        context.note_state_change()
    elif len(argument_values) >= 3 and isinstance(argument_values[0], dict) and is_lua_number(argument_values[1]):
        table_value, insert_position, inserted_value = argument_values[0], int(argument_values[1]), argument_values[2]
        for moved_position in range(lua_table_length(table_value), insert_position - 1, -1):
            table_value[moved_position + 1] = table_value[moved_position]
        table_value[insert_position] = inserted_value
        context.note_state_change()
    return None


def library_table_concat(context, argument_values):
    """Lua table.concat(t [, separator]): the array part of t joined into one text (UNKNOWN if
    an entry is not text or a number)."""
    if not argument_values or not isinstance(argument_values[0], dict):
        return UNKNOWN
    table_value = argument_values[0]
    separator = argument_values[1] if len(argument_values) > 1 and isinstance(argument_values[1], str) else ""
    pieces = [table_value[position] for position in range(1, lua_table_length(table_value) + 1)]
    if not all(isinstance(piece, str) or is_lua_number(piece) for piece in pieces):
        return UNKNOWN
    return separator.join(lua_value_to_text(piece) for piece in pieces)


def format_one_lua_value(flags, conversion, value):
    """One string.format conversion of value; UNKNOWN when value cannot be converted."""
    if conversion in "diouxXc":
        if not is_lua_number(value):
            return UNKNOWN
        return ("%" + flags + ("d" if conversion in "iu" else conversion)) % int(value)
    if conversion in "eEfgG":
        if not is_lua_number(value):
            return UNKNOWN
        return ("%" + flags + conversion) % value
    if not (isinstance(value, (str, bool)) or is_lua_number(value) or value is None):
        return UNKNOWN
    text = lua_scalar_text(value)
    return ("%" + flags + "s") % text if conversion == "s" else '"' + text + '"'


def lua_scalar_text(value):
    """A string, number, boolean or nil as Lua prints it."""
    if value is None:
        return "nil"
    if isinstance(value, bool):
        return "true" if value else "false"
    return lua_value_to_text(value)


def library_string_format(context, argument_values):
    """Lua string.format: fills %d %i %u %o %x %X %c %e %f %g %s %q and %% in the format text with
    the arguments, converting each the way Lua does; UNKNOWN when the format or an argument
    cannot be known."""
    if not argument_values or not isinstance(argument_values[0], str):
        return UNKNOWN
    format_text, format_arguments = argument_values[0], argument_values[1:]
    output_pieces, argument_position, text_position = [], 0, 0
    for specifier in re.finditer(r"%([-+ #0]*\d*(?:\.\d+)?)([diouxXeEfgGcsq%])", format_text):
        output_pieces.append(format_text[text_position:specifier.start()])
        text_position = specifier.end()
        flags, conversion = specifier.group(1), specifier.group(2)
        if conversion == "%":
            output_pieces.append("%")
            continue
        if argument_position >= len(format_arguments) or format_arguments[argument_position] is UNKNOWN:
            return UNKNOWN
        value = format_arguments[argument_position]
        argument_position += 1
        converted_text = format_one_lua_value(flags, conversion, value)
        if converted_text is UNKNOWN:
            return UNKNOWN
        output_pieces.append(converted_text)
    output_pieces.append(format_text[text_position:])
    return "".join(output_pieces)


def library_string_sub(context, argument_values):
    """Lua string.sub(s, i [, j]): the part of s from position i to j (1-based, negative counts
    from the end)."""
    if not argument_values or not isinstance(argument_values[0], str):
        return UNKNOWN
    text = argument_values[0]
    first = argument_values[1] if len(argument_values) > 1 else 1
    last = argument_values[2] if len(argument_values) > 2 else -1
    if not (is_lua_number(first) and is_lua_number(last)):
        return UNKNOWN
    text_length, first, last = len(text), int(first), int(last)
    first = text_length + first + 1 if first < 0 else max(first, 1)
    last = text_length + last + 1 if last < 0 else min(last, text_length)
    return text[first - 1:last] if first <= last else ""


def make_number_function(python_function):
    """Wrap a Python math function as a Lua library function that only runs when every argument is
    a number (math.floor, math.max ...); any other argument gives UNKNOWN instead of an error."""
    def library_number_function(context, argument_values):
        """Run the wrapped math function when every argument is a number, else UNKNOWN."""
        if argument_values and all(is_lua_number(value) for value in argument_values):
            return python_function(*argument_values)
        return UNKNOWN
    return library_number_function


def make_string_function(python_function):
    """Wrap a Python string function so it only runs on a string first argument."""
    def library_string_function(context, argument_values):
        """Run the wrapped string function when the first argument is text, else UNKNOWN."""
        if argument_values and isinstance(argument_values[0], str) and UNKNOWN not in argument_values:
            return python_function(*argument_values)
        return UNKNOWN
    return library_string_function


LUA_STANDARD_LIBRARY = {
    "tostring": library_tostring,
    "tonumber": library_tonumber,
    "type": lambda context, argument_values: lua_type_name(argument_values[0]) if argument_values else UNKNOWN,
    "pairs": library_pairs,
    "ipairs": library_ipairs,
    "next": library_next,
    "select": library_select,
    "unpack": library_unpack,
    "setmetatable": library_setmetatable,
    "getmetatable": library_getmetatable,
    "rawget": library_rawget,
    "rawset": library_rawset,
    "assert": lambda context, argument_values: argument_values[0] if argument_values else UNKNOWN,
    "print": lambda context, argument_values: None,
    "error": lambda context, argument_values: None,        # keep going (e.g. >1000 commands)
    "table.insert": library_table_insert,
    "table.concat": library_table_concat,
    "table.unpack": library_unpack,
    "table.getn": lambda context, argument_values: lua_table_length(argument_values[0])
    if argument_values and isinstance(argument_values[0], dict) else UNKNOWN,
    "math.floor": make_number_function(math.floor),
    "math.ceil": make_number_function(math.ceil),
    "math.abs": make_number_function(abs),
    "math.max": make_number_function(max),
    "math.min": make_number_function(min),
    "math.fmod": make_number_function(math.fmod),
    "string.format": library_string_format,
    "string.sub": library_string_sub,
    "string.upper": make_string_function(lambda text, *unused: text.upper()),
    "string.lower": make_string_function(lambda text, *unused: text.lower()),
    "string.len": make_string_function(lambda text, *unused: len(text)),
    "string.rep": make_string_function(
        lambda text, count=1, *unused: text * int(count) if is_lua_number(count) else UNKNOWN),
}


def call_builtin_function(context, builtin_function, argument_values):
    """Run a library function; any Python error while doing so gives UNKNOWN instead of
    stopping the generation."""
    try:
        return builtin_function.python_function(context, argument_values)
    except (TypeError, ValueError, KeyError, IndexError, OverflowError, AttributeError):
        return UNKNOWN


# Finding and reading Lua files
def read_lua_file_text(file_path):
    """Read a Lua file as text: UTF-8 (with or without a byte-order mark), falling back to
    Latin-1 for older files."""
    with open(file_path, "rb") as lua_file:
        raw_bytes = lua_file.read()
    try:
        return raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw_bytes.decode("latin-1")


class LuaFileLocator:
    """Every .lua file under the chosen folder, for resolving dofile() paths such as
    LockOn_Options.script_path .. "devices.lua"   or   folder .. "../../../Cockpit/devices.lua"."""

    def __init__(self, lua_file_paths):
        """Index every .lua file three ways - absolute path, lower-case path with forward
        slashes, and by file name - so dofile() paths can be found with dictionary lookups."""
        self.absolute_paths = [os.path.abspath(path) for path in lua_file_paths]
        self.lowercase_slash_paths = [(path.replace("\\", "/").lower(), path) for path in self.absolute_paths]
        self.paths_by_file_name = {}
        for path in self.absolute_paths:
            self.paths_by_file_name.setdefault(os.path.basename(path).lower(), []).append(path)

    @staticmethod
    def shared_folder_length(first_path, second_path):
        """Length of the folder path two files have in common (0 when they are on different
        drives); larger means closer together."""
        try:
            return len(os.path.commonpath([first_path, second_path]))
        except ValueError:
            return 0

    def find_file(self, relative_path_text, including_file_path):
        """Tries, in order: next to the including file (with and without the given folders),
        any file whose path ends with the given path, any file with the same file name.
        When several match, the one closest to the including file wins."""
        path_parts = [part for part in relative_path_text.replace("\\", "/").split("/") if part not in ("", ".")]
        if not path_parts:
            return None
        including_folder = os.path.dirname(including_file_path)
        for candidate_path in (os.path.join(including_folder, *path_parts),
                               os.path.join(including_folder, path_parts[-1])):
            if os.path.isfile(candidate_path):
                return os.path.abspath(candidate_path)
        wanted_ending = "/" + "/".join(path_parts).lower()
        matching_paths = [path for lowered, path in self.lowercase_slash_paths if lowered.endswith(wanted_ending)]
        if not matching_paths:
            matching_paths = self.paths_by_file_name.get(path_parts[-1].lower(), [])
        if not matching_paths:
            return None
        return max(matching_paths, key=lambda path: self.shared_folder_length(path, including_file_path))


class ParsedLuaFile:
    """A file after tokenizing, block matching and parsing (done once per file)."""

    def __init__(self, file_path, source_text, tokens, statements, function_definitions):
        """Keep everything known about one parsed file: path, source text, tokens, top-level
        statements and the functions defined in it."""
        self.file_path = file_path
        self.source_text = source_text
        self.tokens = tokens
        self.statements = statements
        self.function_definitions = function_definitions


# Syntax-tree helpers
def dotted_name(node):
    """devices.RADIO -> "devices.RADIO";  anything that is not a plain name chain -> None."""
    if node.kind == "name":
        return node.name
    if node.kind == "index" and node.key_expression.kind == "string":
        base_name = dotted_name(node.table_expression)
        return f"{base_name}.{node.key_expression.value}" if base_name else None
    return None


def root_variable_name(node):
    """The first name of a variable path (cockpit_args.RADIO_Power_Switch -> "cockpit_args"), used
    to tell which table a reference belongs to; None for anything that is not a plain name
    chain."""
    while node.kind == "index":
        node = node.table_expression
    return node.name if node.kind == "name" else None


def expand_table_argument(node):
    """An argument written as {a, b} counts as the separate values a and b."""
    if node.kind == "table":
        return [value_node for key_node, value_node in node.fields if key_node is None]
    return [node]


SIMPLE_CHILD_ATTRIBUTES = {          # expression kind -> attributes holding its sub-expressions, in order
    "index": ("table_expression", "key_expression"),
    "binary": ("left", "right"),
    "unary": ("operand",),
    "parenthesized": ("inner",),
}


def table_field_nodes(table_node, with_keys):
    """The key (when with_keys) and value expressions of a table constructor's fields."""
    field_nodes = []
    for key_node, value_node in table_node.fields:
        if with_keys and key_node is not None:
            field_nodes.append(key_node)
        field_nodes.append(value_node)
    return field_nodes


def expression_children(node, with_function=True, with_keys=True):
    """The sub-expressions of an expression node, in source order.  with_function: include the
    called function's own expression; with_keys: include the keys of table constructor fields."""
    kind = node.kind
    if kind in SIMPLE_CHILD_ATTRIBUTES:
        return [getattr(node, attribute_name) for attribute_name in SIMPLE_CHILD_ATTRIBUTES[kind]]
    if kind == "call":
        return ([node.function_expression] if with_function else []) + list(node.arguments)
    if kind == "table":
        return table_field_nodes(node, with_keys)
    return []


def names_in_expression(node, collected_names=None):
    """Every variable name used in an expression, in source order and each once - used to find
    which parameters an element function passes on and which tables it reads."""
    if collected_names is None:
        collected_names = []
    if node.kind == "name":
        collected_names.append(node.name)
    for child_node in expression_children(node):
        names_in_expression(child_node, collected_names)
    return collected_names


def split_variable_path(variable_path):
    """'per_device_commands.GEAR["A B"][3].X' -> ['per_device_commands', 'GEAR', 'A B', 3, 'X']"""
    path_segments = []
    for segment_match in re.finditer(r"([A-Za-z_]\w*)|\[([^\]]*)\]", variable_path):
        if segment_match.group(1):
            path_segments.append(segment_match.group(1))
            continue
        bracket_text = segment_match.group(2)
        if re.fullmatch(r"-?\d+", bracket_text):
            path_segments.append(int(bracket_text))
        elif len(bracket_text) >= 2 and bracket_text[0] == bracket_text[-1] and bracket_text[0] in "'\"":
            path_segments.append(bracket_text[1:-1])
        else:
            path_segments.append(bracket_text)
    return path_segments


def parameter_role_from_name(parameter_name):
    """Last resort when a function body does not show what a parameter is:
    hint_ -> hint, device_ -> device, command1_ -> command, arg_ -> arg (arg_val / arg_lim are not)."""
    lowered_name = parameter_name.lower().strip("_")
    if "hint" in lowered_name:
        return "hint"
    if lowered_name.startswith("dev"):
        return "device"
    if "command" in lowered_name or "cmd" in lowered_name or lowered_name.startswith("action"):
        return "command"
    if re.fullmatch(r"arg(ument)?_?\d*", lowered_name):
        return "arg"
    return None


NOT_GIVEN = object()   # marker for "no scope given" in lookup_variable()


NOT_RECORDED = object()  # marker for "no remembered value" in TableRowBuilder.evaluated_value()


LITERAL_NODE_KINDS = frozenset(("number", "string", "constant"))   # values that never change


class ParameterRoleFinder:
    """Walks the body of one Lua element function and records which of its parameters play which
    role (hint / device / command / arg / name), as described in
    LuaExecutionContext.analyze_parameter_roles.  The first role found for a parameter wins."""

    def __init__(self, execution_context, definition, lookup_scope):
        self.execution_context = execution_context
        self.definition = definition
        self.lookup_scope = lookup_scope
        self.parameter_positions = {name: position for position, name in enumerate(definition.parameter_names)
                                    if name != "..."}
        self.found_roles = {}                    # parameter position -> role

    def run(self):
        """Walk the whole function body; returns {parameter position: role}."""
        try:
            self.visit_statements(self.definition.body_statements)
        except RecursionError:
            pass
        return self.found_roles

    def claim_parameters(self, expression_node, role):
        """Give every parameter used in the expression the role (the first role found wins)."""
        for used_name in names_in_expression(expression_node):
            if used_name in self.parameter_positions:
                self.found_roles.setdefault(self.parameter_positions[used_name], role)

    # ---- expressions
    def visit_expression(self, node):
        """Look through an expression for role-revealing table fields and for calls that pass
        parameters on to other element functions."""
        handler = self.EXPRESSION_HANDLERS.get(node.kind)
        if handler is not None:
            handler(self, node)

    def visit_table(self, node):
        """Look at the fields of a table constructor; fields named like element fields claim parameter roles."""
        name_keyed_positions = set(node.name_keyed_field_positions)
        for field_position, (key_node, value_node) in enumerate(node.fields):
            if field_position in name_keyed_positions and key_node.value in ELEMENT_FIELD_ROLES:
                self.claim_parameters(value_node, ELEMENT_FIELD_ROLES[key_node.value])
            if key_node is not None:
                self.visit_expression(key_node)
            self.visit_expression(value_node)

    def visit_call(self, node):
        """Look at a call: roles the callee gives its parameters, then the callee and its arguments."""
        if node.function_expression.kind == "name" and node.method_name is None:
            self.take_roles_from_callee(node)
        self.visit_expression(node.function_expression)
        for argument_node in node.arguments:
            self.visit_expression(argument_node)

    def take_roles_from_callee(self, call_node):
        """A parameter passed straight on to another element function takes the role that
        function gives that argument position."""
        callee_value = self.execution_context.lookup_variable(call_node.function_expression.name, self.lookup_scope)
        if not isinstance(callee_value, LuaFunction) or callee_value.definition is self.definition:
            return
        callee_roles = self.execution_context.analyze_parameter_roles(callee_value.definition)
        for argument_position, argument_node in enumerate(call_node.arguments):
            passes_parameter_on = (argument_position in callee_roles and argument_node.kind == "name"
                                   and argument_node.name in self.parameter_positions)
            if passes_parameter_on:
                self.found_roles.setdefault(self.parameter_positions[argument_node.name],
                                            callee_roles[argument_position])

    def visit_index(self, node):
        """Look at the table and the key of an index expression."""
        self.visit_expression(node.table_expression)
        self.visit_expression(node.key_expression)

    def visit_binary(self, node):
        """Look at both operands of a binary expression."""
        self.visit_expression(node.left)
        self.visit_expression(node.right)

    def visit_unary(self, node):
        """Look at the operand of a unary expression."""
        self.visit_expression(node.operand)

    def visit_parenthesized(self, node):
        """Look at the expression inside parentheses."""
        self.visit_expression(node.inner)

    def visit_function_expression(self, node):
        """Look at the body of an anonymous function."""
        self.visit_statements(node.definition.body_statements)

    EXPRESSION_HANDLERS = {
        "table": visit_table, "call": visit_call, "index": visit_index, "binary": visit_binary,
        "unary": visit_unary, "parenthesized": visit_parenthesized, "function": visit_function_expression,
    }

    # ---- statements
    def visit_statements(self, statements):
        """Look through statements (and nested blocks / functions) in source order."""
        for statement in statements:
            handler = self.STATEMENT_HANDLERS.get(statement.kind)
            if handler is not None:
                handler(self, statement)

    def visit_assignment(self, statement):
        """Look at an assignment: roles read from assigned fields, then every assigned value."""
        for target_position, target_node in enumerate(statement.targets):
            value_node = statement.values[target_position] if target_position < len(statement.values) else None
            if target_node.kind == "index":
                self.read_roles_from_assigned_field(target_node, value_node)
                self.visit_expression(target_node)
        for value_node in statement.values:
            self.visit_expression(value_node)

    def read_roles_from_assigned_field(self, target_node, value_node):
        """`something.hint = x` gives x's parameters that role; `elements[x] = ...` names x."""
        key_node = target_node.key_expression
        if (target_node.key_written_as_name and key_node.value in ELEMENT_FIELD_ROLES
                and value_node is not None):
            self.claim_parameters(value_node, ELEMENT_FIELD_ROLES[key_node.value])
        is_elements_table = (target_node.table_expression.kind == "name"
                             and target_node.table_expression.name == "elements")
        if is_elements_table and key_node.kind == "name" and key_node.name in self.parameter_positions:
            self.found_roles.setdefault(self.parameter_positions[key_node.name], "name")

    def visit_call_statement(self, statement):
        """Look at the call of a call statement."""
        self.visit_expression(statement.expression)

    def visit_function_statement(self, statement):
        """Look at the body of a function statement."""
        self.visit_statements(statement.definition.body_statements)

    def visit_if(self, statement):
        """Look at the conditions and branches of an if statement."""
        for condition, branch_statements in statement.branches:
            if condition is not None:
                self.visit_expression(condition)
            self.visit_statements(branch_statements)

    def visit_condition_loop(self, statement):
        """Look at the condition and body of a while or repeat loop."""
        self.visit_expression(statement.condition)
        self.visit_statements(statement.body)

    def visit_numeric_for(self, statement):
        """Look at the bounds and body of a numeric for loop."""
        for bound_node in (statement.start_expression, statement.stop_expression, statement.step_expression):
            if bound_node is not None:
                self.visit_expression(bound_node)
        self.visit_statements(statement.body)

    def visit_generic_for(self, statement):
        """Look at the iterator expressions and body of a generic for loop."""
        for iterator_node in statement.iterator_expressions:
            self.visit_expression(iterator_node)
        self.visit_statements(statement.body)

    def visit_block(self, statement):
        """Look at the statements of a do block."""
        self.visit_statements(statement.body)

    def visit_return(self, statement):
        """Look at the returned values of a return statement."""
        for value_node in statement.values:
            self.visit_expression(value_node)

    STATEMENT_HANDLERS = {
        "local": visit_assignment, "assign": visit_assignment, "call": visit_call_statement,
        "local_function": visit_function_statement, "function": visit_function_statement,
        "if": visit_if, "while": visit_condition_loop, "repeat": visit_condition_loop,
        "numeric_for": visit_numeric_for, "generic_for": visit_generic_for, "do": visit_block,
        "return": visit_return,
    }


class ReturnClassFinder:
    """Walks the body of one Lua element function (nested function bodies skipped) and works out
    the class(es) of the element it returns, as described in LuaExecutionContext.analyze_return_classes."""

    BLOCK_STATEMENT_KINDS = ("while", "repeat", "numeric_for", "generic_for", "do")

    def __init__(self, execution_context, definition, lookup_scope):
        self.execution_context = execution_context
        self.definition = definition
        self.lookup_scope = lookup_scope
        self.tables_by_variable = {}             # local name -> table constructor it was given
        self.classes_by_variable = {}            # local name -> class entries set through  name.class = {...}
        self.calls_by_variable = {}              # local name -> call it was given
        self.returned_nodes = []                 # first value of every return statement, in order

    def run(self):
        """The classes of the first return statement that shows any; [] when nothing shows them."""
        try:
            self.collect(self.definition.body_statements)
            return self.first_returned_classes()
        except RecursionError:
            return []

    @staticmethod
    def class_texts(table_node):
        """The entries of a table constructor's  class  field, as written (None without that field)."""
        for key_node, value_node in table_node.fields:
            if key_node is not None and key_node.kind == "string" and key_node.value == "class":
                return [entry_node.raw_text for entry_node in expand_table_argument(value_node)]
        return None

    def collect(self, statements):
        """Collect returned values and what local variables were given, in source order."""
        for statement in statements:
            kind = statement.kind
            if kind in ("local", "assign"):
                self.collect_assignment(statement)
            elif kind == "return":
                self.returned_nodes.extend(statement.values[:1])
            elif kind == "if":
                for _condition, branch_statements in statement.branches:
                    self.collect(branch_statements)
            elif kind in self.BLOCK_STATEMENT_KINDS:
                self.collect(statement.body)

    def collect_assignment(self, statement):
        """Remember the value assigned to each target of an assignment."""
        for target_position, target_node in enumerate(statement.targets):
            value_node = statement.values[target_position] if target_position < len(statement.values) else None
            if value_node is not None:
                self.remember_assignment(target_node, value_node)

    def remember_assignment(self, target_node, value_node):
        """Remember a variable assigned a table or a call, or a class field assigned to a variable, for later class lookups."""
        if target_node.kind == "name" and value_node.kind == "table":
            self.tables_by_variable[target_node.name] = value_node
        elif target_node.kind == "name" and value_node.kind == "call":
            self.calls_by_variable[target_node.name] = value_node
        elif self.is_class_field_target(target_node):
            self.classes_by_variable[target_node.table_expression.name] = \
                [entry_node.raw_text for entry_node in expand_table_argument(value_node)]

    @staticmethod
    def is_class_field_target(target_node):
        """True for the target  name.class  /  name["class"]."""
        return (target_node.kind == "index" and target_node.table_expression.kind == "name"
                and target_node.key_expression.kind == "string"
                and target_node.key_expression.value == "class")

    def first_returned_classes(self):
        """The class texts of the first returned value that has any."""
        found_classes = []
        for returned_node in self.returned_nodes:
            found_classes = self.classes_of_returned(returned_node)
            if found_classes:
                break
        return found_classes

    def classes_of_returned(self, returned_node):
        """The class texts a returned expression stands for (a table, a variable or a call)."""
        if returned_node.kind == "table":
            return self.class_texts(returned_node) or []
        if returned_node.kind == "name":
            return self.classes_of_returned_variable(returned_node.name)
        if returned_node.kind == "call":
            return self.classes_of_call(returned_node)
        return []

    def classes_of_returned_variable(self, variable_name):
        """The classes a returned local variable has: set directly, from its table, or from its call."""
        if self.classes_by_variable.get(variable_name):
            return self.classes_by_variable[variable_name]
        if variable_name in self.tables_by_variable:
            table_classes = self.class_texts(self.tables_by_variable[variable_name])
            if table_classes:
                return table_classes
        if variable_name in self.calls_by_variable:
            return self.classes_of_call(self.calls_by_variable[variable_name]) or []
        return []

    def classes_of_call(self, call_node):
        """The return classes of another element function this one calls by name (e.g. return
        default_button(...)), found by analyzing that function in turn."""
        if call_node.function_expression.kind != "name":
            return []
        callee_value = self.execution_context.lookup_variable(call_node.function_expression.name, self.lookup_scope)
        if isinstance(callee_value, LuaFunction) and callee_value.definition is not self.definition:
            return self.execution_context.analyze_return_classes(callee_value.definition)
        return []


# The Lua interpreter
class LuaExecutionContext:
    """Runs one clickabledata.lua and everything it (and the Input files) pull in.

    Unknown things are never fatal: an unknown value is UNKNOWN, a branch whose condition
    is UNKNOWN is still walked ("uncertain", its 'return' is ignored), a loop whose bounds
    are UNKNOWN runs once.  That way the parts that CAN be known are always found."""

    def __init__(self, search_root_folder, file_locator):
        """Start an empty Lua world for one aircraft: globals with the standard library,
        scopes, caches, the record of numbers defined, and the dispatch tables for
        statements and expressions."""
        self.search_root_folder = search_root_folder
        self.file_locator = file_locator
        self.global_variables = {}
        self.current_scope = None                   # innermost VariableScope (None = only globals)
        self.file_scopes = {}                       # file key -> that file's top-level locals
        self.uncertainty_depth = 0                  # > 0 while running an uncertain branch
        self.call_depth = 0
        self.executed_statement_count = 0
        # The FIRST number each variable was given (as listed where it is defined, e.g. in the
        # cockpit_args table), kept even when a later script or a repeated key changes it.
        self.first_numeric_definitions = {}        # variable path -> (file path, number)
        # Values the Lua ACTUALLY produced for the expressions in a file's top-level code,
        # keyed by (file key, first token, token after the last).  The row builders read
        # these instead of evaluating the expressions again: evaluating a call such as
        # command_counter() a second time would increment the counter again and give the
        # wrong number (and shift every later one).  Only expressions evaluated outside
        # function calls are kept (call_depth 0); literals are not kept (they never change).
        self.top_level_values = {}
        self.recording_file_key = None             # the file whose top-level code is running
        self.state_version = 0                      # changes whenever a table / outer variable changes
        self.index_lookup_cache = {}                # (table id, key) -> (state_version, value)
        self.visited_file_keys = set()
        self.file_stack = []                        # files currently running (dofile nesting)
        self.parsed_files = {}                      # file key -> ParsedLuaFile
        self.function_definitions = []              # every function in every parsed file
        self.processed_file_paths = []
        self.numeric_definitions = {}               # variable path -> (file path, number)
        self.shadowed_numeric_definitions = []      # [(path, file path, number)] overwritten duplicates
        self.element_arg_references = set()         # variable paths used as element args
        self.element_command_references = set()     # variable paths used as element commands
        self.input_file_keys = set()
        self.partial_path_endings = {}              # variable -> known end of a dofile path
        self.unmapped_function_names = set()
        self.warnings = []
        self.step_limit_reported = False
        self.install_standard_library()
        self.statement_executors = {
            "local": self.execute_local, "assign": self.execute_assign, "call": self.execute_call,
            "local_function": self.execute_local_function, "function": self.execute_function,
            "if": self.execute_if, "while": self.execute_while, "numeric_for": self.execute_numeric_for,
            "generic_for": self.execute_generic_for, "repeat": self.execute_repeat, "do": self.execute_do,
            "return": self.execute_return, "break": self.execute_break,
        }
        self.expression_evaluators = {
            "number": self.evaluate_literal, "string": self.evaluate_literal, "constant": self.evaluate_literal,
            "name": self.evaluate_name, "parenthesized": self.evaluate_parenthesized,
            "index": self.evaluate_index, "call": self.evaluate_call, "table": self.evaluate_table,
            "function": self.evaluate_function, "vararg": self.evaluate_vararg,
            "unary": self.evaluate_unary, "binary": self.evaluate_binary,
        }

    # ---- general helpers
    def relative_path(self, file_path):
        """A file's path relative to the chosen folder (e.g. Cockpit/Scripts/devices.lua), so
        messages and the Source tab stay short; the full path when it is on another drive."""
        try:
            return os.path.relpath(file_path, self.search_root_folder)
        except ValueError:
            return file_path

    @staticmethod
    def file_key(file_path):
        """Key identifying a file regardless of how its path is written (absolute, case-
        normalised on Windows)."""
        return os.path.normcase(os.path.abspath(file_path))

    def install_standard_library(self):
        """Put _VERSION and every LUA_STANDARD_LIBRARY function into the globals (dotted names
        go into library tables such as string / table / math)."""
        self.global_variables["_VERSION"] = "Lua 5.1"          # DCS runs Lua 5.1
        for library_name, python_function in LUA_STANDARD_LIBRARY.items():
            name_parts = library_name.split(".")
            builtin_function = BuiltinFunction(library_name, python_function)
            if len(name_parts) == 1:
                self.global_variables[library_name] = builtin_function
            else:
                library_table = self.global_variables.setdefault(name_parts[0], LuaTable())
                library_table[name_parts[1]] = builtin_function

    def note_state_change(self):
        """Called whenever a table or an outer variable changes: increases state_version, which
        makes every cached metatable __index result stale, so lookups after a change are worked
        out again."""
        self.state_version += 1

    # ---- variables
    def lookup_variable(self, variable_name, starting_scope=NOT_GIVEN):
        """Value of a variable: the nearest local with that name (starting at starting_scope),
        else the global, else UNKNOWN."""
        scope = self.current_scope if starting_scope is NOT_GIVEN else starting_scope
        while scope is not None:
            if variable_name in scope.variables:
                return scope.variables[variable_name]
            scope = scope.parent_scope
        return self.global_variables.get(variable_name, UNKNOWN)

    def assign_variable(self, variable_name, value):
        """Assign to the nearest local with that name, else to the global."""
        scope = self.current_scope
        inside_current_call = True
        while scope is not None:
            if variable_name in scope.variables:
                scope.variables[variable_name] = value
                if self.call_depth == 0 or not inside_current_call:
                    self.note_state_change()
                return
            if scope.is_function_scope:
                inside_current_call = False
            scope = scope.parent_scope
        self.global_variables[variable_name] = value
        self.note_state_change()

    def declare_local(self, variable_name, value):
        """Create a local variable in the current scope (a global when there is no scope)."""
        if self.current_scope is None:
            self.global_variables[variable_name] = value
            self.note_state_change()
        else:
            self.current_scope.variables[variable_name] = value
            if self.call_depth == 0:
                self.note_state_change()

    def current_variable_arguments(self):
        """The '...' values of the innermost function call, or None outside such a call."""
        scope = self.current_scope
        while scope is not None:
            if scope.variable_arguments is not None:
                return scope.variable_arguments
            scope = scope.parent_scope
        return None

    def is_function_local(self, variable_name):
        """True when the variable belongs to a function call (a temporary)."""
        scope = self.current_scope
        while scope is not None:
            if variable_name in scope.variables:
                while scope is not None:
                    if scope.is_function_scope:
                        return True
                    scope = scope.parent_scope
                return False
            scope = scope.parent_scope
        return False

    def set_variable_path(self, name_parts, value):
        """Store a value at a dotted path (function a.b.c() ... end stores the function at a.b.c):
        walks the existing tables a, a.b and sets the last field; nothing is stored when a table
        on the way does not exist."""
        if len(name_parts) == 1:
            self.assign_variable(name_parts[0], value)
            return
        container = self.lookup_variable(name_parts[0])
        for name_part in name_parts[1:-1]:
            container = container.get(name_part) if isinstance(container, dict) else None
        if isinstance(container, dict):
            container[name_parts[-1]] = value
            self.note_state_change()

    # ---- files
    def get_parsed_file(self, file_path):
        """Tokenize, block-match and parse a file once; later calls return the cached result."""
        key = self.file_key(file_path)
        parsed_file = self.parsed_files.get(key)
        if parsed_file is None:
            source_text = read_lua_file_text(file_path)
            tokens = tokenize_lua_source(source_text)
            block_end_index, if_branch_indices = match_lua_blocks(tokens)
            file_function_definitions = []
            parser = LuaSyntaxParser(tokens, source_text, file_path, block_end_index, if_branch_indices,
                                     file_function_definitions)
            statements = parser.parse_chunk()
            parsed_file = ParsedLuaFile(file_path, source_text, tokens, statements, file_function_definitions)
            parsed_file.block_end_index = block_end_index
            parsed_file.if_branch_indices = if_branch_indices
            self.parsed_files[key] = parsed_file
            self.function_definitions.extend(file_function_definitions)
        return parsed_file

    def run_lua_file(self, file_path):
        """Run a file once, like dofile: parse it (cached in parsed_files), run its statements in a
        fresh file scope with recording of top-level values switched on, and return what the
        file returns. A file already run is not run again, so dofile chains and repeated
        includes cost one run each."""
        file_path = os.path.abspath(file_path)
        key = self.file_key(file_path)
        if key in self.visited_file_keys or len(self.file_stack) > 40:
            return None
        self.visited_file_keys.add(key)
        try:
            parsed_file = self.get_parsed_file(file_path)
        except OSError as read_error:
            self.warnings.append(f"Could not read {self.relative_path(file_path)}: {read_error}")
            return None
        self.processed_file_paths.append(file_path)
        self.file_stack.append(file_path)
        saved_scope, saved_uncertainty, saved_call_depth = self.current_scope, self.uncertainty_depth, self.call_depth
        saved_recording_file_key = self.recording_file_key
        self.recording_file_key = key                  # remember this file's top-level values
        self.current_scope = VariableScope(None)
        self.file_scopes[key] = self.current_scope
        self.uncertainty_depth = 0
        returned_value = None
        try:
            self.execute_block(parsed_file.statements)
        except ReturnSignal as return_signal:
            returned_value = return_signal.returned_values[0] if return_signal.returned_values else None
        except BreakSignal:
            pass
        except RecursionError:
            self.warnings.append(f"{self.relative_path(file_path)} is nested too deeply to process completely.")
        finally:
            self.current_scope, self.uncertainty_depth, self.call_depth = saved_scope, saved_uncertainty, saved_call_depth
            self.recording_file_key = saved_recording_file_key
            self.file_stack.pop()
        return returned_value

    def include_file(self, path_argument_node):
        """dofile(...): work out the file from the literal part of the path and run it."""
        relative_path_text = self.literal_path_ending(path_argument_node)
        including_file = self.file_stack[-1] if self.file_stack else self.search_root_folder
        if not relative_path_text:
            self.warnings.append(f"Could not work out the dofile() path '{path_argument_node.raw_text}' "
                                 f"in {self.relative_path(including_file)}")
            return UNKNOWN
        target_path = self.file_locator.find_file(relative_path_text, including_file)
        if target_path:
            return self.run_lua_file(target_path)
        self.warnings.append(f"Included file '{relative_path_text}' not found "
                             f"(from {self.relative_path(including_file)})")
        return UNKNOWN

    def literal_path_ending(self, node):
        """The known part of a dofile path:
             LockOn_Options.script_path .. "devices.lua"          -> "devices.lua"
             cockpit .. "devices.lua" (cockpit = folder .. "../../../Cockpit/")
                                                                  -> "../../../Cockpit/devices.lua" """
        value = self.evaluate(node)
        if isinstance(value, str):
            return value
        if node.kind == "string":
            return node.value
        if node.kind == "binary" and node.operator == "..":
            return self.concatenated_path_ending(node)
        if node.kind == "parenthesized":
            return self.literal_path_ending(node.inner)
        if node.kind == "name":
            return self.partial_path_endings.get(node.name)
        return None

    def concatenated_path_ending(self, node):
        """The known end of  left .. right  (None when the right part is not known)."""
        right_ending = self.literal_path_ending(node.right)
        if right_ending is None:
            return None
        left_value = self.evaluate(node.left)
        if isinstance(left_value, str):
            return left_value + right_ending
        left_ending = self.literal_path_ending(node.left)
        return (left_ending + right_ending) if left_ending else right_ending

    # ---- statements
    def execute_block(self, statements):
        """Run statements one by one through the statement dispatch table."""
        statement_executors = self.statement_executors
        for statement in statements:
            self.executed_statement_count += 1
            statement_executors[statement.kind](statement)

    def execute_in_new_scope(self, statements, scope=None):
        """Run statements inside a fresh block scope (or the given one), restoring the previous
        scope afterwards."""
        saved_scope = self.current_scope
        self.current_scope = scope if scope is not None else VariableScope(saved_scope)
        try:
            self.execute_block(statements)
        finally:
            self.current_scope = saved_scope

    def execute_uncertain(self, statements, scope=None):
        """Run code whose condition is unknown: everything it defines is still recorded,
        but a 'return' inside it does not end the function."""
        self.uncertainty_depth += 1
        try:
            self.execute_in_new_scope(statements, scope)
        finally:
            self.uncertainty_depth -= 1

    def execute_local(self, statement):
        """local a, b = ...: evaluates the right-hand side first, then declares each name as a
        local of the current scope (assign_targets), so later code in the block sees the new
        values."""
        self.assign_targets(statement.targets, statement.values, is_local=True)

    def execute_assign(self, statement):
        """a, b.c, d[e] = ...: evaluates the right-hand side first (as Lua does), then stores into
        each target - a variable, or a table field / index - through assign_targets."""
        self.assign_targets(statement.targets, statement.values)

    def execute_call(self, statement):
        """A call used as a statement, e.g. dofile(...) or table.insert(...)."""
        self.evaluate(statement.expression)

    def create_closure(self, definition):
        """Make a LuaFunction for a definition, capturing the current scope (the first scope is
        also remembered for role analysis)."""
        if definition.first_closure_scope is None:
            definition.first_closure_scope = self.current_scope if self.current_scope is not None else NOT_GIVEN
        return LuaFunction(definition, self.current_scope)

    def execute_local_function(self, statement):
        """local function name(...) - declared first so the function can call itself."""
        self.declare_local(statement.name, None)                   # visible inside itself (recursion)
        self.declare_local(statement.name, self.create_closure(statement.definition))

    def execute_function(self, statement):
        """function a.b.c(...) ... end: makes a closure of the definition (create_closure) and
        stores it at that path with set_variable_path, creating nothing that does not already
        exist."""
        self.set_variable_path(statement.name_parts, self.create_closure(statement.definition))

    def execute_if(self, statement):
        """Run the first branch whose condition is true; a branch whose condition is UNKNOWN is
        run as uncertain, and so are later branches."""
        earlier_condition_unknown = False
        for condition, branch_statements in statement.branches:
            if condition is None:                                  # else
                self.run_branch(branch_statements, earlier_condition_unknown)
                return
            condition_value = self.evaluate(condition)
            if condition_value is UNKNOWN:
                earlier_condition_unknown = True
                self.execute_uncertain(branch_statements)
            elif is_lua_truthy(condition_value):
                self.run_branch(branch_statements, earlier_condition_unknown)
                return

    def run_branch(self, branch_statements, uncertain):
        """Run a branch that is taken; uncertain when an earlier condition was UNKNOWN."""
        if uncertain:
            self.execute_uncertain(branch_statements)
        else:
            self.execute_in_new_scope(branch_statements)

    def execute_while(self, statement):
        """Loop while the condition is true (at most MAX_LOOP_ITERATIONS); an UNKNOWN condition
        runs the body once as uncertain."""
        for iteration_number in range(MAX_LOOP_ITERATIONS):
            condition_value = self.evaluate(statement.condition)
            if condition_value is UNKNOWN:
                if iteration_number == 0:
                    self.execute_uncertain_once(statement.body)
                return
            if not is_lua_truthy(condition_value):
                return
            try:
                self.execute_in_new_scope(statement.body)
            except BreakSignal:
                return

    def execute_uncertain_once(self, body_statements, loop_scope=None):
        """Run a loop body once as uncertain; a 'break' just ends it."""
        try:
            self.execute_uncertain(body_statements, loop_scope)
        except BreakSignal:
            pass

    def execute_numeric_for(self, statement):
        """for i = start, stop, step: runs for real when the bounds are numbers (up to
        MAX_LOOP_ITERATIONS), otherwise once as uncertain with i UNKNOWN."""
        start_value = self.evaluate(statement.start_expression)
        stop_value = self.evaluate(statement.stop_expression) if statement.stop_expression else UNKNOWN
        step_value = self.evaluate(statement.step_expression) if statement.step_expression else 1
        iteration_count = self.numeric_for_iteration_count(start_value, stop_value, step_value)
        if iteration_count is None:                                # unknown bounds: walk the body once
            loop_scope = VariableScope(self.current_scope)
            loop_scope.variables[statement.variable_name] = UNKNOWN
            self.execute_uncertain_once(statement.body, loop_scope)
            return
        for iteration_number in range(iteration_count):
            loop_scope = VariableScope(self.current_scope)
            loop_scope.variables[statement.variable_name] = start_value + iteration_number * step_value
            try:
                self.execute_in_new_scope(statement.body, loop_scope)
            except BreakSignal:
                return

    @staticmethod
    def numeric_for_iteration_count(start_value, stop_value, step_value):
        """How many times a numeric for runs, or None when a bound is unknown or the count
        exceeds MAX_LOOP_ITERATIONS."""
        if not (is_lua_number(start_value) and is_lua_number(stop_value) and is_lua_number(step_value)
                and step_value != 0):
            return None
        iteration_count = max(0, math.floor((stop_value - start_value) / step_value) + 1)
        return None if iteration_count > MAX_LOOP_ITERATIONS else iteration_count

    def execute_generic_for(self, statement):
        """for k, v in pairs(t) / ipairs(t): one pass per item; an unknown iterator runs the
        body once as uncertain."""
        iterator_value = self.evaluate(statement.iterator_expressions[0]) if statement.iterator_expressions else UNKNOWN
        if isinstance(iterator_value, PairsIteration):
            self.run_pairs_iteration(statement, iterator_value)
            return
        loop_scope = VariableScope(self.current_scope)
        for variable_name in statement.variable_names:
            loop_scope.variables[variable_name] = UNKNOWN
        self.execute_uncertain_once(statement.body, loop_scope)

    def run_pairs_iteration(self, statement, pairs_iteration):
        """Run the loop body once per item (at most MAX_LOOP_ITERATIONS); 'break' stops it."""
        for item in pairs_iteration.items[:MAX_LOOP_ITERATIONS]:
            loop_scope = VariableScope(self.current_scope)
            for position, variable_name in enumerate(statement.variable_names):
                loop_scope.variables[variable_name] = item[position] if position < len(item) else None
            try:
                self.execute_in_new_scope(statement.body, loop_scope)
            except BreakSignal:
                return

    def execute_repeat(self, statement):
        """repeat ... until condition (the condition can see the body's locals)."""
        for iteration_number in range(MAX_LOOP_ITERATIONS):
            saved_scope = self.current_scope
            self.current_scope = VariableScope(saved_scope)          # 'until' sees the body's locals
            try:
                try:
                    self.execute_block(statement.body)
                except BreakSignal:
                    return
                condition_value = self.evaluate(statement.condition)
            finally:
                self.current_scope = saved_scope
            if condition_value is UNKNOWN or is_lua_truthy(condition_value):
                return

    def execute_do(self, statement):
        """do ... end: runs the statements in a new block scope (execute_in_new_scope), so locals
        declared inside are gone afterwards, as in Lua."""
        self.execute_in_new_scope(statement.body)

    def execute_return(self, statement):
        """return values - ends the function, unless we are inside uncertain code."""
        returned_values = [self.evaluate(value_node) for value_node in statement.values]
        if self.uncertainty_depth == 0:
            raise ReturnSignal(returned_values)

    def execute_break(self, statement):
        """break: leaves the innermost loop by raising BreakSignal, which the loop executors catch."""
        raise BreakSignal()

    # ---- assignment
    def assign_targets(self, target_nodes, value_nodes, is_local=False):
        """Evaluate the right-hand side first (like Lua), then store into each target; also
        remembers the literal end of partial dofile paths."""
        values = [self.evaluate(value_node) for value_node in value_nodes]   # right side first, like Lua
        for position, target_node in enumerate(target_nodes):
            value_node = value_nodes[position] if position < len(value_nodes) else None
            value = values[position] if position < len(values) else None
            self.store_value(target_node, value, is_local)
            if target_node.kind == "name":
                self.remember_partial_path(target_node.name, value, value_node)

    def remember_partial_path(self, variable_name, value, value_node):
        """Remember the literal end of a partial dofile path ("dir" .. unknown) assigned to a variable."""
        path_ending = None
        if value is UNKNOWN and value_node is not None and value_node.kind == "binary" \
                and value_node.operator == "..":
            path_ending = self.literal_path_ending(value_node)
        if path_ending:
            self.partial_path_endings[variable_name] = path_ending
        else:
            self.partial_path_endings.pop(variable_name, None)

    def store_value(self, target_node, value, is_local=False):
        """Store one value into a variable or table field, and record the numbers it defines
        (for arg / command rows) unless the variable belongs to a function call."""
        if isinstance(value, LuaFunction) and value.definition.name is None:
            value.definition.name = dotted_name(target_node) or target_node.raw_text
        if target_node.kind == "name":
            if is_local:
                self.declare_local(target_node.name, value)
            else:
                self.assign_variable(target_node.name, value)
        elif target_node.kind == "index":
            self.store_table_field(target_node, value)
        self.record_defined_number(target_node, value)

    def store_table_field(self, target_node, value):
        """table[key] = value (nil removes the key); nothing happens for an unknown table or key."""
        table_value = self.evaluate(target_node.table_expression)
        if not isinstance(table_value, dict):
            return
        key = normalise_table_key(self.evaluate(target_node.key_expression))
        if key is None or key is UNKNOWN:
            return
        if value is None:
            table_value.pop(key, None)                 # assigning nil removes the key
        else:
            table_value[key] = value
        self.note_state_change()

    def record_defined_number(self, target_node, value):
        """Remember numbers written to variables that outlive the code writing them (globals
        and file-level locals such as a local table of per-device commands).  Variables of a
        function call are temporary and left out.  These become arg / command rows."""
        root_name = target_node.name if target_node.kind == "name" else root_variable_name(target_node)
        if self.file_stack and root_name is not None and not self.is_function_local(root_name):
            variable_path = self.target_variable_path(target_node)
            if variable_path:
                self.record_numeric_definitions(variable_path, value, self.file_stack[-1])

    def target_variable_path(self, target_node):
        """devices.RADIO / ARG["X"] / ARG[3]  ->  "devices.RADIO" / "ARG.X" / "ARG[3]" """
        if target_node.kind == "name":
            return target_node.name
        if target_node.kind != "index":
            return None
        base_path = self.target_variable_path(target_node.table_expression)
        if base_path is None:
            return None
        key = normalise_table_key(self.evaluate(target_node.key_expression))
        if isinstance(key, str) and re.fullmatch(r"[A-Za-z_]\w*", key):
            return f"{base_path}.{key}"
        if isinstance(key, str):
            return f"{base_path}[{key!r}]"
        if isinstance(key, int) and not isinstance(key, bool):
            return f"{base_path}[{key}]"
        return None

    def record_numeric_definitions(self, variable_path, value, file_path, nesting_depth=0):
        """Record every number reachable from variable_path (nested tables included, up to 6
        levels), with the file that defined it; duplicate keys overwritten in a constructor
        are recorded too."""
        if is_lua_number(value):
            self.numeric_definitions.pop(variable_path, None)      # a re-assignment moves it to the end
            self.numeric_definitions[variable_path] = (file_path, value)
            self.first_numeric_definitions.setdefault(variable_path, (file_path, value))
        elif isinstance(value, dict) and nesting_depth < 6:
            self.record_shadowed_definitions(variable_path, value, file_path)
            for key, nested_value in value.items():
                nested_path = self.nested_variable_path(variable_path, key)
                if nested_path is not None:
                    self.record_numeric_definitions(nested_path, nested_value, file_path, nesting_depth + 1)

    @staticmethod
    def nested_variable_path(variable_path, key):
        """variable_path.key (or variable_path[number]) for a table key, None for other kinds of key."""
        if isinstance(key, str) and re.fullmatch(r"[A-Za-z_]\w*", key):
            return f"{variable_path}.{key}"
        if is_lua_number(key):
            return f"{variable_path}[{format_number_text(key)}]"
        return None

    def record_shadowed_definitions(self, variable_path, table_value, file_path):
        """Numbers a table constructor wrote twice under the same key (the earlier ones)."""
        for shadowed_key, shadowed_value in (getattr(table_value, "shadowed_entries", None) or []):
            if is_lua_number(shadowed_value):
                shadowed_path = (f"{variable_path}.{shadowed_key}" if isinstance(shadowed_key, str)
                                 else f"{variable_path}[{format_number_text(shadowed_key)}]")
                self.shadowed_numeric_definitions.append((shadowed_path, file_path, shadowed_value))
                # a repeated key: the first one written is the one listed first
                self.first_numeric_definitions.setdefault(shadowed_path, (file_path, shadowed_value))

    # ---- expressions
    def evaluate(self, node):
        """Value of an expression, through the expression dispatch table.  While a file's
        top-level code runs, the value is also remembered in top_level_values."""
        value = self.expression_evaluators[node.kind](node)
        if self.call_depth == 0 and self.recording_file_key is not None and node.kind not in LITERAL_NODE_KINDS:
            self.top_level_values[(self.recording_file_key, node.first_token_index, node.after_last_token_index)] = value
        return value

    def evaluate_literal(self, node):
        """A literal in the code - a number, string, nil, true or false - is its own value;
        returned as written."""
        return node.value

    def evaluate_name(self, node):
        """A plain variable used in an expression: its value, found by lookup_variable (innermost
        local first, then globals), or UNKNOWN when it is defined nowhere."""
        return self.lookup_variable(node.name)

    def evaluate_parenthesized(self, node):
        """(expression): the value of the expression inside the parentheses. Used by the expression
        dispatch table; parentheses only group, so the inner value is returned unchanged."""
        return self.evaluate(node.inner)

    def evaluate_index(self, node):
        """table.key / table[key], metatables included (see index_value)."""
        return self.index_value(self.evaluate(node.table_expression),
                                normalise_table_key(self.evaluate(node.key_expression)))

    def evaluate_function(self, node):
        """function(...) ... end used as a value: makes a new closure (create_closure) that
        remembers the scope it was made in, as Lua does."""
        return self.create_closure(node.definition)

    def evaluate_vararg(self, node):
        """'...' used as a single value: the first of the extra arguments the current function was
        called with (nil when there are none, UNKNOWN outside a function)."""
        variable_arguments = self.current_variable_arguments()
        if variable_arguments is None:
            return UNKNOWN
        return variable_arguments[0] if variable_arguments else None

    def index_value(self, table_value, key, chain_depth=0):
        """table[key] with Lua rules: a missing key is nil unless the metatable's __index
        (a table or a function) supplies it.  __index FUNCTION results are cached until
        some table or outer variable changes (state_version), which makes a metatable-based
        per-device command lookup cheap after the first time."""
        if not isinstance(table_value, dict) or key is UNKNOWN:
            return UNKNOWN
        if key in table_value:
            return table_value[key]
        metatable = table_value.metatable if isinstance(table_value, LuaTable) else None
        if metatable is None or chain_depth >= 20:
            return None
        index_handler = metatable.get("__index")
        if isinstance(index_handler, dict):
            return self.index_value(index_handler, key, chain_depth + 1)
        if isinstance(index_handler, LuaFunction):
            return self.cached_index_function_result(index_handler, table_value, key)
        if isinstance(index_handler, BuiltinFunction):
            return call_builtin_function(self, index_handler, [table_value, key])
        return None

    def cached_index_function_result(self, index_function, table_value, key):
        """The value an __index function gives for key; remembered until the state changes."""
        cache_key = (id(table_value), key)
        cached_entry = self.index_lookup_cache.get(cache_key)
        if cached_entry is not None and cached_entry[0] == self.state_version:
            return cached_entry[1]
        version_before_call = self.state_version
        looked_up_value = self.invoke_lua_function(index_function, [table_value, key])
        if self.state_version == version_before_call:          # only cache side-effect-free lookups
            self.index_lookup_cache[cache_key] = (version_before_call, looked_up_value)
        return looked_up_value

    def evaluate_table(self, node):
        """{ ... }: builds a LuaTable; a final '...' adds every extra argument; a key given
        twice keeps the last value but remembers the first."""
        new_table, next_array_position = LuaTable(), 1
        last_field_position = len(node.fields) - 1
        for field_position, (key_node, value_node) in enumerate(node.fields):
            if key_node is not None:
                self.add_keyed_field(new_table, key_node, self.evaluate(value_node))
                continue
            for array_value in self.array_field_values(value_node, field_position == last_field_position):
                new_table[next_array_position] = array_value
                next_array_position += 1
        return new_table

    def array_field_values(self, value_node, is_last_field):
        """The values an unkeyed table field adds: every extra argument for a final '...', else one."""
        if value_node.kind == "vararg" and is_last_field:
            return list(self.current_variable_arguments() or ())
        return [self.evaluate(value_node)]

    def add_keyed_field(self, new_table, key_node, field_value):
        """[key] = value / name = value inside a table constructor (an unusable key is skipped)."""
        key = normalise_table_key(self.evaluate(key_node))
        if key is None or key is UNKNOWN:
            return
        if key in new_table:            # same key twice: Lua keeps the last, both were defined
            new_table.shadowed_entries = (new_table.shadowed_entries or []) + [(key, new_table[key])]
        new_table[key] = field_value

    def evaluate_unary(self, node):
        """The unary operators: -x (negation, numbers only), #x (length of a string, or the 1..n
        array part of a table via lua_table_length) and not x (Lua truth). Anything the
        interpreter cannot know gives UNKNOWN."""
        operand_value = self.evaluate(node.operand)
        operator = node.operator
        if operator == "-" and is_lua_number(operand_value):
            return -operand_value
        if operator == "#":
            if isinstance(operand_value, str):
                return len(operand_value)
            if isinstance(operand_value, dict):
                return lua_table_length(operand_value)
        if operator == "not" and operand_value is not UNKNOWN:
            return not is_lua_truthy(operand_value)
        return UNKNOWN

    COMPARISON_OPERATORS = {"<": lambda a, b: a < b, "<=": lambda a, b: a <= b,
                            ">": lambda a, b: a > b, ">=": lambda a, b: a >= b}
    ARITHMETIC_OPERATORS = {"+": lambda a, b: a + b, "-": lambda a, b: a - b, "*": lambda a, b: a * b,
                            "/": lambda a, b: a / b, "//": lambda a, b: a // b, "%": lambda a, b: a % b,
                            "^": lambda a, b: float(a) ** b}

    def evaluate_binary(self, node):
        """and / or (with 'x or default' using the default when x is unknown), .., comparisons
        and arithmetic; anything involving UNKNOWN is UNKNOWN."""
        operator = node.operator
        if operator in ("and", "or"):
            return self.evaluate_logical(node)
        left_value, right_value = self.evaluate(node.left), self.evaluate(node.right)
        if left_value is UNKNOWN or right_value is UNKNOWN:
            return UNKNOWN
        if operator == "..":
            return self.concatenate_values(left_value, right_value)
        if operator in ("==", "~="):
            values_equal = self.lua_values_equal(left_value, right_value)
            return values_equal if operator == "==" else not values_equal
        if operator in self.COMPARISON_OPERATORS:
            return self.compare_values(operator, left_value, right_value)
        return self.calculate(operator, left_value, right_value)

    def evaluate_logical(self, node):
        """'and' / 'or' of two expressions."""
        operator = node.operator
        left_value = self.evaluate(node.left)
        if left_value is UNKNOWN:
            # "x = x or {}" when x is unknown: use the known default
            return self.evaluate(node.right) if operator == "or" else UNKNOWN
        if operator == "or":
            return left_value if is_lua_truthy(left_value) else self.evaluate(node.right)
        return self.evaluate(node.right) if is_lua_truthy(left_value) else left_value

    @staticmethod
    def concatenate_values(left_value, right_value):
        """left .. right for strings and numbers; anything else is UNKNOWN."""
        def is_text_or_number(value):
            """True for a value that Lua can join with '..'."""
            return isinstance(value, str) or is_lua_number(value)
        if is_text_or_number(left_value) and is_text_or_number(right_value):
            return lua_value_to_text(left_value) + lua_value_to_text(right_value)
        return UNKNOWN

    @staticmethod
    def lua_values_equal(left_value, right_value):
        """Lua == : tables and functions by identity, otherwise by value and type (numbers
        of either kind compare by value)."""
        if isinstance(left_value, (dict, LuaFunction, BuiltinFunction)):
            return left_value is right_value
        return (left_value == right_value and type(left_value) is type(right_value)) or (
            is_lua_number(left_value) and is_lua_number(right_value) and left_value == right_value)

    def compare_values(self, operator, left_value, right_value):
        """< <= > >= of two numbers or two strings; anything else is UNKNOWN."""
        both_numbers = is_lua_number(left_value) and is_lua_number(right_value)
        both_strings = isinstance(left_value, str) and isinstance(right_value, str)
        if both_numbers or both_strings:
            return self.COMPARISON_OPERATORS[operator](left_value, right_value)
        return UNKNOWN

    def calculate(self, operator, left_value, right_value):
        """Arithmetic of two numbers; UNKNOWN otherwise or when it cannot be computed."""
        if not (is_lua_number(left_value) and is_lua_number(right_value)):
            return UNKNOWN
        calculation = self.ARITHMETIC_OPERATORS.get(operator)
        if calculation is None:
            return UNKNOWN
        try:
            return calculation(left_value, right_value)
        except (ZeroDivisionError, OverflowError):
            return UNKNOWN

    def evaluate_arguments(self, argument_nodes):
        """Evaluate call arguments; a trailing '...' passes every extra value along."""
        if not argument_nodes:
            return []
        argument_values = [self.evaluate(argument_node) for argument_node in argument_nodes[:-1]]
        last_argument_node = argument_nodes[-1]
        variable_arguments = self.current_variable_arguments() if last_argument_node.kind == "vararg" else None
        if variable_arguments is not None:
            argument_values.extend(variable_arguments)
        else:
            argument_values.append(self.evaluate(last_argument_node))
        return argument_values

    def evaluate_call(self, node):
        """Calls: object:method(...), dofile(...), Lua functions, library functions, and
        _("text") translations of unknown functions."""
        if node.method_name is not None:                                    # object:method(...)
            return self.evaluate_method_call(node)
        function_name = dotted_name(node.function_expression)
        if function_name == "dofile":
            return self.include_file(node.arguments[0]) if node.arguments else UNKNOWN
        function_value = self.evaluate(node.function_expression)
        # Like Lua, the arguments are always evaluated, in order, before the call - also when
        # the function itself is unknown (e.g. defined in a file outside the chosen folder).
        # That keeps every value as it was at this point of the run (an element's
        # cockpit_args.X is read now, not after a later file changed it) and runs any counter
        # passed as an argument (default_button(..., next_arg())) exactly once, here.
        argument_values = self.evaluate_arguments(node.arguments)
        if isinstance(function_value, (LuaFunction, BuiltinFunction)):
            return self.call_function_value(function_value, argument_values)
        if function_value is UNKNOWN and function_name and argument_values \
                and function_name.split(".")[-1] in TRANSLATION_FUNCTION_NAMES:
            translated_text = argument_values[0]                     # _("text") -> "text"
            return translated_text if isinstance(translated_text, str) else UNKNOWN
        return UNKNOWN

    def evaluate_method_call(self, node):
        """object:method(...) for a table or a string."""
        object_value = self.evaluate(node.function_expression)
        argument_values = self.evaluate_arguments(node.arguments)
        if isinstance(object_value, dict):
            method_value = self.index_value(object_value, node.method_name)
            return self.call_function_value(method_value, [object_value] + argument_values)
        if isinstance(object_value, str):                               # ("x"):upper()
            string_function = LUA_STANDARD_LIBRARY.get("string." + node.method_name)
            if string_function:
                return call_builtin_function(self, BuiltinFunction(node.method_name, string_function),
                                             [object_value] + argument_values)
        return UNKNOWN

    def call_function_value(self, function_value, argument_values):
        """Call a Lua or library function value with already evaluated arguments (anything else
        gives UNKNOWN)."""
        if isinstance(function_value, LuaFunction):
            return self.invoke_lua_function(function_value, argument_values)
        if isinstance(function_value, BuiltinFunction):
            return call_builtin_function(self, function_value, argument_values)
        return UNKNOWN

    def invoke_lua_function(self, lua_function, argument_values):
        """Run a Lua function for real: a new scope inside the function's captured scope,
        parameters bound to the argument values ('...' keeps the extras), the body executed, and
        the first returned value given back (nil when it returns nothing). Guards the call depth
        (MAX_CALL_DEPTH) so runaway recursion gives UNKNOWN instead of a crash."""
        if self.call_depth >= MAX_CALL_DEPTH:
            return UNKNOWN
        if self.executed_statement_count > MAX_EXECUTED_STATEMENTS:
            if not self.step_limit_reported:
                self.warnings.append("Lua statement limit reached; some values may be missing.")
                self.step_limit_reported = True
            return UNKNOWN
        definition = lua_function.definition
        call_scope = VariableScope(lua_function.captured_scope, is_function_scope=True)
        self.bind_parameters(call_scope, definition.parameter_names, argument_values)
        saved_scope, saved_uncertainty = self.current_scope, self.uncertainty_depth
        self.current_scope, self.uncertainty_depth = call_scope, 0
        self.call_depth += 1
        try:
            self.execute_block(definition.body_statements)
            return None
        except ReturnSignal as return_signal:
            return return_signal.returned_values[0] if return_signal.returned_values else None
        except BreakSignal:
            return None
        except RecursionError:
            return UNKNOWN
        finally:
            self.current_scope, self.uncertainty_depth = saved_scope, saved_uncertainty
            self.call_depth -= 1

    @staticmethod
    def bind_parameters(call_scope, parameter_names, argument_values):
        """Give each parameter its argument (nil when missing); '...' keeps the extra arguments."""
        for position, parameter_name in enumerate(parameter_names):
            if parameter_name == "...":
                call_scope.variable_arguments = tuple(argument_values[position:])
                break
            call_scope.variables[parameter_name] = argument_values[position] if position < len(argument_values) else None

    # ---- function return types
    def analyze_return_classes(self, definition):
        """The class(es) a function's returned element has, as written, e.g.
              return { class = {class_type.TUMB, class_type.TUMB}, ... }   -> ["class_type.TUMB", "class_type.TUMB"]
        Found through:  a returned table constructor's 'class' field;  a returned local
        variable that was given such a table, or the result of another element function
        (local element = tumbler(...) ... return element), or whose .class was set;  a
        returned call to another element function (its return classes).  [] when nothing
        shows it.
        Cached per definition: one walk over the body (nested function bodies skipped)."""
        if definition.return_classes is not None:
            return definition.return_classes
        if definition.return_classes_being_analyzed:
            return []
        definition.return_classes_being_analyzed = True
        lookup_scope = definition.first_closure_scope
        if lookup_scope is NOT_GIVEN:
            lookup_scope = None
        found_classes = ReturnClassFinder(self, definition, lookup_scope).run()
        definition.return_classes = found_classes
        definition.return_classes_being_analyzed = False
        return found_classes

    # ---- function parameter roles
    def analyze_parameter_roles(self, definition):
        """Which parameter of an element function is the hint / device / command / arg /
        element name, e.g.  default_button(hint_, device_, command_, arg_, ...)
            -> {0: "hint", 1: "device", 2: "command", 3: "arg"}
        Found (in source order, first finding wins) from:
          * table fields written  hint = x / device = x / action = {x} / arg = {x}   (ELEMENT_FIELD_ROLES)
            or  something.arg = x
          * elements[x] = ...                                     -> x is the element name
          * passing a parameter on to another element function     -> it takes that role
        and finally from parameter names (parameter_role_from_name).  Cached per definition."""
        if definition.parameter_roles is not None:
            return definition.parameter_roles
        if definition.roles_being_analyzed:
            return {}
        definition.roles_being_analyzed = True
        lookup_scope = definition.first_closure_scope
        if lookup_scope is NOT_GIVEN:
            lookup_scope = None
        found_roles = ParameterRoleFinder(self, definition, lookup_scope).run()
        self.add_roles_from_parameter_names(definition, found_roles)
        definition.parameter_roles = found_roles
        definition.roles_being_analyzed = False
        return found_roles

    @staticmethod
    def add_roles_from_parameter_names(definition, found_roles):
        """Parameters the body did not reveal get a role from their name, unless that role is
        already taken by another parameter."""
        roles_found_in_body = set(found_roles.values())
        for position, parameter_name in enumerate(definition.parameter_names):
            if position in found_roles or parameter_name == "...":
                continue
            role_from_name = parameter_role_from_name(parameter_name)
            if role_from_name and role_from_name not in roles_found_in_body:
                found_roles[position] = role_from_name


# Turning the executed Lua into table rows
def make_table_row(values_by_meaning):
    """{"command_name": "Button_1", ...} -> a full row dict using GENERATED_VALUE_COLUMN."""
    table_row = dict.fromkeys(TABLE_COLUMNS, "")
    for meaning, cell_text in values_by_meaning.items():
        column_name = GENERATED_VALUE_COLUMN.get(meaning)
        if column_name in table_row:
            table_row[column_name] = cell_text
    return table_row


def match_square_brackets(tokens):
    """One pass: index of every '[' operator -> index of its matching ']'.  O(n)."""
    matching_bracket_index = {}
    open_bracket_stack = []
    for token_index, token in enumerate(tokens):
        if token.kind != "operator":
            continue
        if token.value == "[":
            open_bracket_stack.append(token_index)
        elif token.value == "]" and open_bracket_stack:
            matching_bracket_index[open_bracket_stack.pop()] = token_index
    return matching_bracket_index


SEARCH_CHILD_ATTRIBUTES = {          # kind -> (attribute, may itself be collected) pairs, in source order
    "index": (("table_expression", False), ("key_expression", False)),
    "binary": (("left", True), ("right", True)),
    "unary": (("operand", True),),
    "parenthesized": (("inner", True),),
}


def table_search_children(node):
    """[(sub-expression, may itself be collected)] of an expression, in source order.  Only values,
    arguments and operands can be collected as tables; keys and called functions are only searched."""
    kind = node.kind
    if kind in SEARCH_CHILD_ATTRIBUTES:
        return [(getattr(node, attribute_name), is_collectable)
                for attribute_name, is_collectable in SEARCH_CHILD_ATTRIBUTES[kind]]
    if kind == "table":
        children = []
        for key_node, value_node in node.fields:
            if key_node is not None:
                children.append((key_node, False))
            children.append((value_node, True))
        return children
    if kind == "call":
        return [(node.function_expression, False)] + [(argument_node, True) for argument_node in node.arguments]
    return []


def nested_table_nodes(node, collected_tables):
    """Every table constructor inside an expression (any depth), for the Input scan."""
    for child_node, may_be_collected in table_search_children(node):
        if may_be_collected and child_node.kind == "table":
            collected_tables.append(child_node)
        nested_table_nodes(child_node, collected_tables)
    return collected_tables


class TableRowBuilder:
    """Reads the results of a LuaExecutionContext and produces table rows."""

    def __init__(self, execution_context):
        """Start a row builder for one aircraft's execution context; the prefix index and
        device lookup are built later, on first use."""
        self.context = execution_context
        self.definition_files_by_path_prefix = None     # built on first use (prefix index)
        self.scanned_file_key = None                    # file whose expressions are being turned into rows
        self.command_device_lookup = None               # (command name, number) -> its device, built once
        self.scanned_file_path = None                   # path of the file being scanned (for Source)
        self.device_number_index, self.device_number_index_key = {}, None   # see device_names_by_number
        self.definition_file_lookup = None              # (name, number) -> defining file, built once
        self.function_return_types = {}                 # function name -> its return classes
        self.element_details = {}                       # element name -> {"position_count", "position_step"}
        self.device_lookup_tables = None                # (devices by name, device names by number), built once

    # ---- source files (Source tab)
    def definition_file_index(self):
        """(variable's own name, number text) -> the file that defined it, for values reached
        indirectly (a metatable lookup, a local alias).  First definition wins.  Built once:
        O(numbers defined)."""
        if self.definition_file_lookup is None:
            definition_lookup = {}
            for variable_path, file_path, number in self.all_numeric_definitions():
                path_segments = split_variable_path(variable_path)
                if path_segments and isinstance(path_segments[-1], str):
                    definition_lookup.setdefault((path_segments[-1], format_number_text(number)), file_path)
            self.definition_file_lookup = definition_lookup
        return self.definition_file_lookup

    def source_file_for(self, node):
        """The file where the value of an expression was found:
             a variable / table field  -> the file that defines it (devices.RADIO ->
                                          devices.lua; device_commands.X -> the command file,
                                          even through a metatable lookup)
             anything else (a literal) -> the file being scanned, where it is written.
        None when there is no expression.  Dictionary lookups only."""
        if node is None:
            return None
        variable_path = dotted_name(node)
        if variable_path:
            definition = self.context.numeric_definitions.get(variable_path)
            if definition is not None:
                return definition[0]
            value = self.evaluated_value(node)
            if is_lua_number(value):
                defining_file = self.definition_file_index().get(
                    (variable_path.split(".")[-1], format_number_text(value)))
                if defining_file is not None:
                    return defining_file
        return self.scanned_file_path

    def device_source_file(self, device_name):
        """The file that gives a device its number (e.g. devices["RADAR"] = 52 in devices.lua)."""
        definition = self.context.numeric_definitions.get(f"devices.{device_name}") if device_name else None
        return definition[0] if definition is not None else None

    # ---- cell text
    def evaluated_value(self, node):
        """The value this expression had when the Lua ran (see
        LuaExecutionContext.top_level_values); evaluated now only when it was not
        remembered (e.g. code that never ran).  Never runs a counter a second time for code
        that did run.  One dictionary lookup."""
        remembered_value = self.context.top_level_values.get(
            (self.scanned_file_key, node.first_token_index, node.after_last_token_index), NOT_RECORDED)
        if remembered_value is not NOT_RECORDED:
            return remembered_value
        return self.context.evaluate(node)

    def variable_name_text(self, node):
        """Name shown for a device / command / arg:
             device_commands.Button_16 -> "Button_16", devices["RADIO"] -> "RADIO",
             anything else -> the text as written (e.g. a literal 604)."""
        if node is None:
            return ""
        if node.kind == "index":
            key_value = self.evaluated_value(node.key_expression)
            if isinstance(key_value, str):
                return key_value
        return node.raw_text

    def device_name_text(self, node):
        """Device name for the table: the device's variable name exactly as written in the
        Lua, underscores kept (devices.RADIO_PANEL -> RADIO_PANEL).  When the device is
        given another way - a plain number (device = 20) or a calculation (devices.RADIO + 1) -
        and its value belongs to exactly one entry of the devices table, that entry's name is
        used (20 -> RADIO); otherwise the text as written."""
        written_name = self.variable_name_text(node)
        if node is None or node.kind in ("name", "index", "string"):
            return written_name
        device_number = self.evaluated_value(node)
        if not is_lua_number(device_number):
            return written_name
        matching_names = self.device_names_by_number().get(device_number, ())
        return matching_names[0] if len(matching_names) == 1 else written_name

    def device_names_by_number(self):
        """device number -> [device names with that number] for the devices table, built once
        and rebuilt only when the table's size changes, so naming a device given by number is
        one dictionary lookup (not a scan of every device per element)."""
        devices_table = self.context.global_variables.get("devices")
        if not isinstance(devices_table, dict):
            return {}
        cache_key = (id(devices_table), len(devices_table))
        if self.device_number_index_key != cache_key:
            names_by_number = {}
            for device_name, number in devices_table.items():
                if isinstance(device_name, str) and is_lua_number(number):
                    names_by_number.setdefault(number, []).append(device_name)
            self.device_number_index, self.device_number_index_key = names_by_number, cache_key
        return self.device_number_index

    def number_text(self, node):
        """The value of an expression as table text ("3016"), or "" when it is not a number."""
        if node is None:
            return ""
        value = self.evaluated_value(node)
        return format_number_text(value) if is_lua_number(value) else ""

    def plain_text(self, node):
        """_("Radio Transmit") -> "Radio Transmit";  a string -> itself;  anything else -> as written."""
        value = self.evaluated_value(node)
        if isinstance(value, str):
            return value
        if node.kind == "call" and node.arguments and node.arguments[0].kind == "string":
            return node.arguments[0].value
        return node.raw_text

    @staticmethod
    def note_variable_references(node, reference_set):
        """Remember which variables an element's arg / command uses (to find arg / command files)."""
        if node is None:
            return
        if node.kind in ("name", "index"):
            full_name = dotted_name(node)
            if full_name:
                reference_set.add(full_name)
        for child_node in expression_children(node, with_function=False, with_keys=False):
            TableRowBuilder.note_variable_references(child_node, reference_set)

    def with_file_scope(self, file_path, work_function):
        """Run work_function() with the file's top-level locals visible (e.g. a local
        GEAR = device_commands.RADIO used in clickabledata.lua)."""
        saved_scope = self.context.current_scope
        self.context.current_scope = self.context.file_scopes.get(LuaExecutionContext.file_key(file_path))
        try:
            return work_function()
        finally:
            self.context.current_scope = saved_scope

    # ---- elements[...]
    def build_element_rows(self, clickabledata_path):
        """One pass over clickabledata.lua's tokens.  Every  elements[ ... ]  outside a
        function definition makes rows, except when a '.' follows the ']'
        (elements["X"].side = ...).  Returns (rows, number of elements[...] used)."""
        parsed_file = self.context.parsed_files.get(LuaExecutionContext.file_key(clickabledata_path))
        if parsed_file is None:
            return [], 0
        return self.with_file_scope(clickabledata_path, lambda: self.scan_element_assignments(parsed_file))

    def scan_element_assignments(self, parsed_file):
        """(see build_element_rows)  Values are read back with evaluated_value, keyed to this file."""
        self.scanned_file_key = LuaExecutionContext.file_key(parsed_file.file_path)
        self.scanned_file_path = parsed_file.file_path
        return self.scan_element_assignment_tokens(parsed_file)

    def scan_element_assignment_tokens(self, parsed_file):
        """One pass over clickabledata.lua's tokens: function bodies are skipped in one jump,
        every elements[...] (not followed by '.') is turned into rows by rows_for_element.
        Returns (rows, number of elements[...] used)."""
        tokens = parsed_file.tokens
        function_body_end_by_start = {definition.body_first_token_index: definition.body_end_token_index
                                      for definition in parsed_file.function_definitions}
        matching_bracket_index = match_square_brackets(tokens)
        expression_parser = LuaSyntaxParser(tokens, parsed_file.source_text, parsed_file.file_path,
                                            parsed_file.block_end_index, parsed_file.if_branch_indices, [])
        element_rows, element_count = [], 0
        token_index, token_count = 0, len(tokens)
        while token_index < token_count - 1:
            if token_index in function_body_end_by_start:           # skip function definitions
                token_index = function_body_end_by_start[token_index]
                continue
            if not self.starts_element_reference(tokens, token_index):
                token_index += 1
                continue
            opening_bracket_index = token_index + 1
            closing_bracket_index = matching_bracket_index.get(opening_bracket_index)
            if closing_bracket_index is None:
                break
            token_index = closing_bracket_index + 1                 # continue after the ']'
            rows_of_reference = self.rows_for_element_reference(parsed_file, expression_parser,
                                                                opening_bracket_index, closing_bracket_index)
            if rows_of_reference is not None:
                element_rows += rows_of_reference
                element_count += 1
        return element_rows, element_count

    def rows_for_element_reference(self, parsed_file, expression_parser, opening_bracket_index,
                                   closing_bracket_index):
        """The rows of one elements[...] reference (with its assigned value, when it is followed
        by '='); None for elements["X"].side = ..., which gives no row."""
        tokens = parsed_file.tokens
        following_token = tokens[min(closing_bracket_index + 1, len(tokens) - 1)]
        if following_token.kind == "operator" and following_token.value == ".":
            return None
        element_name = self.element_name_between_brackets(parsed_file, opening_bracket_index,
                                                          closing_bracket_index)
        assigned_node = None
        if following_token.kind == "operator" and following_token.value == "=":
            assigned_node = self.parse_assigned_expression(expression_parser, closing_bracket_index + 2)
        return self.rows_for_element(element_name, assigned_node)

    @staticmethod
    def starts_element_reference(tokens, token_index):
        """True when the tokens at token_index read  elements [ ."""
        token, next_token = tokens[token_index], tokens[token_index + 1]
        return (token.kind == "name" and token.value == "elements"
                and next_token.kind == "operator" and next_token.value == "[")

    @staticmethod
    def element_name_between_brackets(parsed_file, opening_bracket_index, closing_bracket_index):
        """The element's name: elements["PNT_10"] -> PNT_10; elements["A"..i] -> as written."""
        tokens = parsed_file.tokens
        inner_tokens = tokens[opening_bracket_index + 1:closing_bracket_index]
        if len(inner_tokens) == 1 and inner_tokens[0].kind == "string":
            return inner_tokens[0].value
        return " ".join(parsed_file.source_text[tokens[opening_bracket_index].end_offset:
                                                tokens[closing_bracket_index].start_offset].split())

    @staticmethod
    def parse_assigned_expression(expression_parser, token_index):
        """The expression starting at token_index, or None when it cannot be parsed."""
        try:
            return expression_parser.parse_expression_at(token_index)
        except (LuaParseError, RecursionError):
            return None

    def rows_for_element(self, element_name, assigned_node):
        """Rows for  elements[name] = <assigned_node>.
          * function call  -> Type = function name; device / commands / args from the
                              function's parameter roles (analyzed, or guessed when the
                              function's definition is not available)
          * table { ... }  -> Type = its class value(s); device / action / arg fields
          * anything else  -> Type = the expression as written
        Identical repeated commands (or args) count once; different ones get a row each,
        paired by position (2nd command with 2nd arg, or with the only arg)."""
        context = self.context
        if assigned_node is None:
            type_text, device_node, command_nodes, arg_nodes, class_nodes = "", None, [], [], []
        elif assigned_node.kind == "call" and assigned_node.method_name is None:
            type_text, device_node, command_nodes, arg_nodes = self.parts_of_function_call(element_name, assigned_node)
            class_nodes = []
        elif assigned_node.kind == "table":
            device_node, command_nodes, arg_nodes, class_nodes = self.parts_of_table(element_name, assigned_node)
            type_text = ""
        else:
            type_text, device_node, command_nodes, arg_nodes, class_nodes = assigned_node.raw_text, None, [], [], []

        for arg_node in arg_nodes:
            self.note_variable_references(arg_node, context.element_arg_references)
        for command_node in command_nodes:
            self.note_variable_references(command_node, context.element_command_references)
        command_nodes = self.single_if_all_identical(command_nodes)
        arg_nodes = self.single_if_all_identical(arg_nodes)
        return [self.element_row_at(row_position, element_name, type_text, device_node,
                                    command_nodes, arg_nodes, class_nodes)
                for row_position in range(max(len(command_nodes), len(arg_nodes), 1))]

    @staticmethod
    def single_if_all_identical(nodes):
        """Only the first node when every node has the same text (they count once)."""
        if len({node.raw_text for node in nodes}) <= 1:
            return nodes[:1]
        return nodes

    def parts_of_function_call(self, element_name, call_node):
        """(type text, device node, command nodes, arg nodes) of  elements[name] = function(...)."""
        type_text = dotted_name(call_node.function_expression) or call_node.function_expression.raw_text
        parameter_roles, parameter_names = self.roles_of_called_function(element_name, type_text, call_node)
        self.record_element_parameters(element_name, [
            (self.parameter_label(parameter_names, parameter_roles, position), argument_node)
            for position, argument_node in enumerate(call_node.arguments)])
        device_node, command_nodes, arg_nodes = self.argument_nodes_by_role(call_node.arguments, parameter_roles)
        return type_text, device_node, command_nodes, arg_nodes

    def roles_of_called_function(self, element_name, type_text, call_node):
        """({argument position: role}, parameter names) of the function an element calls: from
        its definition when known, else guessed from the arguments."""
        function_value = self.evaluated_value(call_node.function_expression)
        if isinstance(function_value, LuaFunction):
            self.record_function_details(type_text, function_value.definition, element_name, call_node)
            return (self.context.analyze_parameter_roles(function_value.definition),
                    function_value.definition.parameter_names)
        self.context.unmapped_function_names.add(type_text)
        return self.guess_parameter_roles(call_node.arguments), []   # unknown definition: no parameter names

    @staticmethod
    def argument_nodes_by_role(argument_nodes, parameter_roles):
        """(first device node, command nodes, arg nodes) among the arguments, by their roles."""
        device_node, command_nodes, arg_nodes = None, [], []
        for parameter_position in sorted(parameter_roles):
            if parameter_position >= len(argument_nodes):
                continue
            argument_node, role = argument_nodes[parameter_position], parameter_roles[parameter_position]
            if role == "device" and device_node is None:
                device_node = argument_node
            elif role == "command":
                command_nodes += expand_table_argument(argument_node)
            elif role == "arg":
                arg_nodes += expand_table_argument(argument_node)
        return device_node, command_nodes, arg_nodes

    @staticmethod
    def parameter_label(parameter_names, parameter_roles, position):
        """The name of a call's parameter: its declared name, else its role, else 'argument N'."""
        if position < len(parameter_names) and parameter_names[position] != "...":
            return parameter_names[position]
        return parameter_roles.get(position, f"argument {position + 1}")

    def parts_of_table(self, element_name, table_node):
        """(device node, command nodes, arg nodes, class nodes) of  elements[name] = { ... }."""
        named_fields = {key_node.value: value_node for key_node, value_node in table_node.fields
                        if key_node is not None and key_node.kind == "string"}
        self.record_element_parameters(element_name, list(named_fields.items()))
        class_nodes = expand_table_argument(named_fields["class"]) if "class" in named_fields else []
        command_nodes, arg_nodes = [], []
        for command_field in ("action", "stop_action"):
            if command_field in named_fields:
                command_nodes = expand_table_argument(named_fields[command_field])
                break
        if "arg" in named_fields:
            arg_nodes = expand_table_argument(named_fields["arg"])
        return named_fields.get("device"), command_nodes, arg_nodes, class_nodes

    def element_row_at(self, row_position, element_name, type_text, device_node, command_nodes, arg_nodes, class_nodes):
        """The row at row_position: the command / arg / class paired by position (or the only one)."""
        command_node = command_nodes[min(row_position, len(command_nodes) - 1)] if command_nodes else None
        arg_node = arg_nodes[min(row_position, len(arg_nodes) - 1)] if arg_nodes else None
        element_type = class_nodes[min(row_position, len(class_nodes) - 1)].raw_text if class_nodes else type_text
        element_row = make_table_row({
            "element_name": element_name,
            "element_type": element_type,
            "arg_name": self.variable_name_text(arg_node),
            "arg_number": self.arg_number_text(arg_node),
            "device_name": self.device_name_text(device_node),
            "device_number": self.number_text(device_node),
            "command_name": self.variable_name_text(command_node),
            "command_number": self.number_text(command_node),
        })
        element_row[SOURCE_FILES_MARKER] = (self.source_file_for(arg_node), self.source_file_for(device_node),
                                            self.source_file_for(command_node))
        return element_row

    def parameter_value_text(self, value_node):
        """A parameter's value as table text: translated text without _( ), numbers and words as
        their value, anything else (tables, expressions) as written."""
        if self.looks_like_text(value_node):
            return self.plain_text(value_node)
        value = self.evaluated_value(value_node)
        if isinstance(value, bool):
            return "true" if value else "false"
        if is_lua_number(value):
            return format_number_text(value)
        if isinstance(value, str):
            return value
        return value_node.raw_text

    def record_element_parameters(self, element_name, named_value_nodes):
        """Keep every parameter name and value an element was created with (a function call's
        parameters, or a table element's fields), e.g. {"hint_": "Landing Gear",
        "arg_lim_": "{0, 1}", ...}, under element_details[element_name]["parameters"]."""
        if not element_name:
            return
        parameters = {str(parameter_name): self.parameter_value_text(value_node)
                      for parameter_name, value_node in named_value_nodes}
        if parameters:
            self.element_details.setdefault(element_name, {})["parameters"] = parameters

    def record_function_details(self, function_name, definition, element_name, call_node):
        """Remember, for Build Device, what an element's function returns (its class, e.g.
        class_type.TUMB -> a Switch) and, from the call's arguments:
          * count_ (and delta_)            -> the number of positions (and the step between them)
          * value1_, value2_ and value3_   -> a 3-position switch's values (value1 = minimum,
                                              value3 = maximum); only when all three are numbers."""
        return_classes = self.context.analyze_return_classes(definition)
        if return_classes:
            self.function_return_types.setdefault(function_name, return_classes)
        element_detail, position_values = self.numeric_argument_details(definition, call_node)
        if len(position_values) == len(POSITION_VALUE_PARAMETER_NAMES):       # value1_, value2_, value3_
            element_detail["position_values"] = [position_values[name] for name in POSITION_VALUE_PARAMETER_NAMES]
        if "position_count" in element_detail or "position_values" in element_detail:
            self.element_details.setdefault(element_name, {}).update(element_detail)

    def numeric_argument_details(self, definition, call_node):
        """(details, position values) found in the numeric arguments of a call, by parameter name."""
        element_detail, position_values = {}, {}
        for parameter_name, argument_node in zip(definition.parameter_names, call_node.arguments):
            argument_value = self.evaluated_value(argument_node)
            if is_lua_number(argument_value):
                self.note_position_parameter(parameter_name.lower().strip("_"), argument_value,
                                             element_detail, position_values)
        return element_detail, position_values

    @staticmethod
    def note_position_parameter(plain_parameter_name, argument_value, element_detail, position_values):
        """Keep the value of a count_ / delta_ / valueN_ parameter."""
        if plain_parameter_name in POSITION_COUNT_PARAMETER_NAMES and argument_value >= 1:
            element_detail["position_count"] = int(argument_value)
        elif plain_parameter_name in POSITION_STEP_PARAMETER_NAMES and argument_value > 0:
            element_detail["position_step"] = argument_value
        elif plain_parameter_name in POSITION_VALUE_PARAMETER_NAMES:
            position_values[plain_parameter_name] = argument_value

    def arg_number_text(self, arg_node):
        """An element's Arg #.  For a reference into an arg table (e.g. cockpit_args.RADIO_Volume)
        the value generated for that variable is used whenever the element's own value differs
        from it: the first number the variable was given, as listed where it is defined
        (first_numeric_definitions).  Anything else: the value the Lua produced at the element."""
        generated_text = self.number_text(arg_node)
        if arg_node is None or not self.is_arg_table_reference(arg_node):
            return generated_text
        variable_definition = self.context.first_numeric_definitions.get(dotted_name(arg_node) or "")
        if variable_definition is None:
            return generated_text
        defined_text = format_number_text(variable_definition[1])
        return defined_text if defined_text != generated_text else generated_text

    def is_arg_table_reference(self, node):
        """Is this a reference into an arg table (e.g. cockpit_args.RADIO_Power_Switch)?  True when the
        table name contains 'arg', or it was defined in a file whose name contains 'arg'."""
        if node.kind != "index":
            return False
        if "arg" in (root_variable_name(node) or "").lower():
            return True
        full_name = dotted_name(node)
        if full_name and full_name in self.context.numeric_definitions:
            defining_file = self.context.numeric_definitions[full_name][0]
            return "arg" in os.path.basename(defining_file).lower()
        return False

    def guess_parameter_roles(self, argument_nodes):
        """EXTENSION POINT D.  For element functions whose definition is not available
        (e.g. a helper file outside the chosen folder).  Expected call shape:
            hint, device, command(s), arg(s), options...
        Table references are told apart by the table they come from: devices.* is the
        device, an arg table (is_arg_table_reference) is an arg, any other table reference
        after the device is a command.  When the call uses no arg table at all, the arg is
        the first plain number after the device / command, or the first calculated value
        after the command (a call such as next_arg() or an expression such as base + 7) that
        gave a number when the Lua ran - read back with evaluated_value, so a counter is not
        run a second time."""
        guessed_roles = {}
        call_uses_arg_table = any(self.is_arg_table_reference(node) for node in argument_nodes)
        for argument_position, argument_node in enumerate(argument_nodes):
            role = self.guess_argument_role(argument_node, set(guessed_roles.values()), call_uses_arg_table)
            if role is not None:
                guessed_roles[argument_position] = role
        return guessed_roles

    def guess_argument_role(self, argument_node, roles_so_far, call_uses_arg_table):
        """The role ("hint", "device", "command" or "arg") of one argument given the roles
        already guessed for the earlier ones, or None."""
        if not roles_so_far and self.looks_like_text(argument_node):
            return "hint"
        if "device" not in roles_so_far and root_variable_name(argument_node) == "devices":
            return "device"
        if "device" in roles_so_far:
            role_after_device = self.role_after_device(argument_node, roles_so_far)
            if role_after_device:
                return role_after_device
        if call_uses_arg_table or "arg" in roles_so_far:
            return None
        return self.plain_number_role(argument_node, roles_so_far)

    def role_after_device(self, argument_node, roles_so_far):
        """"arg" for a reference to the argument table, "command" for the first other indexed
        value after the device; otherwise None."""
        if self.is_arg_table_reference(argument_node):
            return "arg"
        is_other_index = argument_node.kind == "index" and root_variable_name(argument_node) != "devices"
        if "arg" not in roles_so_far and is_other_index:
            return "command"
        return None

    def plain_number_role(self, argument_node, roles_so_far):
        """"arg" for a number (or a computed number) that follows a device or command."""
        has_command = "command" in roles_so_far
        if argument_node.kind == "number" and (has_command or "device" in roles_so_far):
            return "arg"
        computed_kinds = ("call", "binary", "unary", "parenthesized")
        if (has_command and argument_node.kind in computed_kinds and not self.looks_like_text(argument_node)
                and is_lua_number(self.evaluated_value(argument_node))):
            return "arg"
        return None

    # ---- Input key bindings
    def build_input_binding_rows(self, input_file_paths):
        """Rows for the commands bound in the Input folder files, read two ways:
          * binding tables, e.g.
              { down = device_commands.CANOPY_Toggle, cockpit_device_id = devices.CANOPY,
                name = _('Toggle Canopy') }
            (a name, cockpit_device_id and at least one INPUT_BINDING_COMMAND_FIELDS field);
          * helper calls, e.g.
              push_button('Radio Power', device_commands.RADIO_Power, ...)
              switch_2('Radio Mode', {...}, device_commands.A, device_commands.B, ...)
            every command passed to the call becomes a row (see rows_for_input_call).
        Each row: Arg Name = the binding's name, Device / Device #, Command / Command #.
        Identical rows (keyboard and joystick profiles repeat bindings) are added once."""
        binding_rows, seen_row_texts = [], set()
        for input_file_path in input_file_paths:
            input_file_key = LuaExecutionContext.file_key(input_file_path)
            self.context.input_file_keys.add(input_file_key)
            self.context.run_lua_file(input_file_path)       # runs its dofile's (devices / commands)
            parsed_file = self.context.parsed_files.get(input_file_key)
            if parsed_file is not None:
                self.with_file_scope(input_file_path,
                                     lambda: self.scan_input_file(parsed_file, binding_rows, seen_row_texts))
        return binding_rows

    def scan_input_file(self, parsed_file, binding_rows, seen_row_texts):
        """Both Input passes over one file: binding tables, then helper calls."""
        self.scan_input_tables(parsed_file, binding_rows, seen_row_texts)
        self.scan_input_calls(parsed_file, binding_rows, seen_row_texts)

    @staticmethod
    def looks_like_text(node):
        """True for a string, a text concatenation or a translated string _("...")."""
        return node.kind == "string" or (node.kind == "binary" and node.operator == "..") or (
            node.kind == "call" and bool(node.arguments) and node.arguments[0].kind == "string"
            and (dotted_name(node.function_expression) or "").split(".")[-1] in TRANSLATION_FUNCTION_NAMES)

    def command_device_index(self):
        """(command name, Command # text) -> (device name, device number) for every command the
        aircraft defines, from where it is stored (device_for_definition_path): e.g.
        per_device_commands.RADIO.RADIO_Power = 3001
            -> ("RADIO_Power", "3001"): ("RADIO", 20).
        Device tables and arg tables are not commands.  Built once: O(numbers defined)."""
        if self.command_device_lookup is None:
            command_lookup = {}
            for variable_path, file_path, number in self.all_numeric_definitions():
                path_segments = split_variable_path(variable_path)
                if not self.is_command_path(path_segments):
                    continue
                lookup_key = (path_segments[-1], format_number_text(number))
                if lookup_key not in command_lookup:
                    command_lookup[lookup_key] = self.device_for_definition_path(variable_path)
            self.command_device_lookup = command_lookup
        return self.command_device_lookup

    @staticmethod
    def is_command_path(path_segments):
        """True for a path such as table.NAME that is not stored under devices or an arg table."""
        if len(path_segments) < 2 or not isinstance(path_segments[-1], str):
            return False
        root_name = str(path_segments[0]).lower()
        return root_name != "devices" and "arg" not in root_name

    def scan_input_calls(self, parsed_file, binding_rows, seen_row_texts):
        """Every call in the file's code - at statement level, inside table constructors
        (e.g. local binds = { push_button(...), switch_2(...), ... }) and passed as arguments,
        in nested blocks too (function bodies are skipped: they only define helpers) - and
        their commands become rows.  One walk over the syntax tree: O(nodes)."""
        found_calls = []
        self.collect_calls_in_statements(parsed_file.statements, found_calls)
        for call_node in found_calls:
            for binding_row in self.rows_for_input_call(call_node):
                row_text = tuple(binding_row[column] for column in TABLE_COLUMNS)
                if row_text not in seen_row_texts:
                    seen_row_texts.add(row_text)
                    binding_rows.append(binding_row)

    @staticmethod
    def collect_calls_in_expression(expression_node, found_calls):
        """Remember every call in an expression, at any depth (not inside function bodies)."""
        kind = expression_node.kind
        if kind == "call":
            found_calls.append(expression_node)
            for argument_node in expression_node.arguments:
                TableRowBuilder.collect_calls_in_expression(argument_node, found_calls)
        elif kind == "table":
            for _key_node, value_node in expression_node.fields:
                TableRowBuilder.collect_calls_in_expression(value_node, found_calls)
        elif kind == "binary":
            TableRowBuilder.collect_calls_in_expression(expression_node.left, found_calls)
            TableRowBuilder.collect_calls_in_expression(expression_node.right, found_calls)
        elif kind in ("unary", "parenthesized"):
            inner_node = expression_node.operand if kind == "unary" else expression_node.inner
            TableRowBuilder.collect_calls_in_expression(inner_node, found_calls)

    @staticmethod
    def nested_statement_lists(statement):
        """The statement lists directly inside a statement (if branches, loop bodies, do blocks)."""
        if statement.kind == "if":
            return [branch_statements for _condition, branch_statements in statement.branches]
        if statement.kind in ("while", "repeat", "numeric_for", "generic_for", "do"):
            return [statement.body]
        return []

    @staticmethod
    def collect_calls_in_statements(statements, found_calls):
        """Collect the calls of statements and nested blocks (not function bodies)."""
        for statement in statements:
            if statement.kind == "call":
                TableRowBuilder.collect_calls_in_expression(statement.expression, found_calls)
            elif statement.kind in ("local", "assign", "return"):
                for value_node in statement.values:
                    TableRowBuilder.collect_calls_in_expression(value_node, found_calls)
            for nested_statements in TableRowBuilder.nested_statement_lists(statement):
                TableRowBuilder.collect_calls_in_statements(nested_statements, found_calls)

    def rows_for_input_call(self, call_node):
        """Rows for one helper call such as push_button('Name', device_commands.X, ...):
          * name    - its first text argument, else the 'name' field of a table argument
          * commands - arguments (and fields of table arguments) whose value is a number the
                       aircraft defines as a command (command_device_index); one row each
          * device  - the cockpit_device_id of a table argument when given, else the device the
                       command is stored under (device_for_definition_path)."""
        name_node, device_node, candidate_nodes = self.parts_of_input_call(call_node)
        command_lookup = self.command_device_index()
        call_rows, seen_command_texts = [], set()
        binding_name = self.plain_text(name_node) if name_node is not None else ""
        for candidate_node in candidate_nodes:
            if candidate_node.raw_text in seen_command_texts:
                continue
            command_value = self.evaluated_value(candidate_node)
            if not is_lua_number(command_value):
                continue
            command_name = self.variable_name_text(candidate_node)
            command_number_text = format_number_text(command_value)
            lookup_key = (command_name, command_number_text)
            if lookup_key not in command_lookup:
                continue                                    # a number, but not a command
            seen_command_texts.add(candidate_node.raw_text)
            call_rows.append(self.input_command_row(binding_name, device_node, candidate_node, command_name,
                                                    command_number_text, command_lookup[lookup_key]))
        return call_rows

    def parts_of_input_call(self, call_node):
        """(name node, device node, nodes that may be commands) of a helper call's arguments."""
        name_node, device_node, candidate_nodes = None, None, []
        for argument_node in call_node.arguments:
            if name_node is None and self.looks_like_text(argument_node):
                name_node = argument_node
            if argument_node.kind == "index":
                candidate_nodes.append(argument_node)
            elif argument_node.kind == "table":
                table_name, table_device, table_candidates = self.table_argument_parts(argument_node)
                name_node = name_node or table_name
                device_node = device_node or table_device
                candidate_nodes += table_candidates
        return name_node, device_node, candidate_nodes

    def table_argument_parts(self, table_node):
        """(name node, device node, nodes that may be commands) of one table argument."""
        name_node = self.name_node_of_table_argument(table_node)
        device_node = self.field_value_node(table_node, ("cockpit_device_id",))
        candidate_nodes = [value_node for _key_node, value_node in table_node.fields if value_node.kind == "index"]
        return name_node, device_node, candidate_nodes

    def name_node_of_table_argument(self, table_node):
        """The 'name' field of a table argument when it is text, else None."""
        table_name_node = self.field_value_node(table_node, ("name",))
        if table_name_node is not None and self.looks_like_text(table_name_node):
            return table_name_node
        return None

    def input_command_row(self, binding_name, device_node, command_node, command_name, command_number_text,
                          command_device):
        """The row for one command of a helper call; command_device is the (device name, device
        number) the command is stored under."""
        command_source = self.source_file_for(command_node)
        if device_node is not None:
            device_text, device_number_text = self.device_name_text(device_node), self.number_text(device_node)
            device_source = self.source_file_for(device_node)
        else:
            device_name, device_number = command_device
            device_text = device_name or ""
            device_number_text = format_number_text(device_number) if device_number is not None else ""
            # a device that is only a command group (no devices entry) is found in the command file
            device_source = self.device_source_file(device_name) or (command_source if device_name else None)
        binding_row = make_table_row({
            "arg_name": binding_name,
            "device_name": device_text,
            "device_number": device_number_text,
            "command_name": command_name,
            "command_number": command_number_text,
        })
        binding_row[INPUT_ROW_MARKER] = True
        binding_row[SOURCE_FILES_MARKER] = (self.scanned_file_path if binding_name else None,
                                            device_source, command_source)
        return binding_row

    def scan_input_tables(self, parsed_file, binding_rows, seen_row_texts):
        """(see build_input_binding_rows)  Values are read back with evaluated_value."""
        self.scanned_file_key = LuaExecutionContext.file_key(parsed_file.file_path)
        self.scanned_file_path = parsed_file.file_path
        return self.scan_input_table_tokens(parsed_file, binding_rows, seen_row_texts)

    def scan_input_table_tokens(self, parsed_file, binding_rows, seen_row_texts):
        """One pass: each outermost table constructor is parsed once; the tables nested in
        it are taken from its syntax tree instead of being parsed again.  O(n)."""
        tokens = parsed_file.tokens
        table_parser = LuaSyntaxParser(tokens, parsed_file.source_text, parsed_file.file_path,
                                       parsed_file.block_end_index, parsed_file.if_branch_indices, [])
        token_index, token_count = 0, len(tokens)
        while token_index < token_count:
            token = tokens[token_index]
            if not (token.kind == "operator" and token.value == "{"):
                token_index += 1
                continue
            table_parser.position = token_index
            try:
                outer_table_node = table_parser.parse_table_constructor()
            except (LuaParseError, RecursionError):
                token_index += 1
                continue
            table_nodes = [outer_table_node] + sorted(nested_table_nodes(outer_table_node, []),
                                                      key=lambda table_node: table_node.first_token_index)
            for table_node in table_nodes:
                self.add_new_binding_rows(self.rows_for_input_binding(table_node), binding_rows, seen_row_texts)
            token_index = outer_table_node.after_last_token_index

    @staticmethod
    def add_new_binding_rows(candidate_rows, binding_rows, seen_row_texts):
        """Append the rows whose text has not been seen yet."""
        for binding_row in candidate_rows:
            row_text = tuple(binding_row[column] for column in TABLE_COLUMNS)
            if row_text not in seen_row_texts:
                seen_row_texts.add(row_text)
                binding_rows.append(binding_row)

    def rows_for_input_binding(self, table_node):
        """Rows for one Input binding table: needs name, cockpit_device_id and at least one
        command field; one row per different command (Arg Name = the binding's name)."""
        named_fields = {key_node.value: value_node for key_node, value_node in table_node.fields
                        if key_node is not None and key_node.kind == "string"}
        if "name" not in named_fields or "cockpit_device_id" not in named_fields:
            return []
        command_nodes, seen_command_texts = [], set()
        for command_field_name in INPUT_BINDING_COMMAND_FIELDS:
            command_node = named_fields.get(command_field_name)
            if command_node is not None and command_node.raw_text not in seen_command_texts:
                seen_command_texts.add(command_node.raw_text)       # identical down / up -> one row
                command_nodes.append(command_node)
        binding_name = self.plain_text(named_fields["name"])
        device_node = named_fields["cockpit_device_id"]
        binding_rows = []
        for command_node in command_nodes:
            binding_row = make_table_row({
                "arg_name": binding_name,
                "device_name": self.device_name_text(device_node),
                "device_number": self.number_text(device_node),
                "command_name": self.variable_name_text(command_node),
                "command_number": self.number_text(command_node),
            })
            binding_row[INPUT_ROW_MARKER] = True
            # the binding's name is written in the Input file itself
            binding_row[SOURCE_FILES_MARKER] = (self.scanned_file_path, self.source_file_for(device_node),
                                                self.source_file_for(command_node))
            binding_rows.append(binding_row)
        return binding_rows

    # ---- args mentioned in other files
    @staticmethod
    def field_value_node(table_node, field_names):
        """The value of the first field of a table constructor whose key is one of field_names
        (written  name = ...  or  ["name"] = ...), or None."""
        for key_node, value_node in table_node.fields:
            if key_node is not None and key_node.kind == "string" and key_node.value in field_names:
                return value_node
        return None

    def arg_value_node(self, value_node):
        """Where the arg is in an assigned value, or None:
             { arg = 404, ... }                  the 'arg' / 'arg_number' field
             make_lamp{ arg = 404, external_arg = 1404 } / make_lamp({ ... })   that field of a table argument
             make_lamp(404, 1404)                the argument at the position of make_lamp's parameter
                                                 named 'arg' (external_arg is never used)"""
        if value_node.kind == "table":
            return self.field_value_node(value_node, ARG_VALUE_FIELD_NAMES)
        if value_node.kind != "call":
            return None
        for argument_node in value_node.arguments:
            if argument_node.kind == "table":
                arg_node = self.field_value_node(argument_node, ARG_VALUE_FIELD_NAMES)
                if arg_node is not None:
                    return arg_node
        return self.argument_at_arg_parameter(value_node)

    def argument_at_arg_parameter(self, call_node):
        """The call's argument at the position of the called function's parameter named 'arg', or None."""
        if call_node.method_name is not None:
            return None
        function_value = self.evaluated_value(call_node.function_expression)
        if not isinstance(function_value, LuaFunction):
            return None
        for parameter_position, parameter_name in enumerate(function_value.definition.parameter_names):
            if parameter_name.lower().strip("_") in ARG_VALUE_FIELD_NAMES \
                    and parameter_position < len(call_node.arguments):
                return call_node.arguments[parameter_position]
        return None

    def arg_number_of(self, arg_node):
        """The Arg # an arg expression gives: a number, or the first number of a table such
        as {404}; None when it is not a number."""
        arg_value = self.evaluated_value(arg_node)
        if isinstance(arg_value, dict):
            arg_value = arg_value.get(1)
        return arg_value if is_lua_number(arg_value) else None

    def collect_arg_mentions(self, parsed_file):
        """Every (variable name, Arg #) found in one file's statements, nested blocks and
        function bodies included.  Values come from evaluated_value (what the Lua produced).
        One walk over the syntax tree: O(statements)."""
        self.scanned_file_key = LuaExecutionContext.file_key(parsed_file.file_path)
        self.scanned_file_path = parsed_file.file_path
        found_mentions = []
        self.visit_statements_for_arg_mentions(parsed_file.statements, found_mentions)
        if is_lamps_file(parsed_file.file_path):
            self.visit_statements_for_lamp_entries(parsed_file.statements, found_mentions)
        return found_mentions

    LAMP_NAME_FIELD_NAMES = ("name", "id", "lamp", "label", "hint")

    def visit_statements_for_lamp_entries(self, statements, found_mentions):
        """lamps.lua only: list entries that give an arg but are not assigned to a variable of
        their own,  lamps = { { name = "MASTER_CAUTION", arg = 404 }, MASTER_ARM = { arg = 12 } }.
        Each gives (name, arg); the name is the entry's name / id field, else its key in the list."""
        for statement in statements:
            kind = statement.kind
            if kind in ("local", "assign"):
                for value_node in statement.values:
                    self.collect_lamp_entries(value_node, None, found_mentions, 0)
            elif kind in ("local_function", "function"):
                self.visit_statements_for_lamp_entries(statement.definition.body_statements, found_mentions)
            elif kind == "if":
                for _condition, branch_statements in statement.branches:
                    self.visit_statements_for_lamp_entries(branch_statements, found_mentions)
            elif kind in ("while", "repeat", "numeric_for", "generic_for", "do"):
                self.visit_statements_for_lamp_entries(statement.body, found_mentions)

    def remember_lamp_table(self, table_node, entry_key, found_mentions):
        """A table with an arg field gives one mention, named by its name field or else the key it sits under."""
        arg_node = self.field_value_node(table_node, ARG_VALUE_FIELD_NAMES)
        if arg_node is None:
            return
        name_node = self.field_value_node(table_node, self.LAMP_NAME_FIELD_NAMES)
        entry_name = self.evaluated_value(name_node) if name_node is not None else entry_key
        if isinstance(entry_name, str) and entry_name.strip():
            self.remember_arg_mention(found_mentions, entry_name.strip(), arg_node)

    def collect_lamp_entries(self, value_node, entry_key, found_mentions, depth):
        """Walk a table constructor; every sub-table with an arg field gives one mention."""
        if value_node is None or depth > 6:
            return
        if value_node.kind == "call":                         # make_lamps{ ... } / make_lamps({ ... })
            for argument_node in value_node.arguments:
                self.collect_lamp_entries(argument_node, entry_key, found_mentions, depth + 1)
            return
        if value_node.kind != "table":
            return
        if depth > 0:
            self.remember_lamp_table(value_node, entry_key, found_mentions)
        for key_node, sub_node in value_node.fields:
            key_text = key_node.value if key_node is not None and key_node.kind == "string" else None
            self.collect_lamp_entries(sub_node, key_text, found_mentions, depth + 1)

    # ---- functions that pass an arg on (read the same way clickabledata.lua's element functions are)
    def collect_assigned_call_arg_mentions(self, statement, found_mentions):
        """NAME = some_function(..., 404, ...): the call is read by its parameter roles."""
        for target_position, target_node in enumerate(statement.targets):
            if target_position < len(statement.values) and statement.values[target_position].kind == "call":
                self.collect_call_arg_mentions(statement.values[target_position],
                                               self.variable_name_text(target_node), found_mentions)

    def call_arg_nodes(self, call_node):
        """(arg nodes, hint node, function label) of a call read as a clickabledata element function
        is: by the called function's parameter roles (from its body and parameter names), or, when
        its definition is unavailable, by guess_parameter_roles - which must then find both a
        device and an arg, so ordinary calls such as print(5) never count."""
        if call_node.method_name is not None:
            return [], None, ""
        function_label = dotted_name(call_node.function_expression) or call_node.function_expression.raw_text
        function_value = self.evaluated_value(call_node.function_expression)
        definition = function_value.definition if isinstance(function_value, LuaFunction) else \
            self.definition_named(function_label)
        if definition is not None:
            roles = self.context.analyze_parameter_roles(definition)
        else:
            roles = self.guess_parameter_roles(call_node.arguments)
            if "device" not in roles.values():
                return [], [], function_label
        _device_node, _command_nodes, arg_nodes = self.argument_nodes_by_role(call_node.arguments, roles)
        # arguments that can name the arg: hint text and parameters with no role of their own
        #   create_caution_lamp(arg_, param_)  <-  create_caution_lamp(26, CautionLights.CPT_LTS_FIRE_RIGHT)
        name_nodes = [argument_node for position, argument_node in enumerate(call_node.arguments)
                      if roles.get(position) in (None, "hint", "name")]
        return arg_nodes, name_nodes, function_label

    def definition_named(self, function_label):
        """The parsed definition of a function known only by its name (its Lua was not run in a way
        that gave the call a function value), or None.  The first definition found wins."""
        short_name = re.split(r"[.:]", function_label)[-1]
        for definition in self.context.function_definitions:
            if definition.name and re.split(r"[.:]", definition.name)[-1] == short_name:
                return definition
        return None

    def name_of_argument(self, argument_node):
        """A name for an arg from one argument of its call: text as it is
        ("Fire Light"), or the last part of a variable written there
        (CautionLights.CPT_LTS_FIRE_RIGHT -> CPT_LTS_FIRE_RIGHT).  None for numbers and other values."""
        if argument_node.kind == "string":
            text_value = argument_node.value
            return text_value.strip() if isinstance(text_value, str) and text_value.strip() else None
        if argument_node.kind in ("name", "index"):
            path_segments = split_variable_path(dotted_name(argument_node) or argument_node.raw_text)
            if path_segments:
                last_segment = path_segments[-1]
                return last_segment if isinstance(last_segment, str) else format_number_text(last_segment)
        evaluated = self.evaluated_value(argument_node)
        return evaluated.strip() if isinstance(evaluated, str) and evaluated.strip() else None

    def collect_call_arg_mentions(self, call_node, variable_name, found_mentions):
        """Each arg a call passes through a function's arg parameter gives (name, Arg #).  The name
        is the variable the call is assigned to, else the call's hint text / first text argument,
        else  function_arg."""
        arg_nodes, name_nodes, function_label = self.call_arg_nodes(call_node)
        if not arg_nodes:
            return
        entry_name = variable_name
        if not entry_name:
            entry_name = next((name for name in (self.name_of_argument(node) for node in name_nodes) if name), None)
        for arg_node in arg_nodes:
            arg_number = self.arg_number_of(arg_node)
            if arg_number is not None:
                found_mentions.append((entry_name or f"{function_label}_{format_number_text(arg_number)}", arg_number))

    def function_names_with_arg_role(self):
        """(names of the functions parsed so far that take an arg, a compiled search for them);
        rebuilt only when more functions were parsed."""
        definitions = self.context.function_definitions
        cached = getattr(self, "_arg_function_cache", None)
        if cached is None or cached[0] != len(definitions):
            names = set()
            for definition in definitions:
                if not definition.name:
                    continue
                try:
                    has_arg_role = "arg" in self.context.analyze_parameter_roles(definition).values()
                except Exception:
                    has_arg_role = False
                if has_arg_role:
                    names.add(re.split(r"[.:]", definition.name)[-1])
            pattern = re.compile(r"\b(?:" + "|".join(re.escape(name) for name in sorted(names)) + r")\b") if names else None
            cached = self._arg_function_cache = (len(definitions), pattern)
        return cached[1]

    def cached_source_text(self, file_path):
        """A file's text, read once per aircraft however often the quick tests look at it."""
        source_cache = self.__dict__.setdefault("_source_text_cache", {})
        if file_path not in source_cache:
            source_cache[file_path] = read_lua_file_text(file_path)
        return source_cache[file_path]

    def source_may_pass_args(self, file_path, source_text):
        """The quick text test that decides whether a file is parsed and run at all: it has an arg
        word, is a lamps.lua, or mentions a function that takes an arg."""
        if is_lamps_file(file_path) or ARG_MENTION_PATTERN.search(source_text) \
                or ARG_FUNCTION_DEFINITION_PATTERN.search(source_text):
            return True
        arg_function_pattern = self.function_names_with_arg_role()
        return bool(arg_function_pattern and arg_function_pattern.search(source_text))

    def remember_arg_mention(self, found_mentions, variable_name, arg_node):
        """Keep (variable name, Arg #) when the arg expression gives a number."""
        arg_number = self.arg_number_of(arg_node)
        if variable_name and arg_number is not None:
            found_mentions.append((variable_name, arg_number))

    def visit_statements_for_arg_mentions(self, statements, found_mentions):
        """Look for args given to variables in statements, nested blocks and function bodies."""
        for statement in statements:
            kind = statement.kind
            if kind in ("local", "assign"):
                self.collect_assignment_arg_mentions(statement, found_mentions)
                self.collect_assigned_call_arg_mentions(statement, found_mentions)
            elif kind == "call":                                 # make_lamp("MASTER_CAUTION", 404)
                self.collect_call_arg_mentions(statement.expression, None, found_mentions)
            elif kind in ("local_function", "function"):
                self.visit_statements_for_arg_mentions(statement.definition.body_statements, found_mentions)
            elif kind == "if":
                for _condition, branch_statements in statement.branches:
                    self.visit_statements_for_arg_mentions(branch_statements, found_mentions)
            elif kind in ("while", "repeat", "numeric_for", "generic_for", "do"):
                self.visit_statements_for_arg_mentions(statement.body, found_mentions)

    def collect_assignment_arg_mentions(self, statement, found_mentions):
        """Args given by one local / assignment statement: NAME.arg = 404, NAME = f{arg = 404},
        NAME = { arg = 404 } or NAME = f(404, ...)."""
        for target_position, target_node in enumerate(statement.targets):
            if target_position >= len(statement.values):
                continue
            value_node = statement.values[target_position]
            if target_node.kind == "index":           # NAME.arg = 404 / NAME.arg_number = 404
                key_value = self.evaluated_value(target_node.key_expression)
                if key_value in ARG_VALUE_FIELD_NAMES:
                    self.remember_arg_mention(found_mentions, self.variable_name_text(target_node.table_expression),
                                              value_node)
                    continue
            arg_node = self.arg_value_node(value_node)
            if arg_node is not None:
                self.remember_arg_mention(found_mentions, self.variable_name_text(target_node), arg_node)

    def build_arg_mention_rows(self, candidate_file_paths, existing_rows):
        """Rows for args mentioned in the aircraft's other .lua files (see ARG_MENTION_PATTERN):
        each found arg becomes a row with Arg # = its value and Arg Name = the variable's
        name (underscores kept).  A file is only parsed and run when a quick text search
        finds one of the arg words in it, so most files cost one read.  An Arg # or name
        already in the table is not added again.  Returns (rows, files that gave rows)."""
        context = self.context
        arg_number_column = GENERATED_VALUE_COLUMN.get("arg_number")
        arg_name_column = GENERATED_VALUE_COLUMN.get("arg_name")
        numbers_in_table = {row.get(arg_number_column, "") for row in existing_rows} - {""}
        names_in_table = {row.get(arg_name_column, "") for row in existing_rows} - {""}
        mention_rows, files_used = [], []
        for _pass in range(2):         # first run every file that defines or mentions args, so a call in
            for candidate_path in candidate_file_paths:      # one file can use a function defined in another
                self.parsed_file_with_arg_words(candidate_path)
        for candidate_path in candidate_file_paths:
            parsed_file = self.parsed_file_with_arg_words(candidate_path)
            if parsed_file is None:
                continue
            file_rows = self.arg_mention_rows_of_file(candidate_path, parsed_file, numbers_in_table, names_in_table)
            mention_rows += file_rows
            if file_rows:
                files_used.append(context.relative_path(candidate_path))
        return mention_rows, files_used

    def parsed_file_with_arg_words(self, candidate_path):
        """The parsed file (run when it was not yet) if a quick text search finds an arg word
        in it, else None."""
        context = self.context
        parsed_file = context.parsed_files.get(LuaExecutionContext.file_key(candidate_path))
        try:
            source_text = parsed_file.source_text if parsed_file else self.cached_source_text(candidate_path)
        except OSError:
            return None
        if not self.source_may_pass_args(candidate_path, source_text):
            return None                                    # no arg word / arg function: never parsed or run
        context.run_lua_file(candidate_path)               # skipped when it already ran
        return context.parsed_files.get(LuaExecutionContext.file_key(candidate_path))

    def arg_mention_rows_of_file(self, candidate_path, parsed_file, numbers_in_table, names_in_table):
        """New rows for the args one file mentions; the two sets are updated with what was added."""
        file_rows = []
        for variable_name, arg_number in self.with_file_scope(
                candidate_path, lambda: self.collect_arg_mentions(parsed_file)):
            number_text = format_number_text(arg_number)
            if number_text in numbers_in_table or variable_name in names_in_table:
                continue
            numbers_in_table.add(number_text)
            names_in_table.add(variable_name)
            mention_row = make_table_row({"arg_number": number_text, "arg_name": variable_name})
            mention_row[SOURCE_FILES_MARKER] = (candidate_path, None, None)
            file_rows.append(mention_row)
        return file_rows

    # ---- arg / command files
    def all_numeric_definitions(self):
        """[(variable path, defining file, number)] including overwritten duplicate keys."""
        definitions = [(variable_path, file_path, number)
                       for variable_path, (file_path, number) in self.context.numeric_definitions.items()]
        return definitions + list(self.context.shadowed_numeric_definitions)

    def build_prefix_index(self):
        """variable path prefix -> files that define something under it.  With it, finding the
        file that defines e.g. device_commands.X is one dictionary lookup instead of a
        comparison with every definition.  O(total path length)."""
        prefix_index = {}
        for variable_path, file_path, number in self.all_numeric_definitions():
            file_key = os.path.normcase(file_path)
            prefix_index.setdefault(variable_path, set()).add(file_key)
            for character_position, character in enumerate(variable_path):
                if character in ".[" and character_position > 0:
                    prefix_index.setdefault(variable_path[:character_position], set()).add(file_key)
        return prefix_index

    def find_definition_files(self, clickabledata_path, element_references, file_name_words):
        """EXTENSION POINT C.  Files that count as arg / command files:
          * files that define a variable the elements use (e.g. device_commands.X), or
          * files whose name contains one of file_name_words ("arg", "command", "cmd").
        clickabledata.lua itself and Input files never count."""
        if self.definition_files_by_path_prefix is None:
            self.definition_files_by_path_prefix = self.build_prefix_index()
        definition_file_keys = set()
        for reference_path in element_references:
            definition_file_keys |= self.definition_files_by_path_prefix.get(reference_path, set())
        for processed_path in self.context.processed_file_paths:
            if any(word in os.path.basename(processed_path).lower() for word in file_name_words):
                definition_file_keys.add(os.path.normcase(processed_path))
        definition_file_keys.discard(LuaExecutionContext.file_key(clickabledata_path))
        definition_file_keys -= self.context.input_file_keys
        return definition_file_keys

    def device_for_definition_path(self, variable_path):
        """EXTENSION POINT B.  Device a command belongs to, from where it is stored:
             per_device_commands.RADIO.X -> ("RADIO", 20)   (id looked up in devices)
             device_commands[20].X            -> ("RADIO", 20)   (name looked up in devices)
             per_device_commands.UNASSIGNED.X  -> ("UNASSIGNED", 0)     (not a device -> id 0)
             device_commands.Button_1         -> (None, None)          (not grouped by device)"""
        path_segments = split_variable_path(variable_path)
        if len(path_segments) < 3:
            return None, None
        devices_table, device_name_by_number = self.device_tables()
        for path_segment in reversed(path_segments[1:-1]):
            if isinstance(path_segment, str) and is_lua_number(devices_table.get(path_segment)):
                return path_segment, devices_table[path_segment]
            if is_lua_number(path_segment) and path_segment in device_name_by_number:
                return device_name_by_number[path_segment], path_segment
        group_name = path_segments[-2]
        return (group_name if isinstance(group_name, str) else format_number_text(group_name)), 0

    def device_tables(self):
        """(devices table, {device number: device name}) - built once per aircraft, not once per command."""
        if self.device_lookup_tables is None:
            devices_table = self.context.global_variables.get("devices")
            devices_table = devices_table if isinstance(devices_table, dict) else {}
            self.device_lookup_tables = (devices_table, {
                device_number: device_name for device_name, device_number in devices_table.items()
                if is_lua_number(device_number) and isinstance(device_name, str)})
        return self.device_lookup_tables

    def build_definition_file_rows(self, clickabledata_path, existing_rows, definition_kind):
        """Rows for every number defined in the arg files (definition_kind "arg":
        Arg # + Arg Name) or command files ("command": Command # + Command, plus the
        device from device_for_definition_path).  Anything already in the table is skipped:
        commands per (Device #, Command #) when grouped by device, otherwise by name - a name
        counts as present only when its row has a number.  Several names may share a number
        (e.g. arg 999 for six lights; command 3001 in two counters): each name gets its row.
        An arg written more than once (the same key twice) uses its FIRST listed value.
        Returns (rows, files used)."""
        context = self.context
        is_command_kind = definition_kind == "command"
        element_references = context.element_command_references if is_command_kind else context.element_arg_references
        file_name_words = COMMAND_FILE_NAME_WORDS if is_command_kind else ARG_FILE_NAME_WORDS
        definition_file_keys = self.find_definition_files(clickabledata_path, element_references, file_name_words)
        if not definition_file_keys:
            return [], []
        new_rows = self.rows_from_definition_files(definition_file_keys, existing_rows, is_command_kind)
        files_used = sorted(context.relative_path(path) for path in context.processed_file_paths
                            if os.path.normcase(path) in definition_file_keys)
        return new_rows, files_used

    def rows_from_definition_files(self, definition_file_keys, existing_rows, is_command_kind):
        """The new table rows for the numbers defined in the given definition files."""
        meanings = ("command_number", "command_name") if is_command_kind else ("arg_number", "arg_name")
        names_in_table, device_command_pairs_in_table = self.numbers_already_in_table(existing_rows, meanings)
        # Args of the table the elements use get their short name (cockpit_args.RADIO_Power_Switch ->
        # RADIO_Power_Switch); args of other tables keep the prefix (external_args.CANOPY_Open).
        element_arg_tables = {split_variable_path(reference)[0]
                              for reference in self.context.element_arg_references if split_variable_path(reference)}
        new_rows = []
        for variable_path, file_path, listed_number in self.definition_candidates(definition_file_keys, is_command_kind):
            number = listed_number if is_command_kind else self.first_listed_number(variable_path, listed_number)
            definition_row = self.definition_row(variable_path, file_path, number, meanings, element_arg_tables,
                                                 names_in_table, device_command_pairs_in_table)
            if definition_row is not None:
                new_rows.append(definition_row)
        return new_rows

    @staticmethod
    def numbers_already_in_table(existing_rows, meanings):
        """(names of rows that have a number, {(Device #, number)}) of the rows already in the table."""
        number_column = GENERATED_VALUE_COLUMN.get(meanings[0])
        name_column = GENERATED_VALUE_COLUMN.get(meanings[1])
        device_number_column = GENERATED_VALUE_COLUMN.get("device_number")
        names_in_table = {existing_row.get(name_column, "") for existing_row in existing_rows
                          if existing_row.get(number_column, "").strip()} - {""}
        device_command_pairs = {(existing_row.get(device_number_column, ""), existing_row.get(number_column, ""))
                                for existing_row in existing_rows}
        return names_in_table, device_command_pairs

    def definition_candidates(self, definition_file_keys, is_command_kind):
        """(variable path, file path, number) of the defined numbers that may become rows: those
        of the definition files that are not counter variables (and, for commands, are stored in
        tables, e.g. device_commands.X or Keys.X, not plain variables)."""
        counter_variable_names = {definition.counter_variable_name for definition in self.context.function_definitions
                                  if definition.counter_variable_name}
        for variable_path, file_path, number in self.all_numeric_definitions():
            if os.path.normcase(file_path) not in definition_file_keys or variable_path in counter_variable_names:
                continue
            if is_command_kind and not re.search(r"[.\[]", variable_path):
                continue
            yield variable_path, file_path, number

    def first_listed_number(self, variable_path, number):
        """The value listed first for this arg (number itself when there is no earlier one)."""
        first_definition = self.context.first_numeric_definitions.get(variable_path)
        return number if first_definition is None else first_definition[1]

    def definition_row(self, variable_path, file_path, number, meanings, element_arg_tables,
                       names_in_table, device_command_pairs_in_table):
        """The table row for one defined number, or None when the table already has it.
        meanings = (number meaning, name meaning); the two sets are updated for a new row."""
        number_meaning, name_meaning = meanings
        is_command_kind = number_meaning == "command_number"
        number_text = format_number_text(number)
        path_segments = split_variable_path(variable_path)
        use_short_name = bool(path_segments) and (is_command_kind or path_segments[0] in element_arg_tables)
        shown_name = path_segments[-1] if use_short_name else variable_path
        shown_name = shown_name if isinstance(shown_name, str) else format_number_text(shown_name)
        values_by_meaning = {number_meaning: number_text, name_meaning: shown_name}
        device_name, device_number = self.device_for_definition_path(variable_path) if is_command_kind else (None, None)
        if device_name is not None:
            device_number_text = format_number_text(device_number)
            if (device_number_text, number_text) in device_command_pairs_in_table:
                return None
            device_command_pairs_in_table.add((device_number_text, number_text))
            values_by_meaning["device_name"] = device_name              # underscores kept
            values_by_meaning["device_number"] = device_number_text
        elif shown_name in names_in_table:
            return None
        names_in_table.add(shown_name)
        definition_row = make_table_row(values_by_meaning)
        definition_row[SOURCE_FILES_MARKER] = self.definition_source_files(is_command_kind, device_name, file_path)
        return definition_row

    def definition_source_files(self, is_command_kind, device_name, file_path):
        """(arg file, device file, command file) the row came from."""
        if not is_command_kind:
            return (file_path, None, None)
        device_source = (self.device_source_file(device_name) or file_path) if device_name is not None else None
        return (None, device_source, file_path)


# Duplicates, per-aircraft corrections, ordering
def source_paths_of_row(source_files):
    """([each file once, in order], [the folder of each, once]) for a row's (arg, device, command) files."""
    file_paths, folder_paths = [], []
    for source_file in source_files:                 # arg, device, command
        if source_file and source_file not in file_paths:
            file_paths.append(source_file)
            folder_path = os.path.dirname(source_file)
            if folder_path not in folder_paths:
                folder_paths.append(folder_path)
    return file_paths, folder_paths


def build_source_rows(table_rows):
    """The Source tab rows, one per table row in the same order, and removes each row's
    SOURCE_FILES_MARKER.  File Name lists the files the row's arg, device and command were
    found in, in that order, each once; Folder Path lists their folders the same way.  O(rows)."""
    source_rows = []
    for table_row in table_rows:
        file_paths, folder_paths = source_paths_of_row(table_row.pop(SOURCE_FILES_MARKER, None) or ())
        source_rows.append({
            SOURCE_FILE_PATHS_KEY: list(file_paths),        # the full paths, for the file drop-down
            "Folder Path": SOURCE_LIST_SEPARATOR.join(folder_paths),
            "File Name": SOURCE_LIST_SEPARATOR.join(os.path.basename(file_path) for file_path in file_paths),
            "Arg #": table_row.get("Arg #", ""), "Arg Name": table_row.get("Arg Name", ""),
            "Device": table_row.get("Device", ""), "Command": table_row.get("Command", ""),
            "Command #": table_row.get("Command #", ""),
        })
    return source_rows


def command_key_of_row(table_row):
    """(Command, Command #) of a row, or None when it has no Command #."""
    command_number = normalize_id_text(table_row.get(GENERATED_VALUE_COLUMN.get("command_number"), ""))
    command_name = table_row.get(GENERATED_VALUE_COLUMN.get("command_name"), "").strip()
    return (command_name, command_number) if command_number else None


def devices_by_command_key(table_rows):
    """{command key: {(device, device #): device source file}} - the devices each command is used with."""
    device_name_column = GENERATED_VALUE_COLUMN.get("device_name")
    device_number_column = GENERATED_VALUE_COLUMN.get("device_number")
    devices_by_command = {}
    for table_row in table_rows:
        key = command_key_of_row(table_row)
        device_name = table_row.get(device_name_column, "").strip()
        device_number = normalize_id_text(table_row.get(device_number_column, ""))
        if key is not None and (device_name or device_number):
            source_files = table_row.get(SOURCE_FILES_MARKER) or (None, None, None)
            devices_by_command.setdefault(key, {}).setdefault((device_name, device_number), source_files[1])
    return devices_by_command


def is_command_only_row(table_row):
    """True for a row with a Command # but no device, arg, type or note."""
    if command_key_of_row(table_row) is None:
        return False
    checked_columns = (GENERATED_VALUE_COLUMN.get("device_name"), GENERATED_VALUE_COLUMN.get("device_number"),
                       GENERATED_VALUE_COLUMN.get("arg_number"), GENERATED_VALUE_COLUMN.get("element_type"),
                       GENERATED_VALUE_COLUMN.get("element_name"))
    return not any(table_row.get(column, "").strip() for column in checked_columns)


def fill_devices_of_command_only_rows(table_rows):
    """Rows with just a command - not a cockpit element (no Type, no Note) and a Command /
    Command # but no Device, Device # or Arg # (a key binding's name may be there) - get the
    device that the other rows use with the same Command and Command #.  Element rows are
    never changed: their device is chosen inside their own function, so another row's
    device could be the wrong one.
      * exactly one device uses it   -> its Device and Device # are filled in (and, for the
                                        Source tab, the file that device was found in);
      * several different devices    -> the device is left blank (it cannot be told which).
    Two passes over the rows with one dictionary: O(rows).  Returns how many were filled."""
    device_name_column = GENERATED_VALUE_COLUMN.get("device_name")
    device_number_column = GENERATED_VALUE_COLUMN.get("device_number")
    devices_by_command = devices_by_command_key(table_rows)
    filled_count = 0
    for table_row in table_rows:
        if not is_command_only_row(table_row):
            continue
        matching_devices = devices_by_command.get(command_key_of_row(table_row), {})
        if len(matching_devices) != 1:
            continue                               # no device, or several: leave it blank
        (device_name, device_number), device_source = next(iter(matching_devices.items()))
        table_row[device_name_column] = device_name
        table_row[device_number_column] = device_number
        arg_source, _old_device_source, command_source = table_row.get(SOURCE_FILES_MARKER) or (None, None, None)
        table_row[SOURCE_FILES_MARKER] = (arg_source, device_source, command_source)
        filled_count += 1
    return filled_count


REFERENCE_TABLE_FILE_SUFFIX = " Reference Table.json"


def reference_table_file_name(chosen_folder):
    """The name Generate gives the table: the chosen folder's name + " Reference Table.json"
    (…/Aircraft Files/MyJet -> "MyJet Reference Table.json"); a drive root gives
    "Reference Table.json".  See chosen_folder_name."""
    folder_name = chosen_folder_name(chosen_folder)
    return f"{folder_name}{REFERENCE_TABLE_FILE_SUFFIX}" if folder_name else REFERENCE_TABLE_FILE_SUFFIX.strip()


class DeviceCommandDeduper:
    """Decides which rows repeat a (Device #, Command #) pair an earlier row already has."""

    def __init__(self):
        self.pairs_from_other_rows = set()
        self.pairs_from_bindings = set()
        self.named_bindings_seen = set()

    def is_duplicate(self, device_command_pair, binding_name, is_input_binding):
        """True when the row repeats an earlier one; otherwise the row is remembered.  Input key
        bindings are separate actions: two bindings with different names on the same device +
        command are both kept."""
        if is_input_binding:
            named_binding = (device_command_pair, binding_name)
            if device_command_pair in self.pairs_from_other_rows or named_binding in self.named_bindings_seen:
                return True
            self.named_bindings_seen.add(named_binding)
            self.pairs_from_bindings.add(device_command_pair)
            return False
        if device_command_pair in self.pairs_from_other_rows or device_command_pair in self.pairs_from_bindings:
            return True
        self.pairs_from_other_rows.add(device_command_pair)
        return False


def remove_duplicate_device_commands(table_rows):
    """Keep only the first row for each (Device #, Command #).  Rows without both numbers
    are always kept.  Input key bindings are separate actions: two bindings with different
    names on the same device + command are both kept (e.g. 'Radio On' / 'Radio Off').
    Also removes the internal Input marker.  O(r).  Returns (kept rows, number removed)."""
    device_number_column = GENERATED_VALUE_COLUMN.get("device_number")
    command_number_column = GENERATED_VALUE_COLUMN.get("command_number")
    binding_name_column = GENERATED_VALUE_COLUMN.get("arg_name")
    deduper = DeviceCommandDeduper()
    kept_rows = []
    for table_row in table_rows:
        is_input_binding = table_row.pop(INPUT_ROW_MARKER, False)
        device_command_pair = (table_row.get(device_number_column, ""), table_row.get(command_number_column, ""))
        has_both_numbers = bool(device_command_pair[0] and device_command_pair[1])
        if has_both_numbers and deduper.is_duplicate(device_command_pair, table_row.get(binding_name_column, ""),
                                                     is_input_binding):
            continue
        kept_rows.append(table_row)
    return kept_rows, len(table_rows) - len(kept_rows)


def find_aircraft_folder(file_path):
    """The aircraft folder of a file: the folder that contains 'Cockpit' (or 'Input'),
    e.g. ...\\Mods\\aircraft\\<aircraft>\\Cockpit\\Scripts\\clickabledata.lua -> ...\\<aircraft>.
    Falls back to the file's own folder when neither marker folder is in the path."""
    absolute_path = os.path.abspath(file_path)
    path_parts = absolute_path.replace("\\", "/").split("/")
    lowered_parts = [part.lower() for part in path_parts]
    for marker_folder in ("cockpit", "input"):
        if marker_folder in lowered_parts:
            marker_position = len(lowered_parts) - 1 - lowered_parts[::-1].index(marker_folder)
            if marker_position > 0:
                return os.path.normpath(absolute_path[:len("/".join(path_parts[:marker_position]))] or os.sep)
    return os.path.dirname(absolute_path)


def folder_contains(outer_folder, inner_path):
    """True when inner_path is outer_folder itself or somewhere inside it."""
    try:
        return os.path.commonpath([os.path.normcase(outer_folder), os.path.normcase(inner_path)]) == \
            os.path.normcase(outer_folder)
    except ValueError:                                   # different drives on Windows
        return False


def choose_corrections_file(corrections_paths, aircraft_file_path):
    """The TABLE_CORRECTIONS_FILE_NAME that applies to the aircraft of aircraft_file_path:
    one in the aircraft folder, inside it, or in a folder above it; the deepest wins.
    None when there is none.  O(number of corrections files)."""
    aircraft_folder = find_aircraft_folder(aircraft_file_path)
    applicable_paths = [corrections_path for corrections_path in corrections_paths
                        if folder_contains(aircraft_folder, corrections_path)
                        or folder_contains(os.path.dirname(corrections_path), aircraft_folder)]
    if not applicable_paths:
        return None
    return max(applicable_paths, key=lambda corrections_path: len(os.path.dirname(corrections_path)))


def valid_correction_entries(loaded_corrections, section_name, warnings):
    """The usable entries of one corrections section (a warning is added for a malformed one)."""
    section_entries = loaded_corrections.get(section_name, [])
    if not isinstance(section_entries, list) or not all(isinstance(entry, dict) for entry in section_entries):
        warnings.append(f"{TABLE_CORRECTIONS_FILE_NAME}: '{section_name}' must be a list of objects - ignored")
        return []
    if section_name == "change_rows":
        return [entry for entry in section_entries
                if isinstance(entry.get("where"), dict) and isinstance(entry.get("set"), dict)]
    return section_entries


def load_table_corrections(corrections_path, warnings):
    """Read a corrections file.  Returns its sections as a dict, or None (with a warning)
    when the file cannot be read or does not have the expected shape."""
    try:
        with open(corrections_path, "r", encoding="utf-8") as corrections_file:
            loaded_corrections = json.load(corrections_file)
    except (OSError, ValueError) as read_error:
        warnings.append(f"{TABLE_CORRECTIONS_FILE_NAME} ignored ({corrections_path}): {read_error}")
        return None
    if not isinstance(loaded_corrections, dict):
        warnings.append(f"{TABLE_CORRECTIONS_FILE_NAME} ignored ({corrections_path}): expected a JSON object")
        return None
    return {section_name: valid_correction_entries(loaded_corrections, section_name, warnings)
            for section_name in TABLE_CORRECTION_SECTIONS}


def row_cell_tuple(row):
    """The cell texts of a row, in column order (to tell whether two rows are the same)."""
    return tuple(row.get(column, "") for column in TABLE_COLUMNS)


def override_rows_to_add(table_corrections, existing_rows, corrections_path=None):
    """The corrections file's "add_rows" that were not generated already (marked as Input
    rows so duplicate removal treats them like key bindings).  O(rows + added rows)."""
    if not table_corrections:
        return []
    existing_row_texts = {row_cell_tuple(existing_row) for existing_row in existing_rows}
    added_rows = []
    for configured_row in table_corrections.get("add_rows", []):
        new_row = {column: str(configured_row.get(column, "")) for column in TABLE_COLUMNS}
        row_text = row_cell_tuple(new_row)
        if row_text not in existing_row_texts:
            existing_row_texts.add(row_text)
            new_row[INPUT_ROW_MARKER] = True
            new_row[SOURCE_FILES_MARKER] = (corrections_path, None, None)   # written in the corrections file
            added_rows.append(new_row)
    return added_rows


def group_correction_rules(table_corrections):
    """{(columns...): {(values...): [("remove", None) | ("set", {column: value})]}} - the rules
    grouped by the columns they test."""
    rules_by_column_group = {}
    for removal_pattern in table_corrections.get("remove_rows", []):
        column_group = tuple(sorted(removal_pattern))
        match_values = tuple(str(removal_pattern[column]) for column in column_group)
        rules_by_column_group.setdefault(column_group, {}).setdefault(match_values, []).append(("remove", None))
    for change_rule in table_corrections.get("change_rows", []):
        column_group = tuple(sorted(change_rule["where"]))
        match_values = tuple(str(change_rule["where"][column]) for column in column_group)
        rules_by_column_group.setdefault(column_group, {}).setdefault(match_values, []).append(
            ("set", change_rule["set"]))
    return rules_by_column_group


def rules_matching_row(table_row, column_group, rules_by_values):
    """The (kind, new values) rules whose column values equal this row's."""
    return rules_by_values.get(tuple(table_row.get(column, "") for column in column_group)) or []


def change_row_values(table_row, new_values):
    """Set the values a change rule gives (as text) in a row."""
    table_row.update({column: str(value) for column, value in new_values.items()})


def apply_rules_to_row(table_row, rules_by_column_group):
    """Apply every matching rule to one row: its values are changed in place.
    Returns (True when a rule removes the row, number of change rules applied)."""
    remove_this_row, changed_count = False, 0
    for column_group, rules_by_values in rules_by_column_group.items():
        for rule_kind, new_values in rules_matching_row(table_row, column_group, rules_by_values):
            if rule_kind == "remove":
                remove_this_row = True
            else:
                change_row_values(table_row, new_values)
                changed_count += 1
    return remove_this_row, changed_count


def apply_row_corrections(table_rows, table_corrections):
    """Apply "remove_rows" and "change_rows".  Rules are grouped by the columns they test, so
    every row needs one dictionary lookup per group:  O(r x number of column groups).
    Returns (rows, removed count, changed count)."""
    if not table_corrections:
        return table_rows, 0, 0
    rules_by_column_group = group_correction_rules(table_corrections)
    corrected_rows, removed_count, changed_count = [], 0, 0
    for table_row in table_rows:
        remove_this_row, row_changes = apply_rules_to_row(table_row, rules_by_column_group)
        changed_count += row_changes
        if remove_this_row:
            removed_count += 1
        else:
            corrected_rows.append(table_row)
    return corrected_rows, removed_count, changed_count


def order_generated_rows(table_rows):
    """Rows with an Arg # first, sorted by Arg #; then every other row sorted by Device #
    and Command # (blank numbers last).  Ties keep their generated order.  O(r log r)."""
    arg_number_column = GENERATED_VALUE_COLUMN.get("arg_number")
    device_number_column = GENERATED_VALUE_COLUMN.get("device_number")
    command_number_column = GENERATED_VALUE_COLUMN.get("command_number")
    infinity = float("inf")

    def number_or_last(text_value):
        """Sort key for one cell of order_generated_rows: its number, or infinity for blanks / text
        so those rows go after every numbered row."""
        number = parse_number_or_none(text_value)
        return infinity if number is None else number

    rows_with_arg = [table_row for table_row in table_rows
                     if parse_number_or_none(table_row.get(arg_number_column)) is not None]
    rows_without_arg = [table_row for table_row in table_rows
                        if parse_number_or_none(table_row.get(arg_number_column)) is None]
    rows_with_arg.sort(key=lambda table_row: parse_number_or_none(table_row.get(arg_number_column)))
    rows_without_arg.sort(key=lambda table_row: (number_or_last(table_row.get(device_number_column)),
                                                 number_or_last(table_row.get(command_number_column))))
    return rows_with_arg + rows_without_arg


# Generate: the whole pipeline
class GenerationResult:
    """Everything one Generate run produces (rows, mapping, warnings, counts, files, viewports)."""
    def __init__(self):
        """Everything Generate produces: the rows, the function mapping, warnings, counts per
        stage (elements, bindings, arg / command rows, duplicates, corrections), the files
        used and the viewport calls."""
        self.clickabledata_paths = []
        self.table_rows = []
        self.function_mapping = []
        self.warnings = []
        self.unmapped_function_names = set()
        self.element_count = 0
        self.input_file_paths = []
        self.arg_file_paths = []
        self.command_file_paths = []
        self.corrections_file_paths = []     # table_corrections.json files that were applied
        self.arg_mention_file_paths = []     # other .lua files whose arg mentions became rows
        self.viewport_calls = []            # (text passed, file path) per try_find_assigned_viewport() call
        self.source_rows = []               # Source tab: one row per table row, same order
        self.file_variables = {}            # file path -> [(variable name, value text)] (Source tab)
        self.function_return_types = {}     # function name -> return classes (Build Device type)
        self.element_details = {}           # element name -> position count / step (Build Device)
        self.discovered_devices = {}        # device name -> device # text ("" when unknown), all aircraft
        self.vehicle_names = []             # first parameter of every make_flyable() call in entry.lua


# The Input folder is searched starting with its keyboard folder: those files are processed
# first, so when the keyboard and joystick profiles bind the same command, the keyboard
# binding is the one kept (and the one the Source tab names).
FIRST_INPUT_FOLDER_NAME = "keyboard"


def input_file_order(input_file_path):
    """Sort key for Input files: files inside a folder named FIRST_INPUT_FOLDER_NAME
    ('keyboard') first, then every other Input file; alphabetical within each group."""
    folder_names = [part.lower() for part in os.path.dirname(os.path.abspath(input_file_path)).replace("\\", "/").split("/")]
    return (0 if FIRST_INPUT_FOLDER_NAME in folder_names else 1, input_file_path.lower())


def categories_of_lua_search_file(lowered_file_name, is_input_folder):
    """Which lists a file found by find_aircraft_files belongs to."""
    if lowered_file_name == TABLE_CORRECTIONS_FILE_NAME.lower():
        return ["corrections"]
    if not lowered_file_name.endswith(".lua"):
        return []
    categories = ["lua"]
    if lowered_file_name == "clickabledata.lua":
        categories.append("clickabledata")
    if is_input_folder:
        categories.append("input")
    return categories


def find_aircraft_files(search_root_folder):
    """Walk the folder ONCE and sort what is found into:
         lua_file_paths        every .lua file (for resolving dofile paths)
         clickabledata_paths   every clickabledata.lua (one aircraft each)
         input_file_paths      every .lua file inside a folder named 'Input'
         corrections_paths     every TABLE_CORRECTIONS_FILE_NAME (optional hand corrections)
    The .lua list is also what the viewport search looks through."""
    paths_by_category = {"lua": [], "clickabledata": [], "input": [], "corrections": []}
    root_folder_name = os.path.basename(search_root_folder).lower()
    visited_real_folders = set()
    for folder_path, sub_folders, file_names in os.walk(search_root_folder, followlinks=True):
        real_folder = os.path.normcase(os.path.realpath(folder_path))
        if real_folder in visited_real_folders:          # a link back into a folder already searched
            sub_folders[:] = []
            continue
        visited_real_folders.add(real_folder)
        folder_parts = [root_folder_name] + os.path.relpath(folder_path, search_root_folder).lower().replace(
            "\\", "/").split("/")
        is_input_folder = "input" in folder_parts
        for file_name in file_names:
            for category in categories_of_lua_search_file(file_name.lower(), is_input_folder):
                paths_by_category[category].append(os.path.join(folder_path, file_name))
    return (paths_by_category["lua"], sorted(paths_by_category["clickabledata"]),
            sorted(paths_by_category["input"], key=input_file_order), sorted(paths_by_category["corrections"]))


# Viewport search:  try_find_assigned_viewport("...")
# DCS cockpit scripts call  try_find_assigned_viewport("F4E_LEFT_MFCD")  (sometimes with a
# second, fallback name) to hook an indicator to a monitor viewport.  Generate lists the
# text passed in every such call in the folder's .lua files, for the Viewport tab.
#
# Cost: only .lua files are searched (the list comes from the single folder walk in
# find_aircraft_files), and each is opened once.  A .lua file that is really compiled Lua
# bytecode (some modules ship those) is recognised from its first few KB and skipped; a
# text file is only tokenized when a plain substring test shows it mentions the function
# at all, so the expensive work is limited to the few files that matter.
# Overall O(total size of the .lua files).
VIEWPORT_FUNCTION_NAME = "try_find_assigned_viewport"


BINARY_PROBE_SIZE = 4096                     # bytes read to decide text vs. binary


def read_text_if_it_mentions(file_path, searched_bytes):
    """Return the decoded text of a TEXT file that contains searched_bytes, else None.
    A NUL byte in the first BINARY_PROBE_SIZE bytes marks the file as binary."""
    try:
        with open(file_path, "rb") as opened_file:
            first_block = opened_file.read(BINARY_PROBE_SIZE)
            if b"\0" in first_block:
                return None                  # binary: stop reading here
            file_bytes = first_block + opened_file.read()
    except OSError:
        return None
    if searched_bytes not in file_bytes:     # fast C-level substring test
        return None
    try:
        return file_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        return file_bytes.decode("latin-1")


def bracket_depth_change(token):
    """+1 for an opening bracket token, -1 for a closing one, 0 for any other token."""
    if token.kind != "operator":
        return 0
    if token.value in "([{":
        return 1
    return -1 if token.value in ")]}" else 0


def split_call_arguments(tokens, name_token_index):
    """The token lists of the arguments of the call that starts after tokens[name_token_index]
    (which is followed by '('); None when the call is not closed before the end of the file."""
    argument_token_lists, argument_tokens, nesting_depth = [], [], 0
    for token in tokens[name_token_index + 2:]:
        if token.kind == "end_of_file":
            return None
        depth_change = bracket_depth_change(token)
        if depth_change < 0 and nesting_depth == 0:             # the call's closing ')'
            break
        nesting_depth += depth_change
        if nesting_depth == 0 and token.kind == "operator" and token.value == ",":
            argument_token_lists.append(argument_tokens)
            argument_tokens = []
            continue
        argument_tokens.append(token)
    argument_token_lists.append(argument_tokens)
    return argument_token_lists


def argument_text(argument_tokens, source_text):
    """One call argument as text: a lone string gives its value (no quotes), anything else the
    expression as written (white space collapsed)."""
    if len(argument_tokens) == 1 and argument_tokens[0].kind == "string":
        return argument_tokens[0].value
    return " ".join(source_text[argument_tokens[0].start_offset:argument_tokens[-1].end_offset].split())


def call_argument_texts(tokens, source_text, name_token_index):
    """The arguments of one call starting at tokens[name_token_index], as a list of texts.
    A string argument gives its value (without quotes); any other argument gives the
    expression as written.  Returns None when the name is not followed by a call (e.g. a
    definition).  One pass over the call's tokens."""
    following_token = tokens[name_token_index + 1]
    if following_token.kind == "string":                       # f"NAME" call syntax
        return [following_token.value]
    if not (following_token.kind == "operator" and following_token.value == "("):
        return None
    argument_token_lists = split_call_arguments(tokens, name_token_index)
    if argument_token_lists is None:
        return None
    return [argument_text(argument_tokens, source_text) for argument_tokens in argument_token_lists
            if argument_tokens]


def follows_function_keyword(tokens, token_index):
    """True when the token after the word 'function' is at token_index (a definition, not a call)."""
    if token_index == 0:
        return False
    previous_token = tokens[token_index - 1]
    return previous_token.kind == "name" and previous_token.value == "function"


def calls_in_tokens(tokens, source_text, function_name, full_file_path):
    """[(argument texts, file path)] for every call of function_name in one file's tokens."""
    function_calls = []
    for token_index in range(len(tokens) - 1):
        token = tokens[token_index]
        if token.kind != "name" or token.value != function_name or follows_function_keyword(tokens, token_index):
            continue
        argument_texts = call_argument_texts(tokens, source_text, token_index)
        if argument_texts is not None:
            function_calls.append((argument_texts, full_file_path))
    return function_calls


def find_function_calls(file_paths, function_name):
    """Every call of function_name in the given files, in file order then source order, as
    (list of argument texts, full path of the file holding the call).  Comments are ignored
    (the Lua tokenizer drops them) and the function's own definition ('function NAME(...)')
    is not a call.  Each file is read once and only tokenized when it mentions the name."""
    searched_bytes = function_name.encode("ascii")
    function_calls = []
    for file_path in file_paths:
        source_text = read_text_if_it_mentions(file_path, searched_bytes)
        if source_text is None:
            continue
        full_file_path = os.path.abspath(file_path)              # shown in the File column
        function_calls += calls_in_tokens(tokenize_lua_source(source_text), source_text, function_name,
                                          full_file_path)
    return function_calls


def find_viewport_calls(file_paths):
    """Every call of VIEWPORT_FUNCTION_NAME in the given files, as (text passed to it - several
    arguments joined with ", " -, full path of the file holding the call), for the Viewport
    tab.  See find_function_calls."""
    return [(", ".join(argument_texts), file_path)
            for argument_texts, file_path in find_function_calls(file_paths, VIEWPORT_FUNCTION_NAME)]


def merge_viewport_calls(listed_viewport_calls, additional_viewport_calls):
    """Table > Load additional viewports: the listed calls followed by every additional call
    whose viewport text is not listed yet (a viewport is never repeated, whichever file it
    comes from).  Returns (merged calls, number added).  O(listed + additional), one set."""
    listed_viewport_texts = {viewport_text for viewport_text, _file_path in listed_viewport_calls}
    merged_calls = list(listed_viewport_calls)
    for viewport_text, file_path in additional_viewport_calls:
        if viewport_text not in listed_viewport_texts:
            listed_viewport_texts.add(viewport_text)
            merged_calls.append((viewport_text, file_path))
    return merged_calls, len(merged_calls) - len(listed_viewport_calls)


# Vehicle search:  make_flyable('NAME', ...)  in entry.lua
# A module's entry.lua calls make_flyable once per vehicle the module lets the player fly;
# the first parameter is the vehicle's name.  Generate lists those names (each once, in
# file then source order) for the Vehicles field of the interface header.
VEHICLE_ENTRY_FILE_NAME = "entry.lua"


VEHICLE_FUNCTION_NAME = "make_flyable"


def find_flyable_vehicle_names(lua_file_paths):
    """The first parameter of every VEHICLE_FUNCTION_NAME call in the files named
    VEHICLE_ENTRY_FILE_NAME, each name once, in file then source order.  Only those files are
    opened; O(their size)."""
    entry_file_paths = sorted(file_path for file_path in lua_file_paths
                              if os.path.basename(file_path).lower() == VEHICLE_ENTRY_FILE_NAME)
    vehicle_names = {}                                           # a dict keeps first-seen order
    for argument_texts, _file_path in find_function_calls(entry_file_paths, VEHICLE_FUNCTION_NAME):
        if argument_texts and argument_texts[0].strip():
            vehicle_names.setdefault(argument_texts[0].strip(), None)
    return list(vehicle_names)


FUNCTION_MAPPING_ROLES = ("hint", "device", "command", "arg")


def function_mapping_entry(execution_context, definition, parameter_roles):
    """The View > Function Mapping entry of one function."""
    parameters_by_role = {role: [definition.parameter_names[position] for position in sorted(parameter_roles)
                                 if parameter_roles[position] == role]
                          for role in FUNCTION_MAPPING_ROLES}
    return {
        "function": definition.name,
        "parameters": definition.parameter_names,
        "hint": parameters_by_role["hint"],
        "device": parameters_by_role["device"],
        "commands": parameters_by_role["command"],
        "args": parameters_by_role["arg"],
        "file": execution_context.relative_path(definition.source_path),
    }


def build_function_mapping(execution_context, already_listed):
    """For View > Function Mapping: every named function with a hint/device/command/arg parameter."""
    mapping_entries = []
    for definition in execution_context.function_definitions:
        if not definition.name:
            continue
        parameter_roles = execution_context.analyze_parameter_roles(definition)
        if not set(parameter_roles.values()) & set(FUNCTION_MAPPING_ROLES):
            continue
        listing_key = (definition.name, os.path.normcase(definition.source_path))
        if listing_key in already_listed:
            continue
        already_listed.add(listing_key)
        mapping_entries.append(function_mapping_entry(execution_context, definition, parameter_roles))
    return mapping_entries


class TableGenerator:
    """Builds the whole reference table for every aircraft under one folder (see
    generate_table_from_folder).  One aircraft job = one clickabledata.lua plus the Input files and
    other .lua files that belong to it; its rows and statistics are added to self.result."""

    def __init__(self, search_root_folder):
        self.search_root_folder = os.path.abspath(search_root_folder)
        (self.lua_file_paths, self.clickabledata_paths,
         self.input_file_paths, self.corrections_paths) = find_aircraft_files(self.search_root_folder)
        self.file_locator = LuaFileLocator(self.lua_file_paths)
        self.result = GenerationResult()
        self.result.clickabledata_paths = self.clickabledata_paths
        self.functions_listed = set()
        self.input_files_by_clickabledata = {path: [] for path in self.clickabledata_paths}
        self.other_files_by_clickabledata = {path: [] for path in self.clickabledata_paths}

    def closest_clickabledata(self, file_path):
        """The clickabledata.lua sharing the most folders with file_path."""
        return max(self.clickabledata_paths, key=lambda clickabledata_path: LuaFileLocator.shared_folder_length(
            os.path.dirname(clickabledata_path), file_path))

    def assign_files_to_aircraft(self):
        """Every Input file and every other .lua file belongs to the clickabledata.lua it shares
        the most folders with."""
        if not self.clickabledata_paths:
            return
        for input_file_path in self.input_file_paths:
            self.input_files_by_clickabledata[self.closest_clickabledata(input_file_path)].append(input_file_path)
        input_or_clickable_keys = {LuaExecutionContext.file_key(path)
                                   for path in self.input_file_paths + self.clickabledata_paths}
        for other_file_path in sorted(self.lua_file_paths):
            if LuaExecutionContext.file_key(other_file_path) in input_or_clickable_keys:
                continue
            if is_lamps_file(other_file_path):            # a lamps.lua found in ANY subfolder is used by every aircraft
                for other_files in self.other_files_by_clickabledata.values():
                    other_files.append(other_file_path)
            else:
                self.other_files_by_clickabledata[self.closest_clickabledata(other_file_path)].append(other_file_path)

    def aircraft_jobs(self):
        """[(clickabledata.lua or None, its Input files)] - an Input folder on its own still works."""
        if self.input_file_paths and not self.clickabledata_paths:
            return [(None, self.input_file_paths)]
        return [(path, self.input_files_by_clickabledata[path]) for path in self.clickabledata_paths]

    def run(self):
        """Process every aircraft found in the folder, then look up the viewports and flyable vehicles."""
        self.assign_files_to_aircraft()
        for clickabledata_path, aircraft_input_files in self.aircraft_jobs():
            self.process_aircraft(clickabledata_path, aircraft_input_files)
        result = self.result
        result.viewport_calls = find_viewport_calls(sorted(self.lua_file_paths))             # step 9 (.lua only)
        result.vehicle_names = find_flyable_vehicle_names(self.lua_file_paths)               # step 9: Vehicles
        if SORT_GENERATED_ROWS:                                                              # step 8
            result.table_rows = order_generated_rows(result.table_rows)
        result.source_rows = build_source_rows(result.table_rows)                            # step 10
        result.function_mapping.sort(key=lambda mapping_entry: mapping_entry["function"].lower())
        return result

    def relative_path(self, file_path):
        """A file path relative to the folder that was searched."""
        return os.path.relpath(file_path, self.search_root_folder)

    def process_aircraft(self, clickabledata_path, aircraft_input_files):
        """Steps 2-7 for one aircraft: element, Input, command, arg and arg-mention rows, then
        duplicate removal and the aircraft's corrections file."""
        result = self.result
        execution_context = LuaExecutionContext(self.search_root_folder, self.file_locator)
        row_builder = TableRowBuilder(execution_context)
        aircraft_rows = []
        if clickabledata_path:
            execution_context.run_lua_file(clickabledata_path)                          # step 2
            element_rows, element_count = row_builder.build_element_rows(clickabledata_path)   # step 3
            aircraft_rows += element_rows
            result.element_count += element_count
        binding_rows = row_builder.build_input_binding_rows(aircraft_input_files)       # step 4
        corrections_path = choose_corrections_file(self.corrections_paths,
                                                   clickabledata_path or aircraft_input_files[0])
        table_corrections = (load_table_corrections(corrections_path, execution_context.warnings)
                             if corrections_path else None)
        added_rows = override_rows_to_add(table_corrections, aircraft_rows + binding_rows, corrections_path)
        aircraft_rows += binding_rows + added_rows
        result.input_file_paths += [self.relative_path(path) for path in aircraft_input_files]
        if clickabledata_path:
            self.add_command_rows(execution_context, row_builder, clickabledata_path, aircraft_rows)
        fill_devices_of_command_only_rows(aircraft_rows)                                       # step 6
        aircraft_rows, _duplicates = remove_duplicate_device_commands(aircraft_rows)       # step 6
        if clickabledata_path:
            self.add_arg_rows(row_builder, clickabledata_path, aircraft_rows)
        aircraft_rows, _removed, _changed = apply_row_corrections(aircraft_rows, table_corrections)  # step 7
        if table_corrections:
            result.corrections_file_paths.append(self.relative_path(corrections_path))
        self.record_aircraft_totals(execution_context, row_builder, aircraft_rows)
        warning_prefix = f"{self.relative_path(clickabledata_path)}: " if clickabledata_path else ""
        result.warnings += [warning_prefix + warning for warning in execution_context.warnings]

    def add_command_rows(self, execution_context, row_builder, clickabledata_path, aircraft_rows):
        """Step 5: rows from the command definition files."""
        result = self.result
        command_rows, files_used = row_builder.build_definition_file_rows(clickabledata_path, aircraft_rows, "command")
        aircraft_rows += command_rows
        result.command_file_paths += [path for path in files_used if path not in result.command_file_paths]
        result.function_mapping += build_function_mapping(execution_context, self.functions_listed)

    def run_lamps_files(self, row_builder, clickabledata_path):
        """Run every lamps.lua beside the clickabledata file; a failure becomes a warning."""
        for lamps_path in self.other_files_by_clickabledata[clickabledata_path]:
            if is_lamps_file(lamps_path):
                try:
                    row_builder.context.run_lua_file(lamps_path)
                except Exception as error:
                    row_builder.context.warnings.append(f"{self.relative_path(lamps_path)}: {error}")

    def add_arg_rows(self, row_builder, clickabledata_path, aircraft_rows):
        """Step 5 (after duplicate removal): an arg whose only element row was removed as a
        duplicate (e.g. a variant branch with the same device / command) still gets its row."""
        result = self.result
        other_files = self.other_files_by_clickabledata[clickabledata_path]
        self.run_lamps_files(row_builder, clickabledata_path)
        lamps_rows, lamps_files = row_builder.build_arg_mention_rows(      # lamp names first: they read best
            [path for path in other_files if is_lamps_file(path)], aircraft_rows)
        aircraft_rows += lamps_rows
        add_new_paths(result.arg_mention_file_paths, lamps_files)
        arg_rows, files_used = row_builder.build_definition_file_rows(clickabledata_path, aircraft_rows, "arg")
        aircraft_rows += arg_rows
        add_new_paths(result.arg_file_paths, files_used)
        mention_rows, mention_files = row_builder.build_arg_mention_rows(other_files, aircraft_rows)
        aircraft_rows += mention_rows
        add_new_paths(result.arg_mention_file_paths, mention_files)

    def record_aircraft_totals(self, execution_context, row_builder, aircraft_rows):
        """Add one aircraft's rows, file counts, function types, variables and devices to the result."""
        result = self.result
        result.table_rows += aircraft_rows
        result.unmapped_function_names |= execution_context.unmapped_function_names
        for function_name, return_classes in row_builder.function_return_types.items():
            result.function_return_types.setdefault(function_name, return_classes)
        self.record_file_variables(execution_context)
        self.record_discovered_devices(execution_context, aircraft_rows)
        result.element_details.update(row_builder.element_details)

    def record_file_variables(self, execution_context):
        """Every variable each file defined (name and value), for the Source tab's file view."""
        file_variables = self.result.file_variables
        for variable_path, (file_path, number) in execution_context.numeric_definitions.items():
            file_variables.setdefault(file_path, []).append((variable_path, format_number_text(number)))
        for variable_path, file_path, number in execution_context.shadowed_numeric_definitions:
            file_variables.setdefault(file_path, []).append((variable_path, format_number_text(number)))

    def record_discovered_devices(self, execution_context, aircraft_rows):
        """Every device name discovered: the aircraft's devices table, then the rows' Device column
        (which also holds command groups that are not in the devices table, e.g. UNASSIGNED)."""
        discovered_devices = self.result.discovered_devices
        devices_table = execution_context.global_variables.get("devices")
        for device_name, device_number in (devices_table.items() if isinstance(devices_table, dict) else ()):
            if isinstance(device_name, str) and device_name.strip():
                discovered_devices.setdefault(device_name.strip(), self.device_number_text(device_number))
        for table_row in aircraft_rows:
            device_name = table_row.get("Device", "").strip()
            if device_name and not discovered_devices.get(device_name):
                discovered_devices[device_name] = normalize_id_text(table_row.get("Device #", ""))

    @staticmethod
    def device_number_text(device_number):
        """A device number as text, '' when it is not a number."""
        return format_number_text(device_number) if is_lua_number(device_number) else ""


def generate_table_from_folder(search_root_folder):
    """Table > Generate: build the whole table for every aircraft under the chosen folder.
    Walks the folder once, then for each clickabledata.lua runs its Lua, builds element /
    Input / arg / command rows, removes duplicates and applies that aircraft's optional
    corrections file; finally lists viewport calls and sorts the rows. Returns a
    GenerationResult."""
    return TableGenerator(search_root_folder).run()


COMMAND_TABLE_TAB_LABEL = "Current Data"           # the current reference table (generated / loaded)


OLD_REFERENCE_TAB_LABEL = "Old References"      # an earlier reference table, to compare against


MISMATCHED_TAB_LABEL = "Mismatched"             # rows whose numbers changed between the two


# A CommandTablePanel works in one of two roles:
#   CURRENT_REFERENCE_ROLE  the Reference tab: Generate, Build Device, Auto-fill, viewports
#   OLD_REFERENCE_ROLE      the Old References tab: same table, no buttons; its Load reads
#                           only the table part of a file and its Save replaces only that part
CURRENT_REFERENCE_ROLE = "current"


OLD_REFERENCE_ROLE = "old"


# Blue marks a row that differs between Reference and Old References (it wins over green).
MISMATCHED_ROW_BACKGROUND = {"dark": "#1f4f99", "grayscale": "#2f5c99", "default": "#b8d4ff"}


# The Mismatched tab: old values from Old References, new values from Reference.
MISMATCHED_COLUMNS = ["Old Arg #", "New Arg #", "Arg Name", "Old Device", "New Device",
                      "Old Device #", "New Device #", "Old Command #", "New Command #"]


MISMATCHED_COLUMN_IDS = [f"mismatched_column_{position}" for position in range(len(MISMATCHED_COLUMNS))]


MISMATCHED_COLUMN_WIDTHS = [80, 80, 240, 170, 170, 95, 95, 110, 110]


# Clicking one of these headers also sorts each group's rows by the second column.
MISMATCHED_SECONDARY_SORT = {"Old Device": "Old Command #", "Old Device #": "Old Command #",
                             "New Device": "New Command #", "New Device #": "New Command #"}


# The Reference / Old References tables show the 8 TABLE_COLUMNS.  A row whose Arg # /
# Device # / Command # already exist in a device of the Helios profile is shown green.
# ADDED_COLUMN is only the key older table files used for that mark; loading ignores it.
ADDED_COLUMN = "Added"


TABLE_TAB_COLUMNS = list(TABLE_COLUMNS)


TABLE_TAB_COLUMN_IDS = [f"table_tab_column_{position}" for position in range(len(TABLE_TAB_COLUMNS))]


TABLE_TAB_COLUMN_WIDTHS = list(TREEVIEW_COLUMN_WIDTHS)


ADDED_ROW_BACKGROUND = {"dark": "#1f4a2e", "grayscale": "#1f4a2e",
                        "default": "#cdeed6"}   # green, per theme


# Build Device: the default device type for the class an element returns.
CLASS_TYPE_TO_HELIOS_TYPE = {
    "class_type.BTN": DCS_LEADER + "PushButton",
    "class_type.TUMB": DCS_LEADER + "Switch",
    "class_type.LEV": DCS_LEADER + "Axis",
}


# Element-function parameters that give a switch's number of positions and the step
# between position values (e.g. multiposition_switch(hint_, device_, command_, arg_, count_, delta_)).
POSITION_COUNT_PARAMETER_NAMES = ("count",)        # compared without underscores / case


POSITION_STEP_PARAMETER_NAMES = ("delta",)


# Element-function parameters that give a 3-position switch's values: value1_ (the
# minimum), value2_ (the middle position) and value3_ (the maximum).  When all three are
# given and the element is built as a Switch, it gets exactly these 3 positions.
POSITION_VALUE_PARAMETER_NAMES = ("value1", "value2", "value3")


# Table files are saved as  {"table": [row, ...], "viewports": [{"Viewport": ..., "File": ...}]}.
# Older files that are just a list of rows still load (table only).
TABLE_FILE_TABLE_KEY = "table"


TABLE_FILE_VIEWPORTS_KEY = "viewports"


# A Reference table file also keeps what Generate learned about the element functions:
#   "function_return_types": {function name: ["class_type.TUMB", ...]}
#   "element_details":       {element name: {"position_count": 5, "position_step": 0.1,
#                                            "position_values": [-1, 0, 1]}}
TABLE_FILE_RETURN_TYPES_KEY = "function_return_types"


TABLE_FILE_ELEMENT_DETAILS_KEY = "element_details"


#   "device_names": [{"Device": "ADI_ARU_11_A", "Device #": "44"}, ...]   every device name
#   Generate discovered, alphabetically (for Build Device's Device drop-down)
TABLE_FILE_DEVICE_NAMES_KEY = "device_names"


def sorted_device_names(device_numbers):
    """Device names in alphabetical order (upper / lower case ignored, then exact text)."""
    return sorted(device_numbers, key=lambda device_name: (device_name.lower(), device_name))


VIEWPORT_FILE_FIELDS = ("Viewport", "File")


# Every combination of the three numbers a table row can have, as (arg, device, command).
ID_MATCH_PATTERNS = [(True, True, True), (True, True, False), (True, False, True), (False, True, True),
                     (True, False, False), (False, True, False), (False, False, True)]


def normalize_id_text(value):
    """'3001', 3001, 3001.0 and ' 3001 ' all become '3001'; blanks become ''."""
    text_value = "" if value is None else str(value).strip()
    if not text_value:
        return ""
    try:
        number = float(text_value)
    except ValueError:
        return text_value
    return str(int(number)) if number.is_integer() else str(number)


class FunctionIdCollector:
    """Sorts every id found in a Helios function's data into arg, device and action id sets."""

    ACTION_ID_KEYS = ("actionId", "pushId", "releaseId", "_switchDefaultActionId")

    def __init__(self):
        self.arg_ids = set()
        self.device_ids = set()
        self.action_ids = set()

    def walk(self, node, inside_exports):
        """Walk a function's data recursively, sorting every id found into the arg / device / action sets."""
        if isinstance(node, list):
            for item in node:
                self.walk(item, inside_exports)
        elif isinstance(node, dict):
            for key, value in node.items():
                if key == "exports":
                    self.walk(value, True)
                elif not self.collect_id(key, value, inside_exports):
                    self.walk(value, inside_exports)

    def collect_id(self, key, value, inside_exports):
        """Store value when key names an id; False when it does not."""
        if key == "deviceId":
            self.device_ids.add(normalize_id_text(value))
        elif key in self.ACTION_ID_KEYS:
            self.action_ids.add(normalize_id_text(value))
        elif key == "id" and inside_exports:
            self.arg_ids.add(normalize_id_text(value))
        else:
            return False
        return True


def collect_function_ids(function):
    """All ids a Helios function holds, wherever its type keeps them:
         arg ids     every exports[*].id
         device ids  every deviceId (buttons, actions, top level)
         action ids  every actionId / pushId / releaseId (positions, buttons, actions)
    One walk over the function's data.  Returns three sets of normalized texts."""
    collector = FunctionIdCollector()
    collector.walk(function, False)
    for id_set in (collector.arg_ids, collector.device_ids, collector.action_ids):
        id_set.discard("")
    return collector.arg_ids, collector.device_ids, collector.action_ids


def function_match_keys(function):
    """Every match key of one device: one for each combination of its ids that
    ID_MATCH_PATTERNS allows (a pattern that needs an id kind the device lacks is skipped)."""
    id_lists = collect_function_ids(function)
    for pattern in ID_MATCH_PATTERNS:
        if not all(ids or not is_used for is_used, ids in zip(pattern, id_lists)):
            continue
        id_choices = [ids if is_used else ("",) for is_used, ids in zip(pattern, id_lists)]
        for id_combination in itertools.product(*id_choices):
            yield (*pattern, *id_combination)


def build_added_match_keys(functions):
    """A set of keys, one for every combination of ids that some device holds, so that a
    table row can be checked with a single set lookup.  Cost: O(functions x the few id
    combinations each function has)."""
    return {key for function in functions for key in function_match_keys(function)}


def table_row_match_key(arg_text, device_number_text, command_number_text):
    """The key of one table row: whichever of Arg # / Device # / Command # it has must all
    match the SAME device.  A row with only an Arg # (and Arg Name) matches on the Arg #.
    A row with none of the three numbers never matches (returns None)."""
    arg_id = normalize_id_text(arg_text)
    device_id = normalize_id_text(device_number_text)
    action_id = normalize_id_text(command_number_text)
    if not (arg_id or device_id or action_id):
        return None
    return (bool(arg_id), bool(device_id), bool(action_id), arg_id, device_id, action_id)


# ---- Reference / Old References comparison
# How two rows are paired, and when a pair counts as MISMATCHED:
#   * a row with an Arg Name is paired with the old row of the same Arg Name; the pair is
#     mismatched when the Arg #, Device # or Command # differ.  (A row that only has an
#     arg and Arg # has blank Device # / Command #, so for it only the Arg # can differ.)
#   * a row without an Arg Name is paired with the old row that has the same Device,
#     Device #, Command and Command #; the pair is mismatched when the Arg # differs.
# Rows found in only one table are not mismatches.  When several rows share a key (an arg
# with two commands, for example), identical pairs are matched first so they are not
# reported, and the rest are paired in table order.  Cost: O(rows of both tables).
def reference_pairing_key(table_row):
    """What a row is paired on (see above), or None for a row with nothing to pair on."""
    arg_name = table_row.get("Arg Name", "").strip()
    if arg_name:
        return ("arg_name", arg_name)
    # Device names are compared with "_" and spaces treated alike, so a table saved when
    # names were shown with spaces still pairs with one that keeps the underscores.
    device_text = " ".join(table_row.get("Device", "").replace("_", " ").split())
    command_text = table_row.get("Command", "").strip()
    device_number = normalize_id_text(table_row.get("Device #", ""))
    command_number = normalize_id_text(table_row.get("Command #", ""))
    if not (device_text or command_text or device_number or command_number):
        return None
    return ("device_command", device_text, device_number, command_text, command_number)


def reference_compared_values(table_row, pairing_key):
    """The numbers that must be equal for a pair to match: Arg #, Device # and Command #
    for rows paired by Arg Name; only Arg # for rows paired by device / command."""
    if pairing_key[0] == "arg_name":
        return (normalize_id_text(table_row.get("Arg #", "")), normalize_id_text(table_row.get("Device #", "")),
                normalize_id_text(table_row.get("Command #", "")))
    return (normalize_id_text(table_row.get("Arg #", "")),)


def row_has_only_an_arg(table_row):
    """True when a row has no device and no command, i.e. only an arg (Arg Name / Arg #)."""
    return not any(table_row.get(column, "").strip() for column in ("Device", "Device #", "Command", "Command #"))


def reference_pairing_groups(rows_with_ids, only_keys=None):
    """{pairing key: [(row id, row)]} for the rows that have a pairing key (only those in
    only_keys, when given), in table order."""
    rows_by_key = {}
    for row_id, row in rows_with_ids:
        pairing_key = reference_pairing_key(row)
        if pairing_key is not None and (only_keys is None or pairing_key in only_keys):
            rows_by_key.setdefault(pairing_key, []).append((row_id, row))
    return rows_by_key


def unpaired_rows_after_identical_pairs(new_group, old_group, pairing_key):
    """Pair each new row with an identical old row first (such pairs are never reported).
    Returns (new rows left over, old rows left over), both in table order."""
    unused_old_by_values = {}                 # compared values -> old positions, LAST first
    for old_position in range(len(old_group) - 1, -1, -1):
        old_row = old_group[old_position][1]
        unused_old_by_values.setdefault(reference_compared_values(old_row, pairing_key), []).append(old_position)
    used_old_positions, unpaired_new = set(), []
    for new_row_id, new_row in new_group:
        same_value_positions = unused_old_by_values.get(reference_compared_values(new_row, pairing_key))
        if same_value_positions:
            used_old_positions.add(same_value_positions.pop())     # the earliest unused one, O(1)
        else:
            unpaired_new.append((new_row_id, new_row))
    remaining_old = [old_group[position] for position in range(len(old_group)) if position not in used_old_positions]
    return unpaired_new, remaining_old


def mismatch_record(new_row_id, new_row, old_row_id, old_row):
    """The record describing how a new row differs from the old row it was paired with."""
    return {
        "Old Arg #": old_row.get("Arg #", ""), "New Arg #": new_row.get("Arg #", ""),
        "Arg Name": new_row.get("Arg Name", ""),
        "Old Device": old_row.get("Device", ""), "New Device": new_row.get("Device", ""),
        "Old Device #": old_row.get("Device #", ""), "New Device #": new_row.get("Device #", ""),
        "Old Command #": old_row.get("Command #", ""), "New Command #": new_row.get("Command #", ""),
        "new_row_id": new_row_id, "old_row_id": old_row_id,
        "only_arg": row_has_only_an_arg(new_row) and row_has_only_an_arg(old_row),
    }


def compare_reference_tables(new_rows_with_ids, old_rows_with_ids):
    """Compare the Reference rows (new) with the Old References rows (old).
    Both arguments are [(row id, {column: text})] in table order.  Returns
    (mismatch records, ids of mismatched new rows, ids of mismatched old rows); each record
    holds the MISMATCHED_COLUMNS values plus new_row_id, old_row_id and only_arg."""
    old_rows_by_key = reference_pairing_groups(old_rows_with_ids)
    new_rows_by_key = reference_pairing_groups(new_rows_with_ids, only_keys=old_rows_by_key)
    mismatch_records, mismatched_new_ids, mismatched_old_ids = [], set(), set()
    for pairing_key, new_group in new_rows_by_key.items():
        unpaired_new, remaining_old = unpaired_rows_after_identical_pairs(
            new_group, old_rows_by_key[pairing_key], pairing_key)
        # the rest are paired in table order: these pairs are the mismatches
        for (new_row_id, new_row), (old_row_id, old_row) in zip(unpaired_new, remaining_old):
            mismatch_records.append(mismatch_record(new_row_id, new_row, old_row_id, old_row))
            mismatched_new_ids.add(new_row_id)
            mismatched_old_ids.add(old_row_id)
    return mismatch_records, mismatched_new_ids, mismatched_old_ids


def build_functions_by_match_key(functions):
    """match key -> [functions holding that id combination] (same keys as
    build_added_match_keys), so the devices behind an old row are found in one lookup."""
    functions_by_key = {}
    for function in functions:
        for key in function_match_keys(function):
            holders = functions_by_key.setdefault(key, [])
            if not holders or holders[-1] is not function:
                holders.append(function)
    return functions_by_key


class FunctionIdReplacer:
    """Walks one Helios function and replaces the ids listed in the three change maps."""

    ACTION_ID_KEYS = ("actionId", "pushId", "releaseId", "_switchDefaultActionId")

    def __init__(self, export_id_changes, device_id_changes, action_id_changes):
        self.export_id_changes = export_id_changes
        self.device_id_changes = device_id_changes
        self.action_id_changes = action_id_changes
        self.changed = False

    @staticmethod
    def new_id_for(old_value, id_changes):
        """The new id for old_value from id_changes, or None when it does not change."""
        normalized_old = normalize_id_text(old_value)
        if normalized_old and normalized_old in id_changes:
            return to_int(id_changes[normalized_old])
        return None

    def replacement_for(self, key, value, inside_exports):
        """(True, new id or None) when key holds an id that may be replaced; (False, None) otherwise."""
        if key == "id" and inside_exports:
            return True, self.new_id_for(value, self.export_id_changes)
        if key == "deviceId":
            return True, self.new_id_for(value, self.device_id_changes)
        if key in self.ACTION_ID_KEYS:
            return True, self.new_id_for(value, self.action_id_changes)
        return False, None

    def walk(self, node, inside_exports):
        """Visit every dict / list of the function, replacing ids by their key."""
        if isinstance(node, list):
            for item in node:
                self.walk(item, inside_exports)
        elif isinstance(node, dict):
            self.walk_dict(node, inside_exports)

    def walk_dict(self, node, inside_exports):
        """Visit the fields of one dict; everything under "exports" counts as inside exports."""
        for key, value in list(node.items()):
            if key == "exports":
                self.walk(value, True)
            else:
                self.visit_field(node, key, value, inside_exports)

    def visit_field(self, node, key, value, inside_exports):
        """Replace one id field by its key, or look further down into any other field."""
        is_id_field, replacement = self.replacement_for(key, value, inside_exports)
        if not is_id_field:
            self.walk(value, inside_exports)
        elif replacement is not None and normalize_id_text(replacement) != normalize_id_text(value):
            node[key] = replacement
            self.changed = True


def replace_function_ids(function, export_id_changes, device_id_changes, action_id_changes):
    """Replace ids inside one Helios function, everywhere its type stores them:
         exports[*].id                               via export_id_changes
         every deviceId                              via device_id_changes
         every actionId / pushId / releaseId (and the switch default action id) via action_id_changes
    Each *_changes maps an old id text to its new id text.  All replacements are made from
    the ORIGINAL values in one walk, so swapped numbers (A->B, B->A) cannot chain.
    Returns True when something changed."""
    replacer = FunctionIdReplacer(export_id_changes, device_id_changes, action_id_changes)
    replacer.walk(function, False)
    return replacer.changed


TYPE_WORD_RULES = (              # (words in the Type text, Helios type) - first rule that matches wins
    (("axis", "lev"), "Axis"),
    (("roller", "encoder"), "RotaryEncoder"),
    (("tumb", "switch", "lever", "cover", "breaker", "flipcover"), "Switch"),
    (("button", "btn"), "PushButton"),
)


def guess_helios_type_for_row(table_row, function_return_types=None):
    """Default device type for Build Device (the user can change it in the dialog):
      1. an Arg # but no Command #                     -> Network Value
      2. the class the element returns (the class written in a table element's Type, or the
         return type Generate recorded for its function), first one that maps:
            class_type.BTN -> Push Button,  class_type.TUMB -> Switch,  class_type.LEV -> Axis
      3. otherwise a guess from the Type text (axis / roller / switch / button words)."""
    has_arg = bool(table_row.get("Arg #", "").strip())
    has_command = bool(table_row.get("Command #", "").strip())
    if has_arg and not has_command:
        return DCS_LEADER + "NetworkValue"
    type_text = table_row.get("Type", "").strip()
    class_candidates = list((function_return_types or {}).get(type_text, [])) + [type_text]
    for class_text in class_candidates:
        helios_type = CLASS_TYPE_TO_HELIOS_TYPE.get(" ".join(class_text.split()))
        if helios_type:
            return helios_type
    lowered_type = type_text.lower()
    for type_words, type_name in TYPE_WORD_RULES:
        if any(word in lowered_type for word in type_words):
            return DCS_LEADER + type_name
    return DCS_LEADER + ("PushButton" if has_command else "NetworkValue")   # an arg with no command: an indicator


def element_parameter(element_detail, *parameter_names):
    """The value Generate kept for the first of parameter_names an element was created with
    (names compared without surrounding underscores, upper / lower case ignored), or ""."""
    parameters = (element_detail or {}).get("parameters") or {}
    plain_parameters = {str(name).lower().strip("_"): value for name, value in parameters.items()}
    for parameter_name in parameter_names:
        if parameter_name in plain_parameters:
            return plain_parameters[parameter_name]
    return ""


def element_help_text(element_detail):
    """The help text of an element made by a function call: its 'help' parameter, else its
    'hint' parameter (DCS's help text).  "" for table elements or when there is none."""
    parameters = (element_detail or {}).get("parameters") or {}
    if not parameters or "class" in parameters:      # a table element, not a function call
        return ""
    return element_parameter(element_detail, "help", "hint").strip()


def apply_combined_entry(new_function, helios_type, first_row, second_row):
    """Combine: the second entry becomes the second option of the device (the first entry
    already gave the Export ID(Arg), Device ID and its own command):
         Push Button / Axis  -> its action id is the second entry's Command #
                                (deviceA arg 1, device 2, command 3 + deviceB command 6 ->
                                 id 1, deviceId 2, actionId 6)
         Switch              -> position 1 gets the first Command #, position 2 the second
         Rotary Encoder      -> increment gets the first Command #, decrement the second"""
    first_command = first_row.get("Command #", "").strip()
    second_command = second_row.get("Command #", "").strip()
    if not second_command:
        return
    if helios_type in (DCS_LEADER + "PushButton", DCS_LEADER + "Axis"):
        set_primary_action_id(new_function, second_command)
    elif helios_type == DCS_LEADER + "Switch":
        combine_into_switch(new_function, first_command, second_command)
    elif helios_type == DCS_LEADER + "RotaryEncoder":
        combine_into_rotary_encoder(new_function, first_command, second_command)


def combine_into_switch(new_function, first_command, second_command):
    """Position 1 gets the first Command #, position 2 the second."""
    positions = new_function.get("positions") or []
    if len(positions) < 2:
        positions = switch_positions(2)
        new_function["positions"] = positions
    if first_command:
        positions[0]["actionId"] = to_int(first_command)
    positions[1]["actionId"] = to_int(second_command)


def combine_into_rotary_encoder(new_function, first_command, second_command):
    """Increment gets the first Command #, decrement the second."""
    actions = new_function.get("actions") or {}
    if first_command and isinstance(actions.get("increment"), dict):
        actions["increment"]["actionId"] = to_int(first_command)
    if isinstance(actions.get("decrement"), dict):
        actions["decrement"]["actionId"] = to_int(second_command)


def switch_positions(position_count, position_step=None):
    """position_count switch positions for a new Switch: values 0, step, 2*step ... when a
    step is known, else spread evenly from 0 to 1."""
    if position_count <= 1:
        values = [0.0]
    elif position_step:
        values = [round(position * position_step, 6) for position in range(position_count)]
    else:
        values = [round(position / (position_count - 1), 6) for position in range(position_count)]
    return [{"argumentValue": str(float(value)), "name": "", "actionId": ""} for value in values]


def build_default_device(table_row, helios_type, device_name, element_detail=None):
    """A new Helios function of helios_type filled from a table row:
         Export ID(Arg) <- Arg #      Device    <- Device      Device ID <- Device #
         Action ID      <- Command #  Description <- Note (type default when Note is blank)
         Name           <- the name chosen in the Build Device dialog
         Positions      <- for a Switch: value1_, value2_, value3_ when the element has them
                           (3 positions, value1 the minimum, value3 the maximum), else
                           element_detail's position_count (and position_step)"""
    new_function = make_blank_entry(helios_type)
    element_detail = element_detail or {}
    position_values = element_detail.get("position_values")
    position_count = element_detail.get("position_count")
    if position_values and "positions" in new_function:      # a switch with value1_, value2_, value3_
        new_function["positions"] = [{"argumentValue": str(float(value)), "name": "", "actionId": ""}
                                     for value in position_values]
    elif position_count and "positions" in new_function:     # a switch with count_ positions
        new_function["positions"] = switch_positions(position_count, element_detail.get("position_step"))
    new_function["name"] = device_name
    new_function["device"] = table_row.get("Device", "").strip()
    note_text = table_row.get("Note", "").strip()
    if note_text:
        new_function["description"] = note_text
    arg_text = table_row.get("Arg #", "").strip()
    if arg_text and first_export(new_function):
        first_export(new_function)["id"] = to_int(arg_text)
    set_primary_device_id(new_function, table_row.get("Device #", "").strip())
    set_primary_action_id(new_function, table_row.get("Command #", "").strip())
    return new_function


class CommandTablePanel(tk.Frame):
    """The table editor, living inside a notebook tab of the Helios editor.  Used twice:
    as the Reference tab (panel_role CURRENT_REFERENCE_ROLE: Generate, Build Device,
    Auto-fill, viewports) and as the Old References tab (OLD_REFERENCE_ROLE: the same table
    without buttons, compared against Reference).  `saved_state` (from export_state)
    restores the rows after the tabs are rebuilt, e.g. when switching light / dark mode."""

    def __init__(self, parent_frame, host_window, saved_state=None, panel_role=CURRENT_REFERENCE_ROLE):
        """Build the tab (toolbar and table) and, when the tabs are being rebuilt, restore the
        rows it had before."""
        super().__init__(parent_frame, bg=PANEL_BG)
        self.host_window = host_window                # the HeliosEditor (dialog parent)
        self.panel_role = panel_role
        self.is_current_reference = panel_role == CURRENT_REFERENCE_ROLE
        self.tab_label = COMMAND_TABLE_TAB_LABEL if self.is_current_reference else OLD_REFERENCE_TAB_LABEL
        self.added_row_ids = set()                    # rows already a device in the profile (green)
        self.highest_arg_number = 0                   # highest Arg # in the table (for "Max id used")
        self.mismatched_row_ids = set()               # rows differing from the other table (blue)
        self.logger_row_ids = set()                   # rows the logger saw that are not in the interface (orange)
        self.loaded_file_contents = None              # Old References: the loaded file, kept for Save
        self.current_file_path = None
        self.suggested_file_name = ""                 # set by Generate: "<folder> Reference Table.json"
        self.has_unsaved_changes = False
        self.active_cell_editor = None                # (entry widget, row id, column position)
        self.function_mapping = []
        self.sorted_column_id = None
        self.sort_descending = False
        self.build_toolbar()
        self.build_table_view()
        if saved_state:
            self.restore_state(saved_state)
        self.refresh_status()

    # ---- layout
    def build_toolbar(self):
        """Toolbar: (Reference only) Build Device and Auto-fill Id's buttons; the colour legend
        and the status text (rows, added rows, mismatched rows, file name)."""
        toolbar = tk.Frame(self, bg=PANEL_BG, pady=6)
        toolbar.pack(fill="x", padx=8)
        if not self.is_current_reference:              # Old References: no buttons
            tk.Label(toolbar, text="Old reference table   (Table ▸ Old Reference ▸ Load…)   ·   "
                                   "green: already a device   ·   blue: differs from Reference",
                     bg=PANEL_BG, fg=TEXT_HEAD, font=FONT_HEAD).pack(side="left")
            self.status_label = tk.Label(toolbar, text="", bg=PANEL_BG, fg=ACCENT2, font=FONT_HEAD)
            self.status_label.pack(side="right", padx=(8, 8))
            return
        # Build Device: a new Helios device from the selected row (see BuildDeviceDialog).
        tk.Button(toolbar, text="🛠  Build Device", bg=ACCENT2, fg=DARK_BG, font=FONT_HEAD,
                  relief="flat", padx=14, pady=3, cursor="hand2",
                  command=self.build_device_from_selected_row).pack(side="left")
        # Auto-fill Id's: gives every Reference row without an Arg # the next free Arg #
        # (see auto_fill_arg_numbers).  The profile's devices are not changed.
        tk.Button(toolbar, text="🔢  Auto-fill Id's", bg=ACCENT, fg=DARK_BG, font=FONT_HEAD,
                  relief="flat", padx=14, pady=3, cursor="hand2",
                  command=self.auto_fill_arg_numbers).pack(side="left", padx=(10, 0))
        tk.Label(toolbar, text="green: already a device   ·   blue: differs from Old References",
                 bg=PANEL_BG, fg=TEXT_HEAD, font=FONT_HEAD).pack(side="left", padx=(16, 0))
        self.status_label = tk.Label(toolbar, text="", bg=PANEL_BG, fg=ACCENT2, font=FONT_HEAD)
        self.status_label.pack(side="right", padx=(8, 8))

    def build_table_view(self):
        """The table itself: columns (Added first), row colours, scroll bars, editing / sorting
        bindings and the right-click menu."""
        table_container = tk.Frame(self, bg=PANEL_BG)
        table_container.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        vertical_scrollbar = ttk.Scrollbar(table_container, orient="vertical")
        horizontal_scrollbar = ttk.Scrollbar(table_container, orient="horizontal")
        self.table_view = ttk.Treeview(table_container, columns=TABLE_TAB_COLUMN_IDS, show="headings",
                                       selectmode="extended", yscrollcommand=vertical_scrollbar.set,
                                       xscrollcommand=horizontal_scrollbar.set)
        vertical_scrollbar.configure(command=self.table_view.yview)
        horizontal_scrollbar.configure(command=self.table_view.xview)
        for column_id, column_name, column_width in zip(TABLE_TAB_COLUMN_IDS, TABLE_TAB_COLUMNS, TABLE_TAB_COLUMN_WIDTHS):
            self.table_view.heading(column_id, text=column_name, anchor=tk.W,
                                    command=lambda clicked_column=column_id: self.sort_by_column(clicked_column))
            self.table_view.column(column_id, width=column_width, minwidth=40, anchor=tk.W, stretch=True)
        self.table_view.tag_configure("even_row", background=ROW_EVEN)
        self.table_view.tag_configure("odd_row", background=ROW_ODD)
        theme_name = getattr(self.host_window, "_theme_name", "dark")
        self.table_view.tag_configure("added_row", background=ADDED_ROW_BACKGROUND.get(theme_name, "#1f4a2e"))
        self.table_view.tag_configure("mismatched_row", background=MISMATCHED_ROW_BACKGROUND.get(theme_name, "#1f4f99"))
        self.table_view.tag_configure("logger_row", background=LOGGER_ORANGE, foreground="#000000")
        vertical_scrollbar.pack(side="right", fill="y")
        horizontal_scrollbar.pack(side="bottom", fill="x")
        self.table_view.pack(side="left", fill="both", expand=True)

        self.table_view.bind("<Double-1>", self.on_double_click)
        self.table_view.bind("<Return>", self.edit_selected_row)
        self.table_view.bind("<F2>", self.edit_selected_row)
        self.table_view.bind("<Delete>", lambda event: self.delete_selected_rows())
        self.table_view.bind("<Insert>", lambda event: self.add_row())
        for widget in (self.table_view, vertical_scrollbar, horizontal_scrollbar):
            widget.bind("<Button-1>", lambda event: self.finish_cell_edit(True), add="+")
        for event_name in ("<MouseWheel>", "<Button-4>", "<Button-5>", "<Configure>"):
            self.table_view.bind(event_name, lambda event: self.finish_cell_edit(True), add="+")

        self.row_context_menu = tk.Menu(self, tearoff=False, bg=MID_BG, fg=TEXT_PRI,
                                        activebackground=ACCENT, activeforeground=DARK_BG)
        self.row_context_menu.add_command(label="Insert blank row", command=self.add_row)
        self.row_context_menu.add_command(label="Delete selected row(s)", command=self.delete_selected_rows)
        if self.is_current_reference:                  # the mapping comes from Generate
            self.row_context_menu.add_separator()
            self.row_context_menu.add_command(label="Function Mapping…", command=self.show_function_mapping)
        self.table_view.bind("<Button-2>" if sys.platform == "darwin" else "<Button-3>", self.show_row_context_menu)

    def refresh_status(self):
        """After any change: find the rows that are already a device in the Helios profile
        (one pass, one set lookup per row: a row whose Arg # / Device # / Command # match a
        device), recolour the rows, update the status text, and ask the main window to
        compare Reference with Old References again (coalesced: once when the window is idle)."""
        match_keys = self.interface_match_keys()
        id_column_ids = [TABLE_TAB_COLUMN_IDS[TABLE_TAB_COLUMNS.index(name)]
                         for name in ("Arg #", "Device #", "Command #")]
        self.added_row_ids = set()
        highest_arg_number = 0
        for row_id in self.table_view.get_children():
            arg_text, device_text, command_text = (str(self.table_view.set(row_id, column_id))
                                                   for column_id in id_column_ids)
            row_key = table_row_match_key(arg_text, device_text, command_text)
            if row_key is not None and row_key in match_keys:
                self.added_row_ids.add(row_id)
            arg_number = parse_number_or_none(arg_text)    # same pass: the highest Arg #
            if arg_number is not None and arg_number > highest_arg_number:
                highest_arg_number = int(arg_number)
        self.highest_arg_number = highest_arg_number
        self.compute_logger_rows(match_keys)
        self.apply_row_colors()
        self.notify_host_of_table_change()

    def notify_host_of_table_change(self):
        """Tell the main window to update "Max id used" (current Reference table only) and to
        compare Reference with Old References again."""
        if self.is_current_reference:                      # "Max id used" counts the Reference Arg #
            update_max_id = getattr(self.host_window, "_update_max_id", None)
            if update_max_id is not None:
                update_max_id()
        schedule_comparison = getattr(self.host_window, "schedule_reference_comparison", None)
        if schedule_comparison is not None:
            schedule_comparison()

    def compute_logger_rows(self, match_keys=None):
        """The rows whose Arg # / Device # / Command # the Argument Logger has seen but that no
        device of the interface holds: shown in bright orange (current Reference table only)."""
        self.logger_row_ids = set()
        seen_function = getattr(self.host_window, "logger_seen_ids", None)
        if not self.is_current_reference or seen_function is None:
            return
        seen_args, seen_commands = seen_function()
        if not seen_args and not seen_commands:
            return
        if match_keys is None:
            match_keys = self.interface_match_keys()
        for row_id in self.table_view.get_children():
            arg_id, device_id, command_id = self.row_id_texts(row_id)
            row_key = table_row_match_key(arg_id, device_id, command_id)
            is_unheld = row_key is not None and row_key not in match_keys
            if is_unheld and self.logger_has_seen_ids(arg_id, device_id, command_id, seen_args, seen_commands):
                self.logger_row_ids.add(row_id)

    def interface_match_keys(self):
        """Match keys of the devices the editor holds (empty when the editor cannot say)."""
        match_keys_function = getattr(self.host_window, "table_added_match_keys", None)
        return match_keys_function() if match_keys_function else set()

    def row_id_texts(self, row_id):
        """(Arg #, Device #, Command #) of a table row, normalised."""
        column_ids = [TABLE_TAB_COLUMN_IDS[TABLE_TAB_COLUMNS.index(name)] for name in ("Arg #", "Device #", "Command #")]
        arg_id, device_id, command_id = (normalize_id_text(str(self.table_view.set(row_id, column_id)))
                                         for column_id in column_ids)
        return arg_id, device_id, command_id

    @staticmethod
    def logger_has_seen_ids(arg_id, device_id, command_id, seen_args, seen_commands):
        """True when the logger has seen this row's arg, or its command (with its device or without)."""
        if arg_id and arg_id in seen_args:
            return True
        return bool(command_id) and ((device_id, command_id) in seen_commands or ("", command_id) in seen_commands)

    def update_logger_highlight(self):
        """The logger saw new values: recolour the rows."""
        self.compute_logger_rows()
        self.apply_row_colors()

    def apply_row_colors(self):
        """Colour every row: blue when it differs from the other reference table, else green
        when it is already a device, else the normal alternating shade; then update the
        status text.  O(rows)."""
        for row_position, row_id in enumerate(self.table_view.get_children()):
            if row_id in getattr(self, "logger_row_ids", ()):
                row_tags = ("logger_row",)
            elif row_id in self.mismatched_row_ids:
                row_tags = ("mismatched_row",)
            elif row_id in self.added_row_ids:
                row_tags = ("added_row",)
            else:
                row_tags = ("odd_row" if row_position % 2 else "even_row",)
            self.table_view.item(row_id, tags=row_tags)
        self.update_status_text()

    def update_status_text(self):
        """Row count, added count, mismatched count and file name (* = unsaved changes)."""
        row_count = len(self.table_view.get_children())
        if self.current_file_path:
            file_name = os.path.basename(self.current_file_path)
        elif self.suggested_file_name:
            file_name = f"{self.suggested_file_name} (not saved yet)"
        else:
            file_name = "not saved yet"
        mismatched_text = f"   |   {len(self.mismatched_row_ids)} mismatched" if self.mismatched_row_ids else ""
        self.status_label.configure(
            text=f"{'* ' if self.has_unsaved_changes else ''}{row_count} row{'' if row_count == 1 else 's'}"
                 f"   |   {len(self.added_row_ids)} added{mismatched_text}   |   {file_name}")

    def rows_with_ids(self):
        """[(row id, {column: text})] for every row, in table order (for the comparison)."""
        return [(row_id, {column: str(self.table_view.set(row_id, column_id))
                          for column, column_id in zip(TABLE_TAB_COLUMNS, TABLE_TAB_COLUMN_IDS)})
                for row_id in self.table_view.get_children()]

    def set_cell_text(self, row_id, column, new_text):
        """Change one cell (used by Update).  Returns True when the text changed."""
        column_id = TABLE_TAB_COLUMN_IDS[TABLE_TAB_COLUMNS.index(column)]
        if not self.table_view.exists(row_id) or str(self.table_view.set(row_id, column_id)) == new_text:
            return False
        self.table_view.set(row_id, column_id, new_text)
        return True

    def mark_unsaved(self):
        """Note that the table has changes that are not saved yet, and update the status text."""
        self.has_unsaved_changes = True
        self.refresh_status()

    @staticmethod
    def row_to_cell_texts(table_row):
        """A row dict -> the list of cell texts in column order (missing values become '')."""
        return ["" if table_row.get(column) is None else str(table_row.get(column)) for column in TABLE_TAB_COLUMNS]

    def replace_all_rows(self, rows_of_cell_texts):
        """Replace every row of the table (used by Generate and Load) and clear the sort arrow."""
        self.clear_sort_indicator()
        self.table_view.delete(*self.table_view.get_children())
        for cell_texts in rows_of_cell_texts:
            self.table_view.insert("", tk.END, values=cell_texts)

    def close_table(self):
        """Close the table: no rows, no file, nothing unsaved.  For the Reference tab the lists
        that came with the table (viewports, sources, Build Device details, device names) are
        emptied too.  The caller saves first when the table has to be kept."""
        self.finish_cell_edit(True)
        self.replace_all_rows(())
        self.function_mapping = []
        if self.is_current_reference:
            for update_name in ("update_viewport_list", "update_source_list"):
                update_list = getattr(self.host_window, update_name, None)
                if update_list is not None:
                    update_list([])
            self.host_window._function_return_types = {}
            self.host_window._element_details = {}
            self.host_window._discovered_devices = {}
        self.current_file_path = None
        self.suggested_file_name = ""
        self.has_unsaved_changes = False
        self.table_aircraft = None
        self.refresh_status()

    # ---- keeping the rows across tab rebuilds
    def export_state(self):
        """Everything needed to rebuild this tab (used when Helios rebuilds its tabs)."""
        self.finish_cell_edit(True)
        return {
            "rows": [[str(self.table_view.set(row_id, column_id)) for column_id in TABLE_TAB_COLUMN_IDS]
                     for row_id in self.table_view.get_children()],
            "current_file_path": self.current_file_path,
            "suggested_file_name": self.suggested_file_name,
            "has_unsaved_changes": self.has_unsaved_changes,
            "function_mapping": self.function_mapping,
            "loaded_file_contents": self.loaded_file_contents,
            "table_aircraft": getattr(self, "table_aircraft", None),
        }

    def restore_state(self, saved_state):
        """Put back the rows, file path, unsaved flag and function mapping saved by
        export_state."""
        self.replace_all_rows(saved_state.get("rows", []))
        self.current_file_path = saved_state.get("current_file_path")
        self.suggested_file_name = saved_state.get("suggested_file_name", "")
        self.has_unsaved_changes = saved_state.get("has_unsaved_changes", False)
        self.function_mapping = saved_state.get("function_mapping", [])
        self.loaded_file_contents = saved_state.get("loaded_file_contents")
        self.table_aircraft = saved_state.get("table_aircraft")

    # ---- sorting
    @staticmethod
    def natural_sort_key(cell_text):
        """Numbers sort by value, text sorts naturally (Button_2 before Button_10)."""
        stripped_text = cell_text.strip()
        try:
            return (0, float(stripped_text), "")
        except ValueError:
            text_pieces = re.split(r"(\d+)", stripped_text.lower())
            return (1, 0.0, tuple((0, int(piece), "") if piece.isdigit() else (1, 0, piece) for piece in text_pieces))

    def rows_sorted_by(self, row_ids, column_id, descending):
        """Row ids ordered by one column; blank cells stay at the bottom either way."""
        filled_row_ids = [row_id for row_id in row_ids if str(self.table_view.set(row_id, column_id)).strip()]
        blank_row_ids = [row_id for row_id in row_ids if not str(self.table_view.set(row_id, column_id)).strip()]
        filled_row_ids.sort(key=lambda row_id: self.natural_sort_key(str(self.table_view.set(row_id, column_id))),
                            reverse=descending)
        return filled_row_ids + blank_row_ids

    def sort_by_column(self, column_id):
        """Header clicked: sort by that column (again to reverse); Device # also orders each
        device's rows by Command #. Blank cells stay at the bottom."""
        self.finish_cell_edit(True)
        if self.sorted_column_id == column_id:
            self.sort_descending = not self.sort_descending
        else:
            self.sorted_column_id, self.sort_descending = column_id, False
        original_order = list(self.table_view.get_children())
        new_order = original_order
        # sort by the tie-breaker first; Python's sort is stable so it survives the main sort
        secondary_column = SECONDARY_SORT_COLUMN.get(TABLE_TAB_COLUMNS[TABLE_TAB_COLUMN_IDS.index(column_id)])
        if secondary_column in TABLE_TAB_COLUMNS:
            new_order = self.rows_sorted_by(new_order, TABLE_TAB_COLUMN_IDS[TABLE_TAB_COLUMNS.index(secondary_column)],
                                            self.sort_descending)
        new_order = self.rows_sorted_by(new_order, column_id, self.sort_descending)
        for new_position, row_id in enumerate(new_order):
            self.table_view.move(row_id, "", new_position)
        self.update_sort_indicator()
        if new_order != original_order:
            self.mark_unsaved()                 # the saved file follows the table order
        else:
            self.refresh_status()

    def update_sort_indicator(self):
        """Show an up / down arrow on the header of the column the table is sorted by (and none on
        the others), so the current sort order is visible."""
        for column_id, column_name in zip(TABLE_TAB_COLUMN_IDS, TABLE_TAB_COLUMNS):
            arrow_text = ""
            if column_id == self.sorted_column_id:
                arrow_text = "  \u25bc" if self.sort_descending else "  \u25b2"
            self.table_view.heading(column_id, text=column_name + arrow_text)

    def clear_sort_indicator(self):
        """Forget which column the table was sorted by and remove the arrow from its header (used
        after Generate / Load replace the rows)."""
        self.sorted_column_id, self.sort_descending = None, False
        self.update_sort_indicator()

    # ---- cell editing
    def on_double_click(self, event):
        """Double-click: edit the clicked cell (the Added column is skipped), or add a row when
        the empty area is clicked."""
        clicked_region = self.table_view.identify_region(event.x, event.y)
        if clicked_region == "nothing":
            self.add_row()
            return
        if clicked_region != "cell":
            return
        row_id = self.table_view.identify_row(event.y)
        column_reference = self.table_view.identify_column(event.x)       # "#3"
        if row_id and column_reference:
            self.start_cell_edit(row_id, int(column_reference[1:]) - 1)

    def edit_selected_row(self, event=None):
        """Enter / F2: start editing the selected row's first editable cell."""
        selected_row_ids = self.table_view.selection()
        if selected_row_ids:
            self.start_cell_edit(selected_row_ids[0], 0)
        return "break"

    def start_cell_edit(self, row_id, column_position):
        """Place a text box over one cell and bind its keys: Enter keeps, Esc cancels, Tab /
        Shift+Tab move to the next / previous cell."""
        self.finish_cell_edit(True)
        self.table_view.see(row_id)
        self.table_view.update_idletasks()
        cell_box = self.table_view.bbox(row_id, TABLE_TAB_COLUMN_IDS[column_position])
        if not cell_box:
            return
        box_x, box_y, box_width, box_height = cell_box
        cell_entry = tk.Entry(self.table_view, bg=MID_BG, fg=TEXT_PRI, insertbackground=TEXT_PRI,
                              relief="flat", font=FONT_MONO, highlightthickness=1,
                              highlightcolor=ACCENT, highlightbackground=BORDER)
        cell_entry.insert(0, self.table_view.set(row_id, TABLE_TAB_COLUMN_IDS[column_position]))
        cell_entry.select_range(0, tk.END)
        cell_entry.place(x=box_x, y=box_y, width=box_width, height=box_height)
        cell_entry.focus_set()
        self.active_cell_editor = (cell_entry, row_id, column_position)
        cell_entry.bind("<Return>", lambda event: self.finish_edit_and_refocus())
        cell_entry.bind("<KP_Enter>", lambda event: self.finish_edit_and_refocus())
        cell_entry.bind("<Escape>", lambda event: self.finish_edit_and_refocus(keep_change=False))
        cell_entry.bind("<Tab>", lambda event: self.move_cell_edit(1))
        cell_entry.bind("<Shift-Tab>", lambda event: self.move_cell_edit(-1))
        cell_entry.bind("<ISO_Left_Tab>", lambda event: self.move_cell_edit(-1))
        cell_entry.bind("<FocusOut>", lambda event: self.finish_cell_edit(True))
        self.table_view.selection_set(row_id)

    def finish_edit_and_refocus(self, keep_change=True):
        """Finish the cell edit (keeping or dropping the change) and give focus back to the
        table."""
        self.finish_cell_edit(keep_change)
        self.table_view.focus_set()
        return "break"

    def finish_cell_edit(self, keep_change=True):
        """Close the cell text box and store its text in the cell when keep_change is True and
        the text changed."""
        if not self.active_cell_editor:
            return
        cell_entry, row_id, column_position = self.active_cell_editor
        self.active_cell_editor = None          # cleared first so FocusOut from destroy() does nothing
        new_text = cell_entry.get()
        cell_entry.destroy()
        if not keep_change or not self.table_view.exists(row_id):
            return
        if new_text != self.table_view.set(row_id, TABLE_TAB_COLUMN_IDS[column_position]):
            self.table_view.set(row_id, TABLE_TAB_COLUMN_IDS[column_position], new_text)
            self.mark_unsaved()

    def move_cell_edit(self, step):
        """Tab / Shift+Tab: finish this cell and edit the next / previous one, wrapping to the
        next / previous row and skipping Added."""
        if not self.active_cell_editor:
            return "break"
        _unused_entry, row_id, column_position = self.active_cell_editor
        all_row_ids = list(self.table_view.get_children())
        self.finish_cell_edit(True)
        column_position += step
        row_position = all_row_ids.index(row_id) if row_id in all_row_ids else 0
        if column_position >= len(TABLE_TAB_COLUMNS):
            column_position, row_position = 0, row_position + 1
        elif column_position < 0:
            column_position, row_position = len(TABLE_TAB_COLUMNS) - 1, row_position - 1
        if 0 <= row_position < len(all_row_ids):
            self.start_cell_edit(all_row_ids[row_position], column_position)
        return "break"

    # ---- rows
    def add_row(self):
        """Insert a blank row after the selection (or at the end) and start editing it."""
        self.finish_cell_edit(True)
        selected_row_ids = self.table_view.selection()
        insert_position = self.table_view.index(selected_row_ids[-1]) + 1 if selected_row_ids else tk.END
        new_row_id = self.table_view.insert("", insert_position, values=[""] * len(TABLE_TAB_COLUMNS))
        self.mark_unsaved()
        self.start_cell_edit(new_row_id, 0)

    def delete_selected_rows(self):
        """Delete key / right-click Delete: remove the selected rows from the table, mark the table
        unsaved and refresh the colours, counts and comparison (refresh_status)."""
        self.finish_cell_edit(False)
        selected_row_ids = self.table_view.selection()
        if selected_row_ids:
            self.table_view.delete(*selected_row_ids)
            self.mark_unsaved()

    def show_row_context_menu(self, event):
        """Right-click: select the clicked row and show Insert / Delete / Function Mapping."""
        row_id = self.table_view.identify_row(event.y)
        if row_id and row_id not in self.table_view.selection():
            self.table_view.selection_set(row_id)
        self.row_context_menu.tk_popup(event.x_root, event.y_root)

    # ---- Table ▸ Generate…
    def ask_generation_folder(self):
        """Ask for the aircraft folder Generate searches (the picker starts in the DCS install's
        Mods\\aircraft folder, default_aircraft_folder).  Returns the folder, or "" when cancelled."""
        return filedialog.askdirectory(title="Select the aircraft folder to search for clickabledata.lua",
                                       mustexist=True, parent=self.host_window,
                                       initialdir=default_aircraft_folder())

    def generate_table(self):
        """Table > Generate: ask for a folder, save and close the table that is open
        (save_and_close_table; Generate stops when that save is cancelled) and generate the
        new table from the folder (generate_table_from_chosen_folder).  Returns True when a
        table was made."""
        chosen_folder = self.ask_generation_folder()
        if not chosen_folder or not self.save_and_close_table():
            return False
        return self.generate_table_from_chosen_folder(chosen_folder)

    def save_and_close_table(self):
        """Save the table when it has unsaved changes (to its file; Save As when it has none),
        then close it (close_table).  Returns False - closing nothing - when the save was
        cancelled or failed, so no work is lost; True otherwise (also when no table was open)."""
        self.finish_cell_edit(True)
        if not self.confirm_discard_changes():          # asks: save first? (Yes / No / Cancel)
            return False
        self.close_table()
        return True

    def generate_table_from_chosen_folder(self, chosen_folder):
        """Run generate_table_from_folder on chosen_folder, show the rows, the viewport list
        and the Source tab, put the vehicles found in the interface header, give every row
        without an Arg # one (Auto-fill Id's) and say "Reference Generation Complete".
        Returns True when a table was made."""
        self.host_window.config(cursor="watch")
        self.status_label.configure(text=f"Searching {chosen_folder} …")
        self.host_window.update_idletasks()
        try:
            result = generate_table_from_folder(chosen_folder)
        except Exception as unexpected_error:      # keep the window alive on unexpected input
            messagebox.showerror("Generate failed", f"Something went wrong while processing:\n{unexpected_error}",
                                 parent=self.host_window)
            return False
        finally:
            self.host_window.config(cursor="")
            self.refresh_status()
        if not result.clickabledata_paths and not result.input_file_paths:
            messagebox.showinfo("Generate", f"No clickabledata.lua or Input folder was found in:\n{chosen_folder}",
                                parent=self.host_window)
            return False
        self.show_generated_result(result)
        fill_header = getattr(self.host_window, "apply_generated_header", None)
        if self.is_current_reference and fill_header is not None:      # Type, Module and Name of the header
            fill_header(chosen_folder_name(chosen_folder))
        self.current_file_path = None
        self.suggested_file_name = reference_table_file_name(chosen_folder)   # e.g. "MyJet Reference Table.json"
        self.table_aircraft = chosen_folder_name(chosen_folder) or None
        self.has_unsaved_changes = True
        self.auto_fill_arg_numbers(show_message=False)  # every generated row gets an Arg #
        self.refresh_status()
        table_loaded = getattr(self.host_window, "reference_table_loaded", None)
        if self.is_current_reference and table_loaded is not None:
            table_loaded(self)
        messagebox.showinfo("Generate", "Reference Generation Complete", parent=self.host_window)
        return True

    def show_generated_result(self, result):
        """Put a generation result where it is shown: the rows, the Viewport and Source tabs, the
        recorded function / element / device details and the header's Vehicles field."""
        self.replace_all_rows(self.row_to_cell_texts(table_row) for table_row in result.table_rows)
        self.function_mapping = result.function_mapping
        show_viewports = getattr(self.host_window, "update_viewport_list", None)
        if show_viewports is not None:                  # fill the Viewport tab
            show_viewports(result.viewport_calls)
        show_sources = getattr(self.host_window, "update_source_list", None)
        if show_sources is not None:                    # fill the Source tab
            show_sources(result.source_rows, result.file_variables)
        self.host_window._function_return_types = dict(result.function_return_types)
        self.host_window._element_details = dict(result.element_details)
        self.host_window._discovered_devices = dict(result.discovered_devices)
        show_vehicles = getattr(self.host_window, "apply_generated_vehicles", None)
        if show_vehicles is not None:                   # fill the header's Vehicles field
            show_vehicles(result.vehicle_names)

    def show_function_mapping(self):
        """Window listing each element function's hint / device / command / arg parameters,
        with an Export button."""
        if not self.function_mapping:
            messagebox.showinfo("Function Mapping", "Run Table ▸ Generate… first to build the function mapping.",
                                parent=self.host_window)
            return
        mapping_window = tk.Toplevel(self.host_window)
        mapping_window.title("Function Mapping")
        mapping_window.configure(bg=PANEL_BG)
        mapping_window.geometry("1100x450")
        mapping_columns = ("Function", "Hint", "Device", "Command(s)", "Arg(s)", "All Parameters", "Defined In")
        mapping_widths = (190, 90, 90, 160, 110, 260, 200)
        mapping_frame = tk.Frame(mapping_window, bg=PANEL_BG)
        mapping_frame.pack(fill="both", expand=True, padx=6, pady=6)
        mapping_view = ttk.Treeview(mapping_frame, columns=mapping_columns, show="headings")
        for column_name, column_width in zip(mapping_columns, mapping_widths):
            mapping_view.heading(column_name, text=column_name, anchor=tk.W)
            mapping_view.column(column_name, width=column_width, anchor=tk.W)
        for mapping_entry in self.function_mapping:
            mapping_view.insert("", tk.END, values=(
                mapping_entry["function"], ", ".join(mapping_entry["hint"]), ", ".join(mapping_entry["device"]),
                ", ".join(mapping_entry["commands"]), ", ".join(mapping_entry["args"]),
                ", ".join(mapping_entry["parameters"]), mapping_entry["file"]))
        mapping_scrollbar = ttk.Scrollbar(mapping_frame, orient="vertical", command=mapping_view.yview)
        mapping_view.configure(yscrollcommand=mapping_scrollbar.set)
        mapping_scrollbar.pack(side="right", fill="y")
        mapping_view.pack(side="left", fill="both", expand=True)

        def export_function_mapping():
            """Export button of the Function Mapping window: ask for a file name and save the
            mapping (each element function with its hint / device / command / arg parameters) as
            JSON."""
            export_path = filedialog.asksaveasfilename(parent=mapping_window, title="Export function mapping",
                                                       defaultextension=".json", filetypes=JSON_FILE_TYPES,
                                                       initialfile="function_mapping.json")
            if export_path:
                try:
                    with open(export_path, "w", encoding="utf-8") as export_file:
                        json.dump(self.function_mapping, export_file, indent=4, ensure_ascii=False)
                except OSError as write_error:
                    messagebox.showerror("Export failed", str(write_error), parent=mapping_window)

        tk.Button(mapping_window, text="Export Mapping as JSON…", bg=ACCENT, fg=DARK_BG, font=FONT_HEAD,
                  relief="flat", padx=14, pady=3, cursor="hand2",
                  command=export_function_mapping).pack(side="right", padx=6, pady=(0, 6))

    # ---- Table ▸ Load / Save / Save As
    def collect_table_rows(self):
        """Every row as {column: text} (the green marks are worked out fresh first)."""
        self.refresh_status()
        table_rows = [{column: str(self.table_view.set(row_id, column_id))
                       for column, column_id in zip(TABLE_TAB_COLUMNS, TABLE_TAB_COLUMN_IDS)}
                      for row_id in self.table_view.get_children()]
        return table_rows or [dict.fromkeys(TABLE_TAB_COLUMNS, "")]     # empty table -> one blank entry

    def build_table_file_contents(self, file_path=None):
        """What Save writes to file_path.
        Reference: the table rows and the Viewport tab's list
            {"table": [{"Type": ..., "Arg #": ..., ...}, ...],
             "viewports": [{"Viewport": "F4E_LEFT_MFCD", "File": "C:/.../mfcd_init.lua"}, ...]}
        Old References: only the table part changes.  The rest (viewports ...) is taken from
        the file being written when it exists, else from the file that was loaded, so viewport
        data is never altered.  A file in the older list-of-rows format stays a list."""
        if not self.is_current_reference:
            return self.build_old_reference_file_contents(file_path)
        viewport_calls = getattr(self.host_window, "_viewport_calls", []) or []
        return {
            TABLE_FILE_TABLE_KEY: self.collect_table_rows(),
            TABLE_FILE_VIEWPORTS_KEY: [dict(zip(VIEWPORT_FILE_FIELDS, (viewport_text, file_path)))
                                       for viewport_text, file_path in viewport_calls],
            TABLE_FILE_RETURN_TYPES_KEY: dict(getattr(self.host_window, "_function_return_types", {}) or {}),
            TABLE_FILE_ELEMENT_DETAILS_KEY: dict(getattr(self.host_window, "_element_details", {}) or {}),
            TABLE_FILE_DEVICE_NAMES_KEY: [
                {"Device": device_name, "Device #": discovered_devices[device_name]}
                for discovered_devices in [getattr(self.host_window, "_discovered_devices", {}) or {}]
                for device_name in sorted_device_names(discovered_devices)],
        }

    @staticmethod
    def split_table_file_contents(loaded_data):
        """Accepts the current format ({"table": [...], "viewports": [...]}) and the older
        list-of-rows format.  Returns (table rows data, viewport list data or None)."""
        if isinstance(loaded_data, dict) and (TABLE_FILE_TABLE_KEY in loaded_data
                                              or TABLE_FILE_VIEWPORTS_KEY in loaded_data):
            return loaded_data.get(TABLE_FILE_TABLE_KEY, []), loaded_data.get(TABLE_FILE_VIEWPORTS_KEY)
        return loaded_data, None

    @staticmethod
    def validate_loaded_viewports(viewport_data):
        """[{"Viewport": ..., "File": ...}, ...] -> [(viewport text, file path)], or an error."""
        if not isinstance(viewport_data, list):
            return None, "The file's viewports must be a list."
        viewport_calls = []
        for entry_number, entry in enumerate(viewport_data, start=1):
            if isinstance(entry, dict):
                viewport_calls.append((str(entry.get("Viewport", "")), str(entry.get("File", ""))))
            elif isinstance(entry, str):
                viewport_calls.append((entry, ""))
            else:
                return None, f"Viewport entry {entry_number} is not an object."
        return viewport_calls, None

    @staticmethod
    def validate_loaded_json(loaded_data):
        """Check the rows read from a table file before they replace the table: it must be a list
        of objects (or one object), each with exactly the TABLE_COLUMNS keys (an older 'Added'
        key is dropped). Returns (rows of cell texts in column order, None), or (None, a message
        saying which entry is wrong)."""
        if isinstance(loaded_data, dict):
            loaded_data = [loaded_data]
        if not isinstance(loaded_data, list):
            return None, "The JSON file must contain a list of objects."
        rows_of_cell_texts = []
        for entry_number, entry in enumerate(loaded_data, start=1):
            cell_texts, error_message = CommandTablePanel.cell_texts_of_entry(entry_number, entry)
            if error_message:
                return None, error_message
            rows_of_cell_texts.append(cell_texts)
        return rows_of_cell_texts, None

    @staticmethod
    def entry_key_problems(entry_number, entry_keys):
        """Message when an entry's keys differ from the table columns, else None."""
        expected_keys = set(TABLE_TAB_COLUMNS)
        if entry_keys == expected_keys:
            return None
        problems = []
        if expected_keys - entry_keys:
            problems.append("missing: " + ", ".join(sorted(expected_keys - entry_keys)))
        if entry_keys - expected_keys:
            problems.append("unexpected: " + ", ".join(sorted(entry_keys - expected_keys)))
        return f"Entry {entry_number} does not match the table format ({'; '.join(problems)})."

    @staticmethod
    def cell_texts_of_entry(entry_number, entry):
        """(cell texts in column order, None) for one entry of a table file, or (None, message)."""
        if not isinstance(entry, dict):
            return None, f"Entry {entry_number} is not an object."
        if ADDED_COLUMN in entry:                       # files saved while the Added column existed
            entry = {key: value for key, value in entry.items() if key != ADDED_COLUMN}
        key_problem = CommandTablePanel.entry_key_problems(entry_number, set(entry))
        if key_problem:
            return None, key_problem
        cell_texts = []
        for column in TABLE_TAB_COLUMNS:
            cell_value = entry[column]
            if isinstance(cell_value, (dict, list)):
                return None, f"Entry {entry_number}, '{column}' must be a simple value, not a {type(cell_value).__name__}."
            cell_texts.append(CommandTablePanel.cell_value_text(cell_value))
        return cell_texts, None

    @staticmethod
    def cell_value_text(cell_value):
        """A simple JSON value as the text shown in a table cell."""
        if cell_value is None:
            return ""
        if isinstance(cell_value, bool):
            return "true" if cell_value else "false"
        if isinstance(cell_value, (int, float)):
            return format_number_text(cell_value)   # older files with numbers load as text
        return str(cell_value)

    def build_old_reference_file_contents(self, file_path):
        """Old References ▸ Save: the target file (or the loaded file) with its table replaced."""
        table_rows = self.collect_table_rows()
        base_contents = None
        if file_path and os.path.exists(file_path):
            try:
                with open(file_path, "r", encoding="utf-8") as existing_file:
                    base_contents = json.load(existing_file)
            except (OSError, ValueError):
                base_contents = None                   # unreadable: write a fresh file
        if base_contents is None:
            base_contents = self.loaded_file_contents
        if isinstance(base_contents, list):            # older list-of-rows format stays a list
            return table_rows
        if isinstance(base_contents, dict):
            file_contents = dict(base_contents)        # every other key kept as it was
            file_contents[TABLE_FILE_TABLE_KEY] = table_rows
            return file_contents
        return {TABLE_FILE_TABLE_KEY: table_rows, TABLE_FILE_VIEWPORTS_KEY: []}

    def load_table(self):
        """Table > Load: read a table file (current or older format), put its rows in the Table
        tab and its viewports in the Viewport tab.  The dialog opens in the reference-table
        folder (default_reference_table_folder, created when missing)."""
        self.finish_cell_edit(True)
        if not self.confirm_discard_changes():
            return
        load_title = "Load table" if self.is_current_reference else "Load old reference table"
        chosen_path = filedialog.askopenfilename(title=load_title, filetypes=JSON_FILE_TYPES, parent=self.host_window,
                                                 initialdir=default_reference_table_folder())
        loaded_data = self.read_table_file(chosen_path) if chosen_path else None
        checked_file = self.check_table_file(loaded_data) if loaded_data is not None else None
        if checked_file is None:
            return
        rows_of_cell_texts, viewport_calls = checked_file
        table_aircraft = reference_table_aircraft(loaded_data, chosen_path)
        if self.is_current_reference and not self._current_table_load_allowed(table_aircraft):
            return                                     # refused: the current table is kept
        self.replace_all_rows(rows_of_cell_texts)
        self.show_loaded_table_extras(loaded_data, viewport_calls)
        self.current_file_path = chosen_path
        self.suggested_file_name = ""                  # a loaded table is named by its own file
        self.has_unsaved_changes = False
        self.table_aircraft = table_aircraft
        self.refresh_status()
        table_loaded = getattr(self.host_window, "reference_table_loaded", None)
        if self.is_current_reference and table_loaded is not None:
            table_loaded(self)

    def show_loaded_table_extras(self, loaded_data, viewport_calls):
        """Hand a loaded file's Build Device details and viewports on to where they belong."""
        if self.is_current_reference and isinstance(loaded_data, dict):   # Build Device details, when saved
            self.store_build_device_details(loaded_data)
        show_viewports = getattr(self.host_window, "update_viewport_list", None)
        if viewport_calls is not None and show_viewports is not None:   # the file's viewports go to the Viewport tab
            show_viewports(viewport_calls)

    def check_table_file(self, loaded_data):
        """(rows of cell texts, viewport calls or None) from a table file's JSON, or None after
        telling the person what is wrong with it."""
        table_data, viewport_data = self.split_table_file_contents(loaded_data)
        rows_of_cell_texts, error_message = self.validate_loaded_json(table_data)
        if error_message:
            messagebox.showerror("Load failed", f"{error_message}\n\nEach entry must have exactly these keys:\n"
                                 + ", ".join(TABLE_TAB_COLUMNS), parent=self.host_window)
            return None
        viewport_calls = None
        if not self.is_current_reference:
            viewport_data = None                       # Old References reads only the table part
            self.loaded_file_contents = loaded_data    # kept so Save leaves the rest unaltered
        if viewport_data is not None:
            viewport_calls, error_message = self.validate_loaded_viewports(viewport_data)
            if error_message:
                messagebox.showerror("Load failed", error_message, parent=self.host_window)
                return None
        return rows_of_cell_texts, viewport_calls

    def _current_table_load_allowed(self, table_aircraft) -> bool:
        """The main window may refuse a table of another aircraft; True when loading may go on."""
        load_allowed = getattr(self.host_window, "reference_load_allowed", None)
        return load_allowed is None or bool(load_allowed(table_aircraft))

    def read_table_file(self, file_path):
        """The JSON in a table file, or None (after telling the person) when it cannot be read."""
        try:
            with open(file_path, "r", encoding="utf-8") as json_file:
                return json.load(json_file)
        except json.JSONDecodeError as json_error:
            messagebox.showerror("Load failed", f"Not a valid JSON file:\n{json_error}", parent=self.host_window)
        except OSError as read_error:
            messagebox.showerror("Load failed", f"Could not open file:\n{read_error}", parent=self.host_window)
        return None

    def store_build_device_details(self, loaded_data):
        """Keep the function return types, element details and device names a table file holds
        for Build Device."""
        return_types = loaded_data.get(TABLE_FILE_RETURN_TYPES_KEY)
        element_details = loaded_data.get(TABLE_FILE_ELEMENT_DETAILS_KEY)
        self.host_window._function_return_types = return_types if isinstance(return_types, dict) else {}
        self.host_window._element_details = element_details if isinstance(element_details, dict) else {}
        device_entries = loaded_data.get(TABLE_FILE_DEVICE_NAMES_KEY)
        self.host_window._discovered_devices = {
            str(entry.get("Device", "")).strip(): str(entry.get("Device #", "") or "")
            for entry in (device_entries if isinstance(device_entries, list) else [])
            if isinstance(entry, dict) and str(entry.get("Device", "")).strip()}

    def table_unchanged_since_save(self):
        """True when the table has a file and what Save would write is exactly what that file
        already holds (no difference since the last save), so it need not be written again."""
        self.finish_cell_edit(True)
        if not self.current_file_path or not os.path.isfile(self.current_file_path):
            return False
        try:
            with open(self.current_file_path, "r", encoding="utf-8") as json_file:
                saved_contents = json.load(json_file)
            current_contents = json.loads(json.dumps(self.build_table_file_contents(self.current_file_path),
                                                     ensure_ascii=False))
        except (OSError, ValueError, TypeError):
            return False
        if current_contents != saved_contents:
            return False
        self.has_unsaved_changes = False                 # edited back to what is saved
        self.update_status_text()
        return True

    def save_table(self):
        """Table > Save: write to the current table file (Save As when there is none)."""
        self.finish_cell_edit(True)
        if not self.current_file_path:
            return self.save_table_as()
        return self.write_table_file(self.current_file_path)

    def save_table_as(self):
        """Table > Save As: choose a file name and write the table file.  The dialog opens in the
        table's own folder, else the reference-table folder (default_reference_table_folder,
        created when missing), and suggests the current file name, else the name Generate gave
        the table ("<folder> Reference Table.json"), else a default."""
        self.finish_cell_edit(True)
        chosen_path = filedialog.asksaveasfilename(
            title="Save table as" if self.is_current_reference else "Save old reference table as",
            defaultextension=".json", filetypes=JSON_FILE_TYPES, parent=self.host_window,
            initialdir=dialog_start_folder(self.current_file_path, default_reference_table_folder),
            initialfile=(os.path.basename(self.current_file_path) if self.current_file_path
                         else self.suggested_file_name
                         or ("table.json" if self.is_current_reference else "old_reference.json")))
        if not chosen_path:
            return False
        return self.write_table_file(chosen_path)

    def autosave(self):
        """Write the table to its file when it has been saved before and has changed since.  Silent
        (no messages), and not while a cell is being typed in."""
        if not self.current_file_path or not self.has_unsaved_changes or self.active_cell_editor:
            return False
        return self.write_table_file(self.current_file_path, quiet=True)

    def write_table_file(self, file_path, quiet=False):
        """Write the table and the viewport list to file_path as JSON and mark the table saved.
        `quiet` (autosave) shows no error message."""
        file_contents = self.build_table_file_contents(file_path)     # read the target before overwriting it
        try:
            with open(file_path, "w", encoding="utf-8") as json_file:
                json.dump(file_contents, json_file, indent=4, ensure_ascii=False)
        except OSError as write_error:
            if not quiet:
                messagebox.showerror("Save failed", f"Could not write file:\n{write_error}", parent=self.host_window)
            return False
        self.current_file_path = file_path
        self.has_unsaved_changes = False
        self.refresh_status()
        return True

    def auto_fill_arg_numbers(self, show_message=True):
        """Auto-fill Id's: every row whose Arg # is blank gets the next free Arg #, counting up
        from the highest Arg # already in this table, in table order (top to bottom).
        Rows that already have an Arg # are never changed.  Two passes over the rows: O(rows).
        Generate runs it with show_message False (no message box).  Returns the rows filled."""
        self.finish_cell_edit(True)
        arg_column_id = TABLE_TAB_COLUMN_IDS[TABLE_TAB_COLUMNS.index("Arg #")]
        row_ids = self.table_view.get_children()
        highest_arg_number = 0
        for row_id in row_ids:
            arg_number = parse_number_or_none(self.table_view.set(row_id, arg_column_id))
            if arg_number is not None:
                highest_arg_number = max(highest_arg_number, int(arg_number))
        next_arg_number, filled_count = highest_arg_number + 1, 0
        for row_id in row_ids:
            if not str(self.table_view.set(row_id, arg_column_id)).strip():
                self.table_view.set(row_id, arg_column_id, str(next_arg_number))
                next_arg_number += 1
                filled_count += 1
        if filled_count:
            self.mark_unsaved()
            message = (f"Gave {filled_count} row{'' if filled_count == 1 else 's'} an Arg #, "
                       f"{highest_arg_number + 1} to {next_arg_number - 1}.")
        else:
            message = "Every row already has an Arg #."
        if show_message:
            messagebox.showinfo("Auto-fill Id's", message, parent=self.host_window)
        return filled_count

    # ---- Build Device
    def build_device_from_selected_row(self):
        """Build Device button.  One selected row: Device Information for it.  Several rows:
        a Selection window lists them (to the right) and Device Information goes through them
        in order; each can be added (Create / Review), skipped, combined with a second entry
        picked in the Selection window, or removed from the list; the previous device's name
        is the Device default for the next row that has no device of its own.  A Details
        window (below) shows Hint / arg_lim / arg_val for rows with Arg #, Device # and
        Command #.  Cancel stops."""
        self.finish_cell_edit(True)
        entries = self.selected_entries_to_build()
        if entries is None:
            return
        selection_window = SelectionWindow(self.host_window, entries) if len(entries) > 1 else None
        try:
            added_count = self.build_entries_in_turn(entries, selection_window)
        finally:
            if selection_window is not None and selection_window.winfo_exists():
                selection_window.destroy()
        if added_count and self.winfo_exists():
            self.status_label.configure(text=f"Added {added_count} device{'' if added_count == 1 else 's'}")
            self.after(2500, lambda: self.winfo_exists() and self.refresh_status())

    def build_entries_in_turn(self, entries, selection_window):
        """Device Information for each remaining entry in turn (just the one without a Selection
        window).  Returns how many devices were added."""
        previous_device_name, added_count = "", 0
        while True:
            remaining = selection_window.remaining_entries() if selection_window else entries
            if not remaining:
                break
            entry_key, table_row = remaining[0]
            stop, added_device_name = self.build_one_entry(selection_window, entry_key, table_row,
                                                           previous_device_name)
            if added_device_name is not None:
                added_count += 1
                previous_device_name = added_device_name
            if stop or not selection_window:
                break
        return added_count

    def selected_entries_to_build(self):
        """[(row id, row as {column: text})] for the selected rows, or None when nothing is
        selected or the person declines to build a device that is already in the profile."""
        selected_row_ids = [row_id for row_id in self.table_view.get_children() if row_id in self.table_view.selection()]
        if not selected_row_ids:
            messagebox.showinfo("Build Device", "Select one or more rows in the table first.", parent=self.host_window)
            return None
        entries = [(row_id, {column: str(self.table_view.set(row_id, column_id))
                             for column, column_id in zip(TABLE_TAB_COLUMNS, TABLE_TAB_COLUMN_IDS)})
                   for row_id in selected_row_ids]
        if len(entries) == 1 and entries[0][0] in self.added_row_ids and not messagebox.askyesno(
                "Build Device", "A device with these ids is already in the profile.\n\nBuild another one?",
                parent=self.host_window):
            return None
        return entries

    def ask_device_information(self, selection_window, entry_key, table_row, previous_device_name, element_detail):
        """Show Device Information (and the Details window below it when the row has Arg #,
        Device # and Command #) and wait; returns the dialog's result (None = cancelled)."""
        dialog = BuildDeviceDialog(self.host_window, table_row,
                                   getattr(self.host_window, "_function_return_types", {}), element_detail,
                                   getattr(self.host_window, "_discovered_devices", {}) or {},
                                   previous_device_name, selection_window, entry_key)
        if selection_window:
            place_beside(dialog, selection_window, "right")
        details_window = None
        if all(table_row.get(column, "").strip() for column in ("Arg #", "Device #", "Command #")):
            details_window = DeviceDetailsWindow(self.host_window, element_detail)
            place_beside(dialog, details_window, "below")
        self.host_window.wait_window(dialog)
        if details_window is not None and details_window.winfo_exists():
            details_window.destroy()             # Details closes with Device Information
        return dialog.result

    def build_one_entry(self, selection_window, entry_key, table_row, previous_device_name):
        """Device Information for one row.  Returns (stop, name of the device that was added or
        None): stop is True when the person cancelled."""
        if selection_window:
            selection_window.mark_current(entry_key)
        element_details = getattr(self.host_window, "_element_details", {}) or {}
        element_detail = element_details.get(table_row.get("Note", "").strip())
        choice = self.ask_device_information(selection_window, entry_key, table_row, previous_device_name,
                                             element_detail)
        if choice is None:                       # Cancel / window closed
            return True, None
        if choice["action"] == "skip":
            if selection_window:
                selection_window.remove_entry(entry_key)
            return False, None
        built_row = dict(table_row, **{"Device": choice["device_name"], "Device #": choice["device_number"]})
        new_function = build_default_device(built_row, choice["helios_type"], choice["name"], element_detail)
        if choice["combined_row"] is not None:
            apply_combined_entry(new_function, choice["helios_type"], built_row, choice["combined_row"])
        add_device = getattr(self.host_window, "add_built_device", None)
        if add_device is None or not add_device(new_function, choice["action"] == "review"):
            return False, None
        if selection_window:
            selection_window.remove_entry(entry_key)
            selection_window.remove_entry(choice["combined_key"])
        return False, choice["device_name"]

    def confirm_discard_changes(self, title="Unsaved Table Changes"):
        """Ask to save unsaved table changes.  Returns True to continue, False to cancel."""
        self.finish_cell_edit(True)
        if not self.has_unsaved_changes:
            return True
        answer = messagebox.askyesnocancel(title, f"The {self.tab_label} tab has unsaved changes.\n\nSave them first?",
                                           parent=self.host_window)
        if answer is None:
            return False
        return bool(self.save_table()) if answer else True


class MismatchedPanel(tk.Frame):
    """The Mismatched tab: one row per Reference / Old References pair whose numbers differ
    (see compare_reference_tables).  Old values come from Old References, new values from
    Reference.  Sortable by every header (Old / New Device and Device # also sort by the
    matching Command #); rows can be multi-selected; Update copies the new values into
    Old References and into the profile's devices - all rows, or only the selected ones."""

    def __init__(self, parent_frame, host_window):
        """Build the toolbar (Update button, explanation, count) and the table."""
        super().__init__(parent_frame, bg=PANEL_BG)
        self.host_window = host_window
        self.records_by_row_id = {}                   # table row id -> mismatch record
        self.sorted_column_id = None
        self.sort_descending = False

        toolbar = tk.Frame(self, bg=PANEL_BG, pady=6)
        toolbar.pack(fill="x", padx=8)
        tk.Button(toolbar, text="⇄  Update", bg=ACCENT2, fg=DARK_BG, font=FONT_HEAD,
                  relief="flat", padx=14, pady=3, cursor="hand2",
                  command=self.update_old_values).pack(side="left")
        tk.Label(toolbar, text="Copies the new values into Old References and the matching devices "
                               "(all rows, or only the selected ones)",
                 bg=PANEL_BG, fg=TEXT_HEAD, font=FONT_HEAD).pack(side="left", padx=(16, 0))
        self.count_label = tk.Label(toolbar, text="", bg=PANEL_BG, fg=ACCENT2, font=FONT_HEAD)
        self.count_label.pack(side="right", padx=(8, 8))

        table_container = tk.Frame(self, bg=PANEL_BG)
        table_container.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        vertical_scrollbar = ttk.Scrollbar(table_container, orient="vertical")
        horizontal_scrollbar = ttk.Scrollbar(table_container, orient="horizontal")
        self.mismatched_view = ttk.Treeview(table_container, columns=MISMATCHED_COLUMN_IDS, show="headings",
                                            selectmode="extended", yscrollcommand=vertical_scrollbar.set,
                                            xscrollcommand=horizontal_scrollbar.set)
        vertical_scrollbar.configure(command=self.mismatched_view.yview)
        horizontal_scrollbar.configure(command=self.mismatched_view.xview)
        for column_id, column_name, column_width in zip(MISMATCHED_COLUMN_IDS, MISMATCHED_COLUMNS,
                                                        MISMATCHED_COLUMN_WIDTHS):
            self.mismatched_view.heading(column_id, text=column_name, anchor=tk.W,
                                         command=lambda clicked_column=column_id: self.sort_by_column(clicked_column))
            self.mismatched_view.column(column_id, width=column_width, minwidth=50, anchor=tk.W, stretch=True)
        self.mismatched_view.tag_configure("even_row", background=ROW_EVEN)
        self.mismatched_view.tag_configure("odd_row", background=ROW_ODD)
        vertical_scrollbar.pack(side="right", fill="y")
        horizontal_scrollbar.pack(side="bottom", fill="x")
        self.mismatched_view.pack(side="left", fill="both", expand=True)
        self.show_mismatches([])

    def show_mismatches(self, mismatch_records):
        """Replace the rows with the latest comparison and keep the current sort order.
        O(rows) (plus O(rows log rows) when sorted)."""
        self.mismatched_view.delete(*self.mismatched_view.get_children())
        self.records_by_row_id = {}
        for mismatch_record in mismatch_records:
            row_id = self.mismatched_view.insert("", tk.END, values=[mismatch_record[column] for column in MISMATCHED_COLUMNS])
            self.records_by_row_id[row_id] = mismatch_record
        if self.sorted_column_id is not None:
            self.apply_sort()
        else:
            self.shade_rows()
        record_count = len(mismatch_records)
        self.count_label.configure(text=f"{record_count} mismatched row{'' if record_count == 1 else 's'}")

    def shade_rows(self):
        """Give the Mismatched rows alternating shades in their current order (after filling or
        sorting), so long lists are easier to read."""
        for row_position, row_id in enumerate(self.mismatched_view.get_children()):
            self.mismatched_view.item(row_id, tags=("odd_row" if row_position % 2 else "even_row",))

    def sort_by_column(self, column_id):
        """A Mismatched header was clicked: sort by that column, or reverse the order when it is
        already the sort column (apply_sort also orders each device's rows by its command #)."""
        if self.sorted_column_id == column_id:
            self.sort_descending = not self.sort_descending
        else:
            self.sorted_column_id, self.sort_descending = column_id, False
        self.apply_sort()

    def rows_sorted_by(self, row_ids, column_id, descending):
        """Row ids ordered by one column (numbers by value, text naturally); blanks last."""
        filled = [row_id for row_id in row_ids if str(self.mismatched_view.set(row_id, column_id)).strip()]
        blank = [row_id for row_id in row_ids if not str(self.mismatched_view.set(row_id, column_id)).strip()]
        filled.sort(key=lambda row_id: CommandTablePanel.natural_sort_key(str(self.mismatched_view.set(row_id, column_id))),
                    reverse=descending)
        return filled + blank

    def apply_sort(self):
        """Sort by the chosen column; for Old / New Device (#) each group is also ordered by
        the matching Old / New Command # (sorted first - Python's sort is stable)."""
        row_ids = list(self.mismatched_view.get_children())
        column_name = MISMATCHED_COLUMNS[MISMATCHED_COLUMN_IDS.index(self.sorted_column_id)]
        secondary_column = MISMATCHED_SECONDARY_SORT.get(column_name)
        if secondary_column:
            row_ids = self.rows_sorted_by(row_ids, MISMATCHED_COLUMN_IDS[MISMATCHED_COLUMNS.index(secondary_column)],
                                          self.sort_descending)
        row_ids = self.rows_sorted_by(row_ids, self.sorted_column_id, self.sort_descending)
        for new_position, row_id in enumerate(row_ids):
            self.mismatched_view.move(row_id, "", new_position)
        for column_id, column_label in zip(MISMATCHED_COLUMN_IDS, MISMATCHED_COLUMNS):
            arrow = ("  \u25bc" if self.sort_descending else "  \u25b2") if column_id == self.sorted_column_id else ""
            self.mismatched_view.heading(column_id, text=column_label + arrow)
        self.shade_rows()

    def update_old_values(self):
        """Update button: the selected rows, or every row when nothing is selected, are
        handed to HeliosEditor.update_old_reference_values."""
        selected_row_ids = self.mismatched_view.selection()
        chosen_row_ids = selected_row_ids if selected_row_ids else self.mismatched_view.get_children()
        chosen_records = [self.records_by_row_id[row_id] for row_id in chosen_row_ids if row_id in self.records_by_row_id]
        if not chosen_records:
            messagebox.showinfo("Update", "There are no mismatched rows.", parent=self.host_window)
            return
        self.host_window.update_old_reference_values(chosen_records)


# SOURCE TAB
SOURCE_TAB_LABEL = "Source"


SOURCE_COLUMN_WIDTHS = (420, 260, 70, 220, 170, 240, 85)


class SourcePanel(tk.Frame):
    """Tables ▸ Source.  A drop-down picks what is shown:
      * SOURCE_ALL_FILES_OPTION (the default) - the current table: for every Reference row of
        the last Generate, the folder(s) and file(s) its arg, device and command were found in
        (in that order), with its Arg #, Arg Name, Device, Command and Command #;
      * one source file (alphabetically by file name) - its folder, and every variable it
        defined with its value.
    Read-only; filled by Generate.  The data is kept by the main window
    (HeliosEditor._source_rows / _source_file_variables) so a theme switch keeps it."""

    def __init__(self, parent_frame, source_rows, file_variables=None):
        """Build the toolbar (title, file drop-down, count) and the two tables (all files /
        one file; only one is shown at a time), then show the data."""
        super().__init__(parent_frame, bg=PANEL_BG)
        self.source_rows = []
        self.file_variables = {}
        self.file_paths_by_option = {}             # drop-down text -> full file path
        toolbar = tk.Frame(self, bg=PANEL_BG, pady=6)
        toolbar.pack(fill="x", padx=8)
        tk.Label(toolbar, text="Source file", bg=PANEL_BG, fg=TEXT_HEAD, font=FONT_HEAD).pack(side="left")
        self.file_choice = tk.StringVar(value=SOURCE_ALL_FILES_OPTION)
        self.file_chooser = ttk.Combobox(toolbar, textvariable=self.file_choice, state="readonly", width=60)
        self.file_chooser.pack(side="left", padx=(8, 0))
        self.file_chooser.bind("<<ComboboxSelected>>", lambda event: self.show_chosen_view())
        self.count_label = tk.Label(toolbar, text="", bg=PANEL_BG, fg=ACCENT2, font=FONT_HEAD)
        self.count_label.pack(side="right", padx=(8, 8))
        self.all_files_view = self.build_table(SOURCE_COLUMNS, SOURCE_COLUMN_WIDTHS)
        self.file_view = self.build_table(SOURCE_FILE_COLUMNS, (520, 520, 160))
        self.show_source_data(source_rows, file_variables or {})

    def build_table(self, column_names, column_widths):
        """One scrollable read-only table (kept in its own frame so it can be shown / hidden)."""
        container = tk.Frame(self, bg=PANEL_BG)
        vertical_scrollbar = ttk.Scrollbar(container, orient="vertical")
        horizontal_scrollbar = ttk.Scrollbar(container, orient="horizontal")
        column_ids = [f"column_{position}" for position in range(len(column_names))]
        table_view = ttk.Treeview(container, columns=column_ids, show="headings", selectmode="extended",
                                  yscrollcommand=vertical_scrollbar.set, xscrollcommand=horizontal_scrollbar.set)
        vertical_scrollbar.configure(command=table_view.yview)
        horizontal_scrollbar.configure(command=table_view.xview)
        for column_id, column_name, column_width in zip(column_ids, column_names, column_widths):
            table_view.heading(column_id, text=column_name, anchor=tk.W)
            table_view.column(column_id, width=column_width, minwidth=60, anchor=tk.W, stretch=True)
        table_view.tag_configure("even_row", background=ROW_EVEN)
        table_view.tag_configure("odd_row", background=ROW_ODD)
        vertical_scrollbar.pack(side="right", fill="y")
        horizontal_scrollbar.pack(side="bottom", fill="x")
        table_view.pack(side="left", fill="both", expand=True)
        table_view.container = container
        return table_view

    @staticmethod
    def fill_table(table_view, rows_of_cells):
        """Replace every row of one of the Source tab's tables with rows_of_cells (each a list of
        cell texts), alternating the row shading. O(rows)."""
        table_view.delete(*table_view.get_children())
        for row_position, cell_texts in enumerate(rows_of_cells):
            table_view.insert("", tk.END, values=cell_texts, tags=("odd_row" if row_position % 2 else "even_row",))

    def show_source_data(self, source_rows, file_variables):
        """New data from Generate: rebuild the drop-down (every file named by the rows or that
        defined variables, alphabetically by file name; files sharing a name also show their
        folder) and show the current choice when it still exists, else the current table."""
        self.source_rows = list(source_rows)
        self.file_variables = dict(file_variables)
        file_paths = set(self.file_variables)
        for source_row in self.source_rows:
            file_paths.update(source_row.get(SOURCE_FILE_PATHS_KEY, []))
        name_counts = {}
        for file_path in file_paths:
            name_counts[os.path.basename(file_path)] = name_counts.get(os.path.basename(file_path), 0) + 1
        self.file_paths_by_option = {}
        for file_path in sorted(file_paths, key=lambda path: (os.path.basename(path).lower(), path.lower())):
            file_name = os.path.basename(file_path)
            option_text = file_name if name_counts[file_name] == 1 else f"{file_name}   ({os.path.dirname(file_path)})"
            self.file_paths_by_option[option_text] = file_path
        self.file_chooser.configure(values=[SOURCE_ALL_FILES_OPTION] + list(self.file_paths_by_option))
        if self.file_choice.get() not in self.file_paths_by_option:
            self.file_choice.set(SOURCE_ALL_FILES_OPTION)
        self.fill_table(self.all_files_view, [[source_row.get(column, "") for column in SOURCE_COLUMNS]
                                              for source_row in self.source_rows])
        self.show_chosen_view()

    def rows_of_file(self, file_path):
        """(folder, variable name, value) for every variable the file defined, in file order."""
        return [(os.path.dirname(file_path), variable_name, value_text)
                for variable_name, value_text in self.file_variables.get(file_path, [])]

    def show_chosen_view(self):
        """Show the table for the drop-down's choice: the current table, or one file's variables."""
        chosen_option = self.file_choice.get()
        if chosen_option in self.file_paths_by_option:
            file_rows = self.rows_of_file(self.file_paths_by_option[chosen_option])
            self.fill_table(self.file_view, file_rows)
            self.all_files_view.container.pack_forget()
            self.file_view.container.pack(fill="both", expand=True, padx=8, pady=(0, 8))
            row_count, row_word = len(file_rows), "variable"
        else:
            self.file_view.container.pack_forget()
            self.all_files_view.container.pack(fill="both", expand=True, padx=8, pady=(0, 8))
            row_count, row_word = len(self.source_rows), "row"
        self.count_label.configure(text=f"{row_count} {row_word}{'' if row_count == 1 else 's'}")

    def show_view_and_select(self, option_text, row_position):
        """For Find: show a view (SOURCE_ALL_FILES_OPTION or a file option) and select the
        row at row_position in it."""
        self.file_choice.set(option_text if option_text in self.file_paths_by_option else SOURCE_ALL_FILES_OPTION)
        self.show_chosen_view()
        table_view = self.file_view if option_text in self.file_paths_by_option else self.all_files_view
        row_ids = table_view.get_children()
        if 0 <= row_position < len(row_ids):
            table_view.selection_set(row_ids[row_position])
            table_view.see(row_ids[row_position])


class DeviceDetailsWindow(tk.Toplevel):
    """Details: shown below Device Information for a row with an Arg #, Device # and
    Command #.  Lists, stacked, the element's Hint, arg_lim and arg_val as Generate kept them
    (function parameters hint_ / arg_lim_ / arg_val_, or table fields hint / arg_lim /
    arg_value).  Closed together with Device Information."""

    def __init__(self, parent_window, element_detail):
        """Build the Details window: a heading and the element's Hint, arg_lim and arg_val stacked
        one per line, each read from the parameters Generate kept (element_parameter), blank
        when the element had none."""
        super().__init__(parent_window)
        self.title("Details")
        self.configure(bg=PANEL_BG)
        self.transient(parent_window)
        self.resizable(False, False)
        content = tk.Frame(self, bg=PANEL_BG, padx=16, pady=10)
        content.pack(fill="both", expand=True)
        tk.Label(content, text="Details", bg=PANEL_BG, fg=ACCENT, font=FONT_TITLE).pack(anchor="w", pady=(0, 6))
        for label_text, parameter_names in (("Hint", ("hint", "help")), ("arg_lim", ("arg_lim",)),
                                            ("arg_val", ("arg_val", "arg_value"))):
            tk.Label(content, text=f"{label_text} = {element_parameter(element_detail, *parameter_names)}",
                     bg=PANEL_BG, fg=TEXT_PRI, font=FONT_MONO, anchor="w", justify="left",
                     wraplength=520).pack(anchor="w", pady=1)


SELECTION_COLUMNS = ("Arg#", "Arg Name", "Device", "Device ID", "Command", "Command#")


SELECTION_COLUMN_WIDTHS = (60, 170, 130, 80, 170, 100)


class SelectionWindow(tk.Toplevel):
    """Selection: the reference rows chosen for Build Device, to the right of Device
    Information.  Entries leave the list when they are added, skipped, combined or removed
    (Remove button).  Combine uses the entry selected here as the second option."""

    def __init__(self, parent_window, entries, columns=None, widths=None):
        """entries: [(row key, row dict)] in table order.  Builds the list and the Remove button.
        columns / widths replace the default Build Device columns (Change Device ID uses its own
        headings); a row dict is read by column name ("Device ID" also reads a table row's
        "Device #")."""
        super().__init__(parent_window)
        columns = columns or SELECTION_COLUMNS
        widths = widths or (SELECTION_COLUMN_WIDTHS if columns is SELECTION_COLUMNS else (110,) * len(columns))
        self.title("Selection")
        self.configure(bg=PANEL_BG)
        self.transient(parent_window)
        self.rows_by_key = {}
        content = tk.Frame(self, bg=PANEL_BG, padx=10, pady=10)
        content.pack(fill="both", expand=True)
        column_ids = [f"c{position}" for position in range(len(columns))]
        self.selection_view = ttk.Treeview(content, columns=column_ids, show="headings",
                                           selectmode="extended", height=12)
        for column_id, column_name, column_width in zip(column_ids, columns, widths):
            self.selection_view.heading(column_id, text=column_name, anchor=tk.W)
            self.selection_view.column(column_id, width=column_width, minwidth=50, anchor=tk.W)
        self.selection_view.tag_configure("current_entry", background=ACCENT, foreground=DARK_BG)
        self.selection_view.pack(fill="both", expand=True)
        for row_key, table_row in entries:
            self.rows_by_key[row_key] = table_row
            self.selection_view.insert("", tk.END, iid=row_key, values=tuple(
                self.cell_text(table_row, column_name) for column_name in columns))
        tk.Button(content, text="Remove", bg=MID_BG, fg=TEXT_PRI, font=FONT_UI, relief="flat", padx=12, pady=3,
                  cursor="hand2", command=self.remove_selected).pack(anchor="e", pady=(8, 0))

    @staticmethod
    def cell_text(table_row, column_name):
        """The text a row dict gives for one Selection column: the table's own names (Arg #,
        Command #, Device #) are read for the matching short headings."""
        aliases = {"Arg#": "Arg #", "Command#": "Command #", "Device ID": "Device #"}
        if column_name in table_row:
            text = table_row[column_name]
        else:
            text = table_row.get(aliases.get(column_name, column_name), "")
        return prettify_label(text) if column_name == "Device" else text      # as JSON Controls shows it

    def remaining_entries(self):
        """The Selection list's entries that are still waiting, as [(row key, row dict)] in list
        order; the Build Device loop takes the first one each time."""
        return [(row_key, self.rows_by_key[row_key]) for row_key in self.selection_view.get_children()]

    def remove_entry(self, row_key):
        """Take one entry out of the list (no-op when it is already gone)."""
        if row_key is not None and self.selection_view.exists(row_key):
            self.selection_view.delete(row_key)

    def remove_selected(self):
        """Remove button: take the entries selected in the Selection list out of it, so the Build
        Device loop skips them."""
        for row_key in self.selection_view.selection():
            self.remove_entry(row_key)

    def selected_entry(self):
        """(row key, row dict) of the entry selected in the list, or None."""
        selected_keys = self.selection_view.selection()
        if not selected_keys:
            return None
        return selected_keys[0], self.rows_by_key[selected_keys[0]]

    def mark_current(self, row_key):
        """Highlight the entry that Device Information is building, so it is clear which row of the
        Selection list is being worked on; every other entry is shown normally."""
        for listed_key in self.selection_view.get_children():
            self.selection_view.item(listed_key, tags=("current_entry",) if listed_key == row_key else ())


class BuildDeviceDialog(tk.Toplevel):
    """Device Information (Build Device): shows what the new device gets from a table row
    (Export ID(Arg) = Arg #, Device = Device, Device ID = Device #, Action ID = Command #,
    Description = Note), and lets the user pick the device type and the name: the element's
    Help text (default for rows made by function calls), the row's Arg Name, its Command, or
    a name typed in.  With several rows selected it also offers Skip and Combine (the second
    entry is picked in the Selection window).  Not modal, so the Selection window can be used.
    result = {"action": "create" | "review" | "skip", "helios_type", "name", "device_name",
              "device_number", "combined_key", "combined_row"} or None when cancelled."""

    def __init__(self, parent_window, table_row, function_return_types=None, element_detail=None,
                 discovered_devices=None, default_device_name="", selection_window=None, entry_key=None):
        """Build the Build Device dialog for one table row: what the row fills in, a device type
        list (defaulted by guess_helios_type_for_row from the row and the function return
        types), the name choice (Arg Name / Command / typed) and the create / review / cancel
        buttons.  When the element has a position count (its function's count_), the dialog
        defaults to "Review in Add dialog" (Enter) and the Add dialog opens with that count.
        The Device line is a drop-down you can type in: every device name Generate discovered,
        alphabetically, narrowed while typing.  When the row has no Device #, a chosen device
        whose number is known fills the Device ID.  default_device_name (the previous device of
        a multi-row build) fills the Device box when the row has no device of its own."""
        super().__init__(parent_window)
        self.selection_window = selection_window      # None when one row is being built
        self.entry_key = entry_key
        self.combined_key, self.combined_row = None, None
        self.help_text = element_help_text(element_detail)
        self.position_count = (element_detail or {}).get("position_count")
        self.position_values = (element_detail or {}).get("position_values")
        self.title("Device Information")
        self.configure(bg=PANEL_BG)
        self.transient(parent_window)
        self.resizable(False, False)
        self.result = None
        self.table_row = table_row
        self._remember_device_names(table_row, discovered_devices, default_device_name)

        content = tk.Frame(self, bg=PANEL_BG, padx=16, pady=12)
        content.pack(fill="both", expand=True)
        tk.Label(content, text="Device Information", bg=PANEL_BG, fg=ACCENT,
                 font=FONT_TITLE).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 10))
        next_row = self._add_filled_fields(content, table_row, default_device_name)
        self.update_device_id_label()
        next_row = self._add_device_type_section(content, next_row, function_return_types)
        next_row = self._add_name_choices(content, next_row)
        self._add_buttons(content, next_row)

        self.update_idletasks()
        dialog_width, dialog_height = self.winfo_reqwidth(), self.winfo_reqheight()
        position_x, position_y = centered_position_on_parent(parent_window, dialog_width, dialog_height)
        self.geometry(f"+{position_x}+{position_y}")
        self.default_button.focus_set()          # not modal: the Selection window stays usable

    def _remember_device_names(self, table_row, discovered_devices, default_device_name):
        """The device names the Device drop-down offers, and how typed names map to them."""
        self.discovered_devices = dict(discovered_devices or {})
        self.all_device_names = device_names_as_shown(self.discovered_devices)    # as JSON Controls shows them
        self.device_names_by_lowercase = device_name_lookup(sorted_device_names(self.discovered_devices))
        for own_name in (table_row.get("Device", ""), default_device_name):     # names not discovered
            own_name = str(own_name or "").strip()
            if own_name:
                self.device_names_by_lowercase.setdefault(prettify_label(own_name).lower(), own_name)

    def _add_filled_fields(self, content, table_row, default_device_name):
        """What the row fills in; the Device line is a typable drop-down of the discovered names.
        Returns the next free grid row."""
        filled_fields = (("Export ID(Arg)", table_row.get("Arg #", "")), ("Device", None),
                         ("Device ID", table_row.get("Device #", "")), ("Action ID", table_row.get("Command #", "")),
                         ("Description", table_row.get("Note", "") or "(type default)"))
        for row_number, (field_label, field_value) in enumerate(filled_fields, start=1):
            tk.Label(content, text=field_label, bg=PANEL_BG, fg=TEXT_SEC, font=FONT_UI).grid(
                row=row_number, column=0, sticky="w", padx=(0, 12), pady=1)
            if field_label == "Device":
                self._add_device_chooser(content, row_number, table_row, default_device_name)
                continue
            value_label = tk.Label(content, text=field_value or "—", bg=PANEL_BG, fg=TEXT_PRI, font=FONT_MONO)
            value_label.grid(row=row_number, column=1, columnspan=2, sticky="w", pady=1)
            if field_label == "Device ID":
                self.device_id_label = value_label
            elif field_label == "Action ID":
                self.action_id_label = value_label
        return len(filled_fields) + 1

    def _add_device_chooser(self, content, row_number, table_row, default_device_name):
        """The Device drop-down (typable, narrowed while typing)."""
        self.device_variable = tk.StringVar(
            value=prettify_label(table_row.get("Device", "").strip() or default_device_name))
        self.device_chooser = ttk.Combobox(content, textvariable=self.device_variable,
                                           values=self.all_device_names, width=34)
        self.device_chooser.grid(row=row_number, column=1, columnspan=2, sticky="w", pady=1)
        self.device_chooser.bind("<KeyRelease>", self.on_device_text_typed)
        self.device_chooser.bind("<<ComboboxSelected>>", lambda event: self.update_device_id_label())

    def _add_device_type_section(self, content, next_row, function_return_types):
        """The device type list, the note about stored ids, and the position hint. Returns the next row."""
        tk.Label(content, text="Device type", bg=PANEL_BG, fg=TEXT_SEC, font=FONT_UI).grid(
            row=next_row, column=0, sticky="w", padx=(0, 12), pady=(10, 2))
        self.type_labels = [TAB_LABELS[helios_type] for helios_type in HELIOS_TYPES]
        self.type_variable = tk.StringVar(value=TAB_LABELS[guess_helios_type_for_row(self.table_row, function_return_types)])
        ttk.Combobox(content, textvariable=self.type_variable, values=self.type_labels, state="readonly",
                     width=24).grid(row=next_row, column=1, columnspan=2, sticky="w", pady=(10, 2))
        next_row += 1
        tk.Label(content, text="Device ID / Action ID are stored by Push Button, Switch, Axis and "
                               "Rotary Encoder devices.", bg=PANEL_BG, fg=TEXT_SEC, font=FONT_UI,
                 wraplength=420, justify="left").grid(row=next_row, column=0, columnspan=3, sticky="w")
        next_row += 1
        position_hint = self._position_hint_text()
        if position_hint:
            tk.Label(content, text=position_hint,
                     bg=PANEL_BG, fg=ACCENT2, font=FONT_UI, wraplength=420, justify="left").grid(
                row=next_row, column=0, columnspan=3, sticky="w", pady=(4, 0))
            next_row += 1
        self.combined_label = tk.Label(content, text="", bg=PANEL_BG, fg=ACCENT2, font=FONT_UI,
                                       wraplength=420, justify="left")
        self.combined_label.grid(row=next_row, column=0, columnspan=3, sticky="w")
        return next_row + 1

    def _position_hint_text(self):
        """The note about the positions the element's function gave (3 values, or a count), or ''."""
        if self.position_values:
            value_texts = ", ".join(format_number_text(value) for value in self.position_values)
            return (f"As a Switch it gets 3 positions ({value_texts}): minimum "
                    f"{format_number_text(self.position_values[0])}, maximum "
                    f"{format_number_text(self.position_values[-1])}.")
        if self.position_count:
            return (f"This element has {self.position_count} positions: it opens in the Add dialog "
                    f"with a position count of {self.position_count}.")
        return ""

    def _add_name_choices(self, content, next_row):
        """The Name choice: help text, Arg Name, Command or a typed name. Returns the next row."""
        tk.Label(content, text="Name", bg=PANEL_BG, fg=TEXT_SEC, font=FONT_UI).grid(
            row=next_row, column=0, sticky="nw", padx=(0, 12), pady=(10, 2))
        arg_name = self.table_row.get("Arg Name", "").strip()
        command_name = self.table_row.get("Command", "").strip()
        self.name_choice = tk.StringVar(value=default_name_choice(self.help_text, arg_name, command_name))
        self.manual_name = tk.StringVar(value=self.help_text or arg_name or command_name)
        radio_options = dict(bg=PANEL_BG, fg=TEXT_PRI, selectcolor=MID_BG, activebackground=PANEL_BG,
                             activeforeground=TEXT_PRI, font=FONT_UI, anchor="w", highlightthickness=0)
        if self.help_text:                                  # the element function's help text
            tk.Radiobutton(content, text=f"Help:  {self.help_text}", variable=self.name_choice, value="help",
                           **radio_options).grid(row=next_row, column=1, columnspan=2, sticky="w", pady=(10, 0))
            next_row += 1
        tk.Radiobutton(content, text=f"Arg Name:  {arg_name or '(blank)'}", variable=self.name_choice,
                       value="arg_name", state=menu_state(arg_name), **radio_options).grid(
            row=next_row, column=1, columnspan=2, sticky="w", pady=(10, 0))
        tk.Radiobutton(content, text=f"Command:  {command_name or '(blank)'}", variable=self.name_choice,
                       value="command", state=menu_state(command_name), **radio_options).grid(
            row=next_row + 1, column=1, columnspan=2, sticky="w")
        tk.Radiobutton(content, text="Type a name:", variable=self.name_choice, value="manual",
                       **radio_options).grid(row=next_row + 2, column=1, sticky="w")
        self.manual_entry = tk.Entry(content, textvariable=self.manual_name, width=28, bg=MID_BG, fg=TEXT_PRI,
                                     insertbackground=TEXT_PRI, relief="flat", font=FONT_MONO,
                                     highlightthickness=1, highlightcolor=ACCENT, highlightbackground=BORDER)
        self.manual_entry.grid(row=next_row + 2, column=2, sticky="w", padx=(4, 0))
        self.manual_entry.bind("<FocusIn>", lambda event: self.name_choice.set("manual"))
        return next_row + 3

    def _add_buttons(self, content, next_row):
        """Cancel, Skip / Combine (several rows), Review and Create buttons; Enter runs the blue one."""
        button_row = tk.Frame(content, bg=PANEL_BG)
        button_row.grid(row=next_row, column=0, columnspan=3, sticky="e", pady=(14, 0))
        tk.Button(button_row, text="Cancel", bg=MID_BG, fg=TEXT_PRI, font=FONT_UI, relief="flat",
                  padx=12, pady=3, cursor="hand2", command=self.destroy).pack(side="right", padx=(8, 0))
        if self.selection_window is not None:              # several rows: skip / combine entries
            tk.Button(button_row, text="Skip", bg=MID_BG, fg=TEXT_PRI, font=FONT_UI, relief="flat",
                      padx=12, pady=3, cursor="hand2", command=self.skip_entry).pack(side="right", padx=(8, 0))
            tk.Button(button_row, text="Combine", bg=MID_BG, fg=TEXT_PRI, font=FONT_UI, relief="flat",
                      padx=12, pady=3, cursor="hand2", command=self.combine_with_selected).pack(side="right", padx=(8, 0))
        review_is_default = bool(self.position_count)        # a count: review (and set positions) first
        review_button = tk.Button(button_row, text="Review in Add dialog…", bg=ACCENT if review_is_default else ACCENT2,
                                  fg=DARK_BG, font=FONT_HEAD, relief="flat", padx=12, pady=3, cursor="hand2",
                                  highlightthickness=0, command=lambda: self.confirm(True))
        review_button.pack(side="right", padx=(8, 0))
        create_button = tk.Button(button_row, text="Create device", bg=ACCENT2 if review_is_default else ACCENT,
                                  fg=DARK_BG, font=FONT_HEAD, relief="flat", padx=12, pady=3, cursor="hand2",
                                  highlightthickness=0, command=lambda: self.confirm(False))
        create_button.pack(side="right")
        self.default_review_first = review_is_default
        self.default_button = review_button if review_is_default else create_button   # blue, Enter, focus
        self.bind("<Return>", lambda event: None if event.widget is self.device_chooser
                  else self.confirm(self.default_review_first))
        self.bind("<Escape>", lambda event: self.destroy())

    def chosen_device(self):
        """(device name, device # text) for the new device: the name in the Device box (a typed
        name matching a discovered device, upper / lower case ignored, becomes that device's
        exact name), and the row's Device # - or, when the row has none, the chosen device's
        discovered number."""
        device_name = self.device_variable.get().strip()
        if device_name and device_name not in self.discovered_devices:
            device_name = self.device_names_by_lowercase.get(device_name.lower(), device_name)   # stored name
        row_device_number = self.table_row.get("Device #", "").strip()
        if row_device_number:
            return device_name, row_device_number
        return device_name, self.discovered_devices.get(device_name, "")

    def update_device_id_label(self):
        """Show the Device ID the new device will get (see chosen_device)."""
        _device_name, device_number = self.chosen_device()
        self.device_id_label.configure(text=device_number or "—")

    def on_device_text_typed(self, event):
        """While typing a device name: narrow the drop-down to the names containing the text
        (upper / lower case ignored) and update the Device ID shown."""
        if event.keysym in ("Up", "Down", "Return", "Escape", "Tab"):
            return
        typed_text = self.device_variable.get().strip().lower()
        self.device_chooser.configure(values=[device_name for device_name in self.all_device_names
                                              if typed_text in device_name.lower()] if typed_text
                                      else self.all_device_names)
        self.update_device_id_label()

    def skip_entry(self):
        """Skip: this entry is not added (it leaves the Selection list)."""
        self.result = {"action": "skip"}
        self.destroy()

    def combine_with_selected(self):
        """Combine: the entry selected in the Selection window becomes this device's second
        option (see apply_combined_entry).  Only two entries combine: choosing again replaces
        the second one."""
        selected_entry = self.selection_window.selected_entry() if self.selection_window else None
        if selected_entry is None or selected_entry[0] == self.entry_key:
            messagebox.showinfo("Combine", "Select the second entry in the Selection window, then press Combine.",
                                parent=self)
            return
        self.combined_key, self.combined_row = selected_entry
        self.combined_label.configure(
            text=f"Combined with: Arg # {self.combined_row.get('Arg #', '') or '—'}, "
                 f"{self.combined_row.get('Arg Name', '') or self.combined_row.get('Command', '')}, "
                 f"Command # {self.combined_row.get('Command #', '') or '—'} (the device's second option)")
        if self.combined_row.get("Command #", "").strip():
            self.action_id_label.configure(
                text=f"{self.table_row.get('Command #', '') or '—'} + {self.combined_row.get('Command #', '')}")

    def chosen_name(self):
        """The name picked in the dialog: the Help text, the row's Arg Name, its Command, or the
        typed name."""
        choice = self.name_choice.get()
        if choice == "help":
            return self.help_text
        if choice == "arg_name":
            return self.table_row.get("Arg Name", "").strip()
        if choice == "command":
            return self.table_row.get("Command", "").strip()
        return self.manual_name.get().strip()

    def confirm(self, review_first):
        """Create or Review button: check a name was chosen, store the choices in result (see
        the class notes) and close."""
        device_name = self.chosen_name()
        if not device_name:
            messagebox.showinfo("Build Device", "Choose or type a name for the device.", parent=self)
            return
        helios_type = HELIOS_TYPES[self.type_labels.index(self.type_variable.get())]
        chosen_device, chosen_device_number = self.chosen_device()
        self.result = {"action": "review" if review_first else "create", "helios_type": helios_type,
                       "name": device_name, "device_name": chosen_device, "device_number": chosen_device_number,
                       "combined_key": self.combined_key, "combined_row": self.combined_row}
        self.destroy()


# VIEWPORT TAB
# Lists the text passed to every try_find_assigned_viewport("...") call found by
# Table ▸ Generate… (see find_viewport_calls).  Every call is listed, so a name used by
# several indicators appears several times.  Read-only.
VIEWPORT_TAB_LABEL = "Viewport"


class ViewportPanel(tk.Frame):
    """Read-only list of viewport calls: the viewport text and the file it is in.
    The calls themselves are kept by the main window (HeliosEditor._viewport_calls) so
    they survive the tab rebuild of a theme switch; this panel only displays them."""

    VIEWPORT_COLUMNS = (("viewport", "Viewport", 260), ("file", "File", 760))

    def __init__(self, parent_frame, viewport_calls):
        """Build the Viewport tab: a count and a two-column list (viewport text, file) filled
        with viewport_calls."""
        super().__init__(parent_frame, bg=PANEL_BG)
        toolbar = tk.Frame(self, bg=PANEL_BG, pady=6)
        toolbar.pack(fill="x", padx=8)
        tk.Label(toolbar, text="try_find_assigned_viewport() calls   (filled by Table ▸ Generate…)",
                 bg=PANEL_BG, fg=TEXT_HEAD, font=FONT_HEAD).pack(side="left")
        self.count_label = tk.Label(toolbar, text="", bg=PANEL_BG, fg=ACCENT2, font=FONT_HEAD)
        self.count_label.pack(side="right", padx=(8, 8))

        list_container = tk.Frame(self, bg=PANEL_BG)
        list_container.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        vertical_scrollbar = ttk.Scrollbar(list_container, orient="vertical")
        horizontal_scrollbar = ttk.Scrollbar(list_container, orient="horizontal")   # long paths
        column_ids = [column_id for column_id, _label, _width in self.VIEWPORT_COLUMNS]
        self.viewport_view = ttk.Treeview(list_container, columns=column_ids, show="headings",
                                          selectmode="extended", yscrollcommand=vertical_scrollbar.set,
                                          xscrollcommand=horizontal_scrollbar.set)
        vertical_scrollbar.configure(command=self.viewport_view.yview)
        horizontal_scrollbar.configure(command=self.viewport_view.xview)
        for column_id, column_label, column_width in self.VIEWPORT_COLUMNS:
            self.viewport_view.heading(column_id, text=column_label, anchor=tk.W)
            self.viewport_view.column(column_id, width=column_width, minwidth=80, anchor=tk.W, stretch=True)
        self.viewport_view.tag_configure("even_row", background=ROW_EVEN)
        self.viewport_view.tag_configure("odd_row", background=ROW_ODD)
        vertical_scrollbar.pack(side="right", fill="y")
        horizontal_scrollbar.pack(side="bottom", fill="x")
        self.viewport_view.pack(side="left", fill="both", expand=True)
        self.show_viewport_calls(viewport_calls)

    def show_viewport_calls(self, viewport_calls):
        """Replace the list: one row per call, (viewport text, file path).  O(number of calls)."""
        self.viewport_view.delete(*self.viewport_view.get_children())
        for row_position, (viewport_text, file_path) in enumerate(viewport_calls):
            self.viewport_view.insert("", tk.END, values=(viewport_text, file_path),
                                      tags=("odd_row" if row_position % 2 else "even_row",))
        call_count = len(viewport_calls)
        self.count_label.configure(text=f"{call_count} call{'' if call_count == 1 else 's'}")


AIRCRAFT_FOLDER_IN_PATH = re.compile(r"[\\/]Mods[\\/]aircraft[\\/]([^\\/]+)", re.IGNORECASE)


def aircraft_of_viewport_files(loaded_data):
    """The aircraft folder name found in the first viewport file path that has one, or None."""
    if not isinstance(loaded_data, dict):
        return None
    for viewport in loaded_data.get(TABLE_FILE_VIEWPORTS_KEY) or []:
        if isinstance(viewport, dict):
            match = AIRCRAFT_FOLDER_IN_PATH.search(str(viewport.get("File", "")))
            if match:
                return match.group(1)
    return None


def reference_table_aircraft(loaded_data, file_path=""):
    """The aircraft a reference table file is for: the aircraft folder its viewport files
    are in (...\\Mods\\aircraft\\FA-18C\\...), else the name Generate gives the file
    ('FA-18C Reference Table.json'); None when it cannot be told."""
    aircraft = aircraft_of_viewport_files(loaded_data)
    if aircraft:
        return aircraft
    file_name = os.path.basename(file_path or "")
    if file_name.lower().endswith(REFERENCE_TABLE_FILE_SUFFIX.lower()):
        return file_name[: -len(REFERENCE_TABLE_FILE_SUFFIX)].strip() or None
    return None


LOGGER_ORANGE = "#ff9a00"      # bright orange: in the logger and the Reference table, not in the interface


class ReferenceDataTab:
    """The Reference Data tab (Tables): the Reference and Old References tables, Mismatched, Viewport and Source, and Find / device changes that use them."""

    def _build_reference_data_tab(self):
        """Build the Tables tab: Current Data, Old References, Mismatched, Viewport and Source."""
        # ---- Tables: Current Data, Old References, Mismatched, Viewport
        tables_frame = tk.Frame(self._main_notebook, bg=PANEL_BG)
        self._main_notebook.add(tables_frame, text=TABLES_TAB_LABEL)
        self._tables_notebook = ttk.Notebook(tables_frame)
        self._tables_notebook.pack(fill="both", expand=True, padx=0, pady=(4, 0))
        # The Reference table.  Its rows survive tab rebuilds through self._command_table_state.
        table_frame = tk.Frame(self._tables_notebook, bg=PANEL_BG)
        self._tables_notebook.add(table_frame, text=COMMAND_TABLE_TAB_LABEL)
        self._command_table_panel = CommandTablePanel(table_frame, self, self._command_table_state)
        self._command_table_panel.pack(fill="both", expand=True)
        self._command_table_state = None
        # Old References: the same table in the old role (no buttons), then the Mismatched list.
        old_reference_frame = tk.Frame(self._tables_notebook, bg=PANEL_BG)
        self._tables_notebook.add(old_reference_frame, text=OLD_REFERENCE_TAB_LABEL)
        self._old_reference_panel = CommandTablePanel(old_reference_frame, self, self._old_reference_state,
                                                      panel_role=OLD_REFERENCE_ROLE)
        self._old_reference_panel.pack(fill="both", expand=True)
        self._old_reference_state = None
        mismatched_frame = tk.Frame(self._tables_notebook, bg=PANEL_BG)
        self._tables_notebook.add(mismatched_frame, text=MISMATCHED_TAB_LABEL)
        self._mismatched_panel = MismatchedPanel(mismatched_frame, self)
        self._mismatched_panel.pack(fill="both", expand=True)
        self.schedule_reference_comparison()         # fill Mismatched / blue rows after a rebuild
        viewport_frame = tk.Frame(self._tables_notebook, bg=PANEL_BG)
        self._tables_notebook.add(viewport_frame, text=VIEWPORT_TAB_LABEL)
        self._viewport_panel = ViewportPanel(viewport_frame, self._viewport_calls)
        self._viewport_panel.pack(fill="both", expand=True)
        # Source: where each Reference row was found (after Viewport).
        source_frame = tk.Frame(self._tables_notebook, bg=PANEL_BG)
        self._tables_notebook.add(source_frame, text=SOURCE_TAB_LABEL)
        self._source_panel = SourcePanel(source_frame, self._source_rows, self._source_file_variables)
        self._source_panel.pack(fill="both", expand=True)


    def _find_in_tables(self, query):
        """Rows of the Tables tabs whose text contains query (ignoring upper / lower case), as
        (tab label, table view, row id, the five Find cells).  Cells: where it was found,
        Arg #, a name (Arg Name, else Command, else Note), Device #, Command #."""
        found_rows = []
        found_rows += self._find_in_command_and_old_tables(query)
        found_rows += self._find_in_mismatched_table(query)
        found_rows += self._find_in_source_table(query)
        found_rows += self._find_in_viewport_table(query)
        return found_rows

    def _find_in_command_and_old_tables(self, query):
        """Matches in the Command Table and Old Reference tabs."""
        matches = []
        for tab_label, panel in ((COMMAND_TABLE_TAB_LABEL, self._command_table_panel),
                                 (OLD_REFERENCE_TAB_LABEL, self._old_reference_panel)):
            if panel is not None and panel.winfo_exists():
                matches += self._find_in_table_panel(tab_label, panel, query)
        return matches

    @staticmethod
    def _find_in_table_panel(tab_label, panel, query):
        """Matches in the rows of one table panel."""
        matches = []
        for row_id, table_row in panel.rows_with_ids():
            if any(query in cell_text.lower() for cell_text in table_row.values()):
                shown_name = table_row["Arg Name"] or table_row["Command"] or table_row["Note"]
                matches.append((tab_label, panel.table_view, row_id,
                                (f"{tab_label} table", table_row["Arg #"], shown_name,
                                 table_row["Device #"], table_row["Command #"])))
        return matches

    def _find_in_mismatched_table(self, query):
        """Matches in the Mismatched tab."""
        mismatched_panel = self._mismatched_panel
        if mismatched_panel is None or not mismatched_panel.winfo_exists():
            return []
        return [(MISMATCHED_TAB_LABEL, mismatched_panel.mismatched_view, row_id,
                 (f"{MISMATCHED_TAB_LABEL} table", record["New Arg #"], record["Arg Name"],
                  record["New Device #"], record["New Command #"]))
                for row_id, record in mismatched_panel.records_by_row_id.items()
                if any(query in str(record[column]).lower() for column in MISMATCHED_COLUMNS)]

    def _find_in_source_table(self, query):
        """Matches in the Source tab: the current table, then each file's variables."""
        source_panel = self._source_panel
        if source_panel is None or not source_panel.winfo_exists():
            return []
        return self._find_in_source_rows(source_panel, query) + self._find_in_source_files(source_panel, query)

    @staticmethod
    def _find_in_source_rows(source_panel, query):
        """Matches in the Source tab's copy of the current table."""
        matches = []
        for row_position, source_row in enumerate(source_panel.source_rows):
            if any(query in str(source_row.get(column, "")).lower() for column in SOURCE_COLUMNS):
                matches.append((SOURCE_TAB_LABEL, source_panel, (SOURCE_ALL_FILES_OPTION, row_position),
                                (f"{SOURCE_TAB_LABEL} table", source_row.get("Arg #", ""),
                                 source_row.get("Arg Name", "") or source_row.get("Command", ""), "",
                                 source_row.get("Command #", ""))))
        return matches

    @staticmethod
    def _find_in_source_files(source_panel, query):
        """Matches in the variables each source file defines."""
        matches = []
        for option_text, file_path in source_panel.file_paths_by_option.items():
            for row_position, (folder_path, variable_name, value_text) in enumerate(source_panel.rows_of_file(file_path)):
                if query in variable_name.lower() or query in value_text.lower() or query in folder_path.lower():
                    matches.append((SOURCE_TAB_LABEL, source_panel, (option_text, row_position),
                                    (f"{SOURCE_TAB_LABEL}: {os.path.basename(file_path)}", value_text,
                                     variable_name, "", "")))
        return matches

    def _find_in_viewport_table(self, query):
        """Matches in the Viewports tab."""
        viewport_panel = self._viewport_panel
        if viewport_panel is None or not viewport_panel.winfo_exists():
            return []
        matches = []
        viewport_view = viewport_panel.viewport_view
        for row_id in viewport_view.get_children():
            viewport_text, file_path = (str(value) for value in viewport_view.item(row_id, "values"))
            if query in viewport_text.lower() or query in file_path.lower():
                matches.append((VIEWPORT_TAB_LABEL, viewport_view, row_id,
                                (f"{VIEWPORT_TAB_LABEL} table", "", viewport_text, "", "")))
        return matches

    def _jump_to_table_row(self, tab_label, table_view, table_row_id):
        """Select a found row in its Tables tab (in the Source tab: a view option and row position)."""
        if isinstance(table_view, SourcePanel):
            if table_view.winfo_exists():
                self._select_tab_by_label(tab_label)
                table_view.show_view_and_select(*table_row_id)
            return
        if table_view.winfo_exists() and table_view.exists(table_row_id):
            self._select_tab_by_label(tab_label)
            table_view.selection_set(table_row_id)
            table_view.see(table_row_id)

    def _go_to_table_row(self, table, event):
        """Double-click on a Warnings row whose iid is the device's position: show it in its tab."""
        row = table.identify_row(event.y)
        if row:
            self._go_to_function(int(row))

    def update_source_list(self, source_rows, file_variables=None):
        """Called by Generate: keep the Source rows and each file's variables, and show them."""
        self._source_rows = list(source_rows)
        self._source_file_variables = dict(file_variables or {})
        if self._source_panel is not None and self._source_panel.winfo_exists():
            self._source_panel.show_source_data(self._source_rows, self._source_file_variables)

    def update_viewport_list(self, viewport_calls):
        """Called by Table ▸ Generate…: keep the (viewport text, file path) list and show it."""
        self._viewport_calls = list(viewport_calls)
        if self._viewport_panel is not None:
            self._viewport_panel.show_viewport_calls(self._viewport_calls)

    def load_additional_viewports(self):
        """Table > Current Reference > Load additional viewports: ask for another folder, search
        its .lua files for viewport calls exactly as Generate does (find_viewport_calls) and add
        the viewports that are not listed yet to the Viewport tab; a viewport already listed is
        not repeated.  The list is saved with the reference table, which is marked unsaved."""
        chosen_folder = filedialog.askdirectory(title="Select a folder to search for additional viewports",
                                                mustexist=True, parent=self, initialdir=default_aircraft_folder())
        if not chosen_folder:
            return
        self.config(cursor="watch")
        self.update_idletasks()
        try:
            lua_file_paths = find_aircraft_files(os.path.abspath(chosen_folder))[0]
            found_calls = find_viewport_calls(sorted(lua_file_paths))
        except Exception as unexpected_error:           # keep the window alive on unexpected input
            messagebox.showerror("Load additional viewports",
                                 f"Something went wrong while searching:\n{unexpected_error}", parent=self)
            return
        finally:
            self.config(cursor="")
        merged_calls, added_count = merge_viewport_calls(self._viewport_calls, found_calls)
        if added_count:
            self.update_viewport_list(merged_calls)
            if self._command_table_panel is not None:
                self._command_table_panel.mark_unsaved()
        self._select_tab_by_label(VIEWPORT_TAB_LABEL)
        found_count = len({viewport_text for viewport_text, _file_path in found_calls})
        messagebox.showinfo(
            "Load additional viewports",
            f"{found_count} viewport{'' if found_count == 1 else 's'} found in:\n{chosen_folder}\n\n"
            f"{added_count} new viewport{'' if added_count == 1 else 's'} added, "
            f"{found_count - added_count} already listed.", parent=self)

    def _run_table_action(self, action_name, panel_role=CURRENT_REFERENCE_ROLE):
        """Table menu: bring the Reference tab (or, for panel_role OLD_REFERENCE_ROLE, the
        Old References tab) to the front and run one of its actions
        (generate_table / load_table / save_table / save_table_as)."""
        if panel_role == OLD_REFERENCE_ROLE:
            panel, tab_label = self._old_reference_panel, OLD_REFERENCE_TAB_LABEL
        else:
            panel, tab_label = self._command_table_panel, COMMAND_TABLE_TAB_LABEL
        if panel is None:
            return
        self._select_tab_by_label(tab_label)            # Tables ▸ Reference / Old References
        getattr(panel, action_name)()

    def refresh_reference_highlight(self):
        """The logger saw new values: recolour the orange rows of Reference."""
        panel = getattr(self, "_command_table_panel", None)
        if panel is not None and panel.winfo_exists():
            panel.update_logger_highlight()

    def current_reference_info(self):
        """(whether Tables > Reference holds rows, the aircraft its table is for or None)."""
        panel = self._command_table_panel
        if panel is None or not panel.winfo_exists():
            return False, None
        return bool(panel.table_view.get_children()), getattr(panel, "table_aircraft", None)

    def reference_load_allowed(self, table_aircraft):
        """Asked by Tables > Reference before it loads a table (see
        ArgumentLoggerPanel.reference_load_allowed)."""
        return self._argument_logger.reference_load_allowed(table_aircraft)

    def reference_table_loaded(self, panel):
        """The user loaded or generated a table in Tables > Reference: the Argument Logger runs
        its name search once.  A table the logger generated itself is not searched again."""
        if self._logger_generating_reference:
            return
        self._argument_logger.on_reference_loaded(getattr(panel, "table_aircraft", None))

    def schedule_reference_comparison(self):
        """Ask for refresh_reference_comparison to run once the window is idle.  Many changes
        in a row (a Generate, an Update, a profile refresh) then cost one comparison."""
        if not self._reference_comparison_pending:
            self._reference_comparison_pending = True
            self.after_idle(self.refresh_reference_comparison)

    def refresh_reference_comparison(self):
        """Compare Reference with Old References (compare_reference_tables, O(rows)) when both
        hold rows: fill the Mismatched tab and colour the mismatched rows of both tables
        blue.  When either table is empty there are no mismatches."""
        self._reference_comparison_pending = False
        self._send_reference_to_logger()
        current_panel, old_panel = self._command_table_panel, self._old_reference_panel
        if current_panel is None or old_panel is None or not current_panel.winfo_exists() \
                or not old_panel.winfo_exists():
            return
        new_rows_with_ids, old_rows_with_ids = current_panel.rows_with_ids(), old_panel.rows_with_ids()
        if new_rows_with_ids and old_rows_with_ids:
            mismatch_records, mismatched_new_ids, mismatched_old_ids = compare_reference_tables(
                new_rows_with_ids, old_rows_with_ids)
        else:
            mismatch_records, mismatched_new_ids, mismatched_old_ids = [], set(), set()
        current_panel.mismatched_row_ids = mismatched_new_ids
        old_panel.mismatched_row_ids = mismatched_old_ids
        current_panel.apply_row_colors()
        old_panel.apply_row_colors()
        if self._mismatched_panel is not None and self._mismatched_panel.winfo_exists():
            self._mismatched_panel.show_mismatches(mismatch_records)

    def update_old_reference_values(self, mismatch_records):
        """Mismatched ▸ Update: copy the new values of the given mismatch records into
          * the Old References rows:  only-arg rows get the new Arg #; other rows get the new
            Arg #, Device, Device # and Command #;
          * the profile's devices that hold the OLD ids of those rows (found with the same
            matching as the Added column): their Export ID(Arg) and, for rows that are not
            only-arg, their device name, device ids and action ids.
        Every change is planned from the original values first and then applied in one go,
        so swapped numbers cannot chain.  One Undo step covers the device changes."""
        self.refresh_reference_comparison()             # make sure the records are current
        old_panel = self._old_reference_panel
        functions_by_key = build_functions_by_match_key(self._data.get("functions", []))
        planned_changes = {}                            # id(function) -> [function, exports, devices, actions, name]
        old_rows_changed = 0
        for mismatch_record in mismatch_records:
            old_rows_changed += self._update_old_reference_row(old_panel, mismatch_record)
            self._plan_device_changes(planned_changes, functions_by_key, mismatch_record)
        devices_changed = self._apply_planned_device_changes(planned_changes)
        if old_rows_changed:
            old_panel.mark_unsaved()
        if devices_changed:
            self._sort_functions()
            self._refresh_all()                         # also re-checks Added and the comparison
        else:
            self.schedule_reference_comparison()
        messagebox.showinfo("Update", f"Updated {old_rows_changed} Old References row(s) and "
                                         f"{devices_changed} device(s).", parent=self)

    @staticmethod
    def _update_old_reference_row(old_panel, mismatch_record):
        """Write a record's new values into its Old References row; 1 when anything changed."""
        old_row_id = mismatch_record["old_row_id"]
        row_changed = old_panel.set_cell_text(old_row_id, "Arg #", mismatch_record["New Arg #"])
        if not mismatch_record["only_arg"]:
            for column in ("Device", "Device #", "Command #"):
                row_changed = old_panel.set_cell_text(old_row_id, column, mismatch_record["New " + column]) or row_changed
        return row_changed

    @staticmethod
    def _plan_device_changes(planned_changes, functions_by_key, mismatch_record):
        """Add to planned_changes what each device holding the record's OLD ids must change to."""
        old_arg = normalize_id_text(mismatch_record["Old Arg #"])
        old_device_number = normalize_id_text(mismatch_record["Old Device #"])
        old_command_number = normalize_id_text(mismatch_record["Old Command #"])
        if mismatch_record["only_arg"]:
            old_key = table_row_match_key(old_arg, "", "")
        else:
            old_key = table_row_match_key(old_arg, old_device_number, old_command_number)
        for function in (functions_by_key.get(old_key, []) if old_key else []):
            plan = planned_changes.setdefault(id(function), [function, {}, {}, {}, None])
            ReferenceDataTab._add_record_to_plan(plan, mismatch_record)

    @staticmethod
    def _add_record_to_plan(plan, mismatch_record):
        """Put a record's old -> new arg, device and command numbers (and new device name) into
        one device's plan [function, arg changes, device changes, command changes, new name]."""
        record_number_change(plan[1], mismatch_record["Old Arg #"], mismatch_record["New Arg #"])
        if mismatch_record["only_arg"]:
            return
        record_number_change(plan[2], mismatch_record["Old Device #"], mismatch_record["New Device #"])
        record_number_change(plan[3], mismatch_record["Old Command #"], mismatch_record["New Command #"])
        new_device_name = mismatch_record["New Device"].strip()
        if new_device_name and new_device_name != mismatch_record["Old Device"].strip():
            plan[4] = new_device_name

    def _apply_planned_device_changes(self, planned_changes):
        """Apply the planned changes (one Undo step); returns how many devices changed."""
        if not planned_changes:
            return 0
        self._push_undo_state()
        devices_changed = 0
        for function, export_changes, device_changes, action_changes, new_device_name in planned_changes.values():
            function_changed = replace_function_ids(function, export_changes, device_changes, action_changes)
            if new_device_name and function.get("device") != new_device_name:
                function["device"] = new_device_name
                function_changed = True
            devices_changed += function_changed
        return devices_changed
