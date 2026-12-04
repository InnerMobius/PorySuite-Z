"""Pokedex description saves keep the text-control escapes as written.

The extractor hands description text over with every escape except ``\\n``
exactly as it is in the C file (``\\p``, ``\\l``, ``\\"``). The writer escaped
every backslash again, so an edited description containing ``\\p`` was written
back as ``\\\\p`` (a literal backslash and a ``p`` in game), and a block
containing ``\\"`` never compared equal to the editor's text, so it was rewritten
(and corrupted) on every save, edited or not.

Pure text: no files are read or written.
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
