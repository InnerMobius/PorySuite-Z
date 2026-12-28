"""Pokedex description saves keep the text-control escapes as written.

The extractor hands description text over with every escape except ``\\n``
exactly as it is in the C file (``\\p``, ``\\l``, ``\\"``). The writer escaped
every backslash again, so an edited description containing ``\\p`` was written
back as ``\\\\p`` (a literal backslash and a ``p`` in game), and a block
containing ``\\"`` never compared equal to the editor's text, so it was rewritten
(and corrupted) on every save, edited or not.

Also: a typed straight quote is saved as the curly quote the game has, because
the stock game has no straight one and refuses to build with it.
"""
import os
import sys

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from core import pokedex_descriptions as D  # noqa: E402

FR = (
    'const u8 gBulbasaurPokedexText[] = _(\n'
    '    "Says \\"CUSTOM\\" when it\\n"\n'
    '    "sleeps.\\pNext page.");\n'
)
ENTRIES = (
    "const struct PokedexEntry gPokedexEntries[] =\n{\n"
    "    [NATIONAL_DEX_BULBASAUR] =\n    {\n"
    "        .description = gBulbasaurPokedexText,\n"
    "        .unusedDescription = gBulbasaurPokedexText,\n    },\n};\n"
)
# What the extractor (parse_pokedex_texts) gives for that block.
AS_EXTRACTED = 'Says \\"CUSTOM\\" when it\nsleeps.\\pNext page.'


def _row(text):
    return [{"dex_constant": "NATIONAL_DEX_BULBASAUR",
             "description": "gBulbasaurPokedexText", "descriptionText": text}]


def test_unedited_block_with_escapes_is_left_alone():
    plan = D.plan_descriptions(_row(AS_EXTRACTED), ENTRIES, FR)
    assert plan.rewrites == {}


def test_edit_keeps_control_codes_single_escaped():
    edited = AS_EXTRACTED.replace("Next page.", "Next page.\\lMore.")
    plan = D.plan_descriptions(_row(edited), ENTRIES, FR)
    _, texts = D.apply(plan, ENTRIES, {"fr": FR}, "fr")
    out = texts["fr"]
    assert '"sleeps.\\pNext page.\\lMore."' in out
    assert '"Says \\"CUSTOM\\" when it\\n"' in out
    assert "\\\\" not in out


STOCK_CHARMAP = "'A' = BB\n'\u201c' = B1\n'\u201d' = B2\n'\\'' = B4\n"


def _save(tmp_path, text, fr, charmap=STOCK_CHARMAP):
    files = {"entries.h": ENTRIES, "fr.h": fr, "charmap.txt": charmap}
    for name, body in files.items():
        (tmp_path / name).write_bytes(body.encode("utf-8"))
    result = D.write_descriptions(
        _row(text), str(tmp_path / "entries.h"), str(tmp_path / "fr.h"))
    assert result.failure is None and not result.conflicts
    return result, (tmp_path / "fr.h").read_bytes().decode("utf-8")


def test_typed_straight_quotes_are_saved_as_the_games_curly_ones(tmp_path):
    typed = '"Hello there!" it says,\n"again" ("and again").'
    result, out = _save(tmp_path, typed, FR)
    assert result.touched == 1
    assert D.parse_blocks(out)["gBulbasaurPokedexText"] == (
        "\u201cHello there!\u201d it says,\n"
        "\u201cagain\u201d (\u201cand again\u201d).")
    # The editor still holds the straight ones: saving again writes nothing.
    again, same = _save(tmp_path, typed, out)
    assert again.touched == 0 and same == out


def test_a_description_already_saved_with_straight_quotes_is_repaired(tmp_path):
    _, out = _save(tmp_path, AS_EXTRACTED, FR)
    assert '"Says \u201cCUSTOM\u201d when it\\n"' in out
    assert "sleeps.\\pNext page." in out


def test_a_game_with_its_own_straight_quote_keeps_it(tmp_path):
    for own in ("'\"' = B7\n", "'\\\"' = B7\n"):
        result, out = _save(tmp_path, AS_EXTRACTED, FR, STOCK_CHARMAP + own)
        assert result.touched == 0 and out == FR
