# EVENTide

The map/world management and event editing side of PorySuite-Z. EVENTide's editors (EVENTide, Maps, Layouts, Region Map) are toolbar pages inside the unified PorySuite-Z window — not a standalone app.

## Toolbar Pages

| Page | Purpose |
|------|---------|
| **EVENTide** | RMXP-style visual script editor — the main editing surface |
| **Maps** | Two sub-tabs: **Map Manager** (map renaming, group management, section renaming, move/delete maps, warp validation) and **Layouts & Tilesets** (layout renaming/deletion, orphan cleanup, tileset reassignment) |
| **Region Map** | Visual region map editor — staged MAPSEC assignment, region create/clone/rename/delete with engine codegen (`src/region_map.c` rewritten between marker comments), external-reference scan, "Open in Tilemap Editor" cross-tab nav |

## Event Editor

The centrepiece. A visual script editor modeled after RPG Maker XP's event editor.

### Core features
- **All event types**: Loads NPCs, triggers, signs, and map scripts from map.json + scripts.inc
- **RMXP-style command list**: `@>Text: Hello world` format. Double-click to edit. `@>` insertion line at bottom.
- **Numbered page tabs**: 1, 2, 3 (matching RMXP). On an NPC or sign each page is a condition branch; on a
  walking trigger each page is a stage. See *Event pages* below.
- **One Conditions box for every event type**: it opens with a bold **Active when** sentence saying when the
  page runs, with searchable flag/variable pickers underneath.
- **▶ Preview (Play Pokémon Cry)**: The `playmoncry` command widget has a Preview button that plays the selected species' cry from `sound/direct_sound_samples/cries/*.wav`.
- **▶ Preview / ■ Stop / 🔊 Open (Sound commands)**: The `playbgm`, `playse`, and `playfanfare` command widgets have three integration buttons. ▶ renders and plays the selected song in the background without leaving the Event Editor. ■ stops playback. 🔊 switches to the Sound Editor tab and selects the song.
- **94 command widgets**: Searchable constant pickers, context-aware dropdowns, scroll-wheel guarded. The 3-page command palette is laid out everyday-use-first — page 1 has lock/faceplayer/applymovement/trainerbattle/message/giveitem/setflag/wildbattle at the top.
- **Written for people who don't write code**: every command carries a one-sentence description, shown at the top
  of its edit dialog and in a hint strip at the bottom of the command picker that follows the mouse. Every field
  has a tooltip. Comparisons read **is exactly / is NOT / is less than / is at least / is at most / is more than**
  rather than `==` `!=` `<` `>=` `<=` `>`.
- **Display overhaul**: Human-readable names for trainers, items, species, moves, flags, vars
- **Message render modes**: the message dialog's Render dropdown picks *Normal* (`.string` + `msgbox` — the full show /
  wait / button / close routine), *Braille* (`.braille` + `braillemessage`), or *Text Only* (the bare `message`
  command — puts the words on screen and nothing else, so the script decides what happens next; use it before a
  multichoice, which needs the window left open). The MSGBOX-type combo is disabled in the two non-Normal modes
  because neither command takes a type.
- **Show Choices** (Everyday and Dialogue): type the question and the answers, one per line (up to 8). Answers
  that are exactly *Yes* and *No* use the game's Yes/No box; any other words become a menu. Each answer gets its own
  When [answer] branch: double-click it (or select it and add a command) to say what that answer does. An empty
  branch says so in the list. A message selected when you add Show Choices becomes the question, and the question
  is kept on screen while the player chooses. *If the player presses B* picks between "nothing happens" and a
  Cancel branch. The menu is placed against the right edge just above the message box; tick *Choose where the menu
  appears* to move it. If your game already has a menu with exactly those words it is used; otherwise EVENTide asks,
  then adds one (its number to `include/constants/menu.h`, its words to `src/script_menu.c`) straight away, not with
  the map's Save. Rebuild the game to see a new menu. Double-click the Show Choices line to change the question,
  answers or B button; branches keep their commands, and an answer whose branch still has commands cannot be removed
  until they are moved or deleted. On save the block becomes the usual `multichoice` / `switch VAR_RESULT` / `case`
  script, each branch under its own label right below the script, and it opens as the same block next time.
- **Warp destination**: a warp asks for the map and then *where on it the player appears*: on one of that map's
  warps (listed with their tile and where they lead, read from the map's `map.json`) or on a tile you choose. It
  writes only that one: `warp MAP, N` or `warp MAP, x, y`. (Given both, the game uses the warp and ignores the
  tile, so an older `warp MAP, N, x, y` opens and shows as the warp.) Commands placed after a warp do not run: the
  map reloads.
- **If Player Has Enough Money** (Money & Coins): asks for an amount and makes two branches, *has N or more* and
  *has less than N*. It takes no money; put a Take Money command in the first branch to charge. Saved as the usual
  `checkmoney` + `goto_if_eq VAR_RESULT, FALSE`, and a script already written that way (with its branches under
  their own labels) opens as the same block. Double-click its first line to change the amount.
- **Scene warnings** — the Problems list also catches three mistakes the game never complains about: a "$" typed
  inside a message (it ends the message there; use "¥" or write the word), a command placed after a Warp (the
  map loads and the script stops, so it never finishes), and a locked scene that can end without a Release (the
  map's characters stay frozen). Yes/No, money checks and menus can be nested inside each other's branches.
- **Full save**: Writes scripts.inc + text.inc + map.json

### Event pages

**NPCs and signs.** One page has no conditions: the **Default page**, which runs when no other page matches.
Every other page carries flag, variable or trainer conditions. When the player talks to the event, the condition pages
are checked in tab order and the first one whose conditions all match runs. The default page is the fallback.

- **Drag a condition tab left or right to change the check order.** Tab order is check order, and it survives
  save and reopen. The default page's tab is pinned in the first slot and labelled "1 (default)".
- **A page that can never run says so.** A condition page that an earlier page always beats shows an amber
  warning, and so does a new page that has no conditions yet.
- **New Page** adds a page. **Delete Page** removes the page and its script block from the file.
- **A flag or variable typed by hand is matched to the project's real constant.** Typing `402C` or `0x402c`
  saves `VAR_0x402C`, spelled the way the header spells it. Text that is not a usable name gets an amber
  warning naming the field.

**Trainers.** Tick **Trainer** in Conditions to make a page depend on whether a trainer **is beaten** or **is NOT
beaten**; **+ Add condition** requires several at once. This map's trainers are listed first. It works on walking
triggers too, for a guard who turns the player back until a battle is won. A trainer who spots the player from a
distance cannot have condition pages, and the editor warns when one does.

A trainer's own script has tabs above the command list: **First battle**, **After they're beaten**, **Rematch**
(and **Right after winning** when the battle has one). **Whole script** shows every line. The tabs only change what
is on screen; the script stays in one piece, as the game needs. **Movement** is one setting for the whole event, so the
beaten and rematch tabs carry a note saying what the game does with it.

**Walking triggers.** A trigger's pages are **stages**: each page is its own trigger on the same tile, armed by
a different value of one variable. This is the engine's own mechanism (stock FireRed uses it in Oak's Lab and
on Route 22); the editor does the stacking.

- The page header reads "Active when: VAR = N — stage k of n".
- **After this page** chooses what happens next: advance to another stage, run again, never run again, or
  leave it to another event. It is greyed out, with the reason, when the page's ending lives in a script that
  other events share.
- **New Page** on a trigger adds the next stage. **Delete Page** removes that stage and renumbers the rest.
- Triggers that already share a tile and a variable load grouped, shown as "(N stages)". Grouping is only a
  view: nothing in the files changes until a page is edited.
- Triggers elsewhere on the map that share the same gate are listed in a banner, with links to jump to each
  one and back.

**Raw Pages.** A script the editor cannot rebuild exactly as the file has it opens as a Raw Page: the script
text as written, plus an **Edit Raw Code** button. Well under 1% of stock FireRed's events load this way
(a door guard, a few townspeople). Position, graphic and the other properties stay editable.
Removing a block in a raw edit asks first, and a block that something else still uses is kept.

**Scripts that live in another file.** An event can run a script that another map's `scripts.inc` or a shared
file defines: the bike signs outside the Cerulean bike shop, every Trainer Tower floor, a shop that reuses
another shop's clerk.

- Such a script is loaded and edited like any other, as a command list or, for the few the editor cannot
  rebuild, as a Raw Page that names the file the script is in.
- An edit is saved into the file that owns the script, so it changes every event that uses it. The first edit
  lists the other maps that do.
- A script in another file is written only when you edit an event that uses it. Looking at events and saving
  never touches it. An edited script keeps its opening checks (a move tutor's "already taught" jump).
- **Edit Raw Code** and **Copy as Script** show the script wherever it lives. The dialogue listed with it is
  written back only where its wording was changed, into the file that owns that text.
- A block that lives in another file is never deleted from here, even when a raw edit leaves it out.

**A script that does not exist yet.** An event whose script no file defines (for example one placed from the
map side) opens with one empty page and a banner naming the script. Add commands, or just Save, and the
definition is written, which clears the `undefined reference` build error.

### Creating and duplicating events

- **New Event ▾** (toolbar) creates a walking trigger (tile, elevation, and an optional "Run once, then never
  again" that claims a free saved variable) or a hidden item. Existing events keep their order.
- **Duplicate Event** (toolbar) copies a whole event under its own script labels. The original is untouched.
  Grouped stage triggers cannot be duplicated this way, and the editor says so.
- A trigger's tile and elevation are editable in the left panel. Moving a trigger changes only the map file.

### Color scheme (RMXP-style)
Only specific categories get colored — plain text/choices/structure stays default:
- Flow (goto/call) → red | Conditionals → amber | Set Move Route → maroon
- Flags/vars → purple | Items → lime | Sound → orange
- Screen effects → teal | Battles → bright red | Pokemon → gold
- All customisable in Settings → Event Colors (changes apply immediately)

### Movement editing
- **Set Move Route**: Maroon block with inline `$>` steps. Auto-scaffolds new movement labels.
- **Move Route Editor**: RMXP-style popup with 6 category tabs and all 177 movement macros from `asm/macros/movement.inc`
- **Move Camera (Cutscene)**: Full camera control dialog for cutscene sequences. 6 tabs: Pan, Slide, Screen, Effects, Timing, Sound. Mixes movement macros (panning) with script commands (fades, shaking, sound) in one sequence. Auto-generates `applymovement LOCALID_CAMERA` blocks wrapped in SpawnCameraObject/RemoveCameraObject.

### Position intelligence
- **Position overrides**: X/Y spinboxes update per condition page based on OnTransition `setobjectxyperm` commands. Amber background + tooltip shows the source script.
- **Cross-references**: Clickable notes when other scripts modify an NPC's position, with actual coordinates shown inline.

### Navigation
- **Go To →**: Follows goto/call/trainer battle targets across pages and events. Also available as a button directly inside command edit dialogs — any popup for call/goto/call_if_*/goto_if_* commands shows Go To alongside OK/Cancel.
- **Set Flag → Page linking**: `setflag`/`setvar` commands show "→ activates Page N", Go To jumps there
- **Script Lookup** (Ctrl+Shift+F): Project-wide search across 5,300+ labels. Navigates to map/event/page.
- **Find in commands** (Ctrl+F): Inline search with highlight, Next/Prev, wrap-around
- **External script resolution**: Recursively loads shared scripts from `data/scripts/` and `event_scripts.s`
- **Open in Porymap**: Toolbar button launches Porymap focused on the current map

### Porymap bridge

Porymap is NOT bundled — PorySuite downloads, updates and bridges to it. Never edit Porymap to make a
feature work: build it on the PorySuite side or go through the bridge. Integration that required changing
Porymap would break on the user's next Porymap update and would not exist on anyone else's install.

- Event Editor exposes bridge API methods so Porymap can remotely navigate to maps, select events, and trigger reloads
- Maps tab: right-click context menu with "Open in Porymap"
- Layouts tab: "Open in Porymap" button opens the first map using the selected layout

**The protocol, both directions:**

| Direction | File | Carries |
|---|---|---|
| Porymap → PorySuite | `porysuite_bridge.json`, watched by `BridgeWatcher` | `map_opened`, `sync_request`, `event_selected`, `edit_request` |
| PorySuite → Porymap | `porysuite_command.json`, polled by patched Porymap | `openMap` (optionally with `select`), `selectEvent` |

Both sides of the channel, plus the `onMapSaved` / `onEventSelected` callbacks and the CLI project argument,
come from `porymap_patches/apply_patches.py`, which patches Porymap's C++ at install time by anchor string.

**Jumps select the same event in Porymap.** When EVENTide is sent to an event (a trainer, a shop, a script line
a project plugin opens), the map and that event go to Porymap in one command: Porymap opens the map, switches to
its Events tab and selects the event, named the way `map.json` names it (its list and row). While Porymap is
opening a map PorySuite-Z asked for, its own "event selected" reports are ignored: Porymap selects the map's first
event by itself and reports it under the previous map's name. Selecting needs a Porymap installed with the
`selectEvent` patch; the installer records each build's abilities in the `.psinstalled` marker (`features:`), and
an older build keeps just following the map (the log says once to reinstall, and the Tools menu entry reads
"⚠ Update Porymap (adds ...)..." naming what an update would add).

**Porymap save → EVENTide: handled, and seamless.** The `SharedFileWatcher` sees `map.json` / `scripts.inc`
change and calls `reload_current_map()`. With no unsaved edits that reloads silently, re-fingerprints, and
restores the event and page the user was on. With unsaved edits the user gets exactly one Save/Discard/Cancel
prompt. EVENTide's OWN saves are not reported back: the save records what it wrote (content hash,
`core/own_writes`, via `_note_own_write`) and the watcher drops a file that still holds exactly that, so a save does
not reload the map. Any later change by another program has different bytes and is still picked up.

**EVENTide save → Porymap: deliberately left to Porymap (decided 2026-10-24).** Nothing is sent on save, so
Porymap learns from its own file watcher and shows its "file has changed on disk, reload?" prompt
(`porymap_src/src/mainwindow.cpp`, the `fileWatcherWarning`). That is a prompt, not data loss, and the user
chose to leave it there rather than extend the patch set. **Do not add a `reloadMap` command action for this.**
Every patch is another C++ anchor that can drift when Porymap updates upstream, and the gap it closes is one
dialog. If this is ever revisited, test whether sending the existing `openMap` for the already-open map makes
Porymap re-read it, before adding a new patch.

### Pickers instead of typing
Nothing in a command dialog has to be typed as a raw constant, bar one deliberate exception.

- **Dropdowns show the project's own names.** An item, species or move the project has renamed is listed
  under its in-game name. The raw constant stays visible, and it is still what is saved.
- **Value fields** (Set Variable, Add/Sub, both compares, both conditional compares) offer every enum-style
  constant **your project** defines, read out of `include/constants/`, with the prefix stripped for reading and
  the raw constant kept underneath. A project that invents its own families of constants gets them listed like
  any other; nothing in EVENTide knows the name of a single game constant. Plain numbers and TRUE/FALSE sit at
  the top of the list, and anything can still be typed if it is not offered.
- **"Which character?" fields** (all ten object commands) list *This event*, *The player*, and then every
  character on the map by who they are and what sprite they use — `Joe — Man`, `Item ball — Potion` — rather
  than a bare local id. Wait for Movement's `0` entry reads *Everyone who is moving*, which is what it means.
- **Buffer Number** offers your variables. **Buffer String** offers the text this map already has.
  **Multi-Choice** offers your `MULTICHOICE_*` option lists. **Set Metatile** offers your `METATILE_*` tiles.
- **An id or constant EVENTide doesn't recognise is written back exactly as you typed it.** Nothing is quietly
  respelled, so a hand-written script keeps its own wording after a round trip through the editor.
- The one field left as free text is the fallback editor for commands that have no dialog of their own and that
  your project has not described (see below). It takes the arguments verbatim, the way the script file spells
  them, and its tooltip says so.

### Commands your project adds
A project can add script commands of its own: a `.macro` in `asm/macros/event.inc`. By default EVENTide shows
such a command as one text box. Write a few comment lines directly above the `.macro` line and it becomes a
proper command instead, with a name, a description, a place in **Add Command**, and a dropdown for each setting:

```
	@ eventide name: Give Treasure
	@ eventide section: Items & Rewards
	@ eventide help: The player holds a treasure up, and it is theirs.
	@ eventide param what: Treasure | ITEM_ TREASURE_
	.macro givetreasure what:req, count=1
```

- **name**: what the command is called in the list and in Add Command. Only a macro with a name changes.
- **section**: the Add Command heading it goes under. An existing heading is joined. Any other name becomes a new
  heading on page 1.
- **help**: the one-line description shown in Add Command and at the top of the command's dialog.
- **param**: which families of constant a setting takes, by prefix. Every constant with that prefix in
  `include/constants/` goes into one searchable dropdown, so one box can offer two families (here, bag items and
  the project's own treasure ids). A label can come first, before a `|`. A setting with no `param` line gets the
  ordinary value picker. A required setting must be picked before the dialog will close, and an optional one left
  empty uses the macro's own default.
- **A setting that names a character**: instead of prefixes, write `@object` after the `|`, for example
  `@ eventide param who: Character | @object`. That setting then gets the same "which character?" box the built-in
  movement commands use: *This event*, *The player*, and every character on the map you are editing, listed by who
  they are. What is saved is the character's real local id (a `LOCALID_` name or a number), and switching maps
  switches the list. An id from another map, a number or a variable that is not in the list is kept exactly as
  written. An `@` word EVENTide does not know is ignored, so the setting falls back to its prefixes or the plain
  value picker.

These are comments, so the build never sees them. The command list then reads `@>Give Treasure: Nugget`.

A project plugin (see PorySuite-Z's `docs/PROJECT_PLUGINS.md`) can also offer names for a prefix. They appear in
these dropdowns as soon as the plugin has saved them, before the next build has generated the header. A plugin
can also add entries at the bottom of the command list's right-click menu, on the commands it cares about, and
open a script line here from its own page (the map already open is not reloaded; changing map asks first).

### Picking a sprite by looking at it
Both places that choose an overworld graphic — the NPC's **Graphic** field and the **Change Graphic** command —
have a **Browse…** button beside them. It opens a searchable grid of every `OBJ_EVENT_GFX_*` the project defines,
drawn as thumbnails, with the selected tile's raw constant shown underneath so what reaches the script is never a
mystery. A constant the project defines but ships no picture for is still listed; it is a valid choice, it just
has no tile.

Thumbnails are the first frame of each sheet, rendered through `core.sprite_render` (never a flat `QPixmap`).
Overworld palettes live apart from the PNG, keyed by palette tag, so the gallery shows the sheet's own baked
palette rather than an unsaved palette edit from the Overworld Graphics tab.

### Choosing a map
**Graphic is the first row of Event Properties**, and the animated sprite preview sits in that row rather than
at the bottom of the column, with **Open PNG** and **OW Graphics** beneath the picker. The preview is fixed at
70x72 and scales anything larger down to fit, so a 64x64 sheet cannot stretch the row.

The **Map** box sits on the Event Editor's own toolbar — no dialog. Type any part of a name and the list
narrows; press Enter or pick from the drop-down to open it. It matches anywhere in the name, not just the start,
so "cave" finds a map whose name ends in one. The wheel does nothing unless the list is open, so scrolling the
page over it cannot swap your map. Cancel an unsaved-changes prompt and the box snaps back to the map you are
really editing.

### Templates that include a message
A `message` command saved in a **My Templates** entry can leave its label blank. On Save, EVENTide names it
`<Map>_Text_<n>`, picking a number that is not already taken, and writes the text into the map's `text.inc`.
That means one template can be applied to several events on the same map without their text labels colliding —
each gets its own, and each is edited in the normal Show Message dialog with the usual line-limit counter.

A message that does carry a label works the same way: the words stored in the template are used, and each event
gets its own copy in its own map's `text.inc`. Only a project-wide text from `data/text/` keeps its shared label.

Templates can also carry `$UNUSED_FLAG$`, which is swapped for a real spare flag each time the template is
applied.

### Inserting a template into a script you are already editing
**Insert Template ▾** (next to Add Command), or right-click a command → **Insert Template**, drops one of My
Templates into the current page below the selected line, the same way Paste does. Nothing else on the page
moves, and the event's other pages and settings are left alone. With nothing selected it goes at the end. If
there are commands below the insertion point, the template's closing `end` is left out, so they still run. One
Undo takes the whole insert back out.

If the template carries a command your project has described (one with a constant dropdown — see *Commands
your project adds*), inserting it first asks you to pick each of those settings, with the template's stored
choice already filled in. OK keeps what the template says; picking something else writes your choice into the
inserted command, so one hand-out template covers any item without editing the command afterwards. Cancel
inserts nothing. **New Script → My Templates** asks the same way. The inserted command stays editable — a
double-click reopens it with the same dropdown.

**New Script → My Templates** is different: it replaces the event's whole script, every page, with the
template. Use it to start a fresh event, not to add to one. If the event already has commands, it asks first.
The prompt says how much would be lost and points you to Insert Template. **No** is the default and keeps the
script. An empty script, or one that is only `end`, is replaced without asking.

### Script creation
- **New Script templates**: NPC Scripts, Signs, Map Scripts, Standard Wrappers, Field Objects, Item Balls.
  Each one writes the same shape vanilla pokefirered uses for that job, with every step visible in the command
  list: a talker is Lock, Face Player, Show Message, Release, End; an item giver checks its flag, gives the item
  with the normal "obtained" message, stops if the bag is full, then sets the flag; the Nurse calls the shared
  Pokémon Center script and releases afterwards; the Mart writes its own item list (ending in `ITEM_NONE`) on a
  second page; Cut Tree, Rock Smash and Strength Boulder hand over to the game's shared scripts for those moves.
  The Hidden Item *script* template gives its item once using the flag it picks; for the classic hidden item
  that needs no script at all, use **New Hidden Item**.
- **New Hidden Item**: Creates a data-only hidden item (no script) with auto-found unused flag
- **Hidden Item Editor**: Dedicated property panel for hidden items (item, flag, quantity, position, elevation, underfoot)
- **Find Unused Flag**: Scans the project for a slot that is referenced nowhere in `src`, `data`,
  `include` or `asm` AND sits outside the regions the engine addresses by slot number. If the event
  already has a flag, it asks first and tells you how many scripts on this map still name that flag —
  replacing one that a `setflag` elsewhere still points at breaks the pair silently.
- **Add Map Script**: Gives the map a script that runs on its own, with no NPC to talk to and no tile
  to step on. You pick the moment — as the map loads, on arrival, once a variable reaches a value,
  and so on — and get an empty script to write. The list of moments is read from the project's own
  `include/constants/map_scripts.h`, so a hack that adds one gets it offered.

### Making someone appear partway through the game

The engine does not draw an object while its hide flag is on, so the pattern is: the flag starts on,
and the scene turns it off.

1. Give the NPC a flag in **Hide when flag** (`Find unused` picks a free one).
2. Make that flag start switched on. Two ways, both supported:
   - **Add Map Script → On Transition**, then `Set Flag` on it. On Transition runs before the map's
     objects are drawn, so the NPC is never shown. This keeps everything inside the one map.
   - **Variables & Flags → "Switched ON when a new game starts"**. This is how vanilla does it, in
     one script shared by the whole game.
3. In the scene that reveals them, use **Add NPC/Object** on their local id. That command ignores the
   hide flag, so they appear for the scene without the flag having to change.
4. When they should be gone for good, `Remove Object` and `Set Flag` — and the flag keeps them away
   on every later visit.

### Heal locations (where the player lands and respawns)

**Tools → Heal Locations…** lists every place the game can send the player back to, read from the
project's `src/data/heal_locations.json`. Add, remove and edit them there; the build turns the file into
the `HEAL_LOCATION_*` constants.
- **Where you land when flying or teleporting**: the map and tile Fly and Teleport bring you to.
- **Where you reappear after the whole party faints**: the map, and the person you appear in front of
  (picked from the people on that map, or *Nobody (0)*).
- **Extra respawn settings, only when your project's engine reads them.** If the project's template
  `src/data/heal_locations.json.txt` reads `respawn_x` / `respawn_y` (the tile you reappear on) or
  `respawn_dir` (the way you face), those controls appear, each with an *Engine default* choice that
  leaves the value out of the entry. Any other value the template reads gets a plain text box. A stock
  project shows only the stock fields.
- **Same tile as above**: when both maps are the same (a place that heals you on the spot), tick this and you reappear on the
  place's own tile. There is then only one spot, so moving the heal marker in Porymap moves where you
  reappear too. The first use adds that rule to the project's template. Shown only when the template
  reads `respawn_x` / `respawn_y` in a way PorySuite recognises.
- **Nothing you did not change is rewritten.** Values the dialog does not know, and every field you did
  not touch, are saved exactly as they were. An entry with no ID or no map, or two entries with the same
  ID, stop the save and are named.
- Red entries point at a map that no longer exists, or lack a value the project's engine needs.
- The **Set Respawn Point** command offers a newly added place as soon as you save, without a build, and
  picks up edits made to `heal_locations.json` outside PorySuite.

### Command list interaction
- **Keyboard**: `Del` delete, `Ctrl+C` / `Ctrl+X` / `Ctrl+V` copy / cut / paste, `Ctrl+D` duplicate,
  `Alt+Up` / `Alt+Down` move, `Ctrl+Z` undo, `Ctrl+Shift+Z` (or `Ctrl+Y`) redo, `Ctrl+F` find.
- **Select several commands** with Ctrl-click or Shift-click. Delete, Copy and Cut act on the whole selection.
  A selected Show Choices, When or Branch End line brings its whole block, so half a block is never copied or left.
- **Choices inside choices**: a Show Choices can go inside any answer's branch, as deep as you like, and the list
  indents each level the way RPG Maker does. Selecting a Show Choices line and adding a command puts it in the first
  answer. Move Up / Down moves a Show Choices line together with its whole block; When and Branch End lines stay
  with their block, and a command stepped past one of them moves into the next branch or out of the block. No labels
  to manage: each block gets its own on save, and a pasted copy gets new ones.
- **Undo / redo**: 50 levels, covering add, edit, delete, duplicate, paste, move and drag-reorder. The history
  belongs to the page you are looking at and resets when you switch page, event or map.
- **Drag-to-reorder**: InternalMove drag-drop
- **Right-click context menu**: Edit, Cut, Copy, Paste, Duplicate, Move Up/Down, Insert, Delete, Go To →
- **Command selector**: 3-page tabbed dialog with search bar, a "Recent" row, and a heading over every section.
  Page 1 leads with an **Everyday** shortcut (Show Message, Give Item, Set Flag, If Flag, Set Move Route, Wait
  for Movement, Play Sound Effect, Change Graphic); the commands in it also appear under their own headings
  further down. Lock/Release sit at the bottom, since EVENTide adds them for you. Hovering a button shows its
  description in the strip along the bottom.
- **Give Item vs Add Item**: *Give Item* (`giveitem`) plays the jingle and prints "You got the X!"; *Add Item*
  (`additem`) puts it in the bag in silence, for when the script says something of its own.
- **Tooltips**: Descriptive hover tooltips on all controls, edit dialogs, and command palette. Toggleable in Settings.

## Architecture

- **`ui/event_editor_tab.py`** — Main editor (~12,400 lines). Stringizer, command widgets, edit dialogs, page building, load/save, color scheme, position overrides, cross-references, hidden item editor, tooltips.
- **`ui/script_search_dialog.py`** — Project-wide script label search dialog (Ctrl+Shift+F).
- **`backend/script_index.py`** — Label index. Scans all scripts.inc + data/scripts/ on project load (~5,300 labels, <1 second).
- **`backend/eventide_utils.py`** — Script parser, text parser, save writers.
- **`backend/trigger_stages.py`** — Groups stacked walking triggers into stage pages and recognises related
  triggers. A view over the map data, never a migration.
- **`backend/constants_manager.py`** — Loads all project constants from C header files. Supports live push of new `OBJ_EVENT_GFX_*` constants from the Overworld Graphics tab via cross-tab sync.
- **`backend/map_renamer.py`** — Map rename, group/section management, orphan cleanup.
- **`ui/layouts_tab.py`** — Layouts & Tilesets sub-tab (embedded in Maps tab). Layout rename/delete, orphan cleanup, tileset assignment.
- **`backend/layout_renamer.py`** — Layout rename/delete, orphan cleanup, tileset assignment.
- **`backend/tileset_renamer.py`** — Secondary tileset renaming with repo-wide reference updates.
- **`backend/warp_validator.py`** — Find and clean invalid warp destinations.
- **`backend/region_map_manager.py`** — Region map grid operations, clone/rename/delete, image rendering.
- **`backend/file_utils.py`** — Shared text file utilities.
- **`ui/widgets.py`** — Reusable widgets: `ConstantPicker`, `MapPicker`, `SpritePreview`.

## Save model

All saves are manual — only the Save button (or Ctrl+S) writes to disk. `_collect_current()` syncs UI fields to memory when switching between objects/pages but never writes to disk. Save/Discard/Cancel dialog on close, map switch, or refresh. External file watchers (Porymap saves, other tools modifying `map.json`/`scripts.inc`) also trigger a Save/Discard/Cancel prompt before clobbering unsaved edits — see `reload_current_map(force=False)`.

**Save will not write over a file that changed underneath it.** `_load_map` and `_resolve_external_scripts` record a content hash of every file they read into `_disk_state`; `_on_save` calls `_changed_on_disk()` before any writer runs and, if anything differs, offers Reload from disk / Save anyway / Cancel (default Cancel). This is deliberately NOT delegated to the file watcher — a watcher is a best-effort notification that can be missed, and its own prompt offers Save, which lands back in `_on_save`. The check belongs at the point of writing and is keyed on what was actually read. See the 2026-10-24 `docs/BUGS.md` entry before changing it.

**What a save is allowed to touch.** The map's own `scripts.inc` / `text.inc` / `map.json`, and — only when their
commands actually differ from what was read off disk — the shared files holding external labels the map references
(`data/scripts/*.inc`, `data/event_scripts.s`). Resolving a shared label so the editor can DISPLAY it is not editing
it; `_save_external_scripts` compares against `_external_baseline` and skips everything unchanged.

**What the writer is NOT allowed to do.** `lines_from_commands` emits exactly what the command list holds. It does not
add a `lock` it thinks is missing, does not terminate a data table, and does not terminate a block that fell through
into the next label in the original file. Comments and blank lines are replayed through `merge_hidden_lines`.
`_parse_script_lines` matches on the first token (`head == 'name'`), never on a prefix. All of this is guarded by
`tests/test_eventide_script_roundtrip.py` — see the five 2026-10-24 entries in `docs/BUGS.md` for what happened the
last time any of it was not true.

**Untouched means untouched.** A script is written back only if it was edited. Opening a map and saving it
without changes leaves every file byte-identical, which is checked across every map of stock FireRed. Damage
left by older builds is no longer cleaned up silently during a save: it is reported in a banner under the
toolbar and fixed only with that banner's **Repair…** button, which lists exactly what will be removed first.

**A failed save does not leave half a map.** Each file is written to a temporary file and swapped into place.
Text is written before scripts, and the map file after both, so nothing on disk points at a script or a text
that was never written. The editor keeps its state after a failure, so saving again finishes the job.

## Docs
- `GUIDE.md` — User guide for the PorySuite/Porymap/EVENTide workflow
- `script_commands.md` — Full FireRed bytecode reference
- `TROUBLESHOOTING.md` — EVENTide-specific troubleshooting

## Test project
`porysuite/pokefirered` is the test copy. Never touch `C:\GBA\pokefirered` during porysuite work.
