# Project Plugins — Writing Your Own Editor

A **project plugin** is an editor page that belongs to one game project. It lives inside that project's own
folder, is versioned with it (commit it like any other file), and appears in PorySuite-Z only while that project
is open. PorySuite-Z never ships project plugins, never updates them, and never runs one until you approve it.

Use one when your hack has data of its own that no built-in editor knows about: a custom JSON table, a feature you
added to the engine, a list your scripts read.

---

## 1. Where a plugin lives

```
your_project/
  porysuite_plugins/
    map_notes/              one folder per plugin (any name)
      plugin.json           what it is (required)
      plugin.py             its code (the "entry", required)
      ...                   any other files it needs
```

A project without a `porysuite_plugins` folder looks exactly as it always did.

A complete, working example is in PorySuite-Z's `docs/examples/map_notes/`. It lists the project's maps
(`data/maps/PalletTown`, `data/maps/Route1`, …) and keeps a note for each in its own `notes.json`. Copy that folder
to `your_project/porysuite_plugins/map_notes/`, reopen the project, and approve it when asked.

---

## 2. plugin.json

```json
{
  "id": "example.map_notes",
  "name": "Map Notes",
  "version": "1.0.0",
  "api_version": 1,
  "entry": "plugin.py",
  "min_porysuite": "0.1.57b",
  "author": "You",
  "description": "Write a design note for each map."
}
```

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Unique id: letters, digits, `.`, `_`, `-`. Approval is remembered under it. |
| `name` | yes | Shown on the approval question and in Tools → Project Plugins. |
| `version` | yes | Your plugin's own version. |
| `api_version` | yes | The plugin contract it was written for. This PorySuite-Z supports **1**. |
| `entry` | no | The Python file with `register()`. Default `plugin.py`. Must be inside the plugin folder. |
| `min_porysuite` / `max_porysuite` | no | The PorySuite-Z versions it works with. Outside that range it is not loaded, and Tools → Project Plugins says why. |
| `author`, `description` | no | Shown to the user. |
| `uses_project_code` | no | Other project files your plugin imports, such as `["tools/check_my_data.py"]`. They become part of what the user approves (see 5). |

---

## 3. The code

The entry file defines one function, `register(ctx)`. It adds editor pages; it must not do slow work or touch
files.

```python
def register(ctx):
    ctx.add_editor("notes", "Map Notes",
                   lambda parent: MapNotesEditor(ctx, parent))
```

An editor is any `QWidget` (PyQt6) with three methods:

| Method | What it must do |
|---|---|
| `load()` | Read everything from disk and **drop every unsaved edit**, on screen too. Called once when the plugin loads and again on every F5. |
| `has_unsaved_changes()` | `True` while it holds edits that are not on disk. |
| `save()` | Write the edits. Return `True` on success. Returning `False` or raising means "not saved": the edits stay, the dirty marker stays, and Save All tells the user. |
| `shutdown()` *(optional)* | Release timers or files. Called when the plugin is unloaded. |

Call `ctx.set_dirty("notes", True)` whenever the user edits something, and `ctx.set_dirty("notes", False)` after a
successful `save()` or `load()`. That lights the amber dot on your toolbar button, and the window's
unsaved-changes prompt asks about your editor on close, F5 and project switches.

PorySuite-Z asks `has_unsaved_changes()` again after every `save()`. If your save returned `True` but the edits are
still there, the user is told it did not save. A save that quietly fails can never look like a success.

Inside the plugin folder, import your own modules **relatively**: `from . import my_model`. The folder is loaded as
a package of its own and is never put on Python's search path, so its file names cannot clash with PorySuite-Z's.

### What `ctx` gives you

| | |
|---|---|
| `ctx.project_dir`, `ctx.project_path(*parts)` | The open project. |
| `ctx.plugin_dir`, `ctx.plugin_path(*parts)` | Your plugin's own folder. A good place for your own data files. |
| `ctx.app_version`, `ctx.api_version` | The running PorySuite-Z and the contract version. |
| `ctx.add_editor(id, title, factory, icon="", tooltip="")` | Add a page. `icon` is a PNG path relative to your folder; without one, a lettered icon is drawn. Only from `register`. |
| `ctx.set_dirty(editor_id, dirty)` | Show or clear the unsaved marker. |
| `ctx.log(message)` | A line in the log panel and in `project_plugins.log`. |
| `ctx.notify_file_saved(path)` | Tell other editors a file was written. |
| `ctx.provide_constants(prefix, names)` | Offer constant names to EVENTide's pickers (see 4). |
| `ctx.add_command_action(macros, label, callback)` | Add an entry to EVENTide's command right-click menu for those macros (see 4a). Only from `register`. |
| `ctx.show_editor(editor_id)` | Bring one of your pages to the front (see 4a). |
| `ctx.open_script_location(path, line)` | Show a script line in EVENTide with its command selected (see 4a). |
| `ctx.load_game_font(key="Normal")` | The project's own in-game font, for previews (`measure`, `draw`, `render`). |
| `ctx.text_metrics()` | Pixel widths with the project's own charmap and glyph widths. |
| `ctx.constants_with_prefix(prefix)` | Every constant with that prefix EVENTide knows. |

Everything else in PorySuite-Z is internal and may change between versions. Only `ctx` is the contract; when it
changes in a way that would break plugins, `api_version` goes up.

---

## 4. New constants without a rebuild

If your editor creates something scripts refer to by a constant (say a new `MYFEATURE_` id that your build
generates into a header), EVENTide would normally only see it after the next build. Offer it straight away:

```python
ctx.provide_constants("MYFEATURE_", lambda: my_editor.saved_ids())
```

`names()` is called each time a picker for that prefix opens, so a new id is choosable the moment it exists. Names
the project's headers already define are not listed twice. Offer only ids that are **saved**: if an unsaved id
were used in a script and the edit then discarded, the build would fail.

---

## 4a. Moving between your editor and EVENTide

Three calls let your editor and EVENTide's scripts point at each other. None of them saves or reloads anything:
unsaved edits on both sides stay where they are.

**From your editor to a script line.** If your editor lists the script lines that use its data, make each one
open in EVENTide:

```python
ctx.open_script_location("data/maps/PalletTown/scripts.inc", 42)
```

EVENTide switches in, opens the map and the event that run that line, and selects the command. The path is
relative to the project (or absolute inside it); the line counts from 1. A line in a shared script under
`data/scripts/` opens on the first map that uses its label.

* The map already open in EVENTide is never reloaded, so its unsaved edits survive.
* Changing to another map asks EVENTide's usual unsaved-changes question first. If the user cancels, nothing
  changes, the call returns `False`, and the page they were on comes back.
* When the line cannot be shown (the file or line is gone, it is not a command, no event runs it), EVENTide says
  why and the call returns `False`. Lines move when scripts are edited, so check the line still says what you
  expect before calling, and read your references again if it does not.

**From an EVENTide command to your editor.** Register an entry for the macros your data belongs to, from
`register`:

```python
def register(ctx):
    editors = []
    ctx.add_editor("prizes", "Prizes", lambda parent: editors.append(PrizeEditor(ctx, parent)) or editors[-1])

    def label(command):                 # "" leaves the entry out for this command
        args = command["args"]
        return f"Show {args[0]} in Prizes" if args and args[0].startswith("ITEM_") else ""

    def show(command):
        if ctx.show_editor("prizes"):
            editors[0].select(command["args"][0])

    ctx.add_command_action(["giveitem", "finditem"], label, show)
```

The entry appears at the bottom of EVENTide's right-click menu, under its own entries, only on commands whose
macro you named. `command` is a dict:

| Key | Example |
|---|---|
| `macro` | `"giveitem"` |
| `args` | `["ITEM_POTION", "1"]` (split at commas) |
| `text` | `"ITEM_POTION, 1"` (as written) |
| `map` | `"PalletTown"` (the map open in EVENTide, or `""`) |

`ctx.show_editor(editor_id)` brings your page to the front and returns `True`; it returns `False` if you have no
such page or the user hid it in Settings → Tabs. Select the thing the command names, and nothing more: do not
reload your editor here.

Your entries are removed when the plugin unloads (F5, another project, closing, or the user stopping it in
Tools → Project Plugins). A project without plugins has none, so EVENTide's menu is exactly its own. An error in
your label function leaves the entry out; an error in your callback is logged, never shown as a crash.

These calls arrived after PorySuite-Z 0.1.57b without changing `api_version`. A plugin that must also run on
0.1.57b can test for them: `if hasattr(ctx, "add_command_action"): ...`.

---

## 5. Trust: nothing runs until the user says yes

A plugin is program code. Once running it can do anything PorySuite-Z can, including changing files. So:

* When a project with plugins opens, PorySuite-Z asks about each one it has not seen before: **Run It**,
  **Don't Run It** or **Ask Me Later**. Until the answer is Run It, not one line of the plugin runs.
* The answer is remembered **per project**, in PorySuite-Z's own data folder, never in the project (a project
  cannot approve itself).
* The answer is tied to a fingerprint of the plugin's Python files, its `plugin.json`, and any
  `uses_project_code` files. If any of them changes (a pull, a teammate's edit), the user is asked again. Data
  files the plugin writes for itself do not count, so saving in your editor never voids the approval.
* The question has a **"Don't ask again for this plugin, even after its code changes"** box. Ticked with Run
  It, the plugin runs every time that project opens without asking, whatever changes in its code. This is for
  a plugin the user maintains themselves. It is still per project, and a plugin that is declined is never
  covered.
* **Tools → Project Plugins** lists every plugin with its status (loaded, not approved, incompatible, invalid,
  failed) and the reason, and lets the user approve or stop each one. Its "Don't ask again" box turns that
  choice on or off later; pressing **Stop** also ends it.

---

## 6. When things go wrong

A broken plugin never takes PorySuite-Z down and never costs another editor its save:

* A `plugin.json` that cannot be read, or names a missing entry file: **invalid**, not loaded.
* An `api_version` or PorySuite-Z version outside the plugin's range: **incompatible**, not loaded, not even asked
  about.
* An error while importing, in `register`, in your factory or in the first `load()`: **failed**. Every page,
  command action, constant offer and module of that plugin is removed again; other plugins and editors are unaffected. The error
  is in the log panel, in `project_plugins.log`, and in Tools → Project Plugins.
* An error in `save()` or `has_unsaved_changes()`: that editor is reported as not saved and stays marked; Save All
  carries on with every other editor.

---

## 7. Lifecycle

| Moment | What happens |
|---|---|
| Project opens | Plugins are found and checked; approved ones are imported, `register` runs, each editor is built and `load()` is called. |
| Save All (Ctrl+S) | Every editor with unsaved changes is saved, then asked again. |
| F5 | Every plugin is unloaded and loaded again: editors re-read the disk, and plugins added, removed or changed since are picked up. |
| Close, Quit to Launcher | The unsaved-changes prompt includes plugin editors; after the window closes, every plugin is unloaded (`shutdown()` is called). |
| Another project opens | The old project's plugins are unloaded completely: pages, toolbar buttons, View menu entries, EVENTide command actions, constant offers and modules. |

PorySuite-Z updates replace PorySuite-Z's own files only. A project's `porysuite_plugins` folder is never touched,
and the approvals survive updates.

---

## 8. Checklist for a new plugin

1. Make `your_project/porysuite_plugins/<name>/` with `plugin.json` and `plugin.py`.
2. `register(ctx)` adds one editor per page.
3. The editor implements `load`, `has_unsaved_changes` and `save`, and calls `ctx.set_dirty`.
4. `load()` resets everything on screen, not only the data.
5. Dropdowns must not change on the mouse wheel while closed (subclass `QComboBox.wheelEvent`); text fields that
   reach the game show their limit.
6. Write only what your editor owns. Leave every other file of the project as it was.
7. Reopen the project, approve the plugin, and try Save All, F5 and closing with unsaved changes.
