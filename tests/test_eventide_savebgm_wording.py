"""The stored-music commands must be described as a stock engine runs them.

In stock pokefirered, `ScrCmd_savebgm` (and `playbgm song, 1`) only store the
song (`Overworld_SetSavedMusic`). The one reader,
`Overworld_PlaySpecialMapMusic`, runs when the game (re)starts the current
map's music, and every map load clears it first (`LoadMapFromWarp` /
`LoadMapFromCameraTransition` call `Overworld_ClearSavedMusic`). So on a
stock engine `savebgm` never starts a song by itself, and the stored song
never follows the player to another map. A project may refactor those two
handlers so the song starts at the line and "Back to Map Music" clears it —
the editor keeps the name "Override Map Music" and states plainly what a
stock engine does, so the text is honest for both.

EVENTide once said `savebgm` played "here and on every map after", and
labelled `playbgm`'s flag "Keep playing on other maps". A cutscene used
`savebgm` to start a song, and the song never played. These tests pin every
place the editor describes the two.
"""
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, 'core'), os.path.join(_ROOT, 'ui')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

pytest.importorskip('PyQt6.QtWidgets', reason='needs PyQt6')

from PyQt6.QtWidgets import QApplication, QLabel  # noqa: E402


@pytest.fixture(scope='module')
def mod():
    # Held for the whole module: an application nothing refers to is deleted
    # on the spot, and the first widget built after that ends the process.
    app = QApplication.instance() or QApplication([])
    import eventide.ui.event_editor_tab as m
    yield m
    del app


# Phrases that claim the song starts now, or follows the player elsewhere.
_CLAIMS_NOW = ('here and on', 'on this map and', 'map music with',
               'every map', 'other maps', 'map after')


def _texts(mod):
    return {
        'friendly name': mod._FRIENDLY_NAMES['savebgm'],
        'help': mod._COMMAND_HELP['savebgm'],
        'tooltip': mod._CMD_TOOLTIPS['savebgm'],
    }


def test_no_description_claims_it_plays_on_the_current_map(mod):
    for where, text in _texts(mod).items():
        low = text.lower()
        for phrase in _CLAIMS_NOW:
            assert phrase not in low, f'{where} says {phrase!r}: {text!r}'


def test_help_and_tooltip_say_it_does_not_start_the_song_now(mod):
    """Stock behavior stated, and the Music Override patch pointed at."""
    for where in ('help', 'tooltip'):
        text = _texts(mod)[where]
        assert 'not' in text.lower() and 'Play Music' in text, (where, text)
        assert 'Engine Patches' in text, (where, text)


def test_dialog_warns_and_points_at_play_music(mod):
    w = mod._SaveBgmWidget('MUS_DUMMY')
    labels = ' '.join(l.text() for l in w.findChildren(QLabel))
    assert 'Play Music' in labels
    tip = w.picker.toolTip().lower()
    for phrase in _CLAIMS_NOW:
        assert phrase not in tip, phrase
    assert w.to_tuple() == ('savebgm', 'MUS_DUMMY')
    assert w.friendly_name() == mod._FRIENDLY_NAMES['savebgm']


def test_playbgm_flag_does_not_claim_other_maps(mod):
    w = mod._PlayBGMWidget('MUS_DUMMY')
    text = (w.persist_check.text() + ' ' + w.persist_check.toolTip()).lower()
    for phrase in ('other maps', 'every map'):
        assert phrase not in text, phrase
    assert 'leaving the map' in text
    assert not w.persist_check.isChecked()  # still defaults OFF


def test_empty_song_message_points_at_play_music(mod):
    w = mod._SaveBgmWidget('')
    w.picker.set_constant('')
    msg = w.validation_error()
    if msg is None:  # picker refused the blank — nothing to check
        pytest.skip('picker does not accept an empty value')
    assert 'Play Music' in msg and 'on this map' not in msg.lower()
