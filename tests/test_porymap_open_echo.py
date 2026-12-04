"""Jumps into EVENTide and Porymap: the two must end on the same event.

1. Porymap, opening a map, selects that map's first event by itself and reports
   it BEFORE it announces the new map (porymap_src mainwindow.cpp setMap:
   refreshMapScene, then cb_MapOpened). The bridge script only learns the map's
   name from the announcement, so the report carries the PREVIOUS map's name.
   EVENTide used to follow it: back to the old map, then a fresh reload of the
   new one on its first event, undoing the jump. Those reports are ignored.
2. A jump also asks Porymap to select the same event, in ONE command with the
   map (there is one command file), but only when the installed Porymap was
   built with PorySuite-Z's selectEvent patch (its install marker says so).
   Older builds keep just following the map.

These tests drive the shipping handlers of UnifiedMainWindow with a stand-in
window, in the order Porymap really sends; nothing touches a project.
"""

import time

import pytest

um = pytest.importorskip("ui.unified_mainwindow")
U = um.UnifiedMainWindow


class Tab:
    def __init__(self):
        self._current_map = ""
        self.loads = []
        self.selected = []
        self.ref = ("coord_events", 1)

    def navigate_to_map(self, name):
        if name != self._current_map:
            self._current_map = name
            self.loads.append(name)

    def select_event_by_bridge(self, kind, index, label):
        self.selected.append((kind, index, label))
        return True

    def porymap_event_ref(self):
        return self.ref


class Stand:
    _on_bridge_event_selected = U._on_bridge_event_selected
    _on_bridge_map_opened = U._on_bridge_map_opened
    _on_map_loaded_sync_porymap = U._on_map_loaded_sync_porymap
    _on_eventide_event_shown = U._on_eventide_event_shown
    _flush_porymap_command = U._flush_porymap_command
    _porymap_answering_our_open = U._porymap_answering_our_open

    def __init__(self):
        self._porymap_initiated_load = False
        self._last_porymap_sync_map = ""
        self._porymap_open_echo = None
        self._porymap_out = None
        self._porymap_select_hint_shown = False
        self.project_info = {"dir": "unused"}
        self.tab = Tab()
        self._eventide_window = type("EW", (), {"event_editor_tab": self.tab})()
        self.pages = []
        self.logged = []
        self.flushes = 0

    def _schedule_porymap_flush(self):
        self.flushes += 1        # the real one runs on the next event-loop turn

    def _switch_to_page(self, key):
        self.pages.append(key)

    def _bring_to_front(self):
        pass

    def log_message(self, m):
        self.logged.append(m)


@pytest.fixture
def features():
    return {"openMap", "selectEvent"}


@pytest.fixture
def w(monkeypatch, features):
    sent = []
    monkeypatch.setattr(um, "is_porymap_installed", lambda: True)
    monkeypatch.setattr(um, "is_porymap_patched", lambda: True)
    monkeypatch.setattr(um, "porymap_supports", lambda f: f in features)
    monkeypatch.setattr(um, "_send_command", lambda d, c: sent.append(c))
    s = Stand()
    s.sent = sent
    s.tab._current_map = "Route1"        # where EVENTide and Porymap were
    return s


def _jump(w, map_name, ref=("coord_events", 1)):
    """A jump: EVENTide loads a map, selects an event, announces it; then the
    event loop turns once and the command goes out."""
    w.tab._current_map = map_name
    w.tab.ref = ref
    w._on_map_loaded_sync_porymap(map_name)
    w._on_eventide_event_shown(map_name)
    w._flush_porymap_command()


def _porymap_opens(w, old, new):
    """What Porymap sends after openMap(new), in its real order."""
    w._on_bridge_event_selected(old, "Object", 0, "NULL", 1, 1)  # stale name
    w._on_bridge_map_opened(new)
    # then, with the patch, the event we asked for
    w._on_bridge_event_selected(new, "Trigger", 1, "X", 2, 2)


def test_one_command_opens_the_map_and_selects_the_event(w):
    _jump(w, "PalletTown", ("coord_events", 3))
    assert w.sent == [{"action": "openMap", "map": "PalletTown",
                       "select": {"group": "coord_events", "index": 3}}]


def test_a_jump_survives_porymap_opening_the_map(w):
    _jump(w, "PalletTown")
    _porymap_opens(w, "Route1", "PalletTown")
    assert w.tab.selected == [], "Porymap's reports while opening are not followed"
    assert w.tab.loads == [], "EVENTide is not sent back to the old map or reloaded"
    assert w.tab._current_map == "PalletTown"
    assert w.pages == [], "nor pulled to the EVENTide page"


def test_a_jump_on_the_open_map_selects_in_porymap_only(w):
    w._last_porymap_sync_map = "Route1"
    _jump(w, "Route1", ("object_events", 4))
    assert w.sent == [{"action": "selectEvent", "map": "Route1",
                       "select": {"group": "object_events", "index": 4}}]
    w._on_bridge_event_selected("Route1", "Object", 4, "Y", 1, 1)
    assert w.tab.selected == [], "Porymap reporting our own selection is not followed"


def test_a_real_click_in_porymap_still_selects(w):
    _jump(w, "PalletTown")
    _porymap_opens(w, "Route1", "PalletTown")
    w._porymap_open_echo[2] -= 5            # the user clicks a moment later
    w._on_bridge_event_selected("PalletTown", "Object", 3, "B", 5, 5)
    assert w.tab.selected == [("Object", 3, "B")]


def test_without_our_command_porymap_is_followed(w):
    w._on_bridge_event_selected("Route1", "Object", 2, "C", 1, 1)
    assert w.tab.selected == [("Object", 2, "C")]
    w._on_bridge_map_opened("ViridianCity")             # the user, in Porymap
    assert w.tab.loads == ["ViridianCity"]


def test_an_unanswered_command_stops_blocking(w):
    _jump(w, "PalletTown")
    w._porymap_open_echo[1] = time.monotonic() - 60     # Porymap never replied
    w._on_bridge_event_selected("PalletTown", "Object", 1, "D", 1, 1)
    assert w.tab.selected == [("Object", 1, "D")]


@pytest.mark.parametrize("features", [{"openMap"}])
def test_an_older_porymap_build_only_follows_the_map(w):
    _jump(w, "PalletTown")
    assert w.sent == [{"action": "openMap", "map": "PalletTown"}]
    _jump(w, "Route2")
    assert len([m for m in w.logged if "Reinstall it from the Tools menu" in m]) == 1, \
        "the user is told once how to get event selection"
    _porymap_opens(w, "PalletTown", "Route2")
    assert w.tab.selected == [] and w.tab.loads == []
