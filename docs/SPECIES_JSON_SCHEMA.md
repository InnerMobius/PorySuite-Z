# Species Data JSON — schema `porysuite-z.species-data`, version 2

PorySuite-Z can export a project's species data to a JSON file and import it back.
People can use the file to review a roster, balance it in a spreadsheet or script, or let
an AI assistant analyse and edit it, then bring the changes back into the editor safely.

- **Export:** the *Export JSON…* button under the Pokémon editor's species list, *Tools →
  Export Species Data (JSON)…*, or right-click a species → *Export to JSON…*. Choose the
  species shown in the editor, its whole evolution family (as the Evo Family tab groups it,
  with each member's forms), a ticked selection, or the entire roster. Unsaved edits are
  included. The project is not changed.
- **Import:** the *Import JSON…* button, *Tools → Import Species Data (JSON)…*, or
  right-click → *Import from JSON…*. PorySuite-Z checks every value against the open
  project and shows a preview.
  Pick the species and kinds of data to apply; *Apply to editor* puts them into the
  Pokémon editor as **unsaved edits**. *File → Save* writes them to the project like any
  other edit; *F5* discards them.

The implementation is `core/species_json.py`.

## Ground rules

| Rule | What it means |
|---|---|
| Missing = unchanged | A species, group or field that is not in the file is left exactly as it is. |
| Empty list = clear | `"egg_moves": []` removes every egg move. `"evolutions": []` removes every evolution. |
| Nothing is corrected | A value the project cannot hold is an **error** that names the field and the reason. Nothing is truncated, clamped, substituted or skipped. |
| All or nothing | Every selected species and group is checked first. One error anywhere blocks the whole import. Untick the problem species or data, or fix the file. |
| Unchanged is never an error | A value equal to the project's current value is not re-checked and is not a change. An unchanged export → import round trip changes nothing, byte for byte. |
| Identities are fixed | Species are matched by constant. Name, numeric species ID, Pokédex constant and number, and a form's base species must match the project. The import never creates, renames or renumbers species. Use the Rename tools first. |
| Limits come from the project | Ranges, list sizes and text lengths are read from the open project's own headers, not from vanilla. See `engine_limits` in any export. |
| Conflicts are detected | Each group carries a fingerprint of its value at export. If the project's value changed since then and the file would change it, the import reports a conflict. The preview has an option to let the file win. |

## Top level

```json
{
  "schema": "porysuite-z.species-data",
  "schema_version": 2,
  "generator": {"application": "PorySuite-Z", "version": "0.1.59b"},
  "exported_at": "2026-12-28T14:03:11+00:00",
  "project": {"name": "pokefirered"},
  "scope": "single | family | selection | all",
  "engine_limits": { ... },
  "unsupported": {"innates": "this project has no innate ability system ..."},
  "source_check": { ... },
  "reference": { ... },
  "reference_fingerprints": { ... },
  "species": { "SPECIES_BULBASAUR": { ... }, ... },
  "notes": "optional free text, ignored by the import"
}
```

Only `schema`, `schema_version` and `species` decide what the import does. `scope` is a
description: `family` makes the preview say whose evolution family the file holds. `engine_limits`,
`unsupported`, `source_check`, `reference` and the metadata are for people and tools reading the file.
Any other top-level key is refused, so a typo cannot be silently ignored; use `notes` for
remarks.

`unsupported` (present only when needed) names the groups the whole project cannot have,
with the reason: `innates` on a project without an innate ability system, `dex_membership`
when the game's Regional Pokédex could not be read.

A file with a different `schema` is refused. Versions 1 and 2 are read. Version 2 only
added information (numeric species IDs, `dex_membership`, `form_data`, `derived`,
`unsupported`) and lists innates without `ABILITY_NONE` padding; a version 1 file's padded
innate list means the same as the unpadded one.

## A species record

Keyed by the species constant. Forms of a species are records of their own, keyed by the
form constant, with `identity.form_of` naming the base species.

```json
"SPECIES_BULBASAUR": {
  "identity": {
    "constant": "SPECIES_BULBASAUR",
    "name": "BULBASAUR",
    "species_id": 1,
    "national_dex_constant": "NATIONAL_DEX_BULBASAUR",
    "national_dex_number": 1
  },
  "base_stats": {"baseHP": 45, "baseAttack": 49, "baseDefense": 49,
                 "baseSpeed": 45, "baseSpAttack": 65, "baseSpDefense": 65},
  "types": ["TYPE_GRASS", "TYPE_POISON"],
  "abilities": ["ABILITY_OVERGROW", "ABILITY_NONE", "ABILITY_NONE"],
  "ev_yield": {"evYield_HP": 0, "evYield_Attack": 0, "evYield_Defense": 0,
               "evYield_Speed": 0, "evYield_SpAttack": 1, "evYield_SpDefense": 0},
  "catch_and_exp": {"catchRate": 45, "expYield": 64},
  "held_items": {"itemCommon": "ITEM_NONE", "itemRare": "ITEM_NONE"},
  "breeding": {"genderRatio": 32, "eggCycles": 20,
               "eggGroups": ["EGG_GROUP_MONSTER", "EGG_GROUP_GRASS"]},
  "growth": {"growthRate": "GROWTH_MEDIUM_SLOW", "friendship": 70},
  "appearance": {"bodyColor": "BODY_COLOR_GREEN", "noFlip": "FALSE"},
  "safari": {"safariZoneFleeRate": 0},
  "evolutions": [{"method": "EVO_LEVEL", "param": 16,
                  "targetSpecies": "SPECIES_IVYSAUR"}],
  "level_up_moves": [{"level": 1, "move": "MOVE_TACKLE"}, ...],
  "tm_hm_moves": [{"machine": "TM06", "move": "MOVE_TOXIC"}, ...],
  "tutor_moves": [{"move": "MOVE_BODY_SLAM"}, ...],
  "egg_moves": [{"move": "MOVE_LIGHT_SCREEN"}, ...],
  "pokedex_entry": {"categoryName": "SEED",
                    "description": "There is a plant seed on its back right\nfrom the day this POKéMON is born.\nThe seed slowly grows larger."},
  "pokedex_size": {"height": 7, "weight": 69, "pokemonScale": 356,
                   "pokemonOffset": 16, "trainerScale": 256, "trainerOffset": -2},
  "dex_membership": {"regional_dex": false},
  "derived": {"base_stat_total": 318, "in_national_dex": true,
              "hoenn_dex_constant": "HOENN_DEX_BULBASAUR",
              "regional_dex_number": null},
  "assets": {"front_pic": {"symbol": "gMonFrontPic_Bulbasaur",
                           "png": "graphics/pokemon/bulbasaur/front.png"}, ...},
  "fingerprints": {"base_stats": "9f2c…", ...},
  "notes": "optional free text, ignored by the import"
}
```

Field names inside the groups are the project's own (`baseHP`, `eggGroups`, …), so they
match the game source and stay stable.

`identity.species_id` is the species' number from `include/constants/species.h`
(`SPECIES_X (NUM_SPECIES + 3)` is worked out). It is left out if the header does not give
one. A form record has `identity.form_of` instead of the Pokédex fields.

### Empty, missing and unsupported

Every group a species can have is exported, even when it is empty: `"evolutions": []`
means the species really has no evolutions, `"innates": []` that it has no innates. When a
species *cannot* have a group, the group is left out and `unsupported` says why, so a
missing group is never mistaken for an empty one:

```json
"unsupported": {
  "evolutions": "its species ID (440) is past the end of the game's evolution table, gEvolutionTable[NUM_SPECIES] (412 rows)",
  "pokedex_entry": "alternate forms share their base species' Pokedex entry (SPECIES_X)"
}
```

Reasons include: a species ID past the end of the evolution or innate table (both are
measured from the project, so a project that enlarged its evolution table exports
evolutions for its added species); alternate forms, which use their base species'
innates and Pokédex entry; a species outside the National Pokédex or with no place in
the Hoenn (Regional) order; a species with no learnset in the project data. Importing a
group listed in `unsupported` is refused with that reason. The import never reads
`unsupported` itself.

### `derived`

Figures worked out from the data, for reading only: `base_stat_total`, and for base
species `in_national_dex`, `hoenn_dex_constant` and `regional_dex_number` (`null` when
outside the Regional Pokédex). The import never reads `derived`; edit the stats, and the
total follows.

### Groups the import can change

| Group | Shape | Checked against |
|---|---|---|
| `base_stats`, `ev_yield`, `catch_and_exp`, `safari` | object of whole numbers | the field's C type in `struct SpeciesInfo` (`include/pokemon.h`), e.g. `u8` → 0–255, `u16 x:2` → 0–3 |
| `breeding` | `genderRatio`, `eggCycles` (numbers), `eggGroups` (list) | C type; `EGG_GROUP_*` constants of the project; the list keeps its number of slots |
| `growth` | `growthRate` (constant), `friendship` (number) | `GROWTH_*` constants; C type |
| `appearance` | `bodyColor` (constant), `noFlip` (`"TRUE"`/`"FALSE"`) | `BODY_COLOR_*` defines; the constant's value must fit the bitfield |
| `held_items` | `itemCommon`, `itemRare` | item constants of the project |
| `types` | list | `TYPE_*` constants; same number of slots as the project |
| `abilities` | list | ability constants; same number of slots as the project; the ability's id must fit the field |
| `innates` | list of the species' real innate abilities (`[]` = none) | only on projects with an innate ability system, base species only; at most the project's innate slots. The editor pads empty slots with `ABILITY_NONE` in memory; the file lists only real innates, and an `ABILITY_NONE` entry in a file is read as an empty slot |
| `evolutions` | list of `{method, param, targetSpecies}` | see below |
| `level_up_moves` | list of `{level, move}` | move exists; level 0–`MAX_LEVEL` and within the learnset packing; the move's id fits the packing |
| `tm_hm_moves` | list of `{machine, move}` | `machine` is a TM/HM the project defines (`ITEM_TM06_TOXIC` → `TM06`) and teaches exactly `move`; no duplicates |
| `tutor_moves` | list of `{move}` | the move is in the project's tutor list; no duplicates |
| `egg_moves` | list of `{move}` | move exists; no duplicates; at most `EGG_MOVES_ARRAY_COUNT` |
| `pokedex_entry` | `categoryName`, `description` | see Text |
| `pokedex_size` | `height`, `weight`, `pokemonScale`, `pokemonOffset`, `trainerScale`, `trainerOffset` | C type in `struct PokedexEntry`; negative values only for fields the project already stores negatives in (they wrap, as vanilla's `trainerOffset = -2` does) |
| `dex_membership` | `{"regional_dex": true/false}` | base species with a place in the game's Hoenn order. `true` moves the species to the end of the Regional Pokédex, `false` to just past its end, exactly like the species page's *In Regional Dex* tick; nothing else is reordered. Use the Regional Dex tab to choose positions. National Pokédex membership is not imported (it is shown in `identity` and `derived`) |

Values must be JSON whole numbers where a number is expected: `45`, not `"45"`, `45.0`
or `true`. Constants are strings.

A species that has no table entry the game can be written to (no learnset row, no
evolution row for a form, a `species_info.h` entry that is a macro) is refused for that
group with the reason, rather than having the change silently go nowhere.

Lists are written exactly as given. Level-up moves keep their order (moves at the same
level are taught in list order). An entry that is already in the project, exactly as it
is, keeps any extra keys the project stores on it.

### Evolutions

Each row is `{"method": "EVO_…", "param": …, "targetSpecies": "SPECIES_…"}`.

- At most `EVOS_PER_MON` rows (read from the project).
- `method` must be an evolution method the project defines; `targetSpecies` a species it
  defines.
- `param` by method: level methods 1–`MAX_LEVEL`; `EVO_BEAUTY` 0–255; item methods an
  item constant other than `ITEM_NONE`; friendship and trade methods a number (the game
  ignores it; use 0); any other method a number that fits the `param` field or a constant
  the project defines.
- Branching evolutions, several methods to the same target, transformations into another
  family and cycles (an item that turns a species back into an earlier one) are all
  carried exactly as written. Rows are never merged, reordered or deduplicated.

### Text

- `categoryName`: one line, at most the project's `categoryName` buffer minus its end
  marker, measured in encoded bytes from `charmap.txt` (11 in vanilla).
- `description`: lines separated by `\n`, at most 3 lines (as the editor allows), each
  no longer than the line length the project's own `pokedex_text_fr.h` uses.
- Every character must exist in the project's `charmap.txt`, and every `{CODE}` must be
  a code it defines. `"` and `\` are refused because they cannot be written into the
  text source as they are.

### Read-only groups

Exported for information. The import compares them with the project and never writes
them. If the file's copy was edited, the import is refused with an explanation; if only
the project changed since the export, the file's copy is ignored with a warning.

| Group | Contents |
|---|---|
| `form_data` | how a species is tied to its forms: `forms` (the forms the editor keeps under a base species), `form_species_table` (`name` and `members` from `form_species_tables.h`) and `form_change_table` (`name` and `entries` of `{method, target, param}` from `form_change_tables.h`). Forms are added, linked and given form changes with the Pokémon editor's form tools. |
| `assets` | the species' graphics symbols and files. Graphics are changed in the Graphics tab; this feature does not export or import graphics, cries or other assets. |
| `other_properties` | `species_info` fields PorySuite-Z does not write to the game (project-specific data). |
| `other_learnset_entries` | learnset entries with methods the editor does not edit. |
| `record_extras` | other data stored with the species record (for example nested forms). |

## `fingerprints`

`fingerprints[group]` is the first 16 hex digits of the SHA-256 of the group's value at
export (JSON with sorted keys, no spaces, UTF-8). The import compares it with the
project's current value. A file without fingerprints can still be imported, but changes
made in the project since the export cannot be detected, and the preview says so.

## `engine_limits`

What the open project allows, read from its headers: `evos_per_mon`, `max_level`,
`pokemon_name_length`, `category_name_max_bytes`, `dex_description_max_lines`,
`dex_description_line_chars`, `max_level_up_moves_relearnable` (the Move Relearner stops
after this many, `null` when it reads everything; more is a warning), `egg_moves_array_count`, `level_up_level_max`,
`level_up_move_id_max`, `innate_slots`, and per-field `c_type` / `min` / `max` for
`species_info_fields`, `pokedex_entry_fields` and `evolution_fields`. A `null` means the
project's header did not say; the import then refuses changes it cannot check.

Ability implementation status is not exported: PorySuite-Z has no reliable record of
whether an ability's battle effect is implemented (it can only find where the ability's
constant appears in the source), so the file does not claim one.

## `reference`

Read-only tables from the project, so a person or tool can work with the species data
without the source: `types`, `type_effectiveness` (each listed attacker/defender pair
with its multiplier; unlisted pairs are 1×; rows with `ignored_after_foresight: true`
are the immunities Foresight removes), `type_effectiveness_multipliers`,
`evolution_methods`, `egg_groups`, `growth_rates`, `body_colors`, `abilities`, `moves`
(every field the project stores, plus the description), `items`, `tm_hm` (machine →
move) and `tutor_moves`. `reference_fingerprints` lets the import warn when a table
changed since the export; it never blocks on that alone.

A move's `id` is the game's number for it (`include/constants/moves.h`). Exports made before
this was corrected hold numbers one higher.

## `source_check`

Says whether the reference tables are complete. The import ignores it.

| Key | Meaning |
|---|---|
| `complete` | `true` when nothing below needs attention |
| `exported` | how many moves, abilities and items the tables hold (the empty "none" entry included) |
| `used_but_not_listed` | moves, abilities or items that a species, machine or tutor uses, but the tables lack |
| `changed_since_opening` | what changed in the project's files after the project was opened and is not in this file (only the exported species and the shared tables); `null` when it was not checked |
| `defined_without_data` | constants the source defines that have no data; unused item numbers are normal and do not make a file incomplete |
| `not_defined_in_source` | entries whose constant the source does not define |

The export window shows such gaps and asks before it writes the file.

## Typical workflows

**Rebalance a few species.** Export a selection, edit numbers, import, read the preview,
apply, test in the editor, save.

**Let a tool or AI propose changes.** Export the roster. The `reference` and
`engine_limits` sections give it everything it needs to stay inside the game's rules.
Remove the groups it should not touch (missing = unchanged), then import; anything
outside the rules is listed with its reason and nothing is applied until it is fixed.
