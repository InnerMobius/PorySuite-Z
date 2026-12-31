"""Locate and patch entries of C designated-initializer tables in place.

The C writers used to regenerate whole table files from a JSON model, which
threw away everything the model does not hold: comments, #if blocks, extra
struct fields, entries the parser skipped. These helpers instead find each
``[KEY] = <value>,`` entry inside one table and let a writer replace, insert or
delete single entries; every other byte of the file is kept verbatim.

Pure text functions with no Qt or project dependencies.
"""

import re


def _c_skip_noncode(text: str, i: int) -> int:
    """If ``text[i]`` starts a comment, string/char literal or preprocessor
    line, return the index just past it; otherwise return ``i``."""
    n = len(text)
    if text.startswith("//", i):
        j = text.find("\n", i)
        return n if j < 0 else j
    if text.startswith("/*", i):
        j = text.find("*/", i + 2)
        return n if j < 0 else j + 2
    ch = text[i]
    if ch in "\"'":
        j = i + 1
        while j < n and text[j] != ch:
            j += 2 if text[j] == "\\" else 1
        return min(j + 1, n)
    if ch == "#":
        line_start = text.rfind("\n", 0, i) + 1
        if not text[line_start:i].strip():
            j = i
            while True:
                e = text.find("\n", j)
                if e < 0:
                    return n
                if text[e - 1] == "\\" or text[e - 2:e] == "\\\r":
                    j = e + 1
                    continue
                return e
    return i


def c_matching_brace(text: str, open_idx: int) -> int:
    """Index of the bracket matching the ``{``/``(``/``[`` at ``open_idx``
    (comments, strings and preprocessor lines are skipped). Raises ValueError
    when unbalanced."""
    depth = 0
    i = open_idx
    n = len(text)
    while i < n:
        j = _c_skip_noncode(text, i)
        if j != i:
            i = j
            continue
        ch = text[i]
        if ch in "{([":
            depth += 1
        elif ch in "})]":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise ValueError("unbalanced braces")


def c_table_body(text: str, header_pattern: str, *, allow_bare: bool = False):
    """Return ``(open_idx, close_idx)`` of the initializer braces of the table
    whose declaration matches ``header_pattern`` (regex), or None.

    With ``allow_bare`` a file that has no such declaration but holds
    ``[KEY] = ...`` entries at its top level (a bare entry list meant to be
    included inside a table) is treated as one body: ``(-1, len(text))``."""
    m = re.search(header_pattern, text)
    if not m:
        if allow_bare and c_designated_entries(text, (-1, len(text))):
            return -1, len(text)
        return None
    i = m.end()
    n = len(text)
    while i < n:
        j = _c_skip_noncode(text, i)
        if j != i:
            i = j
            continue
        if text[i] == "{":
            return i, c_matching_brace(text, i)
        if text[i] == ";":
            return None
        i += 1
    return None


_TRAILING_COMMENT = re.compile(r"(//[^\n]*|/\*.*?\*/)\Z", re.S)


def c_value_end(text: str, i: int) -> int:
    """Walk an initializer value starting at ``i`` (just after its ``=``).

    Returns the index just past its top-level comma. When the value has no
    comma (the last entry) returns the index just past its last code
    character before the enclosing closing bracket."""
    n = len(text)
    k = i
    while k < n:
        j = _c_skip_noncode(text, k)
        if j != k:
            k = j
            continue
        c = text[k]
        if c in "{([":
            k = c_matching_brace(text, k) + 1
            continue
        if c in "})]":
            break
        if c == ",":
            return k + 1
        k += 1
    seg = text[i:k]
    while True:
        seg = seg.rstrip()
        m = _TRAILING_COMMENT.search(seg)
        if not m:
            return i + len(seg)
        seg = seg[:m.start()]


def c_designated_entries(text: str, body: tuple[int, int]) -> list[dict]:
    """List the top-level ``[KEY] = value,`` entries of a table body.

    Each item is ``{"key", "start", "end"}``: ``start`` is the ``[`` and
    ``end`` is just past the entry's trailing comma (or its value when there
    is none). ``key`` is the bracket contents with whitespace collapsed.
    """
    open_idx, close_idx = body
    out: list[dict] = []
    i = open_idx + 1
    while i < close_idx:
        j = _c_skip_noncode(text, i)
        if j != i:
            i = j
            continue
        ch = text[i]
        if ch != "[":
            if ch in "{(":
                i = c_matching_brace(text, i) + 1
                continue
            i += 1
            continue
        start = i
        rb = c_matching_brace(text, i)
        key = " ".join(text[i + 1:rb].split())
        k = rb + 1
        while k < close_idx and text[k] != "=":
            k += 1
        end = c_value_end(text, k + 1)
        out.append({"key": key, "start": start, "end": end})
        i = max(end, k + 1)
    return out


def c_line_span(text: str, start: int, end: int) -> tuple[int, int]:
    """Widen ``[start, end)`` to whole lines when the span owns them: only
    whitespace before it, and only whitespace or a comment after it on its
    last line. Otherwise return the span unchanged."""
    ls = text.rfind("\n", 0, start) + 1
    le = text.find("\n", end)
    le = len(text) if le < 0 else le
    tail = text[end:le].strip()
    owns_tail = (not tail or tail.startswith("//")
                 or (tail.startswith("/*") and tail.endswith("*/")
                     and "*/" not in tail[2:-2]))
    if not text[ls:start].strip() and owns_tail:
        return ls, min(le + 1, len(text))
    return start, end


def c_find_indexed_entries(text: str, index_token: str) -> list[tuple[int, int]]:
    """Spans ``(start, end)`` of every ``[index_token] = value,`` entry in
    ``text`` (outside comments). Whitespace inside the brackets is flexible,
    so ``SPECIES_X - 1`` also matches ``[SPECIES_X-1]``."""
    parts = [re.escape(p) for p in index_token.split()]
    pat = re.compile(r"\[\s*" + r"\s*".join(parts) + r"\s*\]\s*=")
    out = []
    i = 0
    n = len(text)
    while i < n:
        j = _c_skip_noncode(text, i)
        if j != i:
            i = j
            continue
        if text[i] == "[":
            m = pat.match(text, i)
            if m:
                end = c_value_end(text, m.end())
                out.append((i, end))
                i = max(end, m.end())
                continue
        i += 1
    return out


def _c_newlines(chunk: str, nl: str) -> str:
    return chunk.replace("\r\n", "\n").replace("\n", nl)


def c_patch_table(text: str, header_pattern: str, *, replace: dict | None = None,
                  delete: set | None = None, append: list | None = None,
                  allow_bare: bool = False) -> str:
    """Patch one designated-initializer table in place.

    ``replace`` maps an existing entry key to its complete new text
    (``[KEY] = ...,``); ``delete`` names existing entries to remove;
    ``append`` lists new entry texts to add after the last entry. Every
    byte outside the touched entries is kept. Raises ValueError when the
    table cannot be found.
    """
    replace = replace or {}
    delete = delete or set()
    append = append or []
    body = c_table_body(text, header_pattern, allow_bare=allow_bare)
    if body is None:
        raise ValueError(f"table not found: {header_pattern}")
    nl = "\r\n" if "\r\n" in text else "\n"
    entries = c_designated_entries(text, body)
    edits: list[tuple[int, int, str]] = []
    for e in entries:
        if e["key"] in replace:
            edits.append((e["start"], e["end"], _c_newlines(replace[e["key"]], nl)))
        elif e["key"] in delete:
            s, t = c_line_span(text, e["start"], e["end"])
            edits.append((s, t, ""))
    if append:
        close_idx = body[1]
        if entries:
            last = entries[-1]
            ls = text.rfind("\n", 0, last["start"]) + 1
            indent = text[ls:last["start"]]
            if indent.strip():
                indent = "    "
            if (text[last["end"] - 1] != "," and last["key"] not in replace
                    and last["key"] not in delete):
                edits.append((last["end"], last["end"], ","))
        else:
            indent = "    "
        line_start = text.rfind("\n", 0, close_idx) + 1
        block = "".join(indent + _c_newlines(a, nl) + nl for a in append)
        if text[line_start:close_idx].strip():
            edits.append((close_idx, close_idx, nl + block))
        else:
            edits.append((line_start, line_start, block))
    for s, t, new in sorted(edits, key=lambda x: (x[0], x[1]), reverse=True):
        text = text[:s] + new + text[t:]
    return text


def c_struct_fields(text: str, open_idx: int, close_idx: int) -> dict:
    """Top-level ``.name = value,`` members between the braces at
    ``open_idx``/``close_idx``: ``{name: (start, value_start, value_end,
    end)}`` where ``start`` is the ``.``, ``value_start``/``value_end`` bound
    the value text and ``end`` is just past the trailing comma (if any)."""
    out = {}
    i = open_idx + 1
    pat = re.compile(r"\.\s*(\w+)\s*=\s*")
    while i < close_idx:
        j = _c_skip_noncode(text, i)
        if j != i:
            i = j
            continue
        ch = text[i]
        if ch in "{([":
            i = c_matching_brace(text, i) + 1
            continue
        if ch == ".":
            m = pat.match(text, i)
            if m:
                end = c_value_end(text, m.end())
                vend = end - 1 if text[end - 1] == "," else end
                vend = m.end() + len(text[m.end():vend].rstrip())
                out.setdefault(m.group(1), (i, m.end(), vend, end))
                i = max(end, m.end())
                continue
        i += 1
    return out


def _c_struct_spans(text: str) -> list[tuple[int, int]]:
    """Spans of the ``{...}`` elements of the list initializer *text*."""
    out = []
    i, close = 1, c_matching_brace(text, 0)
    while i < close:
        j = _c_skip_noncode(text, i)
        if j == i and text[i] == "{":
            j = c_matching_brace(text, i) + 1
            out.append((i, j))
        i = max(j, i + 1)
    return out


def _c_merge_struct_list(old: str, new: str) -> str:
    """*new* written over *old*, both ``{ {.a = 1}, {.b = 2} }``: an element
    that says the same keeps its bytes, and comments between and inside the
    elements stay. Any other kind of value is simply *new*."""
    if not (old.startswith("{") and new.startswith("{")):
        return new
    olds, news = _c_struct_spans(old), _c_struct_spans(new)

    def members(text, span):
        fields = c_struct_fields(text, span[0], span[1] - 1)
        return {n: " ".join(text[f[1]:f[2]].split()) for n, f in fields.items()}

    was, now = [members(old, s) for s in olds], [members(new, s) for s in news]
    if not olds or not news or not all(was) or not all(now):
        return new
    edits = []
    for (s, e), a, b, (ns, ne) in zip(olds, was, now, news):
        if a == b:
            continue
        if "//" in old[s:e] or "/*" in old[s:e]:
            head = "[_] = "
            changed = {n: v for n, v in b.items() if a.get(n) != v}
            text = c_patch_struct(head + old[s:e], changed, set(a) - set(b))[len(head):]
        else:
            text = new[ns:ne]
        edits.append((s, e, text))
    for s, e in olds[len(news):]:
        if old[e:e + 1] == ",":
            e += 1
        edits.append((*c_line_span(old, s, e), ""))
    if len(news) > len(olds):
        s, e = olds[-1]
        line = old.rfind("\n", 0, s) + 1
        gap = old[line - 1:s] if line and not old[line:s].strip() else " "
        more = ("," + gap).join(new[a:b] for a, b in news[len(olds):])
        edits.append((e, e, "," + gap + more))
    for s, e, text in sorted(edits, key=lambda x: (x[0], x[1]), reverse=True):
        old = old[:s] + text + old[e:]
    return old


def c_patch_struct(entry: str, set_fields: dict, drop=()) -> str:
    """Patch the struct initializer inside one table entry text
    (``[KEY] = { ... },``): values in ``set_fields`` replace the existing
    member values (or are added before the closing brace), members named in
    ``drop`` are removed. Everything else - other members, comments,
    preprocessor lines, layout - is kept."""
    eq = entry.index("=")
    open_idx = entry.index("{", eq)
    close_idx = c_matching_brace(entry, open_idx)
    fields = c_struct_fields(entry, open_idx, close_idx)
    nl = "\r\n" if "\r\n" in entry else "\n"
    edits = []
    for name, value in set_fields.items():
        if name in fields:
            _s, vs, ve, _e = fields[name]
            if entry[vs:ve] != str(value):
                value = _c_merge_struct_list(entry[vs:ve], str(value))
                edits.append((vs, ve, _c_newlines(value, nl)))
    for name in drop:
        if name in fields and name not in set_fields:
            s, e = c_line_span(entry, fields[name][0], fields[name][3])
            edits.append((s, e, ""))
    missing = [n for n in set_fields if n not in fields]
    if missing:
        if fields:
            first = min(f[0] for f in fields.values())
            ls = entry.rfind("\n", 0, first) + 1
            indent = entry[ls:first] if not entry[ls:first].strip() else "        "
            kept = [f for n, f in fields.items()
                    if n not in drop or n in set_fields]
            if kept:
                last = max(kept, key=lambda f: f[0])
                if entry[last[3] - 1] != ",":
                    # the value edit (if any) ends at last[2]; add the comma
                    # after it so the two edits never overlap
                    edits.append((last[3], last[3], ","))
        else:
            indent = "        "
        line_start = entry.rfind("\n", 0, close_idx) + 1
        block = "".join(
            f"{indent}.{n} = {_c_newlines(str(set_fields[n]), nl)},{nl}" for n in missing)
        if entry[line_start:close_idx].strip():
            edits.append((close_idx, close_idx, nl + block))
        else:
            edits.append((line_start, line_start, block))
    for s, e, new in sorted(edits, key=lambda x: (x[0], x[1]), reverse=True):
        entry = entry[:s] + new + entry[e:]
    return entry
