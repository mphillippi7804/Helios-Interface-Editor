"""Text Editor tab of the Helios Interface Editor."""

import copy
import difflib
import json
import os
import re
import tkinter as tk
import tkinter.font as tkfont
from collections import Counter
from pathlib import Path
from tkinter import ttk, filedialog, messagebox

from Common import (
    ACCENT, BORDER, DANGER_BG, DARK_BG, MID_BG, PANEL_BG, ROW_SELECTED, SUCCESS, TEXT_EDITOR_TAB_LABEL,
    TEXT_PRI, TEXT_SEC, WARN, cast_strings_to_numbers, device_action_sort_key, function_signature,
    normalize_action_id_keys, register_theme_consumer,
)

register_theme_consumer(globals())


APP_TITLE = "Helios Text Editor Prototype"
TEXT_FONT = ("Consolas", 10)
UI_FONT = ("Segoe UI", 9)
LINE_NUMBER_FONT = ("Consolas", 9)
TAB_WIDTH = 4

TEXT_EDITOR_THEMES = {
    "Default Palette": {
        "window": "#f0f0f0",
        "panel": "#f0f0f0",
        "tab": "#e5e5e5",
        "text_bg": "#ffffff",
        "text_fg": "#202020",
        "gutter_bg": "#e9e9e9",
        "gutter_fg": "#707070",
        "selection": "#b7d7f5",
        "bookmark": "#0078d7",
        "find": "#ffe082",
        "added": "#cdeed6",
        "removed": "#fde7e9",
        "changed": "#fff1a8",
        "border": "#adadad",
        "accent": "#0078d7",
    },
    "Dark Mode - Default": {
        "window": "#1a1f2e",
        "panel": "#1e2436",
        "tab": "#252b3b",
        "text_bg": "#252b3b",
        "text_fg": "#e8eaf0",
        "gutter_bg": "#202638",
        "gutter_fg": "#8b92a8",
        "selection": "#3a5a8c",
        "bookmark": "#4a9eff",
        "find": "#806820",
        "added": "#1f4a2e",
        "removed": "#4a1a2a",
        "changed": "#5a4a12",
        "border": "#363d52",
        "accent": "#4a9eff",
    },
    "Dark Mode - Grayscale": {
        "window": "#202020",
        "panel": "#242424",
        "tab": "#2b2b2b",
        "text_bg": "#2b2b2b",
        "text_fg": "#e8e8e8",
        "gutter_bg": "#252525",
        "gutter_fg": "#a0a0a0",
        "selection": "#505050",
        "bookmark": "#4a9eff",
        "find": "#806820",
        "added": "#1f4a2e",
        "removed": "#4a1a2a",
        "changed": "#5a4a12",
        "border": "#454545",
        "accent": "#c4c4c4",
    },
}

FILE_TYPES = [
    ("Text and source files", "*.txt *.py *.json *.lua *.xml *.ini *.cfg *.csv *.md *.log"),
    ("All files", "*.*"),
]


def read_text_file(path):
    """Read a text file while retaining its encoding and predominant newline style."""
    data = Path(path).read_bytes()
    if data.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        encoding = "utf-32"
    elif data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    elif data.startswith(b"\xef\xbb\xbf"):
        encoding = "utf-8-sig"
    else:
        try:
            data.decode("utf-8")
            encoding = "utf-8"
        except UnicodeDecodeError:
            try:
                data.decode("cp1252")
                encoding = "cp1252"
            except UnicodeDecodeError:
                encoding = "latin-1"

    text = data.decode(encoding)
    if "\x00" in text and not encoding.startswith(("utf-16", "utf-32")):
        raise UnicodeError("This file appears to contain binary data, not editable text.")
    newline_counts = Counter(re.findall(r"\r\n|\r|\n", text))
    newline = newline_counts.most_common(1)[0][0] if newline_counts else os.linesep
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return normalized, encoding, newline


class LineNumberedText(ttk.Frame):
    """A Tk Text widget with a synchronized line-number gutter and scrollbars."""

    def __init__(self, parent, theme, readonly=False, app=None):
        super().__init__(parent)
        self.theme = theme
        self.readonly = readonly
        self.app = app
        self.frame_style = "TFrame" if getattr(app, "embedded", False) else "Editor.TFrame"
        self._redraw_after_id = None
        self.bind("<Destroy>", self._cancel_scheduled_redraw, add="+")
        self.bookmark_marks = set()
        self._next_bookmark_mark = 1
        self.text_font = tkfont.Font(self, font=TEXT_FONT)
        self.number_font = tkfont.Font(self, font=LINE_NUMBER_FONT)
        self.gutter = tk.Canvas(self, width=48, highlightthickness=0, bd=0)
        self.text = tk.Text(
            self,
            wrap="none",
            undo=True,
            maxundo=-1,
            autoseparators=True,
            font=self.text_font,
            tabs=(self.text_font.measure(" " * TAB_WIDTH),),
            padx=6,
            pady=4,
            borderwidth=0,
            highlightthickness=0,
        )
        self.vertical_scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        self.horizontal_scrollbar = ttk.Scrollbar(self, orient="horizontal", command=self.text.xview)
        self.text.configure(yscrollcommand=self._on_vertical_scroll,
                            xscrollcommand=self.horizontal_scrollbar.set)
        self.gutter.grid(row=0, column=0, sticky="ns")
        self.text.grid(row=0, column=1, sticky="nsew")
        self.vertical_scrollbar.grid(row=0, column=2, sticky="ns")
        self.horizontal_scrollbar.grid(row=1, column=1, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)
        self.text.bind("<Configure>", self._schedule_redraw, add="+")
        self.text.bind("<KeyRelease>", self._schedule_redraw, add="+")
        self.text.bind("<<Modified>>", self._on_modified)
        self.text.edit_modified(False)
        self.context_menu = tk.Menu(self.text, tearoff=False)
        if app is not None and not readonly:
            self.context_menu.add_command(
                label="Cut", command=self._cut, accelerator="Ctrl+X")
            self.context_menu.add_command(
                label="Copy", command=self._copy, accelerator="Ctrl+C")
            self.context_menu.add_command(
                label="Paste", command=self._paste, accelerator="Ctrl+V")
            self.context_menu.add_separator()
            self.context_menu.add_command(
                label="Undo", command=self._undo, accelerator="Ctrl+Z")
            self.context_menu.add_command(
                label="Redo", command=self._redo, accelerator="Ctrl+Y")
            self.context_menu.add_separator()
            self.context_menu.add_command(
                label="Select All", command=app._select_all, accelerator="Ctrl+A")
            self.context_menu.add_command(
                label="Find…", command=app.show_find, accelerator="Ctrl+F")
            self.context_menu.add_command(
                label="Find Next", command=app._find_next, accelerator="F3")
        else:
            self.context_menu.add_command(label="Copy", command=self._copy)
            self.context_menu.add_command(
                label="Paste", command=self._paste, state="disabled" if readonly else "normal")
            self.context_menu.add_separator()
            self.context_menu.add_command(
                label="Undo", command=self._undo, state="disabled" if readonly else "normal")
            self.context_menu.add_command(
                label="Redo", command=self._redo, state="disabled" if readonly else "normal")
        self.text.bind("<Button-3>", self._show_context_menu, add="+")
        if app is not None and not readonly:
            for sequence, action in (
                    ("<Control-a>", app._select_all),
                    ("<Control-Tab>", app._next_tab),
                    ("<Control-Shift-Tab>", app._previous_tab)):
                self.text.bind(
                    sequence,
                    lambda _event, callback=action: app._run_shortcut(callback),
                    add="+",
                )
        if not readonly:
            self.gutter.bind("<Button-1>", self._toggle_bookmark)
        self.apply_theme(theme)
        if readonly:
            self.text.configure(undo=False)

    def _undo(self):
        try:
            self.text.edit_undo()
        except tk.TclError:
            pass

    def _redo(self):
        try:
            self.text.edit_redo()
        except tk.TclError:
            pass

    def _cut(self):
        self.text.focus_set()
        self.text.event_generate("<<Cut>>")

    def _copy(self):
        self.text.focus_set()
        self.text.event_generate("<<Copy>>")

    def _paste(self):
        self.text.focus_set()
        self.text.event_generate("<<Paste>>")

    def _show_context_menu(self, event):
        self.text.focus_set()
        try:
            self.context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.context_menu.grab_release()
        return "break"

    def _on_vertical_scroll(self, first, last):
        self.vertical_scrollbar.set(first, last)
        self._redraw_line_numbers()

    def _schedule_redraw(self, _event=None):
        if self._redraw_after_id is None and self.winfo_exists():
            self._redraw_after_id = self.after_idle(self._run_scheduled_redraw)

    def _run_scheduled_redraw(self):
        self._redraw_after_id = None
        self._redraw_line_numbers()

    def _cancel_scheduled_redraw(self, event):
        if event.widget is self and self._redraw_after_id is not None:
            try:
                self.after_cancel(self._redraw_after_id)
            except tk.TclError:
                pass
            self._redraw_after_id = None

    def _bookmark_center_x(self, line, gutter_width):
        number_right = 6 + self.number_font.measure(str(line))
        return (number_right + gutter_width) / 2

    def _toggle_bookmark(self, event):
        try:
            line = int(self.text.index(f"@0,{event.y}").split(".")[0])
        except tk.TclError:
            return "break"
        if self.text.dlineinfo(f"{line}.0") is None:
            return "break"
        gutter_width = self.gutter.winfo_width()
        marker_x = self._bookmark_center_x(line, gutter_width)
        if abs(event.x - marker_x) > 8:
            if event.x <= 9 + self.number_font.measure(str(line)):
                self.text.tag_remove("sel", "1.0", "end")
                self.text.tag_add("sel", f"{line}.0", f"{line + 1}.0")
                self.text.mark_set("insert", f"{line}.0")
                self.text.see(f"{line}.0")
                self.text.focus_set()
            return "break"
        existing_mark = next(
            (mark for mark in self.bookmark_marks
             if int(self.text.index(mark).split(".")[0]) == line),
            None,
        )
        if existing_mark is not None:
            self.text.mark_unset(existing_mark)
            self.bookmark_marks.remove(existing_mark)
        else:
            mark = f"bookmark_{self._next_bookmark_mark}"
            self._next_bookmark_mark += 1
            self.text.mark_set(mark, f"{line}.0")
            self.text.mark_gravity(mark, "right")
            self.bookmark_marks.add(mark)
        self._schedule_redraw()
        return "break"

    def _redraw_line_numbers(self):
        if not self.winfo_exists():
            return
        self.gutter.delete("all")
        line_count = int(self.text.index("end-1c").split(".")[0])
        digits = len(str(max(1, line_count)))
        gutter_width = max(48, self.number_font.measure("9" * digits) + 30)
        self.gutter.configure(width=gutter_width, bg=self.theme["gutter_bg"])
        bookmark_lines = {
            int(self.text.index(mark).split(".")[0]) for mark in self.bookmark_marks
        }
        try:
            line = int(self.text.index("@0,0").split(".")[0])
        except tk.TclError:
            return
        while True:
            line_info = self.text.dlineinfo(f"{line}.0")
            if line_info is None or line_info[1] >= self.text.winfo_height():
                break
            if line in bookmark_lines:
                center_y = line_info[1] + line_info[3] / 2
                marker_x = self._bookmark_center_x(line, gutter_width)
                self.gutter.create_oval(
                    marker_x - 5,
                    center_y - 5,
                    marker_x + 5,
                    center_y + 5,
                    fill=self.theme["bookmark"],
                    outline=self.theme["bookmark"],
                    tags=("bookmark",),
                )
            self.gutter.create_text(
                6,
                line_info[1],
                anchor="nw",
                text=str(line),
                fill=self.theme["gutter_fg"],
                font=self.number_font,
                tags=("line_number",),
            )
            line += 1

    def _on_modified(self, _event=None):
        if self.text.edit_modified():
            self.text.edit_modified(False)
            if not self.readonly:
                self.event_generate("<<DocumentChanged>>", when="tail")
            self._schedule_redraw()

    def apply_theme(self, theme):
        self.theme = theme
        self.configure(style=self.frame_style)
        self.context_menu.configure(
            bg=theme["tab"],
            fg=theme["text_fg"],
            activebackground=theme["accent"],
            activeforeground=theme["text_fg"],
        )
        self.gutter.configure(bg=theme["gutter_bg"])
        self.text.configure(
            bg=theme["text_bg"],
            fg=theme["text_fg"],
            insertbackground=theme["text_fg"],
            selectbackground=theme["selection"],
            selectforeground=theme["text_fg"],
        )
        self.text.tag_configure("find_match", background=theme["find"])
        self.text.tag_configure("compare_added", background=theme["added"])
        self.text.tag_configure("compare_removed", background=theme["removed"])
        self.text.tag_configure("compare_changed", background=theme["changed"])
        self._schedule_redraw()


class TextEditorPrototype:
    def __init__(self, root, parent=None, embedded=False, theme=None,
                 create_initial_document=True):
        self.root = root.winfo_toplevel()
        self.parent = parent if parent is not None else root
        self.embedded = embedded
        if not embedded:
            self.root.title(APP_TITLE)
            self.root.geometry("1100x760")
        self.documents = []
        self.theme_name = "Default Palette"
        self.theme = theme or TEXT_EDITOR_THEMES[self.theme_name]
        self.find_window = None
        self.find_context_menu = None
        self.find_context_entry = None
        self.find_entry = None
        self.replace_find_entry = None
        self.replace_with_entry = None
        self.find_tabs = None
        self.find_tab = None
        self.replace_tab = None
        self.find_var = None
        self.replace_with_var = None
        self.match_case = None
        if not embedded:
            self._setup_styles()
            self._build_menu()
        self.notebook = ttk.Notebook(self.parent)
        self.notebook.pack(
            fill="both", expand=True,
            padx=0 if embedded else 6,
            pady=(0, 0) if embedded else (0, 4),
        )
        self.status = ttk.Label(self.parent, anchor="w", padding=(8, 3))
        self.status.pack(fill="x")
        self.notebook.bind("<<NotebookTabChanged>>", self._update_title)
        self.notebook.bind("<Button-1>", self._on_tab_click, add="+")
        self.notebook.bind(
            "<Control-Tab>", lambda _event: self._run_shortcut(self._next_tab), add="+")
        self.notebook.bind(
            "<Control-Shift-Tab>",
            lambda _event: self._run_shortcut(self._previous_tab),
            add="+",
        )
        if not embedded:
            self.root.protocol("WM_DELETE_WINDOW", self._on_exit)
            self._bind_shortcuts()
        if create_initial_document:
            self.new_document(replace_on_open=True)

    def _setup_styles(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background=self.theme["panel"])
        style.configure("TLabel", background=self.theme["panel"], foreground=self.theme["text_fg"],
                        font=UI_FONT)
        style.configure("TNotebook", background=self.theme["window"], borderwidth=0)
        style.configure("TNotebook.Tab", background=self.theme["tab"], foreground=self.theme["text_fg"],
                        font=UI_FONT, padding=(10, 6))
        style.map("TNotebook.Tab",
                  background=[("selected", self.theme["panel"])],
                  foreground=[("selected", self.theme["accent"])])
        style.configure("Find.TNotebook", background=self.theme["window"], borderwidth=0)
        style.configure(
            "Find.TNotebook.Tab",
            background=self.theme["tab"],
            foreground=self.theme["text_fg"],
            font=UI_FONT,
            padding=(10, 6),
            borderwidth=1,
            bordercolor=self.theme["border"],
            lightcolor=self.theme["tab"],
            darkcolor=self.theme["tab"],
        )
        style.map(
            "Find.TNotebook.Tab",
            background=[("selected", self.theme["selection"])],
            foreground=[("selected", self.theme["text_fg"])],
            font=[("selected", (UI_FONT[0], UI_FONT[1], "bold"))],
            borderwidth=[("selected", 2)],
        )
        style.configure("Vertical.TScrollbar", background=self.theme["tab"],
                        troughcolor=self.theme["window"], bordercolor=self.theme["border"])
        style.configure("Horizontal.TScrollbar", background=self.theme["tab"],
                        troughcolor=self.theme["window"], bordercolor=self.theme["border"])
        style.configure("Editor.TFrame", background=self.theme["panel"])
        self.root.configure(bg=self.theme["window"])

    def _build_menu(self, menu_bar=None, menu_options=None, action_handler=None):
        standalone = menu_bar is None
        if menu_options is None:
            menu_options = {
                "tearoff": False,
                "bg": self.theme["tab"],
                "fg": self.theme["text_fg"],
                "activebackground": self.theme["accent"],
                "activeforeground": self.theme["text_fg"],
                "font": UI_FONT,
            }
        if standalone:
            menu_bar = tk.Menu(self.root, **menu_options)

        def invoke(method, *args):
            if action_handler is not None:
                return action_handler(method, *args)
            return getattr(self, method)(*args)

        text_editor_menu = tk.Menu(menu_bar, **menu_options)
        text_editor_menu.add_command(
            label="New", command=lambda: invoke("new_document"), accelerator="Ctrl+N")
        text_editor_menu.add_command(
            label="Open…", command=lambda: invoke("open_files"), accelerator="Ctrl+O")
        text_editor_menu.add_separator()
        text_editor_menu.add_command(
            label="Save", command=lambda: invoke("save_current"), accelerator="Ctrl+S")
        text_editor_menu.add_command(
            label="Save As…", command=lambda: invoke("save_current_as"),
            accelerator="Ctrl+Shift+S")
        text_editor_menu.add_separator()
        text_editor_menu.add_command(
            label="Close Tab", command=lambda: invoke("close_current"), accelerator="Ctrl+W")
        if not self.embedded:
            text_editor_menu.add_command(label="Exit", command=self._on_exit)

        edit_menu = tk.Menu(text_editor_menu, **menu_options)
        edit_menu.add_command(
            label="Undo", command=lambda: invoke("_undo_current"), accelerator="Ctrl+Z")
        edit_menu.add_command(
            label="Redo", command=lambda: invoke("_redo_current"), accelerator="Ctrl+Y")
        edit_menu.add_separator()
        edit_menu.add_command(
            label="Cut", command=lambda: invoke("_text_event", "<<Cut>>"))
        edit_menu.add_command(
            label="Copy", command=lambda: invoke("_text_event", "<<Copy>>"))
        edit_menu.add_command(
            label="Paste", command=lambda: invoke("_text_event", "<<Paste>>"))
        edit_menu.add_command(
            label="Select All", command=lambda: invoke("_select_all"), accelerator="Ctrl+A")
        edit_menu.add_separator()
        edit_menu.add_command(
            label="Find…", command=lambda: invoke("show_find"), accelerator="Ctrl+F")
        edit_menu.add_command(
            label="Find Next", command=lambda: invoke("_find_next"), accelerator="F3")
        text_editor_menu.add_separator()
        text_editor_menu.add_cascade(label="Edit", menu=edit_menu)

        tools_menu = tk.Menu(text_editor_menu, **menu_options)
        tools_menu.add_command(
            label="Compare Current with File…", command=lambda: invoke("compare_with_file"))
        text_editor_menu.add_cascade(label="Tools", menu=tools_menu)

        menu_bar.add_cascade(label="Text Editor", menu=text_editor_menu)
        if standalone:
            self.root.configure(menu=menu_bar)
        self.menus = (menu_bar, text_editor_menu, edit_menu, tools_menu)
        return text_editor_menu

    def _bind_shortcuts(self):
        bindings = {
            "<Control-n>": self.new_document,
            "<Control-o>": self.open_files,
            "<Control-s>": self.save_current,
            "<Control-Shift-S>": self.save_current_as,
            "<Control-w>": self.close_current,
            "<Control-f>": self.show_find,
            "<F3>": self._find_next,
            "<Control-z>": self._undo_current,
            "<Control-y>": self._redo_current,
            "<Control-a>": self._select_all,
            "<Control-Tab>": self._next_tab,
            "<Control-Shift-Tab>": self._previous_tab,
        }
        for sequence, callback in bindings.items():
            self.root.bind_all(sequence, lambda _event, action=callback: self._run_shortcut(action))

    def _run_shortcut(self, action):
        action()
        return "break"

    def new_document(self, _event=None, replace_on_open=False):
        editor = LineNumberedText(self.notebook, self.theme, app=self)
        document = {
            "frame": editor,
            "editor": editor,
            "path": None,
            "encoding": "utf-8",
            "newline": os.linesep,
            "saved_content": "",
            "dirty": False,
            "replace_on_open": replace_on_open,
        }
        editor.pack(fill="both", expand=True)
        editor.bind("<<DocumentChanged>>",
                    lambda _event, current=document: self._document_changed(current))
        self.documents.append(document)
        self.notebook.add(editor, text="Untitled")
        self.notebook.select(editor)
        editor.text.focus_set()
        editor.text.bind("<KeyRelease>", self._update_title, add="+")
        self._refresh_tab_labels()
        self._update_title()
        return document

    def _current_document(self):
        selected = self.notebook.select()
        return next((document for document in self.documents
                     if str(document["frame"]) == selected), None)

    def _document_changed(self, document):
        content = document["editor"].text.get("1.0", "end-1c")
        document["dirty"] = content != document["saved_content"]
        self._refresh_tab_labels()
        self._update_title()

    def _refresh_tab_labels(self):
        untitled = [document for document in self.documents if document["path"] is None]
        for document in self.documents:
            if document["path"] is not None:
                label = Path(document["path"]).name
            elif len(untitled) == 1:
                label = "Untitled"
            else:
                label = f"Untitled {untitled.index(document) + 1}"
            if document["dirty"]:
                label += " *"
            label += "  ×"
            self.notebook.tab(document["frame"], text=label)

    def _on_tab_click(self, event):
        try:
            tab_index = self.notebook.index(f"@{event.x},{event.y}")
        except tk.TclError:
            return
        right = event.x
        while right + 1 < self.notebook.winfo_width():
            try:
                adjacent_tab = self.notebook.index(f"@{right + 1},{event.y}")
            except tk.TclError:
                break
            if adjacent_tab != tab_index:
                break
            right += 1
        if event.x < right - 22:
            return
        tab_path = self.notebook.tabs()[tab_index]
        document = next(
            (item for item in self.documents if str(item["frame"]) == tab_path),
            None,
        )
        self._close_document(document)
        return "break"

    def _update_title(self, _event=None):
        document = self._current_document()
        if document is None:
            if not self.embedded:
                self.root.title(APP_TITLE)
            self.status.configure(text="No document")
            return
        label = Path(document["path"]).name if document["path"] else "Untitled"
        if not self.embedded:
            self.root.title(f"{APP_TITLE} — {label}{' *' if document['dirty'] else ''}")
        line, column = document["editor"].text.index("insert").split(".")
        self.status.configure(
            text=f"{document['encoding']}    {document['newline'].replace(chr(13), 'CR').replace(chr(10), 'LF')}    "
                 f"Line {line}, Column {int(column) + 1}")

    def open_files(self, _event=None):
        paths = filedialog.askopenfilenames(
            title="Open Text Files", filetypes=FILE_TYPES, parent=self.root)
        for path in paths:
            self.open_path(path)

    def open_path(self, path):
        path = str(Path(path).resolve())
        existing = next((document for document in self.documents
                         if document["path"] and os.path.normcase(document["path"]) == os.path.normcase(path)),
                        None)
        if existing:
            self.notebook.select(existing["frame"])
            return
        try:
            content, encoding, newline = read_text_file(path)
        except (OSError, UnicodeError) as error:
            messagebox.showerror("Open Failed", str(error), parent=self.root)
            return
        document = next(
            (
                candidate for candidate in self.documents
                if candidate["replace_on_open"]
                and candidate["path"] is None
                and not candidate["dirty"]
                and candidate["editor"].text.get("1.0", "end-1c") == ""
            ),
            None,
        )
        if document is None:
            document = self.new_document()
        document["path"] = path
        document["encoding"] = encoding
        document["newline"] = newline
        document["saved_content"] = content
        document["replace_on_open"] = False
        text_widget = document["editor"].text
        text_widget.insert("1.0", content)
        text_widget.edit_modified(False)
        document["dirty"] = False
        self.notebook.select(document["frame"])
        self._refresh_tab_labels()
        self._update_title()

    def _save_document(self, document, save_as=False):
        if document is None:
            return False
        path = document["path"]
        if save_as or path is None:
            path = filedialog.asksaveasfilename(
                title="Save Text File",
                defaultextension=".txt",
                filetypes=FILE_TYPES,
                initialfile=Path(path).name if path else "",
                parent=self.root,
            )
            if not path:
                return False
        text = document["editor"].text.get("1.0", "end-1c")
        if document["newline"] != "\n":
            text = text.replace("\n", document["newline"])
        try:
            Path(path).write_bytes(text.encode(document["encoding"]))
        except (OSError, UnicodeError) as error:
            messagebox.showerror("Save Failed", str(error), parent=self.root)
            return False
        document["path"] = str(Path(path).resolve())
        document["saved_content"] = text
        document["dirty"] = False
        document["editor"].text.edit_modified(False)
        self._refresh_tab_labels()
        self._update_title()
        return True

    def autosave_saved_documents(self, skip_path_keys=(), path_key=None):
        """Autosave: write every document that already has a file and has unsaved changes, with no
        messages.  Files whose path_key(path) is in skip_path_keys are left to the caller."""
        for document in list(self.documents):
            path = document["path"]
            if path is None or not document["dirty"]:
                continue
            if path_key is not None and path_key(path) in skip_path_keys:
                continue
            text = document["editor"].text.get("1.0", "end-1c")
            if document["newline"] != "\n":
                text = text.replace("\n", document["newline"])
            try:
                Path(path).write_bytes(text.encode(document["encoding"]))
            except (OSError, UnicodeError):
                continue
            document["saved_content"] = text
            document["dirty"] = False
            document["editor"].text.edit_modified(False)
        self._refresh_tab_labels()
        self._update_title()

    def save_current(self, _event=None):
        return self._save_document(self._current_document())

    def save_current_as(self, _event=None):
        return self._save_document(self._current_document(), save_as=True)

    def _confirm_close(self, document):
        if not document["dirty"]:
            return True
        name = Path(document["path"]).name if document["path"] else "Untitled"
        choice = messagebox.askyesnocancel(
            "Unsaved Changes",
            f"Save changes to {name} before closing?",
            parent=self.root,
        )
        if choice is None:
            return False
        return self._save_document(document) if choice else True

    def close_current(self, _event=None):
        return self._close_document(self._current_document())

    def _close_document(self, document):
        if document is None or not self._confirm_close(document):
            return False
        was_selected = self.notebook.select() == str(document["frame"])
        old_index = self.notebook.index(document["frame"])
        self.notebook.forget(document["frame"])
        document["editor"].destroy()
        self.documents.remove(document)
        if not self.documents:
            self.new_document(replace_on_open=True)
        elif was_selected:
            self.notebook.select(min(old_index, len(self.documents) - 1))
        self._refresh_tab_labels()
        self._update_title()
        return True

    def _on_exit(self):
        if not self.confirm_exit():
            return
        self.root.destroy()

    def confirm_exit(self):
        for document in list(self.documents):
            if not self._confirm_close(document):
                return False
        return True

    def export_state(self):
        selected_index = self.notebook.index("current") if self.documents else 0
        documents = []
        for document in self.documents:
            text = document["editor"].text
            documents.append({
                "path": document["path"],
                "encoding": document["encoding"],
                "newline": document["newline"],
                "saved_content": document["saved_content"],
                "dirty": document["dirty"],
                "replace_on_open": document["replace_on_open"],
                "content": text.get("1.0", "end-1c"),
                "insert": text.index("insert"),
                "selection": tuple(map(str, text.tag_ranges("sel"))),
                "bookmarks": sorted(
                    int(text.index(mark).split(".")[0])
                    for mark in document["editor"].bookmark_marks
                ),
            })

        find_visible = (
            self.find_window is not None
            and self.find_window.winfo_exists()
            and self.find_window.state() != "withdrawn"
        )
        find_state = {
            "visible": find_visible,
            "query": self.find_var.get() if self.find_var is not None else "",
            "replacement": (
                self.replace_with_var.get() if self.replace_with_var is not None else ""
            ),
            "match_case": self.match_case.get() if self.match_case is not None else False,
            "replace_tab": (
                self.find_tabs.index("current") == 1
                if self.find_tabs is not None and self.find_tabs.winfo_exists()
                else False
            ),
        }
        if self.find_window is not None and self.find_window.winfo_exists():
            self.find_window.destroy()
        self.find_window = None
        self.find_context_menu = None
        self.find_context_entry = None
        self.find_entry = None
        self.replace_find_entry = None
        self.replace_with_entry = None
        self.find_var = None
        self.replace_with_var = None
        self.match_case = None
        return {
            "documents": documents,
            "selected_index": selected_index,
            "find": find_state,
        }

    def restore_state(self, state):
        for item in state.get("documents", []):
            document = self.new_document(
                replace_on_open=item.get("replace_on_open", False))
            document.update({
                "path": item.get("path"),
                "encoding": item.get("encoding", "utf-8"),
                "newline": item.get("newline", os.linesep),
                "saved_content": item.get("saved_content", ""),
                "dirty": item.get("dirty", False),
                "replace_on_open": item.get("replace_on_open", False),
            })
            editor = document["editor"]
            text = editor.text
            content = item.get("content", "")
            if content:
                text.insert("1.0", content)
            text.edit_modified(False)
            for bookmark_index, line in enumerate(item.get("bookmarks", []), start=1):
                mark = f"bookmark_{bookmark_index}"
                text.mark_set(mark, f"{line}.0")
                text.mark_gravity(mark, "right")
                editor.bookmark_marks.add(mark)
            editor._next_bookmark_mark = len(editor.bookmark_marks) + 1
            try:
                text.mark_set("insert", item.get("insert", "1.0"))
                for start, end in zip(
                        item.get("selection", ())[::2],
                        item.get("selection", ())[1::2]):
                    text.tag_add("sel", start, end)
            except tk.TclError:
                text.mark_set("insert", "1.0")
            editor._schedule_redraw()

        if not self.documents:
            self.new_document(replace_on_open=True)
        self.notebook.select(min(state.get("selected_index", 0), len(self.documents) - 1))
        self._refresh_tab_labels()
        self._update_title()

        find_state = state.get("find", {})
        if find_state.get("visible"):
            self.show_find()
            self.find_var.set(find_state.get("query", ""))
            self.replace_with_var.set(find_state.get("replacement", ""))
            self.match_case.set(find_state.get("match_case", False))
            if find_state.get("replace_tab"):
                self.find_tabs.select(self.replace_tab)

    def _active_text(self):
        document = self._current_document()
        return document["editor"].text if document else None

    def _text_event(self, event_name):
        text = self._active_text()
        if text is not None:
            text.event_generate(event_name)
            text.focus_set()

    def _undo_current(self):
        text = self._active_text()
        if text is not None:
            try:
                text.edit_undo()
            except tk.TclError:
                pass

    def _redo_current(self):
        text = self._active_text()
        if text is not None:
            try:
                text.edit_redo()
            except tk.TclError:
                pass

    def _select_all(self):
        text = self._active_text()
        if text is not None:
            text.tag_add("sel", "1.0", "end-1c")
            text.mark_set("insert", "1.0")
            text.see("insert")
            text.focus_set()

    def _next_tab(self):
        if self.documents:
            index = self.notebook.index("current")
            self.notebook.select((index + 1) % len(self.documents))

    def _previous_tab(self):
        if self.documents:
            index = self.notebook.index("current")
            self.notebook.select((index - 1) % len(self.documents))

    def _position_find_window(self):
        self.root.update_idletasks()
        self.find_window.update_idletasks()
        root_x = self.root.winfo_rootx()
        root_y = self.root.winfo_rooty()
        root_width = self.root.winfo_width()
        root_height = self.root.winfo_height()
        window_width = self.find_window.winfo_reqwidth()
        window_height = self.find_window.winfo_reqheight()
        target_x = root_x + max((root_width - window_width) // 2, 0)
        target_y = root_y + max((root_height - window_height) // 2, 0)
        self.find_window.geometry(f"+{target_x}+{target_y}")
        self.find_window.update_idletasks()
        x = target_x * 2 - self.find_window.winfo_rootx()
        y = target_y * 2 - self.find_window.winfo_rooty()
        self.find_window.geometry(f"+{x}+{y}")

    def show_find(self, _event=None):
        if self.find_window is not None and self.find_window.winfo_exists():
            self.find_window.deiconify()
            self._position_find_window()
            self.find_window.lift()
            current_tab = self.find_tabs.select()
            if current_tab == str(self.replace_tab):
                self.replace_find_entry.focus_set()
            else:
                self.find_entry.focus_set()
            return
        self.find_window = tk.Toplevel(self.root)
        self.find_window.withdraw()
        self.find_window.title("Find and Replace")
        self.find_window.transient(self.root)
        self.find_window.resizable(False, False)
        body = ttk.Frame(self.find_window, padding=10)
        body.grid(row=0, column=0, sticky="nsew")
        self.find_var = tk.StringVar(master=self.find_window, value="")
        self.replace_with_var = tk.StringVar(master=self.find_window, value="")
        self.find_tabs = ttk.Notebook(body, style="Find.TNotebook")
        self.find_tabs.grid(row=0, column=0, sticky="nsew")
        self.find_tab = ttk.Frame(self.find_tabs, padding=8)
        self.replace_tab = ttk.Frame(self.find_tabs, padding=8)
        self.find_tabs.add(self.find_tab, text="Find")
        self.find_tabs.add(self.replace_tab, text="Replace")

        ttk.Label(self.find_tab, text="Find What:").grid(row=0, column=0, sticky="w")
        self.find_entry = ttk.Entry(self.find_tab, textvariable=self.find_var, width=36)
        self.find_entry.grid(row=0, column=1, columnspan=2, sticky="ew", padx=(8, 0))
        self.match_case = tk.BooleanVar(master=self.find_window, value=False)
        ttk.Checkbutton(self.find_tab, text="Match case", variable=self.match_case).grid(
            row=1, column=1, sticky="w", pady=(8, 0))
        ttk.Button(self.find_tab, text="Previous",
                   command=lambda: self._find_next(backwards=True)).grid(
            row=2, column=1, sticky="e", pady=(10, 0), padx=(0, 6))
        ttk.Button(self.find_tab, text="Find Next", command=self._find_next).grid(
            row=2, column=2, sticky="e", pady=(10, 0))

        ttk.Label(self.replace_tab, text="Find What:").grid(row=0, column=0, sticky="w")
        self.replace_find_entry = ttk.Entry(
            self.replace_tab, textvariable=self.find_var, width=36)
        self.replace_find_entry.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        ttk.Label(self.replace_tab, text="Replace With:").grid(
            row=1, column=0, sticky="w", pady=(8, 0))
        self.replace_with_entry = ttk.Entry(
            self.replace_tab, textvariable=self.replace_with_var, width=36)
        self.replace_with_entry.grid(
            row=1, column=1, sticky="ew", padx=(8, 0), pady=(8, 0))
        replace_buttons = ttk.Frame(self.replace_tab)
        replace_buttons.grid(row=2, column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(replace_buttons, text="Find Next", command=self._find_next).pack(
            side="left", padx=(0, 6))
        ttk.Button(replace_buttons, text="Replace", command=self._replace_current).pack(
            side="left", padx=(0, 6))
        ttk.Button(replace_buttons, text="Replace All", command=self._replace_all).pack(side="left")
        self.find_tab.columnconfigure(1, weight=1)
        self.replace_tab.columnconfigure(1, weight=1)
        self.find_entry.bind("<Return>", lambda _event: self._find_next())
        self.find_entry.bind("<Shift-Return>", lambda _event: self._find_next(backwards=True))
        self.replace_find_entry.bind("<Return>", lambda _event: self._find_next())
        self.replace_with_entry.bind("<Return>", lambda _event: self._replace_current())
        self.find_window.protocol("WM_DELETE_WINDOW", self.find_window.withdraw)
        self.find_context_menu = tk.Menu(
            self.find_window,
            tearoff=False,
            bg=self.theme["tab"],
            fg=self.theme["text_fg"],
            activebackground=self.theme["accent"],
            activeforeground=self.theme["text_fg"],
            font=UI_FONT,
        )
        self.find_context_menu.add_command(
            label="Cut", command=lambda: self._find_entry_event("<<Cut>>"),
            accelerator="Ctrl+X")
        self.find_context_menu.add_command(
            label="Copy", command=lambda: self._find_entry_event("<<Copy>>"),
            accelerator="Ctrl+C")
        self.find_context_menu.add_command(
            label="Paste", command=lambda: self._find_entry_event("<<Paste>>"),
            accelerator="Ctrl+V")
        self.find_context_menu.add_separator()
        self.find_context_menu.add_command(
            label="Undo", state="disabled", accelerator="Ctrl+Z")
        self.find_context_menu.add_command(
            label="Redo", state="disabled", accelerator="Ctrl+Y")
        self.find_context_menu.add_separator()
        self.find_context_menu.add_command(
            label="Select All", command=self._select_find_entry_text,
            accelerator="Ctrl+A")
        self.find_context_menu.add_command(
            label="Find…", command=self._focus_find_tab, accelerator="Ctrl+F")
        self.find_context_menu.add_command(
            label="Find Next", command=self._find_next, accelerator="F3")
        self.find_entry.bind("<Button-3>", self._show_find_context_menu, add="+")
        self.replace_find_entry.bind("<Button-3>", self._show_find_context_menu, add="+")
        self.replace_with_entry.bind("<Button-3>", self._show_find_context_menu, add="+")
        self.find_window.deiconify()
        self._position_find_window()
        self.find_entry.focus_set()

    def _show_find_context_menu(self, event):
        self.find_context_entry = event.widget
        self.find_context_menu.configure(
            bg=self.theme["tab"],
            fg=self.theme["text_fg"],
            activebackground=self.theme["accent"],
            activeforeground=self.theme["text_fg"],
        )
        try:
            self.find_context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.find_context_menu.grab_release()
        return "break"

    def _find_entry_event(self, event_name):
        if self.find_context_entry is not None:
            self.find_context_entry.focus_set()
            self.find_context_entry.event_generate(event_name)

    def _select_find_entry_text(self):
        if self.find_context_entry is not None:
            self.find_context_entry.focus_set()
            self.find_context_entry.selection_range(0, "end")

    def _focus_find_tab(self):
        self.find_tabs.select(self.find_tab)
        self.find_entry.focus_set()

    def _find_next(self, backwards=False):
        text = self._active_text()
        query = self.find_var.get() if self.find_var and self.find_var.get() else ""
        if text is None or not query:
            return False
        text.tag_remove("find_match", "1.0", "end")
        insert = text.index("insert")
        options = {"nocase": not self.match_case.get() if self.match_case else True}
        if backwards:
            match = text.search(query, insert, stopindex="1.0", backwards=True, **options)
            if not match:
                match = text.search(query, "end-1c", stopindex=insert, backwards=True, **options)
        else:
            match = text.search(query, insert, stopindex="end", **options)
            if not match:
                match = text.search(query, "1.0", stopindex=insert, **options)
        if not match:
            self.status.configure(text=f"Not found: {query}")
            return False
        end = f"{match}+{len(query)}c"
        text.tag_add("find_match", match, end)
        text.mark_set("insert", end if not backwards else match)
        text.see(match)
        text.focus_set()
        return True

    def _replace_current(self):
        text = self._active_text()
        query = self.find_var.get() if self.find_var else ""
        if text is None or not query:
            return
        ranges = text.tag_ranges("find_match")
        if len(ranges) != 2:
            if not self._find_next():
                return
            ranges = text.tag_ranges("find_match")
        if len(ranges) != 2:
            return
        start, end = ranges
        matched_text = text.get(start, end)
        matches = (matched_text == query if self.match_case.get()
                   else matched_text.casefold() == query.casefold())
        if not matches:
            if not self._find_next():
                return
            ranges = text.tag_ranges("find_match")
            if len(ranges) != 2:
                return
            start, end = ranges
        replacement = self.replace_with_var.get()
        autoseparators = text.cget("autoseparators")
        text.configure(autoseparators=False)
        try:
            text.edit_separator()
            text.tag_remove("find_match", start, end)
            text.delete(start, end)
            text.insert(start, replacement)
            text.mark_set("insert", f"{start}+{len(replacement)}c")
            text.edit_separator()
        finally:
            text.configure(autoseparators=autoseparators)
        if not self._find_next():
            self.status.configure(text=f"Replaced one occurrence of {query}.")

    def _replace_all(self):
        text = self._active_text()
        query = self.find_var.get() if self.find_var else ""
        if text is None or not query:
            return
        replacement = self.replace_with_var.get()
        options = {"nocase": not self.match_case.get()}
        text.tag_remove("find_match", "1.0", "end")
        autoseparators = text.cget("autoseparators")
        text.configure(autoseparators=False)
        start = "1.0"
        count = 0
        try:
            text.edit_separator()
            while True:
                match = text.search(query, start, stopindex="end", **options)
                if not match:
                    break
                end = f"{match}+{len(query)}c"
                text.delete(match, end)
                text.insert(match, replacement)
                count += 1
                start = f"{match}+{len(replacement)}c"
            text.edit_separator()
        finally:
            text.configure(autoseparators=autoseparators)
        if count:
            text.mark_set("insert", start)
            text.see(start)
            self.status.configure(text=f"Replaced {count} occurrence(s) of {query}.")
        else:
            self.status.configure(text=f"No matches found for {query}.")

    def compare_with_file(self):
        document = self._current_document()
        if document is None:
            return
        path = filedialog.askopenfilename(
            title="Compare with Text File", filetypes=FILE_TYPES, parent=self.root)
        if not path:
            return
        try:
            other_text, _encoding, _newline = read_text_file(path)
        except (OSError, UnicodeError) as error:
            messagebox.showerror("Compare Failed", str(error), parent=self.root)
            return
        current_text = document["editor"].text.get("1.0", "end-1c")
        self._show_comparison(
            Path(document["path"]).name if document["path"] else "Untitled",
            current_text,
            Path(path).name,
            other_text,
        )

    def _show_comparison(self, left_name, left_text, right_name, right_text):
        window = tk.Toplevel(self.root)
        window.title(f"Compare — {left_name} ↔ {right_name}")
        window.geometry("1200x760")
        container = ttk.Frame(window, padding=6)
        container.pack(fill="both", expand=True)
        container.columnconfigure(0, weight=1)
        container.columnconfigure(1, weight=1)
        container.rowconfigure(1, weight=1)
        ttk.Label(container, text=left_name).grid(row=0, column=0, sticky="w", padx=(0, 4), pady=(0, 4))
        ttk.Label(container, text=right_name).grid(row=0, column=1, sticky="w", padx=(4, 0), pady=(0, 4))
        left_editor = LineNumberedText(container, self.theme, readonly=True)
        right_editor = LineNumberedText(container, self.theme, readonly=True)
        left_editor.grid(row=1, column=0, sticky="nsew", padx=(0, 3))
        right_editor.grid(row=1, column=1, sticky="nsew", padx=(3, 0))

        left_lines = left_text.splitlines()
        right_lines = right_text.splitlines()
        left_display = []
        right_display = []
        operations = []
        matcher = difflib.SequenceMatcher(None, left_lines, right_lines, autojunk=False)
        for tag, left_start, left_end, right_start, right_end in matcher.get_opcodes():
            left_chunk = left_lines[left_start:left_end]
            right_chunk = right_lines[right_start:right_end]
            row_count = max(len(left_chunk), len(right_chunk))
            for offset in range(row_count):
                left_display.append((left_chunk[offset] if offset < len(left_chunk) else "", tag))
                right_display.append((right_chunk[offset] if offset < len(right_chunk) else "", tag))
                operations.append(tag)

        for editor, lines, side in (
                (left_editor, left_display, "left"),
                (right_editor, right_display, "right")):
            widget = editor.text
            for row, (line, operation) in enumerate(lines, start=1):
                widget.insert("end", line + "\n")
                if operation == "replace":
                    widget.tag_add("compare_changed", f"{row}.0", f"{row}.end")
                elif operation == "delete" and side == "left":
                    widget.tag_add("compare_removed", f"{row}.0", f"{row}.end")
                elif operation == "insert" and side == "right":
                    widget.tag_add("compare_added", f"{row}.0", f"{row}.end")
            widget.edit_modified(False)
            widget.configure(state="disabled")
        changed = sum(1 for operation in operations if operation != "equal")
        ttk.Label(container, text=f"{changed} changed line pair(s)").grid(
            row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))

    def set_theme(self, name):
        if name not in TEXT_EDITOR_THEMES:
            return
        self.theme_name = name
        self.theme = TEXT_EDITOR_THEMES[name]
        self._setup_styles()
        menu_options = {
            "bg": self.theme["tab"],
            "fg": self.theme["text_fg"],
            "activebackground": self.theme["accent"],
            "activeforeground": self.theme["text_fg"],
        }
        for menu in self.menus:
            menu.configure(**menu_options)
        for document in self.documents:
            document["editor"].apply_theme(self.theme)


LIVE_SYNC_DELAY_MS = 600       # how long after the last change the other editor is brought up to date


SESSION_MARKER_KEYS = ("_saved_session_index", "_created_session_index")


def carry_session_markers(old_functions, new_functions):
    """Copy the session markers (which function was saved / created last, the star) from the
    functions of the old profile onto the equal functions (same signature) of a rebuilt one,
    so the star stays where it was.  Functions that changed keep no marker."""
    old_by_signature = {}
    for function in old_functions:
        old_by_signature.setdefault(function_signature(function), function)
    for function in new_functions:
        old = old_by_signature.get(function_signature(function))
        if old is None:
            continue
        for key in SESSION_MARKER_KEYS:
            if key in old and key not in function:
                function[key] = old[key]


class TextEditorTab:
    """The Text Editor tab: the embedded editor and the live two-way sync with the JSON Controls documents."""

    def _build_text_editor_tab(self):
        """Build the Text Editor tab: the embedded editor with its own document tabs and scoped menu."""
        # ---- Text Editor: embedded editor with its own document tabs and scoped menu.
        self._text_editor_frame = tk.Frame(self._main_notebook, bg=PANEL_BG)
        self._main_notebook.add(self._text_editor_frame, text=TEXT_EDITOR_TAB_LABEL)
        self._text_editor = TextEditorPrototype(
            self,
            parent=self._text_editor_frame,
            embedded=True,
            theme=self._text_editor_theme(),
            create_initial_document=False,
        )
        if self._text_editor_state is None:
            self._text_editor.new_document(replace_on_open=True)
        else:
            self._text_editor.restore_state(self._text_editor_state)
            self._text_editor_state = None
        self._text_editor.notebook.bind("<<NotebookTabChanged>>", self._on_text_document_selected, add="+")
        self._install_live_sync()
        self._text_editor._build_menu(
            self._menu_bar,
            self._text_editor_menu_options,
            self._run_text_editor_action,
        )


    def _select_text_document_of_active_json(self):
        """The JSON Controls document now showing is also the one selected in the Text Editor: the
        Text Editor document with the same full path (so two files of the same name in different
        folders are told apart).  Nothing happens when that file is not open in the Text Editor."""
        text_editor = getattr(self, "_text_editor", None)
        if text_editor is None or getattr(self, "_syncing_selection", False) or not self._current_file:
            return
        path_key = self._sync_path_key(self._current_file)
        target = next((document for document in text_editor.documents
                       if self._sync_path_key(document.get("path")) == path_key), None)
        if target is None:
            return
        self._syncing_selection = True
        try:
            if text_editor.notebook.select() != str(target["frame"]):
                text_editor.notebook.select(target["frame"])
        except tk.TclError:
            pass
        finally:
            self._syncing_selection = False

    def _json_document_index_for(self, text_document):
        """The index of the JSON Controls document that has the Text Editor document's file open, or None."""
        path_key = self._sync_path_key(text_document["path"])
        return next((position for position, document in enumerate(self._documents)
                     if document.get("current_file")
                     and self._sync_path_key(document["current_file"]) == path_key), None)

    def _on_text_document_selected(self, _event=None):
        """A Text Editor document was selected: when the same file (full path) is open in JSON
        Controls, make that JSON document the active one."""
        text_editor = getattr(self, "_text_editor", None)
        if text_editor is None or getattr(self, "_syncing_selection", False) or not self._documents:
            return
        try:
            text_document = text_editor._current_document()
        except tk.TclError:
            return
        if text_document is None or not text_document.get("path"):
            return
        index = self._json_document_index_for(text_document)
        if index is None or index == self._active_document_index:
            return
        self._syncing_selection = True
        try:
            self._capture_active_document()
            self._restore_document(index)
        finally:
            self._syncing_selection = False

    def _text_editor_is_selected(self):
        """True when the Text Editor tab is the selected main tab."""
        if getattr(self, "_main_notebook", None) is None:
            return False
        try:
            return (
                self._main_notebook.tab(self._main_notebook.select(), "text")
                == TEXT_EDITOR_TAB_LABEL
            )
        except tk.TclError:
            return False

    def _route_text_editor_shortcut(self, _event, method, *args, fallback=None):
        """Run a keyboard shortcut on the Text Editor when its tab is selected, else run the fallback."""
        if not self._text_editor_is_selected():
            return fallback() if fallback is not None else None
        if self._text_editor is not None:
            if method == "open_files":
                self._open_text_editor_files()
            else:
                getattr(self._text_editor, method)(*args)
        return "break"

    def _run_text_editor_action(self, method, *args):
        """Select the Text Editor tab and run one of its actions."""
        if self._text_editor is None:
            return
        if self._text_editor_frame is not None:
            self._main_notebook.select(self._text_editor_frame)
        if method == "open_files":
            return self._open_text_editor_files()
        result = getattr(self._text_editor, method)(*args)
        if method in ("save_current", "save_current_as") and result:
            self._record_text_editor_save()
        return result

    def _record_text_editor_save(self):
        """Note that the Text Editor saved a file so the matching JSON document can take the saved content."""
        document = self._text_editor._current_document()
        if document is not None and document.get("path"):
            path_key = self._sync_path_key(document["path"])
            self._pending_saved_editor_syncs[path_key] = {
                "source": "text",
                "path": document["path"],
                "content": document["saved_content"],
            }
            self._sync_saved_editor_changes()

    @staticmethod
    def _sync_path_key(path):
        """A path in a form that compares equal for the same file (None for no path)."""
        return os.path.normcase(os.path.realpath(os.path.abspath(path))) if path else None

    @staticmethod
    def _sync_text_content(text_document):
        """The text shown in a Text Editor document."""
        return text_document["editor"].text.get("1.0", "end-1c")

    @staticmethod
    def _normalise_saved_profile(content):
        """Parse profile text and bring it to the editor's form: numbers cast, actionId keys spelled alike, vehicles present."""
        profile = json.loads(content)
        if not isinstance(profile, dict):
            raise ValueError("The saved JSON must contain an object at the top level.")
        profile = cast_strings_to_numbers(profile)
        profile = normalize_action_id_keys(profile)
        profile.setdefault("vehicles", [])
        profile.setdefault("functions", [])
        if not isinstance(profile["vehicles"], list) or not isinstance(profile["functions"], list):
            raise ValueError("The saved JSON must contain lists for 'vehicles' and 'functions'.")
        if any(not isinstance(function, dict) for function in profile["functions"]):
            raise ValueError("Every item in the saved JSON 'functions' list must be an object.")
        return profile

    def _replace_text_document_with_saved_profile(self, document, content):
        """Show saved profile text in a Text Editor document and mark it unmodified."""
        normalized_content = content.replace("\r\n", "\n").replace("\r", "\n")
        editor = document["editor"]
        text_widget = editor.text
        text_widget.delete("1.0", "end")
        text_widget.insert("1.0", normalized_content)
        text_widget.edit_reset()
        text_widget.edit_modified(False)
        for mark in tuple(editor.bookmark_marks):
            text_widget.mark_unset(mark)
        editor.bookmark_marks.clear()
        document["encoding"] = "utf-8"
        document["newline"] = os.linesep
        document["saved_content"] = normalized_content
        document["dirty"] = False
        document["replace_on_open"] = False
        editor._schedule_redraw()
        self._text_editor._refresh_tab_labels()
        self._text_editor._update_title()

    def _replace_json_document_with_saved_profile(self, index, profile):
        """Make a JSON document hold a saved profile, sorted and marked clean."""
        document = self._documents[index]
        replacement = copy.deepcopy(profile)
        replacement["functions"].sort(key=device_action_sort_key)
        document.update({
            "data": replacement,
            "clean_signature": self._document_signature(replacement),
            "last_added_device": "",
            "last_added_device_id": "",
            "last_added_function": None,
            "last_saved_function": None,
            "next_saved_session_index": 1,
            "next_created_session_index": 1,
            "undo_stack": [],
            "redo_stack": [],
        })
        document.pop("data_signature", None)
        if index == self._active_document_index:
            self._restore_document(index)
            self._mark_clean()
        else:
            self._render_document_tabs()

    def _sync_saved_editor_changes(self):
        """A file was saved in one editor: the other editor's copies of that same file (matched by
        full path) take over what was saved, without asking - the Text Editor documents get the
        saved text and become clean; the JSON Controls documents get the saved profile and become
        clean."""
        if not self._pending_saved_editor_syncs or self._text_editor is None:
            return
        self._live_sync_busy = True
        try:
            for path_key, pending in tuple(self._pending_saved_editor_syncs.items()):
                self._pending_saved_editor_syncs.pop(path_key, None)
                if pending["source"] == "json":
                    self._sync_saved_json_to_text_documents(path_key, pending["content"])
                elif pending["source"] == "text":
                    self._sync_saved_text_to_json_documents(path_key, pending["content"])
        finally:
            self._live_sync_busy = False

    def _sync_saved_json_to_text_documents(self, path_key, saved_content):
        """The Text Editor documents of the saved file take over the saved text."""
        for document in [document for document in self._text_editor.documents
                         if self._sync_path_key(document.get("path")) == path_key]:
            self._replace_text_document_with_saved_profile(document, saved_content)

    def _sync_saved_text_to_json_documents(self, path_key, saved_text):
        """The JSON Controls documents of the saved file take over the saved profile."""
        self._capture_active_document()
        try:
            saved_profile = self._normalise_saved_profile(saved_text)
        except (json.JSONDecodeError, TypeError, ValueError):
            return                                # a saved file that is not a profile: leave the JSON tab alone
        saved_signature = self._document_signature(saved_profile)
        for index, document in enumerate(self._documents):
            if self._sync_path_key(document.get("current_file")) != path_key:
                continue
            if self._document_signature(document["data"]) != saved_signature:
                self._replace_json_document_with_saved_profile(index, saved_profile)
                continue
            document["clean_signature"] = saved_signature     # same data: only the saved baseline moves
            if index == self._active_document_index:
                self._clean_signature = saved_signature
            self._render_document_tabs()

    # ---- live two-way sync between a Text Editor document and its JSON Controls document
    # Both ways the other side follows a moment after a change (LIVE_SYNC_DELAY_MS), matched by the
    # file's full path.  Text that is not (yet) a valid Helios profile while it is being typed
    # changes nothing; whichever side already holds the same data is left alone, so the two
    # directions never echo.
    def _install_live_sync(self):
        """Hook the Text Editor's change notification (called whenever the text editor is built)."""
        text_editor = self._text_editor
        original = text_editor._document_changed

        def document_changed(document):
            """A Text Editor document changed: run the original handler, then schedule the JSON update."""
            original(document)
            self._schedule_text_to_json(document)

        text_editor._document_changed = document_changed

    def _schedule_text_to_json(self, document):
        """Update the JSON document from the Text Editor once typing has paused."""
        if getattr(self, "_live_sync_busy", False) or not document.get("path"):
            return
        pending_job = getattr(self, "_text_to_json_job", None)
        if pending_job is not None:
            self.after_cancel(pending_job)
        self._text_to_json_job = self.after(LIVE_SYNC_DELAY_MS, lambda: self._apply_text_to_json(document))

    def _schedule_json_to_text(self):
        """Update the Text Editor from the JSON document once changes have paused."""
        if getattr(self, "_live_sync_busy", False) or getattr(self, "_text_editor", None) is None:
            return
        pending_job = getattr(self, "_json_to_text_job", None)
        if pending_job is not None:
            self.after_cancel(pending_job)
        self._json_to_text_job = self.after(LIVE_SYNC_DELAY_MS, self._apply_json_to_text)

    def _text_sync_applicable(self, document):
        """True when a Text Editor change of `document` may be applied to the JSON Controls documents."""
        text_editor = self._text_editor
        if getattr(self, "_live_sync_busy", False) or text_editor is None:
            return False
        if document not in text_editor.documents or not document.get("path"):
            return False
        path_key = self._sync_path_key(document["path"])
        return any(self._sync_path_key(item.get("current_file")) == path_key for item in self._documents)

    def _give_profile_to_document(self, index, item, profile):
        """Replace a JSON Controls document's data with the profile typed in the Text Editor."""
        carry_session_markers(item["data"].get("functions", []), profile["functions"])
        item["data"] = copy.deepcopy(profile)
        item.pop("data_signature", None)
        if index == self._active_document_index:
            self._data = copy.deepcopy(profile)
            self._sync_data_to_header()
            self._refresh_all()

    def _apply_text_to_json(self, document):
        """The text of a Text Editor document changed: when it is a valid profile, the JSON Controls
        documents of the same file take its data."""
        self._text_to_json_job = None
        if not self._text_sync_applicable(document):
            return
        path_key = self._sync_path_key(document["path"])
        try:
            profile = self._normalise_saved_profile(self._sync_text_content(document))
        except (json.JSONDecodeError, TypeError, ValueError, AttributeError):
            return                                    # still being typed: nothing to apply yet
        profile["functions"].sort(key=device_action_sort_key)
        signature = self._document_signature(profile)
        self._capture_active_document()
        self._live_sync_busy = True
        try:
            for index, item in enumerate(self._documents):
                if (self._sync_path_key(item.get("current_file")) == path_key
                        and self._document_signature(item["data"]) != signature):
                    self._give_profile_to_document(index, item, profile)
            self._render_document_tabs()
        finally:
            self._live_sync_busy = False

    def _json_to_text_targets(self):
        """The Text Editor documents that show the active JSON Controls document's file ([] when none)."""
        text_editor = self._text_editor
        if (getattr(self, "_live_sync_busy", False) or text_editor is None
                or not self._current_file or not self._documents):
            return []
        path_key = self._sync_path_key(self._current_file)
        return [document for document in text_editor.documents if self._sync_path_key(document.get("path")) == path_key]

    def _apply_json_to_text(self):
        """The active JSON Controls document changed: the Text Editor documents of the same file
        show it (the text is only replaced when its data differs, so typing there is not disturbed)."""
        self._json_to_text_job = None
        targets = self._json_to_text_targets()
        if not targets:
            return
        try:
            content = json.dumps(self._build_save_payload(), indent=2)
            wanted = self._document_signature(self._normalise_saved_profile(content))
        except Exception:
            return
        self._live_sync_busy = True
        try:
            for document in targets:
                if self._shown_signature(document) != wanted:
                    self._replace_document_text(document, content)
        finally:
            self._live_sync_busy = False

    def _shown_signature(self, document):
        """Signature of the JSON a Text Editor document shows now (None when it is not valid JSON)."""
        try:
            return self._document_signature(self._normalise_saved_profile(self._sync_text_content(document)))
        except (json.JSONDecodeError, TypeError, ValueError):
            return None

    def _replace_document_text(self, document, content):
        """Put new text in a Text Editor document, keeping the cursor and scroll position."""
        text_widget = document["editor"].text
        cursor_index, view_top = text_widget.index("insert"), text_widget.yview()[0]
        text_widget.delete("1.0", "end")
        text_widget.insert("1.0", content)
        try:
            text_widget.mark_set("insert", cursor_index)
        except tk.TclError:
            pass
        text_widget.yview_moveto(view_top)
        document["editor"]._schedule_redraw()
        self._refresh_text_document_state(document)

    def _refresh_text_document_state(self, document):
        """Recompute a Text Editor document's unsaved mark and tab label after its text was replaced."""
        text_editor = self._text_editor
        document["dirty"] = self._sync_text_content(document) != document["saved_content"]
        text_editor._refresh_tab_labels()
        text_editor._update_title()

    @staticmethod
    def _text_editor_theme():
        """The colours the Text Editor uses, taken from the current theme."""
        return {
            "window": DARK_BG,
            "panel": PANEL_BG,
            "tab": MID_BG,
            "text_bg": MID_BG,
            "text_fg": TEXT_PRI,
            "gutter_bg": PANEL_BG,
            "gutter_fg": TEXT_SEC,
            "selection": ROW_SELECTED,
            "bookmark": ACCENT,
            "find": WARN,
            "added": SUCCESS,
            "removed": DANGER_BG,
            "changed": WARN,
            "border": BORDER,
            "accent": ACCENT,
        }

    def _open_text_editor_files(self):
        """Ask for text files and open them in the Text Editor."""
        paths = filedialog.askopenfilenames(
            title="Open Text Files",
            filetypes=FILE_TYPES,
            parent=self,
        )
        for path in paths:
            self._text_editor.open_path(path)
            path_key = self._sync_path_key(path)
            opened = any(
                self._sync_path_key(document.get("path")) == path_key
                for document in self._text_editor.documents
            )
            if not opened or not self._is_helios_interface_path(path):
                continue
            if self._ask_yes_no_within_main_window(
                    "Also Open in JSON Devices?",
                    f"{os.path.basename(path)} appears to be a Helios interface file.\n\n"
                    "Would you also like to open it in JSON Devices?"):
                self._open_json_counterpart(path)

    def _open_json_counterpart(self, path):
        """Open the JSON document of a file in the JSON Controls tab (or select it when already open)."""
        path_key = self._sync_path_key(path)
        existing = next(
            (document for document in self._documents
             if self._sync_path_key(document.get("current_file")) == path_key),
            None,
        )
        if existing is not None:
            self._select_document(existing)
            return True
        return self._open_path(path)
