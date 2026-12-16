"""Point a species' graphics-table rows at its OWN art when they still point at
a "?" placeholder.

Why this exists
---------------
A species added to a project (or one that took over a vanilla slot) is often
given placeholder rows first, because its art does not exist yet::

    SPECIES_SPRITE(MYNEWMON, gMonFrontPic_CircledQuestionMark),
    [SPECIES_MYNEWMON] = gMonIcon_QuestionMark,

When the art arrives later it lands in ``graphics/pokemon/<slug>/`` and its
``gMonFrontPic_<Sym>`` symbols are declared, but nothing re-points those rows.
PorySuite's species editor finds a species' pictures by FOLDER, so the editor
shows the new art while the game keeps drawing the "?" — in battle, in the PC,
in the party menu. This module closes that gap.

Rules (see *Never Silently Lose Project Data* in the project instructions):
  * Only a row whose current symbol is a placeholder (its name ends in
    ``QuestionMark``) is ever changed. A row pointing at any other symbol —
    shared art, a form's sheet, a deliberate choice — is left alone.
  * The replacement must be the species' own symbol: the one whose INCBIN
    reads ``graphics/pokemon/<slug>/<file>`` where ``<slug>`` is the species
    constant in lower case, and which ``include/graphics.h`` declares. If it is
    missing, the row is left alone and the reason is reported.
  * A species is only wired when its folder art actually differs from the
    placeholder art (front or icon), so a folder that still holds a copy of the
    "?" picture changes nothing.
  * Only the symbol text in the matched row changes; every other byte, line
    ending and comment is kept. Every file is checked before any is written.
"""

from __future__ import annotations

import hashlib
import os
import re
from typing import Dict, Iterable, List, Optional, Tuple

# (label, file, row regex with {name}, symbol prefix, folder file the symbol's
#  INCBIN is built from)
_TABLES: List[Tuple[str, str, str, str, str]] = [
    ("front picture", "src/data/pokemon_graphics/front_pic_table.h",
     r"SPECIES_SPRITE\(\s*{name}\s*,\s*", "gMonFrontPic_", "front"),
    ("back picture", "src/data/pokemon_graphics/back_pic_table.h",
     r"SPECIES_SPRITE\(\s*{name}\s*,\s*", "gMonBackPic_", "back"),
    ("palette", "src/data/pokemon_graphics/palette_table.h",
     r"SPECIES_PAL\(\s*{name}\s*,\s*", "gMonPalette_", "normal"),
    ("shiny palette", "src/data/pokemon_graphics/shiny_palette_table.h",
     r"SPECIES_SHINY_PAL\(\s*{name}\s*,\s*", "gMonShinyPalette_", "shiny"),
    ("menu icon", "src/pokemon_icon.c",
     r"\[\s*SPECIES_{name}\s*\]\s*=\s*", "gMonIcon_", "icon"),
    ("footprint", "src/data/pokemon_graphics/footprint_table.h",
     r"\[\s*SPECIES_{name}\s*\]\s*=\s*", "gMonFootprint_", "footprint"),
]

# Files that hold the INCBIN definitions of species art and of the vanilla
# placeholders.
_DEF_FILES = ("src/data/graphics/pokemon.h", "src/graphics.c")
_EXTERN_FILE = "include/graphics.h"

_INCBIN_RE = re.compile(
    r"const\s+u(?:8|16|32)\s+(gMon\w+)\s*\[\s*\]\s*=\s*INCBIN_U(?:8|16|32)\(\s*"
    r"\"(graphics/pokemon/[^\"]+)\"")

# Build output -> the source file it is made from (gbagfx naming).
_SRC_OF = (
    (".4bpp.lz", ".png"), (".4bpp", ".png"), (".1bpp", ".png"),
    (".gbapal.lz", ".pal"), (".gbapal", ".pal"),
)


def _read(root: str, rel: str) -> Optional[str]:
    try:
        with open(os.path.join(root, rel), "rb") as f:
            return f.read().decode("latin-1")   # byte-exact round trip
    except OSError:
        return None


def _source_of(incbin_path: str) -> str:
    for built, src in _SRC_OF:
        if incbin_path.endswith(built):
            return incbin_path[: -len(built)] + src
    return incbin_path


def _incbins(root: str) -> Dict[str, str]:
    """symbol -> project-relative path of the INCBIN'd build file."""
    out: Dict[str, str] = {}
    for rel in _DEF_FILES:
        text = _read(root, rel)
        if text:
            for m in _INCBIN_RE.finditer(text):
                out.setdefault(m.group(1), m.group(2))
    return out


def _digest(root: str, rel: str) -> Optional[str]:
    try:
        with open(os.path.join(root, rel), "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def _slug(species: str) -> str:
    s = species[len("SPECIES_"):] if species.startswith("SPECIES_") else species
    return s.lower()


def _name(species: str) -> str:
    return species[len("SPECIES_"):] if species.startswith("SPECIES_") else species


def _own_symbol(incbins: Dict[str, str], prefix: str, slug: str,
                leaf: str) -> Optional[str]:
    """The symbol whose INCBIN reads graphics/pokemon/<slug>/<leaf>.<ext>."""
    want = f"graphics/pokemon/{slug}/{leaf}."
    for sym, path in incbins.items():
        if sym.startswith(prefix) and path.startswith(want) \
                and "/" not in path[len(f"graphics/pokemon/{slug}/"):]:
            return sym
    return None


def _all_species_with_placeholder(texts: Dict[str, str]) -> List[str]:
    """Every species name with at least one placeholder row in any table."""
    names: List[str] = []
    seen = set()
    for label, rel, row, prefix, leaf in _TABLES:
        text = texts.get(rel) or ""
        pat = re.compile(row.format(name=r"(\w+)") + r"(" + re.escape(prefix)
                         + r"\w*QuestionMark)\b")
        for m in pat.finditer(text):
            n = m.group(1)
            if n not in seen:
                seen.add(n)
                names.append(n)
    return names


def find_and_wire(project_root: str, species: Optional[Iterable[str]] = None,
                  *, apply: bool = True) -> dict:
    """Re-point placeholder rows of each species that has its own art.

    *species*: SPECIES_ constants (or bare names) to consider; ``None`` = every
    species that has a placeholder row. With ``apply=False`` nothing is written
    and the result only reports what would change.

    Returns ``{"wired": {SPECIES_X: [labels]}, "skipped": {SPECIES_X: reason},
    "errors": [str], "files": [rel paths written]}``.
    """
    result = {"wired": {}, "skipped": {}, "errors": [], "files": []}
    texts: Dict[str, str] = {}
    for _l, rel, _r, _p, _f in _TABLES:
        t = _read(project_root, rel)
        if t is not None:
            texts[rel] = t
    externs = _read(project_root, _EXTERN_FILE) or ""
    incbins = _incbins(project_root)

    if species is None:
        names = _all_species_with_placeholder(texts)
    else:
        names = [_name(s) for s in species]

    new_texts = dict(texts)
    for name in names:
        if name in ("NONE", "EGG") or name.startswith("OLD_UNOWN"):
            continue
        slug = name.lower()
        const = f"SPECIES_{name}"
        # Does the folder hold art that differs from the placeholder art?
        differs = False
        placeholder_rows = []
        for label, rel, row, prefix, leaf in _TABLES:
            text = new_texts.get(rel)
            if text is None:
                continue
            m = re.search(row.format(name=re.escape(name)) + r"("
                          + re.escape(prefix) + r"\w*QuestionMark)\b", text)
            if not m:
                continue
            placeholder_rows.append((label, rel, row, prefix, leaf))
        if not placeholder_rows:
            continue
        # Judged on the folder's front and icon art against vanilla's "?" art,
        # whatever those two rows say now — so a species whose pictures are
        # already wired still gets a leftover placeholder row (a footprint)
        # judged on its real art.
        for prefix, leaf, ph_sym in (
                ("gMonFrontPic_", "front", "gMonFrontPic_CircledQuestionMark"),
                ("gMonIcon_", "icon", "gMonIcon_QuestionMark")):
            own = _own_symbol(incbins, prefix, slug, leaf)
            ph_path = incbins.get(ph_sym)
            if own and ph_path:
                a = _digest(project_root, _source_of(incbins[own]))
                b = _digest(project_root, _source_of(ph_path))
                if a and b and a != b:
                    differs = True
        if not differs:
            result["skipped"][const] = (
                "its folder art is still the placeholder picture (or missing)")
            continue
        done: List[str] = []
        missing: List[str] = []
        for label, rel, row, prefix, leaf in placeholder_rows:
            own = _own_symbol(incbins, prefix, slug, leaf)
            if not own:
                missing.append(f"{label}: no {prefix}* INCBIN for "
                               f"graphics/pokemon/{slug}/{leaf}")
                continue
            if not re.search(r"extern\s+const\s+u(?:8|16|32)\s+"
                             + re.escape(own) + r"\s*\[\s*\]\s*;", externs):
                missing.append(f"{label}: {own} is not declared in "
                               f"{_EXTERN_FILE}")
                continue
            if not os.path.isfile(os.path.join(project_root,
                                               _source_of(incbins[own]))):
                missing.append(f"{label}: {_source_of(incbins[own])} "
                               f"does not exist")
                continue
            text = new_texts[rel]
            m = re.search(row.format(name=re.escape(name)) + r"("
                          + re.escape(prefix) + r"\w*QuestionMark)\b", text)
            if not m:
                missing.append(f"{label}: placeholder row not found again")
                continue
            new_texts[rel] = text[:m.start(1)] + own + text[m.end(1):]
            done.append(label)
        if done:
            result["wired"][const] = done
        if missing:
            result["skipped"][const] = "; ".join(missing)

    changed = [rel for rel in new_texts if new_texts[rel] != texts.get(rel)]
    if apply and changed:
        # Check everything is writable before writing anything.
        for rel in changed:
            p = os.path.join(project_root, rel)
            if not os.access(p, os.W_OK):
                result["errors"].append(f"{rel} is read-only; nothing was "
                                        f"changed.")
        if result["errors"]:
            result["wired"] = {}
            return result
        for rel in changed:
            p = os.path.join(project_root, rel)
            tmp = p + ".porysuite-tmp"
            try:
                with open(tmp, "wb") as f:
                    f.write(new_texts[rel].encode("latin-1"))
                os.replace(tmp, p)
                result["files"].append(rel)
            except OSError as exc:
                result["errors"].append(f"{rel} could not be written ({exc}).")
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                # Never leave a half-applied change: put back what was written.
                for done_rel in result["files"]:
                    try:
                        with open(os.path.join(project_root, done_rel),
                                  "wb") as f:
                            f.write(texts[done_rel].encode("latin-1"))
                    except OSError as exc2:
                        result["errors"].append(
                            f"{done_rel} could not be restored ({exc2}).")
                result["files"] = []
                result["wired"] = {}
                break
    elif not apply:
        result["files"] = changed
    return result
