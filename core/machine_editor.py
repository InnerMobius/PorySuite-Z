"""Change, add or remove what a project's TMs and HMs teach.

Each operation is planned completely before anything is written: which files
change and to what, with a plain-English note per change, or a
``MachineEditError`` saying why it cannot be done here. Nothing is renumbered,
and an operation that would need more room in the save file is refused.

What a project supports is read from it. Any machine can be given another
move wherever the move list could be found. Adding and removing need a project
that builds everything from one list (``FOREACH_TM``): code written for a fixed
number of machines cannot be extended by editing its data.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from core import teaching as tt

__all__ = ["MachineEditError", "Plan", "can_add", "can_remove", "plan_change",
           "plan_add", "plan_remove", "apply_plan"]


class MachineEditError(Exception):
    """Why an edit is not possible, in words for the user."""


@dataclass
class Plan:
    title: str
    files: Dict[str, str] = field(default_factory=dict)     # path -> new text
    notes: List[str] = field(default_factory=list)
    _root: str = ""

    def text(self, *parts: str) -> str:
        path = os.path.join(self._root, *parts)
        return self.files.get(path, tt.read_source(path))

    def put(self, text: str, *parts: str) -> None:
        path = os.path.join(self._root, *parts)
        if text != tt.read_source(path) or path in self.files:
            self.files[path] = text


_ITEMS_H = ("include", "constants", "items.h")
_ITEMS_JSON = ("src", "data", "items.json")
_ICONS = ("src", "data", "item_icon_table.h")


def _name(move: str) -> str:
    return move.replace("MOVE_", "").replace("_", " ").title()


def _require_move(root: str, move: str) -> None:
    from core.move_distribution import move_numbers
    if move not in move_numbers(root):
        raise MachineEditError(f"{move} is not a move of this project.")


def _move_list(data: tt.TeachingData, machine: tt.Machine):
    """(path, start, end, index) of the list entry holding *machine*."""
    if data.machine_list_style == "foreach":
        from core.item_enums import find_include_headers
        name = "FOREACH_" + machine.code[:2]
        hit = tt._foreach({p: tt.read_source(p) for p in
                           find_include_headers(data.root)}, name)
        if hit:
            return hit[0], hit[2], hit[3], int(machine.code[2:]) - 1
    elif data.machine_list_style == "array":
        first = data.machine("TM01")
        if first and None not in (first.item_id, machine.item_id):
            return (*data.machine_list, machine.item_id - first.item_id)
    raise MachineEditError(
        "The list of moves this project's machines teach was not found in a "
        "form PorySuite can change.")


def _replace_nth(text: str, start: int, end: int, index: int, pattern: str,
                 new: str) -> str:
    """Replace the *index*-th match of *pattern* (its group 1), comments not
    counted, between *start* and *end*."""
    code = tt.blank_comments(text[start:end])
    hits = list(re.finditer(pattern, code))
    m = hits[index]
    return (text[:start + m.start(1)] + new + text[start + m.end(1):])


def _description(root: str, move: str):
    """(symbol suffix, text) of a move's description ('' when not found)."""
    want = move[5:].replace("_", "").lower()
    text = tt.read_source(os.path.join(root, "src", "move_descriptions.c"))
    for m in re.finditer(r"\bgMoveDescription_(\w+)\[\]\s*=\s*_\((.*?)\);",
                         text, re.S):
        if m.group(1).lower() == want:
            return m.group(1), "".join(
                re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(2)))
    return "", ""


def _item_object(text: str, item: str):
    """(start, end) of the items.json object whose itemId is *item*."""
    m = re.search(rf'"itemId"\s*:\s*"{item}"', text)
    if not m:
        return None
    start = text.rfind("{", 0, m.start())
    depth, i, quoted = 0, start, False
    while i < len(text):
        c = text[i]
        if quoted:
            if c == "\\":
                i += 1
            elif c == '"':
                quoted = False
        elif c == '"':
            quoted = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if not depth:
                return start, i + 1
        i += 1
    return None


def _set_key(obj: str, key: str, value: str) -> str:
    """Give a JSON object's text another string value for *key*. *value* is
    already escaped the way JSON writes it."""
    return re.sub(rf'("{key}"\s*:\s*)"(?:[^"\\]|\\.)*"',
                  lambda m: m.group(1) + '"' + value + '"', obj, count=1)


def _json_text(value: str, ascii_only: bool) -> str:
    return json.dumps(value, ensure_ascii=ascii_only)[1:-1]


def _item_move(plan: Plan, obj: str, move: str) -> str:
    """*obj* (an items.json entry) showing *move*."""
    if '"moveId"' not in obj:
        return obj
    suffix, words = _description(plan._root, move)
    if not suffix:
        plan.notes.append(f"{_name(move)} has no description text, so the "
                          "item keeps the one it had.")
        return obj
    plain = plan.text(*_ITEMS_JSON).isascii()
    obj = _set_key(obj, "moveId", _json_text(suffix, plain))
    return _set_key(obj, "description_english", _json_text(words, plain))


def _icon_symbol(plan: Plan, row: str, move_type: str) -> str:
    """The icon row with the disc colour of *move_type*, when the project
    colours its discs by type and has one for it."""
    m = re.search(r"\bgItemIconPalette_(\w+)TMHM\b", row)
    if not m or not move_type:
        return row
    kind = "".join(p.capitalize()
                   for p in move_type.replace("TYPE_", "").split("_"))
    new = f"gItemIconPalette_{kind}TMHM"
    known = (plan.text("include", "graphics.h")
             + plan.text("src", "data", "graphics", "items.h")
             + plan.text(*_ICONS))
    if not re.search(rf"\b{new}\b", known):
        plan.notes.append(f"There is no {kind} disc colour, so the icon keeps "
                          "its colour.")
        return row
    return row[:m.start()] + new + row[m.end():]


def _free(data: tt.TeachingData, move: str, code: str = "") -> None:
    other = data.machine_for_move(move)
    if other and other.code != code:
        raise MachineEditError(f"{other.code} already teaches {_name(move)}.")


def _compatibility(plan: Plan, data: tt.TeachingData, machine: tt.Machine,
                   new_move: str, keep: bool) -> None:
    """Hand the old move's species on to the new one, or start with none."""
    table = data.machine_table
    if not table:
        if table.path:
            raise MachineEditError("Who can learn each machine is stored in a "
                                   "form PorySuite cannot change here.")
        return
    key = data._machine_key(machine)
    who = [sp for sp, row in table.rows.items() if key in row.keys]
    if not who:
        return
    if keep:
        plan.notes.append(f"The {len(who)} species that could use it still "
                          "can.")
        if table.style == tt.FIELDS:
            plan.put(re.sub(rf"(?<![\w.])\.{key}(\s*=)",
                            rf".{new_move[5:]}\g<1>", table._text),
                     os.path.relpath(table.path, data.root))
        return
    table.order = [data._machine_key(m) for m in data.machines]
    text, _done, refused = table.rewrite(
        {sp: [k for k in table.rows[sp].keys if k != key] for sp in who})
    if refused:
        raise MachineEditError(
            "These species' machine lists hold something PorySuite does not "
            "write, so they cannot be cleared: " + ", ".join(refused[:8]))
    plan.put(text, os.path.relpath(table.path, data.root))
    plan.notes.append(f"{len(who)} species could use it; now none can until "
                      "you choose them.")


def plan_change(root: str, code: str, new_move: str, keep: bool,
                type_of: Callable[[str], str] = lambda _m: "") -> Plan:
    """Let machine *code* teach *new_move*. *keep*: the species that could
    learn the old move from it can learn the new one; otherwise none can."""
    data = tt.load_teaching(root)
    machine = data.machine(code)
    if machine is None:
        raise MachineEditError(f"This project has no {code}.")
    if machine.move == new_move:
        raise MachineEditError(f"{code} already teaches {_name(new_move)}.")
    _require_move(root, new_move)
    if new_move != "MOVE_NONE":
        _free(data, new_move, code)
    elif data.machine_list_style == "foreach":
        raise MachineEditError("A machine of this project always teaches a "
                               "move. Give it another one instead.")
    path, start, end, index = _move_list(data, machine)
    plan = Plan(f"{code}: {_name(machine.move)} → {_name(new_move)}",
                _root=root)
    text = tt.read_source(path)
    if data.machine_list_style == "foreach":
        text = _replace_nth(text, start, end, index, r"\w+\(\s*(\w+)\s*\)",
                            new_move[5:])
    else:
        text = _replace_nth(text, start, end, index, r"\b(MOVE_\w+)", new_move)
        # A second copy of the same list (FireRed keeps an unused one).
        for m in list(re.finditer(r"\b\w*TMHMMoves\w+\s*\[\s*\]\s*=\s*\{",
                                  tt.blank_comments(text))):
            stop = text.find("}", m.end())
            moves = re.findall(r"\bMOVE_\w+",
                               tt.blank_comments(text[m.end():stop]))
            if index < len(moves) and moves[index] == machine.move:
                text = _replace_nth(text, m.end(), stop, index,
                                    r"\b(MOVE_\w+)", new_move)
    plan.put(text, os.path.relpath(path, root))
    _compatibility(plan, data, machine, new_move, keep)

    items = plan.text(*_ITEMS_JSON)
    span = _item_object(items, machine.item) if machine.item else None
    if span:
        obj = _item_move(plan, items[span[0]:span[1]], new_move)
        plan.put(items[:span[0]] + obj + items[span[1]:], *_ITEMS_JSON)
    icons = plan.text(*_ICONS)
    m = re.search(rf"^[ \t]*\[\s*{machine.item}\s*\][^\n]*", icons, re.M) \
        if machine.item else None
    if m:
        plan.put(icons[:m.start()] + _icon_symbol(
            plan, m.group(0), type_of(new_move)) + icons[m.end():], *_ICONS)
    named = "ITEM_" + machine.label
    if "_" in machine.label and machine.label.split("_", 1)[1] != new_move[5:]:
        plan.notes.append(f"The item is still called {named} in scripts; that "
                          "is only a name.")
    return plan


def _growable(data: tt.TeachingData) -> str:
    """Why machines cannot be added or removed here ('' when they can)."""
    if data.machine_list_style != "foreach":
        bits = data.machine_table.capacity
        return ("This project's code is written for a fixed number of "
                f"machines ({len(data.machines)})"
                + (f", and its compatibility table has room for {bits}"
                   if bits else "")
                + ". Machines can be given other moves, but adding or "
                "removing them needs code that builds everything from one "
                "list (FOREACH_TM).")
    if data.machine_table.style != tt.FIELDS:
        return ("This project's compatibility table does not grow with its "
                "list of machines.")
    last = data.machines[-1]
    if not last.code.startswith("TM") or last.item_id is None:
        return ("The machines do not end with a numbered TM, so a new one "
                "would renumber those after it.")
    return ""


def _items_count(root: str) -> Optional[int]:
    m = re.search(r"^[ \t]*#[ \t]*define[ \t]+ITEMS_COUNT[ \t]+(\d+)",
                  tt.read_source(os.path.join(root, *_ITEMS_H)), re.M)
    return int(m.group(1)) if m else None


def can_add(data: tt.TeachingData) -> str:
    """Why no machine can be added ('' when one can)."""
    why = _growable(data)
    if why:
        return why
    if data.bag_capacity is not None \
            and len(data.machines) >= data.bag_capacity:
        return (f"The bag has room for {data.bag_capacity} machines and all "
                "are in use. More room would change the save file, so "
                "PorySuite does not do that here.")
    if _items_count(data.root) != data.machines[-1].item_id + 1:
        return ("The item number after the last machine is already taken, "
                "and the game needs its machines' numbers in a row.")
    return ""


def can_remove(data: tt.TeachingData, code: str) -> str:
    """Why *code* cannot be removed ('' when it can)."""
    why = _growable(data)
    if why:
        return why
    last = data.machines[-1]
    if code != last.code:
        return (f"Only the last machine ({last.code}) can be removed: taking "
                "out an earlier one would renumber those after it. Give it "
                "another move instead.")
    if _items_count(data.root) != last.item_id + 1:
        return ("Other items come after the last machine, and removing it "
                "would renumber them.")
    return ""


def plan_add(root: str, move: str,
             type_of: Callable[[str], str] = lambda _m: "") -> Plan:
    """A new machine, after the last one, teaching *move* to nobody yet."""
    data = tt.load_teaching(root)
    why = can_add(data)
    if why:
        raise MachineEditError(why)
    _require_move(root, move)
    if move == "MOVE_NONE":
        raise MachineEditError("Choose a move.")
    _free(data, move)
    last = data.machines[-1]
    number = int(last.code[2:]) + 1
    code, item = f"TM{number:02d}", f"ITEM_TM{number:02d}"
    items_h = tt.read_source(os.path.join(root, *_ITEMS_H))
    if re.search(rf"\b{item}\b", items_h):
        raise MachineEditError(f"{item} already exists, but no machine in the "
                               "list uses it.")
    plan = Plan(f"{code}: {_name(move)} (new)", _root=root)
    path, start, end = data.machine_list
    text = tt.read_source(path)
    eol = "\r\n" if "\r\n" in text else "\n"
    hit = list(re.finditer(r"(\w+)\(\s*\w+\s*\)",
                           tt.blank_comments(text[start:end])))
    at = start + hit[-1].end()
    line = text[text.rfind("\n", 0, at) + 1:at]
    pad = re.match(r"[ \t]*", line).group(0) or "    "
    text = (text[:at] + f" \\{eol}{pad}{hit[-1].group(1)}({move[5:]})"
            + text[at:])
    plan.put(text, os.path.relpath(path, root))

    eol = "\r\n" if "\r\n" in items_h else "\n"
    n = last.item_id + 1
    m = re.search(r"^[ \t]*#[ \t]*define[ \t]+ITEMS_COUNT[ \t]+(\d+)", items_h,
                  re.M)
    plan.put(items_h[:m.start()]
             + f"#define {item} {n}{eol}#define {item}_{move[5:]} {item}"
             f"{eol}{eol}" + items_h[m.start():m.start(1)] + str(n + 1)
             + items_h[m.end(1):], *_ITEMS_H)

    items = plan.text(*_ITEMS_JSON)
    span = _item_object(items, last.item)
    if not span:
        raise MachineEditError(f"{last.item} was not found in items.json.")
    obj = items[span[0]:span[1]]
    lead = items[items.rfind("\n", 0, span[0]) + 1:span[0]]
    new = _set_key(_set_key(_item_move(plan, obj, move), "itemId", item),
                   "english", code)
    sep = ",\r\n" if "\r\n" in items else ",\n"
    plan.put(items[:span[1]] + sep + lead + new + items[span[1]:],
             *_ITEMS_JSON)

    icons = plan.text(*_ICONS)
    m = re.search(rf"^[ \t]*\[\s*{last.item}\s*\][^\n]*\n", icons, re.M)
    if not m:
        raise MachineEditError(f"{last.item} has no icon in "
                               "item_icon_table.h.")
    row = _icon_symbol(plan, m.group(0), type_of(move)).replace(
        last.item, item)
    plan.put(icons[:m.end()] + row + icons[m.end():], *_ICONS)
    plan.notes.append(f"{code} is item number {n}. No species can use it yet, "
                      "and nothing in the game hands it out yet. Its price is "
                      f"copied from {last.code}.")
    return plan


def _used_at(root: str, names: List[str], skip: List[str]) -> List[str]:
    pat = re.compile(r"\b(?:" + "|".join(names) + r")\b")
    skip = [os.path.normcase(os.path.join(root, *p)) for p in skip]
    out = []
    for top in ("data", "src", "include", "asm"):
        for folder, _dirs, files in os.walk(os.path.join(root, top)):
            for n in files:
                path = os.path.join(folder, n)
                if n.endswith((".c", ".h", ".inc", ".s", ".json", ".pory")) \
                        and os.path.normcase(path) not in skip \
                        and pat.search(tt.read_source(path)):
                    out.append(os.path.relpath(path, root).replace("\\", "/"))
    return out


def plan_remove(root: str, code: str) -> Plan:
    """Take out the last machine: its list line, item and compatibility."""
    data = tt.load_teaching(root)
    why = can_remove(data, code)
    if why:
        raise MachineEditError(why)
    last = data.machines[-1]
    items_h = tt.read_source(os.path.join(root, *_ITEMS_H))
    names = {last.item, "ITEM_" + last.code} | set(re.findall(
        rf"^[ \t]*#[ \t]*define[ \t]+(ITEM_\w+)[ \t]+{last.item}\b", items_h,
        re.M))
    used = _used_at(root, sorted(names), [
        _ITEMS_H, _ITEMS_JSON, _ICONS, ("src", "data", "items.h")])
    if used:
        raise MachineEditError(f"{code} is still used in: "
                               + ", ".join(used[:8]))
    plan = Plan(f"{code}: {_name(last.move)} removed", _root=root)
    path, start, end = data.machine_list
    text = tt.read_source(path)
    hit = list(re.finditer(r"(?:\\\s*)?\w+\(\s*\w+\s*\)",
                           tt.blank_comments(text[start:end])))[-1]
    a, b = start + hit.start(), start + hit.end()
    plan.put(text[:a].rstrip(" \t") + text[b:], os.path.relpath(path, root))
    _compatibility(plan, data, last, "MOVE_NONE", False)

    out = re.sub(rf"^[ \t]*#[ \t]*define[ \t]+(?:{'|'.join(sorted(names))})"
                 r"[ \t][^\n]*\n", "", items_h, flags=re.M)
    out = re.sub(r"^([ \t]*#[ \t]*define[ \t]+ITEMS_COUNT[ \t]+)\d+",
                 lambda m: m.group(1) + str(last.item_id), out, flags=re.M)
    plan.put(out, *_ITEMS_H)
    items = plan.text(*_ITEMS_JSON)
    span = _item_object(items, last.item)
    if span:
        before = items[:span[0]].rstrip()
        after = items[span[1]:]
        if before.endswith(","):
            before = before[:-1]
        else:
            after = re.sub(r"\A\s*,", "", after)
            before = items[:span[0]]
        plan.put(before + after, *_ITEMS_JSON)
    icons = plan.text(*_ICONS)
    plan.put(re.sub(rf"^[ \t]*\[\s*{last.item}\s*\][^\n]*\n", "", icons,
                    flags=re.M), *_ICONS)
    plan.notes.append("A saved game that holds this machine will show an "
                      "item that no longer exists.")
    return plan


def apply_plan(plan: Plan, backup_folder: str) -> List[str]:
    """Write a plan: copy every file first (checked byte for byte), then
    write them all, and put every one back if any write fails."""
    kept = {}
    for path in plan.files:
        rel = os.path.relpath(path, plan._root)
        copy = os.path.join(backup_folder, rel)
        os.makedirs(os.path.dirname(copy), exist_ok=True)
        shutil.copyfile(path, copy)
        with open(path, "rb") as a, open(copy, "rb") as b:
            kept[path] = a.read()
            if b.read() != kept[path]:
                raise OSError(f"the backup copy of {rel} does not match")
    try:
        for path, text in plan.files.items():
            tt.write_source(path, text)
    except Exception:
        for path, data in kept.items():
            with open(path, "rb") as f:
                same = f.read() == data
            if not same:
                with open(path, "wb") as f:
                    f.write(data)
        raise
    return [os.path.relpath(p, plan._root).replace("\\", "/")
            for p in plan.files]
