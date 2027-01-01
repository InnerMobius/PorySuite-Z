"""A project whose machines and tutor moves come from lists and grow: the
layout larger projects use, made from a vanilla copy in the test's folder."""
import json
import os
import re

import _species_json_helpers as H
from core import teaching as tt

MACHINES, TUTORS, ROOM = 90, 40, 95
#: The species holding every machine, and the one holding machines at the
#: places where a stored word ends.
ALL, EDGES = "SPECIES_MEW", "SPECIES_BULBASAUR"
EDGE_CODES = ("TM31", "TM32", "TM33", "TM63", "TM64", "TM65", "TM66", "TM90")


def _put(root, rel, text):
    with open(os.path.join(root, *rel.split("/")), "w", encoding="utf-8",
              newline="") as f:
        f.write(text)


def _get(root, rel):
    return tt.read_source(os.path.join(root, *rel.split("/")))


def make_listed_project(dst) -> str:
    """90 machines and 40 tutor moves, named lists, one field per move."""
    from core.move_distribution import move_numbers
    root = H.make_project(dst)
    old = tt.load_teaching(root)
    moves = [m.move for m in old.machines]
    more = [m for m, n in sorted(move_numbers(root).items(),
                                 key=lambda kv: kv[1])
            if m not in moves and n and m not in old.tutor_moves]
    machines = moves + more[:MACHINES - len(moves)]
    tutors = old.tutor_moves + more[-(TUTORS - len(old.tutor_moves)):]

    def listing(name, names):
        return (f"#define {name}(F) \\\n"
                + " \\\n".join(f"    F({n[5:]})" for n in names) + "\n\n")
    _put(root, "include/constants/tms_hms.h",
         listing("FOREACH_TM", machines) + "// kept\n")
    _put(root, "include/constants/tutor_moves.h",
         listing("FOREACH_TUTOR_MOVE", tutors))

    code = {m: f"TM{i:02d}" for i, m in enumerate(machines, 1)}
    by_code = {v: k for k, v in code.items()}

    def table(name, rows):
        out = (f'#include "constants/x.h"\n\nstatic const union X {name}[] =\n'
               "{\n")
        for sp, names in rows.items():
            out += f"    [{sp}] = " + ("{ .learnset = {\n" + "".join(
                f"        .{n[5:]} = TRUE,\n" for n in names)
                + "    } },\n" if names else "{},\n")
        return out + "};\n"
    rows = {sp: [e["move"] for e in old.machine_entries(sp)]
            for sp in old.machine_table.rows}
    rows[ALL] = machines
    rows[EDGES] = [by_code[c] for c in EDGE_CODES]
    trows = {sp: [e["move"] for e in old.tutor_entries(sp)]
             for sp in old.tutor_table.rows}
    trows[ALL] = tutors
    _put(root, "src/data/pokemon/tmhm_learnsets.h",
         table("sTMHMLearnsets", rows))
    _put(root, "src/data/pokemon/tutor_learnsets.h",
         table("sTutorLearnsets", trows))

    # Items: HM01-HM08 become TM51-TM58, the rest come after every item.
    items = _get(root, "include/constants/items.h")
    count = re.search(r"^#define ITEMS_COUNT (\d+)", items, re.M)
    first = tt.load_teaching(root).machines[0].item_id
    n = int(count.group(1))
    new, objs, icons = [], [], []
    last = json.loads(_get(root, "src/data/items.json"))
    shape = next(o for o in last["items"] if o["itemId"] == "ITEM_TM50")
    for i, m in enumerate(machines, 1):
        c = f"ITEM_TM{i:02d}"
        if i <= 50:
            continue
        number = first + i - 1 if i <= 58 else n + i - 59
        new.append(f"#define {c} {number}\n#define {c}_{m[5:]} {c}\n")
        if i > 58:
            objs.append({**shape, "itemId": c, "english": c[5:]})
            icons.append(f"    [{c}] = {{gItemIcon_TMHM, "
                         "gItemIconPalette_NormalTMHM},\n")
    total = n + MACHINES - 58
    items = (items[:count.start()] + "".join(new) + f"#define ITEMS_COUNT "
             f"{total}" + items[count.end():])
    _put(root, "include/constants/items.h", items)
    last["items"] += objs
    _put(root, "src/data/items.json",
         json.dumps(last, indent=2, ensure_ascii=False) + "\n")
    text = _get(root, "src/data/item_icon_table.h")
    at = text.rfind("};")
    _put(root, "src/data/item_icon_table.h",
         text[:at] + "".join(icons) + text[at:])
    g = _get(root, "include/constants/global.h")
    g = re.sub(r"(#define BAG_TMHM_COUNT\s+)\d+", rf"\g<1>{ROOM}", g)
    _put(root, "include/constants/global.h", g)
    # The copied cache describes vanilla's tables: let it be made anew.
    cache = os.path.join(root, "src", "data", "moves.json")
    if os.path.exists(cache):
        os.remove(cache)
    return root
