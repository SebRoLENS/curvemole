# Creating and managing CurveMole plugins

Plugins add features to CurveMole. They do not replace built-in commands, exporters,
solvers or functions through the supported API. Every contribution has its plugin's own symbol (for example ◆, ● or ▲) in its
menu or selector and identifies its providing plugin in the tooltip.
Executable Python plugins are different from safe custom-function/formula JSON files.

To write a plugin with an AI assistant, attach the self-contained
[plugin API audit](ai-plugin-audit.md) to the conversation. It condenses this
guide and the implemented host contract for API 1.

## Citing CurveMole in analyses that use plugins

Cite the **exact CurveMole host version** in your bibliography and state its
version with [RRID:SCR_029214](https://scicrunch.org/resolver/RRID:SCR_029214) in the
methods. The [citation guide](citing.md) provides the reference and methods sentence.
Use the [Concept DOI](https://doi.org/10.5281/zenodo.22113854) only for a general
reference to the project; it can resolve to a beta.

Identify the plugin and its version, follow its author's citation instructions,
and cite scientific papers about its methods separately.

## Updates inside CurveMole

CurveMole checks at startup and hourly for updates to **loaded plugins only**, using
its validated Community Plugins catalog. The **Plugins** status badge follows the
application's colours: green when current, yellow for bug fixes, red for feature or
major updates. An available version is announced once. Open the badge or
**File > Plugin Manager > Plugin updates…** to check again and choose **Update selected**.
**Help > Check for updates** checks the application and loaded plugins.

Updating downloads and trusts the selected versions. CurveMole verifies the archive
against the catalog and checks plugin identity and API compatibility before switching
the saved installation. An update that requests different
[permissions](#permissions) is shown for review before it is trusted. Save your project and reopen CurveMole to activate updates.
Current panels, fits and folder monitoring continue with the running version until
then. Updates replace the plugin's files in its existing user-selected folder,
including its README/manual, while retaining unrelated user files. Obsolete files
tracked as part of the previous update and old bytecode caches are removed.
If the folder is protected or shared by several plugins, CurveMole asks you to
choose another permanent storage folder. Cancelling keeps the previous installation.
Only the installation register is kept internally; plugin code is retained in a
user-selected location. The saved updated version remains selected when a plugin is
disabled, the application is closed and the plugin is enabled again, even if a
scan also finds an older copy elsewhere. Project settings are preserved.

Unloaded or disabled plugins are not checked or installed. Plugins absent from the
community catalog, package entry points and nonstandard versions are reported as
having no automatic update source. Incompatible updates require updating CurveMole
first. Failed or interrupted downloads leave the previous installation in place.

## Install, enable, disable and remove

**Help > Plugin help** lists the manuals of active plugins. CurveMole opens these,
Quick Start and its user manual in an internal Markdown reader with search, zoom,
and Back/Forward navigation. Local Markdown links stay in the reader; web links
open in your browser. Plugin documentation can use `README.md`, `manual.md`,
`help.md`, or Markdown files in a `docs` subfolder beside the plugin manifest.

For validated community plugins, open **File > Plugin Manager > Browse validated
plugins…**. CurveMole downloads the online catalog, shows every validated plugin
with its version and description, and installs only the entries you select. Choose
an existing permanent storage folder first; CurveMole remembers it for later
downloads. The catalog starts with the folder currently selected in Plugin Manager.
Plugins are retained below that folder as `<category>/<plugin>/`; an empty path or
CurveMole's internal storage cannot be used. The confirmed destination applies to
the whole download batch. Archives are size-limited, path-checked and verified against the catalog
SHA-256 before loading. Installing only main-developer plugins from the official
catalog proceeds on **Install selected**. A selection containing a community
plugin asks for permission to execute its Python code. Already installed plugins are shown but cannot be installed
twice; update them through **Plugin updates…**.

To install a private or locally developed plugin instead:

1. Keep the plugin's `.curvemole-plugin.json` manifest and its Python module together
   in a permanent directory. Review the source and install any dependencies in the
   Python environment running CurveMole. The manager does not download dependencies.
2. Open **File > Plugin Manager**, **Choose folder**, then **Scan**.
3. Select the plugin and inspect its identifier, version, API, licence, source and
   requested permissions (see [Trust model and permissions](#trust-model-and-permissions)).
4. Choose **Review and trust selected plugin…** and approve execution. Contributions
   appear after closing the manager. Enabled plugins load automatically next time,
   independently of the project you open.
5. **Disable** unloads its registrations and keeps the installation for later use.
   **Remove** also forgets the installation and trust decision. Neither deletes your
   source files. Scanning that directory can still show the plugin as available.
   Choose the trust/load button to enable it again. Removing an online plugin also
   leaves its downloaded folder in the storage location you selected.

Before disabling a plugin whose functions are used in the current project, remove
those components or switch to an empty project. Existing plugin data in saved
projects is retained. Manager changes are unavailable while a fit/task is running.

The application configuration directory (reported by Python's
`platformdirs.user_config_path("CurveMole")`) contains `plugins/installed.json`.
This stores manifest paths and enabled state, not a copy of the module. Moving or
changing the local manifest/module requires review again. Keep helper files and
external dependencies under your own version control: the fingerprint covers the
manifest, the main module, the local modules it imports and the manifest's `files`, not
packages installed elsewhere. Legacy Python package
entry points in `curvemole.functions` remain discoverable; their version is checked.

## Trust model and permissions

### Who decides and what trust grants

A plugin is Python code. CurveMole never runs it until **you** trust it: per plugin,
in **Review and trust selected plugin…**, in **Browse validated plugins…** (community
entries ask before installing), or with `--trust-plugin` for an unattended workflow.
CurveMole reads the manifest first and shows its identifier, version, API, licence,
source and the **permissions** it requests, so you can decide before any code runs.

Trust applies to one plugin **and its source fingerprint**. The fingerprint covers
the manifest, the module, its local helper modules and the files listed in `files`.
Changing any of them, including the manifest's `permissions`, disables automatic
loading with "Plugin source changed; review and trust it again." An update that
requests different permissions also requires your review before it runs.
Modules imported from the plugin folder run exactly the fingerprinted source, never
cached bytecode; a module file that is not part of the fingerprint (a compiled
extension next to a flat plugin, a helper added later) is refused at import. Declare
compiled extensions you ship in `files` so they are fingerprinted.

Trusting a plugin lets it run inside CurveMole's process whenever it is enabled:
at start-up, from its menu entries, panels, solvers, hooks and import processors.
What its code may do to the rest of your computer depends on its permissions.

Before trusting, check:

1. **Origin.** Main-developer and validated community plugins come from the
   official catalog, verified by SHA-256. Do not trust a plugin because its
   identifier resembles a known package.
2. **Requested permissions.** They should match what the plugin claims to do. An
   exporter needs none; a plugin that downloads reference data needs `network`.
   Be cautious with legacy plugins that declare nothing (see below).
3. **Source.** Read the module, especially code that uses the network, starts
   programs, writes files or loads native libraries.
4. **Dependencies.** Imported packages outside the plugin folder are part of your
   Python environment; they are not fingerprinted.

Community validation proves that tests pass on clean machines; it is not a proof
of absence of bugs or malicious code.

### Permissions

A manifest declares the operating-system resources its code needs:

```json
{
  "identifier": "org.example.reference-lines",
  "version": "1.0.0",
  "api_compatibility": "1",
  "licence": "MIT",
  "capabilities": ["plot_layers"],
  "module": "reference_lines.py",
  "permissions": ["network"]
}
```

| Permission | Covers |
| --- | --- |
| `network` | Connecting, binding, sending and resolving host names (`socket`, `urllib`, `http.client`, `requests`...). |
| `subprocess` | Starting other programs: `subprocess`, `os.system`, `os.exec*`, `os.spawn*`, `os.posix_spawn`, `os.fork`, `os.startfile`, `pty.spawn`. Also sending signals to processes (`os.kill`, `signal.pidfd_send_signal`, `Popen.terminate`...). |
| `write_files` | Creating, changing or deleting files and folders anywhere: opening for writing, appending or truncating, `os.remove`, `os.rename`, `os.mkdir`, `os.rmdir`, `shutil.rmtree`, `chmod`, links and similar, also with `dir_fd`; writing to the Windows registry with `winreg`. |
| `native_code` | Loading native libraries with `ctypes` (`ctypes.CDLL`, `cdll.LoadLibrary`...). |

Always allowed, with or without permissions:

- reading files and listing folders;
- writing inside the system temporary folder (`tempfile.gettempdir()`, including
  `tempfile.TemporaryDirectory`) and to `os.devnull`;
- writing the files you chose for the plugin, such as an exporter's `context.path`;
- everything done through CurveMole's own APIs and `context.services` (for example
  `import_files`). These run with CurveMole's rights, not the plugin's;
- computation with NumPy, SciPy and the other bundled packages.

`"permissions": []` declares that the plugin needs none of them. This is the right
value for most fitting functions, solvers, analyses, transformations, exporters,
panels and plot layers. Declare only what the plugin actually does, and explain
each permission in its README. Typical choices:

- read files with Python, write only the exported path, or use the temporary folder:
  `[]`;
- save a cache or settings file in a `platformdirs` user folder: `["write_files"]`
  (prefer `context.data`, which needs no permission);
- download reference tables: `["network"]`;
- call an external instrument program: `["subprocess"]`.

Checks apply while the plugin's code runs: importing its module, `register(api)` and
every callback CurveMole calls (menu commands, panels created by it, plot layers,
hooks, fit solvers, model functions and import processors). Importing a package for
the first time inside the plugin also runs that package's import code under these
checks. If a library writes a cache or loads a library with `ctypes` on first import,
declare the corresponding permission or import it in a way that does not need one.

An undeclared operation raises an error and, like any other callback failure,
disables the plugin with a message naming the missing permission:

```text
Plugin org.example.reference-lines failed and was disabled: Plugin
'org.example.reference-lines' tried to use the network without declaring the
'network' permission in its manifest.
```

Add the permission to the manifest only if the operation is intended, then review
and trust the plugin again.

**Legacy plugins.** A manifest without the `permissions` key, and Python
entry-point plugins, run unrestricted, as in earlier versions. The trust prompt and
Plugin Manager warn about them. New plugins should always declare `permissions`,
even when empty. Unknown permission names or a value that is not a list of names
make the manifest invalid.

### Isolation options evaluated

Issue #127 compared these options:

- **Separate process per plugin.** This would contain crashes and could be combined
  with operating-system restrictions. It is not used now: model functions and solvers
  are called thousands of times per fit with NumPy arrays, so inter-process calls
  would slow fitting considerably; panels, plot sessions and plot layers need live Qt
  objects in the GUI process; and the plugin API would change for every plugin. An
  optional out-of-process mode for compute-only plugins remains possible later.
- **Restricted API surface.** Already applied: plugins receive the `PluginAPI` and
  `PluginContext` facades and detached project snapshots, never the main window, and
  edits are committed by CurveMole. Python cannot hide modules from code in the same
  process, so this limits mistakes, not deliberate access.
- **Operating-system sandboxes** (seccomp, AppContainer, the macOS sandbox) apply to
  a whole process. Used in CurveMole's process, they would restrict CurveMole itself,
  including opening and saving your files.
- **Declared permissions with prompts** (chosen). Permissions are shown at trust
  time, are part of the fingerprint, and are enforced in-process with a Python audit
  hook (PEP 578) while plugin code runs.

### Limitations

Permissions are a **guard rail** that catches mistakes and undeclared behaviour of
code you have reviewed. **They are not a security boundary**, and a trusted plugin
must still be trusted:

- Code in the same Python process can deliberately bypass audit hooks, for example
  through already-imported native modules or by modifying CurveMole's internals.
- Outside hosted callbacks (Qt slots, timers and threads of the plugin), the
  innermost plugin or CurveMole code on the call stack decides which rights apply.
  A CurveMole function called directly by plugin code therefore runs with
  CurveMole's rights, and a thread whose target is library code, or code created
  with `exec`, is not attributed to the plugin. Programs started by the plugin
  (with the `subprocess` permission) are not checked.
- A refusal is a `PermissionError`: plugin code that catches it keeps running, and
  a refusal outside a hosted callback (for example in a slot) fails that operation
  without disabling the plugin.
- Python reports some operations incompletely. `os.mkfifo` and `os.mknod` are not
  reported at all, and `os.open` with `dir_fd` is judged as if its relative path
  started in the current folder. Other operations with `dir_fd` are checked at their
  real location, and refused when the system cannot tell it.
- A path is checked just before it is used. Code that swaps a folder for a link at
  that moment can redirect the operation.
- Operations performed by native code, including Qt classes such as `QSettings`
  and `QFile` and C extensions writing files themselves, are not audited.
- Reading files, including private ones, is always possible.
- Native crashes, infinite loops and excessive memory use are not prevented; crash
  recovery (below) handles their consequences.

### Several CurveMole sessions

Independent desktop sessions share one list of trusted plugins. Each session adds its
own changes to the current list, so a plugin removed or disabled in one session is not
trusted again by another. If you enable, update, disable or remove a plugin, your choice
applies even if another session changed that plugin before. A plugin already running in the other session keeps running
until that session closes or disables it.

### Recovery after failures

A Python exception in a hosted callback disables its owner for future calls and
restarts, and identifies it in the error. Failed registration rolls back everything
registered by that plugin. `SystemExit` is also contained at these boundaries.
Fit cancellation is not treated as a broken plugin.

To report input your command cannot use (a wrong file, no suitable spectrum), raise
`curvemole.core.errors.DataValidationError` with a clear message. Since CurveMole
1.7.2 the host shows the message, changes nothing and leaves the plugin enabled;
earlier versions disable the plugin. This does not apply to model functions and
fit solvers.

A session marker remains after a crash or forced termination. On the next launch,
CurveMole disables all persisted plugins before importing their code, displays a
recovery explanation and lets you review them in **File > Plugin Manager**. Re-enable
one at a time. A normal window close removes the marker. A still-running second
CurveMole process is not treated as a crashed session. Callbacks connected directly
by a custom Qt panel are outside the hosted boundaries.

For a manual safe start, set `CURVEMOLE_DISABLE_PLUGINS=1` before launching CurveMole.
This skips automatic loading without deleting the installation list.

Frozen desktop builds include CurveMole's dependencies; arbitrary third-party
packages are not installed by copying a plugin. Use a Python installation of
CurveMole when your plugin requires extra packages.

## Minimal plugin

Create two files in one directory:

`my_tools.curvemole-plugin.json`:

```json
{
  "identifier": "org.example.my-tools",
  "version": "1.0.0",
  "api_compatibility": "1",
  "licence": "MIT",
  "capabilities": ["exporters"],
  "module": "my_tools.py",
  "permissions": []
}
```

`my_tools.py`:

```python
import numpy as np


def export_csv(context):
    curve = context.project.dataset.curve(context.active_curve_id)
    np.savetxt(context.path, np.column_stack([curve.x, curve.y]),
               delimiter=",", header="x,y", comments="")
    return f"Exported {curve.name}"


def register(api):
    api.add("exporters", "csv", "My CSV export", export_csv,
            description="Active spectrum, comma-separated x/y with header")
```

`api_compatibility` is the plugin API version the plugin was written for, as
`"MAJOR"` or `"MAJOR.MINOR"`. CurveMole loads the plugin when the major version
matches its own (`curvemole.plugin_api.PLUGIN_API_VERSION`) and the plugin does not
require a newer minor version; `curvemole.plugin_api.is_compatible()` applies the
same rule. A plugin module is registered in `sys.modules` under
`curvemole_plugin_<identifier>`, so `dataclasses`, `pickle` and typing helpers that
look modules up by name work normally. Import plugin-facing objects (`PluginAPI`,
`Contribution`, `KINDS`) from `curvemole.plugin_api`; helpers such as
`curvemole.core.uncertainty.sample_residual_blocks` (moving-block resampling) are
public. Contributions are stored in the loading `PluginManager`'s
`extensions` registry; pass it to `Fitter(extensions=...)` when a script loads
plugins in its own manager (the desktop application does this automatically).

This adds **File > Plugins: Exporters > ◆ My CSV export**. CurveMole asks for a destination;
the built-in export commands remain available. The callback owns the external file
write; use a temporary file followed by atomic replacement if partial output would
be a problem. File writes cannot be undone by CurveMole's Undo.
`"permissions": []` is enough: the destination chosen by the user may always be
written, so the exporter needs no `write_files` permission. This includes a temporary
file next to the destination for an atomic replacement, if its name is the chosen name
followed by `.` or `~` (`results.csv.tmp` for `results.csv`); any other name in that
folder needs `write_files`. See
[Permissions](#permissions) before adding network, program or other file access.

## Registration API

`register(api)` runs once per load. Do registration here, not calculations or dialogs.
`api.version` is the API version of the running CurveMole, now `"1.4"` (compare its parts
as numbers, not the whole string); `api.identifier` is the manifest identifier.

`api.add(kind, local_id, label, callback, description="...")` returns an identifier
`<plugin identifier>:<local_id>`. Local IDs must be unique across a plugin's kinds.
Duplicate IDs are rejected. The manifest capabilities describe the extension; they
are not operating-system permissions, which are declared in `permissions` (see
[Permissions](#permissions)). New optional extension kinds retain API 1
compatibility with existing function plugins.

| Kind | Visible location | Callback contract |
| --- | --- | --- |
| `exporters` | File / plugin Exporters | `callback(context)`; `context.path` is the chosen destination |
| `importers` | File / plugin Importers | `callback(context)`; chosen input in `context.path`; add curves/series to snapshot |
| `transformations` | Data / plugin Transformations | `callback(context)`; edit the snapshot |
| `analysis` | Tools / plugin Analysis | `callback(context)`; return text for a result window |
| `actions` | Tools / plugin Actions | `callback(context)`; edit the snapshot |
| `workflows` | Tools / plugin Workflows | `callback(context)`; perform multiple changes on the snapshot |
| `panels` | View / plugin Panels | `callback(context)` returns a new `PySide6.QtWidgets.QWidget` |
| `plot_layers` | View / plugin Plot Layers | `callback(context)` returns a list of `{x, y, colour}` lines |
| `fit_solvers` | Fit dialog / Solver | `callback(request)` returns a solver result described below |
| `hooks` | No command; notification only | `callback(event, context)` |

Menus with no contributions are hidden. Plot lines must have finite, matching 1D
arrays. They are excluded from automatic view bounds, and cleared on the next plot
refresh; invoke the command again to redraw. Panel widgets are hosted in dockable
panels of the main window and closed when their plugin is removed. Panel snapshots do not track later
project changes; reconnecting arbitrary internal Qt methods is outside this API.

### Project context and safe edits

Callbacks receive a detached snapshot of the current project, not the main window.
Its data is captured at invocation and expanded on first access to
`context.project`. Keeping a context does not require a second expanded project
in RAM. Compressed snapshot buffers and Undo states are process-local;
project archives never contain them.

- `context.project`: a `curvemole.core.project.Project` snapshot.
- `context.project_id`: project identity without expanding the snapshot
  (feature-detect on older hosts).
- `context.active_curve_id`: active spectrum ID, or `None` in an empty project.
- `context.selected_curve_ids`: tuple of selected spectrum IDs.
- `context.path`: import/export path, otherwise `None`.
- `context.owner`: providing plugin identifier.
- `context.data`: JSON-compatible dictionary owned by this plugin, stored inside
  the project's `ui_state["plugin_data"]`. It survives saving, reopening and removal
  of the plugin; other plugins' keys should not be touched.

Importers, transformations, actions and workflows commit their snapshot on successful
return as one Undo step. Exceptions discard the snapshot. Read-only projects cannot
run these commands. Changed data should invalidate associated fit results; the host
conservatively invalidates all curves for these general commands. Returning from an
analysis, exporter, panel, plot layer or hook does **not** commit snapshot changes.
Persist annotations/settings from a mutating command, using `context.data`.

Check for empty projects and selections before accessing a curve. Use standard
`Project.add_curve`, `add_series` and model APIs; do not change raw data into an
invalid shape. Host callbacks run on the GUI thread except fit solvers: keep menu
callbacks short. Long computations should currently be implemented as fit solvers
when appropriate; there is no general background-job API in this version.

### Adding a fitting algorithm

```python
from scipy.optimize import least_squares


def solve(request):
    request.cancellation.raise_if_cancelled()
    return least_squares(
        request.residual, request.initial,
        jac=request.jacobian, bounds=request.bounds,
        max_nfev=request.settings.max_nfev,
        loss=request.settings.loss,
    )


def register(api):
    api.add("fit_solvers", "my_solver", "My solver", solve)
```

The request provides `initial` (free-parameter vector), `bounds` (lower/upper arrays),
`residual(vector)`, `jacobian(vector)`, a copied `FitSettings`, and `cancellation`.
Use the supplied residual to retain masks, weights and linked/fixed parameters,
and to report progress and check cancellation. Check `raise_if_cancelled()` in any
long loop that does not call the residual. GUI widgets must not be accessed here.

Return an object with `x`, `success`, `status`, `message`, and non-negative integer
`nfev`. A SciPy `OptimizeResult` supplies these. The host validates the vector and
bounds and recomputes residual/Jacobian, covariance and standard fit statistics.
It does not run the built-in optimizer after your solver. The algorithm must respect
the requested evaluation budget and document any settings it cannot honour.
The same solver is usable in independent, sequential and global fits.

### Adding model functions

Existing `register(registry)` function plugins can keep using
`registry.register(FunctionDefinition(...))`: the argument is now an additive facade.
Reading or replacing the global registry is not part of this contract.

```python
from curvemole.core.functions import formula_definition


def register(api):
    api.register(formula_definition(
        "org.example.my-tools.line", "Laboratory line", "slope*x + offset",
        defaults={"slope": 1.0, "offset": 0.0},
    ))
```

Since plugin API 1.1, `FunctionDefinition` accepts optional fields that place a
function in the categorised function picker and explain it there. All are keyword
arguments with defaults, so plugins written for API 1 keep working; declare
`"api_compatibility": "1.1"` only if you rely on them.

```python
from curvemole.core.functions import FunctionDefinition, ParameterSpec
from curvemole.core.method_docs import MethodDoc

api.register(FunctionDefinition(
    "org.example.my-tools.edge", "Lab edge", "generic", evaluate,
    (ParameterSpec("amplitude", 1.0), ParameterSpec("center", 0.0)),
    category="Steps & edges",          # see curvemole.core.function_catalog.CATEGORIES
    keywords=("xas", "edge"),         # search aliases
    doc=MethodDoc("Lab edge", "Instrument-specific absorption edge.",
                  good_for=["Our beamline's edge scans"], avoid_when=["Other instruments"],
                  parameters={"amplitude": "Edge jump.", "center": "Edge position."}),
    peak_estimator=None,               # peaks: (position, height, fwhm) -> parameter dict
))
```

Functions without a category (or with an unknown one) appear under **Custom &
plugins**; without a `doc`, the picker shows the description. Formula functions may
also put `"category"` and `"keywords"` in their custom metadata. A
`FunctionOptionSpec` can declare `from_data(x, y)` to pre-fill an option from the
active curve when the function is added in the GUI.

GUI code can add pseudo-entries to the picker that run an action instead of adding
a function, with `curvemole.gui.function_picker.register_picker_action(category,
identifier, label, doc, callback)`; `callback` receives the main window.

Use a namespaced function identifier. Functions receive their plugin's symbol in their
display names. Registering an existing identifier or passing `replace=True` fails,
with no changes to built-ins. Custom function JSON import/export remains separate.

### Hooks and project data

Hooks receive `startup`, `project_refreshed`, and `shutdown`. Refresh notifications
can be frequent. They are observations on snapshots: no implicit mutation of normal
application operations. A failing hook is quarantined and logged. For example,
register `api.add("hooks", "events", "Project events", on_event)` with
`def on_event(event, context): ...`.

### Translations

Plugins can ship translations in the same formats as CurveMole (see
[translations.md](translations.md)). Choose a prefix/domain unique to your plugin
and keep the files next to it:

```text
my_plugin/
  my_plugin.py
  translations/my_plugin_it.ts        # Qt strings: self.tr("…") in your widgets
  locale/it/LC_MESSAGES/my_plugin.po  # other messages: gettext
```

```python
from pathlib import Path

from curvemole.plugin_api import current_language, load_catalog

HERE = Path(__file__).resolve().parent
_catalog = load_catalog(HERE / "locale", "my_plugin", current_language())
_ = _catalog.gettext if _catalog else (lambda text: text)


def register(api):
    try:  # desktop only: translate the plugin's Qt widgets
        from curvemole.plugin_api import install_qt_translations
        install_qt_translations(HERE / "translations", "my_plugin")
    except ImportError:
        pass
    api.add("actions", "smooth", _("Smooth spectrum"), run)
```

Since plugin API 1.3, `context.services` also offers `import_files(...)` (CurveMole's
import engine, one Undo step) and `apply_x_formula(...)` (a replayable calculator formula
on X for several spectra), and several plugins can run folder-import sessions at once.
Declare `"api_compatibility": "1.3"` if you rely on them: older CurveMole versions then
refuse to load the plugin, and **Browse validated plugins…** shows "Update CurveMole
first" instead of installing it. `api_compatibility` is therefore the minimum-host
mechanism: it names a plugin API level, not an application version, so it keeps working
whichever version number the next stable release gets. Alternatively keep `"1"` and
feature-detect with `hasattr`, as the SPE Manager does.

### Numbers typed by the user or read from files

Do not parse numbers with `float(text.replace(",", "."))` and do not use
`QDoubleValidator` or a plain `QDoubleSpinBox`: Qt drops the characters its locale does
not allow, so `532,1` becomes 5321. Since plugin API 1.4 `curvemole.plugin_api` offers
CurveMole's own rules:

| Name | Use |
| --- | --- |
| `parse_number(text, suffix="", allow_infinite=False)` | One number: `1.5`, `1,5`, `1e-3`, `−4,5`, `1 234,5`; `suffix="nm"` also allows `532,1 nm` |
| `parse_integer(text, suffix="")` | One whole number |
| `parse_numbers(text)`, `format_numbers(values)` | A list, written `0.5; 1; 2.25` |
| `parse_quantity(text)` | `"532,1 nm"` → `(532.1, "nm")` |
| `parse_column(cells, decimal=".")` | A file column: `.values`, `.decimal`, and `.ambiguous` when the user should be warned |
| `NumberSpinBox`, `IntegerSpinBox` | Replacements for `QDoubleSpinBox` and `QSpinBox` (desktop only) |
| `numbers_accepted(dialog)` | Call it first in `accept()`; it reports a refused number and returns `False` |

Partial or ambiguous text (`1,234` may be 1.234 or 1234) raises `NumberFormatError`, a
`ValueError` whose message can be shown to the user. A `QLineEdit` read with
`parse_number` needs no validator.

Declare `"api_compatibility": "1.4"` if you rely on these names. A plugin that must also
run on older versions keeps `"1"` and carries a small, strict fallback:

```python
try:
    from curvemole.plugin_api import parse_number
except ImportError:  # CurveMole older than 1.7.2
    import re

    def parse_number(text, *, suffix="", **_options):
        body = str(text).strip().replace("\u2212", "-").removesuffix(suffix.strip()).strip()
        if not re.fullmatch(r"[+-]?(\d+([.,]\d*)?|[.,]\d+)([eE][+-]?\d+)?", body, re.ASCII):
            raise ValueError(f"'{text}' is not a number.")
        if re.fullmatch(r"[+-]?[1-9]\d{0,2},\d{3}", body):
            raise ValueError(f"'{text}' is ambiguous: write {body.replace(',', '.')} or {body.replace(',', '')}.")
        return float(body.replace(",", "."))
```

`current_language()` is the interface language CurveMole resolved at start-up
(`"en"` when untranslated); `load_catalog` accepts `.po` or compiled `.mo` files
and falls back from a regional variant to its base language.
`install_qt_translations(directory, prefix)` loads `<prefix>_<lang>.qm` or `.ts`.
Texts that CurveMole or Qt already translate keep their translation, and disabling
or removing the plugin removes its catalog.
These functions exist since plugin API 1.2; declare `"api_compatibility": "1.2"`
if you rely on them.
Write whole sentences with named placeholders and translate them before
formatting (`_("Removed {count} spikes").format(count=n)`). Generate the files
with any gettext/Qt tool.

The plugins in `custom_plugins/` use gettext only (no `.ts` file), so each one is
a single Weblate component. Each module defines `_()`, `N_()` and `ngettext()`
helpers that load `locale/<folder>/…` through `load_catalog` when the host
offers plugin API 1.2 and fall back to English otherwise, so `api_compatibility`
can stay `"1"` (see `cosmic_ray_removal.py`). Their manifests list
`"files": ["locale"]` so the catalogs are part of the plugin's fingerprint.
Values stored in project metadata stay English: they are marked with `N_()`
where defined and shown with `_()`. After changing a plugin's strings run

```bash
python scripts/update_plugin_translations.py          # all plugins with a locale/ folder
python scripts/update_plugin_translations.py --language de   # start a language
```

which regenerates `locale/<folder>.pot` and merges every `.po` file;
`tests/test_translations.py` fails when a plugin catalog is stale.

## Runnable examples and testing

The repository's `examples/plugins/lab_tools.py` and adjacent manifest demonstrate
all extension kinds without additional dependencies. Copy both to a permanent
folder and install through the manager. For a packaged/offline installation, the
minimal examples above can also be copied directly from this guide.

Before distributing your plugin, test:

1. An empty project, one spectrum, several series, and masked spectra.
2. Loading twice, disabling, enabling, removing, and restarting.
3. A deliberate exception during registration and during an action: no partial
   registration or project edit should remain.
4. A controlled forced termination in a disposable session, then a safe restart.
5. Undo/Redo and project save/reopen, including reopening without the plugin.
6. Solver cancellation, fixed/linked parameters, bounds, early convergence, and
   sequential/global fitting when providing an algorithm.
7. Light/dark themes, clear labels, and no modification of built-in entries.

This is an extensible additive interface, not a promise that arbitrary internal
methods are stable. If a feature needs a new supported contract, extend this API
rather than monkey-patching CurveMole internals.

## Contributing a community plugin

**Where to send it:** create `custom_plugins/by_community/your_plugin/` in your GitHub fork,
then open a pull request to `SebRoLENS/curvemole:testing`. For browser upload steps,
see [Submit a plugin](../custom_plugins/README.md#submit-a-plugin).
Inside CurveMole, **File > Plugin manager > Share my plugin on GitHub...** opens
these instructions. **Choose plugin folder...** installs locally and never uploads
anything to the public repository.

Follow [custom_plugins/README.md](../custom_plugins/README.md). A submission needs
its own folder, clear manifest, README, licence and functional pytest tests.
The manifest's `author` must match the GitHub username opening a new community
plugin pull request. The TSV exporter is a complete minimal example. Run
`python scripts/validate_community_plugins.py` and `ruff check` on the plugin
folder before opening a PR; lint errors also fail the pull request.
GitHub runs validation on Linux, Windows and macOS. A successful main run publishes
a downloadable validated catalog bundle; failed checks cannot publish it.
See the contribution guide for installation, manifest fields, review requirements,
required branch rules and the precise limits of these checks.

## Automatic import processors

`api.add("import_processors", "id", "Label", callback)` registers an optional,
headless workflow selectable in **File > Automatic folder import…**. It is never
started by plugin loading or application startup. Configure plugin options using
a normal action before starting the session.

The callback receives a `PluginContext` containing only the newly imported
acquisition (a fresh, detached `Project`), its active/selected IDs, source `path`,
a copy of the owner's current `context.data` settings, and a `cancellation` token.
It executes in a background thread: do not call Qt, show dialogs, access the main
window or mutate shared objects. Pass `context.cancellation` to fitting operations.

The host commits the returned acquisition's series, models and results as one
undoable addition, only if the original project is still current and writable and
the processor remains enabled. Store durable output and the settings used in each
curve's `metadata`. Acquisition `ui_state` and notebook changes are not merged into
the live project. A returned string is shown in the import log. Existing project
curves and settings are not exposed to the worker. Exceptions do not commit a
partial acquisition; processors may explicitly retain raw curves with diagnostic
metadata when scientific analysis is inconclusive.

An import processor may declare how its acquisition series are grouped:

```python
def process(context):
    for series in context.project.dataset.series:
        context.set_series_destination(series.id, name="Beamline scans", key="scans")
    return "Acquisition added to Beamline scans"
```

Pass a series ID from the detached acquisition. The destination key defaults to
`"default"` and is scoped to the registered processor within the project.
Use the same key across acquisitions to append to one series, or distinct keys
for separate groups. Several source series can share a destination in the same
acquisition if their proposed names agree. Undeclared source series are added
individually. The proposed name is used on creation; the host resolves name
collisions and preserves any later user rename. A processor can plan this layout
using only its acquisition data. CurveMole applies the layout with the import's
Undo and Redo, preserving curve IDs, models and results. On older hosts, use
`hasattr(context, "set_series_destination")` if the plugin also supports independent
series per acquisition.

The dialog exposes a case-insensitive filename substring, X/Y column indices,
file stability delay, optional inclusion of pre-existing files, and optional
re-import of modified files as new spectra. Only files directly in the folder are
scanned. Symlinks and temporary files are ignored. Identical content for the same
path is not re-imported within the session. Failed files are retried after changes
or via **Retry failed files**. Closing the panel keeps the session running;
**Stop automatic import** ends it. Switching projects stops the session.

Calibrated 1D WinSpec SPE 2.x and LightField SPE 3.0 acquisitions are supported alongside
text inputs; uncalibrated axes and image/multiple-ROI acquisitions require export to
calibrated X/Y text first. SPE columns are wavelength in nm followed by one intensity
column per frame. Automatic import includes every calibrated frame.

### Nonmodal monitor panels

GUI `panels` and `actions` receive optional `context.services`. Worker processors
and read-only hooks/analysis do not. A service returns detached `snapshot()` values,
provides undoable JSON `save_settings(data, metadata_key=..., curve_metadata=...)`
without invalidating fits, and controls only the owner's single import processor
through `start_monitor`, `stop_monitor`, `monitor_status` and `set_follow`.
On newer hosts, `settings()` returns only a detached copy of this owner's
settings, avoiding a full project snapshot. Feature-detect it and fall back to
`snapshot().data` on older hosts. Retain only the services and values a panel
needs, rather than closing over its initial context in its widget methods.

Several plugins (and the user's own **Automatic folder import…**) can monitor folders
at the same time, even the same folder, each with its own filename filter. Jobs run
one at a time. If two sessions would import the same file, CurveMole shows
"Two plugins are importing files from the same folder": **OK** skips that file for the
second session so the user can set distinct filters; **Import duplicates** lets both
proceed until all sessions stop. The message returns for each further shared file
while filters still overlap.

`services.import_files(paths, *, series_name=None, x_formula=None, x_label=None,
x_unit=None)` imports files headlessly with CurveMole's own import engine as one
undoable step (feature-detect it with `hasattr`). Single-spectrum files share one
series; a file with several spectra gets a series of its own. `x_formula` is a
replayable X transformation. It returns `{"series": [...], "curves": [...]}` and
raises `ValueError` for unsupported files, so validate files first.
`services.apply_x_formula(curve_ids, formula, ...)` applies a replayable calculator
formula to X of several spectra as one undoable step (for example a unit switch).
Fit and mask ranges follow the new X; model parameters do not, and the user is warned.
Since plugin API 1.4 its `x_label` and `x_unit` may be callables taking the curve id,
like `formula` and `metadata`, and `settings=` saves the plugin's settings in the same step.
`services.spectrum_ids()` (plugin API 1.4) lists the identifiers of all spectra without
copying any data: poll it to notice new spectra, then copy only those with
`spectrum_snapshot(curve_ids=...)`.
`apply_y_replacement(curve_id, values, description=..., metadata_key=...,
metadata=...)` validates and commits one finite, full-length Y array as an
ordinary undoable transformation; it preserves the x grid and invalidates stale
fit results. From CurveMole 1.7.2, `mask_rows` (row indices) also excludes
those rows through the active mask in the same Undo step; check
`inspect.signature` before passing it. Use it only after an explicit user confirmation in a panel.
`edit_data_points(curve_id, axes="xy")` opens the native point editor for the
currently active, visible spectrum; `axes` may be `"x"`, `"y"` or `"xy"`.
Opening the editor does not alter data. Subsequent drags and deletions use the
ordinary core transformations and Undo/Redo, preserving originals and aligned
errors/columns. Use this service from an explicit panel action and explain that
individual gestures take effect immediately. It rejects stale spectrum IDs,
hidden spectra, running calculations and read-only projects. Older hosts may
not provide it; feature-detect it before offering the action.

`plot_session(curve_id)` (CurveMole 0.42.0+) creates or reuses an owner-scoped
preview on the active, visible spectrum in the main graph. This generic service
does not modify data, fit results, Undo history or the view range. For example:

```python
session = context.services.plot_session(curve.id)
session.set_preview(
    segments=[{"indices": [10, 11, 12], "y": [4.0, 4.5, 5.0], "colour": "#008080"}],
    markers=[{"index": 11, "colour": "#ff9900", "symbol": "o", "selected": True}],
    selected_interval=(10, 12),
)
session.sampleClicked.connect(on_sample)  # current measured row index
session.markerClicked.connect(on_marker)  # position in the supplied markers list
session.set_picking(True, instruction="Click a measured sample. Esc finishes.")
```

Each segment supplies current row indices and matching finite Y values; each
marker supplies a current row index, optional colour, symbol (`o`, `x`, `+`, `s`,
`d` or `t`) and selection state. Colours and scientific meaning belong to the
plugin. Coordinates follow native log axes, background subtraction, Waterfall
offsets and masks. Only the supplied segments and markers are drawn; the native
spectrum remains available with its errors, models and navigation. Normal clicks
on markers emit `markerClicked`. In picking mode, left clicks within 12 screen
pixels of a measured sample emit `sampleClicked`; right-drag and wheel navigation
remain available. Done/Esc, another editing tool or a running calculation ends
picking; `pickingChanged(bool)` allows a panel to synchronize its controls.

`set_preview()` clears annotations; `set_picking(False)` stops picking;
`close()` removes the session. Hide/close the session when its panel is hidden,
and recreate it when appropriate. A session expires on data, project, active
spectrum, visibility or plugin-availability changes, emits `invalidated()`, and
sets `closed=True`. Subsequent preview/picking requests on it are rejected.
Feature-detect `plot_session` to show a clear upgrade message on older hosts.

Call services on the GUI thread only: from a worker thread they raise
`RuntimeError` (since 1.7.2; the call could crash CurveMole before). Send worker
results to a slot of a `QObject` of the GUI thread and call the service there.

An action may change its snapshot (`context.project`) or call services, not both.
A service changes the live project immediately, after the snapshot was taken. If
the snapshot was changed too, CurveMole keeps the service's change, does not apply
the snapshot and tells the user. An action that does not read
`context.project` and leaves `context.data` as it was adds no Undo step.

Services reject disabled plugins; settings writes reject read-only projects and
running fits. A settings-only action sets `context.settings_only = True` so the
host commits only its owner-scoped `context.data`, preserving fitted states.
Panel callbacks may use a child QTimer to refresh from snapshots. Reopening a
panel reuses its window; unloading a plugin closes its panels. Closing a monitor
panel does not stop automatic import. `Follow newest spectrum` can be toggled
while import runs to preserve manual editing focus.

For frequent spectrum previews, poll `active_spectrum_state()` instead of copying
the project: it returns `(project_id, curve_id, content_hash, curve_name)` and
does not copy spectrum arrays. On a change, request `spectrum_snapshot()` for a
detached context containing only the active spectrum, or
`spectrum_snapshot(include_selected=True)` for the active and selected spectra.
These lightweight contexts omit models, fit results, history and plugin settings
by default. Newer hosts accept `include_models=True` and `include_settings=True`.
The models option copies all models to preserve parameter links to other spectra;
the settings option copies only this owner's settings. `active_model_snapshot()`
is a feature-detectable shortcut with only the active spectrum, its model, the models
its parameter links reach and this owner's settings. It omits fit outputs, uncertainty samples and history, making it useful
for periodically displaying derived values from model parameters. Use the full
`snapshot()` when fit outputs or history are needed. Pause preview polling while the
panel is hidden.

Panel contributions can pass `auto_show=True` to `api.add("panels", ...)` to open
once when enabled (including application startup), without starting acquisition.
All plugin panels are hosted in generic, scrollable QDockWidgets in the main
window and join the same tab group as native tools. Users can close, reopen,
reposition or detach them without losing panel state. No ruby-specific code is
needed in the host. `context.services.select_masks({curve_id: existing_mask_name})`
selects editable masks and activates the masking tool without altering fit data.
