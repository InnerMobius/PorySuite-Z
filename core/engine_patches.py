"""The registry of engine patches PorySuite applies to a game project.

One place that answers, for any open project: which changes can PorySuite
make inside the game's source, which are already in, and which can be undone.
The Engine Patches window (``ui/dialogs/engine_patches_dialog.py``) renders
this; nothing here touches a file except through an entry's own ``install`` /
``remove`` callable, each of which wraps the patch's existing module.

Modeled on ``core/repairs.py``: a frozen spec per entry, fail-soft scanning
(one broken probe reports UNKNOWN rather than breaking the window), and no Qt
anywhere in this module.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Callable, List, Optional

# ── States ──────────────────────────────────────────────────────────────────
INSTALLED = "installed"
INSTALLED_BY_HAND = "installed_by_hand"   # present, but not written by PorySuite
NOT_INSTALLED = "not_installed"
PARTIAL = "partial"
NOT_APPLICABLE = "not_applicable"
UNKNOWN = "unknown"

# ── Kinds ───────────────────────────────────────────────────────────────────
MANUAL = "manual"     # user clicks Install (and maybe Remove) in the window
ONE_WAY = "oneway"    # user clicks Install; there is no undo
AUTO = "auto"         # applied by a feature when first needed; status, maybe Remove


class EnginePatchError(RuntimeError):
    """Raised by install/remove wrappers; the message is user-facing."""


@dataclass(frozen=True)
class PatchStatus:
    state: str
    detail: str = ""


@dataclass(frozen=True)
class PatchSpec:
    key: str
    title: str
    explanation: str              # plain English: what changes in the game, and why
    kind: str
    status: Callable[[str], PatchStatus]
    install: Optional[Callable[[str], str]] = None   # returns a summary
    remove: Optional[Callable[[str], str]] = None    # None = no safe undo
    managed_by: Optional[str] = None                 # AUTO: which tab owns it
    opens_dialog: Optional[str] = None               # MANUAL: handled by its own dialog


# ─────────────────────────────────────────────────────────────────────────────
# Small helpers
# ─────────────────────────────────────────────────────────────────────────────

def _read(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def _bool_status(present: bool, yes: str, no: str,
                 yes_state: str = INSTALLED) -> PatchStatus:
    return PatchStatus(yes_state if present else NOT_INSTALLED,
                       yes if present else no)


# ─────────────────────────────────────────────────────────────────────────────
# Expand ROM to 32 MB (logic moved out of the old Tools-menu handler)
# ─────────────────────────────────────────────────────────────────────────────

_PAD_16MB = "--pad-to 0x9000000"
_PAD_32MB = "--pad-to 0xA000000"


def _makefile(root: str) -> str:
    return os.path.join(root, "Makefile")


def rom_expansion_status(root: str) -> PatchStatus:
    path = _makefile(root)
    if not os.path.isfile(path):
        return PatchStatus(NOT_APPLICABLE, "Makefile not found.")
    content = _read(path)
    if _PAD_32MB in content:
        return PatchStatus(INSTALLED, "The built ROM is padded to 32 MB.")
    if _PAD_16MB in content:
        return PatchStatus(NOT_INSTALLED, "The built ROM is padded to 16 MB.")
    return PatchStatus(NOT_APPLICABLE,
                       "No recognizable --pad-to line; the Makefile has "
                       "been changed by hand.")


def expand_rom(root: str) -> str:
    path = _makefile(root)
    content = _read(path)
    if _PAD_32MB in content:
        return "The ROM is already set to 32 MB — nothing to do."
    if _PAD_16MB not in content:
        raise EnginePatchError(
            "Could not find the expected --pad-to line in the Makefile. "
            "It may have been changed by hand. Nothing was changed.")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content.replace(_PAD_16MB, _PAD_32MB, 1))
    return ("The Makefile now pads the ROM to 32 MB.\n\n"
            "Rebuild with Make Modern to create the larger ROM.")


def shrink_rom(root: str) -> str:
    path = _makefile(root)
    content = _read(path)
    if _PAD_16MB in content:
        return "The ROM is already set to 16 MB — nothing to do."
    if _PAD_32MB not in content:
        raise EnginePatchError(
            "Could not find the 32 MB --pad-to line in the Makefile. "
            "Nothing was changed.")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content.replace(_PAD_32MB, _PAD_16MB, 1))
    return ("The Makefile pads the ROM to 16 MB again.\n\n"
            "If the game's data has already grown past 16 MB, the next "
            "build will fail until the ROM is expanded again.")


# ─────────────────────────────────────────────────────────────────────────────
# Wrappers around the existing patch modules (imported lazily so a broken
# module degrades to one UNKNOWN row instead of killing the window)
# ─────────────────────────────────────────────────────────────────────────────

def _sprite_swap_status(root: str) -> PatchStatus:
    from core import sprite_swap_patch as ssp
    return _bool_status(
        ssp.is_installed(root),
        "Scripts can change any event's sprite, the player's included.",
        "The `setobjectgraphics` script command is not in the engine.")


def _sprite_swap_install(root: str) -> str:
    from core import sprite_swap_patch as ssp
    try:
        return ssp.ensure_sprite_swap_support(root)
    except ssp.SpriteSwapPatchError as exc:
        raise EnginePatchError(str(exc)) from exc


def _sprite_swap_remove(root: str) -> str:
    from core import sprite_swap_patch as ssp
    try:
        return ssp.remove_sprite_swap_support(root)
    except ssp.SpriteSwapPatchError as exc:
        raise EnginePatchError(str(exc)) from exc


def _music_override_status(root: str) -> PatchStatus:
    from core import music_override_patch as mop
    if mop.is_installed(root):
        if mop.installed_by_porysuite(root):
            return PatchStatus(
                INSTALLED,
                "Override Map Music starts its song at once; Back to Map "
                "Music truly restores the map's own.")
        return PatchStatus(
            INSTALLED_BY_HAND,
            "This project's maintainer made the same changes by hand; "
            "PorySuite will not touch them.")
    return PatchStatus(
        NOT_INSTALLED,
        "Override Map Music only stores its song for the next map-music "
        "restart — the line itself is silent.")


def _music_override_install(root: str) -> str:
    from core import music_override_patch as mop
    try:
        return mop.ensure_music_override_support(root)
    except mop.MusicOverridePatchError as exc:
        raise EnginePatchError(str(exc)) from exc


def _music_override_remove(root: str) -> str:
    from core import music_override_patch as mop
    try:
        return mop.remove_music_override_support(root)
    except mop.MusicOverridePatchError as exc:
        raise EnginePatchError(str(exc)) from exc


def _song_guard_status(root: str) -> PatchStatus:
    from core.sound import song_guard
    st = song_guard.detect(root)
    name = getattr(st, "state", str(st))
    mapping = {
        song_guard.INSTALLED: (
            INSTALLED, "The build refuses to overwrite songs that were "
                       "edited outside PorySuite."),
        song_guard.NOT_INSTALLED: (
            NOT_INSTALLED, "Song files are not protected from being "
                           "regenerated."),
        song_guard.PARTIAL: (
            PARTIAL, "Only part of the protection is in place — open the "
                     "dialog to repair it."),
        song_guard.UNSUPPORTED: (
            NOT_APPLICABLE, "This project's audio build is not a shape "
                            "the guard supports."),
    }
    state, detail = mapping.get(name, (UNKNOWN, f"Status: {name}"))
    return PatchStatus(state, detail)


def _deunown_status(root: str) -> PatchStatus:
    from core import deunown_patch
    if deunown_patch.has_unown_mechanism(root):
        return PatchStatus(NOT_INSTALLED,
                           "The letter-form system is still in the engine.")
    return PatchStatus(INSTALLED,
                       "The letter-form system is gone (or was never there).")


def _deunown_install(root: str) -> str:
    from core import deunown_patch
    try:
        result = deunown_patch.apply_deunown(root)
    except deunown_patch.DeUnownError as exc:
        raise EnginePatchError(str(exc)) from exc
    changed = result.get("changed") if isinstance(result, dict) else None
    count = len(changed) if changed else 0
    return (f"Removed the letter-form system ({count} files changed).\n\n"
            f"Rebuild the game, and use File → Refresh so every editor "
            f"reloads.")


# ── Automatic patches: read-only probes ─────────────────────────────────────

def _footprint_status(root: str) -> PatchStatus:
    from core import footprint_engine_patch
    return _bool_status(footprint_engine_patch.is_engine_installed(root),
                        "Species can show footprints in the dex.",
                        "Installs the first time a footprint is saved.")


def _npc_pause_status(root: str) -> PatchStatus:
    from core import npc_pause_engine_patch
    return _bool_status(npc_pause_engine_patch.is_engine_installed(root),
                        "NPCs pause their routes while spoken to.",
                        "Installs alongside the footprint engine when needed.")


def _sprite_depth_status(root: str) -> PatchStatus:
    from core import sprite_depth_patch
    return _bool_status(sprite_depth_patch.is_sprite_depth_fix_applied(root),
                        "Tall sprites sort against the player correctly.",
                        "Installs the first time a new sprite is added.")


def _anim_tables_status(root: str) -> PatchStatus:
    path = os.path.join(root, "src", "data", "object_events",
                        "object_event_anims.h")
    if not os.path.isfile(path):
        return PatchStatus(NOT_APPLICABLE, "object_event_anims.h not found.")
    present = "PorySuite-Z generic loop tables" in _read(path)
    return _bool_status(present,
                        "Shared animation tables for looping sprites exist.",
                        "Installs when a sprite animation first needs them.")


def _trainer_flags_status(root: str) -> PatchStatus:
    from core import trainer_class_flags_patch
    return _bool_status(trainer_class_flags_patch.is_installed(root),
                        "Trainer classes carry PorySuite's behavior flags.",
                        "Installs the first time a trainer is saved.")


def _tod_encounters_status(root: str) -> PatchStatus:
    from core import wild_encounter_tod_patch
    return _bool_status(wild_encounter_tod_patch.is_applied(root),
                        "Wild encounters can differ by time of day.",
                        "Installs when a map's encounters become time-aware.")


def _form_system_status(root: str) -> PatchStatus:
    path = os.path.join(root, "include", "pokemon.h")
    if not os.path.isfile(path):
        return PatchStatus(NOT_APPLICABLE, "include/pokemon.h not found.")
    return _bool_status("GetFormSpeciesId" in _read(path),
                        "Species can have alternate forms.",
                        "Installs the first time a form is added.")


def _dowp_status(root: str) -> PatchStatus:
    from core import dynamic_ow_pal_patch
    return _bool_status(dynamic_ow_pal_patch.is_dowp_enabled(root),
                        "Overworld sprites load their own palettes "
                        "dynamically.",
                        "Off — sprites use the fixed vanilla palette slots.")


def _gender_dialogue_status(root: str) -> PatchStatus:
    # The PATCH here is turning vanilla's gender tinting OFF: stock FireRed
    # colors NPC dialogue red/blue by speaker, and PorySuite can pin it to
    # the standard dark text instead.
    from core import text_coloring_patch
    return _bool_status(
        not text_coloring_patch.read_gender_dialogue_enabled(root),
        "Dialogue always uses the standard dark text color.",
        "Stock behavior — dialogue is tinted red/blue by speaker gender.")


def _prize_money_status(root: str) -> PatchStatus:
    from core import battle_economy_patch
    mult = battle_economy_patch.read_prize_multiplier(root)
    if mult == 4:
        return PatchStatus(NOT_INSTALLED,
                           "Battle prize money is the stock ×4.")
    return PatchStatus(INSTALLED, f"Battle prize money is ×{mult} "
                                  f"(stock is ×4).")


def _egg_species_status(root: str) -> PatchStatus:
    from core import egg_species
    st = egg_species.status(root)
    return PatchStatus(st.state, st.detail)


def _evolution_capacity_status(root: str) -> PatchStatus:
    from core import evolution_capacity as ec
    cap = ec.read_capacity(root)
    if cap is None:
        return PatchStatus(NOT_APPLICABLE, f"No {ec.CONSTANT} in this "
                           "project's headers.")
    top, _who = ec.most_used(root)
    detail = (f"Room for {cap} evolutions per species (stock FireRed: "
              f"{ec.VANILLA_CAPACITY}); the most any species uses is {top}.")
    return PatchStatus(INSTALLED if cap > ec.VANILLA_CAPACITY
                       else NOT_INSTALLED, detail)


def _egg_species_remove(root: str) -> str:
    from core import egg_species
    try:
        return egg_species.remove(root)
    except egg_species.EggPatchError as exc:
        raise EnginePatchError(str(exc)) from exc


# ─────────────────────────────────────────────────────────────────────────────
# The registry
# ─────────────────────────────────────────────────────────────────────────────

_SPECS: List[PatchSpec] = [
    # ── Install on demand ───────────────────────────────────────────────
    PatchSpec(
        key="expand_rom",
        title="32 MB ROM",
        explanation=(
            "Pads the built ROM to 32 MB instead of 16 MB — needed once "
            "music, sprites and other data outgrow the smaller size. One "
            "line in the Makefile."),
        kind=MANUAL,
        status=rom_expansion_status,
        install=expand_rom,
        remove=shrink_rom,
    ),
    PatchSpec(
        key="song_guard",
        title="Song Build Protection",
        explanation=(
            "Makes the build refuse to regenerate song files that were "
            "edited outside PorySuite, so hand-tuned music can't be "
            "silently overwritten. Adds a guard script to the audio "
            "build."),
        kind=MANUAL,
        status=_song_guard_status,
        opens_dialog="song_guard",
    ),
    PatchSpec(
        key="sprite_swap",
        title="Sprite Swap script command",
        explanation=(
            "Adds a `setobjectgraphics` script command so an event script "
            "can change any character's sprite mid-scene — the player "
            "included. Used by EVENTide's \"Change Graphic\" command. "
            "Touches 3 engine files."),
        kind=MANUAL,
        status=_sprite_swap_status,
        install=_sprite_swap_install,
        remove=_sprite_swap_remove,
    ),
    PatchSpec(
        key="music_override",
        title="Music Override",
        explanation=(
            "Makes EVENTide's \"Override Map Music\" command play its song "
            "the moment it runs and keep it for the rest of the visit, and "
            "makes \"Back to Map Music\" truly restore the map's own song. "
            "Without it, the override line is silent where it runs. "
            "Touches 1 engine file."),
        kind=MANUAL,
        status=_music_override_status,
        install=_music_override_install,
        remove=_music_override_remove,
    ),
    PatchSpec(
        key="evolution_capacity",
        title="Evolutions per species",
        explanation=(
            "How many evolutions each species can have (EVOS_PER_MON; stock "
            "FireRed has room for 5). Raising it costs a little ROM and "
            "nothing in RAM or save files. The window checks every engine "
            "function that reads the evolution table before changing the one "
            "number."),
        kind=MANUAL,
        status=_evolution_capacity_status,
        opens_dialog="evolution_capacity",
    ),
    # ── One-way ─────────────────────────────────────────────────────────
    PatchSpec(
        key="deunown",
        title="Remove the Unown letter-form system",
        explanation=(
            "Strips the special engine plumbing that gives Unown its 28 "
            "letter forms, freeing those code paths for projects that "
            "replace the species. This cannot be undone."),
        kind=ONE_WAY,
        status=_deunown_status,
        install=_deunown_install,
    ),
    # ── Applied automatically by features ───────────────────────────────
    PatchSpec(
        key="footprint_engine", title="Footprint engine",
        explanation="Lets species show a footprint in the dex.",
        kind=AUTO, status=_footprint_status,
        managed_by="Overworld Graphics tab"),
    PatchSpec(
        key="npc_pause", title="NPC route pausing",
        explanation="NPCs pause their walking routes while spoken to.",
        kind=AUTO, status=_npc_pause_status,
        managed_by="Overworld Graphics tab"),
    PatchSpec(
        key="sprite_depth", title="Sprite depth fix",
        explanation="Tall overworld sprites sort against the player "
                    "correctly.",
        kind=AUTO, status=_sprite_depth_status,
        managed_by="Overworld Graphics tab"),
    PatchSpec(
        key="anim_tables", title="Shared animation tables",
        explanation="Generic looping/directional animation tables that "
                    "sprite animations reuse.",
        kind=AUTO, status=_anim_tables_status,
        managed_by="Overworld Graphics tab"),
    PatchSpec(
        key="trainer_class_flags", title="Trainer class flags",
        explanation="Extra per-class flags PorySuite's trainer editor "
                    "writes.",
        kind=AUTO, status=_trainer_flags_status,
        managed_by="Trainers tab"),
    PatchSpec(
        key="tod_encounters", title="Time-of-day encounters",
        explanation="Wild encounter tables that change with the clock.",
        kind=AUTO, status=_tod_encounters_status,
        managed_by="Wild Encounters tab"),
    PatchSpec(
        key="form_system", title="Alternate forms system",
        explanation="Lets a species have alternate forms.",
        kind=AUTO, status=_form_system_status,
        managed_by="Pokemon tab"),
    PatchSpec(
        key="dowp", title="Dynamic overworld palettes",
        explanation="Overworld sprites load their own palettes instead of "
                    "sharing fixed slots.",
        kind=AUTO, status=_dowp_status,
        managed_by="Overworld Graphics tab (Enable/Disable buttons)"),
    PatchSpec(
        key="gender_dialogue", title="Uniform dialogue color",
        explanation="Turns off stock FireRed's red/blue gender tint so all "
                    "NPC dialogue uses the standard text color.",
        kind=AUTO, status=_gender_dialogue_status,
        managed_by="Config tab"),
    PatchSpec(
        key="egg_species", title="Egg Species table",
        explanation="Eggs hatch as the species chosen per Pokémon, instead "
                    "of stock FireRed's walk back through the evolution "
                    "table (which devolution and transformation rows "
                    "confuse). Optional: projects without it keep stock "
                    "breeding. Remove puts stock GetEggSpecies back and "
                    "keeps the table file.",
        kind=AUTO, status=_egg_species_status, remove=_egg_species_remove,
        managed_by="Pokemon tab (Breeding box, Egg species → Set up…)"),
    PatchSpec(
        key="prize_money", title="Battle prize multiplier",
        explanation="How much prize money battles pay out.",
        kind=AUTO, status=_prize_money_status,
        managed_by="Config tab"),
]


def available_patches() -> List[PatchSpec]:
    """Every registered patch, manual entries first, in display order."""
    return list(_SPECS)


def scan_all(root: str) -> dict:
    """{key: PatchStatus or None} — one broken probe is None, not a crash."""
    out = {}
    for spec in _SPECS:
        try:
            out[spec.key] = spec.status(root)
        except Exception:
            out[spec.key] = None
    return out
