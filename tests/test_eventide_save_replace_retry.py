"""Saving a map while another program briefly holds one of its files.

Reported (BUGS.md 2026-12-21): Save showed "[WinError 5] Access is denied:
...map.json.tmp -> ...map.json" and left map.json.tmp in the map folder. On
Windows a replace is refused while another program (a file watcher, Porymap,
an antivirus scan) has the target open for a moment.

Everything runs in the test's temp folder.
"""
from __future__ import annotations

import os

import pytest

from eventide.backend import eventide_utils as eu
from test_eventide_choice_menus import qapp  # noqa: E402,F401


def _flaky_replace(monkeypatch, refusals):
    """os.replace refuses *refusals* times, then works."""
    real = os.replace
    left = [refusals]

    def fake(src, dst):
        if left[0] > 0:
            left[0] -= 1
            raise PermissionError(5, 'Access is denied')
        return real(src, dst)
    monkeypatch.setattr(eu.os, 'replace', fake)
    monkeypatch.setattr('time.sleep', lambda s: None)
    return left


def test_a_briefly_refused_replace_is_retried(tmp_path, monkeypatch):
    f = tmp_path / 'map.json'
    f.write_text('old\n', encoding='utf-8')
    _flaky_replace(monkeypatch, 3)
    eu.write_file_atomically(f, 'new\n')
    assert f.read_text(encoding='utf-8') == 'new\n'
    assert not (tmp_path / 'map.json.tmp').exists()


def test_a_replace_refused_for_good_keeps_the_file_and_leaves_no_tmp(
        tmp_path, monkeypatch):
    f = tmp_path / 'map.json'
    f.write_bytes(b'old\n')
    _flaky_replace(monkeypatch, 10_000)
    with pytest.raises(PermissionError):
        eu.write_file_atomically(f, 'new\n')
    assert f.read_bytes() == b'old\n'
    assert list(tmp_path.iterdir()) == [f]


def test_other_errors_are_not_retried(tmp_path, monkeypatch):
    calls = []

    def fake(src, dst):
        calls.append(1)
        raise OSError(28, 'No space left on device')
    monkeypatch.setattr(eu.os, 'replace', fake)
    with pytest.raises(OSError):
        eu.write_file_atomically(tmp_path / 'x.inc', 'y\n')
    assert len(calls) == 1


def test_a_script_edit_does_not_rewrite_an_unchanged_map_json(
        qapp, tmp_path, monkeypatch):
    """Only scripts.inc changed, so map.json is not replaced at all: one
    fewer file another program can make the save fail on."""
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from test_eventide_nested_choices import _open
    tab, d = _open(qapp, tmp_path, monkeypatch)
    before = (d / 'map.json').read_bytes()
    targets = []
    real = os.replace

    def spy(src, dst):
        targets.append(os.path.basename(str(dst)))
        return real(src, dst)
    monkeypatch.setattr(eu.os, 'replace', spy)
    tab._cmd_list.setCurrentRow(0)
    tab._add_list_item(('release',), 1)
    tab._mark_dirty()
    tab._on_save()
    assert 'scripts.inc' in targets
    assert 'map.json' not in targets
    assert (d / 'map.json').read_bytes() == before
    assert not list(d.glob('*.tmp'))
