"""ui/project_file_dialogs.py — file dialogs that start in the open project.

A Qt file dialog given an empty start folder (or a bare file name) opens in
the process's working folder, which is PorySuite-Z's own application folder.
That is never where a user's project files belong. These wrappers start every
project-related dialog in:

1. the folder the user last used for the same PURPOSE in the same project
   (remembered per project, so two projects never share a folder), else
2. the open project's root folder, else
3. the user's home folder — never the application folder.

The folder is remembered only when the user picks something.

The main window calls ``set_current_project`` when a project loads, so a tab
does not need its own copy of the project path. A caller that knows the
project can still pass ``root`` explicitly.
"""
from __future__ import annotations

import hashlib
import os
from typing import List, Optional

from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QFileDialog, QWidget

from core.app_info import get_settings_path

_GROUP = "project_file_dialogs"
_current_root = ""


def set_current_project(root: str) -> None:
    """Record the open project's root folder (empty string = none open)."""
    global _current_root
    _current_root = os.path.abspath(root) if root else ""


def current_project() -> str:
    return _current_root


def _settings() -> QSettings:
    return QSettings(get_settings_path(), QSettings.Format.IniFormat)


def _project_id(root: str) -> str:
    norm = os.path.normcase(os.path.normpath(os.path.abspath(root)))
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:16]


def _key(root: str, purpose: str) -> str:
    return f"{_GROUP}/{_project_id(root)}/{purpose}"


def start_dir(purpose: str, root: Optional[str] = None) -> str:
    """The folder a dialog for *purpose* should open in (see module doc)."""
    root = root or _current_root
    if root:
        saved = _settings().value(_key(root, purpose), "", type=str)
        if saved and os.path.isdir(saved):
            return saved
        if os.path.isdir(root):
            return os.path.abspath(root)
    return os.path.expanduser("~")


def remember(purpose: str, path: str, root: Optional[str] = None) -> None:
    """Remember the folder of *path* (or *path* itself, when it is a folder)
    for *purpose* in the project. Does nothing when no project is known."""
    root = root or _current_root
    if not root or not path:
        return
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    if folder:
        s = _settings()
        s.setValue(_key(root, purpose), os.path.abspath(folder))
        s.sync()


def _start(purpose: str, root: Optional[str], default_name: str = "") -> str:
    folder = start_dir(purpose, root)
    return os.path.join(folder, default_name) if default_name else folder


def get_open_file_name(parent: Optional[QWidget], title: str, purpose: str,
                       file_filter: str = "",
                       root: Optional[str] = None) -> str:
    path, _ = QFileDialog.getOpenFileName(
        parent, title, _start(purpose, root), file_filter)
    if path:
        remember(purpose, path, root)
    return path


def get_open_file_names(parent: Optional[QWidget], title: str, purpose: str,
                        file_filter: str = "",
                        root: Optional[str] = None) -> List[str]:
    paths, _ = QFileDialog.getOpenFileNames(
        parent, title, _start(purpose, root), file_filter)
    if paths:
        remember(purpose, paths[0], root)
    return list(paths)


def get_save_file_name(parent: Optional[QWidget], title: str, purpose: str,
                       default_name: str = "", file_filter: str = "",
                       root: Optional[str] = None) -> str:
    """*default_name* is a bare file name; it is placed in the start folder."""
    path, _ = QFileDialog.getSaveFileName(
        parent, title, _start(purpose, root, os.path.basename(default_name)),
        file_filter)
    if path:
        remember(purpose, path, root)
    return path


def get_existing_directory(parent: Optional[QWidget], title: str,
                           purpose: str,
                           root: Optional[str] = None) -> str:
    path = QFileDialog.getExistingDirectory(parent, title,
                                            _start(purpose, root))
    if path:
        remember(purpose, path, root)
    return path
