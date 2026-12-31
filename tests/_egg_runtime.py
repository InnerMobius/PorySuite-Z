"""Runs a project's REAL ``GetEggSpecies`` (copied verbatim from its
``src/daycare.c``) on the host, compiled with the PC's C compiler, against an
evolution table built from PorySuite's data. Used to check that
``core.family_analysis.egg_walk`` simulates the engine exactly.

Only reads the project; everything it writes goes into the folder it is
given (a test's temp folder).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from typing import Dict, Mapping, Optional


def compiler() -> Optional[str]:
    for name in ("gcc", "cc", "clang"):
        path = shutil.which(name)
        if path:
            return path
    return None


def function_source(daycare_c: str, name: str = "GetEggSpecies") -> str:
    """The function's whole definition, as the project wrote it."""
    m = re.search(r"(?:static\s+)?\w+\s+" + name + r"\s*\([^)]*\)\s*\{",
                  daycare_c)
    if not m:
        raise ValueError(f"{name} not found")
    depth, i = 0, m.end() - 1
    while i < len(daycare_c):
        depth += {"{": 1, "}": -1}.get(daycare_c[i], 0)
        i += 1
        if depth == 0:
            break
    return daycare_c[m.start():i]


def run(root: str, evolution_rows: Mapping[str, list],
        species_ids: Mapping[str, int], evos_per_mon: int,
        workdir: str) -> Dict[int, int]:
    """species id -> the species id an egg of it hatches as, from the
    compiled engine function. *evolution_rows* is ``{species: [{
    "targetSpecies": ...}, ...]}``."""
    cc = compiler()
    if cc is None:
        raise RuntimeError("no C compiler")
    num = species_ids["NUM_SPECIES"]
    with open(os.path.join(root, "src", "daycare.c"), encoding="utf-8",
              errors="replace") as fh:
        func = function_source(fh.read())
    rows = []
    for sp, lst in evolution_rows.items():
        sid = species_ids.get(sp)
        if sid is None or not 0 < sid < num:
            continue
        cells = []
        for row in list(lst)[:evos_per_mon]:
            tgt = species_ids.get((row or {}).get("targetSpecies"))
            if tgt is not None:
                cells.append(f"{{1, 0, {tgt}}}")
        if cells:
            rows.append(f"    [{sid}] = {{{', '.join(cells)}}},")
    src = "\n".join([
        "#include <stdio.h>",
        "typedef unsigned short u16; typedef unsigned char u8;",
        "typedef unsigned char bool8;",
        "#define TRUE 1", "#define FALSE 0",
        f"#define EVOS_PER_MON {evos_per_mon}",
        f"#define NUM_SPECIES {num}",
        "struct Evolution { u16 method; u16 param; u16 targetSpecies; };",
        "static const struct Evolution gEvolutionTable[NUM_SPECIES]"
        "[EVOS_PER_MON] = {", *rows, "};",
        func,
        "int main(void) { int s; for (s = 1; s < NUM_SPECIES; s++) "
        "printf(\"%d %d\\n\", s, GetEggSpecies(s)); return 0; }", ""])
    c_path = os.path.join(workdir, "egg_walk.c")
    exe = os.path.join(workdir, "egg_walk.exe")
    with open(c_path, "w", encoding="utf-8") as fh:
        fh.write(src)
    subprocess.run([cc, "-O0", "-o", exe, c_path], check=True, cwd=workdir,
                   capture_output=True)
    out = subprocess.run([exe], check=True, cwd=workdir, capture_output=True,
                         text=True).stdout
    return {int(a): int(b) for a, b in
            (ln.split() for ln in out.splitlines() if ln.strip())}
