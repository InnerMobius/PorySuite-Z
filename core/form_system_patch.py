"""core/form_system_patch.py — engine patcher for alternate-form support.

Brings a vanilla-ish pokefirered engine up to "form-aware" by adding the minimal
pokeemerald-expansion-style infrastructure:

  * a ``const u16 *formSpeciesIdTable`` pointer on ``struct SpeciesInfo``
  * a ``FORM_SPECIES_END`` sentinel constant
  * ``GetFormSpeciesId`` / ``GetSpeciesFormId`` runtime helpers in a new
    ``src/form_species.c`` (auto-compiled — the Makefile globs ``src/**/*.c``)

This is **Phase 2a (infrastructure only)**. It is idempotent and additive: with
no forms defined, every species' ``formSpeciesIdTable`` is implicitly NULL and
the helpers return the species unchanged, so a vanilla project still builds and
behaves identically. The per-base form tables, the appended form-species, and
the widening of the hard-sized ``[NUM_SPECIES]`` tables are added by the codegen
only when forms actually exist (Phase 2b / Phase 3) — none of that is needed
until a form is created, and adding it before then would be dead code.

All edits target the tool's project copy via this patcher — game source is never
hand-edited. Re-running produces no changes (byte-identical).
"""

import contextlib
import os
import re

_FIELD_MARKER = "formSpeciesIdTable"
_PROTO_MARKER = "GetFormSpeciesId"
_END_MARKER = "FORM_SPECIES_END"

# struct SpeciesInfo ends with the bodyColor/noFlip bitfields then `};`.
_STRUCT_CLOSE = "            u8 noFlip : 1;\n};"
_STRUCT_CLOSE_PATCHED = (
    "            u8 noFlip : 1;\n"
    "    const u16 *formSpeciesIdTable;\n"
    "};"
)
_FIELD_LINE_THEN_CLOSE = "    const u16 *formSpeciesIdTable;\n};\n"

_FORM_SPECIES_C = '''#include "global.h"
#include "pokemon.h"
#include "constants/species.h"

// ── Alternate-form runtime helpers (added by PorySuite-Z form patcher) ──
//
// A form is a distinct species ID linked to its base by a per-base form table:
//   gSpeciesInfo[base].formSpeciesIdTable = { base, form1, ..., FORM_SPECIES_END }
// Each form's own SpeciesInfo points at the SAME table, so GetSpeciesFormId can
// map a form species back to its index. With no forms defined the pointer is
// NULL and both helpers return the species unchanged.

u16 GetFormSpeciesId(u16 species, u8 formId)
{
    const u16 *table = gSpeciesInfo[species].formSpeciesIdTable;
    if (table != NULL)
    {
        u8 i;
        for (i = 0; table[i] != FORM_SPECIES_END; i++)
        {
            if (i == formId)
                return table[i];
        }
    }
    return species;
}

u8 GetSpeciesFormId(u16 species)
{
    const u16 *table = gSpeciesInfo[species].formSpeciesIdTable;
    if (table != NULL)
    {
        u8 i;
        for (i = 0; table[i] != FORM_SPECIES_END; i++)
        {
            if (table[i] == species)
                return i;
        }
    }
    return 0;
}
'''


def _read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _write_if_changed(path, text, newline="\n"):
    """Write only when content differs — byte-equality guard avoids phantom
    git diffs on a no-op re-patch (the comparison reads with universal
    newlines, so line endings alone never count as a difference). Returns
    True if the file was written."""
    try:
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                if f.read() == text:
                    return False
    except Exception:
        pass
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline=newline) as f:
        f.write(text)
    return True


# ── Whole files PorySuite generates (form_species.c, form_change.c, …) ──
# Each is rewritten from a template on every apply so engine upgrades reach the
# project. A fingerprint line on top records what PorySuite last wrote, so a file
# the project has since edited — or a same-named file PorySuite never wrote — is
# recognised instead of being overwritten.
#
# Such a "customised" file is never overwritten silently. Without a decision the
# apply raises GeneratedFileEdited BEFORE writing anything; the caller asks the
# user and re-runs inside ``generated_file_decisions({path: KEEP_FILE})`` (leave
# the file exactly as it is, save everything else) or ``{path: BACKUP_AND_REGENERATE}``
# (copy it to a backup the build ignores, verify the copy, then regenerate).
_GEN_STAMP = ("// PorySuite-Z generated file (fingerprint {fp}). PorySuite rewrites "
              "it while it is unedited; once edited, it is left alone.\n")
_GEN_STAMP_RE = re.compile(
    r"// PorySuite-Z generated file \(fingerprint ([0-9a-f]{16})\)[^\n]*\n")

KEEP_FILE = "keep"
BACKUP_AND_REGENERATE = "backup"
_decisions = {}


class GeneratedFileEdited(RuntimeError):
    """A file PorySuite generates was changed by the project (or is the
    project's own file with the same name) and no decision was given for it;
    nothing was written. ``paths`` lists the files."""

    def __init__(self, paths):
        self.paths = list(paths)
        names = "\n".join(f"  • {p}" for p in self.paths)
        super().__init__(
            "These files are normally written by PorySuite-Z, but they contain "
            "changes PorySuite did not make (or are the project's own files with "
            f"the same name):\n{names}\n\nNothing was changed. Choose, for each "
            "file, either to KEEP it as it is (PorySuite saves everything else "
            "and leaves this file alone) or to BACK IT UP and let PorySuite "
            "regenerate it (your version is copied next to it first, under a "
            "name the build ignores).")


def _key(path):
    return os.path.normcase(os.path.abspath(path))


@contextlib.contextmanager
def generated_file_decisions(decisions):
    """Apply the user's per-file choices (``{path: KEEP_FILE |
    BACKUP_AND_REGENERATE}``) to every generated-file write made inside the
    block."""
    global _decisions
    saved = _decisions
    _decisions = dict(saved)
    _decisions.update({_key(p): d for p, d in (decisions or {}).items()})
    try:
        yield
    finally:
        _decisions = saved


def is_kept(path):
    """True when the user chose to keep their own version of *path*: its
    content is theirs, so self-checks look only for the file, not inside it."""
    return _decisions.get(_key(path)) == KEEP_FILE


def _fingerprint(body):
    import hashlib
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def _generated_file_is_ours(path, body, is_earlier=None):
    """True when *path* is absent, or provably what PorySuite wrote.

    A stamped file is ours while its content matches its fingerprint. An
    unstamped file (written before fingerprints existed) is ours when it
    equals the template PorySuite would write now, or — through *is_earlier*,
    a predicate supplied per file — exactly an output an EARLIER PorySuite
    version wrote. Such a file is upgraded like any unedited one."""
    if not os.path.isfile(path):
        return True
    # surrogateescape: a project file holding non-UTF-8 bytes is simply not
    # ours (it never equals a template) instead of crashing the save.
    with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
        text = f.read()
    m = _GEN_STAMP_RE.match(text)
    if m:
        return _fingerprint(text[m.end():]) == m.group(1)
    return text == body or bool(is_earlier and is_earlier(text))


def _customised(targets):
    """Paths among ``(path, body[, is_earlier])`` targets holding content
    PorySuite did not write."""
    return [t[0] for t in targets
            if not _generated_file_is_ours(t[0], t[1], *t[2:3])]


def check_generated_files(targets):
    """Raise GeneratedFileEdited, before anything is written, when any
    ``(path, body[, is_earlier])`` target holds content PorySuite did not write
    and the user has not decided what to do with it."""
    undecided = [p for p in _customised(targets) if _key(p) not in _decisions]
    if undecided:
        raise GeneratedFileEdited(undecided)


def backup_path_for(path):
    """A free backup name next to *path*. It deliberately does NOT end in
    ``.c``: the Makefile compiles every ``src/*.c``, and a backup copy would
    redefine every function of the file it backs up."""
    import datetime
    stem = f"{path}.custom-backup-{datetime.date.today().isoformat()}"
    cand, n = stem, 2
    while os.path.exists(cand):
        cand, n = f"{stem}-{n}", n + 1
    return cand


def _back_up(path):
    """Copy *path* byte-for-byte to a new backup file and verify the copy.
    Returns the backup path; raises (nothing else written) on any mismatch."""
    with open(path, "rb") as f:
        data = f.read()
    dest = backup_path_for(path)
    with open(dest, "xb") as f:
        f.write(data)
    with open(dest, "rb") as f:
        if f.read() != data:
            raise OSError(f"the backup {dest} does not match {path}; "
                          f"{path} was left unchanged")
    import logging
    logging.getLogger(__name__).info("backed up %s to %s before regenerating it",
                                     path, dest)
    return dest


def write_generated_file(path, body, is_earlier=None):
    """Write a PorySuite-generated file, never overwriting project edits
    without the user's decision. Returns True if the file was written.

    A customised file is left exactly as it is under KEEP_FILE (returns
    False); under BACKUP_AND_REGENERATE it is first copied to a verified
    backup. A rewrite keeps the file's CRLF line endings if it had them."""
    if _customised(((path, body, is_earlier),)):
        decision = _decisions.get(_key(path))
        if decision == KEEP_FILE:
            return False
        if decision != BACKUP_AND_REGENERATE:
            raise GeneratedFileEdited([path])
        _back_up(path)
    text = _GEN_STAMP.format(fp=_fingerprint(body)) + body
    crlf = False
    if os.path.isfile(path):
        with open(path, "rb") as f:
            crlf = b"\r\n" in f.read()
    return _write_if_changed(path, text, newline="\r\n" if crlf else "\n")


def _patch_pokemon_h(pokemon_h):
    """Add the formSpeciesIdTable field to struct SpeciesInfo + the helper
    prototypes. Idempotent."""
    text = _read(pokemon_h)
    original = text

    if _FIELD_MARKER not in text:
        if _STRUCT_CLOSE not in text:
            raise RuntimeError(
                "form patch: struct SpeciesInfo close not found in pokemon.h")
        text = text.replace(_STRUCT_CLOSE, _STRUCT_CLOSE_PATCHED, 1)

    if _PROTO_MARKER not in text:
        if _FIELD_LINE_THEN_CLOSE not in text:
            raise RuntimeError(
                "form patch: cannot locate struct close for prototypes")
        protos = (_FIELD_LINE_THEN_CLOSE +
                  "\nu16 GetFormSpeciesId(u16 species, u8 formId);\n"
                  "u8 GetSpeciesFormId(u16 species);\n")
        text = text.replace(_FIELD_LINE_THEN_CLOSE, protos, 1)

    if text != original:
        _write_if_changed(pokemon_h, text)
        return True
    return False


def _patch_species_h(species_h):
    """Add the FORM_SPECIES_END sentinel into the appended-species block.

    Idempotent. Anchored via the append_species cascade on the LAST appended
    define (NOT SPECIES_UNOWN_QMARK, which de-unowning deletes — that used to
    crash form-system install on a de-unowned project). On vanilla the last
    appended define IS UNOWN_QMARK, so the sentinel lands in the same place and
    the write is byte-identical."""
    from core.append_species import _insert_species_define
    text = _read(species_h)
    if _END_MARKER in text:
        return False
    text = _insert_species_define(text, "\n#define FORM_SPECIES_END 0xFFFF\n")
    _write_if_changed(species_h, text)
    return True


def _create_form_species_c(c_path):
    """Create src/form_species.c with the runtime helpers. Idempotent; never
    overwrites a copy the project has edited without the user's decision."""
    return write_generated_file(c_path, _FORM_SPECIES_C)


def form_species_target(project_root):
    """The ``(path, body)`` generated-file target of src/form_species.c, for
    callers that check every generated file before writing anything."""
    return (os.path.join(project_root, "src", "form_species.c"), _FORM_SPECIES_C)


def _self_check(pokemon_h, species_h, form_c):
    """Fail loudly rather than leave the engine half-patched."""
    ph = _read(pokemon_h)
    if _FIELD_MARKER not in ph:
        raise RuntimeError("form patch self-check: struct field missing")
    if _PROTO_MARKER not in ph:
        raise RuntimeError("form patch self-check: prototypes missing")
    if _END_MARKER not in _read(species_h):
        raise RuntimeError("form patch self-check: FORM_SPECIES_END missing")
    if not os.path.isfile(form_c) or (
            not is_kept(form_c) and "GetFormSpeciesId" not in _read(form_c)):
        raise RuntimeError("form patch self-check: form_species.c missing/empty")


_FORM_FRAME_MARKER = "PorySuite-Z form frame"

_DEOXYS_TILES_OLD = (
    "static void DuplicateDeoxysTiles(void *pointer, s32 species)\n"
    "{\n"
    "    if (species == SPECIES_DEOXYS)\n"
    "        CpuCopy32(pointer + 0x800, pointer, 0x800);\n"
    "}"
)
# The generated body, in two parts. The vanilla special case is kept SEPARATE
# because it names SPECIES_DEOXYS: a project that has replaced the roster may
# not define that constant at all, and emitting it unconditionally produces C
# that will not compile. (CLAUDE.md: no hardcoded game-specific labels — parse
# everything from the project's own source.)
_DEOXYS_TILES_HEAD = (
    "static void DuplicateDeoxysTiles(void *pointer, s32 species)\n"
    "{\n"
    "    // PorySuite-Z form frame: a form that SHARES the base's stacked sheet\n"
    "    // renders frame N of it (copy that frame over frame 0). A form with its\n"
    "    // OWN sheet (different .data pointer) is left alone. GetSpeciesFormId is\n"
    "    // 0 for a base species, so a base species keeps vanilla behaviour.\n"
    "    u8 formFrame = GetSpeciesFormId(species);\n"
    "    if (formFrame > 0)\n"
    "    {\n"
    "        const u16 *t = gSpeciesInfo[species].formSpeciesIdTable;\n"
    "        if (t != NULL && gMonFrontPicTable[species].data == gMonFrontPicTable[t[0]].data)\n"
    "            CpuCopy32((u8 *)pointer + formFrame * 0x800, pointer, 0x800);\n"
    "    }\n"
)
# Only appended when include/constants/species.h actually defines SPECIES_DEOXYS.
_DEOXYS_TILES_VANILLA_CASE = (
    "    else if (species == SPECIES_DEOXYS)\n"
    "        CpuCopy32((u8 *)pointer + 0x800, pointer, 0x800);\n"
)
_DEOXYS_TILES_TAIL = "}"


def deoxys_tiles_new(keep_vanilla_case: bool = True) -> str:
    """The patched DuplicateDeoxysTiles body.

    ``keep_vanilla_case`` adds back the stock ``SPECIES_DEOXYS`` branch. Pass
    False for a project that does not define that species.
    """
    body = _DEOXYS_TILES_HEAD
    if keep_vanilla_case:
        body += _DEOXYS_TILES_VANILLA_CASE
    return body + _DEOXYS_TILES_TAIL


def _patch_decompress(decompress_c, species_h=None):
    """Generalize DuplicateDeoxysTiles so ANY form species renders frame N of
    its base's stacked sheet (vanilla only special-cased Deoxys). Idempotent;
    no-op if the file is missing or its structure differs (so a project that
    already reworked this function isn't clobbered).

    The stock ``SPECIES_DEOXYS`` branch is only carried over when the project
    still defines that species. A project that replaced the roster does not,
    and emitting the branch regardless wrote C that could not compile.
    """
    if not os.path.isfile(decompress_c):
        return False
    text = _read(decompress_c)
    if _FORM_FRAME_MARKER in text:
        return False
    if _DEOXYS_TILES_OLD not in text:
        return False
    keep = _defines_const(species_h, "SPECIES_DEOXYS")
    text = text.replace(_DEOXYS_TILES_OLD, deoxys_tiles_new(keep), 1)
    return _write_if_changed(decompress_c, text)


def _defines_const(header, const):
    """True if ``header`` has a ``#define`` for ``const``.

    An unknown or unreadable path answers True, which keeps stock behaviour for
    a stock project rather than silently dropping a branch it needs.
    """
    if not header or not os.path.isfile(header):
        return True
    try:
        pattern = r"^[ \t]*#define[ \t]+" + re.escape(const) + r"\b"
        return re.search(pattern, _read(header), re.MULTILINE) is not None
    except Exception:
        return True


def apply_form_system(project_root):
    """Apply the Phase-2a form infrastructure to *project_root*.

    Idempotent: re-running on an already-patched project changes nothing and
    returns all-False. Raises on a structurally unexpected engine (missing
    anchors) rather than emitting half-patched C.
    """
    inc = os.path.join(project_root, "include")
    pokemon_h = os.path.join(inc, "pokemon.h")
    species_h = os.path.join(inc, "constants", "species.h")
    form_c = form_species_target(project_root)[0]

    for p in (pokemon_h, species_h):
        if not os.path.isfile(p):
            raise FileNotFoundError(f"form patch: missing {p}")
    # Refuse up front, before pokemon.h / species.h are touched.
    check_generated_files((form_species_target(project_root),))

    result = {
        "pokemon_h": _patch_pokemon_h(pokemon_h),
        "species_h": _patch_species_h(species_h),
        "form_species_c": _create_form_species_c(form_c),
        "decompress_c": _patch_decompress(
            os.path.join(project_root, "src", "decompress.c"), species_h),
    }
    _self_check(pokemon_h, species_h, form_c)
    return result
