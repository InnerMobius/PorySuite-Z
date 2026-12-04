"""The rich text editor's round trip keeps the order of a line break next to a
page break (preserve-unknown-data audit, 2026-12-04).

`\\n\\p` and `\\p\\n` both display as three newlines. The save turned every
run of three into `\\p\\n`, so editing any word of a text that used vanilla's
common `\\n\\p` (1716 uses in the FireRed reference, against 87 `\\p\\n`)
rewrote its page breaks too.
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

gte = pytest.importorskip("ui.game_text_edit")


def _round_trip(raw: str) -> str:
    plain, ctx, runs = gte.inc_to_display(raw)
    return gte.display_to_inc(plain, runs, ctx)


@pytest.mark.parametrize("raw", [
    r"Line one\nline two\pNext page$",
    r"Before the break\n\pAfter it$",
    r"Before the break\p\nAfter it$",
    r"One\pTwo\pThree$",
    r"Scroll\lthen\pmore$",
])
def test_untouched_text_round_trips_byte_identical(raw):
    assert _round_trip(raw) == raw


def test_an_edit_keeps_the_line_then_page_order():
    raw = r"Before the break\n\pAfter it$"
    plain, ctx, runs = gte.inc_to_display(raw)
    edited = plain.replace("After", "Later")
    assert gte.display_to_inc(edited, runs, ctx) == \
        r"Before the break\n\pLater it$"


def test_an_edit_keeps_the_page_then_line_order():
    raw = r"Before the break\p\nAfter it$"
    plain, ctx, runs = gte.inc_to_display(raw)
    edited = plain.replace("After", "Later")
    assert gte.display_to_inc(edited, runs, ctx) == \
        r"Before the break\p\nLater it$"
