# PorySuite-Z

A unified PyQt6 editor for **pokefirered** decomp projects. Data editing (species, items, moves, trainers, abilities), event/script editing (NPCs, triggers, signs, map scripts), sound editing (songs, instruments, voicegroups, piano roll), overworld sprite editing, battle-animation editing, shop editing (mart contents, with create/delete and a jump to the NPC that opens each shop), and Porymap integration — all in one window with an RPG Maker XP-style toolbar.

All edits are written back into the project's canonical `src/`, `include/`, and `data/` files so `make` builds stay stable.

---

> **AI Disclosure:** The vast majority of this codebase was written with [Claude](https://claude.ai) (Anthropic's AI assistant). The human developer (InnerMobius) directs the architecture, tests all features, and makes final decisions — but Claude writes most of the code. This project originally forked from [jschoeny's PorySuite](https://github.com/jschoeny/PorySuite), but has been almost entirely rewritten — very little of the original code remains. If AI-assisted code is a dealbreaker for you, this isn't your project.

> **This application is in beta.** While functional, it may contain bugs that can corrupt or break your project files. **ALWAYS keep backups of your decomp project** (use git!) and test thoroughly after every editing session. You are responsible for verifying that your project still compiles and behaves correctly. The authors are not responsible for any lost or damaged work.

---

## Getting Started

### Requirements

- Python 3.10+
- A [pokefirered](https://github.com/pret/pokefirered) decomp project

That's it. PorySuite handles the rest -- the built-in **Setup Wizard** installs PyQt6, all Python dependencies, MSYS2, devkitPro, agbcc, and the required build tools automatically on first run.

### Installation

```bash
pip install -r requirements.txt
```

Or just launch it and let the Setup Wizard handle dependencies:

```bash
python app.py
```

You can also use `LaunchPorySuite.bat` on Windows.

### First Launch

On first run, the **Project Selector** window appears. Use **Open Existing Project** to point PorySuite at your pokefirered project directory. If build tools aren't detected, the Setup Wizard will walk you through installing everything.

The Project Selector keeps a recent-projects list — hover any entry for a path tooltip and click the small **×** on the right to remove it from the list (the project on disk is left alone). Once a project is open, **File → Quit to Launcher** returns to the Project Selector without restarting the app, so switching between projects is one click.

![Launcher](launcher.png)

---

## Editor Pages

PorySuite-Z's editor pages are accessible from the RPG Maker XP-style icon toolbar:

### Pokemon

Full species editor. Its sub-tabs include:

- **Info** -- Species name, Dex number, category, description, types, abilities (including hidden), held items, gender ratio, egg groups/cycles, catch rate, friendship, growth rate, EXP yield, flags (Legendary, Mythical, etc.) with front sprite and animated icon preview. On projects whose engine supports it, an **Innate Abilities** group lets you assign up to three extra passive abilities per species. Multi-form species (Unown, Deoxys, Castform) get a **Normalize this species…** button that collapses them to a single, normal, editable sprite so they can be edited like any other mon
- **Stats** -- Base stats (HP/ATK/DEF/SP.ATK/SP.DEF/SPEED) and EV yields
- **Graphics** -- Battle scene preview (front/back sprites over background with shadow), Player Y/Enemy Y/Enemy Altitude, Normal and Shiny palette editors (16-swatch rows with color picker AND **drag-to-reorder** — drop on the leftmost slot to choose which color is transparent; the front/back PNGs are reindexed automatically on save), Import Palette from PNG, **Import .pal File**, Menu Icon with animated preview and palette index selector, footprint preview, Open Graphics Folder. Saving a species' art also points the game's picture, palette and icon tables at it when they still show a "?" placeholder; a yellow note appears when the game shows a placeholder although the species' own art is in its folder, with **Use This Art in the Game** and **Check Every Species...** to connect it on the next Save. **Item Animation Positions...** (under the battle preview) opens a resizable window that previews the scene the game shows when a TM/HM or an item is used on the Pokemon from the bag — the real background, front sprite and item icon, placed with the game's own maths at each of its four zoom levels. Drag the disc or item (or type the numbers, or nudge one pixel at a time), set the monster's Y offset, step through species with Previous/Next, then Apply (ordinary items show a centre crosshair and are drawn see-through, with an opacity slider that is never saved; a species with one row per game version is edited on the row the project builds, and can be merged into one row); File → Save writes only the numbers you changed
- **Cry** -- Import a `.wav` for the species' cry and compare versions side by side: each lists its ROM size, sample rate and quality, and plays the way the game will, at the game's volume. The top of the page shows the front sprite and the sample rate, storage, ROM size, length and loudness (next to stock cries, the way ears hear it) of the cry as your last build stored it, and says when a saved change has not been built yet. A colored badge tells a cry FireRed came with (Vanilla, green) from one that was replaced or edited (Modified, purple), and says when other cries have the exact same sound. Stereo files and other sample rates are converted for you, and importing offers to match the volume of other cries and cut silence from the start and end (both on by default). Includes volume, trim, fade-out and hiss controls. Nothing is written until you save, and the original sound is kept in `sound/cry_sources/` so a smaller cry can be made bigger again later. A checkbox at the bottom of the Info tab plays each species' cry as you select it in the list (on by default). Those copies use disk space only, never ROM, and the page shows how much

**Right-click a species** in the list for the form and artwork tools:

- **Add Form...** -- Create an alternate form, either with its own artwork (its own graphics folder, edited independently of the base species) or sharing the base species' sprite sheet as an extra frame.
- **Form Change Triggers...** -- Rules table for how and when the species changes form. The table fills in with the species' existing forms, and the trigger list is read from the project's own form-change types, so a project that added its own triggers sees them. Rules that don't have a trigger yet show as **Undefined**. When the project's rules have more conditions, such as an ability, a level or the form to start from, each gets a column.
- **Set Female Art...** -- Give the species different female artwork, so male and female look different in battle. Pick the female front sprite, back sprite, and optionally the normal and shiny palettes; they must be the same kind of indexed PNG as the species' normal sprites. Cancel any picker to keep the normal art as a placeholder in that slot and drop the real file in later. Re-running it on a species repairs an existing entry rather than adding a second one. Species without female artwork are completely unaffected.

Right-clicking a **form** row instead offers **Delete Form** and the same **Form Change Triggers...**.

The four move lists (**Level-Up**, **TM / HM**, **Tutor** and **Egg Moves**) label every move on its row, and Level-Up and Egg Moves also inside the open dropdown, so a move can be judged while picking it: type, PP, the level range at which species usually learn it (Basic, Mid or Advanced), its strength, how rare it is, and whether it is usually or only a TM, HM, tutor or egg move. Apart from type and PP, which are the project's own, the labels describe the move in vanilla FireRed, so they stay reliable while a project's own move lists are unfinished. The bar above the list switches the notes on or off and folds out **Move details** (exact figures for the move you click or point at) or **What the notes mean**. **Clear All** on the Level-Up and Egg Moves tabs empties that list for the open species, after asking.

**TM / HM** and **Tutor** list every machine and tutor move the project has, whether or not the species can learn it; tick the ones it can. Search by machine or move, filter by type, category or whether it can learn it, and click a column title to sort. **Check All** and **Uncheck All** change only the rows shown. **Edit the whole family…** opens the same list for every member of the evolution family side by side, where whole rows, columns or everything shown can be ticked at once.

**TM/HM assignments…** shows which move each machine teaches. **Change move…** gives a machine another move, and asks whether the species that could use it keep it. The move list, the item's text and the disc colour are updated together, after showing what will change and making a backup. Adding and removing machines needs a project that builds everything from one list (`FOREACH_TM`), as pokeemerald-expansion does; for other projects, such as vanilla FireRed, the window says why.

Evolution chain editor with species, method, and parameter fields. Play Cry button for audio preview, which plays the cry the way the game does.

![Pokemon Info](pokemon.png)

![Species Graphics](species%20graphics.png)

### Pokedex

National and Regional Dex editors. Add, remove, and reorder entries. Each entry shows a detail panel with classification, height/weight, description, and a **size comparison** card. Its preview draws the Pokédex SIZE page the way the game does: the project's own frame, the project's own player picture (boy or girl), and both silhouettes at their stored scale and offset, including any art that pokes past the frame, with a line saying by how many pixels. All four values can be edited directly. An optional **Auto-fit to frame** button works them out from the entry's height so both sprites stand true to size inside the frame, and reports exactly what it changed; it only runs when clicked. Projects whose game sizes the comparison automatically (a `POKEDEX_SIZE_AUTO_FIT` switch) keep the four values untouched and are marked as not using them. **Wild Encounters card** showing where each species can be found — method type (Grass, Water, Fishing, Rock Smash) with color-coded dots, friendly map names, and level ranges. Data parsed from `wild_encounters.json` with multi-floor merging and fishing rod sub-groups. Play Cry button.

![Pokedex](pokedex.png)

### Moves

Searchable and filterable move list. Detail editor includes: display name, power, accuracy, PP, type (color-coded), category (Physical/Special/Status with Gen 3 auto-calculation), target, effect description with per-line character limits (42 chars x 3 lines), and move flags. The flags, targets, effects and name length offered are the ones your project defines, and a project that gives each move its own category gets a category dropdown. Changing a move's animation here is saved to the project's animation table.

**Distribution…** opens a table of every move in the project: number, type, category, power, accuracy and PP; how many species learn it by level-up, from a machine, from a tutor and as an egg move; how many different species that makes; and which machine or tutor teaches it. Click a move to see the species themselves. Filters find moves no species learns, moves nothing teaches, and machines or tutor moves that were not found anywhere in the game's maps and scripts. **Export CSV…** and **Export JSON…** write the rows shown, with the species behind every number.

![Moves](moves.png)

### Items

Searchable item list with a detail editor for each entry: constant name, display name, price, pocket type, item type, hold effect, field/battle use functions, description, and auto-resolved icon previews. Includes an **editable icon picker** -- change which sprite an item displays by picking from a dropdown of all available icons with thumbnails. Changes are saved to `item_icon_table.h`. An **"Open Icon in Folder"** button opens the current icon's PNG in your OS file manager for easy editing.

The hold effects offered are the ones your project defines, including those it added. A comment beside an effect in the project's header is shown under **Param**, and one such as `param = TYPE_*` adds a list of names next to the number. Values the page cannot show as a number are left as they are.

If the project has the move Fling and keeps a throw power for each item in a source table, a **Fling Power** box appears under the hold effect. Projects without such a table do not see it.

The **Rename…** button renames the selected item in one step: its in-game name, its constant, or both. The dialog opens showing the current name and constant, and only the box you edit changes — fixing a name's capitalisation (`POTION` to `Potion`) leaves the constant alone. A constant rename is staged and applied to every reference in the project on Save, and the item keeps its place in the item table; until then the list shows the old constant, and opening Rename on the item again lets you cancel the staged rename without losing other unsaved edits. Pokémon, moves, abilities and trainers are renamed the same way.

![Items](items.png)

### Abilities

Searchable ability browser with detail panel:

- Display name (12-char limit with counter), constant name (read-only, renamed via Rename button), description (52-char limit with overflow highlighting)
- **Visual Battle Effect Editor** -- Pick a category (Status Immunity, Contact Status, Type Absorb, Weather, Stat Boost, Intimidate, Contact Recoil, Pinch Type Boost, Type Immunity, Weather Recovery, Type Trap, Crit Prevention) and configure parameters. Shows live C code preview. Writes real C code to the correct source files on save.
- **Visual Field Effect Editor** -- Pick a category (Encounter Rate, Type Encounters, Pickup, Guaranteed Escape, Faster Hatching, Nature Sync, Gender Attract) and configure parameters.
- Both effect boxes also show which routines of your project use the ability, or say that none does. A constant with a name and description but no code behind it has no effect in the game, and this is where you see that.
- Species usage table (primary, secondary and, on projects that have them, innate slots) with double-click cross-navigation to Pokemon tab
- Add, duplicate, rename, and delete abilities

![Abilities](abilities.png)

### Trainers

Five sub-tabs:

- **Trainers** -- Searchable trainer list grouped by trainer class. Detail editor includes: class, name, trainer pic (with visual preview), encounter music, AI flags, party type, and a full party editor with per-member level, species, held item, moves, and ability. VS Seeker rematch tier support with dynamic tier labels that refresh in-place when you edit a rematch party. The **Rename…** button under the trainer's constant renames their in-game name, their constant, or both; a name-only change is applied straight away without reloading the editor, and a nameless trainer stays nameless unless you type a name.
- **Trainer Classes** -- Searchable class list with sprite thumbnails. Edit class display name (12-character limit), prize money multiplier, and default sprite (dropdown with thumbnails of all trainer pics). **Rename...** button writes the new `TRAINER_CLASS_*` constant across source files (opponents.h, trainers.h, battle_main.c, trainer_class_names.h, data/trainers.json, scripts, maps). Create new classes with a button that writes to three files. View battle info, encounter music, facility class mappings, and usage counts. Inline note under the class-level Trainer Pic explains it's scoped to Battle Tower / Trainer Tower / Union Room facility battles only.
- **Graphics** -- Scrollable card grid of every trainer pic (thumbnail + name + `TRAINER_PIC_*` constant) with a live search filter, amber border on unsaved cards, and blue border on the selected card. Right panel has a 192x192 sprite preview, the same drag-to-reorder 16-swatch palette row used on Pokemon Graphics (drop on the leftmost slot to pick the transparent index — the sprite PNG is reindexed automatically on save), **Import PNG as Sprite...** (replaces pixels AND palette), **Import Palette from PNG**, **Import .pal File**, **Save Sprite as PNG**, **Save Palette as .pal**, and **Open Palettes Folder**. The **Add Trainer Pic** button takes a name and a PNG and registers a brand-new trainer pic across all four engine source files in one operation — the new constant is immediately available in the trainer detail panel and the trainer-class default-sprite dropdown without a restart. The body uses a draggable splitter so the grid and editor can be rebalanced, and both panels stay visible when the window isn't maximized.
- **Back Sprites** -- Dedicated editor for trainer **back** sprites (the throwing pose shown when a trainer sends out a Pokemon). Same PNG-import and drag-to-reorder palette toolkit as the front Graphics tab, plus the animated throwing sequence previewed with a play button and frame scrubber. **Add Back Sprite** registers a brand-new back sprite (name + PNG) across the engine source files in one operation.
- **Dialogue** -- Edit the trainer's Intro / Defeat / Post-battle text, discovered from wherever the battle is scripted — a per-map `scripts.inc` OR the vanilla global `data/scripts/trainers.inc` — and saved back to the real source. A **Move battle to another map…** button relocates the whole battle (script + dialogue + NPC) to a different map in one action, renaming every map-scoped label so the two maps never clash. A trainer that no map battles yet gets an **Add battle dialogue…** button instead: pick a map and a person on it with no script, write the words, and Save.

![Trainers](trainers.png)

### Starters

Configure the three starter Pokemon. Each slot shows a front sprite preview (updates live when you change species) with type badges, plus: species, level, held item, custom move (optional), **Shiny Chance** (0–100%, generates a personality-based shiny guarantee without touching nature), and **Pokéball** (choose which ball the starter is given in; Game Default leaves the engine's default intact).

![Starters](starters.png)

### Overworld GFX

Sprite-first overworld editor with two sub-tabs:

**NPC Sprites:**
- **Left panel** -- Category filter, search bar, scrollable thumbnail grid of all sprites, "+ Add New Sprite..." button, Dynamic OW Palettes (DOWP) controls
- **Right panel** -- Sprite sheet view with animation-type-aware preview (walk cycles, surf, fishing, VS Seeker, inanimate, destroy sequences), palette editor with "Assign to" dropdown for palette reassignment, Import from PNG, "Show in Folder"
- **Add New Sprite** -- Dialog auto-detects frame size/name/palette from PNG, writes all 6 C headers automatically, pushes new constant to EVENTide immediately
- **Rename Selected Sprite** -- Rename one overworld, or a whole set at once (all of the player's `RED_...` sprites, for example). The maps, scripts, game code, picture files and palettes that use it are updated when you save; a creature, trainer or line of dialogue with the same name is not touched. A preview lists every change first, and clashing names are refused.
- **Frame Cycle** -- Turn any sprite into a stationary animated entity (paintings, torches, idle props) that cycles its sheet frames with no horizontal flipping. Two order modes: **Sequential** (frames loop 0→N in order, single uniform per-frame hold) or **Random** (frames cycle in a shuffled non-stuttering sequence with each frame getting its own random hold within a fastest/slowest range, so the cycle speeds up and slows down like vanilla idle NPCs). Adds a dedicated `MOVEMENT_TYPE_FRAME_CYCLE` engine movement type via the patcher the first time you press the button; place the entity in Porymap with that movement type and it free-runs forever regardless of conversations.
- **DOWP** -- Enable per-sprite palettes (patches 5 C source files). A risk scanner checks for null-palette sprites and warns if the project is near the 16-slot hardware limit before applying. R/G/B tint sliders control the water-reflection palette with a live preview. A red "Disable" button appears when DOWP is active and fully reverses the patch.

**Field Effect Sprites:**
Browse and edit the engine's in-world feedback sprites (exclamation marks, music notes, emoticons, egg hatch, confetti, etc.) from `graphics/field_effects/` and `graphics/misc/`. Same palette-editing toolkit as NPC sprites — drag-to-reorder swatches, Index as Background, import/export. Saving writes a `.pal` file when one exists, or bakes directly into the PNG when it doesn't. **Re-bake from Palette Tag** scans the project for the active Pokemon's or NPC's palette and rebakes the field effect's PNG against it — useful when an effect should inherit the colors of whatever sprite it's overlaying instead of carrying its own palette.

![Overworld GFX](overworld.png)

### Battle Animations

Editor for the GBA battle move/effect animations, with four sub-tabs:

**Sprites:**
- Browse every battle-animation sprite (the effect graphics moves draw — beams, orbs, impacts, status icons) in a searchable thumbnail grid.
- Frame preview plus the same drag-to-reorder 16-swatch palette editor used across the app (drop on the leftmost slot to choose the transparent index; the sprite is reindexed on save). Import/export, amber dirty markers, and every edit routed through the shared sprite-palette bus so other tabs stay in sync.

- **Add** brings in a new sprite sheet from a PNG, with its own palette or an existing one.

**Sprite Templates** and **Backgrounds:**
- See what the project has, and add your own. A template joins a sprite sheet with frames, scaling and a movement from the project's code; a background can be a whole picture, tiles with a map, or a recolour of an existing one.
- Every Add window lists the files it will change before anything is written. Existing entries are never moved or renumbered.

**Move Animations:**
- Pick any move and see its animation **script timeline** -- the real `createsprite` / sound / `delay` / task / background opcodes the engine runs, decoded into a readable, **editable** list. Add, insert, delete, and reorder commands, with per-opcode edit dialogs (a sprite-picker for `createsprite`, a sound picker for SFX, generic fields for the rest).
- **Frame-accurate preview** -- rather than approximating, PorySuite-Z runs the *actual* pokefirered battle-animation engine (compiled to WebAssembly and driven by the project's own sprite and palette data) and renders its OAM output frame by frame. A scrubber steps through the animation and the layered composite shows every active sprite at the selected frame. Covers move animations plus the status / general / special tables, on-mon effects (Dig, Fly, Bulk Up, Acid Armor's distortion, Role Play's silhouette), and full-screen background moves (Surf). Effects a project adds in its own C code are named under the preview when it cannot draw them; `enginehost/build_wasm.sh PROJECT_DIR --install` (needs wasi-sdk) builds a preview engine for that project. If its animation code calls the project's own battle functions, put stand-ins for them in a `.c` file in the project's `porysuite_anim_engine` folder first. If the WebAssembly runtime isn't installed the tab degrades gracefully -- the Setup Wizard offers to add it.

### Credits

Visual credits editor. Edit the scrolling end credits text with line-by-line character limits and color coding, with a live in-game preview panel.

![Credits](credits.png)

### Sound Editor

Full GBA M4A sound engine built in Python. Four sub-tabs:

> **Note:** The Sound Editor reads `.s` assembly files from `sound/songs/midi/`. Usually the build creates them from each song's `.mid` with `mid2agb`, so in a fresh project they don't exist until it is built at least once. A song written or edited in PorySuite (or by hand) can hold changes that only its `.s` has; see **Song Build Protection** in TROUBLESHOOTING.md for keeping those safe from command-prompt builds and `make clean`. If the song list shows "Build required", run **Project > Make** (Ctrl+M) first, then reopen the Sound Editor.

- **Songs** -- Browse, filter, and play all songs. Tempo, reverb, and master volume are editable directly on the songs list — no need to open the piano roll. Right-click context menu: Rename, Replace with .s File, Export .s File, Delete. Import MIDI and Import .s buttons. Shows "Build required" when `.s` files are missing (e.g. after a fresh git pull). **Refresh from MIDI** appears when a song's `.mid` was changed by another program (such as a DAW): it rebuilds just that song, the way the game build would, without changing the `.mid` or `midi.cfg`, and keeps a backup of the old `.s`.
- **Instruments** -- 144 unique instruments grouped by type (Samples, Square Waves, Prog. Waves, Noise, Keysplits). Editable ADSR with visual curve, base key, pan, duty cycle. Click an instrument's name to hear it at middle C (C5 in GBA naming); a new click replaces the last sound, and nothing is changed or marked unsaved. 3-octave piano keyboard preview with hold-to-sustain. Sample management: export/import WAV (with rate/size picker), replace, delete with reference checking. Loop toggle and loop point editor with draggable waveform visualization. `.psinst` instrument preset export/import (zip with JSON manifest + sample data).
- **Voicegroups** -- Browse all voicegroups with slot counts and song usage. Full 128-slot editor; click a slot's instrument name to hear it at middle C. Switching a slot between a sample and a square / noise / wave voice gives it a working envelope for its new kind, and a warning with a **Make Them Audible** button points out sampled instruments that could never be heard. Add, clone, delete. Generate GM button creates a General MIDI voicegroup mapped to real instruments (with drum kit support). Friendly label system with auto-label from song usage.
- **Piano Roll** -- Full note editor with real-time GBA-accurate sequencer playback. Double-click to place notes, drag to move/resize, box selection, copy/paste. **Undo / Redo** (Ctrl+Z, Ctrl+Y) covers every edit, including track changes, instruments, loops and time signatures. Track sidebar with volume/pan/mute/solo per track, plus add, remove, duplicate and **move up / down**; unsaved edits are kept through all of them. **Lanes** under the roll show and edit, for the selected track: note velocity, instrument changes, volume, pan, pitch bend, bend range, vibrato and fine tune, plus the whole song's **tempo map**. The **Song Structure** panel shows the loop, pattern repeats and the song's end where they actually play, and lets you change or remove them: double-click a loop line to type new ticks; select a line and press Delete (or right-click it) to remove the loop or the pattern repeats; **Clear All** removes both. Removing the patterns tells the build to write the repeats out in full, so the song sounds exactly the same, and the choice is saved with the song (right-click → *Let the Build Make Patterns Again* undoes it later). Ctrl+Z takes any of it back. The song's end line is where the music stops; use Remove Time to shorten a song. **Time Signatures** editor (bar lines follow the song). **Insert / Remove Time** across all tracks. Snap grid (1/4, 1/8, 1/16, 1/32, triplets, free). **MIDI Events** lists everything in the song's `.mid` and whether the game uses it (read-only). Right-click note → Edit Note Properties. Scroll wheel = horizontal scroll, Ctrl+wheel = zoom, middle-click drag = zoom. **Flatten Dynamics** removes hidden mid-song control envelopes. Saving changes only what you edited: the song is built with the game's own converter first, and the save is refused (with nothing written) if the result would not play what the editor shows. An open song notices when another program changes its files.

**MIDI Import Wizard** -- 5-page flow: file picker with track preview, voicegroup + settings, per-track instrument mapping (GM to VG slot with auto-match and named dropdowns), song structure sequencer (define sections, arrange play order, set loop point with presets), conversion + registration. Handles Type 0 MIDIs (auto-splits to per-channel tracks).

The track step is **honest about GBA voice limits**. It analyzes the song's *peak simultaneous notes* (not just track count) and shows a live meter against the project's real PCM voice budget (read from the M4A SoundInfo), the 4 PSG channels, and the 16-track cap. Every track gets an import checkbox and a PCM/PSG voice assignment; duplicate instruments can be **merged** onto one track; chords can be flattened to the top note or split into voices (with the voice cost shown live); and a MIDI that exceeds the budget raises a blocking-but-acknowledgeable warning so you trim or offload to PSG rather than silently importing a song that plays with stolen voices. Unchecking and merging actually reshape the imported song, not just the meter.

**Import .s File** -- Import songs from other projects. 3-page wizard with voicegroup compatibility check, automatic label rewrite, and registration.

![Sound Editor](sound%20editor.png)

![Piano Roll](piano%20roll.png)

### EVENTide

RMXP-style visual script editor. Key features:
- All event types (NPCs, triggers, signs, hidden items, map scripts) with numbered condition pages
- Event pages -- NPC and sign pages are checked in tab order (drag a tab to reorder; the default page is the fallback), walking triggers get stage pages, and a script the editor cannot rebuild exactly opens as a Raw Page instead of being rewritten
- New Event and Duplicate Event on the toolbar -- create walking triggers and hidden items, or copy a whole event, without leaving the editor
- Saving a map nobody edited leaves every file byte-identical, and each file is written all-or-nothing
- Hidden item editor -- dedicated property panel for data-only hidden items (no script needed)
- RMXP-style color scheme (customizable via Settings > Event Colors), conditions box, Set Move Route editor with 6 category tabs
- Position overrides from OnTransition scripts, cross-reference links, Set Flag → Page linking
- Script Lookup (Ctrl+Shift+F) -- project-wide search across 5,300+ labels
- 93 command widgets, drag-to-reorder, right-click context menu, Go To navigation
- Go To button in command edit dialogs -- double-click a call/goto/conditional and navigate directly to the target script
- Plain English display names for all constants (flags, vars, weather, sounds, fade types)
- Move Camera cutscene tool -- pan, slide, screen effects, weather, sound, timing in one 6-tab dialog
- Sound preview buttons on playbgm/playse/playfanfare commands (plays in background without switching tabs), with "Open in Sound Editor" button
- Script templates (NPC, Sign, Map Script, Standard Wrapper, Field Object)
- Message render modes -- Normal (`msgbox`), Braille, or Text Only (the bare `message` command, which leaves the window open for a following multichoice)
- Warp commands expose the engine's optional warp-ID argument alongside the destination coordinates
- Save writes the edited map's scripts, text and map data, plus any shared script file whose commands actually changed -- comments, blank lines and label decorations are preserved verbatim
- Comprehensive tooltips on all controls, command dialogs, and command selector palette (toggleable in Settings)

![EVENTide](eventide.png)

![Command Palette](eventidecommands.png)

### Maps

Map and layout management with two sub-tabs:

- **Map Manager** -- Map tree with rename, group management, section renaming, move/delete maps, warp validation
- **Layouts & Tilesets** -- Layout renaming/deletion, orphan cleanup, tileset reassignment, secondary tileset renaming

![Map Manager](map%20manager.png)

![Layout Editor](layout%20editor.png)

### Region Map

Visual region map editor with actual tileset graphics as background. Click a cell, pick a MAPSEC from the strict dropdown, and the assignment stages immediately (cell turns amber until you save). Hover line under the map shows `(x, y)  MAPSEC_NAME` live as the cursor moves.

**Region management — staged in memory, flushed on Ctrl+S:**

- **Create New Region** — fresh blank region (empty MAPSEC grid, blank tilemap). Best for "I want a new dungeon / area to paint from scratch."
- **Clone Region** — copies the source region's tilemap **artwork** under a new name. The MAPSEC grid starts blank — you paint which MAPSECs the new region should own. Two regions can't both claim the same MAPSEC (the engine routes to whichever slot comes later in the enum), so the clone deliberately avoids duplicating the grid.
- **Rename Region** — renames the folder, files, and engine constant. Scans the project for external references to the old `REGIONMAP_<NAME>` constant and warns if the build will fail (so you can update them first).
- **Delete Region** — removes the region everywhere. Same external-reference scan as rename. Refuses to delete the last remaining region. Lists in plain English exactly what'll be removed (layout file, .bin, enum entry, lookup entries, visibility gates) before you confirm.

**Engine codegen** — `src/region_map.c` is rewritten between `// PORYSUITE-REGIONS-START / END` markers on every save with region changes. Eight blocks managed: enum, INCBINs, includes, decompress dispatch, player-region lookup table, player-region detect, get_section dispatch, story-flag visibility gates. First-time edit warning fires before the first staging op so you can back up to git first. Atomic write via temp + rename — no `.bak` files.

**Live name sanitizer** — typing `Northern Caves` becomes `northern_caves` as you type. Reserved C keywords, name collisions, and invalid characters are blocked.

**Open in Tilemap Editor** button jumps to the Tilemap Editor with the current region's `.bin`, `.png`, and `.gbapal` pre-loaded.

![Region Map](regionmap%20editor.png)

### Label Manager

Standalone toolbar page for managing constant labels. Add friendly names and notes to flags, vars, and other constants. Labels stored in `porysuite_labels.json`.

![Label Manager](label%20manager.png)

### Tilesets (Tilemap Editor)

GBA `.bin` tilemap viewer and editor with four sub-tabs:

**Tilemap Editor:**

- **Open any tilemap** from `graphics/` -- auto-discovers matching tile sheet (`.png`) and palettes (`.pal` AND `.gbapal` files). File dialog remembers the last folder you opened from within a session.
- **4bpp and 8bpp support** -- auto-detects color depth from PNG color table size. Title screen logos and other 256-color tilemaps render correctly.
- **Multi-palette 8bpp support (region-map style)** -- when an 8bpp PNG ships alongside a multi-palette `.gbapal` (multiple sub-palettes baked into one 256-color image — like `region_map.gbapal`), the canvas renders in GBA-accurate mode using the per-tile attr palette so what you see matches what the GBA draws. Picking a tile from the picker auto-detects which sub-palette it was baked from and sets the Pal spinner accordingly.
- **Auto-Fix Palettes button** -- bulk-repair pass that scans every tile in the current tilemap and rewrites stored palette bits to match the dominant 16-color range in the tile artwork. Useful after upgrading PorySuite-Z if a tilemap was saved before the multi-palette fix and now renders with wrong colors. One undo step.
- **Rendered preview** with correct palettes, tile flips, and grid overlay
- **True 1:1 zoom (1-8x)** -- zoom 1 puts one tilemap pixel on one real screen pixel, 2 is exactly double, 3 triple, and so on. Measured in real pixels, so it stays correct on a display scaled past 100% (Windows 125% / 150%), where logical-pixel sizing would quietly render everything 1.25x or 1.5x too big. Nearest-neighbour only -- pixel art is never smoothed. **Hold Ctrl and roll the mouse wheel over the tilemap to zoom**; the toolbar's Zoom box follows. A plain wheel scrolls the view and never changes the zoom or any other value on the page.
- **Paint tool** -- click/drag tiles from the tile picker onto the tilemap
- **Eyedropper tool** -- right-click any tile on the canvas to instantly pick it (sets tile index, palette, hflip, vflip). Left-click pick-tool mode also works.
- **Multi-tile stamp** -- shift+right-click+drag in the canvas OR in the tile sheet picker grabs a rectangular region as the active stamp. Left-click then stamps the entire pattern at each click position, preserving each cell's tile index, flips, and palette. A badge in the toolbar reads `Stamp: 1×1` normally and `Stamp: W×H` in amber when a multi-tile region is active. A faint dashed outline under the cursor on the canvas shows where the stamp will land. Single-tile picks (left-click in picker, plain right-click eyedrop on canvas, palette/H-flip/V-flip toggle) reset the stamp back to 1×1.
- **Flood fill** -- middle-mouse-click on a canvas cell to flood-fill the 4-connected region of cells whose `(tile_index, hflip, vflip, palette)` all match the clicked cell with the current single tile. Multi-tile stamps don't tile-pattern the fill — fill always uses the single-tile state. One undo step regardless of region size.
- **Undo/Redo** -- Ctrl+Z / Ctrl+Y (also Ctrl+Shift+Z). A drag-paint counts as ONE undo step regardless of how many cells you swept across. Flood fill is one step. 100-step history.
- **Per-tile controls** -- palette slot, horizontal/vertical flip
- **Tile offset** -- VRAM base address spinner (0-1023) for games that load tile sheets at non-zero offsets
- **Dimension re-wrap** -- changing width auto-recalculates height to keep all tilemap entries (never truncates)
- **Visual palette editor** -- 16 palette slots shown as color swatch rows. **Double-click any color swatch to edit it** with a color picker (GBA 15-bit clamped). Right-click for Import .pal (JASC format), Export .pal, Extract from PNG, Export All. Color-coded slot labels: white = loaded & used, red = needed & missing, grey = loaded & unused
- **Smart palette loading** -- name-matching `.pal` / `.gbapal` files auto-load (e.g. `solarbeam.bin` → `solarbeam.pal`). Falls back to a single multi-palette file in the same dir when no name match exists (the canonical "shared palette across many tilemaps" case, like `region_map.gbapal` for every `<region>.bin`).
- **Open in Folder** (next to Save) reveals the current `.bin` tilemap in your OS file manager. **Open Sheet** (next to the Tile Sheet combo) reveals the currently-selected tile sheet `.png` so you can edit it in an external image editor (GIMP, Aseprite, etc.). When you save the tilemap, the editor broadcasts a `file_saved` signal app-wide, so dependent views (like the Region Map tab) refresh automatically.
- **Dump as PNG** -- saves a picture of the composed tilemap (not the tile sheet) wherever you choose, as a plain 32-bit RGBA PNG with no colour table, so any viewer or editor opens it. Always written at true size -- one PNG pixel per tilemap pixel -- whatever the Zoom box is set to. Grid lines and selection outlines are editing aids and are left out. The default filename comes from the tilemap (`intro_logo.bin` → `intro_logo.png`) and the dialog opens in your Pictures folder, never inside the project.
- **Palette source toggle** -- "Auto .pal files" (loads from project's palette directory) or "PNG colors" (uses tile sheet's own color table)
- **Save** -- integrated with the app's File > Save pipeline. Tile changes mark the window dirty; saving writes the `.bin` file alongside all other editors.

![Tilemap Editor](tilemap%20editor.png)

**Tile Animation Editor:**

AnimEdit-style tile animation editor covering **all three GBA animation systems** -- 77 animations in vanilla pokefirered, all discovered dynamically from source with no hardcoded names:

- **Navigate by Tileset + Animation Number** -- 68 tilesets parsed from `headers.h`, animated tilesets sorted first. Animations indexed ("0: Flower", "1: Water"). Works on any pokefirered project.
- **All properties editable** -- Speed/Divisor, Start Tile (hex, 0x1A0 matching Porymap), Tile Amount, Phase, Counter Max. Changes follow the app's normal save pipeline (mark dirty, File > Save writes to tileset_anims.c).
- **Palette integration** -- loads all 16 tileset .pal files with GBA 15-bit clamping. Editable color swatches, palette slot selector (00-15), import/export .pal. Palettes are shared with Porymap.
- **Add New Animation** (+) -- creates brand new tileset animation with full C source wiring: INCBIN, frame array, QueueAnimTiles, dispatch, Init, headers.h callback registration.
- **Remove Animation** (-) -- cleanly strips all C source references.
- **Preview controls** -- zoom dropdown (1x through 16x), 16x16 metatile checkbox (keeps 2x2 tile blocks together during wrapping), W/H tile layout controls for wrapping wide animations into a grid. Collapsible Frame Thumbnails and Tile Grid sections that collapse to zero height, giving more room to the preview.
- **Frame Scrubber** -- prev/slider/next for manual stepping through animation frames.
- **Tile Grid** -- current frame decomposed into 8x8 tiles with hex VRAM addresses and base tile display. Toggle between grid and horizontal strip layout.
- **Fixed-panel layout** -- 310px left panel (navigation, properties, palette) + stretching right panel (preview, filmstrip, tile grid). No splitter gap.
- **Animated preview** with speed slider, filmstrip thumbnail strip, info panel.
- **Tileset BG Animations (8)** -- full editing of all properties + frame add/delete/replace.
- **Door Animations (32)** / **Field Effect Animations (37)** -- read-only frame display, open spritesheet in Explorer.

![Tile Animation Editor](tile%20animation%20editor.png)

**GBA Image Indexer:**

Convert any PNG image to GBA-compatible indexed format:

- **Load any PNG** (RGB, RGBA, or already-indexed) -- shows original preview with dimensions, mode, and color count
- **Quantize to 16 or 256 colors** -- 4bpp for sprites/tiles, 8bpp for backgrounds. All output colors clamped to GBA 15-bit BGR555 (multiples of 8)
- **4 quantize modes** -- Balanced (fair to small details, default), Smooth Gradients (preserves subtle shading), Preserve Rare Colors (keeps unique colors even if they cover few pixels), Manual Pick (choose which colors to keep from ~24 candidates with a live preview)
- **Floyd-Steinberg dithering** -- optional, creates smoother gradients. Turn off for pixel-art style. Never forced by any mode
- **Orphan pixel cleanup** -- when dithering is off, a 3×3 majority filter removes scattered single-pixel noise from nearest-color mapping while preserving real edges and detail
- **Drag-and-drop palette reordering** -- drag any swatch to reorder. Drop onto index 0 to set the background/transparent color. All pixel indices remapped automatically
- **Click to edit colors** -- click any swatch to open a color picker (output GBA-clamped)
- **Show Transparent toggle** -- view index 0 as transparent or as its actual color
- **Trim Unused Colors** -- compact 256-color palettes by removing unused and duplicate entries
- **Closest-color remapping** -- load an existing `.pal` file and force the image to use only those exact colors, with optional dithering on remap
- **Convert to Tilemap** -- split the indexed image into 8×8 tiles, deduplicate (including H/V flipped copies), export a `.bin` tilemap + tile sheet PNG + `.pal` file
- **RGBA transparency** -- transparent pixels auto-assigned to index 0
- **Export** -- save indexed PNG, JASC `.pal`, or both to the same folder. Compatible with Porymap, GRIT, and other GBA tools

![Image Indexer](image%20indexer.png)

**Palette Baker:**

Manual tool for rewriting an indexed PNG's embedded color table to match a separately-loaded palette file. Pixel indices are NEVER changed — only the color table is replaced. Use case: a PNG whose baked colors have drifted from the canonical palette (typical when one palette is shared across many PNGs that don't all live in tabs that own the palette — HUD elements, item icons, shared NPC palettes).

- **Load PNG** + **Load Palette** — pick the indexed PNG and the `.pal` (JASC) or `.gbapal` (binary) you want to bake into it. Each independently loaded.
- **Side-by-side preview** — left pane shows the PNG with its current embedded color table; right pane shows it with the loaded palette applied. Immediate visual diff.
- **Per-slot stale highlighting** — palette-to-apply swatch row gets an amber border on every slot that differs from the currently-baked palette. Tells you at a glance how drifted the file is.
- **Editable swatch row** — click any swatch in the "palette to apply" row for a color picker (GBA 15-bit clamped). Drag-reorder is supported; drop on slot 0 to set as background/transparent.
- **Save** — overwrites the loaded PNG in place with the new color table. Byte-equality guarded (a no-op bake doesn't touch the file). Pushes to the sprite-palette bus on save so other tabs invalidate their sprite caches without an F5.
- **Bake to other PNGs…** — once a palette is loaded, this opens a multi-select file picker so you can apply the same palette to any number of PNGs you choose in one operation. User-driven; no auto-resolution. Right primitive for the "one .pal shared by many PNGs" case.
- **`.gbapal` support** — multi-palette binary `.gbapal` files are read directly (each pair of bytes is a 5-bit-per-channel BGR555 color), so region-map-style multi-sub-palette files load without conversion.

This tab is intentionally manual — there's no project-wide scanner. pokefirered has many `.pal` files whose same-name PNG doesn't actually use them (battle anims get palettes at runtime from C code, intro scenes have palettes hardcoded, etc.), so automatic PNG↔palette resolution can't be reliable. You name the pair; the tab does the safe bake.

### Text Editor

Project-wide text browser, editor, and search & replace for all game-visible strings.

- **Tree browser** with 11 collapsible categories: Game UI & Menus, New Game Intro, Location Names, Map Dialogue, Common Scripts, Battle Messages, Teachy TV, Fame Checker, Quest Log, Trainer Class Names, Nature Names
- **Search bar** at the top with match case, whole word, and regex options. Results grouped by category with counts
- **Replace bar** (toggled) -- Replace Selected or Replace All in Results
- **Editor panel** -- GameTextEdit with context-appropriate character limits, file/label header, script cross-references
- **Formatting toolbar** sits above every text field. Two rows: colour buttons (Red / Blue / Green plus a More… picker for the full named-colour set) apply to the selected text without leaving visible `{COLOR}` markup in the editor; the symbol row inserts PK / PKMN / LV / ¥ / ♂ / ♀ / arrows; submenus cover GBA button glyphs (A, B, L, R, Start, Select, D-Pad), the engine's emoji set (Heart, Fire, Note, faces, etc. — shown as real Unicode glyphs), variables (`{PLAYER}`, `{RIVAL}`, `{STR_VAR_*}`), and pacing tokens (`{PAUSE}`, `{PAUSE_UNTIL_PRESS}`, music pause/resume). Same toolbar appears wherever text is edited — item / move / ability / dex descriptions, trainer dialogue, EVENTide messages, credits.
- **Scroll codes read as line breaks** -- a `\l` scroll code breaks the line in the editor the way it does in game, and the per-line character counter counts each half on its own. In EVENTide's dialogue boxes a scroll the save would produce anyway is shown as a plain line break; a deliberate early scroll keeps its visible `\l`.
- **Braille render mode** -- EVENTide message dialogs gain a render-mode dropdown next to the text field. Picking *Braille* switches the editor to a sepia background and disables every non-Braille toolbar button, then writes the message via the `.braille` directive and `braillemessage` script command. Round-trips cleanly with the existing `.string` / `msgbox` form.
- **"Open in EVENTide"** button for map dialogue and common script entries -- switches to EVENTide, loads the map, and selects the exact NPC whose script contains that text (searches the full command tree, works regardless of script chain depth)
- **Saved searches** persist across sessions in `porysuite_text_bookmarks.json`. Right-click to rename/delete groups and manage entries
- All parsers are dynamic -- whatever maps, scripts, and text files exist in your project are shown

![Text Editor](text%20editor.png)

### Diagnostics

ROM build diagnostics dashboard. Shows ROM size (progress bars for 16MB and 32MB limits), EWRAM usage (256 KB) and IWRAM usage (32 KB) with color-coded progress bars (green/amber/red), section breakdown (.text, .rodata, .data, .bss from ELF), build type (modern vs legacy), and song/map/species counts. Parses .map and .elf files. Helps catch memory overflows before they become runtime crashes.

![Diagnostics](rom%20diagnostics.png)

### Config

Edit build configuration (`config.mk`) and game defines (`include/config.h`). Makefile variables and C preprocessor `#define` values are organized into collapsible section cards with toggle support.

Beyond the standard build flags, the Config tab also exposes new-game setup and a few engine-level tunables that are otherwise buried in source:

- **New Game setup** -- Starting money, starting location (map + X/Y coordinates), whether the National Dex is unlocked from the start, the player's starting bag items and PC items, and the default **Text Speed** and **Battle Style** -- written into `new_game.c` / `player_pc.c` so a fresh save begins exactly as configured.
- **Run Indoors** -- Let the player run inside buildings (vanilla pokefirered disables it). Reversible.
- **Trainer Prize Base Multiplier** -- changes the base scalar used for trainer prize money. Custom-economy projects no longer need to hand-edit `battle_main.c` (and don't risk a regression from a `git pull` resetting it).
- **Gender-Tinted NPC Dialogue** -- vanilla pokefirered auto-tints NPC dialogue based on the talked-to NPC's overworld graphic (male sprites speak in blue, female sprites in red, neutral / object / Pokemon sprites stay dark gray). Toggle this off in projects that don't want the tint. The patch is idempotent and reversible — flipping it back on restores the canonical vanilla function.

![Config](config.png)

### Shop Editor

Edit every mart's contents. Each shop is a list of items sold; add, remove, and reorder entries with a searchable item picker. Create and delete whole shops, and jump straight to the NPC/script that opens a given shop so you can see where it's used in-game. Writes back to the shop-data source so `make` stays stable.

### Map Transfer

Move whole maps **between two pokefirered decomp projects** — something porymap/AdvanceMap import can't do for a map you already have in another decomp. Tick the maps to move; the tab shows every layout and tileset they drag along, bundles them into a self-contained `.zip`, and imports that bundle into the target project (renaming `MAP_`/`LAYOUT_` constants to avoid collisions). After an import, press **F5** in Maps/Tilesets to see the new data.

---

### Project Plugins (your own editors)

A project can carry editor pages of its own in a `porysuite_plugins` folder at its top level, versioned with the project. They appear as extra toolbar buttons only while that project is open, join Save All, the unsaved-changes prompt and F5 like any built-in editor, and are unloaded when the project closes. PorySuite-Z never ships or updates them, and asks before running any of them (remembered per project, asked again if the plugin's code changes unless you tick "Don't ask again"). A broken plugin is reported in **Tools → Project Plugins** and never takes the app down. A plugin can also link its editor and EVENTide both ways: a script line it lists can open in EVENTide with that command selected, and it can add entries to EVENTide's command right-click menu that jump to its own page. How to write one: `docs/PROJECT_PLUGINS.md`, with a complete example in `docs/examples/map_notes/`.

---

## Menus

### File

| Action | Shortcut |
|--------|----------|
| Open Project | Ctrl+O |
| Recent Projects | -- |
| Save (with confirmation) | Ctrl+S |

### Edit

| Action | Description |
|--------|-------------|
| Name Decapitalizer | Batch-convert ALL-CAPS names to Smart Title Case across 7 categories (species, moves, items, trainers, trainer classes, abilities, UI strings). Preview table, editable skip-list, per-row control. |

### View

| Action | Description |
|--------|-------------|
| (Editor pages) | Switch to any editor page (same as clicking toolbar icons) |
| Show Log Panel | Toggle the developer log panel at the bottom of the window (hidden by default, persists across sessions) |

### Project

| Action | Shortcut |
|--------|----------|
| Export to Patch (.bps) | Ctrl+Shift+E |
| Make (Build ROM) | Ctrl+M |
| Make Modern | Ctrl+Shift+M |
| Play | F9 |

### Tools

| Action | Shortcut | Description |
|--------|----------|-------------|
| Make | Ctrl+M | Build the ROM. |
| Make Modern | Ctrl+Shift+M | Build the ROM with the modern toolchain. |
| Play | F9 | Launch the built ROM in the configured emulator. |
| Expand ROM to 32 MB... | -- | Patch the Makefile so the ROM may grow past the default 16 MB. Needed once new voicegroups, samples, or other data push it over the limit. |
| Clean Up Sound Files... | -- | Scan for orphaned samples, song files, and voicegroups that nothing uses but every build still compiles. |
| Song Build Protection... | -- | Optional: add a small guard to the project's own build so a terminal `make`, `make clean`, pulls and branch switches cannot overwrite, delete or ignore song music. Shows every change as a diff and asks first; can be removed again. See TROUBLESHOOTING.md. |
| Variables & Flags... | -- | Name and reuse the game's variable and flag slots, RPG Maker style. Create new ones or repurpose the vanilla ones you don't need, with no file editing. |
| Heal Locations... | -- | Set where the player heals and respawns after a blackout — trigger map and coordinates, respawn map, respawn NPC. Flags any entry pointing at a renamed or missing map. |
| Remove Unown Letter-Form System... | -- | Strip the Unown letter-form mechanism from the project's game source, turning the mon that used it into a normal single-sprite mon. Does nothing on a project that doesn't use the system. |
| Export Full Dex Sheet... | -- | Write one large PNG of every species — front sprite, back sprite, menu icon, type badges, and name — into the project folder. Asks how many species to put in each row. See below. |
| Repair Map Script Damage... | -- | Check every map's `scripts.inc` for damage left by older EVENTide builds and offer to repair it. Lists exactly what it found, and which lines, before anything is written. Safe to run twice. See below. |
| Dex Overview and Reports... | -- | Every species in one sortable table, what changed between two species data exports, and which trainers a learnset edit alters. See below. |
| Project Plugins... | -- | Editor plugins that belong to the open project (its `porysuite_plugins` folder): what each one is, whether it runs, why not, and your approval for each. A project's plugin never runs until you approve it for that project. See **Project Plugins** below. |
| Open Terminal | Ctrl+T | Open a terminal in the project directory. |
| Settings... | -- | Open the settings dialog (see **Settings** below). |
| Install / Update Porymap... | -- | Download, patch, and build the bundled Porymap (see **Porymap Integration** below). Label changes to **Re-patch Porymap** if an existing install lost its patches. |
| Open in Porymap | Ctrl+F7 | Open the current project in Porymap. Disabled until Porymap is installed. |
| Check for Porymap Updates | -- | Check whether a newer Porymap build is available. Disabled until Porymap is installed. |

**Export Full Dex Sheet** builds a contact sheet of the whole roster in dex order and writes it to the project folder as `fulldex.png`. It asks how many species to put in each row first — anything from 5 to 15, defaulting to 10 — so the sheet can be made narrow and tall or wide and short to suit the project's size. Everything is read from the open project rather than assumed: sprites are drawn at the game's own size through the same palette pipeline the editor pages use (so unsaved palette edits appear in the sheet), labels use the project's own in-game font, and the type badges use the palette the game actually draws them with. Each sprite sits on the green normally used as a transparency key inside a thin border, so it is obvious where a sprite's pixels stop. Progress is shown while the sheet builds.

**Dex Overview and Reports** (also below the species list) has three pages. None of them changes the project, and unsaved edits are included.

- **Overview** lists every species and form: stats and total, types, abilities, innate abilities where the project has them, how many moves it learns in each way, and how many attack types its level-up moves cover. Sort by any column, search, and filter by type, ability or by what needs a look. "To check" names what is missing, or shared with an unrelated species, such as the same level-up moves or Pokedex text. Export as CSV or JSON.
- **Compare Exports** shows, species by species, what differs between two files made with *Export Species Data (JSON)*, or between such a file and the open project. Changes to moves, abilities, items and machines are listed too. Keep an export before a round of balancing, and compare with it afterwards.
- **Trainer Movesets** works out the moves the game gives to trainers' monsters that have no moves of their own, before and after a learnset edit: since the last save, or against an export. Parties with their own moves never change. The rule followed is pokefirered's, the last four level-up moves.

**Export Species Data (JSON)** (Pokemon page) writes species with lists of every move, ability, item, machine and tutor move. The file says whether those lists are complete, and the export asks first when something is missing or the project's files changed since you opened it.

**Repair Map Script Damage** finds and fixes four things older EVENTide builds could leave in a map's `scripts.inc`: a `message` command rewritten as `msgbox` (which closes the text box earlier than the script intended), a stray `end` written past a map-script table's terminator, an `end` written where it can never run, and lost tab indentation. It scans first and shows the counts, the affected maps and every individual line before changing anything; nothing is written until Repair is pressed, and running it again afterwards finds nothing.

Every check was calibrated against a clean copy of the decomp, and only patterns a clean copy never produces are treated as damage — so, for example, an `end` after a `goto` is left alone, because that is ordinary. It also never adds back a command that is missing compared to a clean copy: anything absent is treated as a deliberate edit, so systems removed from a hack stay removed. Restoring indentation is a separate checkbox, and injected `lock`/`release` lines are listed for review but never changed, since they cannot be distinguished from hand-written ones.

### Git

| Action | Shortcut |
|--------|----------|
| Git Panel | Ctrl+Shift+G |
| Pull from Upstream | Ctrl+Shift+L |
| Push to Origin | Ctrl+Shift+U |
| Commit | Ctrl+Shift+K |
| Configure Remotes... | -- |

The **Git Panel** also lists your branches (local and remote-tracking) with ahead/behind status and a **Switch to Branch** button that swaps all your files to the chosen branch, sets upstream, and offers a safe fast-forward when it's behind. Push remembers the branch you last pushed to, per project, so publishing to a fixed branch (e.g. `master`) is one click.

All git push and pull operations show a confirmation dialog warning about data that will be overwritten. These cannot be suppressed.

---

## Settings

Accessible from Tools > Settings:

- **General** -- Project display name
- **Advanced Diagnostics** -- Verbose internal logging for types/gender parsing (off by default)
- **Notifications** -- Re-enable previously suppressed dialogs
- **Build Environment** -- Open the Setup Wizard to install/verify build tools
- **Event Colors** -- Customize colors for constant types and command categories. Changes apply immediately.
- **EVENTide Tooltips** -- Toggle descriptive hover tooltips on/off (on by default)
- **Sound** -- Preview volume, loop count, auto-downsample rate, stereo/mono output mode

---

## Porymap Integration

PorySuite-Z integrates [Porymap](https://github.com/huderlem/porymap) as a companion visual map editor. Edit tiles and place events in Porymap, edit scripts and data in PorySuite-Z -- the two apps communicate bidirectionally.

### Setup

1. Go to **Tools > Install Porymap**
2. The installer clones the Porymap source, downloads the Qt SDK, applies PorySuite-Z patches, compiles, and deploys -- all automatically
3. Progress shows which file is being compiled so it doesn't appear hung

### Usage

- **Open in Porymap** (Ctrl+F7) -- opens Porymap to whatever map you're editing in PorySuite-Z
- If Porymap is already running, it switches to the requested map instead of opening a second window
- Clicking an event in Porymap updates PorySuite-Z's EVENTide to show that event's script
- Maps tab has right-click "Open in Porymap" context menus
- Shared file watchers detect when Porymap saves a map and offer to reload in PorySuite-Z

### Version tracking and updates

- **Check for Porymap Updates** (in Tools menu) queries the GitHub Releases API and compares against the installed version
- If Porymap is updated from within Porymap itself (its built-in updater), PorySuite detects that the patched binary was replaced and shows a warning on next project load
- The Tools menu changes to "⚠ Re-patch Porymap..." when patches are detected as missing
- Always update Porymap through PorySuite (Tools → Update Porymap) to keep bridge patches intact

### What gets patched

The installer adds event callbacks, a bridge API, and CLI argument handling to Porymap's scripting engine via `porymap_patches/apply_patches.py`. This is a search-and-replace patcher (not fragile git patches) that survives upstream Porymap updates. The patched binary lives in `porymap/` (not committed to git -- built locally).

---

## How Edits Are Saved

PorySuite-Z reads from and writes back to the original pokefirered source files:

- File > Save shows a confirmation dialog before writing
- Edits modify only the relevant fields in existing file structures (`.field = value` blocks, enum entries, etc.)
- Whitespace, comments, field order, and formatting are preserved
- **No phantom git diffs.** Every writer in the save pipeline is guarded by a byte-equality check — a file is only rewritten when its actual bytes would differ from what's already on disk. Combined with per-section snapshot guards that skip writers when their domain wasn't edited, a sound-only edit produces a sound-only diff. Earlier versions could dirty up to 19 unrelated files (species headers, learnsets, palettes, sprite PNGs) on a save that should have touched two assembly files.
- If a required source file is missing or the layout is ambiguous, the save aborts with an error and no files are changed
- Piano roll saves write the .s assembly file directly (not deferred to File > Save)
- Sound editor changes (voicegroups, song table) are written through the File > Save pipeline

---

## Build

Build your ROM directly from PorySuite:

- **Project > Make** (Ctrl+M) -- Standard build
- **Project > Make Modern** (Ctrl+Shift+M) -- Modern build variant
- **Project > Export to Patch** (Ctrl+Shift+E) -- Generate a `.bps` patch file
- **Project > Play** (F9) -- Launch the built ROM

Build output streams in real time in-app.

---

## Updating PorySuite-Z

PorySuite-Z checks GitHub for a newer release when it starts (and from **Help > Check for Updates**). If one is available you can install it in one click: the update downloads, the app closes, the new files are applied, and the app restarts on the new version.

Updates are transactional. Before anything is changed, every file the update will touch is backed up; if anything goes wrong mid-update — a locked file, a full disk, even a power loss — the previous version is restored automatically and the app tells you what happened on the next launch. Your settings, projects, caches, and any files you created or modified inside the install folder are never overwritten silently: modified files are set aside in `_update_preserved` and you're told about it.

If the install folder is a Git working copy (you cloned the repository rather than downloading a release), the built-in updater steps aside and asks you to use `git pull` instead, so it can never flatten uncommitted work.

See **TROUBLESHOOTING.md > Updating PorySuite-Z** for what to do if an update is interrupted or fails.

---

## Credits & Acknowledgements

- **Original PorySuite** by [jschoeny](https://github.com/jschoeny/PorySuite) — PorySuite-Z was originally forked from this project, but has been almost entirely rewritten. Very little of the original codebase remains.
- **PorySuite-Z** by [InnerMobius](https://github.com/InnerMobius)
- **Built with Claude** (Anthropic) — the vast majority of the code in this project was written by AI. The human developer directs architecture, tests features, files bugs, and makes all design decisions. Claude writes the code. Every commit in the git history that includes a `Co-Authored-By: Claude` line was AI-assisted.
- [Porymap](https://github.com/huderlem/porymap) by huderlem is a separate project and is **not included** in this repository. PorySuite-Z's optional installer clones and builds Porymap from its own GitHub repo on your machine. We do not distribute Porymap or any of its code.
