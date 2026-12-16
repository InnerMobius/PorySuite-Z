# PorySuite-Z music architecture — PROTECTED

> **PROTECTED MUSIC ARCHITECTURE — DO NOT MODIFY WITHOUT EXPLICIT OWNER AUTHORIZATION.**
>
> This document describes how PorySuite-Z handles songs: the `.mid` and `.s` files, `midi.cfg`, voicegroups, the
> integrity sweep, Make / Make Modern, git pulls, Song Build Protection, Refresh from MIDI, the Piano Roll and the
> Sound Editor. The project owner put the whole system under protection on 2026-12-04. Read this document **before**
> investigating or changing anything music-related, and read the section for the system you are about to touch.
>
> - A request to fix bugs, run an audit, preserve data, improve compatibility, refactor, clean up or "make things
>   consistent" does **not** authorize changing anything described here.
> - Something that looks redundant, backwards or wasteful here (a `.mid` rendered from a `.s`, file times moved on
>   purpose, two files describing one song) exists for a recorded reason, given in that section's "Why" part.
> - When something here looks wrong, **report it to the owner with evidence and change nothing.**
> - Permission to fix one music bug authorizes that fix only.
> - Never add a second way of deciding which of a song's files is its source (section 1). Never route around a
>   protected function with an alternative implementation.

How the protection is enforced, and what it covers, is in "Protection and safeguards" at the end of this document.

How to read the references:
- `file.py: function` points at code in this repository.
- "BUGS" and "BUGS_ARCHIVE" are the maintainer's private development records (`docs/BUGS.md`, `docs/BUGS_ARCHIVE.md`).
  They are deliberately not published. Entries are cited by heading and date, so a maintainer can find them.
- "DAW assessment" is `docs/DAW_IMPROVEMENT_ASSESSMENT.md` (also private).
- Where no record gives the reason for something, this document says "reason not recorded". Do not invent one.
- "(2026-12-04 audit)" marks behaviour whose current form comes from the data-preservation audit of that date.

---

## Why this document exists

On 2026-12-04 a general data-preservation audit changed the integrity sweep so that it no longer generated a `.mid`
for songs whose music exists only in their `.s`. That generation is intentional: other MIDI tools, PoryDAW in
particular, can only open a song that has a real `.mid`. The owner had the sweep put back the same day and ordered
permanent protection for the whole music system.

Earlier, the owner had already frozen these parts (BUGS "PorySuite: preserve-unknown audit CONCLUDED — remaining
limitations classified; sound architecture frozen — 2026-12-04") because they "went through long development and
compatibility testing, and earlier sessions kept revisiting them from conflicting angles": the MIDI-versus-`.s` source
architecture, song source priority, Refresh from MIDI, Make, Make Modern, git pull handling and PoryDAW compatibility.

### Data preservation is not a reason to change this system

PorySuite's rule *never silently lose project data* applies to songs too, but it does not override this document.

- **Generating a MIDI representation of a song is not destructive.** The integrity sweep's `.mid` for an
  assembly-only song is intentional and must never be removed or disabled by a preservation audit.
- **An intentional compile or conversion is not a data-loss bug.** `mid2agb`, Refresh from MIDI and a Make step that
  rebuilds a song's `.s` from its `.mid` do exactly what they are for.
- **A rebuild the user explicitly asked for is different from silently deleting data during an unrelated edit.** Only
  the second is what the preservation rules forbid.
- Where the two seem to conflict, keep the established music behaviour and report the conflict to the owner.

### Owner decisions that stay as they are

- A voicegroup with more slots than a MIDI program number can reach (past slot 127) cannot be sorted. The sort
  refuses before writing and names the songs. Such a voicegroup is left as it is, by decision.
- The Sound Editor's BPM box stores half the BPM (the engine's tempo unit is BPM/2), so an odd BPM saves one lower.
  This is an engine limitation, left alone by decision.

## 0. The two files every song has

A pokefirered song lives in `sound/songs/midi/` as two files, plus one line in a shared settings file:

| File | What it is | Who writes it |
|---|---|---|
| `<song>.mid` | A standard MIDI file. In pret's build it is the **source**. | A MIDI editor (for example PoryDAW), PorySuite's Piano Roll and tempo saves, PorySuite's integrity sweep, or git. |
| `<song>.s` | Assembly that the game links. In pret's build it is **generated** by `mid2agb` from the `.mid`. | `mid2agb` (the build), PorySuite's saves, a text editor, or git. |
| `midi.cfg` (one line per song) | The `mid2agb` options for each song: `-G` voicegroup, `-V` volume, `-R` reverb, `-P` priority, `-E`, `-N`, `-L` and others. | PorySuite, other editors, git. |

pret's rule, in `audio_rules.mk`:

```
sound/songs/midi/%.s: sound/songs/midi/%.mid sound/songs/midi/midi.cfg
        mid2agb ...
```

So `make` rebuilds a `.s` whenever its `.mid` **or the one shared `midi.cfg`** has a newer file time. `make` reads
nothing but file times. Most of this system exists because of three facts:

1. File times do not say who wrote what. Git sets them in checkout order, not in the order anybody made the music.
2. Some songs have music only in their `.s`. The `.s` was written by PorySuite or by hand, and the `.mid` beside it is
   a 26-byte empty "placeholder". Running `mid2agb` on a placeholder turns the song into an empty header.
3. Other programs, PoryDAW in particular, edit only the `.mid` and leave the `.s` stale until the next build.

Record: BUGS "SONG WRITER — CORRECTION: I had the two halves BACKWARDS. The .mid is the build source. — 2026-10-29"
(from the game Makefile: `MID_SRCS := $(wildcard $(MID_SUBDIR)/*.mid)` and `clean-assets: rm -f $(MID_SUBDIR)/*.s`).

---

## 1. MIDI vs assembly: which file is the song's source

**What it does.** Every part of the system first decides what kind of song it is handling:

- **MIDI-sourced.** The `.mid` exists and holds real music. The `.mid` plus its `midi.cfg` line is the source, and the
  `.s` should be exactly what `mid2agb` makes from them.
  - `safe_song_save.py: is_midi_sourced`
  - `midi_ownership.py: is_placeholder_mid`: a file of 30 bytes or less, or one with no audible `note_on`, is a
    placeholder. A `.mid` that cannot be parsed is treated as **real**.
- **`.s`-only ("PorySuite-written").** The `.mid` is a placeholder and the `.s` plays notes. The `.s` is the only copy
  of the music.
  - `midi_ownership.py: is_porysuite_written`, `s_has_music`
  - A placeholder beside a silent `.s`, like vanilla `mus_dummy`, is just an empty song and gets no special treatment.
- **A `.mid` that is only a render of the `.s`.** **(2026-12-04 audit)** The Piano Roll save treats such a `.mid`
  (the kind an integrity sweep writes) as a render, not as a source (`safe_song_save.py: mid_is_render_of`).

**Interactions.**
- Every other system branches on this question: the sweep (2), the saves (12, 13), the voicegroup sort (14), Refresh
  (11), the `midi.cfg` settle (6) and the Make song check (7).
- When the question is "which of the two files holds the *newest* music", the answer comes from content (section 7),
  never from file times.

**Why the unusual parts exist.**
- *Unreadable means real.* "the cost of being wrong here is one song rebuilt that need not have been, against
  overwriting a composition nobody can read back" (`is_placeholder_mid`, comment).
- *"PorySuite-written" needs a `.s` with notes.* pret FireRed's own `mus_dummy.mid` is a 26-byte empty MIDI. Without
  this rule it "was 'protected as a PorySuite-written song'". BUGS_ARCHIVE "FIXED - Music build protection assumed one
  project's layout (…) instead of each project's own rules - 2026-11-15".

**Recorded decisions and regressions.**
- The v0.1.42b model, "PorySuite owns the `.s`, and the `.mid` is deliberately neutralised", was found to be "exactly
  backwards the moment the owner edits a `.mid` in PoryDAW". BUGS_ARCHIVE "FIXED — an edit made in PoryDAW never
  reaches the ROM: PorySuite backdated the `.mid` so make skipped mid2agb — 2026-11-12".
- Owner's classification, 2026-12-04: "The `.mid` is the source when it holds the music", marked INTENTIONAL.

**Compatibility that depends on it.**
- PoryDAW interoperability (17).
- Protection of `.s`-only songs from being emptied by `mid2agb` (2, 6, 7, 10).

---

## 2. The song integrity sweep (`core/sound/song_integrity.py: run_sweep`)

**What it does.** The code is identical to the version committed before the 2026-12-04 audit. Since the protection
was added the file differs from that commit only by `PROTECTED MUSIC BEHAVIOR` comments (checked by comparing the
two versions' syntax trees, which ignore comments):

1. It walks every `sound/songs/midi/*.s`, or just the labels it was given, and skips songs with no `.s`.
2. It parses the `.s`. A song with no tracks or no NOTE/TIE is skipped (`skipped_empty_s`). The `.mid` is not touched.
3. When the `.mid` is missing, 30 bytes or smaller, or has no audible note, it renders a `.mid` from the `.s`
   (`midi_exporter.write_midi_file`) and lists the song in `regenerated`.
4. When the `.mid` holds real notes, it renders the `.s` in memory and compares (`_compare_render_to_disk`). It
   rewrites the `.mid` (`refreshed_stale`) **only** when all three hold:
   - the notes match;
   - the tempos differ;
   - the MIDI ledger says PorySuite itself wrote that `.mid` (`is_external_edit(..., when_unknown=True)` is False).

   Otherwise the `.mid` is left alone (`skipped_real_mid`). A read error or comparison error also leaves it alone.
5. Rendering is byte-equality guarded: an identical `.mid` is not rewritten (`write_midi_file`).
6. Each `.mid` it wrote is dated now minus one hour. In a protected project (section 10), `song_guard.mark_source`
   adds the `.s`'s record line marking it as the song's source.
7. It then runs `midi_cfg_freshness.settle_midi_cfg` over **all** songs (section 6).

**The sweep never rewrites a `.s`'s music.** The only `.s` change it can cause is the protection record line, and only
in protected projects. The records hold no statement that it ever wrote a `.s` (no record found).

**Where it runs:**
- `ui/sound_editor_tab.py`, project load, all songs, "BEFORE the song list paints".
- `ui/unified_mainwindow.py: _on_make`, step 1, all songs, for both Make and Make Modern.
- `ui/unified_mainwindow.py: _on_sound_s_changed`, for one song, when the folder watcher reports an outside change to
  that `.s` (section 5).
- `core/sound/safe_song_save.py: _sync_s_only_mid`, for one song, right after a Piano Roll save that wrote only the
  `.s` of an assembly-only song (section 12, C60; owner's correction of 2026-12-04).

**Why the unusual parts exist.**
- *It writes a `.mid` from a `.s`, the "wrong" direction for pret.* The module docstring gives two scenarios:
  - (A) a hand-edited `.s` beside a placeholder `.mid` is emptied the next time anything makes `midi.cfg` newer;
  - (B) a stale committed `.mid` restored by git replaces a hand-composed `.s`.

  The 2026-10-29 record calls this "by design, to rescue hand-edits out of a generated file before `clean` eats them"
  and says "Keep song_integrity's sweep - it rescues real hand-edits". BUGS "SONG WRITER — CORRECTION … — 2026-10-29".
- *The stale-tempo refresh needs the ledger.* Without the ledger condition, the sweep "rewrote a real `.mid` from its
  `.s` when the notes matched and only the tempo differed ('phantom tempo')". This would revert a composer's tempo
  change. BUGS_ARCHIVE "FIXED - Music build protection assumed one project's layout … - 2026-11-15".
- *Channel is part of the note comparison.* Channel is included so that "a hand-made / DAW .mid" with different routing
  is never judged the same song (`_note_signature` docstring).
- *Tempo is compared as rounded BPM.* Two renders can differ by 1 µs per beat for the same BPM (`_tempo_signature`
  docstring).
- *`midi.cfg` is settled over all songs, not "now minus one hour".* The old one-hour backdate in a one-song watcher
  sweep left 371 songs older than `midi.cfg`, and a terminal `make` rebuilt them all. BUGS "NOTE - Any change to
  sound/songs/midi/midi.cfg regenerates EVERY song .s from its .mid - 2026-11-15" (see its CORRECTED block), and BUGS
  "FIXED (PorySuite side) / PROPOSED (game side) - A harmless midi.cfg change made the build rebuild every song -
  2026-11-15".
- *`mark_source` after a render.* Without it, "the build's guard would see both files changed and stop" (code
  comment). BUGS_ARCHIVE "FIXED (opt-in) - Terminal `make`, `make clean`, pulls and branch switches … - 2026-11-16".
- *The one-hour backdate of the `.mid` it just wrote.* Reason not recorded beyond the module docstring's
  invariant: the `.s` must be newer than its `.mid` and `midi.cfg`.

**Recorded decisions and regressions.**
- The 2026-11-15 tempo-save entry re-measured the sweep with the repaired exporter: "it would leave all 382 songs that
  have notes alone. Re-check if `_compare_render_to_disk` changes." BUGS_ARCHIVE "FIXED - Sound Editor tempo save
  rewrites the song's .mid through a lossy converter and destroys music - 2026-11-15".
- **2026-12-04, round 2 of the audit** changed the sweep to skip `.s`-only songs whose `.s` holds lines `mid2agb`
  never writes (`skipped_s_only`). That broke the `.mid` that other MIDI tools need. **The owner had it put back the
  same day**: the sweep renders a `.mid` for every `.s`-only song with notes, whatever other lines its `.s` holds.
  This is permanent. A preservation audit must never remove or narrow it.
- BUGS "EVENTide reloaded the map it had just saved … — FIXED 2026-12-03" notes the sweep's own writes are not
  recorded in `core/own_writes`.

**Compatibility that depends on it.**
- Every song whose `.s` plays notes gets a real `.mid`, which tools that work on `.mid` files (PoryDAW) need. See 17.
- Make step 2 is told which songs the sweep just rendered (`rendered_from_s`), so they classify as `.s`-authored, not
  as conflicts.

---

## 3. Assembly to MIDI (`core/sound/midi_exporter.py`)

**What it does.**
- `song_to_midi(song, edit=None)` turns a parsed song into a type-1 MIDI file. It has a conductor track (tempo, loop
  markers) plus one track per song track.
- Every track is laid out on a real playback clock (`expand_song` / `_expand_track`), so pattern calls take their real
  time.
- `write_midi_file(song, path)` saves that file unless the bytes are identical. It never raises: it returns False and
  leaves the old file alone.

**Interactions.** Used by:
- the integrity sweep (2), to render missing or placeholder `.mid` files;
- the Piano Roll save (12): as the expected result, and as a full export only when allowed;
- the `.s` import dialog (`s_file_import_dialog.py`), which always renders the companion `.mid`.

**Why the unusual parts exist.**
- Before 2026-11-15, the exporter:
  - advanced its clock only on WAIT (pattern calls took zero time);
  - skipped PATT/PEND;
  - dropped BENDR/LFOS/MODT/TUNE/LFODL/XCMD and trailing silence;
  - drifted volume.

  It round-tripped 28 of 383 songs. After the repair it round-trips 383 of 383. Record: BUGS_ARCHIVE "FIXED - Sound
  Editor tempo save rewrites the song's .mid through a lossy converter and destroys music - 2026-11-15".
- TIE/EOT pairing follows one engine-derived rule (`core/sound/tie_pairing.py`): "A tie takes the first end on its OWN
  KEY that comes after it". It is shared by the parser, the save check, the renderer and the MIDI patcher. BUGS_ARCHIVE
  "Piano Roll: … could not be saved — three different TIE/EOT pairings disagreed — FIXED 2026-11-18". Recorded rule:
  "An overlap is READ, never repaired."

**Recorded decisions.**
- "Keep the exporter's round-trip contract: mid2agb(song_to_midi(parse(.s))) == .s". Run
  `PORYSUITE_FULL_SONG_SWEEP=1` after any change to `song_parser.py` or `midi_exporter.py`.
- "`cmd.tick` is a TEXT position."
- "Never round the VOL un-scaling to nearest." From BUGS_ARCHIVE "FIXED - An edited volume saved one step quieter … -
  2026-11-15".

**Compatibility that depends on it.** The sweep's renders and the Piano Roll's fallback export must build to the same
music. The exported layout (format 1; tempo, time signatures and loop markers in the first track) is the layout the
DAW assessment records as expected by PoryDAW (section 17).

---

## 4. MIDI to assembly: running `mid2agb`

**What it does.**
- `safe_song_save.py: render_s_with_mid2agb(project_root, label, mid_bytes, flags)` runs the project's **own**
  `mid2agb` (`song_compiler.find_mid2agb`: `tools/mid2agb/` first, then PATH) with the song's exact `midi.cfg` flags
  (`song_compiler._flags_for`).
- It runs in a fresh temporary folder that is always removed, and returns the `.s` text. It never writes into the
  project.
- A missing tool, a missing `midi.cfg` line or a `mid2agb` failure raises `SongSaveRefused`.
- Every save, Refresh from MIDI, the Make song check, the `midi.cfg` header probe and the voicegroup sort use it.

**MIDI import** (`core/sound/midi_importer.py`):
- `import_midi` runs `run_mid2agb` and `register_song`.
- `register_song` appends the `midi.cfg` line, then `settle_for_cfg_path` (content-based, section 6).
- `apply_import_choices` saves the instrument remap and loop **into the `.mid`** through `save_editor_song`. It writes a
  "No loop" flattened `.s` only when `music_key` shows it plays exactly what the build makes from the `.mid`.

**Why the unusual parts exist.**
- *No fallback writer.* PorySuite's own `.s` writer is what damaged songs: "A save with NO edit changed what the game
  plays in 212 of 383 songs." The records rule: "Never write a song file before mid2agb (in a temp folder) and the
  comparison have passed. Never fall back to PorySuite's own `.s` writer when mid2agb is missing — refuse." BUGS_ARCHIVE
  2026-11-15 tempo-save entry. `song_writer.save_song_file`, `song_assembler.assemble_text` and
  `song_compiler.recompile_song` were removed then.
- *The import's choices go into the `.mid`.* Previously the remap and loop "lived only in the `.s`, then `_backdate_mid`
  pushed the `.mid` an hour back". Any rebuild from the `.mid` lost them. BUGS_ARCHIVE "FIXED (Priority-0 repairs) - The
  Make button chose which song file to build by timestamps / git tracking, the build cleanup deleted songs, and the
  MIDI import kept its choices only in the .s - 2026-11-15". Recorded rule: "The MIDI import never moves a time."
- *The import no longer touches every `.s`.* It used to, to stop `make` emptying placeholder songs. That hid every
  later DAW edit. BUGS_ARCHIVE 2026-11-12 PoryDAW backdate entry.
- *The `.s` import dialog still backdates.* `ui/dialogs/midi_import_dialog.py: _backdate_mid` is "Used only by the `.s`
  import (s_file_import_dialog), whose `.mid` is rendered from that `.s`" (docstring), and BUGS_ARCHIVE 2026-11-15
  Priority-0 entry says it stays for that reason.

---

## 5. Pulls, branch switches and outside changes

**What it does.**
- `porymap_bridge/shared_file_watcher.py: SharedFileWatcher` watches **folders only**.
  - In `sound/songs/midi/` it reports `midi.cfg` and every `*.s` whose file time changed (500 ms debounce).
  - It does **not** report `.mid` changes.
  - A change that `core/own_writes` recorded as the app's own is dropped. No sound code records its writes there, so
    PorySuite's own song writes are reported like any other change.
- `ui/unified_mainwindow.py: _on_midi_cfg_changed` runs `settle_midi_cfg` (timestamps only, section 6).
- `ui/unified_mainwindow.py: _on_sound_s_changed(label)` runs the integrity sweep for that one song. When the sweep
  wrote a `.mid`, it logs that and marks the window modified.
- An open Piano Roll watches its song's **folder** (`_watch_song_files`) and compares the `.s`/`.mid` size and time
  (`_check_outside_change`). On a change it offers to reload, or to Refresh from MIDI when `midi_sync_status` says the
  `.mid` changed. The default is No. Keeping the open version is safe because a stale save is refused (section 12).
- A `.mid` that git or another program changed is picked up by content:
  - by the Sound Editor's Refresh from MIDI status (section 11);
  - by the Make song check (section 7);
  - in protected projects, by the guard's record lines (section 10).

**Why the unusual parts exist.**
- *Folders, never files.* "On Windows, a Qt file watch on a file intermittently blocks replacing that file". 7 of 50
  replaces failed in the Piano Roll measurement, 13 of 200 in the shared watcher measurement. BUGS "NOTE - On Windows, a
  Qt file watch on a file intermittently blocks replacing that file" (2026-11-15). Recorded rule: "Never add a
  QFileSystemWatcher on a song file."
- *`midi.cfg` is settled on change.* A `git checkout` rewrote `midi.cfg` with CRLF, and a terminal `make` then rebuilt
  371 songs. BUGS "NOTE - Any change to sound/songs/midi/midi.cfg regenerates EVERY song .s from its .mid - 2026-11-15"
  (CORRECTED block: "It was NOT PoryDAW. Git rewrote `midi.cfg` during `checkout`").
- *Timestamps cannot settle a pull.* "Timestamps alone cannot be reliable here. git sets times on checkout, and make
  sees nothing else. Moving times is only safe when the decision behind it is made by content, and only when PorySuite
  runs between the change and the build." BUGS 2026-11-15 "A harmless midi.cfg change…" entry.

**Recorded limits (intentional).**
- In an unprotected project, a terminal `make` / `make clean` after a pull follows file times. This is classified
  "INTENTIONAL / inherent" (BUGS 2026-12-04 freeze entry). Song Build Protection (10) is the answer.
- "A terminal-only user's `.s` edit in an unprotected project is still overwritten by a pull (by design: no game file
  is changed without permission)". BUGS_ARCHIVE 2026-11-16 guard entry.
- Open finding without a fix record: `_on_sound_s_changed` only calls `setWindowModified(True)`, which the close prompt
  does not read. BUGS "I TESTED MY OWN TOP RECOMMENDATION AND IT NEEDED REFINING — 2026-10-29".

---

## 6. File times and build dependencies

**What it does.** PorySuite moves file times in these places, each decided by content first:

| Where | What it moves |
|---|---|
| `song_writer.py: lock_song_timestamps` (`.s`-only saves) | A placeholder or missing `.mid`: `.s` set to now, placeholder `.mid` set to now minus one hour and recorded in the ledger. A **real** `.mid`: **neither** time is touched. `midi.cfg` is settled either way. |
| `midi_cfg_freshness.py: settle_midi_cfg` | WHOLE_CFG projects: `midi.cfg` dated 2 s below the oldest `.s`, and only songs that genuinely need a rebuild dated below it. PER_SONG: nothing. UNKNOWN: `midi.cfg` never moved; only PorySuite-written songs' `.s` dated after their dependencies (`_protect_placeholders_only`). |
| `song_integrity.run_sweep` | The `.mid` it just rendered: now minus one hour. |
| `safe_song_save.save_tempo_change`, `save_editor_song` (`.mid` + `.s` writes) | The `.mid` it just wrote: now minus 2 s. The `.s`: now. |
| `midi_refresh.refresh_from_midi` | The `.s` only, made newer than its `.mid` and `midi.cfg`. The `.mid` is never moved. |
| `song_sync.apply_plan` (unprotected projects) | A MIDI_AHEAD `.s` dated 2 s before its `.mid`; a kept `.s` dated now. No `.mid` time is moved. In protected projects, nothing (record lines instead). |
| `ui/dialogs/midi_import_dialog.py: _backdate_mid` (`.s` import only) | `.s` now, `.mid` minus one hour, then settle. |

`settle_midi_cfg` content check, for each song whose `.s` is not newer than `midi.cfg`:
- `mid2agb` writes the header for the song's current flags from a one-note stand-in MIDI (`header_for_flags`). That
  header and the song's label are compared with the `.s` (`song_reflects_cfg`).
- An option whose effect cannot be seen in the `.s` makes the song count as needing a rebuild.
- Placeholder and no-`.mid` songs are checked first, and always count as current.
- Without `mid2agb`, every other stale song counts as needing a rebuild ("nothing is hidden").
- It writes only timestamps.

**Why the unusual parts exist.**
- *A real `.mid`'s time belongs to its author.* PorySuite once stamped every `.s` newer and every `.mid` older, so a
  PoryDAW edit "never reaches the ROM": "377 of 378 paired songs have a `.s` newer than their `.mid`". Recorded
  DO-NOTs: "Never move a real `.mid`'s mtime." and "Never stamp the `.s` for an externally-owned song." BUGS_ARCHIVE
  2026-11-12 entries.
- *Both halves are gated together in `lock_song_timestamps`.* The first repair gated only the `.mid` half, and "the bug
  came straight back". "Fixing half of a two-sided constraint fixes nothing." BUGS_ARCHIVE "FIXED — the external-MIDI
  repair was only half a fix, and the bug came straight back — 2026-11-12".
- *The content check before moving `midi.cfg`.* Blind backdates ("now - 1 h", "below the oldest .s") could hide a real
  flag change made by another program as easily as a harmless one. BUGS 2026-11-15 "A harmless midi.cfg change…".
  Recorded rule: "Never move midi.cfg's clock without the content decision (`settle_midi_cfg`)."
- *Placeholders first.* The first content-aware settle could have sent a PorySuite-written song to the build.
  `mid2agb` would then have emptied it. It was caught by tests. BUGS_ARCHIVE "FIXED (caught by tests before use) - The
  content-aware midi.cfg settle could have sent a PorySuite-written song to the build - 2026-11-15".

**Compatibility that depends on it.** PoryDAW edits reaching the ROM (17). `.s`-only songs surviving a `midi.cfg`
change (2). Terminal builds after PorySuite has run.

---

## 7. Make and Make Modern

**What it does.** Both toolbar actions call `ui/unified_mainwindow.py: _on_make`: Make with `[]`, Make Modern with
`["MODERN=1"]`. The song handling is identical. In order:

1. **CRLF heal** (`core/crlf_guard.heal_project_crlf`).
2. **ROM-lock check.** If an emulator holds the `.gba` open, the build stops with a message.
3. **Spritesheet-rule heal** (not music).
4. **Integrity sweep** over all songs (section 2). The songs it rendered are passed on as `rendered_from_s`.
5. **Song sync check**, `_prepare_song_sync` → `core/sound/song_sync.py: classify_project`. It classifies every song
   with a `.mid`, a `.s` and a `midi.cfg` line by **what the files play**:
   - **IN_SYNC**: the `.s` plays what `mid2agb` makes from the current `.mid` and flags.
   - **MIDI_AHEAD**: the `.s` is the build of an earlier `.mid` or earlier flags (git history, up to 30 commits, or
     PorySuite's own match record). The build must rebuild it.
   - **S_AHEAD**: the `.s` holds music no known `.mid` produces, and the `.mid` and flags are unchanged since the two
     last matched. The `.s` is kept.
   - **S_AUTHORED**: a PorySuite-written song (placeholder `.mid`), or one the sweep just rendered. The `.s` is kept.
   - **CONFLICT**: both sides changed since they last matched.
   - **UNKNOWN**: no record of the two ever matching, or `mid2agb` rejects the `.mid`.

   A song with a protection record line is classified from that line first. The check writes nothing in the game tree;
   its caches are in PorySuite's cache folder.
6. **Decision dialog.** CONFLICT or UNKNOWN songs stop the build with "Songs need your decision before building".
   "Cancel build" is the default and changes nothing. "Keep the .s versions and build" keeps them. If the check itself
   fails, "Cancel build" (default) or "Build without the check".
7. `song_sync.apply_plan`:
   - **Unprotected project:** a MIDI_AHEAD `.s` is dated 2 s before its `.mid`, so `make` rebuilds it. A kept `.s` is
     backed up to PorySuite's cache (`song_backups/<time>/`), then dated now.
   - **Protected project:** no times move. Record lines are written instead.
8. **Ledger seeding** (`midi_ownership.seed_ledger`).
9. `_run_make` (`ui/mainwindow.py`). Before invoking `make`, `_prune_stale_song_s_files` removes a `.s` naming a
   voicegroup that no longer exists **only** when `song_sync.stale_voicegroup_verdict` proves it is an old build of its
   `.mid`, after a verified backup. Any other such `.s` is left alone and reported.
10. **After the build,** `_verify_song_sync` → `verify_after_build` reports any kept `.s` that changed or vanished, and
    any MIDI_AHEAD song that was not rebuilt to the expected text.

**Why the unusual parts exist.**
- *Content, not times or tracking.* The previous guard chose from timestamps and git tracking, and "16 of 55
  real-build checks lost or hid music". Recorded rules:
  - "Never choose a song's build source from timestamps, git tracking, or a missing ledger/record entry. Decide by
    content (`song_sync`)."
  - "A `.s` may be sent to the build only when its music equals the build of some known `.mid` version."

  BUGS_ARCHIVE 2026-11-15 Priority-0 entry.
- *Cancel is the default.* "CONFLICT / UNKNOWN must never be resolved without the user's explicit choice. Cancel is
  the default and changes nothing." Same entry. Also "Cancel stays the default in the conflict dialog." BUGS "DONE - …
  plain-English music protection UI - 2026-11-16".
- *The after-build check.* "A ROM that links is not proof the music survived."
- *The old step 2 is gone.* It touched every `.s` older than its `.mid`, which meant exactly the songs with a pending
  DAW edit. BUGS_ARCHIVE "FIXED — the build's own pre-build step was eating every DAW edit — 2026-11-12". The 2026-11-15
  repair replaced it with the content check.
- *One git call, no console window.* Per-song `git show` calls froze the machine. BUGS "FIXED — PorySuite froze the
  machine with a storm of console windows — 2026-11-12". `song_sync._Git` reads all blobs through one
  `git cat-file --batch`.
- *The cleanup only removes provable old builds.* "Until 2026-11-15 every such `.s` was deleted, which destroyed tracked
  songs' only copy of their edits" (`_prune_stale_song_s_files` docstring).
- *The Make button does not edit `.gitignore`.* The automatic edit (`_ensure_song_s_tracked`, "Step 1b") was removed on
  2026-11-16 as an unasked change to a game file. It is now an opt-in checkbox in the protection setup.

**Owner's classification (2026-12-04):** "'Refresh from MIDI', Make and Make Modern rebuild a song's `.s` from its
`.mid`" is INTENTIONAL (documented architecture). Make Modern has no separate design record beyond this and the freeze.

**Compatibility that depends on it.** PoryDAW edits reach the ROM through Make (DAW assessment §5: "The Make button lets
the build pick the PoryDAW edit up"). `.s`-only work survives Make. Both depend on Make running the same pipeline for
both targets.

---

## 8. Stock FireRed build rule (WHOLE_CFG)

**What it does.** `midi_cfg_freshness.py: audio_rule_mode` reads the project's `Makefile` and `audio_rules.mk` on every
call, never generated files, and returns WHOLE_CFG when:
- the Makefile includes `audio_rules.mk` and sets `MID_SUBDIR` to `sound/songs/midi`;
- the `MID_RULE` target `$(MID_ASM_DIR)/$1.s` depends on `$(MID_SUBDIR)/$1.mid` and on `$(MID_CFG_PATH)`, which is
  `$(MID_SUBDIR)/midi.cfg`.

This is pret FireRed's, pret Emerald's and pokeemerald-expansion's shape. Under WHOLE_CFG, `settle_midi_cfg` runs the
full content check (section 6), and the Make song check works as in section 7.

**Why.** Under this rule any rewrite of `midi.cfg` makes every song stale. This is "upstream pret behaviour, harmless
there because upstream does not track the `.s`". BUGS 2026-11-15 "A harmless midi.cfg change…". Recorded rule: "Never
decide the build rule from generated files."

**Recorded limit.** "Only the per-song rule makes terminal builds safe too. PorySuite never adds it to a project."
BUGS_ARCHIVE 2026-11-15 "assumed one project's layout" entry.

---

## 9. Custom per-song build rule (PER_SONG, `audio_rules.mk`)

**What it does.**
- `audio_rule_mode` returns PER_SONG only when each song depends on its own `$(MID_FLAGS_DIR)/$1.flags` instead of
  `$(MID_CFG_PATH)`, refreshed by a **parse-time** `$(shell … while read …)` loop.
- A recipe-based flags rule is UNKNOWN.
- Under PER_SONG, `settle_midi_cfg` changes nothing.
- `song_sync` reclassifies a kept song as CONFLICT, in unprotected projects only, when `build/midi_flags/<song>.flags`
  differs from its current flags (`_per_song_flags_pending`). The project's build would rebuild that song anyway.
- Any other shape is UNKNOWN. Then `midi.cfg`'s time is never moved, and only PorySuite-written songs are protected.

**Why.**
- A per-song rule was authorized for one project's game build on 2026-11-15. Its first, recipe-based version still
  rebuilt every song under devkitPro's `make`, which "a prerequisite whose recipe ran counts as updated". BUGS_ARCHIVE
  "FIXED (game build, authorized 2026-11-15) - A harmless midi.cfg change rebuilt every song for any `make`, PorySuite or
  not - 2026-11-15". Recorded rules:
  - "Never refresh the per-song flag copies in a recipe";
  - "PorySuite must not move midi.cfg's time when `build_tracks_flags_per_song` is true";
  - "Test music build rules with devkitPro's make, not only MSYS2's."
- UNKNOWN leaves `midi.cfg` alone "because guessing could hide a real change" (module docstring). Recorded rule:
  "UNKNOWN must never move midi.cfg or a real song's time."
- PorySuite never adds this rule to a project. That is a game-side change for the project owner.

---

## 10. Song Build Protection (`core/sound/song_guard.py`, `core/sound/song_guard_files/`, `ui/dialogs/song_guard_dialog.py`)

**What it does.** An opt-in guard inside the project's own build, so terminal `make`, `make clean`, pulls and branch
switches follow the same content rules with PorySuite closed.

**Setup** (Tools → Song Build Protection):
- `plan_install` adds `song_guard.sh` and `song_guard.mk` and changes exactly three build lines:
  - `include song_guard.mk` before `define MID_RULE`;
  - the recipe `$(MID) $$< $$@ $2` → `$(SONG_GUARD) $$< $$@ $2`;
  - `make clean`'s `rm -f $(MID_SUBDIR)/*.s` → `$(SONG_GUARD_CLEAN)`.
- It refuses (`GuardRefused`, nothing written) on unsupported, partly installed or already installed projects.
- The dialog shows the diff and asks, with **Cancel** as the default.
- `apply` checks every file is unchanged since the plan was shown. It backs up each file to PorySuite's cache, verifies
  the copy, and writes all or nothing (`commit_files`). It then checks the result with `detect`.
- `install_with_records` then classifies every song (section 7) and writes record lines. Songs that are CONFLICT or
  UNKNOWN get no line, so the build stops on them until someone chooses.
- An optional, unticked-by-default checkbox can stop git ignoring `*.s` (`plan_track_s`).

**The record line** is the first line of each `.s`:

```
@ song-guard v1 mid=<sha1 of the .mid> s=<fingerprint|-> flags: <canonical flags>
```

The Python `fingerprint` / `canon_flags` / `parse_stamp` / `with_stamp` match the shell script byte for byte. `s=-`
marks the `.s` as the song's source. `mid=000…` means "built from an earlier `.mid`".

**PorySuite integration:**
- `song_sync` reads the record line first (`record_verdict`).
- In protected projects, `apply_plan` writes record lines and moves **no** file time.
- The integrity sweep calls `mark_source` after rendering a `.mid` from a `.s`.
- The voicegroup sort stamps the songs it rebuilds.
- Line endings are LF only when `git check-attr eol` says so (`git_eol`). `.gitattributes` is never edited.
- `assess_risk` feeds the Sound Editor's read-only status line (`ui/song_protection_status.py`).

**Uninstall** puts the three lines back and removes the two files. The record lines stay in the `.s` files; the
dialog says so.

**Why.**
- "make judges by file time, and git sets times in checkout order; nothing records which `.mid` a `.s` was built from;
  `make clean` deletes by file pattern; a placeholder `.mid` is treated as a real source." "PorySuite alone can prevent
  none of them." BUGS_ARCHIVE "FIXED (opt-in) - Terminal `make`, `make clean`, pulls and branch switches overwrote,
  deleted or ignored song music - 2026-11-16".
- Recorded rules from that entry:
  - "Never install, update or remove the guard without the owner's confirmation in the setup window. Never patch a
    project's Makefile, `audio_rules.mk`, `.gitattributes` or `.gitignore` from the Make button or any automatic path."
  - "The guard never writes a `.s` before the new one is complete, never judges by file time, and every STOP leaves
    both files untouched."
- LF handling: `mid2agb` on Windows writes CRLF, and git listed 365 songs as line-ending-only changes. BUGS_ARCHIVE
  "FIXED (protected projects) - Rebuilt song .s files showed up in git as line-ending-only changes (the 365) -
  2026-11-16".
- Status line rules: "never writes to the project", "never claims PorySuite intercepts terminal commands", "shows no
  warning when every song is rebuildable from its `.mid`". BUGS 2026-11-16 status-line entry.
- Tests must not derive build rules from a live project. 78 tests failed once the owner installed protection in their
  own project. BUGS_ARCHIVE "FIXED - 78 music tests failed … - 2026-11-17".

**Recorded scope.** Verified for pret FireRed. "not tested on Emerald (out of scope by the owner's choice)"
(CLAUDECONTEXT).

---

## 11. Refresh from MIDI (`core/sound/midi_refresh.py`)

**What it does.**
- `midi_sync_status(root, label)` is read-only. It builds the `.mid` with `mid2agb` and compares the result with the
  `.s`. It returns one of:
  - `no_midi` (missing or placeholder);
  - `no_cfg`;
  - `no_s`;
  - `in_sync`;
  - `midi_changed`: they differ, and the ledger does not record this `.mid` as PorySuite's own (no record counts as
    "not ours");
  - `conflict`: they differ, but the `.mid` is PorySuite's own, so the `.s` changed since.
- `refresh_from_midi(root, label, allow_conflict=False)` does for one song "exactly what the build would":
  - it copies the old `.s` to PorySuite's cache (`replaced_s/<song>-<time>.s`) and verifies the copy;
  - it writes `mid2agb`'s output through `commit_files`;
  - it dates the `.s` newer than its `.mid` and `midi.cfg`.

  The `.mid` and `midi.cfg` are never written, and the `.mid`'s time is never moved. A `conflict` needs
  `allow_conflict=True`.
- Sound Editor (`ui/sound_editor_tab.py`):
  - `_update_midi_sync` shows the button only when the song can be refreshed, and re-checks when the app is
    reactivated.
  - `_on_refresh_from_midi` refuses while an open Piano Roll holds unsaved edits to that song. It asks first, with No
    as the default.
- The Piano Roll's outside-change prompt can also run it (section 5).

**Why.** PoryDAW "writes only the `.mid`", so the `.s`, which is what PorySuite reads and edits against, stays stale
until a build. Refresh brings one song up to date without a full build. BUGS_ARCHIVE "FIXED - A song's .mid changed by
another program could only reach PorySuite through a full game build - 2026-11-15". Recorded rules from that entry:
- "Refresh never writes the .mid or midi.cfg, and never moves the .mid's timestamp."
- "Never refresh a `conflict` without the user's explicit yes, and always back the .s up first."
- "Decide external edits by the ledger digest, not by timestamps."

**Owner's classification (2026-12-04):** rebuilding the `.s` from the `.mid` here is INTENTIONAL. BUGS round 3 also
records as by design: "those actions do not check first" for lines only the `.s` holds. The old `.s` is backed up.

---

## 12. Piano Roll in-place editing (`ui/piano_roll_window.py: save_to_disk` → `safe_song_save.py: save_editor_song`, `midi_patch.py`)

**What it does.**
1. **Re-read and replay.** The `.s` is re-read from disk. Only the editor's edits are replayed onto it: value edits by
   `TrackCommand.origin`, plus a `SongEdit` for canvas notes, drawn controls, the loop and time signatures. `origin` is
   (track index, ordinal among value commands), never a line number. A song read by an older running PorySuite (no
   `origin`) is refused: "Restart PorySuite".
2. **Track list.** Tracks are matched by label. A new track with no notes is left out, because `mid2agb` writes no
   track for an empty channel.
3. **The `.mid` for a MIDI-sourced song** (a real `.mid` holds the music):
   - The `.s` must still be what the `.mid` builds to. Otherwise the save is refused, because another editor changed
     the `.mid`, and the user is told to use Refresh from MIDI or build. **(2026-12-04 audit)** Exception: a `.mid`
     that is only a render of the `.s` (`mid_is_render_of`) is re-rendered.
   - The existing `.mid` is edited **in place** (`midi_patch.patch_midi`): only the edited events change, and track
     names, time signatures, unknown controllers and exact velocities stay.
   - If that cannot be done exactly (`MidiPatchUnavailable`), a full export replaces the `.mid` only when the ledger
     shows PorySuite wrote it last. Otherwise the save is refused.
4. **The `.s`.** `mid2agb` builds the candidate in a temp folder.
   - **A song whose real `.mid` holds its music:** the `.s` written is exactly that build, as before the audit. Its
     comments are not carried over (every build replaces that `.s` anyway) and are never a reason to refuse.
     **Owner's correction, 2026-12-04 (C61):** the audit had also spliced these songs and refused the save when the
     edited track held a comment, with a message saying the song had no `.mid` holding its music.
   - **(2026-12-04 audit)** For `.s`-only songs and rendered `.mid` songs: value edits are patched into their own tokens
     (`patch_values_in_place`), touched tracks are spliced from the build (`splice_s_source`), and untouched lines
     stay byte-identical.
   - For those songs, if the save would drop lines only the `.s` holds, `SongSaveWouldLoseLines` is raised. The window
     asks, with "Don't save" as the default. "Rebuild from my edits" backs the old `.s` up to PorySuite's state folder
     first.
5. **Checks.** The build must play exactly what the editor holds, and nothing unedited may change (audible
   signatures). Otherwise the save is refused and nothing is written.
6. **No-op.** If nothing changed, nothing is written, not even the `.mid`.
7. **Write.** `commit_files` writes all or nothing, with a temp file beside each target, a retried replace, and
   rollback.
   - For `.mid` + `.s`: the `.mid` is dated now minus 2 s, the `.s` now, and the ledger is recorded.
   - `midi.cfg` is written and settled only if it changed. `patterns` (`-N`) is passed only when the user changed it.
   - **(2026-12-04 audit)** For a `.s`-only song whose track list is unchanged, the save itself writes only the `.s`
     (and `midi.cfg`), and `lock_song_timestamps` runs.
   - **Owner's correction, 2026-12-04 (C60):** then, still inside the save, the existing one-song integrity sweep runs
     (`_sync_s_only_mid` → `run_sweep(project, [label])`). It renders the `.mid` every `.s`-only song gets (C5, C78),
     dated an hour before the `.s`, and the save records that `.mid` in the ledger as PorySuite's own.
8. **After the save,** the window re-reads the song from disk and re-records its folder watch. Because the sweep has
   already run, what it records includes the rendered `.mid`: the folder watcher's own sweep that follows finds
   nothing to do, the window does not report its own save as an outside change, and Refresh from MIDI is not offered.

**Why the unusual parts exist.**
- *Re-read and replay instead of writing the in-memory song.* PorySuite's own rebuild changed what plays in 212 of 383
  songs on a save with no edit. BUGS_ARCHIVE 2026-11-15 tempo-save entry.
- *Edit the `.mid` in place.* "a re-export changes track names in 340 of 383 songs, drops time-signature events in 99
  and unknown controllers in 63+" (`midi_patch.py` docstring). BUGS_ARCHIVE "FIXED - A Piano Roll edit replaced the
  song's .mid with a fresh export, losing what only the .mid held - 2026-11-15". Recorded rule: "Never write
  `song_to_midi` output over a `.mid` that PorySuite did not write last."
- *Refuse a stale `.s`.* "an un-built PoryDAW edit is never overwritten" (same entry). Recorded rule: "Keep the stale-`.s`
  refusal".
- *`origin` is not a line number.* A build, or the protection record line, shifted every line, and saves were refused
  as "changed on disk". BUGS_ARCHIVE "Piano Roll: a save is refused as "changed on disk" after anything rewrites the .s
  — FIXED 2026-11-18". Recorded rule: "Never put anything layout-derived back into `origin`".
- *A no-op writes nothing.* "not even the `.mid`, which may be a DAW's file".
- *Retried replace.* "A save could fail on Windows when another program held a song file for a moment". BUGS_ARCHIVE
  2026-11-15.
- *`-N` only when changed.* "`patterns` is passed to the save only when it changed, so an unrelated save never touches
  the cfg line." BUGS_ARCHIVE "FIXED - Song Structure list: the pattern lines … - 2026-11-16".
- *The `.s`-only path.* BUGS "PorySuite: round 2 of the preserve-unknown audit … — FIXED 2026-12-04", symptom 7: a save
  "rebuilt the whole `.s` with mid2agb: custom header comments, custom `.equ` lines and track comments were lost, and
  the placeholder `.mid` was replaced by a rendered one". That entry records that the user approved the change.
- *The sweep after the `.s`-only save.* With the sweep put back (section 2), the folder watcher rendered the `.mid` a
  moment after every such save, after the Piano Roll had noted the files and without a ledger record. The window then
  reported "changed outside PorySuite", the main window was marked modified, and a song with its own `.equ` lines could
  be offered Refresh from MIDI, which would have dropped them. Running the same sweep inside the save keeps every file,
  record and snapshot consistent. BUGS "PorySuite: owner-authorized music correction pass — three audit regressions
  and protection gaps — FIXED 2026-12-04".

**Other recorded rules** (BUGS_ARCHIVE 2026-11-15 to 2026-11-17 Piano Roll entries):
- track operations never reload the canvas;
- every edit path checkpoints undo first;
- tick-0 edits go to the track's opening command;
- a sidebar change to an opening command also updates the canvas's tick-0 event;
- raw MIDI events are inspect-only.

---

## 13. Sound Editor save behaviour (`ui/sound_editor_tab.py`, `safe_song_save.py`)

**What it does.** Inline header edits are debounced (`_schedule_inline_save` → `_flush_inline_save` →
`_save_song_inline`). Tempo and header edits are saved separately. Afterwards the song is re-read from disk. A refusal
shows "Song not saved" and leaves the disk as it was.

- **Tempo, MIDI-sourced** (`save_song_tempo` → `save_tempo_change`):
  - Only the 3-byte payloads of the tempo events in the existing `.mid` change, all scaled by the same factor.
  - Refused if the `.s` is not what the old `.mid` builds to, or if the new build differs outside TEMPO lines.
  - `midi.cfg` is not touched. A no-op writes nothing.
  - `.mid` + `.s` are written together. The `.mid` is dated now minus 2 s, the `.s` now, and the ledger is recorded.
- **Tempo, `.s`-only:** only the numbers on `TEMPO , N*x_tbs/2` lines change (`retempo_s_text`, `_commit_s_only`), then
  `lock_song_timestamps`.
- **Header (volume / priority / reverb / voicegroup), MIDI-sourced** (`save_song_header`):
  - Only that song's `midi.cfg` line changes, and the `.s` is rebuilt by `mid2agb` from the **unchanged** `.mid`.
  - Refused if the `.s` is stale, or if the new build differs outside the header `.equ` lines.
  - `.s` and `midi.cfg` are written together, then `midi.cfg` is settled.
- **Header, `.s`-only:** only the `.equ _pri/_rev/_mvl/_grp` lines change (`set_s_header`), plus the `midi.cfg` line if
  the song has one.
- **(2026-12-04 audit)** When the old `.s` holds lines `mid2agb` never writes, the tempo and header saves carry only
  the changed lines into it (`keep_own_lines`).
- The voicegroup index is passed on every header save, so a stale `-G` cannot revert a bank change
  (`_save_song_inline` docstring).

**Why.**
- The old tempo save "rewrote the real `.mid` … and rebuilt the `.s`", and "355 of 380 editable songs are altered" even
  by a no-op. BUGS_ARCHIVE 2026-11-15 tempo-save entry. Scaling every tempo is "owner's choice: a slow-down stays a
  slow-down".
- "There is no fallback to PorySuite's own .s writer — that writer was the thing destroying songs" (`_save_song_inline`
  docstring).

**Owner's classifications (2026-12-04):**
- "Sound Editor header save writes the values shown": INTENTIONAL.
- "The BPM box stores half the BPM, so an odd BPM saves one lower": ENGINE LIMITATION, "Left alone by decision."
- "A song with an unreadable header value AND a real `.mid` is refused at save": INTENTIONAL.

---

## 14. Voicegroups (`voicegroup_parser.py`, `voicegroup_writer.py`, `voicegroup_sort.py`)

**What it does.**
- **Writing** (`write_voicegroups_in_place`, `append_voicegroup_to_inc`):
  - `voice_groups.inc` is first copied to PorySuite's cache (`voicegroup_backups/<time>/`) and the copy is verified. If
    that fails, nothing is written.
  - **(2026-12-04 audit)** Only the named voicegroups are patched, and in them only changed slot arguments. Comments,
    unknown macros, `.include` lines and line endings stay. The Voicegroups tab passes only its dirty voicegroups.
- **Sorting** (`prepare`, `apply_sort`):
  - A sort renumbers slots, so every song on the voicegroup is renumbered through its `.mid`: program changes are
    remapped and `mid2agb` builds the result.
  - Everything is planned before anything is written.
  - Refusals:
    - a keysplit reaches into the voicegroup;
    - `mid2agb` is missing;
    - a song has no `.mid`;
    - **(2026-12-04 audit)** a song's `.mid` is a placeholder, its own lines cannot be kept, or an instrument would
      move past slot 127;
    - a song whose `.s` is out of step with its `.mid` and is **not** simply behind it: `song_sync.classify_song`
      (the same content check Make uses, section 7) says S_AHEAD, CONFLICT or UNKNOWN. The message names the song and
      the check's reason.
  - Each `.mid` and `.s` is backed up first.
    - A song whose `.s` is in step with its `.mid`: **(2026-12-04 audit)** only the changed lines are carried into the
      `.s` (`carry_changes`).
    - A song whose `.mid` was edited in another MIDI editor after its `.s` was built (song_sync: MIDI_AHEAD): its `.s`
      is rebuilt from the remapped `.mid` by `mid2agb`, exactly as the build would, as before the audit. **Owner's
      correction, 2026-12-04 (C70):** the audit had refused these songs and blamed the `.s`.
  - In protected projects the record line is written.

**Why.**
- "Something overwrote 17 slots of voicegroup013 … — OPEN 2026-11-18" (BUGS). The root cause is "NOT YET KNOWN". The
  backup rule came from it: "every path that rewrites `voice_groups.inc` backs it up first, the copy never lands inside
  the game tree (it would be assembled), and a failed backup stops the write."
- The sort goes through the `.mid` because "Rewriting only the `.s` would last until the next build"
  (`voicegroup_sort.py` docstring; CHANGELOG 2026-11-18).
- Owner's decision 2026-12-04: a voicegroup with slots past 127 cannot be sorted (no MIDI program reaches them);
  the sort refuses and such a voicegroup stays as it is (ENGINE LIMITATION).
- *MIDI_AHEAD songs are rebuilt, not refused.* A PoryDAW edit writes only the `.mid`, which is the song's source
  (section 1). Its `.s` holds nothing an earlier `.mid` did not, so rebuilding it from the remapped `.mid` loses
  nothing the next build would keep. Which side is newer is decided by `song_sync`'s content check, never by file
  times. BUGS "PorySuite: owner-authorized music correction pass — three audit regressions and protection gaps —
  FIXED 2026-12-04".
- *Where the sort and the save are wired.* The Voicegroups tab's Sort button (`VoicegroupsTab._on_sort_slots`) plans
  first and asks with No as the default; its save (`VoicegroupsTab.save_to_disk`) passes only the voicegroups marked
  changed. Every Instruments-tab edit marks each voicegroup holding that instrument as changed, so Save All's
  voicegroup save (`UnifiedMainWindow._on_save_all`, Sound Editor part) writes it.

---

## 15. `midi.cfg` handling

**What it does.**
- `song_table_manager.py: write_midi_cfg` rewrites only lines for songs in the model whose flags changed. Every other
  line is kept exactly, **(2026-12-04 audit)** including its line ending. It then calls `settle_for_cfg_path`.
- `midi_cfg_with_flags` is pure: it returns the new text and the old and new flags.
- `update_midi_cfg_flags` changes one song's line and settles.
- Editor and header saves change only their own song's line (sections 12, 13). The tempo save never touches it.
- **(2026-12-04 audit)** A header value the `.s` names by an undefined symbol keeps its `midi.cfg` flag exactly as
  written, unless the user edited it.
- Outside changes are settled by the watcher (section 5).

**Why.** Every song's build depends on this one file (sections 6, 8). Recorded rules:
- "Never move midi.cfg's clock without the content decision";
- "Never bump a song's .s to hide a midi.cfg change";
- "A `midi.cfg` flag is never rewritten from a displayed default" (round 3).

---

## 16. External MIDI editing: the ownership ledger and placeholders (`core/sound/midi_ownership.py`)

**What it does.**
- PorySuite records the git blob id of every `.mid` it writes or locks (`record_own_write`) in
  `<PorySuite cache>/midi_ledger.json`, never in the game tree.
- `is_external_edit(root, label, *, when_unknown)` is True when the `.mid` differs from that record.
  - A placeholder or missing `.mid` is never external.
  - With no record, it returns `when_unknown`, which every caller must pass. Today all pass True.
- `seed_ledger` records the songs with no entry, preferring the committed blob id from one `git ls-tree` call without a
  console window. It never overwrites an entry. The Make button calls it.
- Users:
  - the sweep's stale-tempo refresh (2);
  - `midi_sync_status` (11);
  - the Piano Roll's full-export allowance (12).
- `find_stuck_songs` and `release_external_edits` exist but are not called by application code.

**Why.**
- A timestamp cannot tell "PorySuite locked this" from "a DAW edited this" (module comment). Hence the digest.
- The git blob id is used so one subprocess can compare everything. BUGS "FIXED — PorySuite froze the machine with a
  storm of console windows — 2026-11-12".
- Recorded rules:
  - "Never seed the ledger from disk when git knows the file";
  - "Keep `when_unknown` keyword-only with no default";
  - "The ledger stays out of the game tree";
  - "Do not release wholesale" (BUGS_ARCHIVE 2026-11-12).
- **Never use this to decide which of a song's files a BUILD should use** (`is_external_edit` docstring). The record is
  per computer. The Make button decides by content.

**The 2026-11-12 external-DAW fixes, in order** (BUGS_ARCHIVE):
1. "an edit made in PoryDAW never reaches the ROM: PorySuite backdated the `.mid` so make skipped mid2agb": introduced
   the ledger, `is_placeholder_mid` and `lock_song_timestamps`.
2. "the external-MIDI repair was only half a fix, and the bug came straight back": both time halves are now gated.
3. "the build's own pre-build step was eating every DAW edit": removed the blanket `.s` touch.
4. "PorySuite froze the machine with a storm of console windows" (BUGS): one git call.
5. "a song stayed 'Build required' long after it was built": "Never cache 'missing' as final".
6. "a song added by PoryDAW is dropped silently, and its table row will not assemble" (BUGS): song-table names are
   resolved, see 17.

A rejected design is recorded too. A content-based "who wrote it" check (render the `.s`, compare it with the `.mid`)
"called 4 of 5 songs externally authored" because of exporter timing errors. It was "measured and discarded before it
reached code that writes" (BUGS_ARCHIVE "…pre-build step was eating every DAW edit…").

---

## 17. Interoperability with PoryDAW (PorySuite's side only)

PoryDAW is a separate GPLv3 program. Nothing of its code, structure or wording is used here (DAW assessment, clean-room
record). This section lists only what PorySuite does so that the two can work on the same project.

What PorySuite provides, and why each item matters:
- **A real `.mid` for every song that plays notes.** The integrity sweep (2) renders one for each `.s`-only song on
  project load, on Make, and on an outside `.s` change. The 2026-12-04 concluding entry says that without it, "PoryDAW
  cannot open its music until a `.mid` exists".
- **A `.mid` edited elsewhere reaches the ROM.** PorySuite never moves a real `.mid`'s time and never stamps the `.s` of
  such a song (6). The Make button rebuilds a newer `.mid` (7). Refresh from MIDI updates one song (11).
- **PorySuite never overwrites another editor's `.mid` with a re-export** (12, 16). A stale `.s` is refused rather than
  saved over an un-built `.mid` edit.
- **The `.mid` layout.** Format 1, with chunk 0 holding tempo, time signatures and the "[" / "]" loop markers, one
  channel per chunk, and the original resolution kept (DAW assessment §5).
- **Song-table rows written with names** (for example `song mus_x, MUSIC_PLAYER_BGM, 0`) are resolved against the row
  order of the project's own `sound/music_player_table.inc`. An unresolvable row is kept (value 0) and reported, never
  dropped. `music_player_constants.inspect` / `apply` can add missing definitions, but only when asked. BUGS "FIXED — a
  song added by PoryDAW is dropped silently, and its table row will not assemble — 2026-11-12". Recorded rules: "Never
  drop a song table row." and "Never run `apply()` unasked."
- **PorySuite never touches PoryDAW's own project folder** (DAW assessment §5).

Recorded user guidance: "Do not have both editors open on the same song at once" (DAW assessment §5). Owner's scope
ruling (2026-11-12): PoryDAW "is the main music editor for these same projects".

---

## Contracts (testable statements of the established behaviour)

These describe the behaviour as of 2026-12-04. "(2026-12-04 audit)" marks contracts whose current form comes from
that audit. Changing any of them needs the owner's explicit authorization. Source warnings and tests cite them as C1, C2 and so
on; `tests/test_music_architecture_contract.py` checks them.

### Song identity and source priority (1)
1. A `.mid` is a placeholder when it is 30 bytes or smaller, or has no `note_on` with velocity > 0. An unparsable
   `.mid` is real. A missing `.mid` answers "placeholder" in `is_placeholder_mid`.
2. A song is MIDI-sourced exactly when its `.mid` exists and is not a placeholder.
3. A song is PorySuite-written exactly when its `.mid` exists, is a placeholder, and its `.s` contains an `Nxx` or `TIE`
   command.
4. (2026-12-04 audit) A `.mid` equal in notes and tempos to a fresh render of the `.s`, and holding nothing more, is treated by the
   Piano Roll save as a render, not a source.

### Integrity sweep (2)
5. Every `.s` with a NOTE or TIE whose `.mid` is missing, 30 bytes or smaller, or silent gets a `.mid` rendered from
   it, listed in `regenerated`.
6. The sweep never rewrites a `.s`'s music. Its only possible `.s` write is the protection record line, and only in
   protected projects.
7. The sweep never replaces a `.mid` holding audible notes unless its notes equal the render, its tempos differ, and the
   ledger says PorySuite wrote it. Unreadable files and comparison errors leave the `.mid` alone.
8. Missing, trackless or note-less `.s` files are skipped, and their `.mid` is untouched.
9. A render identical to the `.mid` on disk is not written.
10. A `.mid` the sweep wrote is dated now minus one hour, and `midi.cfg` is then settled by content.
11. In protected projects every sweep-written `.mid` is followed by `mark_source` (`s=-`). In unprotected projects
    `mark_source` writes nothing.
12. The sweep runs on Sound Editor project load, at Make/Make Modern step 1, and for one song on an outside `.s` change.

### Export (3)
13. For every vanilla song, `mid2agb(song_to_midi(parse(.s)))` reproduces the `.s`.
14. `write_midi_file` never raises. On failure it returns False and leaves the `.mid` untouched.
15. One TIE/EOT pairing rule is used everywhere. An overlap is read, never repaired.

### MIDI to `.s` (4)
16. All conversions use the project's own `mid2agb` with the song's exact `midi.cfg` flags, in a temp folder, never
    writing into the project. Any failure raises `SongSaveRefused`. There is no fallback writer.
17. The MIDI import appends its `midi.cfg` line and settles by content. It touches no `.s` and moves no other time.
18. The import's remap and loop are saved into the `.mid`. A "No loop" flatten is written only when it plays exactly
    what the build makes from the `.mid`. A refused choice leaves the converter's output as it was.

### Outside changes (5)
19. The shared watcher watches folders only. In `sound/songs/midi` it reports `*.s` and `midi.cfg` changes, not `.mid`.
20. An outside `midi.cfg` change runs `settle_midi_cfg` (times only).
21. An outside `.s` change runs the sweep for that song only.
22. An open Piano Roll watches its song's folder, never the files.

### File times (6)
23. `lock_song_timestamps` with a real `.mid` touches neither time. With a placeholder or missing `.mid` it sets the
    `.s` to now, sets a placeholder `.mid` to now minus one hour and records it in the ledger. It settles `midi.cfg`
    either way.
24. PorySuite moves a real `.mid`'s time only right after writing that `.mid` itself.
25. `settle_midi_cfg` writes only file times.

### Make and Make Modern (7)
26. Make and Make Modern run the same pipeline: CRLF heal, ROM lock check, spritesheet heal, sweep, song check, ledger
    seed, prune of stale `.s`, make, then the after-build check.
27. Classification is by content (current `.mid`, up to 30 git commits, PorySuite's match record). It never uses file
    times, git tracking or a missing record, and writes nothing in the game tree.
28. CONFLICT/UNKNOWN stop the build. "Cancel build" is the default and changes nothing. Building needs an explicit "Keep
    the .s versions and build".
29. If the check fails: "Cancel build" (default) or "Build without the check". Nothing changes before the choice.
30. Unprotected: a MIDI_AHEAD `.s` is dated 2 s before its `.mid` (only if not already older). A kept `.s` is backed up
    to PorySuite's cache, then dated now. No `.mid` time moves.
31. Protected: no file time moves. Record lines: IN_SYNC → current `.mid`; MIDI_AHEAD → `mid=000…`; kept → `s=-`; unkept
    CONFLICT/UNKNOWN → none.
32. After the build, a changed or deleted kept `.s`, and a MIDI_AHEAD song not rebuilt as expected, are reported.
33. A `.s` naming a missing voicegroup is removed before make only when provably an old build of its `.mid`, and only
    after a verified backup. Any other is left and reported.
34. The Make button never edits `Makefile`, `audio_rules.mk`, `.gitattributes` or `.gitignore`.

### Stock rule (8)
35. `audio_rule_mode` reads the project's `Makefile` / `audio_rules.mk` each call, never generated files, and returns
    WHOLE_CFG for the vanilla pret layout.
36. Under WHOLE_CFG, `settle_midi_cfg` considers only songs not newer than `midi.cfg`.
    - Placeholder or no-`.mid` songs count as current. Others are current when `mid2agb`'s header for their flags, and
      their label, match the `.s`.
    - Without `mid2agb`, every non-placeholder song needs a rebuild.
    - `midi.cfg` is dated 2 s below the oldest `.s`, and rebuild songs below it, unless the `.s` is already older than
      its `.mid`.
37. An unrecognised rule is UNKNOWN. `midi.cfg`'s time is never moved, and only PorySuite-written songs are dated after
    their dependencies.

### Per-song rule (9)
38. PER_SONG requires per-song flags files refreshed by a parse-time `$(shell)` loop. A recipe-based rule is UNKNOWN.
39. Under PER_SONG, `settle_midi_cfg` changes nothing.
40. Under PER_SONG in an unprotected project, a kept song whose built flags text differs from its current flags becomes
    CONFLICT.

### Song Build Protection (10)
41. Installed only from Tools → Song Build Protection, after a diff and a confirmation defaulting to Cancel. Never
    automatically.
42. `plan_install` refuses unsupported, partial or installed projects. Otherwise it adds two files and changes exactly
    three build lines.
43. `apply` refuses if a file changed since the plan was shown. It backs up and verifies, writes all or nothing, then
    re-detects.
44. Uninstall restores the three lines and removes the two files. Record lines stay.
45. The record line is the first line, in the stated format. Python and the shell script agree byte for byte.
46. `song_sync` classifies from a record line first when one exists.
47. Record lines use LF only when `git check-attr eol` says so. `.gitattributes` is never edited.
48. `assess_risk` only reads.

### Refresh from MIDI (11)
49. `midi_sync_status` is read-only, with states `no_midi`, `no_cfg`, `no_s`, `in_sync`, `midi_changed` and `conflict`.
50. `refresh_from_midi` never writes the `.mid` or `midi.cfg` and never moves the `.mid`'s time. It backs up and
    verifies the old `.s` first, writes through `commit_files`, and dates the `.s` newer than both.
51. A `conflict` is refreshed only with `allow_conflict=True`, which the Sound Editor passes only after the user's Yes.
52. The button appears only when refreshable and is re-checked on app reactivation. It is refused while the Piano Roll
    holds unsaved edits to the song. The confirmation defaults to No.

### Piano Roll (12)
53. The save re-reads the `.s` and replays only the edits, by `origin` (track index plus ordinal, never a line number).
    A song read by an older PorySuite is refused.
54. The candidate is built by `mid2agb` in a temp folder. The save is refused if the build does not play what the
    editor holds, or changes anything unedited.
55. For a MIDI-sourced song the existing `.mid` is edited in place. A full export replaces it only if PorySuite wrote it
    last (ledger). Otherwise the save is refused.
56. A MIDI-sourced song whose `.s` is not what its `.mid` builds to is refused, with advice to Refresh from MIDI or
    build. (2026-12-04 audit) A `.mid` that is only a render of the `.s` is re-rendered instead.
57. A save that changes nothing writes nothing, not even the `.mid`.
58. Writes are all or nothing. After a `.mid` + `.s` write: `.mid` now minus 2 s, `.s` now, ledger recorded. `midi.cfg`
    is settled only if changed.
59. `patterns` (`-N`) is passed only when the user changed it.
60. (2026-12-04 audit; owner's correction 2026-12-04) `.s`-only and rendered-`.mid` songs are edited in the `.s`, and
    untouched lines stay byte-identical. With the same tracks and a placeholder or missing `.mid`, the save writes only
    the `.s` (and `midi.cfg` if changed), then runs the one-song integrity sweep before the window records the files:
    the rendered `.mid` is recorded as PorySuite's own and dated before the `.s`, and PorySuite does not report its own
    save as an outside change or offer Refresh from MIDI for it.
61. (2026-12-04 audit; owner's correction 2026-12-04) For a `.s`-only or rendered-`.mid` song, a save that would drop
    `.s`-only lines raises `SongSaveWouldLoseLines` and writes nothing. The prompt defaults to "Don't save". Rebuilding
    backs up the old `.s` first. A song whose real `.mid` holds its music is never refused for this: its `.s` is
    written as `mid2agb` builds it from the edited `.mid`, as before the audit.

### Sound Editor (13)
62. Tempo, MIDI-sourced: only the tempo payloads in the `.mid` change, all scaled together. Refused if the `.s` is stale
    or the build differs outside TEMPO lines. `midi.cfg` untouched; a no-op writes nothing. Then `.mid` now minus 2 s,
    `.s` now, ledger recorded.
63. Tempo, `.s`-only: only TEMPO numbers change, then `lock_song_timestamps`.
64. Header, MIDI-sourced: only that song's `midi.cfg` line changes, and the `.s` is rebuilt from the unchanged `.mid`.
    Refused if stale or if the build differs outside header `.equ` lines. Written together, then settled.
65. Header, `.s`-only: only the `.equ _pri/_rev/_mvl/_grp` lines change, plus the `midi.cfg` line if any.
66. (2026-12-04 audit) With `.s`-only lines present, tempo and header saves carry only the changed lines into the old `.s`.
67. After every inline save the song is re-read from disk. A refusal is shown, and the disk is unchanged.

### Voicegroups (14)
68. Every `voice_groups.inc` write is preceded by a verified backup in PorySuite's cache. A failed backup means no write.
69. (2026-12-04 audit) Only edited voicegroups and changed slot arguments are patched, and everything else is kept.
70. The sort plans everything first. It refuses on a keysplit into the voicegroup, missing `mid2agb`, or a missing
    `.mid`. (2026-12-04 audit) It also refuses on a placeholder, unkeepable own lines, or slot > 127. (Owner's correction
    2026-12-04) An out-of-step `.s` is decided by `song_sync`'s content check: MIDI_AHEAD (the `.mid` was edited
    elsewhere) is rebuilt from the remapped `.mid`; anything else refuses. It backs up each `.mid` and `.s`, remaps the
    `.mid`, carries only the changed lines into an in-step `.s`, and stamps the record line in protected projects.

### midi.cfg (15)
71. `write_midi_cfg` rewrites only changed managed lines, keeps every other line as written, then settles.
72. `midi_cfg_with_flags` writes nothing.
73. (2026-12-04 audit) An unreadable header value keeps its `midi.cfg` flag exactly as written (or absent) unless edited.

### Ledger (16)
74. The ledger is in PorySuite's cache, never the game tree. Entries are git blob ids.
75. `is_external_edit` requires keyword-only `when_unknown` with no default. A placeholder or missing `.mid` is never
    external. No entry returns `when_unknown`.
76. `seed_ledger` fills only missing entries, prefers committed blob ids from one windowless `git ls-tree`, and never
    overwrites.
77. A `.mid` PorySuite did not write last is never replaced by a full export.

### PoryDAW interoperability (17)
78. Every song whose `.s` plays notes ends up with a real `.mid` once the sweep runs (load, Make, outside `.s` change).
79. Song-table player names resolve against the project's `music_player_table.inc` row order. Unresolvable rows are
    kept (value 0) and reported, never dropped.
80. A Piano Roll save of a real `.mid` keeps what the `.s` does not hold: track names, time signatures, unknown
    controllers and exact velocities.

---

## Findings from the 2026-12-04 protection review

The 2026-12-04 protection review read the audit's other music changes against this architecture and reported three
regressions. **The owner authorized correcting all three the same day; they are FIXED** (C60, C61, C70 and sections 12
and 14 now describe the corrected behaviour). The original reports are kept below as the record of what was found.

1. **A Piano Roll save of an assembly-only song no longer writes a `.mid` itself** (`safe_song_save.py:
   save_editor_song`, the `s_only_save` path). The owner approved this in round 2 of the audit, at the same time as the
   sweep change that has since been put back. Now the sweep renders the `.mid` after such a save (through the folder
   watcher), but without a ledger record, and an edit that changes the track list still writes one directly. An open
   Piano Roll can then say the `.mid` "was changed by another program". Its default answer, No, is safe.
2. **The "would lose lines" refusal also fires for songs that have a real `.mid`** when their `.s` holds extra
   comments, and its message says the song "has no .mid holding its music", which is not true for them.
3. **The voicegroup sort refuses a song whose `.mid` is newer than its `.s`** (the normal state after an edit in
   another MIDI editor). Before the audit the sort rebuilt such a song from its newer `.mid`. The refusal message says
   the `.s` "was edited after the build". The sort also runs `mid2agb` about four times per song instead of once.

Resolved with them: the Voicegroups save writes only voicegroups marked as changed; every Instruments-tab edit marks
its voicegroups, so no edit is lost, and the outdated comment in `ui/unified_mainwindow.py` now says so.

**Still open, documented and NOT investigated further (the owner did not authorize it):**
- Values the song reader cannot work out are kept as `UNRESOLVED` commands. Not every reader of those commands has been
  checked; the MIDI exporter skips them, so a sweep-rendered `.mid` leaves them out rather than writing a made-up 0.
- Song-sync match records saved by the older reader may not match for songs that use project-wide constants it read
  as 0, so Make may ask about such a song once.
- The voicegroup reader ends a voicegroup at any other `label::` line. The vanilla file has none.
- The sort runs `mid2agb` about four times per song (planning and applying) instead of once. Not optimized, by
  decision.

---

## Protection and safeguards

### What enforces this protection

1. **Instructions.** The repository's own `CLAUDE.md` (at its top level) carries the section "PROTECTED MUSIC
   ARCHITECTURE — DO NOT MODIFY WITHOUT EXPLICIT OWNER AUTHORIZATION" and points here, so it applies in a fresh clone.
   The maintainer's private instructions outside the repository carry the same section, and the private hand-over
   files (`docs/HANDOFF.md`, `docs/CLAUDECONTEXT.md`) repeat it.
2. **This document.** It, the repository `CLAUDE.md`, `tests/music_protected_manifest.json` and
   `tests/test_music_architecture_contract.py` are not ignored by `.gitignore`, so they go into the repository with the
   next commit. **A clone only has the protection once they, and the source warnings, are committed.** (On 2026-12-04
   they existed only in the maintainer's working copy.)
3. **Source warnings.** Each protected module starts with a `PROTECTED MUSIC BEHAVIOR` block, and each protected
   function has a `PROTECTED MUSIC BEHAVIOR` comment directly above it, naming the contracts it carries and this
   document.
4. **Tests.** `tests/test_music_architecture_contract.py` checks the behaviour (on throwaway copies of the read-only
   vanilla reference, never a real project) and checks that the safeguards themselves are still in place: this
   document and its sections, the warnings above every function in `tests/music_protected_manifest.json`, the
   repository `CLAUDE.md`, and the protected test files (itself included) with no xfail, `pytest.mark.skip`,
   module-level skip or `__test__ = False`. The detector reads the syntax tree and is itself tested on every form it
   must catch. The wiring checks for the project-open and watcher sweeps prove they can fail: each runs on a copy of
   the source with the sweep call removed and must report it. Behaviour tests skip only when the read-only vanilla
   reference or a built `mid2agb` is missing, so contributors without them are not blocked. The older behaviour tests
   listed in that file are part of the protection too.

### Protected test baseline

The contract test may not lower these minimums below what is written here, and neither may be lowered without the
owner's explicit authorization. A file may gain tests, never lose them.

- Protected functions in the manifest: at least 142.
- `test_music_architecture_contract.py`: at least 26 tests
- `test_song_guard.py`: at least 44 tests
- `test_audio_rule_compat.py`: at least 10 tests
- `test_preserve_round2_songs.py`: at least 7 tests
- `test_midi_refresh.py`: at least 4 tests
- `test_song_save_fidelity.py`: at least 19 tests
- `test_midi_patch.py`: at least 8 tests
- `test_song_sync.py`: at least 20 tests
- `test_preserve_voicegroups.py`: at least 11 tests
- `test_midi_external_edits.py`: at least 40 tests
- `test_midi_cfg_freshness.py`: at least 12 tests
- `test_sound_song_guard.py`: at least 4 tests
- `test_sound_midi_cfg_mtime.py`: at least 6 tests
- `test_preserve_round3b_songs.py`: at least 5 tests
- `test_preserve_round3_songs.py`: at least 7 tests
- `test_voicegroup_sort.py`: at least 15 tests
- `test_voicegroup_backup.py`: at least 6 tests
- `test_tie_pairing.py`: at least 17 tests
- `test_sound_roundtrip.py`: at least 6 tests
- `test_song_integrity_tempo.py`: at least 5 tests
- `test_song_identity_survives_rebuild.py`: at least 11 tests
- `test_shared_file_watcher.py`: at least 11 tests
- `test_piano_roll_safe_save.py`: at least 3 tests
- `test_music_player_constants.py`: at least 21 tests
- `test_make_targets.py`: at least 6 tests

**Known limit.** These checks stop a test from being weakened quietly, not deliberately: someone editing the contract
test, the manifest and this document together can still lower the protection. That is why every such change needs the
owner's explicit authorization and shows up in review.

### The safeguards are protected too

Without the owner's explicit authorization, never:
- remove or weaken a `PROTECTED MUSIC BEHAVIOR` warning, or move it away from its function;
- delete or shrink this document, or rewrite it to justify a change;
- remove an entry from `tests/music_protected_manifest.json` or shrink the minimum list inside the contract test;
- change a test expectation so that it fits a new behaviour;
- skip, xfail, disable or weaken a protected music test, or replace a real-behaviour test with mocks that would hide a
  behaviour change;
- treat a failing protection test as "outdated" without finding the change that broke it;
- add a second mechanism that decides which of a song's files is its source, or route around a protected function.

**If a protection test fails, the code change is presumed wrong until the owner says otherwise.**

### How to change protected behaviour (with the owner's authorization)

1. Get the owner's explicit, specific authorization for that change. Write down what was authorized.
2. Read the section for that system here, and the records it cites.
3. Make only the authorized change.
4. Update this document's section and its contracts in the same change, recording the decision and its date.
5. Update the affected tests to the new authorized behaviour, saying in the test which decision changed it.
6. Keep the warnings. Update their text if what they describe changed.

Adding a new protected function means adding it to `tests/music_protected_manifest.json` and giving it the warning.

### Change history

- **2026-12-04 — protection created.** The owner had the integrity sweep's `.mid` generation put back and ordered
  this protection.
- **2026-12-04 — final authorized correction pass.** The owner explicitly authorized, and only authorized: restoring
  the three workflow regressions the protection review confirmed (C60: the sweep runs inside a Piano Roll save of an
  assembly-only song; C61: no "would lose lines" refusal for songs whose real `.mid` holds their music; C70: the
  voicegroup sort rebuilds MIDI_AHEAD songs, decided by `song_sync`); warnings, manifest entries and tests for the
  paths found uncovered (project-open sweep, watcher sweep, `.s` import companion `.mid`, its backdate, Voicegroups
  sort and save, the music part of Save All); a repository `CLAUDE.md`; a stronger switch-off detector; the contract
  test protecting itself; real planning coverage in `test_voicegroup_sort.py`; and the corrections in this document.
  No other contract was changed. **After this pass the music architecture is frozen again: general development
  requests must not be read as permission to revisit it.** BUGS "PorySuite: owner-authorized music correction pass —
  three audit regressions and protection gaps — FIXED 2026-12-04".
- **2026-12-15 — two protected tests moved to fixed songs.** The owner explicitly authorized, and only authorized,
  moving `test_named_songs_rebuild_exactly` (`test_song_save_fidelity.py`) and
  `test_every_song_keeps_the_instrument_it_had` (`test_voicegroup_sort.py`) from the open project's songs to fixed
  ones, because composing a song failed them. No contract and no application code changed.
  - The strict checks are the same: the same lines in the same order. They now run on stock songs built from the
    read-only reference, and on three invented songs in `tests/fixtures/music/`.
  - Those three hold the differences found on 2026-12-15, which change nothing anyone hears: an unused header setting,
    repeated bars written out in full, and silent MIDI events that a `.s` cannot hold. Both of their builds are frozen.
  - Each defect the exporter once had is put back in a test, which requires the strict check to fail.
  - `tests/live_music_report.py` reports on the open project's songs. It is read-only, and a difference it finds is
    never a test failure.
  - Found, reported and not changed: stock `mus_victory_trainer` is the one stock song of 347 that contract 13 does not
    hold for line for line. Its repeated bars are numbered one lower after the round trip; it plays the same.
