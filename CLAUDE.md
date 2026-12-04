# PorySuite-Z — repository instructions

These instructions travel with the repository, so they apply in every clone, with or without any
other instruction file a maintainer keeps outside it.

---

## PROTECTED MUSIC ARCHITECTURE — DO NOT MODIFY WITHOUT EXPLICIT OWNER AUTHORIZATION

**This section outranks every other instruction for anything that touches songs, MIDI files, `.s`
song assembly, voicegroups, `midi.cfg`, the Make / Make Modern song steps, git pulls of song files,
Song Build Protection, Refresh from MIDI, the Piano Roll, the Sound Editor or the Voicegroups tab.**

The full description of the protected system, its 80 contracts and the list of protected functions
is in **`docs/MUSIC_ARCHITECTURE.md`. Read it before investigating or changing anything
music-related.** Source files carry matching `PROTECTED MUSIC BEHAVIOR` warnings, the protected
functions are listed in `tests/music_protected_manifest.json`, and
`tests/test_music_architecture_contract.py` fails when the protected behaviour, the warnings, the
protected tests or this section change.

1. **The music architecture is deliberate.** It went through long development, debugging and
   compatibility work: stock FireRed build rules, custom per-song build rules, git pulls, Make and
   Make Modern, external MIDI editors (such as PoryDAW). It works. Behaviour that looks redundant or
   unusual (a `.mid` rendered from a `.s`, file times moved, two files that both describe one song)
   exists for a recorded reason. Read the reason before judging it.
2. **General requests do not authorize music changes.** A request to fix bugs, run an audit, improve
   compatibility, preserve data, refactor, clean up or "make consistent" does NOT authorize changing
   protected music behaviour. Neither does a newly noticed inconsistency.
3. **Read before investigating.** Consult `docs/MUSIC_ARCHITECTURE.md` and the decisions it cites
   before forming a theory about any music behaviour.
4. **Report, do not change.** When an audit or investigation finds something questionable in the
   protected system, REPORT it to the project owner with evidence, and change nothing.
5. **Scope is literal.** Explicit permission to fix ONE music bug authorizes that fix only. It never
   authorizes redesigning adjacent music systems, or adding warnings, restrictions or conversion
   rules.
6. **The owner decides.** The owner's current explicit instructions beat any agent's preferred
   architecture, however much cleaner it looks.
7. **No second source-priority system.** Which of a song's `.mid` and `.s` is its source is decided
   in the places `docs/MUSIC_ARCHITECTURE.md` names, and nowhere else. Never add another mechanism,
   and never route around a protected function with an alternative implementation.
8. **The safeguards are protected too.** Without the owner's explicit authorization, never:
   - remove or weaken a `PROTECTED MUSIC BEHAVIOR` warning;
   - delete or shrink `docs/MUSIC_ARCHITECTURE.md`, or rewrite it to justify a change;
   - remove an entry from `tests/music_protected_manifest.json`, or lower a minimum in the
     contract test or in the document's "Protected test baseline";
   - change a regression expectation to fit a new regression;
   - skip, xfail, disable or weaken a protected music test, or replace a real-behaviour test with
     mocks that would hide a behaviour change;
   - treat a failing protection test as "outdated" without finding the regression behind it.

   If a protection test fails, the code change is presumed wrong until the owner says otherwise.

**Data preservation versus the music architecture.** Never silently losing a project's data applies
to music too, but it does not override this section.
- Generating a MIDI representation of a song is not destructive.
- An intentional compile or conversion (mid2agb, Refresh from MIDI, a Make step that rebuilds a
  song from its `.mid`) is not a data-loss bug.
- A rebuild the user explicitly asked for differs from silently deleting unsupported data during an
  unrelated edit. Only the latter is what the preservation rules forbid.
- Where the two appear to conflict, keep the established music behaviour and report the conflict to
  the owner before changing anything.

**The music architecture is frozen.** The last authorized correction was made on 2026-12-04 (see
the document's change history). General future development requests must not be read as
permission to revisit it.

**Why this exists.** On 2026-12-04 a general data-preservation audit disabled the integrity sweep's
MIDI generation for assembly-only songs. That generation is intentional and required by other MIDI
tools. Earlier work had repeatedly reworked the same music systems from conflicting angles. The
owner had the sweep put back and ordered this protection.

---

## Tests never touch a real project

Tests run on throwaway copies (see `tests/conftest.py` and `tests/_write_guard.py`). Every pytest
run hashes the project folders before and after and fails if any file changed; quote its
`FILE INTEGRITY` line when reporting a test run. Never weaken, skip or bypass that check.
