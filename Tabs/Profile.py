"""Profile tab of the Helios Interface Editor."""

import json
import os
import re
import shutil
import tempfile
import tkinter as tk
import zipfile
from collections import namedtuple
from datetime import datetime
from tkinter import ttk, filedialog, messagebox

from Common import (
    ACCENT, ACCENT2, DARK_BG, FONT_HEAD, FONT_TITLE, FONT_UI, JSON_FILE_TYPES, MID_BG, PANEL_BG,
    PROFILE_TAB_LABEL, TAB_LABELS, TEXT_HEAD, TEXT_PRI, TEXT_SEC, center_over, chosen_folder_name,
    default_interface_folder, documents_folder, ensure_folder, import_names, register_theme_consumer,
)
(COMMAND_TABLE_TAB_LABEL, element_help_text, normalize_id_text,) = import_names(
    "Tabs.Reference Data", "COMMAND_TABLE_TAB_LABEL", "element_help_text", "normalize_id_text")

register_theme_consumer(globals())


# Monitor Removal reads a Helios profile from Documents\Helios\Profiles and writes the result,
# under the same file name, to Documents\Helios\Interface Editor\Profile Exports.
PROFILE_FOLDER_UNDER_DOCUMENTS = ("Helios", "Profiles")


# Package picks the profile images from Documents\Helios\Images.
IMAGE_FOLDER_UNDER_DOCUMENTS = ("Helios", "Images")


EXPORT_FOLDER_UNDER_DOCUMENTS = ("Helios", "Interface Editor", "Profile Exports")


def default_profile_folder():
    r"""Where Monitor Removal's file picker starts: Documents\Helios\Profiles when it exists,
    otherwise the Documents folder (the folder is not created: nothing is saved there)."""
    profile_folder = os.path.join(documents_folder(), *PROFILE_FOLDER_UNDER_DOCUMENTS)
    return profile_folder if os.path.isdir(profile_folder) else documents_folder()


def default_image_folder():
    r"""Where Package's image folder picker starts: Documents\Helios\Images when it exists,
    otherwise the Documents folder (the folder is not created: nothing is saved there)."""
    image_folder = os.path.join(documents_folder(), *IMAGE_FOLDER_UNDER_DOCUMENTS)
    return image_folder if os.path.isdir(image_folder) else documents_folder()


def default_export_folder():
    r"""Where Monitor Removal and Package save their results: Documents\Helios\Interface Editor\
    Profile Exports, created when missing (None when it cannot be created)."""
    return ensure_folder(os.path.join(documents_folder(), *EXPORT_FOLDER_UNDER_DOCUMENTS))


# Helios profiles (Monitor Removal).
PROFILE_FILE_TYPES = [("Helios profiles", "*.hpf *.hif"), ("All files", "*.*")]


# Package:  gather a profile's files into one folder, ready to hand out
# Profile > Package builds a folder named after the aircraft, zips it and saves the archive in
# Documents\Helios\Interface Editor\Profile Exports as <aircraft>.helios16 (a zip file under that extension; the
# folder itself is built in a temporary place and not kept).  The folder / archive holds
#     Helios\Images\<the chosen image folder, as it sits under Documents\Helios\Images>
#     Helios\Profiles\<every chosen profile, with its unused monitors removed>
#     Helios\Interfaces\<...>\<the chosen interface JSON and the .lua of the same name>   (optional)
#     Profile16.json           the manifest: aircraft, version, authors, the Helios version
#                              needed and one option (description) per profile
# A chosen folder / file keeps the part of its path below the matching Documents\Helios folder;
# one chosen elsewhere goes directly below the package folder of its kind.
PACKAGE_ROOT_FOLDER_NAME = "Helios"


PACKAGE_IMAGE_FOLDER_NAME = "Images"


PACKAGE_PROFILE_FOLDER_NAME = "Profiles"


PACKAGE_INTERFACE_FOLDER_NAMES = ("Interfaces", "HeliosInterfaces")


PACKAGE_MANIFEST_FILE_NAME = "Profile16.json"


PACKAGE_MANIFEST_PRODUCT = "Helios"


PACKAGE_INTERFACE_SCRIPT_EXTENSION = ".lua"


PACKAGE_ARCHIVE_EXTENSION = ".helios16"


def path_below_folder(chosen_path, base_folder):
    """The folder names from base_folder down to chosen_path, as a tuple; () when they are the
    same folder; None when chosen_path is not inside base_folder."""
    chosen_path, base_folder = os.path.abspath(chosen_path), os.path.abspath(base_folder)
    try:
        relative_path = os.path.relpath(chosen_path, base_folder)
    except ValueError:                                   # e.g. another drive
        return None
    if relative_path == os.curdir:
        return ()
    folder_names = tuple(relative_path.replace("\\", "/").split("/"))
    return None if folder_names[0] == os.pardir else folder_names


def package_image_folder_names(image_folder):
    r"""Where the chosen image folder goes in a package: Helios\Images followed by its path below
    Documents\Helios\Images (the folder's own name when it was chosen elsewhere)."""
    below_images = path_below_folder(image_folder, os.path.join(documents_folder(), *IMAGE_FOLDER_UNDER_DOCUMENTS))
    if below_images is None:
        below_images = (os.path.basename(os.path.abspath(image_folder)),)
    return (PACKAGE_ROOT_FOLDER_NAME, PACKAGE_IMAGE_FOLDER_NAME) + tuple(name for name in below_images if name)


def package_interface_folder_names(interface_path):
    r"""Where the chosen interface file goes in a package: Helios\Interfaces followed by its
    folder's path below Documents\Helios\Interfaces (Helios\Interfaces\HeliosInterfaces when
    it was chosen elsewhere or directly in the Interfaces folder)."""
    interfaces_folder = os.path.join(documents_folder(), PACKAGE_ROOT_FOLDER_NAME, PACKAGE_INTERFACE_FOLDER_NAMES[0])
    below_interfaces = path_below_folder(os.path.dirname(os.path.abspath(interface_path)), interfaces_folder)
    if not below_interfaces:
        below_interfaces = PACKAGE_INTERFACE_FOLDER_NAMES[1:]
    return (PACKAGE_ROOT_FOLDER_NAME, PACKAGE_INTERFACE_FOLDER_NAMES[0]) + tuple(below_interfaces)


def package_extra_file_folder_names(file_path):
    r"""Where an additional file goes in a package: Helios followed by the folders of its path
    below Documents\Helios (Documents\Helios\Scripts\x.lua -> Helios\Scripts); a file chosen
    from outside Documents\Helios goes directly in the package's Helios folder."""
    helios_folder = os.path.join(documents_folder(), PACKAGE_ROOT_FOLDER_NAME)
    below_helios = path_below_folder(os.path.dirname(os.path.abspath(file_path)), helios_folder)
    return (PACKAGE_ROOT_FOLDER_NAME,) + tuple(name for name in (below_helios or ()) if name)


# The script created beside every new interface (DCS.Aircraft.hif.lua with "Aircraft" replaced
# by the module): the same name as the interface file, ending ".lua" instead of ".json".
INTERFACE_SCRIPT_TEMPLATE = (
    "\r\nfunction driver.processHighImportance(mainPanelDevice)\r\n\t\r\nend\r\n\r\n\r\n\r\n"
    "function driver.processLowImportance(mainPanelDevice) --luacheck: no unused args\r\n    \r\nend")


def interface_script_path(interface_path):
    """The script that goes with an interface file: DCS.<module>.hif.json -> DCS.<module>.hif.lua."""
    return os.path.splitext(interface_path)[0] + PACKAGE_INTERFACE_SCRIPT_EXTENSION


def create_interface_script(interface_path):
    """Write the interface's script (INTERFACE_SCRIPT_TEMPLATE) beside the interface file unless
    one is already there.  Returns the script's path when it was created, else None."""
    script_path = interface_script_path(interface_path)
    if os.path.exists(script_path):
        return None
    with open(script_path, "w", encoding="utf-8", newline="") as handle:
        handle.write(INTERFACE_SCRIPT_TEMPLATE)
    return script_path


def interface_files_to_package(interface_path):
    """The chosen interface JSON file and, when it exists beside it, the script of the same
    name with PACKAGE_INTERFACE_SCRIPT_EXTENSION (MyInterface.json -> MyInterface.lua)."""
    script_path = interface_script_path(interface_path)
    return [interface_path] + ([script_path] if os.path.isfile(script_path) else [])


def package_folder_name(aircraft):
    """The package's name (the archive is <name>.helios16): the Aircraft entered, with the
    characters Windows does not allow in names replaced by "_" and trailing dots and spaces
    dropped ("" when blank)."""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", aircraft).strip(" .")


# The installer message of the manifest (Profile16.json).  {Authors}, {Aircraft}, {Version} and
# {Minimum} are replaced by what was entered in the Package dialog and {Release Date} by the
# day of packaging, written as an international (ISO 8601, year-month-day) date.
PACKAGE_MESSAGE_TEMPLATE = (
    "\tAircraft:\t\t{Authors} {Aircraft} Version {Version}\n"
    "\tRequirements:\tHelios {Minimum} or above\n"
    "\tAspect Ratio:\t16:9\n"
    "\tDefault Size:\t1920x1080\n"
    "\tRelease Date:\t{Release Date}")


def package_release_date():
    """Today's date in the international format, year-month-day (2026-11-04)."""
    return datetime.now().strftime("%Y-%m-%d")


def package_message(aircraft, version, authors, minimum_version, release_date):
    """PACKAGE_MESSAGE_TEMPLATE with its {placeholders} filled in."""
    values = {"Authors": ", ".join(authors), "Aircraft": aircraft, "Version": version,
              "Minimum": minimum_version, "Release Date": release_date}
    message = PACKAGE_MESSAGE_TEMPLATE
    for placeholder, value in values.items():
        message = message.replace("{" + placeholder + "}", value)
    return message


PACKAGE_DESCRIPTION_WIDTH = 80          # a description line is cut at the first space after this many characters


def wrap_description(description, width=PACKAGE_DESCRIPTION_WIDTH):
    """The description with a line break at the first white space found after `width`
    characters of a line (the line may therefore run a little past `width`, but a word is never
    split).  A line of `width` characters or fewer is left alone, and line breaks already in
    the text are kept."""
    wrapped_lines = []
    for line in description.split("\n"):
        while len(line) > width:
            break_at = next((position for position in range(width, len(line)) if line[position].isspace()), None)
            if break_at is None:
                break
            wrapped_lines.append(line[:break_at].rstrip())
            line = line[break_at:].lstrip()
        wrapped_lines.append(line)
    return "\n".join(wrapped_lines)


def build_package_manifest(aircraft, version, authors_text, minimum_version, profile_paths, descriptions,
                           release_date=None):
    """The contents of PACKAGE_MANIFEST_FILE_NAME: aircraft, version, the authors (the text
    split on commas), the Helios version needed and one choice - its message built from
    PACKAGE_MESSAGE_TEMPLATE with today's date (or release_date) - with an option per profile:
    its description (the version number when none was typed), and in "Excludes" the package
    paths of the other profiles (the ones not installed when that option is picked; empty when
    there is only one profile)."""
    authors = [author.strip() for author in authors_text.split(",") if author.strip()]
    package_profile_paths = ["/".join((PACKAGE_ROOT_FOLDER_NAME, PACKAGE_PROFILE_FOLDER_NAME, os.path.basename(path)))
                             for path in profile_paths]
    return {
        "Aircraft": aircraft.strip(),
        "Version": version.strip(),
        "Authors": authors,
        "License": None,
        "VersionsRequired": [{"Product": PACKAGE_MANIFEST_PRODUCT, "Minimum": minimum_version.strip()}],
        "Choices": [{
            "Message": package_message(aircraft.strip(), version.strip(), authors, minimum_version.strip(),
                                       release_date or package_release_date()),
            "Options": [{"Description": wrap_description(description.strip() or version.strip()),
                         "Excludes": [other_path for other_position, other_path in enumerate(package_profile_paths)
                                      if other_position != position]}
                        for position, description in enumerate(descriptions)],
        }],
    }


def manifest_entries(container, key):
    """container[key] as a list of its dict entries ([] when missing or of another kind)."""
    entries = container.get(key)
    return [entry for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else []


def manifest_authors_text(authors):
    """The manifest's "Authors" value as comma separated text, or None when it has none."""
    if isinstance(authors, list):
        return ", ".join(str(author) for author in authors)
    return None if authors is None else str(authors)


def manifest_basic_fields(manifest):
    """{"aircraft": ..., "version": ...} text of the fields a manifest holds."""
    return {field_key: str(manifest[manifest_key])
            for field_key, manifest_key in (("aircraft", "Aircraft"), ("version", "Version"))
            if manifest.get(manifest_key) is not None}


def read_package_manifest(manifest_path):
    """Read a manifest file (the PACKAGE_MANIFEST_FILE_NAME layout, see build_package_manifest)
    back into the Package dialog's inputs.  Returns ({"aircraft", "version", "authors" (comma
    separated), "minimum_version"} - only the ones the file holds -, [the options'
    descriptions, in order]).  The minimum version is the PACKAGE_MANIFEST_PRODUCT entry of
    "VersionsRequired" (else its first entry); the descriptions come from the first choice
    (the message is not read: it is rebuilt from the template at every packaging).  Raises OSError / ValueError when the file cannot be read or is not such a file."""
    with open(manifest_path, "r", encoding="utf-8-sig") as manifest_file:
        manifest = json.load(manifest_file)                      # JSONDecodeError is a ValueError
    if not isinstance(manifest, dict):
        raise ValueError("the file does not hold package data")
    field_texts = manifest_basic_fields(manifest)
    authors_text = manifest_authors_text(manifest.get("Authors"))
    if authors_text is not None:
        field_texts["authors"] = authors_text
    minimum_version = manifest_minimum_version(manifest)
    if minimum_version is not None:
        field_texts["minimum_version"] = minimum_version
    descriptions = []
    for choice in manifest_entries(manifest, "Choices")[:1]:
        descriptions = [str(option.get("Description") or "") for option in manifest_entries(choice, "Options")]
    return field_texts, descriptions


def manifest_minimum_version(manifest):
    """The Minimum of the PACKAGE_MANIFEST_PRODUCT entry of "VersionsRequired" (else of its
    first entry) as text, or None."""
    required_versions = manifest_entries(manifest, "VersionsRequired")
    helios_versions = [entry for entry in required_versions if entry.get("Product") == PACKAGE_MANIFEST_PRODUCT]
    for version_entry in (helios_versions or required_versions)[:1]:
        if version_entry.get("Minimum") is not None:
            return str(version_entry["Minimum"])
    return None


# ---- Package: only the images the profile refers to
# While packaging, each chosen profile (the Helios profile file itself) is searched for every
# entry that ends in ".png".  A .png in the chosen image folder that no profile entry refers to
# is left out of the package, and so is a folder that would be left empty.  An entry whose
# image is not in the chosen image folder pauses the packaging (see MissingImagesDialog), which
# shows the Name of its control.  Files that are not .png are always packaged.
IMAGE_REFERENCE_PATTERN = re.compile(r"[^<>\"'|*?\r\n=]+?\.png", re.IGNORECASE)


def read_profile_text(profile_path):
    """The text of a profile file (UTF-8 with or without a byte order mark, UTF-16, else Windows-1252)."""
    with open(profile_path, "rb") as profile_file:
        data = profile_file.read()
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = data.decode(encoding)
        except UnicodeError:
            continue
        if "\x00" not in text:
            return text
    return data.decode("latin-1")


class ImageReferenceCollector:
    """Collects (control name, image path) pairs without repeats, in the order found."""

    def __init__(self):
        self.references = []
        self.seen_keys = set()

    def add(self, control_name, image_path):
        """Record one image path used by a control, once; Helios' own {Helios} images are skipped."""
        image_path = image_path.strip()
        if image_path.lower().startswith("{helios}"):
            return                         # Helios' own images are not packaged or checked
        key = (control_name, image_path.lower())
        if image_path and key not in self.seen_keys:
            self.seen_keys.add(key)
            self.references.append((control_name, image_path))

    def read_xml_element(self, element, control_name):
        """Collect the .png values of an element and (recursively) its children."""
        control_name = self.control_name_of(element, control_name)
        for value in list(element.attrib.values()) + [element.text or ""]:
            if value.strip().lower().endswith(".png"):
                self.add(control_name, value)
        for child in element:
            self.read_xml_element(child, control_name)

    @staticmethod
    def control_name_of(element, enclosing_control_name):
        """The Name of a Control element (when it has a non-empty one), else the enclosing name."""
        if element.tag.rsplit("}", 1)[-1] != "Control":
            return enclosing_control_name
        own_name = next((value for key, value in element.attrib.items()
                         if key.rsplit("}", 1)[-1] == "Name" and value.strip()), None)
        return enclosing_control_name if own_name is None else own_name.strip()

    def scan_text(self, profile_text):
        """Not well-formed XML: walk the text, keeping the open <Control ... Name="..."> tags."""
        token_pattern = re.compile(r"<Control\b[^>]*>|</Control\s*>|" + IMAGE_REFERENCE_PATTERN.pattern, re.IGNORECASE)
        open_controls = []                       # names of the controls the scan is inside
        for token in token_pattern.finditer(profile_text):
            self.scan_token(token.group(0), open_controls)

    def scan_token(self, token_text, open_controls):
        """Handle one match: a Control tag opens or closes a control, anything else is an image reference."""
        lowered_text = token_text.lower()
        if lowered_text.startswith("</control"):
            if open_controls:
                open_controls.pop()
        elif lowered_text.startswith("<control"):
            self.open_control_tag(token_text, open_controls)
        else:
            self.add(open_controls[-1] if open_controls else "", token_text)

    @staticmethod
    def open_control_tag(tag_text, open_controls):
        """A <Control ...> tag: note its Name (the enclosing control's name when it has none);
        a self-closing tag opens nothing."""
        name_pattern = re.compile(r"\bName\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")
        name_match = name_pattern.search(tag_text)
        name = ((name_match.group(1) or name_match.group(2) or "").strip() if name_match else "")
        if not tag_text.rstrip().endswith("/>"):
            open_controls.append(name or (open_controls[-1] if open_controls else ""))


def image_references_in_profile(profile_text):
    """[(control name, image path)] for every entry of a profile that ends in ".png", in file
    order and without repeats.  The control name is the Name value of the <Control TypeIdentifier=""
    Name="..."> the entry sits in (the nearest one when controls are nested; "" when there is none).
    Read as XML when possible, else by scanning the text."""
    collector = ImageReferenceCollector()
    try:
        import xml.etree.ElementTree as element_tree
        root = element_tree.fromstring(profile_text.lstrip("﻿").encode("utf-8"))
    except Exception:
        root = None
    if root is not None:
        collector.read_xml_element(root, "")
    else:
        collector.scan_text(profile_text)
    return collector.references


def image_path_segments(path_text):
    """A path as lower-case folder / file names (either slash), without empty or '.' parts."""
    return [part for part in path_text.replace("\\", "/").lower().split("/") if part not in ("", ".")]


def image_folder_segments(current_folder, image_folder):
    """(lower-case key segments, segments to show) of a folder below the image folder."""
    if os.path.abspath(current_folder) == os.path.abspath(image_folder):
        return [], []
    relative_folder = os.path.relpath(current_folder, image_folder)
    key_segments = image_path_segments(relative_folder)
    if not key_segments:
        return key_segments, []
    shown_segments = [part for part in relative_folder.replace("/", "\\").split("\\") if part not in ("", ".")]
    return key_segments, shown_segments


def index_package_images(image_folder, image_prefix):
    """Every .png below image_folder as ({"a/b/c.png": file path}, {file path: pathway to show}).
    The key starts with image_prefix (the folder's own place below Helios\\Images)."""
    files_by_key = {}
    shown_paths = {}
    for current_folder, _sub_folders, file_names in os.walk(image_folder):
        below_folder, shown_below = image_folder_segments(current_folder, image_folder)
        for file_name in (name for name in file_names if name.lower().endswith(".png")):
            key = "/".join([part.lower() for part in image_prefix] + below_folder + [file_name.lower()])
            full_path = os.path.normcase(os.path.abspath(os.path.join(current_folder, file_name)))
            files_by_key[key] = full_path
            shown_paths[full_path] = "\\".join(list(image_prefix) + shown_below + [file_name])
    return files_by_key, shown_paths


def match_image_references(references, files_by_key):
    """(files the references point to, [(control name, image path)] with no file).  A reference
    may start above Helios\\Images, so every tail of its path is tried."""
    allowed, missing, missing_seen = set(), [], set()
    for control_name, image_path in references:
        segments = image_path_segments(image_path)
        found = None
        for start in range(len(segments)):
            found = files_by_key.get("/".join(segments[start:]))
            if found:
                break
        if found:
            allowed.add(found)
        elif (control_name, image_path.lower()) not in missing_seen:
            missing_seen.add((control_name, image_path.lower()))
            missing.append((control_name, image_path))
    return allowed, missing


def analyze_package_images(image_folder, profile_paths):
    r"""Compare the images to be packaged with the images the chosen profiles refer to.
    Returns a dict:
      "allowed"    set of normalised paths of the .png files to package, or None when every
                   file is packaged (a profile could not be read, or the profiles refer to no .png);
      "missing"    [(control name, image path)] a profile refers to that is not in the chosen
                   image folder;
      "unreadable" the profiles that could not be read;
      "left_out"   how many .png files are left out;
      "left_out_paths" their pathways (below Helios\\Images), sorted.
    A reference matches a file when the file's path below Helios\Images (the image folder's
    own place below it plus the file's place in the folder) is the end of the reference."""
    image_prefix = list(package_image_folder_names(image_folder)[2:])      # below Helios\Images
    files_by_key, shown_paths = index_package_images(image_folder, image_prefix)
    result = {"allowed": None, "missing": [], "unreadable": [], "left_out": 0, "left_out_paths": []}
    references = []
    for profile_path in profile_paths:
        try:
            references += image_references_in_profile(read_profile_text(profile_path))
        except OSError:
            result["unreadable"].append(profile_path)
    if result["unreadable"] or not references:
        return result                                 # nothing to compare with: package every image
    allowed, result["missing"] = match_image_references(references, files_by_key)
    result["allowed"] = allowed
    result["left_out"] = len(files_by_key) - len(allowed)
    result["left_out_paths"] = sorted(shown_paths[path] for path in set(files_by_key.values()) - allowed)
    return result


class LeftOutImagesDialog(tk.Toplevel):
    """Lists the image pathways that were left out of a finished package."""

    def __init__(self, parent, paths):
        super().__init__(parent)
        self.title("Images Left Out")
        self.transient(parent)
        ttk.Label(self, text=f"{len(paths)} image(s) were not referenced by the profile and were left out:"
                  ).pack(anchor="w", padx=10, pady=(10, 4))
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True, padx=10)
        listing = tk.Listbox(body, width=80, height=min(max(len(paths), 4), 20), activestyle="none")
        scroll_y = ttk.Scrollbar(body, orient="vertical", command=listing.yview)
        scroll_x = ttk.Scrollbar(body, orient="horizontal", command=listing.xview)
        listing.configure(yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set)
        listing.grid(row=0, column=0, sticky="nsew")
        scroll_y.grid(row=0, column=1, sticky="ns")
        scroll_x.grid(row=1, column=0, sticky="ew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        for path in paths:
            listing.insert("end", path)
        ttk.Button(self, text="OK", command=self.destroy).pack(pady=10)
        self.bind("<Escape>", lambda _event: self.destroy())
        center_over(parent.master if parent.master is not None else parent, self)   # middle of the main window
        self.grab_set()
        self.wait_window(self)


def copy_image_folder(image_folder, image_target, allowed_png_files=None):
    """Copy the image folder into the package.  With allowed_png_files (from
    analyze_package_images) a .png that is not in the set is left out, and so is every folder
    that would be left without a file; other files are always copied."""
    if allowed_png_files is None:
        shutil.copytree(image_folder, image_target, dirs_exist_ok=True)
        return
    for current_folder, _sub_folders, file_names in os.walk(image_folder):
        relative_folder = os.path.relpath(current_folder, image_folder)
        target_folder = image_target if relative_folder == "." else os.path.join(image_target, relative_folder)
        for file_name in file_names:
            source_path = os.path.join(current_folder, file_name)
            if file_name.lower().endswith(".png") and \
                    os.path.normcase(os.path.abspath(source_path)) not in allowed_png_files:
                continue
            os.makedirs(target_folder, exist_ok=True)         # only a folder that gets a file
            shutil.copy2(source_path, os.path.join(target_folder, file_name))


class MissingImagesDialog(tk.Toplevel):
    """Packaging pauses here: images the profile refers to that are not in the
    chosen image folder, each with the name of its control.  Continue packages without them;
    Cancel stops.  result is True to continue."""

    def __init__(self, parent, missing):
        super().__init__(parent)
        self.result = False
        self.title("Missing Images")
        self.configure(bg=PANEL_BG)
        self.transient(parent)
        content = tk.Frame(self, bg=PANEL_BG, padx=14, pady=12)
        content.pack(fill="both", expand=True)
        tk.Label(content, text=f"{len(missing)} image{'s' if len(missing) != 1 else ''} in the profile "
                               "cannot be found in the selected image folder:", bg=PANEL_BG, fg=TEXT_PRI,
                 font=FONT_HEAD, anchor="w").pack(fill="x", pady=(0, 8))
        table_frame = tk.Frame(content, bg=PANEL_BG)
        table_frame.pack(fill="both", expand=True)
        view = ttk.Treeview(table_frame, columns=("name", "path"), show="headings", height=12)
        view.heading("name", text="Name", anchor=tk.W)
        view.heading("path", text="Image Pathway", anchor=tk.W)
        view.column("name", width=220, anchor=tk.W)
        view.column("path", width=520, anchor=tk.W)
        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=view.yview)
        view.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        view.pack(side="left", fill="both", expand=True)
        for control_name, image_path in missing:
            view.insert("", tk.END, values=(control_name, image_path))
        buttons = tk.Frame(content, bg=PANEL_BG)
        buttons.pack(fill="x", pady=(10, 0))
        tk.Button(buttons, text="Continue Packaging", bg=ACCENT, fg=DARK_BG, font=FONT_HEAD, relief="flat",
                  padx=14, pady=5, cursor="hand2", command=lambda: self.finish(True)).pack(side="left")
        tk.Button(buttons, text="Cancel", bg=MID_BG, fg=TEXT_PRI, font=FONT_UI, relief="flat",
                  padx=14, pady=5, cursor="hand2", command=lambda: self.finish(False)).pack(side="left", padx=(8, 0))
        self.protocol("WM_DELETE_WINDOW", lambda: self.finish(False))
        self.bind("<Escape>", lambda _event: self.finish(False))
        center_over(parent.master if parent.master is not None else parent, self)   # middle of the main window
        self.grab_set()

    def finish(self, answer):
        """Store the chosen answer and close the dialog."""
        self.result = answer
        self.destroy()


def write_package(package_folder, image_folder, profile_paths, interface_path, manifest, extra_file_paths=(),
                  allowed_png_files=None):
    """Build the package in package_folder (created when missing; files already there with the
    same names are replaced): the image folder with everything in it, the profiles - each put
    through Monitor Removal (remove_unused_monitors_from_file) on its way in, the chosen
    files themselves are not changed -, the optional interface file with its script, and the
    manifest in the package's root.  extra_file_paths are optional additional files, each
    copied under its own path below Documents\\Helios (package_extra_file_folder_names).
    Returns the number of files written.  Raises OSError on a file problem."""
    image_target = os.path.join(package_folder, *package_image_folder_names(image_folder))
    copy_image_folder(image_folder, image_target, allowed_png_files)
    file_count = sum(len(file_names) for _folder, _sub_folders, file_names in os.walk(image_target))
    profile_target = os.path.join(package_folder, PACKAGE_ROOT_FOLDER_NAME, PACKAGE_PROFILE_FOLDER_NAME)
    os.makedirs(profile_target, exist_ok=True)
    for profile_path in profile_paths:                           # silently: no message per profile
        remove_unused_monitors_from_file(profile_path, os.path.join(profile_target, os.path.basename(profile_path)))
    file_count += len(profile_paths)
    if interface_path:
        interface_target = os.path.join(package_folder, *package_interface_folder_names(interface_path))
        os.makedirs(interface_target, exist_ok=True)
        for file_path in interface_files_to_package(interface_path):
            shutil.copy2(file_path, os.path.join(interface_target, os.path.basename(file_path)))
            file_count += 1
    for file_path in extra_file_paths:
        extra_target = os.path.join(package_folder, *package_extra_file_folder_names(file_path))
        os.makedirs(extra_target, exist_ok=True)
        shutil.copy2(file_path, os.path.join(extra_target, os.path.basename(file_path)))
        file_count += 1
    with open(os.path.join(package_folder, PACKAGE_MANIFEST_FILE_NAME), "w", encoding="utf-8") as manifest_file:
        json.dump(manifest, manifest_file, indent=4, ensure_ascii=False)
    return file_count + 1


def zip_folder(folder_path, archive_path, report_progress=None):
    """Zip everything inside folder_path into archive_path (compressed; the paths in the
    archive are relative to folder_path, with "/" between folder names, so the folder's own
    contents sit in the archive's root).  One walk of the folder lists the files; after each
    file is added report_progress(files zipped, files in all) is called, when given (it is
    also called once with 0 before the first file).  Raises OSError."""
    file_paths = [os.path.join(current_folder, file_name)
                  for current_folder, _sub_folders, file_names in os.walk(folder_path) for file_name in file_names]
    if report_progress is not None:
        report_progress(0, len(file_paths))
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for zipped_count, file_path in enumerate(file_paths, start=1):
            archive.write(file_path, os.path.relpath(file_path, folder_path).replace("\\", "/"))
            if report_progress is not None:
                report_progress(zipped_count, len(file_paths))


def write_package_archive(archive_path, image_folder, profile_paths, interface_path, manifest, report_progress=None,
                          extra_file_paths=(), allowed_png_files=None):
    """Build the package folder (write_package) in a temporary folder, zip it and save the zip
    as archive_path (replacing a file of that name); the temporary folder is removed.
    report_progress, when given, follows the zipping (see zip_folder).
    Returns the number of files packaged.  Raises OSError on a file problem."""
    with tempfile.TemporaryDirectory() as temporary_folder:
        package_folder = os.path.join(temporary_folder, "package")
        file_count = write_package(package_folder, image_folder, profile_paths, interface_path, manifest,
                                   extra_file_paths, allowed_png_files)
        temporary_archive = os.path.join(temporary_folder, "package.zip")
        zip_folder(package_folder, temporary_archive, report_progress)
        shutil.move(temporary_archive, archive_path)             # only a finished archive is saved
    return file_count


# Monitor Removal:  drop the unused monitors of a Helios profile
# A Helios profile lists every monitor of the PC it was made on inside <Monitors>.  A
# monitor whose <Children> holds no control is unused.  Monitor Removal
#   1. removes every unused <Monitor>,
#   2. moves every monitor that is kept to Location 0,0,
#   3. renumbers the "Visual;Monitor N" references (bindings) to the kept monitors' new
#      numbers (a reference to a removed monitor becomes Monitor 1).
# The profile is edited as text, so everything else in the file (layout, line ends,
# declaration) stays byte for byte as it was.  One pass over the <Monitors> section's
# Monitor tags plus one pass over the references: O(file size).
MONITOR_TAG_PATTERN = re.compile(r"<(/?)Monitor(?:\s[^>]*?)?(/?)>")


MONITOR_LIST_START_PATTERN = re.compile(r"<Monitors(?:\s[^>]*)?>")


MONITOR_LIST_END_TAG = "</Monitors>"


MONITOR_CHILDREN_PATTERN = re.compile(r"<Children(?:\s[^>]*?)?(?:/>|>(\s*)(</Children>)?)")


MONITOR_LOCATION_PATTERN = re.compile(r"(<Location>)[^<]*(</Location>)")


MONITOR_REFERENCE_PATTERN = re.compile(r"(Visual;Monitor )(\d+)")


MONITOR_KEPT_LOCATION = "0,0"


class MonitorBlockScanner:
    """Follows the <Monitor> tags inside <Monitors> and records the outermost blocks."""

    def __init__(self):
        self.monitor_blocks = []
        self.nesting_depth = 0
        self.block_start = 0

    def feed(self, tag_match):
        """Take the next opening, closing or self-closing Monitor tag."""
        is_closing_tag, is_self_closing = bool(tag_match.group(1)), bool(tag_match.group(2))
        if is_closing_tag:
            self.nesting_depth = max(0, self.nesting_depth - 1)
            if self.nesting_depth == 0:
                self.monitor_blocks.append((self.block_start, tag_match.end()))
        elif self.nesting_depth == 0:
            self.block_start = tag_match.start()
            if is_self_closing:
                self.monitor_blocks.append((self.block_start, tag_match.end()))
            else:
                self.nesting_depth = 1
        elif not is_self_closing:
            self.nesting_depth += 1


def find_monitor_blocks(profile_text):
    """The (start, end) text offsets of every <Monitor>…</Monitor> directly inside the
    profile's <Monitors> list, in order.  Monitor tags nested deeper are part of their
    outer block.  Empty list when the profile has no <Monitors>.  One pass over the tags."""
    list_start = MONITOR_LIST_START_PATTERN.search(profile_text)
    if list_start is None:
        return []
    list_end = profile_text.find(MONITOR_LIST_END_TAG, list_start.end())
    if list_end < 0:
        list_end = len(profile_text)
    scanner = MonitorBlockScanner()
    for tag_match in MONITOR_TAG_PATTERN.finditer(profile_text, list_start.end(), list_end):
        scanner.feed(tag_match)
    return scanner.monitor_blocks


def monitor_children_match(profile_text, block_start, block_end):
    """The match of a monitor block's own <Children> tag (its first one), or None; group 2 or
    a self-closing tag means the monitor holds no control."""
    return MONITOR_CHILDREN_PATTERN.search(profile_text, block_start, block_end)


def monitor_is_unused(children_match):
    """True when a monitor has no control: it has no <Children>, or that element is empty
    (<Children /> or <Children></Children>)."""
    return (children_match is None or children_match.group(0).endswith("/>")
            or children_match.group(2) is not None)


def whole_line_span(profile_text, block_start, block_end):
    """(start, end) of a monitor block widened to the whole lines it fills (the indent before it
    and the line end after it), unless other text shares those lines."""
    line_start = profile_text.rfind("\n", 0, block_start) + 1
    if profile_text[line_start:block_start].strip():
        line_start = block_start
    line_end = profile_text.find("\n", block_end)
    line_end = block_end if line_end < 0 or profile_text[block_end:line_end].strip() else line_end + 1
    return line_start, line_end


def remove_unused_monitors(profile_text):
    """Monitor Removal on the text of a Helios profile (see the notes above).  Returns
    (new text, number of monitors removed, number kept).  The text is returned unchanged
    apart from the removed monitors (whole lines), the kept monitors' Location and the
    renumbered "Visual;Monitor N" references."""
    text_pieces, copied_up_to = [], 0
    new_number_by_old_number, kept_count = {}, 0
    monitor_blocks = find_monitor_blocks(profile_text)
    for old_number, (block_start, block_end) in enumerate(monitor_blocks, start=1):
        children_match = monitor_children_match(profile_text, block_start, block_end)
        if monitor_is_unused(children_match):
            line_start, line_end = whole_line_span(profile_text, block_start, block_end)
            text_pieces.append(profile_text[copied_up_to:line_start])
            copied_up_to = line_end
            continue
        kept_count += 1
        new_number_by_old_number[old_number] = kept_count
        location_match = MONITOR_LOCATION_PATTERN.search(profile_text, block_start, children_match.start())
        if location_match is not None:
            text_pieces.append(profile_text[copied_up_to:location_match.end(1)])
            text_pieces.append(MONITOR_KEPT_LOCATION)
            copied_up_to = location_match.start(2)
    text_pieces.append(profile_text[copied_up_to:])
    removed_count = len(monitor_blocks) - kept_count

    def renumbered_reference(reference_match):
        """One "Visual;Monitor N" with N replaced by that monitor's new number (1 when the
        monitor was removed)."""
        return reference_match.group(1) + str(new_number_by_old_number.get(int(reference_match.group(2)), 1))

    new_text = "".join(text_pieces)
    if kept_count:                                   # nothing to point at when no monitor is left
        new_text = MONITOR_REFERENCE_PATTERN.sub(renumbered_reference, new_text)
    return new_text, removed_count, kept_count


def remove_unused_monitors_from_file(profile_path, export_path):
    """Read the Helios profile at profile_path, remove its unused monitors
    (remove_unused_monitors) and write the result to export_path with the same encoding and
    line ends.  Returns (number removed, number kept).  Raises OSError on a file problem."""
    with open(profile_path, "rb") as profile_file:
        profile_bytes = profile_file.read()
    try:
        text_encoding, profile_text = "utf-8", profile_bytes.decode("utf-8")
    except UnicodeDecodeError:
        text_encoding, profile_text = "latin-1", profile_bytes.decode("latin-1")
    new_text, removed_count, kept_count = remove_unused_monitors(profile_text)
    with open(export_path, "wb") as export_file:
        export_file.write(new_text.encode(text_encoding))
    return removed_count, kept_count


# Check Bindings:  list the devices of a Helios profile that nothing is bound to
# Every control inside <Monitors> (an element with a TypeIdentifier and a Name) is a device.  A
# device counts as bound when its own <Bindings> holds a <Binding>, or when a binding anywhere in
# the profile names it as a Source (trigger, its output) or Target (action, the data it receives): its
# path "Visual;Monitor N.parent.child;Type;name" (or, when no path matches, its name when that name is unique in the profile).
# Monitors, viewports, panels, labels (text), images and input bindings never need a binding and are skipped,
# although a panel still appears in the pathway of the devices inside it.
BINDING_EXEMPT_TYPE_WORDS = ("monitor", "viewport", "panel", "label", "image", "textdecoration", "input")


BINDING_REFERENCE_ATTRIBUTES = ("Source", "Target")


def xml_local_name(tag):
    """An element tag without its XML namespace."""
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def binding_exempt_type(type_identifier):
    """True for the device types that need no binding (BINDING_EXEMPT_TYPE_WORDS)."""
    lowered = type_identifier.lower()
    if lowered.endswith(".text"):
        return True
    return any(word in lowered for word in BINDING_EXEMPT_TYPE_WORDS)


def parse_profile_xml(profile_text):
    """The root element of a Helios profile's XML.  Raises ValueError when it is not readable."""
    import xml.etree.ElementTree as element_tree
    try:
        return element_tree.fromstring(profile_text.lstrip("﻿").encode("utf-8"))
    except (element_tree.ParseError, ValueError) as parse_error:
        try:
            return element_tree.fromstring(re.sub(r"^<\?xml[^>]*\?>", "", profile_text.lstrip("﻿")))
        except element_tree.ParseError:
            raise ValueError(f"the profile could not be read as XML ({parse_error})") from None


def collect_binding_references(root):
    """Every Trigger Source / Action Target reference of the profile, lower case."""
    references = set()
    for element in root.iter():
        for attribute in BINDING_REFERENCE_ATTRIBUTES:
            value = element.get(attribute)
            if value:
                references.add(value.strip().lower())
    return references


def collect_profile_devices(element, chain, devices):
    """Add (name, type, parent chain, element) for every named, typed control below element."""
    for child in element:
        child_name = child.get("Name")
        if child.get("TypeIdentifier") is not None and child_name is not None:
            devices.append((child_name, child.get("TypeIdentifier"), chain, child))
            collect_profile_devices(child, chain + [child_name], devices)
        else:
            collect_profile_devices(child, chain, devices)


def list_profile_devices(root):
    """[(name, type, parent chain, element)] for every named, typed control of every monitor,
    in file order.  The chain starts with "Monitor N"."""
    devices = []
    for monitors_list in (element for element in root.iter() if xml_local_name(element.tag) == "Monitors"):
        monitors = [monitor for monitor in monitors_list if xml_local_name(monitor.tag) == "Monitor"]
        for monitor_number, monitor in enumerate(monitors, start=1):
            collect_profile_devices(monitor, [f"Monitor {monitor_number}"], devices)
    return devices


def has_own_binding(device_element):
    """True when the device holds a Bindings list with at least one Binding."""
    return any(xml_local_name(child.tag) == "Binding"
               for container in device_element if xml_local_name(container.tag) == "Bindings"
               for child in container)


def dotted_visual_references(references):
    """The dotted device pathways of the "visual;Monitor 3.Main Panel.Mechanics.Off flag;..." references."""
    dotted_references = set()
    for reference in references:
        reference_parts = reference.split(";")
        if len(reference_parts) >= 2 and reference_parts[0] == "visual":
            dotted_references.add(reference_parts[1])
    return dotted_references


def count_device_names(devices):
    """{lower-case device name: how many devices have it}."""
    name_counts = {}
    for name, _type, _chain, _element in devices:
        name_counts[name.lower()] = name_counts.get(name.lower(), 0) + 1
    return name_counts


def find_unbound_devices(profile_text):
    """[(device name, type, pathway)] for every device of the profile that has no binding, in
    file order.  The pathway runs parent to child ("Monitor 1 > Panel > Knob").  Raises
    ValueError when the profile is not readable XML."""
    root = parse_profile_xml(profile_text)
    references = collect_binding_references(root)
    reference_last_parts = {reference.rsplit(";", 1)[-1] for reference in references}
    # A real profile writes a device as  Visual;Monitor 3.Main Panel.Mechanics.Off flag;<Type>;<Name>
    # (dots between the parents), as the Source of a Trigger (its output) or the Target of an
    # Action (its input): either one means the device has a binding.
    dotted_references = dotted_visual_references(references)
    devices = list_profile_devices(root)
    name_counts = count_device_names(devices)
    unbound = []
    for name, type_identifier, chain, element in devices:
        if binding_exempt_type(type_identifier):
            continue
        full_path = ";".join(["Visual"] + chain + [name]).lower()
        dotted_path = ".".join(chain + [name]).lower()
        is_bound = (has_own_binding(element) or full_path in references or dotted_path in dotted_references
                    or (name_counts[name.lower()] == 1 and name.lower() in reference_last_parts))
        if not is_bound:
            unbound.append((name, type_identifier, " > ".join(chain + [name])))
    return unbound


# ---- reading the profile
class DiagramComponent:
    """One control of the profile: a monitor, a container (panel, anything that holds controls) or a device."""

    def __init__(self, name, type_identifier, element, parent):
        self.name = name
        self.type_identifier = type_identifier
        self.element = element
        self.parent = parent
        self.children = []
        self.rows = []                    # the binding rows (see build_component_rows)
        self.row_values = {}              # tuple(interface row) -> the interface value it is bound to
        self.interface_bound = False      # has a binding to the interface file: counted as a device

    @property
    def is_container(self):
        return bool(self.children)

    def path_names(self):
        names, node = [], self
        while node is not None:
            names.append(node.name)
            node = node.parent
        return names[::-1]


def diagram_image_label(image_path):
    """A readable name from an image path: .../Knobs/knob1.png -> "Knob 1", tactile-square.png -> "Tactile Square"."""
    stem = image_path.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]
    knob = re.fullmatch(r"(?i)knob[-_ ]?(\d+)", stem)
    if knob:
        return f"Knob {knob.group(1)}"
    return " ".join(word[:1].upper() + word[1:] for word in re.split(r"[-_ ]+", stem) if word)


DIAGRAM_KNOB_TYPE_NAMES = {"Potentiometer": "Potentiometer", "RotaryEncoder": "Encoder", "RotarySwitch": "Rotary Switch",
                           "PotentiometerClickable": "Potentiometer Clickable",
                           "RotaryEncoderClickable": "Encoder Clickable"}


def diagram_panel_type(element):
    """The Type of a panel: its background image's name, or Generic Bezel."""
    background = (element.findtext("Background") or "").strip()
    label = diagram_image_label(background) if background else ""
    return label if label and "bezel" not in label.lower() else "Generic Bezel"


def diagram_image_type(short_type, element):
    """The Type of a knob or push button, named after its image; "" for other controls."""
    knob_image = (element.findtext("KnobImage") or "").strip()
    if short_type in DIAGRAM_KNOB_TYPE_NAMES and knob_image:
        return f"{DIAGRAM_KNOB_TYPE_NAMES[short_type]} - {diagram_image_label(knob_image)}"
    button_image = (element.findtext("Image") or "").strip()
    if short_type in ("PushButton", "IndicatorPushButton") and button_image:
        return diagram_image_label(button_image)
    return ""


def diagram_component_type(element):
    """The Type column: Generic Bezel for a panel, "Potentiometer - Knob 1" for a knob, the button's image
    name for a push button, otherwise the control type split into words (Three Way Toggle Switch)."""
    short_type = (element.get("TypeIdentifier") or "").rsplit(".", 1)[-1]
    if short_type == "Panel":
        return diagram_panel_type(element)
    image_type = diagram_image_type(short_type, element)
    if image_type:
        return image_type
    words = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", short_type))
    return words or (element.get("TypeIdentifier") or "")


def read_component_children(parent_node, parent_element):
    """Add the controls under parent_element (and theirs) as DiagramComponent children of parent_node."""
    children_element = parent_element.find("Children")
    for control in children_element.findall("Control") if children_element is not None else []:
        node = DiagramComponent(control.get("Name") or "", control.get("TypeIdentifier") or "", control, parent_node)
        parent_node.children.append(node)
        read_component_children(node, control)


def read_profile_monitors(root):
    """The monitors of a profile as DiagramComponent roots, named by position ("Monitor 3") unless they have a Name."""
    monitors = []
    monitors_element = root.find("Monitors")
    for index, monitor_element in enumerate(monitors_element.findall("Monitor") if monitors_element is not None else [], 1):
        monitor = DiagramComponent(monitor_element.findtext("Name") or f"Monitor {index}", "Monitor", monitor_element, None)
        read_component_children(monitor, monitor_element)
        monitors.append(monitor)
    return monitors


def read_profile_bindings(root):
    """[(trigger source, trigger name, action target, action name)] of the profile's bindings."""
    bindings = []
    for binding in root.findall("./Bindings/Binding"):
        trigger, action = binding.find("Trigger"), binding.find("Action")
        if trigger is not None and action is not None:
            bindings.append((trigger.get("Source") or "", trigger.get("Name") or "",
                             action.get("Target") or "", action.get("Name") or ""))
    return bindings


def read_diagram_profile(profile_text):
    """(monitors, interfaces, bindings) of a profile.  monitors: DiagramComponent roots; interfaces:
    [(type identifier, name)]; bindings: [(trigger source, trigger name, action target, action name)]."""
    root = parse_profile_xml(profile_text)
    interfaces = [(item.get("TypeIdentifier") or "", item.get("Name") or "")
                  for item in root.findall("./Interfaces/Interface")]
    return read_profile_monitors(root), interfaces, read_profile_bindings(root)


# ---- reading the interface file
class DiagramInterface:
    """What the diagram needs from an interface file: its name, the file name shown, and every value
    (a function, or the second value of a function that has two) with its device, name and numbers."""

    def __init__(self, file_name, interface_name="", values=None, names_known=True):
        self.file_name = file_name
        self.interface_name = interface_name
        self.values = values or []                # dicts: device, name, function, export_index
        self.names_known = names_known            # False: a .lua with no .json beside it
        self.by_key = {}
        for value in self.values:
            self.by_key.setdefault((value["device"].lower(), value["name"].lower()), value)


def text_or_blank(text):
    """text, or "" when it is None / empty."""
    return text or ""


def diagram_number(text):
    """"266" -> 266; anything else (T19, D90) stays text; "" -> None."""
    text = str(text).strip() if text is not None else ""
    if not text:
        return None
    return int(text) if re.fullmatch(r"-?\d+", text) else text


def load_diagram_interface(interface_path):
    """A DiagramInterface from a .hif.json file, or from a .lua file (its .json beside it gives the names;
    without one only the file name and the export ids are known).  Raises OSError / ValueError."""
    file_name = os.path.basename(interface_path)
    json_path = interface_path
    if interface_path.lower().endswith(".lua"):
        json_path = interface_path[:-4] + ".json"
        if not os.path.isfile(json_path):
            return DiagramInterface(file_name, "", [], names_known=False)
    with open(json_path, "rb") as json_file:
        data = json.loads(json_file.read().decode("utf-8-sig"))
    return diagram_interface_from_json(data, file_name)


def diagram_interface_from_json(data, file_name):
    """A DiagramInterface from interface data already read (a dict with a "functions" list)."""
    functions = data.get("functions") if isinstance(data, dict) else None
    if not isinstance(functions, list):
        raise ValueError("the interface file has no list of functions")
    values = []
    for function in functions:
        if not isinstance(function, dict):
            continue
        values.append({"device": str(function.get("device", "")), "name": str(function.get("name", "")),
                       "function": function, "export_index": 0})
        if function.get("name2"):
            values.append({"device": str(function.get("device2", function.get("device", ""))),
                           "name": str(function.get("name2", "")), "function": function, "export_index": 1})
    return DiagramInterface(file_name, str(data.get("name", "")), values)


def export_argument(function, export_index):
    """The Arg # of one export of a function, or None."""
    exports = function.get("exports")
    if not isinstance(exports, list) or len(exports) <= export_index or not isinstance(exports[export_index], dict):
        return None
    return diagram_number(exports[export_index].get("id"))


def first_command_numbers(function):
    """(device #, command #) of a function's first command: push of a button, first position of a switch,
    set of an axis, increment of an encoder."""
    buttons, positions, actions = function.get("buttons"), function.get("positions"), function.get("actions")
    if isinstance(buttons, list) and buttons:
        return buttons[0].get("deviceId"), buttons[0].get("pushId")
    if isinstance(positions, list) and positions:
        return function.get("deviceId"), positions[0].get("actionId")
    if isinstance(actions, dict):
        for action in actions.values():
            if isinstance(action, dict) and action.get("deviceId") is not None:
                return action.get("deviceId"), action.get("actionId")
        return None, None
    return function.get("deviceId"), None


def diagram_function_numbers(value):
    """(argument #, device #, command #) of one interface value, from its exports and its first command."""
    function = value["function"]
    device_number, command_number = first_command_numbers(function)
    return (export_argument(function, value["export_index"]),
            diagram_number(device_number), diagram_number(command_number))


def plain_interface_name(text):
    """A name in lower case without punctuation, for comparing interface names."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


def interface_names_like(wanted, names):
    """The names equal to `wanted`, else those that contain it or are contained in it (not Profile / Keyboard)."""
    exact = {name for name in names if plain_interface_name(name) == wanted}
    if exact:
        return exact
    plain = {name: plain_interface_name(name) for name in names}
    return {name for name, text in plain.items()
            if text and (wanted in text or text in wanted) and text not in ("profile", "keyboard")}


def diagram_interface_names(profile_interfaces, interface):
    """The names of the profile's interfaces that the interface file stands for: the one named like the
    file (ignoring case and punctuation), else one whose name contains it or is contained in it, else every
    interface that is not one of Helios' own (Profile, Keyboard...)."""
    wanted = plain_interface_name(interface.interface_name)
    if wanted:
        found = interface_names_like(wanted, [name for _type, name in profile_interfaces])
        if found:
            return found
    return {name for type_identifier, name in profile_interfaces if not type_identifier.startswith("Helios.Base.")}


# ---- binding rows
def diagram_event_label(text):
    """"set.physical state" -> "Set Physical State", "position.changed" -> "Position Changed"."""
    return " ".join(word[:1].upper() + word[1:] for word in re.split(r"[.\s]+", text) if word)


def diagram_internal_command(action_name):
    """The wording of an internal action: set.hidden is "Toggle Hidden", others are written out."""
    return "Toggle Hidden" if action_name.lower() == "set.hidden" else diagram_event_label(action_name)


def split_diagram_reference(reference):
    """"Visual;Monitor 3.Main Panel.Knob;Helios.Base.Potentiometer;Knob" -> ("Visual", path, type, name)."""
    parts = reference.split(";", 3)
    parts += [""] * (4 - len(parts))
    return parts[0], parts[1], parts[2], parts[3]


def resolve_interface_text(interface, text, is_trigger):
    """Split an interface-side binding name into (device, function name, event or verb, value).
    A trigger reads  <device>.<function>.<event>  and an action  <device>.<verb>.<function>; device and
    function names may contain dots, so every split is tried against the interface's values."""
    parts = text.split(".")
    for device_length in range(1, len(parts)):
        device = ".".join(parts[:device_length])
        rest = parts[device_length:]
        if is_trigger:
            for name_length in range(len(rest) - 1, 0, -1):
                name = ".".join(rest[:name_length])
                value = interface.by_key.get((device.lower(), name.lower()))
                if value:
                    return device, name, ".".join(rest[name_length:]), value
        elif len(rest) >= 2:
            name = ".".join(rest[1:])
            value = interface.by_key.get((device.lower(), name.lower()))
            if value:
                return device, name, rest[0], value
    if is_trigger:
        return parts[0], ".".join(parts[1:-1]), parts[-1] if len(parts) > 2 else "", None
    return parts[0], ".".join(parts[2:]), parts[1] if len(parts) > 2 else "", None


BindingEnd = namedtuple("BindingEnd", "is_interface matched node item")


def component_finder(monitors):
    """A function (path, name) -> the component of the profile at that path, or the only one with that name."""
    by_path, by_name = {}, {}

    def register(node):
        for child in node.children:
            by_path[".".join(child.path_names()).lower()] = child
            by_name.setdefault(child.name.lower(), []).append(child)
            register(child)

    for monitor in monitors:
        register(monitor)

    def find(path, name):
        node = by_path.get(path.lower())
        if node is None:
            same_name = by_name.get(name.lower(), [])
            node = same_name[0] if len(same_name) == 1 else None
        return node

    return find


def binding_end(reference, matched_names, find_component):
    """One side of a binding: is it an interface, is that interface the one analysed, which component, which item."""
    kind, path, _type, item = split_diagram_reference(reference)
    is_interface = kind.lower() == "interface"
    return BindingEnd(is_interface, is_interface and item in matched_names,
                      None if is_interface else find_component(path, item), item)


def add_interface_row(interface, own, direction, own_event, other, other_text, text_is_trigger, used_values):
    """A row on `own`'s component for a binding to the interface value that `other_text` names."""
    device, function_name, _middle, value = resolve_interface_text(interface, other_text, text_is_trigger)
    if value is not None and other.matched:
        used_values.add(id(value))
    row = interface_row(own.node, direction, diagram_event_label(own_event), device, function_name, value,
                        "Interface" if other.matched else "Other Interface", other.item)
    own.node.rows.append(row)
    own.node.interface_bound = own.node.interface_bound or other.matched


def add_internal_rows(trigger, trigger_name, action, action_name):
    """Rows on both components of a binding between two controls of the profile."""
    command = diagram_internal_command(action_name)
    trigger.node.rows.append([trigger.node.name, diagram_component_type(trigger.node.element), "Internal", "Output",
                              diagram_event_label(trigger_name), f"{action.node.name} {command}",
                              None, None, None, None])
    action.node.rows.append([action.node.name, diagram_component_type(action.node.element), "Internal", "Input",
                             None, f"{trigger.node.name} {command}", None, None, None, None])


def mark_used_interface_values(interface, ends_and_texts, used_values):
    """Note the interface values that the names of an interface-to-interface binding refer to."""
    for end, text, is_trigger in ends_and_texts:
        value = resolve_interface_text(interface, text, is_trigger)[3]
        if value is not None and end.matched:
            used_values.add(id(value))


def add_binding_rows(interface, trigger, trigger_name, action, action_name, used_values):
    """Put one binding's rows on the component(s) it connects."""
    if trigger.is_interface and action.node is not None:
        add_interface_row(interface, action, "Input", action_name, trigger, trigger_name, True, used_values)
    elif action.is_interface and trigger.node is not None:
        add_interface_row(interface, trigger, "Output", trigger_name, action, action_name, False, used_values)
    elif trigger.node is not None and action.node is not None:
        add_internal_rows(trigger, trigger_name, action, action_name)
    elif trigger.is_interface and action.is_interface:
        mark_used_interface_values(interface, ((trigger, trigger_name, True), (action, action_name, False)), used_values)


def build_component_rows(monitors, profile_interfaces, bindings, interface):
    """Work out each component's binding rows; returns (number of bindings that connect to the interface
    file, set of interface values that are used)."""
    matched_names = diagram_interface_names(profile_interfaces, interface)
    find_component = component_finder(monitors)
    used_values, interface_binding_count = set(), 0
    for trigger_source, trigger_name, action_target, action_name in bindings:
        trigger = binding_end(trigger_source, matched_names, find_component)
        action = binding_end(action_target, matched_names, find_component)
        if trigger.matched or action.matched:
            interface_binding_count += 1
        add_binding_rows(interface, trigger, trigger_name, action, action_name, used_values)
    return interface_binding_count, used_values


def interface_row(node, direction, event, device, function_name, value, binding_type, interface_name):
    """One row of a component bound to an interface value."""
    argument = device_number = command_number = None
    if value is not None:
        argument, device_number, command_number = diagram_function_numbers(value)
    category = device if value is not None or device else interface_name
    row = [node.name, diagram_component_type(node.element), binding_type, direction, event, function_name,
            category, argument, device_number, command_number]
    node.row_values[tuple(row)] = value
    return row


def ordered_component_rows(node):
    """A component's rows without repeats: inputs in the order found, then outputs A-Z by binding type.
    A component with no bindings gets the one row  <name> | <type> | None."""
    if not node.rows:
        return [[node.name, diagram_component_type(node.element), "None", None, None, None, None, None, None, None]]
    seen, rows = set(), []
    for row in node.rows:
        key = tuple(row)
        if key not in seen:
            seen.add(key)
            rows.append(row)
    inputs = [row for row in rows if row[3] == "Input"]
    outputs = sorted((row for row in rows if row[3] != "Input"), key=lambda row: ((row[4] or "").lower(), (row[5] or "").lower()))
    return inputs + outputs


# ---- the Profile tab (Profile > Open Profile)
def node_identity_rows(node):
    """Name, control type, Helios control and location of a monitor / container / control."""
    rows = [("Name", node.name or "(no name)")]
    if node.parent is None:
        return rows + [("Control type", "Monitor")]
    return rows + [("Control type", diagram_component_type(node.element)), ("Helios control", node.type_identifier),
                   ("Location", " > ".join(node.path_names())), ("Parent", node.parent.name or "(no name)")]


def node_children_rows(node):
    """The Children and Contains lines of a node that holds controls."""
    names = [child.name or "(no name)" for child in node.children]
    containers = sum(1 for child in node.children if child.is_container)
    return [("Children", ", ".join(names[:8]) + (f" \u2026 (+{len(names) - 8} more)" if len(names) > 8 else "")),
            ("Contains", f"{len(node.children)} control{'s' if len(node.children) != 1 else ''}"
                         + (f" ({containers} holding other controls)" if containers else ""))]


def node_element_rows(element):
    """Position, size, hidden and orientation of a profile element, when it has them."""
    rows = []
    for label, tag in (("Position", "Location"), ("Size", "Size"), ("Hidden", "Hidden"), ("Orientation", "Orientation")):
        text = (element.findtext(tag) or "").strip()
        if text:
            rows.append((label, text.replace(",", ", ") if tag in ("Location", "Size") else text))
    return rows


def explorer_node_info(node):
    """[(label, text)] describing one monitor, container or control of the profile."""
    rows = node_identity_rows(node)
    if node.children:
        rows += node_children_rows(node)
    return rows + node_element_rows(node.element)


def explorer_channels(node):
    """The binding channels of a node: [(row, interface value or None)], without repeats; empty when unbound."""
    if not node.rows:
        return []
    return [(row, node.row_values.get(tuple(row))) for row in ordered_component_rows(node)]


def explorer_flatten(prefix, item, rows, skip=()):
    """Add (path, text) rows for every value inside item (dicts and lists are walked)."""
    if isinstance(item, dict):
        for key, value in item.items():
            if not prefix and key in skip:
                continue
            explorer_flatten(f"{prefix}.{key}" if prefix else str(key), value, rows)
    elif isinstance(item, list):
        for number, value in enumerate(item):
            explorer_flatten(f"{prefix}[{number}]", value, rows)
    else:
        rows.append((prefix, "" if item is None else str(item)))


def interface_value_info(value):
    """[(field, text)] for an interface value: device, name, type, description and the three numbers."""
    function = value["function"]
    helios_type = function.get("heliosType", "")
    argument, device_number, command_number = diagram_function_numbers(value)
    return [("Device", value["device"]), ("Name", value["name"]),
            ("Interface type", TAB_LABELS.get(helios_type, helios_type)),
            ("Description", str(function.get("description", ""))),
            ("Argument #", "" if argument is None else str(argument)),
            ("Device #", "" if device_number is None else str(device_number)),
            ("Command #", "" if command_number is None else str(command_number))]


def explorer_interface_info(row, value, interface):
    """[(field, text)] describing the interface side of one binding channel (a row of explorer_channels)."""
    binding_type, direction, event, function_name, category = (text_or_blank(item) for item in row[2:7])
    if binding_type == "Internal":
        return [("Binding", "Internal (between two controls of this profile)"), ("Direction", direction),
                ("Event", event), ("Command", function_name)]
    info = [("Interface file", interface.file_name), ("Binding", binding_type), ("Direction", direction), ("Event", event)]
    if value is None:
        result = ("This function was not found in the interface file." if interface.names_known
                  else "No interface file with names is available.")
        return info + [("Device", category), ("Function", function_name), ("Result", result)]
    info += interface_value_info(value)
    detail = []
    explorer_flatten("", value["function"], detail, skip=("heliosType", "device", "name", "description"))
    return info + [("(all fields)", "")] + detail[:300] if detail else info


# ---- relabelling: the reference table, the interface and the profile's binding names
def read_profile_text_and_encoding(profile_path):
    """(text, encoding) of a profile file, so that it can be written back the way it was read."""
    with open(profile_path, "rb") as profile_file:
        data = profile_file.read()
    if data.startswith(b"\xef\xbb\xbf"):
        encoding = "utf-8-sig"
    elif data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        encoding = "utf-16"
    else:
        try:
            data.decode("utf-8")
            encoding = "utf-8"
        except UnicodeError:
            encoding = "cp1252"
    return data.decode(encoding), encoding


class ReferenceLookup:
    """Finds the Reference table row for an interface value: by Device # + Command # when the value has both,
    else by Arg # (the Arg # only decides when the other two are not there)."""

    def __init__(self, rows, element_details=None):
        self.element_details = element_details or {}
        self.by_command, self.by_argument = {}, {}
        for row in rows:
            argument = normalize_id_text(row.get("Arg #", ""))
            device_number = normalize_id_text(row.get("Device #", ""))
            command_number = normalize_id_text(row.get("Command #", ""))
            if device_number and command_number:
                self.by_command.setdefault((device_number, command_number), row)
            if argument:
                self.by_argument.setdefault(argument, row)

    def reference_row(self, value):
        """(Reference row, name columns to try) for an interface value, or (None, ()) when it has no numbers."""
        argument, device_number, command_number = (normalize_id_text(item) for item in diagram_function_numbers(value))
        if device_number and command_number:
            return self.by_command.get((device_number, command_number)), ("Command", "Arg Name")
        if argument:
            return self.by_argument.get(argument), ("Arg Name", "Command")
        return None, ()

    def labels_for(self, value):
        """(device, name) the Reference table gives this interface value, or None when it has no row (or the
        row has neither a Device nor a name)."""
        row, names = self.reference_row(value)
        if row is None:
            return None
        device = str(row.get("Device", "")).strip()
        name = next((str(row.get(column, "")).strip() for column in names if str(row.get(column, "")).strip()), "")
        if re.fullmatch(r"-?\d+(\.\d+)?", name):          # a number is no name: take the one Build Device would pick
            name = self.build_device_name(row)
        return (device, name) if device or name else None

    def build_device_name(self, row):
        """The name Build Device selects for a Reference row on its own: the element's help text, else the Arg Name,
        else the Command.  "" when that is blank or a number as well (the interface keeps the name it has)."""
        help_text = element_help_text(self.element_details.get(str(row.get("Note", "")).strip()))
        for candidate in (help_text, str(row.get("Arg Name", "")).strip(), str(row.get("Command", "")).strip()):
            if candidate:
                return "" if re.fullmatch(r"-?\d+(\.\d+)?", candidate) else candidate
        return ""


def rename_profile_bindings(profile_text, interface, matched_names, renames):
    """Rewrite the interface side of the profile's bindings after interface values were renamed.
    renames: {id(value): (device, name)}.  A trigger is <device>.<function>.<event> and an action
    <device>.<verb>.<function>.  Done on the text, so nothing else in the file changes.
    Returns (new text, number of bindings rewritten)."""
    from xml.sax.saxutils import escape, unescape
    changed = 0

    def rewrite(match):
        nonlocal changed
        tag = match.group(0)
        is_trigger = match.group(1) == "Trigger"
        reference = re.search(r'\b(?:Source|Target)="([^"]*)"', tag)
        name_match = re.search(r'\bName="([^"]*)"', tag)
        if reference is None or name_match is None:
            return tag
        kind, _path, _type, item = split_diagram_reference(unescape(reference.group(1), {"&quot;": '"', "&apos;": "'"}))
        if kind.lower() != "interface" or item not in matched_names:
            return tag
        old_name = unescape(name_match.group(1), {"&quot;": '"', "&apos;": "'"})
        _device, _function_name, middle, value = resolve_interface_text(interface, old_name, is_trigger)
        if value is None or id(value) not in renames:
            return tag
        new_device, new_name = renames[id(value)]
        new_text = f"{new_device}.{new_name}.{middle}" if is_trigger else f"{new_device}.{middle}.{new_name}"
        if new_text == old_name:
            return tag
        changed += 1
        return tag[:name_match.start(1)] + escape(new_text, {'"': "&quot;"}) + tag[name_match.end(1):]

    new_text = re.sub(r"<(Trigger|Action)\b[^>]*>", rewrite, profile_text)
    return new_text, changed


def apply_value_labels(value, device, name):
    """Write a device and / or name into the interface function behind an interface value (the second value of
    a function that has two writes device2 / name2).  Returns True when something changed."""
    function = value["function"]
    device_key, name_key = ("device2", "name2") if value["export_index"] == 1 else ("device", "name")
    changed = False
    for key, new_text in ((device_key, device), (name_key, name)):
        if new_text and function.get(key) != new_text:
            function[key] = new_text
            changed = True
    return changed


_EXPLORER_CHEVRONS = {}


def explorer_chevron_images(master, colour):
    """(closed, open, blank) chevron images for the Profile Explorer tree, drawn in `colour` (kept alive here)."""
    if colour not in _EXPLORER_CHEVRONS:
        closed, opened, blank = (tk.PhotoImage(master=master, width=16, height=16) for _ in range(3))
        closed.blank()
        opened.blank()
        # two pixels thick: ">" when closed, "v" when open
        for step in range(5):
            for thickness in (0, 1):
                closed.put(colour, (5 + step + thickness, 3 + step))
                closed.put(colour, (5 + step + thickness, 13 - step))
                opened.put(colour, (3 + step, 5 + step + thickness))
                opened.put(colour, (13 - step, 5 + step + thickness))
        _EXPLORER_CHEVRONS[colour] = (closed, opened, blank)
    return _EXPLORER_CHEVRONS[colour]


def style_explorer_tree(master):
    """Define the ttk style "Explorer.Treeview": plain rows, chevrons that open and close, a soft grey selection."""
    style = ttk.Style(master)
    style.configure("Explorer.Treeview", background=PANEL_BG, fieldbackground=PANEL_BG, foreground=TEXT_PRI,
                    rowheight=28, font=("Segoe UI", 11), borderwidth=0, relief="flat")
    style.map("Explorer.Treeview", background=[("selected", MID_BG)], foreground=[("selected", TEXT_PRI)])
    try:
        closed, opened, blank = explorer_chevron_images(master, TEXT_SEC)
        element = f"Explorer.indicator.{TEXT_SEC.lstrip('#')}"
        if element not in style.element_names():
            style.element_create(element, "image", closed, ("user1", "!user2", opened), ("user2", blank),
                                 border=0, sticky="w", width=22)
        style.layout("Explorer.Treeview.Item", [("Treeitem.padding", {"sticky": "nswe", "children": [
            (element, {"side": "left", "sticky": ""}),
            ("Treeitem.image", {"side": "left", "sticky": ""}),
            ("Treeitem.focus", {"side": "left", "sticky": "", "children": [
                ("Treeitem.text", {"side": "left", "sticky": ""})]})]})])
    except tk.TclError:
        pass                                    # keep the theme's own indicator


class LabelChangesDialog(tk.Toplevel):
    """Confirm label changes: each row shows the old Device / Name beside the new Device / Name with a tick box.
    rows = [(value, old_device, old_name, new_device, new_name)].  result = the ticked rows, or None if cancelled."""

    def __init__(self, parent, title, rows, preselect=True, intro=""):
        super().__init__(parent)
        self.withdraw()
        self.transient(parent)
        self.title(title)
        self.configure(bg=DARK_BG)
        self.result = None
        self._rows = list(rows)
        self._checked = [bool(preselect)] * len(self._rows)
        body = tk.Frame(self, bg=DARK_BG, padx=14, pady=12)
        body.pack(fill="both", expand=True)
        count = len(self._rows)
        tk.Label(body, text=intro or (f"{count} change{'s' if count != 1 else ''} found. Click a row (or press Space) "
                                      "to tick or untick it; only the ticked rows are changed."),
                 bg=DARK_BG, fg=TEXT_PRI, font=FONT_UI, justify="left", anchor="w").pack(fill="x", pady=(0, 8))
        table = tk.Frame(body, bg=DARK_BG)
        table.pack(fill="both", expand=True)
        columns = ("tick", "old_device", "old_name", "arrow", "new_device", "new_name")
        style = ttk.Style(self)
        style.configure("Confirm.Treeview", background=PANEL_BG, fieldbackground=PANEL_BG, foreground=TEXT_PRI,
                        rowheight=26, font=FONT_UI, borderwidth=0)
        style.configure("Confirm.Treeview.Heading", background=MID_BG, foreground=TEXT_PRI, font=FONT_HEAD, relief="flat")
        style.map("Confirm.Treeview", background=[("selected", MID_BG)], foreground=[("selected", TEXT_PRI)])
        self._tree = ttk.Treeview(table, columns=columns, show="headings", style="Confirm.Treeview",
                                  height=min(14, max(4, count)), selectmode="browse")
        for key, text, width, anchor in (("tick", "", 34, "center"), ("old_device", "Current Device", 150, "w"),
                                         ("old_name", "Current Name", 200, "w"), ("arrow", "", 30, "center"),
                                         ("new_device", "New Device", 150, "w"), ("new_name", "New Name", 200, "w")):
            self._tree.heading(key, text=text)
            self._tree.column(key, width=width, minwidth=width if key in ("tick", "arrow") else 70, anchor=anchor,
                              stretch=key not in ("tick", "arrow"))
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=self._tree.yview)
        self._tree.configure(yscrollcommand=scrollbar.set)
        self._tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="left", fill="y")
        self._items = []
        for _value, old_device, old_name, new_device, new_name in self._rows:
            self._items.append(self._tree.insert("", "end", values=("", old_device, old_name, "\u2192", new_device, new_name)))
        self._tree.bind("<Button-1>", self._on_click)
        self._tree.bind("<space>", self._on_space)
        buttons = tk.Frame(body, bg=DARK_BG)
        buttons.pack(fill="x", pady=(10, 0))
        for text, command in (("Select All", lambda: self._set_all(True)), ("Select None", lambda: self._set_all(False))):
            tk.Button(buttons, text=text, bg=MID_BG, fg=TEXT_PRI, font=FONT_UI, relief="flat", padx=12, pady=4,
                      cursor="hand2", command=command).pack(side="left", padx=(0, 8))
        self._confirm = tk.Button(buttons, text="", bg=ACCENT, fg=DARK_BG, font=FONT_HEAD, relief="flat", padx=16,
                                  pady=4, cursor="hand2", command=self._ok)
        self._confirm.pack(side="right")
        tk.Button(buttons, text="Cancel", bg=MID_BG, fg=TEXT_PRI, font=FONT_UI, relief="flat", padx=16, pady=4,
                  cursor="hand2", command=self.destroy).pack(side="right", padx=(0, 8))
        self.bind("<Escape>", lambda event: self.destroy())
        self._refresh()
        if self._items:
            self._tree.selection_set(self._items[0])
            self._tree.focus(self._items[0])
        center_over(parent, self)
        self.deiconify()
        self.grab_set()

    def _refresh(self):
        for item, checked in zip(self._items, self._checked):
            self._tree.set(item, "tick", "\u2611" if checked else "\u2610")
        ticked = sum(self._checked)
        self._confirm.configure(text=f"Change {ticked}" if ticked else "Change", state="normal" if ticked else "disabled")

    def _toggle(self, item):
        index = self._items.index(item)
        self._checked[index] = not self._checked[index]
        self._refresh()

    def _on_click(self, event):
        item = self._tree.identify_row(event.y)
        if item and self._tree.identify_region(event.x, event.y) == "cell":
            self._tree.selection_set(item)
            self._toggle(item)
            return "break"

    def _on_space(self, event):
        selection = self._tree.selection()
        if selection:
            self._toggle(selection[0])
        return "break"

    def _set_all(self, state):
        self._checked = [state] * len(self._rows)
        self._refresh()

    def _ok(self):
        self.result = [row for row, checked in zip(self._rows, self._checked) if checked]
        self.destroy()


class RelabelDialog(tk.Toplevel):
    """Re-Label: type a new Device and / or Name.  result = (device, name, also every function with the old Device)
    or None when cancelled; a field left as it was means "no change"."""

    def __init__(self, parent, device, name):
        super().__init__(parent)
        self.withdraw()
        self.transient(parent)
        self.title("Re-Label")
        self.configure(bg=DARK_BG)
        self.resizable(False, False)
        self.result = None
        self._old = (device, name)
        body = tk.Frame(self, bg=DARK_BG, padx=16, pady=12)
        body.pack(fill="both", expand=True)
        tk.Label(body, text="Change the Device and / or Name of this interface value.\n"
                            "The interface and every profile binding that uses it are updated.",
                 bg=DARK_BG, fg=TEXT_PRI, font=FONT_UI, justify="left").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 10))
        self._device_var = tk.StringVar(master=self, value=device)
        self._name_var = tk.StringVar(master=self, value=name)
        for row, (label, variable) in enumerate((("Device", self._device_var), ("Name", self._name_var)), 1):
            tk.Label(body, text=label, bg=DARK_BG, fg=TEXT_PRI, font=FONT_UI).grid(row=row, column=0, sticky="w", padx=(0, 10), pady=3)
            entry = tk.Entry(body, textvariable=variable, width=46, bg=MID_BG, fg=TEXT_PRI, insertbackground=TEXT_PRI,
                             relief="flat", font=FONT_UI)
            entry.grid(row=row, column=1, sticky="ew", pady=3, ipady=2)
            if row == 1:
                entry.focus_set()
                entry.select_range(0, "end")
        self._all_var = tk.BooleanVar(master=self, value=False)
        tk.Checkbutton(body, text="When the Device changes, change it on every function that has the old Device",
                       variable=self._all_var, bg=DARK_BG, fg=TEXT_PRI, selectcolor=MID_BG, activebackground=DARK_BG,
                       activeforeground=TEXT_PRI, font=FONT_UI).grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))
        buttons = tk.Frame(body, bg=DARK_BG)
        buttons.grid(row=4, column=0, columnspan=2, sticky="e", pady=(12, 0))
        tk.Button(buttons, text="Save", bg=ACCENT, fg=DARK_BG, font=FONT_UI, relief="flat", padx=16, pady=4,
                  cursor="hand2", command=self._save).pack(side="left", padx=(0, 8))
        tk.Button(buttons, text="Cancel", bg=MID_BG, fg=TEXT_PRI, font=FONT_UI, relief="flat", padx=16, pady=4,
                  cursor="hand2", command=self.destroy).pack(side="left")
        self.bind("<Escape>", lambda event: self.destroy())
        self.bind("<Return>", lambda event: self._save())
        center_over(parent, self)
        self.deiconify()
        self.grab_set()

    def _save(self):
        device, name = self._device_var.get().strip(), self._name_var.get().strip()
        if not device or not name:
            messagebox.showwarning("Re-Label", "The Device and the Name cannot be empty.", parent=self)
            return
        if (device, name) == self._old:
            self.destroy()
            return
        self.result = (device, name, self._all_var.get())
        self.destroy()


class ProfileExplorerPanel(tk.Frame):
    """The Profile tab: the profile as an expanding tree (top left), the highlighted control's information and
    binding channels (top right) and the interface information of the selected channel (bottom half)."""

    def __init__(self, parent, actions=None):
        super().__init__(parent, bg=PANEL_BG)
        actions = actions or {}
        self._nodes = {}                 # tree item id -> DiagramComponent (or a plain string for a group)
        self._channels = {}              # channel item id -> (row, interface value)
        self._interface = None
        self.header_var = tk.StringVar(master=self, value="Profile > Open Profile (Ctrl+D) loads a Helios profile here.")
        tk.Label(self, textvariable=self.header_var, bg=PANEL_BG, fg=TEXT_SEC, font=FONT_UI, anchor="w",
                 justify="left").pack(fill="x", padx=10, pady=(6, 2))
        toolbar = tk.Frame(self, bg=PANEL_BG)
        toolbar.pack(fill="x", padx=10, pady=(2, 6))
        self.save_button = tk.Button(toolbar, text="Save Both", bg=ACCENT2, fg=DARK_BG, font=FONT_HEAD, relief="flat",
                                     padx=14, pady=3, cursor="hand2", command=actions.get("save_both"))
        self.save_button.pack(side="left")
        tk.Button(toolbar, text="Set to Reference", bg=MID_BG, fg=TEXT_PRI, font=FONT_HEAD, relief="flat", padx=14,
                  pady=3, cursor="hand2", command=actions.get("set_reference")).pack(side="left", padx=(8, 0))
        self.status_var = tk.StringVar(master=self, value="")
        tk.Label(toolbar, textvariable=self.status_var, bg=PANEL_BG, fg=ACCENT2, font=FONT_UI, anchor="w").pack(
            side="left", padx=(14, 0))
        # The tab is a 2 x 2 grid: the explorer top left, the device information top right and the interface
        # information across the whole bottom half (rows and columns share the space equally).
        body = tk.Frame(self, bg=PANEL_BG)
        body.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        body.grid_columnconfigure(0, weight=1, uniform="half", minsize=200)
        body.grid_columnconfigure(1, weight=1, uniform="half", minsize=200)
        body.grid_rowconfigure(0, weight=1, uniform="rows", minsize=150)
        body.grid_rowconfigure(1, weight=1, uniform="rows", minsize=150)
        explorer_frame = tk.Frame(body, bg=PANEL_BG)
        info_frame = tk.Frame(body, bg=PANEL_BG)
        bottom = tk.Frame(body, bg=PANEL_BG)
        explorer_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 6), pady=(0, 6))
        info_frame.grid(row=0, column=1, sticky="nsew", padx=(6, 0), pady=(0, 6))
        bottom.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(6, 0))
        for frame in (explorer_frame, info_frame, bottom):
            frame.grid_propagate(False)
            frame.pack_propagate(False)

        # top left: the tree
        header = tk.Frame(explorer_frame, bg=PANEL_BG)
        header.pack(fill="x", pady=(6, 4))
        tk.Label(header, text="Profile Explorer", bg=PANEL_BG, fg=TEXT_HEAD, font=FONT_HEAD).pack(side="left")
        for text, command in (("Collapse all", self.collapse_all), ("Expand all", self.expand_all)):
            tk.Button(header, text=text, bg=MID_BG, fg=TEXT_PRI, font=FONT_UI, relief="flat", padx=8, pady=1,
                      cursor="hand2", command=command).pack(side="right", padx=(4, 0))
        holder = tk.Frame(explorer_frame, bg=PANEL_BG)
        holder.pack(fill="both", expand=True)
        scrollbar = ttk.Scrollbar(holder, orient="vertical")
        style_explorer_tree(self)
        self.tree = ttk.Treeview(holder, style="Explorer.Treeview", show="tree", selectmode="browse",
                                 yscrollcommand=scrollbar.set)
        scrollbar.configure(command=self.tree.yview)
        self.tree.column("#0", width=300, stretch=True)
        scrollbar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.tag_configure("dependency", foreground=TEXT_SEC)
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        # top right: the highlighted control
        tk.Label(info_frame, text="Device information", bg=PANEL_BG, fg=TEXT_HEAD, font=FONT_HEAD,
                 anchor="w").pack(fill="x", pady=(6, 4))
        info_holder = tk.Frame(info_frame, bg=PANEL_BG)
        info_holder.pack(fill="x")
        info_scrollbar = ttk.Scrollbar(info_holder, orient="vertical")
        self.info_table = ttk.Treeview(info_holder, columns=("field", "value"), show="headings", selectmode="browse",
                                       height=6, yscrollcommand=info_scrollbar.set)
        info_scrollbar.configure(command=self.info_table.yview)
        self.info_table.heading("field", text="", anchor="w")
        self.info_table.heading("value", text="", anchor="w")
        self.info_table.column("field", width=120, stretch=False)
        self.info_table.column("value", width=300, stretch=True)
        info_scrollbar.pack(side="right", fill="y")
        self.info_table.pack(side="left", fill="x", expand=True)
        tk.Label(info_frame, text="Used binding channels", bg=PANEL_BG, fg=TEXT_HEAD, font=FONT_HEAD,
                 anchor="w").pack(fill="x", pady=(8, 4))
        holder = tk.Frame(info_frame, bg=PANEL_BG)
        holder.pack(fill="both", expand=True)
        scrollbar = ttk.Scrollbar(holder, orient="vertical")
        columns = (("binding", "Binding", 80), ("direction", "Direction", 70), ("event", "Event", 130),
                   ("function", "Function / command", 200), ("device", "Device", 110))
        self.channel_table = ttk.Treeview(holder, columns=[column[0] for column in columns], show="headings",
                                          selectmode="browse", yscrollcommand=scrollbar.set)
        scrollbar.configure(command=self.channel_table.yview)
        for column_id, heading, width in columns:
            self.channel_table.heading(column_id, text=heading, anchor="w")
            self.channel_table.column(column_id, width=width, anchor="w", stretch=column_id == "function")
        scrollbar.pack(side="right", fill="y")
        self.channel_table.pack(side="left", fill="both", expand=True)
        self.channel_table.bind("<<TreeviewSelect>>", self._on_channel_select)

        # bottom half: the interface side of the selected channel
        self.interface_title_var = tk.StringVar(master=self, value="Interface information")
        title_row = tk.Frame(bottom, bg=PANEL_BG)
        title_row.pack(fill="x", pady=(6, 4))
        tk.Label(title_row, textvariable=self.interface_title_var, bg=PANEL_BG, fg=TEXT_HEAD, font=FONT_HEAD,
                 anchor="w").pack(side="left")
        for text, key in (("Re-Label", "relabel"), ("Default", "default")):
            tk.Button(title_row, text=text, bg=MID_BG, fg=TEXT_PRI, font=FONT_UI, relief="flat", padx=12, pady=1,
                      cursor="hand2", command=actions.get(key)).pack(side="left", padx=(10, 0))
        holder = tk.Frame(bottom, bg=PANEL_BG)
        holder.pack(fill="both", expand=True)
        scrollbar = ttk.Scrollbar(holder, orient="vertical")
        self.interface_table = ttk.Treeview(holder, columns=("field", "value"), show="headings", selectmode="browse",
                                            yscrollcommand=scrollbar.set)
        scrollbar.configure(command=self.interface_table.yview)
        self.interface_table.heading("field", text="Field", anchor="w")
        self.interface_table.heading("value", text="Value", anchor="w")
        self.interface_table.column("field", width=240, stretch=False)
        self.interface_table.column("value", width=600, stretch=True)
        scrollbar.pack(side="right", fill="y")
        self.interface_table.pack(side="left", fill="both", expand=True)

    # ---- loading
    def _add_node(self, parent_item, node):
        """Add a monitor, container or control to the tree, then its sorted children and its binding channels."""
        item = self.tree.insert(parent_item, "end", text=node.name or "(no name)", open=bool(node.children))
        self._nodes[item] = node
        for child in sorted(node.children, key=lambda control: (control.name or "").lower()):
            self._add_node(item, child)
        for row, value in explorer_channels(node):
            self._add_dependency(item, node, row, value)

    @staticmethod
    def _dependency_label(row):
        """The text of a binding channel's branch, e.g. "Input · Set Physical State ← RWR › ALR-67 BIT"."""
        binding_type, direction, event, function_name, category = row[2], row[3], row[4], row[5], row[6]
        arrow = "\u2190" if direction == "Input" else "\u2192"
        if binding_type == "Internal":
            target = function_name or ""
        else:
            target = f"{category} \u203a {function_name}" if category else (function_name or "")
        return f"{direction} \u00b7 {event or ''} {arrow} {target}".replace("  ", " ")

    def _add_dependency(self, parent_item, node, row, value):
        """A binding channel of a control as a branch: what it depends on, with the interface function's
        numbers beneath it."""
        item = self.tree.insert(parent_item, "end", text=self._dependency_label(row), tags=("dependency",))
        self._nodes[item] = ("Channel", node, row, value)
        if row[2] == "Internal" or value is None:
            return
        helios_type = value["function"].get("heliosType", "")
        argument, device_number, command_number = diagram_function_numbers(value)
        details = [("Interface type", TAB_LABELS.get(helios_type, helios_type)), ("Argument #", argument),
                   ("Device #", device_number), ("Command #", command_number)]
        for field, text in details:
            if text not in (None, ""):
                detail = self.tree.insert(item, "end", text=f"{field}: {text}", tags=("dependency",))
                self._nodes[detail] = ("Channel", node, row, value)

    def _item_for_path(self, path):
        """The tree item of the component at `path`, or None."""
        return next((item for item, node in self._nodes.items()
                     if isinstance(node, DiagramComponent) and node.path_names() == path), None)

    def show_profile(self, profile_name, monitors, profile_interfaces, interface, note=""):
        """Fill the tree from a profile whose binding rows were built against `interface`."""
        selected_path = self.selected_path()
        self._interface = interface
        self.tree.delete(*self.tree.get_children())
        self._nodes = {}
        monitors_item = self.tree.insert("", "end", text="Monitors", open=True)
        self._nodes[monitors_item] = "Monitors"
        for monitor in monitors:                       # Monitor 1, 2, 3 in order; controls A to Z below them
            self._add_node(monitors_item, monitor)
        bound = sum(1 for node in self._nodes.values() if isinstance(node, DiagramComponent) and node.interface_bound)
        self.header_var.set(f"Profile: {profile_name}    Interface file: {interface.file_name}"
                            + (f"  {note}" if note else "") + f"    {bound} control{'s' if bound != 1 else ''} bound to it")
        target = (self._item_for_path(selected_path) if selected_path else None) or monitors_item
        self.tree.selection_set(target)
        self.tree.focus(target)
        self.tree.see(target)
        self._on_tree_select()

    def selected_channel(self):
        """(row, interface value) of the binding channel selected in the device information, or None."""
        selection = self.channel_table.selection()
        return self._channels.get(selection[0]) if selection else None

    def selected_path(self):
        selection = self.tree.selection()
        node = self._nodes.get(selection[0]) if selection else None
        if isinstance(node, tuple) and node[0] == "Channel":
            node = node[1]
        return node.path_names() if isinstance(node, DiagramComponent) else None

    def expand_all(self):
        def walk(item):
            self.tree.item(item, open=True)
            for child in self.tree.get_children(item):
                walk(child)
        for item in self.tree.get_children():
            walk(item)

    def collapse_all(self):
        def walk(item):
            self.tree.item(item, open=False)
            for child in self.tree.get_children(item):
                walk(child)
        for item in self.tree.get_children():
            walk(item)
            self.tree.item(item, open=True)

    # ---- selection
    @staticmethod
    def _fill(table, rows):
        table.delete(*table.get_children())
        for field, text in rows:
            table.insert("", "end", values=(field, text))

    def _show_component(self, node, wanted_row):
        """Fill the device information and the channel table for a control; True when a channel was selected."""
        info = explorer_node_info(node)
        channels = explorer_channels(node)
        info += [("Binding channels", str(len(channels)) if channels else "None"),
                 ("Bound to interface", "Yes" if node.interface_bound else "No")]
        self._fill(self.info_table, info)
        first = chosen = None
        for row, value in channels:
            item = self.channel_table.insert("", "end", values=[text_or_blank(text) for text in row[2:7]])
            self._channels[item] = (row, value)
            first = first or item
            if chosen is None and row == wanted_row:
                chosen = item
        if first:
            self.channel_table.selection_set(chosen or first)
        return bool(first)

    def _on_tree_select(self, _event=None):
        selection = self.tree.selection()
        node = self._nodes.get(selection[0]) if selection else None
        wanted_row = None
        if isinstance(node, tuple):                    # a dependency: show its control, pick the channel
            wanted_row, node = node[2], node[1]
        self.channel_table.delete(*self.channel_table.get_children())
        self._channels = {}
        if isinstance(node, DiagramComponent):
            if self._show_component(node, wanted_row):
                return
        elif isinstance(node, str):
            self._fill(self.info_table, [("Group", node)])
        self.interface_title_var.set("Interface information")
        self._fill(self.interface_table, [])

    def _on_channel_select(self, _event=None):
        selection = self.channel_table.selection()
        entry = self._channels.get(selection[0]) if selection else None
        if entry is None:
            self.interface_title_var.set("Interface information")
            self._fill(self.interface_table, [])
            return
        row, value = entry
        self.interface_title_var.set(
            f"Interface information \u2014 {row[3] or ''} {row[5] or ''}".rstrip() if row[5] else "Interface information")
        self._fill(self.interface_table, explorer_interface_info(row, value, self._interface))


class UnboundDevicesDialog(tk.Toplevel):
    """Profile > Check Bindings result: the devices with no binding, each with its pathway.
    With confirm=True (while packaging) the buttons are Accept and Cancel and `accepted`
    tells which was used; Cancel (or Escape / closing the window) means "leave this profile out"."""

    def __init__(self, parent, profile_path, unbound, confirm=False):
        super().__init__(parent)
        self.accepted = not confirm
        self.title("Check Bindings")
        self.configure(bg=PANEL_BG)
        self.transient(parent)
        content = tk.Frame(self, bg=PANEL_BG, padx=14, pady=12)
        content.pack(fill="both", expand=True)
        count = len(unbound)
        heading = (f"{count} device{'' if count == 1 else 's'} without a binding in "
                   f"{os.path.basename(profile_path)}" if count else
                   f"Every device in {os.path.basename(profile_path)} has a binding.")
        tk.Label(content, text=heading, bg=PANEL_BG, fg=TEXT_PRI, font=FONT_HEAD, anchor="w").pack(fill="x", pady=(0, 8))
        table_frame = tk.Frame(content, bg=PANEL_BG)
        table_frame.pack(fill="both", expand=True)
        view = ttk.Treeview(table_frame, columns=("device", "type", "path"), show="headings", height=16)
        for column, text, width in (("device", "Device", 200), ("type", "Type", 200), ("path", "Pathway", 520)):
            view.heading(column, text=text, anchor=tk.W)
            view.column(column, width=width, anchor=tk.W, stretch=False)    # fixed widths: the table scrolls sideways
        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=view.yview)
        scroll_x = ttk.Scrollbar(table_frame, orient="horizontal", command=view.xview)
        view.configure(yscrollcommand=scroll.set, xscrollcommand=scroll_x.set)
        scroll.pack(side="right", fill="y")
        scroll_x.pack(side="bottom", fill="x")
        view.pack(side="left", fill="both", expand=True)
        # a pathway longer than its column is still reachable: size the column to the longest one
        longest = max((len(row[2]) for row in unbound), default=0)
        view.column("path", width=max(520, longest * 8))
        for row in unbound:
            view.insert("", tk.END, values=row)
        button_row = tk.Frame(content, bg=PANEL_BG)
        button_row.pack(anchor="w", pady=(10, 0))
        if confirm:
            tk.Button(button_row, text="Accept", bg=ACCENT, fg=DARK_BG, font=FONT_HEAD, relief="flat", padx=14,
                      pady=5, cursor="hand2", command=self.accept).pack(side="left")
            tk.Button(button_row, text="Cancel", bg=MID_BG, fg=TEXT_PRI, font=FONT_HEAD, relief="flat", padx=14,
                      pady=5, cursor="hand2", command=self.destroy).pack(side="left", padx=(8, 0))
        else:
            tk.Button(button_row, text="Close", bg=ACCENT, fg=DARK_BG, font=FONT_HEAD, relief="flat", padx=14,
                      pady=5, cursor="hand2", command=self.destroy).pack(side="left")
        self.bind("<Escape>", lambda _event: self.destroy())
        center_over(parent.master if parent.master is not None else parent, self)   # middle of the main window

    def accept(self):
        """Accept button (packaging): keep the profile in the package and close."""
        self.accepted = True
        self.destroy()


class PackageDialog(tk.Toplevel):
    """Profile > Package: pick the image folder (required), the profile(s) (required) and an
    interface file (optional), fill in the manifest fields - with one Description per profile;
    the Installer Template row loads them from an existing manifest file -
    and save the package as <Aircraft>.helios16 in Documents\\Helios\\Interface Editor\\Profile Exports (see
    write_package_archive)."""

    MANIFEST_FIELDS = (("aircraft", "Aircraft"), ("version", "Version"), ("authors", "Authors (comma-sep)"),
                       ("minimum_version", "Minimum Version"))

    def __init__(self, parent, default_aircraft=""):
        """Build the dialog: the file rows (Images, Profile(s), Interface, Installer Template), the manifest
        fields, the Description rows (rebuilt whenever the profiles change) and the Package /
        Cancel buttons; the dialog opens in the middle of the parent window.  default_aircraft pre-fills the Aircraft field."""
        super().__init__(parent)
        self.withdraw()                          # shown once it is built and placed (no jump)
        self.transient(parent)
        self.title("Package")
        self.configure(bg=DARK_BG)
        self.resizable(True, False)
        self.image_folder = ""
        self.profile_paths = []
        self.interface_path = ""
        self.extra_file_paths = []               # optional additional files (Additional File(s) row)
        self.description_variables = []          # one per profile, same order as profile_paths
        self.loaded_descriptions = []            # from a loaded manifest: defaults for the Description rows

        outer = tk.Frame(self, bg=DARK_BG)
        outer.pack(fill="both", expand=True, padx=18, pady=16)
        outer.columnconfigure(1, weight=1)
        tk.Label(outer, text="Package", bg=DARK_BG, fg=ACCENT, font=FONT_TITLE).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))

        self.chosen_text_variables = {}
        file_rows = (("images", "Images:", "required", self.choose_image_folder),
                     ("profiles", "Profile(s):", "required", self.choose_profiles),
                     ("interface", "Interface:", "optional", self.choose_interface),
                     ("extra_files", "Additional File(s):", "optional", self.choose_extra_files),
                     ("manifest", "Installer Template:", "optional - loads the fields below", self.choose_manifest))
        for row_number, (row_key, row_label, row_note, choose_command) in enumerate(file_rows, start=1):
            tk.Label(outer, text=row_label, bg=DARK_BG, fg=TEXT_PRI, font=FONT_UI).grid(
                row=row_number, column=0, sticky="nw", pady=3)
            chosen_text = tk.StringVar(value=f"({row_note})")
            self.chosen_text_variables[row_key] = chosen_text
            tk.Label(outer, textvariable=chosen_text, bg=DARK_BG, fg=TEXT_SEC, font=FONT_UI, justify="left",
                     anchor="w", wraplength=520).grid(row=row_number, column=1, sticky="ew", padx=8, pady=3)
            button_cell = tk.Frame(outer, bg=DARK_BG)
            button_cell.grid(row=row_number, column=2, sticky="ne", pady=3)
            tk.Button(button_cell, text="Select…", bg=MID_BG, fg=TEXT_PRI, font=FONT_UI, relief="flat", padx=10,
                      cursor="hand2", command=choose_command).pack(side="left")
            if row_key == "extra_files":
                tk.Button(button_cell, text="Clear", bg=MID_BG, fg=TEXT_SEC, font=FONT_UI, relief="flat", padx=8,
                          cursor="hand2", command=self.clear_extra_files).pack(side="left", padx=(4, 0))

        self.field_variables = {}
        first_field_row = len(file_rows) + 1
        for row_number, (field_key, field_label) in enumerate(self.MANIFEST_FIELDS, start=first_field_row):
            self.field_variables[field_key] = tk.StringVar(value=default_aircraft if field_key == "aircraft" else "")
            self.add_entry_row(outer, row_number, field_label, self.field_variables[field_key])
        self.description_frame = tk.Frame(outer, bg=DARK_BG)
        self.description_frame.grid(row=first_field_row + len(self.MANIFEST_FIELDS), column=0, columnspan=3, sticky="ew")
        self.description_frame.columnconfigure(1, weight=1)
        self.rebuild_description_rows()

        button_row = tk.Frame(self, bg=DARK_BG)
        button_row.pack(fill="x", padx=18, pady=(0, 14))
        self.package_button = tk.Button(button_row, text="📦  Package", bg=ACCENT, fg=DARK_BG, font=FONT_HEAD,
                                        relief="flat", padx=16, pady=6, cursor="hand2", command=self.build_package)
        self.package_button.pack(side="left")
        tk.Button(button_row, text="Cancel", bg=MID_BG, fg=TEXT_PRI, font=FONT_UI, relief="flat", padx=16, pady=6,
                  cursor="hand2", command=self.destroy).pack(side="left", padx=(8, 0))
        # progress of the zipping: shown (below the buttons) only while a package is being built
        self.progress_row = tk.Frame(self, bg=DARK_BG)
        self.progress_text = tk.StringVar(value="")
        tk.Label(self.progress_row, textvariable=self.progress_text, bg=DARK_BG, fg=TEXT_SEC, font=FONT_UI,
                 anchor="w").pack(fill="x")
        self.progress_bar = ttk.Progressbar(self.progress_row, orient="horizontal", mode="determinate")
        self.progress_bar.pack(fill="x", pady=(4, 0))
        self.bind("<Escape>", lambda event: self.destroy())
        center_over(parent, self)                # opens in the middle of the editor window
        self.show_in_front()

    def show_progress(self, zipped_count, file_count):
        """Progress of the zipping (called by zip_folder after every file): set the bar and its
        "Zipping n of m files" text and redraw them."""
        self.progress_bar.configure(maximum=max(file_count, 1), value=zipped_count)
        self.progress_text.set(f"Zipping {zipped_count} of {file_count} files…")
        self.update_idletasks()

    def set_packaging(self, is_packaging):
        """Start / end of a build: show the progress row (reset, "Gathering the files") and
        disable the Package button while packaging; hide the row and enable the button after."""
        if is_packaging:
            self.progress_bar.configure(maximum=1, value=0)
            self.progress_text.set("Gathering the files…")
            self.progress_row.pack(fill="x", padx=18, pady=(0, 14))
        else:
            self.progress_row.pack_forget()
        self.package_button.configure(state="disabled" if is_packaging else "normal")
        self.config(cursor="watch" if is_packaging else "")
        self.update_idletasks()

    def show_in_front(self):
        """Bring the dialog to the front and give it the keyboard.  It is made modal only once it
        is on screen, and stays usable (not modal) when the window system refuses that - so
        the dialog always appears, whatever the main window has or has not loaded."""
        self.deiconify()
        self.lift()
        try:
            self.wait_visibility()
            self.grab_set()
        except tk.TclError:
            pass
        self.focus_set()

    @staticmethod
    def add_entry_row(parent_frame, row_number, label_text, text_variable):
        """One labelled entry field on row_number of parent_frame's grid."""
        tk.Label(parent_frame, text=label_text, bg=DARK_BG, fg=TEXT_PRI, font=FONT_UI, justify="left").grid(
            row=row_number, column=0, sticky="w", pady=3)
        tk.Entry(parent_frame, textvariable=text_variable, bg=MID_BG, fg=TEXT_PRI, insertbackground=TEXT_PRI,
                 relief="flat", font=FONT_UI, width=60).grid(row=row_number, column=1, columnspan=2, sticky="ew",
                                                             padx=(8, 0), pady=3)

    def rebuild_description_rows(self):
        """Show one Description field per chosen profile (a single one before any profile is
        chosen), keeping the text already in each field; a field that is new or empty gets the
        description a loaded manifest has for that position."""
        typed_texts = [variable.get() for variable in self.description_variables]
        typed_texts += [""] * (len(self.loaded_descriptions) - len(typed_texts))
        typed_texts = [typed_text or loaded_text for typed_text, loaded_text in
                       zip(typed_texts, self.loaded_descriptions + [""] * len(typed_texts))]
        for row_widget in self.description_frame.winfo_children():
            row_widget.destroy()
        self.description_variables = []
        for position, profile_path in enumerate(self.profile_paths or [""]):
            description = tk.StringVar(value=typed_texts[position] if position < len(typed_texts) else "")
            self.description_variables.append(description)
            label_text = "Description" + (f"\n{os.path.basename(profile_path)}" if len(self.profile_paths) > 1 else "")
            self.add_entry_row(self.description_frame, position, label_text, description)

    def choose_image_folder(self):
        r"""Images row: pick the folder of the profile images (the picker starts in
        Documents\Helios\Images) and show where it goes in the package."""
        chosen_folder = filedialog.askdirectory(title="Select the folder of the profile images", mustexist=True,
                                                parent=self, initialdir=default_image_folder())
        if chosen_folder:
            self.image_folder = os.path.normpath(chosen_folder)
            self.chosen_text_variables["images"].set(
                f"{self.image_folder}\n→ {os.path.join(*package_image_folder_names(self.image_folder))}")

    def choose_profiles(self):
        r"""Profile(s) row: pick one or more profiles (the picker starts in
        Documents\Helios\Profiles) and give each its own Description field."""
        chosen_paths = filedialog.askopenfilenames(title="Select the profile(s)", filetypes=PROFILE_FILE_TYPES,
                                                   parent=self, initialdir=default_profile_folder())
        if chosen_paths:
            self.profile_paths = [os.path.normpath(chosen_path) for chosen_path in chosen_paths]
            self.chosen_text_variables["profiles"].set("\n".join(self.profile_paths))
            self.rebuild_description_rows()
            self.check_profile_bindings()

    def check_profile_bindings(self):
        """Check Bindings (find_unbound_devices) runs automatically for every profile just chosen;
        a profile with devices that have no binding gets its list shown with Accept (keep the
        profile) and Cancel (leave it out of the package)."""
        kept_paths = []
        for profile_path in self.profile_paths:
            try:
                unbound = find_unbound_devices(read_profile_text(profile_path))
            except (OSError, ValueError) as file_error:
                messagebox.showwarning("Check Bindings",
                                       f"Could not check {os.path.basename(profile_path)}:\n{file_error}", parent=self)
                kept_paths.append(profile_path)
                continue
            if unbound:
                dialog = UnboundDevicesDialog(self, profile_path, unbound, confirm=True)
                self.wait_window(dialog)
                if not dialog.accepted:
                    continue
            kept_paths.append(profile_path)
        if kept_paths != self.profile_paths:
            self.profile_paths = kept_paths
            self.chosen_text_variables["profiles"].set("\n".join(kept_paths) if kept_paths else "(required)")
            self.rebuild_description_rows()

    def choose_interface(self):
        r"""Interface row: pick the interface JSON file (the picker starts in
        Documents\Helios\Interfaces\HeliosInterfaces); the .lua of the same name beside it is
        taken along.  Shows the files and where they go in the package."""
        chosen_path = filedialog.askopenfilename(title="Select the interface file", filetypes=JSON_FILE_TYPES,
                                                 parent=self, initialdir=default_interface_folder())
        if chosen_path:
            self.interface_path = os.path.normpath(chosen_path)
            self.chosen_text_variables["interface"].set(
                "\n".join(interface_files_to_package(self.interface_path))
                + f"\n→ {os.path.join(*package_interface_folder_names(self.interface_path))}")

    def choose_extra_files(self):
        r"""Additional File(s) row (optional): navigate to and pick one or more files (the picker
        starts in Documents\Helios); each is added to the package under its own path below
        Documents\Helios.  Pick again to add more files, Clear to start over."""
        chosen_paths = filedialog.askopenfilenames(title="Select the additional file(s)", parent=self,
                                                   initialdir=os.path.join(documents_folder(), PACKAGE_ROOT_FOLDER_NAME)
                                                   if os.path.isdir(os.path.join(documents_folder(), PACKAGE_ROOT_FOLDER_NAME))
                                                   else documents_folder())
        for chosen_path in chosen_paths:
            chosen_path = os.path.normpath(chosen_path)
            if chosen_path not in self.extra_file_paths:
                self.extra_file_paths.append(chosen_path)
        self.show_extra_files()

    def clear_extra_files(self):
        """Clear button of the Additional File(s) row: forget the chosen files."""
        self.extra_file_paths = []
        self.show_extra_files()

    def show_extra_files(self):
        """Show each additional file with the package folder it goes to."""
        if not self.extra_file_paths:
            self.chosen_text_variables["extra_files"].set("(optional)")
            return
        self.chosen_text_variables["extra_files"].set("\n".join(
            f"{file_path}\n→ {os.path.join(*package_extra_file_folder_names(file_path))}"
            for file_path in self.extra_file_paths))

    def choose_manifest(self):
        r"""Installer Template row: pick a manifest JSON file (the picker starts in Documents\Helios\Interface Editor\Profile Exports)
        and fill the inputs below from it: Aircraft, Version, Authors, Minimum Version
        and the Descriptions (first description to the first profile, and so on; descriptions
        beyond the profiles chosen so far are kept for profiles chosen later)."""
        chosen_path = filedialog.askopenfilename(title="Select the installer template (Profile16) file",
                                                 filetypes=JSON_FILE_TYPES, parent=self,
                                                 initialdir=default_export_folder() or documents_folder())
        if not chosen_path:
            return
        try:
            field_texts, descriptions = read_package_manifest(chosen_path)
        except (OSError, ValueError) as read_error:
            messagebox.showerror("Package", f"Could not load the file:\n{read_error}", parent=self)
            return
        self.chosen_text_variables["manifest"].set(os.path.normpath(chosen_path))
        for field_key, field_text in field_texts.items():
            self.field_variables[field_key].set(field_text)
        self.loaded_descriptions = descriptions
        for variable in self.description_variables:              # the loaded descriptions replace typed ones
            variable.set("")
        self.rebuild_description_rows()

    def _replace_declined(self, archive_path):
        """True when the package already exists and the user does not want it replaced."""
        return os.path.exists(archive_path) and not messagebox.askyesno(
            "Package", f"This package already exists:\n{archive_path}\n\nReplace it?", parent=self)

    def _write_archive(self, archive_path, manifest, image_plan):
        """Zip the package; returns the number of files, or None (with a message) when it could not be built."""
        self.set_packaging(True)
        try:
            return write_package_archive(archive_path, self.image_folder, self.profile_paths,
                                         self.interface_path, manifest, self.show_progress,
                                         extra_file_paths=self.extra_file_paths,
                                         allowed_png_files=image_plan["allowed"])
        except (OSError, shutil.Error) as file_error:
            self.set_packaging(False)
            messagebox.showerror("Package", f"Could not build the package:\n{file_error}", parent=self)
            return None

    def build_package(self):
        r"""Package button: check what is required (Images, Profile(s) and the Aircraft, which
        names the package), then build the package, zip it and save it as <Aircraft>.helios16 in
        Documents\Helios\Interface Editor\Profile Exports, and say where it is.  The profiles go through Monitor Removal
        without a message of their own; a progress bar follows the zipping."""
        fields = {field_key: variable.get() for field_key, variable in self.field_variables.items()}
        folder_name = package_folder_name(fields["aircraft"])
        if not self._required_package_fields_given(folder_name):
            return
        export_folder = default_export_folder()
        if export_folder is None:
            messagebox.showerror("Package", "The Helios Profile Exports folder could not be created.", parent=self)
            return
        descriptions = [variable.get() for variable in self.description_variables]
        archive_path = os.path.join(export_folder, folder_name + PACKAGE_ARCHIVE_EXTENSION)
        if self._replace_declined(archive_path):
            return
        manifest = build_package_manifest(fields["aircraft"], fields["version"], fields["authors"],
                                          fields["minimum_version"], self.profile_paths, descriptions)
        image_plan = self._plan_images_to_package()
        if image_plan is None:
            return
        file_count = self._write_archive(archive_path, manifest, image_plan)
        if file_count is None:
            return
        messagebox.showinfo("Package", f"Packaged {file_count} files.{self._package_notes(image_plan)}"
                                       f"\n\nSaved:\n{archive_path}", parent=self)
        if image_plan["allowed"] is not None and image_plan["left_out_paths"]:
            LeftOutImagesDialog(self, image_plan["left_out_paths"])
        self.destroy()

    def _required_package_fields_given(self, folder_name) -> bool:
        """Tell the person which required inputs (Images, Profile(s), Aircraft) are missing."""
        missing_rows = [row_label for row_label, is_given in (("Images", self.image_folder),
                                                              ("Profile(s)", self.profile_paths),
                                                              ("Aircraft (it names the package)", folder_name))
                        if not is_given]
        if missing_rows:
            messagebox.showerror("Package", "Fill these in first:\n\n" + "\n".join(missing_rows), parent=self)
        return not missing_rows

    def _plan_images_to_package(self):
        """Only the images the profiles refer to are packaged; an image a profile names that is
        not in the image folder pauses the packaging.  Returns the analyze_package_images result,
        or None when the person stopped the packaging (or the images could not be read)."""
        self.config(cursor="watch")
        self.update_idletasks()
        try:
            image_plan = analyze_package_images(self.image_folder, self.profile_paths)
        except OSError as file_error:
            self.config(cursor="")
            messagebox.showerror("Package", f"Could not read the images:\n{file_error}", parent=self)
            return None
        self.config(cursor="")
        if image_plan["missing"]:
            missing_dialog = MissingImagesDialog(self, image_plan["missing"])
            self.wait_window(missing_dialog)
            if not missing_dialog.result:
                return None
        return image_plan

    @staticmethod
    def _package_notes(image_plan) -> str:
        """The lines added to the 'Packaged N files' message about images left out or unreadable profiles."""
        notes = ""
        if image_plan["allowed"] is not None:
            notes += f"\n\n{image_plan['left_out']} .png image(s) not used by the profile were left out."
        if image_plan["unreadable"]:
            notes += ("\n\nCould not read: "
                      + ", ".join(os.path.basename(path) for path in image_plan["unreadable"])
                      + "\nAll images were packaged.")
        return notes


class ProfileTab:
    """The Profile tab and the Profile menu: new / open / save profile, the Profile Explorer, relabelling, packaging, Monitor Removal and Check Bindings."""

    def _build_profile_tab(self):
        """Build the Profile tab: the Profile Explorer."""
        # ---- Profile: the Profile Explorer (expanding tree, device information, interface information).
        self._profile_frame = tk.Frame(self._main_notebook, bg=PANEL_BG)
        self._main_notebook.add(self._profile_frame, text=PROFILE_TAB_LABEL)
        self._profile_panel = ProfileExplorerPanel(self._profile_frame, {
            "save_both": self._explorer_save_both, "set_reference": self._explorer_set_reference,
            "relabel": self._explorer_relabel, "default": self._explorer_default})
        self._profile_panel.pack(fill="both", expand=True)
        if getattr(self, "_explorer_profile_path", None):
            self._load_profile_explorer(self._explorer_profile_path, select_tab=False, quiet=True)


    # ---- Profile menu
    def _profile_new(self):
        """Profile > New: ask for an aircraft folder, save and close the interface and the
        reference table that are open (_save_and_close_current_work; New stops when a save is
        cancelled), start a new interface with the folder's name as its Module, and generate
        the reference table from the folder.  Saving the new interface then suggests
        "DCS.<Module>.hif.json"."""
        panel = self._command_table_panel
        if panel is None:
            return
        chosen_folder = panel.ask_generation_folder()
        if not chosen_folder or not self._save_and_close_current_work():
            return
        if self._current_file or self._data.get("functions"):   # closing left another document in front
            self._new()
        self._header_vars["module"].set(chosen_folder_name(chosen_folder))
        self._sync_header_to_data()
        self._select_tab_by_label(COMMAND_TABLE_TAB_LABEL)
        panel.generate_table_from_chosen_folder(chosen_folder)

    def _save_and_close_current_work(self):
        """Save the active interface (when it has unsaved changes; Save As when it has no file)
        and the reference table (likewise), then close both: the interface's document tab is
        closed and the Reference tab is emptied.  Returns False - closing nothing - when a
        save was cancelled or failed, so no work is lost."""
        panel = self._command_table_panel
        if not self._ask_save_interface():
            return False
        if panel is not None and not panel.save_and_close_table():
            return False
        self._mark_clean()          # saved, or the user chose not to save: closes without asking again
        self._close_document(self._documents[self._active_document_index])
        return True

    def _profile_reset(self):
        """Profile > Reset (Ctrl+R): close every loaded file and clear all data - the open
        interfaces (JSON Controls), both reference tables with their Source / Viewport / Mismatched
        lists (Reference Data) and the Argument Logger (Aircraft Data).  Asks first, because
        unsaved changes are lost."""
        if not messagebox.askyesno(
                "Reset",
                "Reset closes every loaded file and clears all data from the JSON Controls, "
                "Reference Data and Aircraft Data tabs.\n\nUnsaved changes are lost. Continue?",
                parent=self):
            return
        for dialog_name in ("_change_device_dialog", "_package_dialog"):
            dialog = getattr(self, dialog_name, None)
            if dialog is not None and dialog.winfo_exists():
                dialog.destroy()
        for reference_panel in (self._command_table_panel, self._old_reference_panel):
            if reference_panel is not None and reference_panel.winfo_exists():
                reference_panel.close_table()
                reference_panel.loaded_file_contents = None
        self._capture_active_document()
        self._documents.clear()
        self._reset_to_new_profile()
        self._mark_clean()
        self._documents.append(self._make_document_record(replace_on_open=True))
        self._active_document_index = 0
        self._restore_document(0)
        self._render_document_tabs()
        self._argument_logger.reset_all()
        self._refresh_all()
        self.schedule_reference_comparison()

    def _profile_edit(self):
        """Profile > Open (Ctrl+O): the interface's Open first, then the reference table's Load.  The
        values of the opened interface file are shown as they are in the file."""
        if self._open():
            self._run_table_action("load_table")

    def _profile_save(self):
        """Profile > Save: save the interface file, then the reference table (to its file, or
        through Save As when it has none).  An empty table that has no file is not saved, and
        a table that has not changed since it was last saved (or loaded) is not written again:
        then only the interface file is saved."""
        self._save()
        panel = self._command_table_panel
        if panel is None or not (panel.current_file_path or panel.table_view.get_children()):
            return
        if panel.table_unchanged_since_save():
            return
        panel.save_table()

    def _profile_open_profile(self):
        """Profile > Open Profile (Ctrl+D): ask for a Helios profile only, then show it in the Profile tab
        (the interface information comes from the open interface, or from the interface file found by name)."""
        initial_path = str(getattr(self, "editor_settings", {}).get("diagram_profile_path", ""))
        initial_folder = os.path.dirname(initial_path) if os.path.isfile(initial_path) else default_profile_folder()
        profile_path = filedialog.askopenfilename(parent=self, title="Open Profile", initialdir=initial_folder,
                                                  filetypes=PROFILE_FILE_TYPES)
        if not profile_path:
            return
        if getattr(self, "_explorer_profile_dirty", False) and not messagebox.askyesno(
                "Open Profile", "The profile in the Profile tab has changes that are not saved.\n\n"
                "Open another profile and lose them?", parent=self):
            return
        if self._load_profile_explorer(profile_path, reread=True):
            self.save_editor_setting("diagram_profile_path", profile_path)

    def _active_interface_candidates(self):
        """[(DiagramInterface, "active interface")] for the interface open in the editor, or [] when there is none."""
        data = getattr(self, "_data", None)
        if not (isinstance(data, dict) and data.get("functions")):
            return []
        file_name = (os.path.basename(self._current_file) if getattr(self, "_current_file", None)
                     else f"{data.get('name') or 'interface'} (not saved yet)")
        try:
            return [(diagram_interface_from_json(data, file_name), "active interface")]
        except ValueError:
            return []

    @staticmethod
    def _found_interface_candidates(profile_path, profile_interfaces):
        """The interface files named after the profile's interfaces, next to the profile or in the interfaces folder."""
        folders = [(os.path.dirname(profile_path), "found next to the profile")]
        interface_folder = default_interface_folder()
        if interface_folder:
            folders.append((interface_folder, "found in the interfaces folder"))
        candidates = []
        for type_identifier, _name in profile_interfaces:
            if not type_identifier or type_identifier.startswith("Helios.Base."):
                continue
            for folder, note in folders:
                for suffix in (".hif.json", ".json"):
                    path = os.path.join(folder, type_identifier + suffix)
                    if os.path.isfile(path):
                        try:
                            candidates.append((load_diagram_interface(path), note))
                        except (OSError, ValueError):
                            pass
        return candidates

    def _explorer_interface_candidates(self, profile_path, profile_interfaces):
        """The interface the Profile tab analyses the profile against: the active interface (the one open in the
        editor).  Only when none is open, <interface type>.hif.json next to the profile or in the interfaces folder."""
        return self._active_interface_candidates() or self._found_interface_candidates(profile_path, profile_interfaces)

    def _explorer_profile_text_for(self, profile_path, reread):
        """The text of the profile the tab works on: read from the file when it is opened (or reread), else the
        text the tab already holds, so relabelled names stay until Save Both."""
        if (reread or getattr(self, "_explorer_profile_text", None) is None
                or profile_path != getattr(self, "_explorer_profile_path", None)):
            self._explorer_profile_text, self._explorer_profile_encoding = read_profile_text_and_encoding(profile_path)
            self._explorer_profile_dirty = False
        return self._explorer_profile_text

    @staticmethod
    def _best_interface_analysis(profile_text, candidates):
        """(monitors, profile interfaces, interface, note) for the candidate interface that most bindings connect to."""
        candidates = candidates or [(DiagramInterface("(no interface file)", "", [], names_known=False), "")]
        best = None
        for interface, note in candidates:
            monitors, profile_interfaces, bindings = read_diagram_profile(profile_text)
            count, _used = build_component_rows(monitors, profile_interfaces, bindings, interface)
            if best is None or count > best[0]:
                best = (count, monitors, profile_interfaces, interface, note)
        return best[1:]

    def _load_profile_explorer(self, profile_path, select_tab=True, quiet=False, reread=False):
        """Show a profile in the Profile tab; True when it was shown."""
        try:
            profile_text = self._explorer_profile_text_for(profile_path, reread)
            profile_interfaces = read_diagram_profile(profile_text)[1]
        except (OSError, ValueError) as error:
            if not quiet:
                messagebox.showerror("Open Profile", f"Could not read the profile:\n{error}", parent=self)
            return False
        candidates = self._explorer_interface_candidates(profile_path, profile_interfaces)
        monitors, profile_interfaces, interface, note = self._best_interface_analysis(profile_text, candidates)
        self._explorer_profile_path = profile_path
        self._explorer_interface, self._explorer_interface_note = interface, note
        self._explorer_profile_interfaces = profile_interfaces
        profile_name = os.path.splitext(os.path.basename(profile_path))[0]
        notes = [f"({note})"] if note else []
        if self._explorer_profile_dirty:
            notes.append("\u25cf profile changed, not saved yet")
        self._profile_panel.show_profile(profile_name, monitors, profile_interfaces, interface, "  ".join(notes))
        if select_tab:
            self._main_notebook.select(self._profile_frame)
        return True

    # ---- Profile tab: Save Both, Set to Reference, Re-Label, Default
    def _explorer_active_interface(self):
        """The DiagramInterface the Profile tab is analysed against when it is the active interface, else None
        (a message says what is missing)."""
        if not getattr(self, "_explorer_profile_path", None):
            messagebox.showinfo("Profile", "Open a profile first (Profile > Open Profile).", parent=self)
            return None
        if getattr(self, "_explorer_interface_note", "") != "active interface":
            messagebox.showinfo("Profile", "Open or create the interface in the editor first: the labels are changed in "
                                           "the active interface and in the profile together.", parent=self)
            return None
        return self._explorer_interface

    @staticmethod
    def _effective_label_changes(changes):
        """(renames {id(value): (device, name)}, [(value, device, name)]) for the changes that alter something;
        "" keeps the current device / name."""
        renames, effective = {}, []
        for value, device, name in changes:
            device, name = device or value["device"], name or value["name"]
            if (device, name) != (value["device"], value["name"]):
                renames[id(value)] = (device, name)
                effective.append((value, device, name))
        return renames, effective

    def _write_labels(self, interface, renames, effective):
        """Change the interface functions and the profile text held by the tab; returns the bindings rewritten."""
        matched = diagram_interface_names(self._explorer_profile_interfaces, interface)
        new_text, bindings_changed = rename_profile_bindings(self._explorer_profile_text, interface, matched, renames)
        self._push_undo_state()
        for value, device, name in effective:
            if apply_value_labels(value, device, name):
                self._mark_saved(value["function"])
        if bindings_changed:
            self._explorer_profile_text = new_text
            self._explorer_profile_dirty = True
        return bindings_changed

    def _explorer_apply_labels(self, changes, title, quiet=False):
        """changes: [(interface value, device, name)] with the final labels ("" keeps the current one).  Updates the
        interface functions and the profile's bindings that use them, then refreshes every view.
        Returns (values changed, bindings rewritten)."""
        interface = self._explorer_active_interface()
        if interface is None:
            return 0, 0
        renames, effective = self._effective_label_changes(changes)
        if not effective:
            if not quiet:
                messagebox.showinfo(title, "Nothing needed to change.", parent=self)
            return 0, 0
        bindings_changed = self._write_labels(interface, renames, effective)
        self._refresh_all()
        self._load_profile_explorer(self._explorer_profile_path, select_tab=False, quiet=True)
        self._profile_panel.status_var.set(
            f"{title}: {len(effective)} interface value{'s' if len(effective) != 1 else ''} and "
            f"{bindings_changed} profile binding{'s' if bindings_changed != 1 else ''} updated.")
        return len(effective), bindings_changed

    def _reference_rows(self):
        panel = getattr(self, "_command_table_panel", None)
        return [row for _row_id, row in panel.rows_with_ids()] if panel is not None else []

    def _explorer_set_reference(self):
        """Set to Reference: every interface value that has a Reference row takes that row's Device and name, in the
        interface and in the profile's bindings."""
        interface = self._explorer_active_interface()
        if interface is None:
            return
        rows = self._reference_rows()
        if not any(any(str(cell).strip() for cell in row.values()) for row in rows):
            messagebox.showinfo("Set to Reference", "The Reference table is empty.", parent=self)
            return
        lookup = ReferenceLookup(rows, getattr(self, "_element_details", {}))
        changes = []
        for value in interface.values:
            labels = lookup.labels_for(value)
            if labels:
                changes.append((value, labels[0], labels[1]))
        chosen = self._explorer_confirm_labels(changes, "Set to Reference", preselect=True)
        if chosen is None:
            return
        done, _bindings = self._explorer_apply_labels(chosen, "Set to Reference", quiet=True)
        if not done:
            messagebox.showinfo("Set to Reference", "Nothing was changed.", parent=self)

    def _explorer_confirm_labels(self, changes, title, preselect=True):
        """Show the Device / Name changes side by side and let the user tick the ones to apply.
        Returns the chosen [(value, device, name)], or None when there is nothing to change or the user cancelled."""
        rows = []
        for value, device, name in changes:
            device, name = device or value["device"], name or value["name"]
            if (device, name) != (value["device"], value["name"]):
                rows.append((value, value["device"], value["name"], device, name))
        if not rows:
            messagebox.showinfo(title, "Nothing needs to change: the Device and Name already match the Reference table.",
                                parent=self)
            return None
        dialog = LabelChangesDialog(self, title, rows, preselect=preselect)
        self.wait_window(dialog)
        if not dialog.result:
            return None
        return [(value, new_device, new_name) for value, _od, _on, new_device, new_name in dialog.result]

    def _explorer_default(self):
        """Default: the selected binding's interface value takes the Device and name of its Reference row."""
        interface = self._explorer_active_interface()
        if interface is None:
            return
        value = self._selected_binding_value("Default")
        if value is None:
            return
        labels = ReferenceLookup(self._reference_rows(), getattr(self, "_element_details", {})).labels_for(value)
        if labels is None:
            messagebox.showinfo("Default", "The Reference table has no row for this binding's Device # and Command # "
                                "(or its Arg # when it has no others).", parent=self)
            return
        chosen = self._explorer_confirm_labels([(value, labels[0], labels[1])], "Default", preselect=True)
        if chosen is not None:
            self._explorer_apply_labels(chosen, "Default")

    def _selected_binding_value(self, title):
        """The interface value of the binding channel selected in the Profile tab; a message says what is missing."""
        selected = self._profile_panel.selected_channel()
        if selected is None or selected[1] is None:
            messagebox.showinfo(title, "Select a binding channel that is bound to an interface value first.", parent=self)
            return None
        return selected[1]

    def _explorer_relabel(self):
        """Re-Label: type a new Device and / or name for the selected binding's interface value."""
        interface = self._explorer_active_interface()
        value = self._selected_binding_value("Re-Label") if interface is not None else None
        if value is None:
            return
        dialog = RelabelDialog(self, value["device"], value["name"])
        self.wait_window(dialog)
        if not dialog.result:
            return
        device, name, all_with_device = dialog.result
        changes = [(value, device, name)]
        if all_with_device and device and device != value["device"]:
            changes += [(other, device, "") for other in interface.values
                        if other is not value and other["device"] == value["device"]]
        self._explorer_apply_labels(changes, "Re-Label")

    def _explorer_save_both(self):
        """Save Both: write the profile (when it changed) and the interface."""
        path = getattr(self, "_explorer_profile_path", None)
        if not path:
            messagebox.showinfo("Save Both", "Open a profile first (Profile > Open Profile).", parent=self)
            return
        saved = []
        if getattr(self, "_explorer_profile_dirty", False):
            try:
                backup = path + ".bak"
                if os.path.isfile(path) and not os.path.exists(backup):
                    shutil.copy2(path, backup)                   # the profile as it was before the first change
                with open(path, "wb") as profile_file:
                    profile_file.write(self._explorer_profile_text.encode(self._explorer_profile_encoding))
            except OSError as error:
                messagebox.showerror("Save Both", f"The profile could not be saved:\n{error}", parent=self)
                return
            self._explorer_profile_dirty = False
            saved.append("profile")
        interface_saved = False
        if self._data.get("functions") is not None:
            if self._current_file:
                interface_saved = bool(self._write(self._current_file))
            else:
                self._save_as()
                interface_saved = bool(self._current_file)
        if interface_saved:
            saved.append("interface")
        self._load_profile_explorer(path, select_tab=False, quiet=True)
        self._profile_panel.status_var.set(
            ("Saved: " + " and ".join(saved) + ".") if saved else "Nothing was saved.")

    def _profile_package(self):
        """Profile > Package: open the Package dialog (or bring the open one to the front).  It
        needs nothing to be loaded: no interface, reference table or generated data.  When the
        active profile lists vehicles, the first one pre-fills the Aircraft field."""
        package_dialog = getattr(self, "_package_dialog", None)
        if package_dialog is not None and package_dialog.winfo_exists():
            package_dialog.show_in_front()
            return
        self._package_dialog = PackageDialog(self, default_aircraft=self._first_listed_vehicle())

    def _first_listed_vehicle(self):
        """The first name in the header's Vehicles field, or "" when the field is empty or the
        header is not available.  Reads the field only; nothing has to be loaded."""
        try:
            vehicles_text = self._header_vars["vehicles_str"].get()
        except (AttributeError, KeyError, tk.TclError):
            return ""
        return next((vehicle.strip() for vehicle in vehicles_text.split(",") if vehicle.strip()), "")

    def _profile_monitor_removal(self):
        r"""Profile > Monitor Removal: ask for a Helios profile (the dialog opens in
        Documents\Helios\Profiles), remove its unused monitors (remove_unused_monitors) and save
        the result under the same file name in Documents\Helios\Interface Editor\Profile Exports (created when missing)."""
        profile_path = filedialog.askopenfilename(
            title="Select the Helios profile to remove unused monitors from", filetypes=PROFILE_FILE_TYPES,
            initialdir=default_profile_folder(), parent=self)
        if not profile_path:
            return
        export_folder = default_export_folder()
        if export_folder is None:
            messagebox.showerror("Monitor Removal", "The Helios Profile Exports folder could not be created.", parent=self)
            return
        export_path = os.path.join(export_folder, os.path.basename(profile_path))
        if os.path.exists(export_path) and not messagebox.askyesno(
                "Monitor Removal", f"This file already exists:\n{export_path}\n\nReplace it?", parent=self):
            return
        try:
            removed_count, kept_count = remove_unused_monitors_from_file(profile_path, export_path)
        except OSError as file_error:
            messagebox.showerror("Monitor Removal", f"Could not process the file:\n{file_error}", parent=self)
            return
        messagebox.showinfo(
            "Monitor Removal",
            f"Removed {removed_count} unused monitor{'' if removed_count == 1 else 's'}, "
            f"kept {kept_count}.\n\nSaved:\n{export_path}", parent=self)

    def _profile_check_bindings(self):
        r"""Profile > Check Bindings (Ctrl+B): ask for a Helios profile (the dialog opens in
        Documents\Helios\Profiles) and list every device in it that has no binding, with the
        parent / child pathway to it (find_unbound_devices).  Monitors, viewports, panels, labels and
        images are not checked."""
        profile_path = filedialog.askopenfilename(
            title="Select the Helios profile to check for devices without bindings",
            filetypes=PROFILE_FILE_TYPES, initialdir=default_profile_folder(), parent=self)
        if not profile_path:
            return
        try:
            unbound = find_unbound_devices(read_profile_text(profile_path))
        except (OSError, ValueError) as file_error:
            messagebox.showerror("Check Bindings", f"Could not check the profile:\n{file_error}", parent=self)
            return
        UnboundDevicesDialog(self, profile_path, unbound)
