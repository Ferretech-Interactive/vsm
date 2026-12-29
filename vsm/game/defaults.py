"""The gameplay defaults of the installed game, learned from the server's own start-up log.

The list in gameplay.py is right for the build it was checked on, and a game update can change any
of them. The server logs the value of each of its settings at every start (see gameplay.py), so for
a setting that nobody has set, the logged value is the game's default. Settings that are set in an
ini file or on the command line are skipped: what the server logs for those is not a default.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from pathlib import Path

from .gameplay import SCARCITY_OPTIONS, rows
from .ini import IniFile

log = logging.getLogger("vsm.game")

INITIALIZING = "Initializing Vein setting "
_FROM = re.compile(r"^Initialized from (?:cvar \(([\w.]+) = |(default value) \()(-?\d+(?:\.\d+)?)\)$")


def _convert(type_: str, bundled, text: str):
    """A logged value in the form the settings page uses; None if it makes no sense for the setting."""
    number = float(text)
    if type_ == "bool":
        return bool(number) if number in (0, 1) else None
    if type_ == "scarcity":
        value = f"{number:.1f}"
        return value if value in {v for v, _ in SCARCITY_OPTIONS} else None
    if number == float(bundled):
        return bundled  # the same number, written our way
    return text.rstrip("0").rstrip(".") if "." in text else text


class GameDefaults:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._rows = {key.lower(): (label, key, type_, default) for label, key, _h, type_, _f, _s, default in rows()}
        self._build: str | None = None
        self._learned: dict[str, str | bool] = {}
        # Settings to leave alone during this start: already seen, or set by someone. None: not listening.
        self._skip: set[str] | None = None
        self._name = ""  # the setting the server is initializing, lower case
        self._last = 0.0  # when the server last logged a setting during this start; 0: not yet
        self._changed: list[str] = []
        self._dirty = False
        self._load()

    def _load(self) -> None:
        try:
            state = json.loads(self.path.read_text(encoding="utf-8"))
            for key, value in state["values"].items():
                row = self._rows.get(key.lower())
                if row and isinstance(value, bool if row[2] == "bool" else str):
                    if isinstance(value, bool) or _convert(row[2], row[3], value) is not None:
                        self._learned[row[1]] = value
            self._build = state.get("build")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass  # not learned yet, or unreadable: the bundled list is used

    def all(self) -> dict:
        """The default of every setting: learned from this game if possible, else the bundled one."""
        with self._lock:
            return {key: self._learned.get(key, default) for _l, key, _t, default in self._rows.values()}

    def begin(self, build: str | None, ini_files: list[Path], extra_args: str = "") -> None:
        """The server is about to start: note which settings somebody has set."""
        assigned = set()
        for path in ini_files:
            for line in IniFile(path).lines:
                if "=" in line and not line.lstrip().startswith(";"):
                    assigned.add(line.split("=", 1)[0].strip().lstrip("+").lower())
        arguments = extra_args.lower()
        with self._lock:
            self._skip = {key for key in self._rows if key in assigned or key in arguments}
            self._name, self._last, self._changed = "", 0.0, []
            if build != self._build:
                # A set value hides the new build's default, so what an older build used is worth no
                # more than the bundled list.
                for key in self._skip:
                    self._learned.pop(self._rows[key][1], None)
                self._build, self._dirty = build, True

    def note(self, text: str) -> None:
        """One LogVein message of the starting server."""
        text = text.strip()
        with self._lock:
            if self._skip is None:
                return
            if text.startswith(INITIALIZING):
                self._name = text[len(INITIALIZING):].strip().lower()
                self._last = time.monotonic()
                return
            match = _FROM.match(text)
            name, self._name = self._name, ""
            if not match or not name:
                return
            key = (match.group(1) or name).lower()
            row = self._rows.get(key)
            if not row or key in self._skip:
                return
            self._skip.add(key)  # the first value counts: a loaded world may change it later
            label, key, type_, bundled = row
            value = _convert(type_, bundled, match.group(3))
            if value is None:
                return
            before = self._learned.get(key, bundled)
            if before != value:
                self._changed.append(f"{label} {_show(before)} -> {_show(value)}")
            if self._learned.get(key) != value:
                self._learned[key] = value
                self._dirty = True

    def finish(self, quiet: float = 3.0) -> list[str]:
        """Called regularly. Once the server has logged its settings and then none for `quiet` seconds,
        save what was learned and return the defaults that turned out different."""
        with self._lock:
            if self._skip is None or not self._last or time.monotonic() - self._last < quiet:
                return []
            self._skip = None
            changed, self._changed = self._changed, []
            if self._dirty:
                try:
                    temp = self.path.with_name(self.path.name + ".tmp")
                    temp.write_text(json.dumps({"build": self._build, "values": self._learned}, indent=2), encoding="utf-8")
                    os.replace(temp, self.path)
                    self._dirty = False
                except OSError as e:
                    log.warning("could not save the game's defaults: %s", e)
            return changed


def _show(value) -> str:
    return ("on" if value else "off") if isinstance(value, bool) else str(value)
