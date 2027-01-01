# AI YAML automation audit

**Stable baseline: CurveMole 1.7.3.**
**Workflow schema: 3; legacy schemas 1 and 2 remain accepted.** This file is a
standalone, downloadable context document for an AI creating CurveMole workflows.
All core YAML contracts, defaults and limitations needed for the supported
workflow stages are included below. The source repository and main manual are
not prerequisites for using this audit.

This is an implementation/authoring audit, not a security certification. It does
not certify AI-generated scripts, plugins, or scientific results. Keep this file
with the software version it describes; verify compatibility before using another
release. Executable plugins need their own API documentation and explicit trust.

## Instructions to an AI author

1. Use the contracts below as the complete built-in workflow vocabulary. Do not
   invent keys, interpolation, processing stages or CLI flags. Use declared
   `curve_ids` and explicit component IDs for parameter links; display aliases
   alone are not parameter-reference identities.
2. Ask for missing input columns, units, uncertainty interpretation, model,
   initial values, parameter limits and output locations. Never infer physical
   assumptions merely to make the workflow run.
3. Ask for the installed CurveMole version. For the release named in the
   "Stable baseline" line (and any release from 1.2.0 on), return a complete
   `schema_version: 3` document. Keys marked "1.2.0+" are unavailable in 1.1.0
   and earlier, which accept only schema 1/2; for those versions, avoid the
   marked keys or recommend upgrading. Notes about 1.1.0 describe older
   behaviour only.
4. Return the YAML with matching `curvemole validate` / `curvemole run --json`
   commands, expected outputs and stated assumptions. Use unique aliases and
   explicit header/delimiter settings when known.
5. Respect path resolution and project-versus-bundle overwrite behaviour. Check
   JSON `success` as well as the process exit code.
6. Use the documented preprocessing for masks, fit ranges and supported
   scalar/formula transformations. For explicit uncertainty analysis, background
   subtraction, unsupported transformations, repeated/conditional operations or
   existing-project editing, request the companion Python automation audit
   (`ai-python-audit.md`) instead of inventing fields.
7. Include a representative-data trial before recommending a batch run. Separate
   fit convergence from scientific validation of the result.

## Prompt to use with this file

> Create a CurveMole workflow using only the attached YAML audit. My installed
> version is [for example 1.4.2]. My input files and column layout are:
> [describe or attach]. The scientific model and constraints are: [describe].
> Save outputs to: [location]. Ask for missing assumptions. Return the complete
> YAML, validation/execution commands and any limitations. If YAML cannot
> perform a required step, tell me what the Python companion audit is needed
> for rather than inventing an unsupported field.

## Complete implementation contract

**Stable API baseline: CurveMole 1.7.3.**
**Workflow schema: 3; legacy schemas 1 and 2 remain accepted. Checked on 2026-11-02.**
This reference documents CurveMole 1.7.3, including folder/pattern imports,
templates, shared selectors, preprocessing, validation and output controls.
Use `schema_version: 3` for these workflow fields. Schemas 1 and 2 retain
their legacy fields; older executables can reject newer recipes.
This is the runner contract, not every desktop action.

**Current release behavior.** This edition includes the November 2026 scientific
and data-integrity corrections. Use the documents matching your installed release;
these corrections are not implied for older executables.

**Scientific corrections (release, 2026-11-02).** The seven findings in the
latest scientific audit are corrected in this edition: units, parameter scaling
and compensated summation; nonlinear formula uncertainty propagation; nonlinear
linked-parameter uncertainty; convolution alignment on even-length grids;
cancellation with fresh component IDs; profile confidence regions; and saved
analysis provenance. Appendix J of the CurveMole user manual describes the
changes and their limits. Use the documents attached to your exact release build;
these corrections do not apply retroactively to earlier executables.

## W1. What a workflow can do

A workflow imports data into one new project and one series, constructs models,
optionally runs one fit plan, and optionally saves a project and an analysis
bundle. Since 1.2.0, imports can select individual files, glob patterns or
folders; optional preprocessing prepares the curves before model construction. The scientific engine is the same engine used by
Python and the desktop application. YAML is a declarative recipe, not Python code
or a general task scheduler.

The execution order is fixed:

1. Parse and check the YAML root and supported schema.
2. Register custom formula functions, then load explicitly trusted plugins.
3. Create a fresh project and series; expand each import specification and import
   its files in the selected order.
4. In 1.2.0, apply optional preprocessing, then select curves for each model.
5. Add components/constraints, remap declared curve identities in links, and
   resolve the complete parameter graph (even when no fit is requested).
6. Run the single optional fit plan.
7. Save `export.project`, then write `export.bundle`, when requested.

The preprocessing stage (1.2.0+) supports masks, fit ranges, the documented
scalar/formula transformations and automatic background estimation (`background`,
optionally subtracted). There are no YAML stages for subtracting arbitrary model
backgrounds, curve-to-curve calculator operations, repeated fits, conditional
branches, loops, live folder monitoring, opening an existing `.fitproj`, explicit
Monte Carlo/bootstrap/profile analyses, or graphical interaction. Loading a plugin registers its
extensions; it does not automatically invoke a plugin command, transformation,
import processor, or workflow. Use the Python API for operations outside this
contract. A plugin can register a fit solver usable through `fit.settings.solver`.
Persistent destinations for the desktop's Automatic folder import are declared
by a Python import processor through `context.set_series_destination(...)`. Use
the workflow's existing import options for batch imports.

## W2. Run, validate, and inspect

Install the exact downloaded CurveMole wheel in a Python 3.12+ environment. For
the current operations install the `1.7.3` wheel; older wheels may support
only a subset of this interface. Then run:

```bash
curvemole --version
curvemole inspect spectrum.csv --json
curvemole functions list --json
curvemole validate workflow.yml --json
curvemole run workflow.yml --json
```

`python -m curvemole` is an alternative to the `curvemole` executable. The global
`--json` option may also appear before the subcommand. `run` accepts only the
workflow path, repeated `--trust-plugin IDENTIFIER[=FINGERPRINT]` options, and `--json` beyond
the global options; it does not accept fit or export overrides.

In 1.1.0, validation checks only the outer schema and container types. In 1.2.0, validation also checks supported keys and nested shapes in imports,
selectors, preprocessing, components/constraints, fit settings and exports, so
misspelled keys are reported before execution. It does **not** read the input
files, execute plugins, establish physical model suitability or prove fit
convergence. Column availability, registered functions, links and file collisions
still need an actual run. Run the recipe on representative input and examine the
results before batch use.

Normal JSON output from `run` has these keys:

```json
{"project": "Example", "success": true, "statistics": {}, "outputs": [],
 "imported_files": [], "warnings": []}
```

`success` and `statistics` are `null` when no fit ran. `outputs` contains paths to
saved projects and created/updated bundle files; it omits unchanged bundle files.
The actual statistics object contains the fit statistics. In 1.2.0,
`imported_files` records resolved input paths in import order and `warnings`
reports skipped empty selections, for example when `allow_empty: true`. These
two additional JSON keys are absent in the 1.1.0 baseline. `run` returns exit
code 4 when the fit does not succeed (`success` is false), so batch callers can rely
on the process status. A failed fit can still produce exports for inspection. The code
is also 4 when a `compare_models` candidate could not be fitted (`failed_candidates`).

| Exit code | Meaning |
| --- | --- |
| 0 | Success |
| 2 | Command-line usage error, or a bundle file that already exists while `overwrite` is false |
| 3 | Invalid workflow: `validate` found problems (listed in `failures`) or `run` refused the workflow, including unreadable YAML, a wrong `schema_version`, unknown function IDs, parameter names or curve names; also data errors at `run` such as a missing column or invalid values |
| 4 | The fit failed or did not succeed (`success: false`), or a comparison candidate could not be fitted |
| 5 | Project archive failure |
| 6 | Other CurveMole errors: missing input file/directory or a glob without matches, plugin trust/loading errors, refused project overwrite |
| 10 | Unexpected failure, including some malformed nested YAML |

Run `validate` first: it lists all problems at once, including misspelt function
IDs, parameter names and curve names (with a "Did you mean" suggestion), while
`run` stops with exit code 3. Curve names are checked when every import is a `path`
with an entry in `aliases` for each of its curves and no `average` or `resample` step
creates more; otherwise only `run` knows the names. Functions supplied by plugins,
column selectors and data are checked only by `run`.

For desktop use, select **Run automation** in the bottom **Automations** toolbar.
The first run asks for a `.yml` or `.yaml`; subsequent runs remember that file.
The adjacent menu provides **Choose automation…** and **Stop automation**. The
runner starts a separate process with its own fresh project and imported data.
It does not fit or change the currently open desktop project. Set `export` to
retain results. Stopping kills the worker; files already written remain. Only one
automation runs through this control at a time. The desktop application reports
nonconvergence separately from execution failure.

## W3. Complete runnable recipe

Save the following as `workflow.yml` beside the repository's
`examples/gaussian.csv` (or download that example into the same directory).

```yaml
# example: yaml-end-to-end
schema_version: 2
name: Reproducible Gaussian fit
series_name: Reference spectra

imports:
  - path: gaussian.csv
    config:
      delimiter: ","
      decimal: "."
      header: true
    columns:
      x: x
      y: [y]
      sigma_y: sigma_y
    aliases: [reference]

models:
  - curve: reference
    name: Background and Gaussian
    components:
      - function: constant
        id: baseline
        name: Baseline
        is_background: true
        parameters: {offset: 0.0}
      - function: gaussian
        id: peak
        name: Main band
        parameters: {area: 3.0, center: 0.3, sigma: 1.0}
        constraints:
          sigma: {minimum: 0.001, maximum: 5.0}

fit:
  mode: independent
  curves: [reference]
  settings:
    solver: local
    loss: linear
    max_nfev: 1000
    seed: 1729
    use_data_errors: true

export:
  project: outputs/gaussian.fitproj
  bundle: outputs/analysis
  versioned: true
```

Initial numbers must be appropriate for the actual data. Peak `area` is signed
integrated area, not peak height; `sigma` is a Gaussian standard deviation.
`is_background` marks a component for background-specific exports; it is not
automatically inferred from `function: constant`.

## W4. YAML and path rules

The document root must be a mapping. Use a single YAML document, spaces for
indentation, and literal field names from this reference. YAML is read with
`yaml.safe_load`. Use YAML booleans (`true`, `false`), `null`, integers and numeric
values rather than quoted versions of them. Quoted booleans and numbers are
validation errors: for example, `fixed: "false"` is reported as "must be a boolean". Prefer ordinary decimal
notation such as `0.00000001` when a parser might read an exponent as a string.
YAML `.inf`/`-.inf` can represent unbounded limits; `null` cannot replace a numeric
bound.

All relative input paths, plugin manifest paths, project output paths and bundle
paths resolve against the **workflow file's directory**, regardless of the
terminal working directory. Absolute paths are also accepted. `~` and environment
variables such as `$HOME` are not expanded. The legacy `path` remains a literal
single-file path: put wildcard expressions in the `glob` field or use
`directory`/`pattern`. Quote Windows paths with single quotes or use forward
slashes. Extensions alone do not determine whether the text importer can read a
file. The importer also reads calibrated SPE 2.x and SPE 3.0 spectra
with one region of interest (SPE 3.0: height 1, at most 10,000 frames). For SPE
files omit `config` (it is ignored); the columns are `"Wavelength [nm]"` (index
0) followed by `"Intensity 1"` ... `"Intensity N"`, one per frame, so map `x: 0`
and `y: [1]` for the first frame. Directory imports default to `pattern: "*.csv"`
and matching is case-sensitive: use `pattern: "*.spe"` (or `"*.SPE"`) for SPE
folders.

The validator rejects unknown keys in supported workflow blocks instead of
silently accepting typos. Function-specific initial-parameter and constraint names
are checked at execution after the function configuration/plugins are available. The 1.1.0 runner can ignore some unused keys, so validation
there is weaker. Some checks happen only at `run`: percentage link tolerances of 100 or more, `similar`
links with zero tolerance, and non-integer construction options such as
polynomial `order: 2.0`. Validation is not a substitute for inspecting imported curves,
resolved parameters, convergence and output contents.

## W5. Top-level fields

| Key | Type/default | Contract |
| --- | --- | --- |
| `schema_version` | Required integer | Use `3`; legacy `1` and `2` accept only their older fields, with current global composition semantics. Any schema-3 feature (batch imports, `curves`/`match` selectors, `preprocess`, nested `spectra`, templates, `project_overwrite`) in a schema 1/2 file fails validation; `compare_models` is accepted with every schema |
| `name` | String; workflow filename stem | New project name |
| `series_name` | String; `Workflow data` | Name of the single imported series |
| `custom_functions` | List; `[]` | Formula function definitions; registered before plugins and models |
| `plugins` | List of manifest paths; `[]` | Local `.curvemole-plugin.json` files; explicit trust required |
| `imports` | Required nonempty list | File specifications, expanded in order |
| `preprocess` | List; `[]`; 1.2.0+ | Ordered curve preprocessing before models/fitting |
| `models` | List; `[]` | Model/component specifications attached to imported curves |
| `fit` | Mapping; absent | One fit plan. Absent or `{}` skips fitting |
| `compare_models` | Mapping; absent | Fit a list of candidate models on the selected curves and write comparison tables (W10.1) |
| `export` | Mapping; `{}` | Optional project and/or bundle output |

For independent/global fitting, each selected curve needs a usable model. In
sequential mode, the first curve instead needs a prepared source model whose
components propagate to later targets. Multiple model entries targeting the same
curve add to the existing model. The runner creates new curve IDs on every import,
even for identical inputs.

## W6. Import specification and column mapping

Each `imports` item supports:

| Key | Type/default | Contract |
| --- | --- | --- |
| `path` | One source selector | Literal single-file input; stable baseline supported |
| `glob` | One source selector; 1.2.0+ | File pattern relative to the workflow directory, or an absolute pattern |
| `directory` | One source selector; 1.2.0+ | Folder to scan; exactly one of `path`, `glob`, `directory` |
| `pattern` | `"*.csv"`; directory only; 1.2.0+ | Pattern inside the selected directory |
| `recursive` | `false`; batch sources; 1.2.0+ | Search directory descendants or enable explicit `**` in a glob |
| `exclude` | `[]`; batch sources; 1.2.0+ | Exclusion pattern list |
| `sort` | `natural`; batch sources; 1.2.0+ | `natural`, `lexical`, or `none` |
| `allow_empty` | `false`; batch sources; 1.2.0+ | Accept a valid scan with no matching files |
| `alias_template` | Absent; 1.2.0+ | Generate human-readable names for imported curves |
| `curve_id_template` | Absent; 1.2.0+ | Generate stable workflow identities for links/selectors |
| `columns` | Required mapping | Passed to `ColumnMapping(**columns)` |
| `config` | Optional mapping | Passed to `ImportConfig(**config)`; omit the whole key to auto-detect |
| `aliases` | List of strings; `[]` | Replaces imported curve names, in output order |
| `curve_ids` | List of strings; `[]` | Stable workflow identities mapped to newly imported runtime curve IDs, in output order |

Use distinct aliases for imported curves you intend to select by name. Curve
selectors in `models`, `fit.curves`, and `fit.spectrum_weights` resolve a declared
workflow identity or unambiguous alias/name first, and an actual runtime curve ID
second. Repeated imported names are removed from the alias lookup instead of
silently choosing one: give those curves distinct `aliases` or `curve_ids`.

`curve_ids` does not assign the real curve IDs. Each listed string becomes a
stable workflow identity that the runner maps to the newly generated runtime ID.
Identities must be unique across all import items; duplicates raise an error.
Use simple nonempty strings without dots, braces or whitespace (validation
rejects them), such as `sample_a` and `sample_b`, so
canonical parameter references can split the identity from component/parameter
names. These identities can select curves and, unlike display aliases alone,
can occur inside `${identity.component_id.parameter_name}` links. The runner
remaps only the first dotted segment of each reference, not arbitrary text or
component display names. Identity entries take precedence over aliases with the
same spelling; avoid accidental collisions.

For one file, both lists follow the order returned by the importer. In batch
imports the lists apply once to the flattened curves from all selected files,
not repeatedly to each file. Choose `aliases` or `alias_template`, never both;
likewise choose `curve_ids` or `curve_id_template`. Shorter explicit lists leave
remaining entries at import defaults; extra entries are unused. For repeatable
linked workflows, provide a `curve_ids` entry for every referenced curve and
explicit component `id` values. Aliases remain optional human-readable labels.

### W6.1 Folder and pattern selection (1.2.0)

Use exactly one source selector per import item. `path: data/scan.csv` remains a
literal file; `glob: "data/*.csv"` selects a pattern; `directory: data` with
`pattern: "*.csv"` scans a folder. A directory scan with `recursive: true`
includes matching descendants. A glob with `recursive: true` enables explicit
`**`, such as `glob: "data/**/*.csv"`; a plain `*.csv` glob remains top-level.
Using `**` requires `recursive: true`.

`natural` ordering compares numeric portions numerically (`scan2` before
`scan10`), case-insensitively, then uses the original relative path as a tie-break.
`lexical` sorts relative POSIX path strings case-sensitively. `none` keeps scan
order, which can depend on the filesystem and should not be used when sequence
order matters. Matching regular files are deduplicated within an import item;
separate import items may intentionally import the same file again.

`exclude` patterns without a slash match file basenames at any depth; patterns
with path components match the rooted relative path and can use `**`. Batch pattern matching is case-sensitive on every supported operating system.
Scans skip symlink files/directories and hidden entries unless a hidden path component was
explicitly requested. A directory/base that is itself a symlink is rejected;
a literal `path` may refer to a file symlink. A missing explicit `directory` is an
error even when `allow_empty` is true.
An existing directory/glob with no retained files is an error unless
`allow_empty: true`; allowed empty selections are reported in outcome warnings.

`alias_template` and `curve_id_template` accept these fields:

| Field | Meaning |
| --- | --- |
| `{stem}` | Input filename without its final suffix |
| `{filename}` | Input filename including suffix |
| `{parent}` | Immediate parent-directory name |
| `{relative_path}` | Input POSIX path relative to the workflow directory |
| `{relative_stem}` | That relative path without its final suffix |
| `{file_index}` | One-based selected-file index within this import item |
| `{curve_index}` | One-based curve index returned from this file |
| `{curve_name}` | Curve name produced by the importer |

Only these plain fields and escaped braces are accepted. Attribute/index access,
conversions and format specifiers are rejected. Template-generated identities
must be unique, nonempty and suitable for canonical parameter paths; use simple
strings without dots, braces or whitespace, for example `batch_{file_index}_{curve_index}`. Index-based
identities are repeatable for a fixed file selection/order; adding or removing a
file may change them. For enduring scientific identities, use meaningful explicit
`curve_ids` or a suitable filename-derived template. Duplicate identities fail.

### W6.2 Complete folder-fit recipe (1.2.0)

Place `scan2.csv` and `scan10.csv` in `data/` beside the workflow. Each has the
same `x,y,sigma_y` layout as `examples/gaussian.csv`; copying that example twice
provides a runnable trial. A file such as `calibration_skip.csv` is excluded.

```yaml
# example: yaml-folder-batch
schema_version: 3
name: Folder Gaussian fits
imports:
  - directory: data
    pattern: "*.csv"
    recursive: true
    exclude: ["*_skip.csv"]
    sort: natural
    alias_template: "{stem}_{curve_index}"
    curve_id_template: "batch_{file_index}_{curve_index}"
    config: {delimiter: ",", header: true}
    columns: {x: x, y: [y], sigma_y: sigma_y}
preprocess:
  - curves: all
    transformations:
      - {operation: y_multiply, value: 1.0}
    mask_intervals: [[4.5, 5.0]]
    fit_ranges: [[-4.0, 4.0]]
models:
  - curves: all
    components:
      - {function: constant, id: background, is_background: true}
      - function: gaussian
        id: peak
        parameters: {area: 3.0, center: 0.3, sigma: 1.0}
        constraints:
          sigma: {minimum: 0.001, maximum: 5.0}
fit:
  mode: independent
  settings: {solver: local, loss: linear, seed: 1729}
export:
  project: outputs/batch.fitproj
  project_overwrite: false
  bundle: outputs/batch-analysis
  versioned: true
```

Natural ordering imports `scan2.csv` first. Each selected curve receives its own
model objects; `curves: all` avoids listing every imported filename in `models`.
The project guard refuses to replace `outputs/batch.fitproj` on rerun; choose a new
path or deliberately change `project_overwrite` after reviewing what to preserve.
The bundle has its own independent overwrite/versioning rules in W12. Keep
outputs outside the input scan tree, or exclude their paths, so a recursive rerun
does not accidentally import previously exported numeric tables.

`config` fields and dataclass defaults:

| Key | Default | Meaning |
| --- | --- | --- |
| `delimiter` | `null` | Whitespace when explicitly null; otherwise delimiter string such as `","`, `";"`, or `"\t"` |
| `decimal` | `"."` | Decimal separator, typically `"."` or `","` |
| `comment_prefixes` | `["#", ";", "%", "!"]` | Leading comment markers after left whitespace is stripped |
| `header` | `null` | `true` means first retained row supplies column names; `false`/`null` means no header when config is explicit. Must be a boolean or null |
| `encoding` | `utf-8-sig` | Text encoding; decoding replaces invalid characters |
| `skip_rows` | `0` | Number of physical leading rows to skip before comments/blank filtering |
| `table` | `null` | Sheet (Excel), dataset/NeXus group (HDF5, MATLAB, NumPy, NetCDF) to read; `null` uses the default one. `curvemole inspect FILE` lists them |
| `format` | `null` | File format: `null` detects it from the contents; a reader key from `curvemole formats` forces that reader; `"text"` forces the plain text-table parser |

Omitting `config` performs delimiter, decimal, header and leading-row detection.
Supplying `config: {}` constructs the defaults above, including whitespace and no
header; it does **not** request full auto-detection. Specify `header: true` to
select columns by a file's heading names.

`columns` fields and defaults:

| Key | Default | Meaning |
| --- | --- | --- |
| `x` | `null` | Shared X selector; required with a nonempty `y` unless using `pairs` |
| `y` | `[]` | Y selector list; produces one curve per Y column |
| `pairs` | `[]` | Explicit `[[x1, y1], [x2, y2]]` list; overrides shared `x`/`y` |
| `sigma_x` | `null` | Optional X uncertainty selector |
| `sigma_y` | `null` | Optional Y standard-deviation selector |
| `weights` | `null` | Optional residual-multiplier selector; objective contribution is multiplier squared times residual squared |
| `variance` | `null` | Optional Y variance selector, converted to `sigma_y = sqrt(variance)` |
| `inverse_variance` | `null` | Optional inverse-variance selector |
| `error_y_plus` | `null` | Upper Y error interval selector; requires `error_y_minus` |
| `error_y_minus` | `null` | Lower Y error interval selector; requires `error_y_plus` |
| `error_confidence_level` | `0.95` | Confidence represented by the error intervals; strictly between 0 and 1 |
| `as_separated_files` | `false` | Separate-spectrum naming/column-role checks; not an output-file operation |
| `spectra` | `[]` | 1.2.0+: nested per-spectrum mappings, converted to `ColumnMapping` objects. Put uncertainty selectors and `error_confidence_level` inside each entry; entries cannot nest `spectra` and cannot be combined with outer `x`/`y`/`pairs` |

Selectors are exact heading strings or **zero-based integer** positions. `x: 0`
selects the first column; `x: "0"` asks for a heading literally named `0`.
`y` must always be a list, even for one curve. In no-header files the displayed
names are `Column 1`, `Column 2`, etc., while integer positions remain zero-based.

Choose at most one Y-error representation from `sigma_y`, `weights`, `variance`,
`inverse_variance`, or the paired asymmetric interval fields. Both asymmetric
fields can select the same column for symmetric intervals. `sigma_x` may coexist
with a Y-error representation; `fit.settings.x_uncertainty` chooses whether it is
ignored, combined as an effective variance (default) or fitted by full
orthogonal-distance regression. `weights`
values multiply residuals directly; `inverse_variance` values multiply residuals
by their square root. `sigma_y` divides residuals by its standard deviation;
asymmetric confidence intervals are converted to Gaussian tail scales using
`error_confidence_level`, choosing the upper/lower scale according to the fitted
prediction's side of the observed value. Nonfinite X/Y, nonfinite or nonpositive
Y-error scales, and nonfinite or negative weights are excluded through the
curve's effective mask. Zero-weight rows remain available in the worksheet but
are excluded from fitted observations, N and degrees of freedom when weights are
the active Y-error representation. Imported X errors do not determine the fit mask. Check retained point
counts in results.

In 1.2.0, `spectra` accepts a list of nested mappings, each describing its own
X/Y and error columns. Use it instead of shared `x`/`y` or `pairs` when spectra in
the same file have different error layouts. For example,
`columns: {spectra: [{x: 0, y: [1], sigma_y: 2}, {x: 3, y: [4], sigma_y: 5}]}`.
The stable 1.1.0 loader does not convert these nested mappings; there, use several
explicit import entries for different error mappings.

Examples of alternative mappings:

```yaml
# Several curves sharing one X axis and uncertainty column:
columns: {x: 0, y: [1, 2], sigma_y: 3}
aliases: [sample_A, sample_B]
```

```yaml
# Independent X/Y pairs in the same file:
columns:
  pairs: [[0, 1], [2, 3]]
  as_separated_files: true
aliases: [scan_A, scan_B]
```

```yaml
# Decimal-comma data with explicitly skipped instrument metadata:
config: {delimiter: ";", decimal: ",", header: true, skip_rows: 4}
columns: {x: wavelength, y: [intensity]}
aliases: [measurement]
```

These snippets replace the corresponding fields within an import item; they are
not complete workflow documents.

## W7. Models, components, and function catalogue

Each `models` entry supports:

| Key | Default | Meaning |
| --- | --- | --- |
| `curve` | One selector | One workflow identity, unambiguous alias/name or actual curve ID |
| `curves` | 1.2.0+ alternative selector | `all`, `first`, `last`, or a nonempty list of identities/names/IDs |
| `match` | 1.2.0+ alternative selector | A name/identity wildcard pattern; must select at least one curve |
| `name` | Existing model name, initially `Model for <curve name>` | Model label |
| `components` | `[]` | Components to append in order |
| `operation_order` | `[]` | Component IDs ordering Multiply/Divide/Convolve operations |
| `composition_mode` | Absent | Legacy; accepts `global` or `ordered` but has no effect (all models use global roles). `dump_workflow` writes `global` |

Each component supports:

| Key | Default | Meaning |
| --- | --- | --- |
| `function` | Required | Exact registered function identifier |
| `name` | Function display name | Human-readable component label; never a parameter path |
| `id` | Generated `component_…` ID | Explicit stable component ID, unique within its model; no dots, braces or whitespace |
| `parameters` | Function defaults | Mapping of exact parameter names to initial numeric values |
| `metadata` | Function configuration defaults | Function-specific options validated by the function definition; notably polynomial/spline settings |
| `operator` | `add` | `add`, `subtract`, `multiply`, `divide`, or `convolve` |
| `enabled` | `true` | Disabled components do not contribute to model evaluation |
| `is_background` | `false` | Marks background components for relevant operations/exports |
| `output_scale` | `1.0` | Finite nonzero factor on the function's output; written by `dump_workflow` when a joint background uncertainty analysis or a script set it (1.7.2+) |
| `constraints` | `{}` | Parameter-specific bounds/fixed/link rules |

Built-in function identifiers and parameters:

| Identifier | Parameters and defaults | Special rules |
| --- | --- | --- |
| `gaussian` | `area: 1`, `center: 0`, `sigma: 1` | `sigma > 0`; FWHM = `2.354820045 * sigma` |
| `lorentzian` | `area: 1`, `center: 0`, `gamma: 1` | `gamma > 0`; gamma is HWHM; FWHM = `2 * gamma` |
| `voigt` | `area: 1`, `center: 0`, `sigma: 1`, `gamma: 1` | Both widths positive; area-normalised convolution |
| `pseudo_voigt` | `area: 1`, `center: 0`, `fwhm: 1`, `eta: 0.5` | `fwhm > 0`; `eta` in `[0, 1]`; eta is Lorentzian fraction |
| `constant` | `offset: 0` | Constant function |
| `linear` | `intercept: 0`, `slope: 0` | `intercept + slope*x` |
| `polynomial` | `c0 … cN: 0` | `metadata: {order: N}`; default N=2, allowed integer range 0-50 |
| `cubic_spline` | `y0 … yN: 0` | **Required** `metadata.x_nodes`: at least two finite strictly increasing X nodes (one `yK` per node). Without it the run fails |

The other built-in functions, with the defaults of version 1.7.2
(`curvemole functions list` prints the list of the installed version):

| Identifier | Function | Kind | Parameters and defaults |
| --- | --- | --- | --- |
| `pearson_vii` | Pearson VII | peak | `area: 1`, `center: 0`, `fwhm: 1`, `m: 2` |
| `moffat` | Moffat | peak | `area: 1`, `center: 0`, `alpha: 1`, `beta: 2.5` |
| `logistic_peak` | Logistic peak | peak | `area: 1`, `center: 0`, `fwhm: 1` |
| `pearson_iv` | Pearson IV | peak | `area: 1`, `center: 0`, `width: 1`, `m: 2`, `nu: 0` |
| `split_pseudo_voigt` | Split pseudo-Voigt | peak | `area: 1`, `center: 0`, `fwhm_left: 1`, `fwhm_right: 1`, `eta: 0.5` |
| `split_gaussian` | Split Gaussian | peak | `area: 1`, `center: 0`, `fwhm_left: 1`, `fwhm_right: 1` |
| `split_lorentzian` | Split Lorentzian | peak | `area: 1`, `center: 0`, `fwhm_left: 1`, `fwhm_right: 1` |
| `exp_modified_gaussian` | Exponentially modified Gaussian | peak | `area: 1`, `center: 0`, `sigma: 1`, `tau: 1` |
| `skew_normal` | Skew-normal Gaussian | peak | `area: 1`, `center: 0`, `sigma: 1`, `alpha: 0` |
| `asymmetric_gaussian` | Asymmetric Gaussian (variable width) | peak | `area: 1`, `center: 0`, `fwhm: 1`, `asymmetry: 0` |
| `asymmetric_lorentzian` | Asymmetric Lorentzian (variable width) | peak | `area: 1`, `center: 0`, `fwhm: 1`, `asymmetry: 0` |
| `lognormal_peak` | Log-normal peak | peak | `area: 1`, `center: 0`, `fwhm: 1`, `rho: 1.5` |
| `breit_wigner_fano` | Breit-Wigner-Fano | peak | `height: 1`, `center: 0`, `gamma: 1`, `q: -10` |
| `fano` | Fano resonance | peak | `amplitude: 1`, `center: 0`, `gamma: 1`, `q: 3` |
| `doniach_sunjic` | Doniach-Šunjić | peak | `amplitude: 1`, `center: 0`, `gamma: 1`, `alpha: 0.1` |
| `tch_pseudo_voigt` | Thompson-Cox-Hastings pseudo-Voigt | peak | `area: 1`, `center: 0`, `fwhm_g: 1`, `fwhm_l: 0.5` |
| `hypermet` | Hypermet (Gaussian + tail) | peak | `area: 1`, `center: 0`, `sigma: 1`, `tail_fraction: 0.1`, `tail_slope: 1` |
| `exp_decay` | Exponential decay | generic | `amplitude: 1`, `tau: 1` |
| `exp_decay_2` | Double exponential decay | generic | `amplitude1: 1`, `tau1: 1`, `amplitude2: 1`, `tau2: 10` |
| `exp_decay_3` | Triple exponential decay | generic | `amplitude1: 1`, `tau1: 1`, `amplitude2: 1`, `tau2: 10`, `amplitude3: 1`, `tau3: 100` |
| `stretched_exponential` | Stretched exponential (KWW) | generic | `amplitude: 1`, `tau: 1`, `beta: 0.5` |
| `rise_decay` | Rise and decay exponential | generic | `amplitude: 1`, `t0: 0`, `tau_rise: 1`, `tau_decay: 10` |
| `arrhenius` | Arrhenius | generic | `prefactor: 1e+09`, `ea: 50000` |
| `sigmoid` | Sigmoid (logistic step) | generic | `amplitude: 1`, `center: 0`, `width: 1` |
| `erf_step` | Error-function step | generic | `amplitude: 1`, `center: 0`, `sigma: 1` |
| `arctan_step` | Arctangent step | generic | `amplitude: 1`, `center: 0`, `width: 1` |
| `fermi_dirac_edge` | Fermi-Dirac edge | generic | `amplitude: 1`, `center: 0`, `kt: 0.025` |
| `power_law` | Power law | generic | `amplitude: 1`, `x0: 0`, `exponent: 1` |
| `logarithmic_growth` | Logarithm | generic | `amplitude: 1`, `x0: 0`, `scale: 1` |
| `gompertz` | Gompertz | generic | `amplitude: 1`, `center: 0`, `rate: 1` |
| `planck_wavelength` | Planck black body (wavelength, nm) | generic | `amplitude: 1`, `temperature: 5000` |
| `planck_wavenumber` | Planck black body (wavenumber, cm⁻¹) | generic | `amplitude: 1`, `temperature: 1000` |
| `chebyshev` | Chebyshev polynomial | generic | `c0 … cN: 0`; `metadata: {order: N, x_min: -1, x_max: 1}`, default N=3; set `x_min`/`x_max` to the fitted range |
| `tabulated_background` | Automatic background estimated in the desktop application | generic | `scale: 1`, `offset: 0`; **required** `metadata.x` and `metadata.y`, the stored background table. Normally written by `dump_workflow`, not by hand |

Peak areas and centers are unbounded by default. Positive built-in width lower
bounds are the float64 normal minimum (about `2.225e-308`). `Component.create` clamps initial values to the
function's default bounds; explicit constraint bounds are subsequently validated
against the resulting value. Set sensible positive initial widths and physically
appropriate bounds explicitly. All built-in functions are usable as any component
role. Construction options are distinct from fitted parameters: polynomial
`metadata.order` must be an actual integer from 0 through 50 (not `2.0`, a string,
or a Boolean). Function-declared option defaults are inserted by
`Component.create`; declared option types/ranges are validated before parameter
construction. Python/plugin point-initialization callbacks are not YAML stages.
A spline is a natural cubic spline (a straight line with two nodes). Outside the
nodes it continues as a straight line with the slope at the end node.

Global composition first sums all Add functions and subtracts all Subtract
functions. Multiply, Divide and Convolve then act on that complete sum. Their
fallback order is Multiply, Divide, Convolve, with component ID as a tie-breaker;
use explicit IDs and `operation_order` for a chosen order. This is not a nested
expression language. The legacy `composition_mode` key is ignored; schemas 1, 2
and 3 use the current global roles. YAML list position does not create parentheses.
Convolution uses full FFT integration with absolute uniform X spacing and a
single centered crop for consecutive kernels. A finite, strictly monotonic,
uniform grid is required at every scale. For even-length signals, kernels are
sampled on an odd grid with an exact central lag, removing the half-sample shift;
ascending and descending axes give the same physical center. Kernel coordinates
retain the input-domain midpoint convention. Choose a sufficiently wide, finely
sampled window: finite-window truncation and discretization remain approximations.
Masks and fit ranges select rows after full-grid convolution.

Add/Subtract accumulation uses compensated summation independent of random IDs.
Explicit IDs remain useful for links and operation ordering, rather than for
controlling summation roundoff.

For example, this model evaluates `(constant + gaussian) * response`:

```yaml
models:
  - curve: reference
    operation_order: [response]
    components:
      - {function: constant, id: baseline, parameters: {offset: 0.1}}
      - {function: gaussian, id: band, parameters: {area: 3, center: 0.3, sigma: 1}}
      - function: linear
        id: response
        operator: multiply
        parameters: {intercept: 1, slope: 0}
        constraints:
          intercept: {fixed: true}
          slope: {fixed: true}
```

### W7.1 Shared selectors and preprocessing (1.2.0)

Models, preprocessing steps and the fit plan share curve selection. Use one of
`curve: identity`, `curves: [identity_a, identity_b]`, `curves: all`, `curves:
first`, `curves: last`, or `match: "sample_*"`. A pattern selects matching curve
names and declared aliases/identities using case-sensitive shell matching; it
does not scan autogenerated runtime UUID strings. All/pattern selection follows project
order; an explicit list retains its order. Unknown selectors, duplicate resolved
curves or empty selections raise errors. `all`, `first` and `last` are values of
`curves`, not implicit substitutions inside canonical parameter links. A curve
literally named `first` remains selectable with `curve: first` or `curves: [first]`.

A model entry requires a selector. Preprocessing and fitting default to all curves
when no selector is supplied. Every selected model is constructed independently;
explicit component IDs may repeat across different models, while each model's
IDs remain unique. For a sequential fit, use `models: [{curves: first, ...}]`
to prepare the source only. The first sequential curve is not automatically
fitted; subsequent compatible targets receive propagated components and retain
any deliberately existing target-local functions (see W10).

Each `preprocess` entry permits selectors plus the following operations. Steps run
in listed order after imports and before model construction. Within a step, the
order is transformations, `smooth`, `derivative`, `normalize`, clearing masks,
masking intervals, unmasking intervals, assigning fit ranges, estimating the
`background`, then `average` and `resample` (which create new spectra from the
curves selected by the step). Intervals therefore refer to the transformed X axis,
and the masks and fit ranges of the same step already apply to the background
estimate.

| Key | Contract |
| --- | --- |
| `transformations` | Ordered list of supported scalar, formula, filter or normalisation operations |
| `smooth` | Mapping; reversible smoothing (see below) |
| `derivative` | Mapping; reversible Savitzky-Golay derivative |
| `normalize` | Mapping with `method`; reversible normalisation |
| `clear_masks` | Boolean; true clears existing named masks on selected curves |
| `mask_intervals` | List of finite `[lower, upper]` pairs; inclusive masks |
| `unmask_intervals` | List of finite pairs; clear matching active-mask exclusions |
| `fit_ranges` | List of finite pairs in the X coordinate of this step; replaces the fitting-interval union. A later step that changes X keeps the values and gives a warning |
| `background` | Mapping with `method` and algorithm parameters; adds an automatic background function |
| `average` | Mapping; adds one new spectrum combining the selected curves |
| `resample` | Mapping; adds new series with the selected curves on a common grid |

The pre-processing keys use exactly the desktop Spectrum calculator's operations
(manual, section 7.5):

| Key | Fields (defaults) |
| --- | --- |
| `smooth` | `method: savgol` with `window` (11, odd) and `order` (3, < window); `method: moving_average` with `window` (5, odd); `method: gaussian` with `sigma` (1.0, X units) |
| `derivative` | `order` (1 or 2), `window` (11, odd), `polyorder` (3; at least `order`, below `window`) |
| `normalize` | `method`: `max`, `area`, `minmax`, `snv`; `peak` with `x` and optional `half_width` (0: value at `x`; >0: largest \|y\| within ±half_width); `interval_area` or `interval_mean` with `lower` and `upper` |
| `average` | `method`: `mean` (default), `weighted` (1/σ², needs Y errors) or `sum`; `uncertainty`: `auto` (default), `propagate`, `scatter`, `none`; `interpolation` when X differ: `linear` (default), `pchip`, `cubic`; optional `name` |
| `resample` | `grid`: `common` (default) with `step` `median` (default), `min` or a positive number, or `reference` with `reference` (a curve selector); `method`: `linear` (default), `pchip`, `cubic`; optional `name` for the new series |

The same filters and normalisations can also be listed in `transformations` as
`{operation: smooth, method: savgol, window: 11, order: 3}`, `{operation:
derivative, order: 1, ...}` or `{operation: normalize_snv}` (`normalize_peak`,
`normalize_interval_area`, `normalize_interval_mean`, `normalize_minmax`,
`normalize_snv` with the fields above). Smoothing and derivatives propagate Y
uncertainties exactly and mark them as correlated; fit raw data when you need
unbiased widths and χ². `normalize_interval_area` integrates between exactly the two
limits. `average` and `resample` leave masked points out. `average` adds its spectrum (default name “Average of N
spectra”) to the series of the first selected curve; `resample` adds a series
“<series> (resampled)” per source series. Select the created spectra in later
steps or models with `match` on their names, for example `match: "Average*"`.

```yaml
preprocess:
  - curves: all
    smooth: {method: savgol, window: 11, order: 3}
    normalize: {method: snv}
  - match: "scan_*"
    average: {method: weighted, uncertainty: propagate, name: "Mean scan"}
  - curves: all
    resample: {grid: common, step: median, method: pchip}
```

Scalar transformation `operation` values are `y_add`, `y_subtract`, `y_multiply`,
`y_divide`, `x_add`, `x_multiply`, `normalize_max`, `normalize_area`. The first six
require a finite numeric `value`; normalizations need no value. Division by zero
and invalid normalization inputs fail. `custom_formula` requires `axis: x` or
`axis: y` plus `formula`; `column_formula` requires `target` (`x`, `y` or a
retained column `cN`) and `formula` and can use retained `c1`, `c2`, ... columns,
`${original column label}` references and `^` as power (`custom_formula` does
not accept `^`; use `**`). Both use the restricted expression
vocabulary in W9, never arbitrary Python. For example:

```yaml
preprocess:
  - match: "sample_*"
    transformations:
      - {operation: x_add, value: 0.25}
      - {operation: custom_formula, axis: y, formula: "2*y"}
    mask_intervals: [[531.0, 532.0]]
    fit_ranges: [[500.0, 550.0]]
```

`background` estimates the background of every selected curve with `method`
(`als`, `arpls`, `airpls`, `snip`, `rolling_ball`, `shirley` or `tougaard`) and adds
it to the curve's model as a frozen `tabulated_background` function marked as
background, before the `models` components. The remaining keys are the algorithm
parameters, exactly as in the desktop dialog and the manual (section 8.11), for
example `lam` and `p` (ALS), `lam` (arPLS, airPLS), `half_width`, `lls`,
`smoothing` (SNIP), `radius`, `shape`, `smoothing` (rolling ball), `start`, `end`,
`energy_scale`, `average` (Shirley) and additionally `variant`, `B`, `C`, `D`,
`fit_B` (Tougaard). Widths, radii and window ends are in X units. Write large
numbers as `1.0e6` or quoted `"1e6"` (YAML reads unquoted `1e6` as text, which
CurveMole also accepts). Optional booleans: `fit_scale` and `fit_offset` (free
scale factor/offset in fits; default false), `respect_masks` and
`respect_fit_ranges` (excluded points do not drive the estimate; default true),
`replace` (update an existing, unsubtracted automatic background; default true)
and `subtract` (subtract it from the data right away, recorded exactly like the
desktop **Subtract background** command and revertible there; default false).
`name` renames the function. Unknown keys and out-of-range values fail validation.

```yaml
preprocess:
  - curves: all
    mask_intervals: [[480.0, 520.0]]
    background: {method: arpls, lam: 1.0e6, fit_offset: true}
```

Unmasking one named mask does not override exclusions in other masks or invalid
numeric rows. Fit ranges select a union of intervals; they do not delete data.
Transformations preserve original arrays and are retained in the saved project.
Subtracting arbitrary model backgrounds and curve-to-curve operations still
require Python or the desktop. Static validation checks shapes before preprocessing; execution can
still fail for actual data, formula domains or unavailable retained columns.

## W8. Parameter constraints and links

For a component's `constraints`, keys must be existing parameter names:

```yaml
constraints:
  center: {minimum: -1.0, maximum: 2.0}
  sigma: {minimum: 0.001, maximum: 5.0, fixed: false}
  area: {fixed: true}
```

| Rule | Default when omitted | Contract |
| --- | --- | --- |
| `minimum` | Retain the function parameter's lower bound | Numeric inclusive lower bound |
| `maximum` | Retain the function parameter's upper bound | Numeric inclusive upper bound |
| `fixed` | `false` | Exclude the parameter from optimisation when true |
| `link` | `null` | Restricted mathematical expression with canonical parameter references |
| `link_scope` | `relative` | `relative` or `absolute`; copy behaviour, not expression shorthand |
| `link_reference_scopes` | `[]` | Per-reference copy behaviour; if nonempty must match expression reference occurrences |
| `link_relation` | `equal` | `equal`, `lower`, `upper`, or `similar` |
| `link_tolerance` | `0.0` | Nonnegative finite tolerance; must be positive for `similar` |
| `link_tolerance_mode` | `absolute` | `absolute` or `percent`; percentage must be less than 100 |

The initial parameter must lie inside its final minimum/maximum interval, and
minimum must not exceed maximum. Equality-linked parameters are computed from
their source expression; they are not free. Bound-linked parameters remain free
unless fixed. `lower` means target at least source; `upper` means target at most
source; `similar` keeps target within source ± tolerance. Percentage tolerance
uses `abs(source)*percentage/100`. Dynamic and static bounds are intersected;
empty intersections and link cycles are errors. Non-equality links require one
direct `${curve_id.component_id.parameter_name}` reference, without arithmetic.
Equality links may combine several canonical references in a formula.

**Stable links on fresh imports:** declare `imports[].curve_ids` to give every
referenced curve a stable workflow identity, and explicit component `id` values.
The runner replaces the identity prefix in each `${...}` reference with the
actual imported curve ID before resolving links. For example, with
`curve_ids: [sample_a]` and component `id: peak`, `${sample_a.peak.center}` is a
valid reference. A display alias alone is not expanded inside a parameter
expression. Do not substitute component names for IDs or invent a template
language. The entire project parameter graph is resolved before fitting or
exporting; unknown references, invalid links and cycles therefore fail even when
`fit` is absent. Use global mode when the linked source and target need joint
optimization; a global plan does not create links automatically.

### W8.1 Complete linked global-fit example

Save this as `linked.yml` beside `gaussian.csv` from the repository example. It
imports that file twice to keep the demonstration immediately runnable; for a
real replicate analysis, replace the second path with the second measurement.
Both peak centers are fitted through the source parameter. Background offsets,
areas and widths remain separate.

```yaml
# example: yaml-linked-global
schema_version: 2
name: Linked Gaussian centers
imports:
  - path: gaussian.csv
    config: {delimiter: ",", header: true}
    columns: {x: x, y: [y], sigma_y: sigma_y}
    aliases: [Reference spectrum]
    curve_ids: [sample_a]
  - path: gaussian.csv
    config: {delimiter: ",", header: true}
    columns: {x: x, y: [y], sigma_y: sigma_y}
    aliases: [Second spectrum]
    curve_ids: [sample_b]
models:
  - curve: sample_a
    components:
      - {function: constant, id: background, is_background: true}
      - function: gaussian
        id: peak
        parameters: {area: 3.0, center: 0.3, sigma: 1.0}
        constraints:
          sigma: {minimum: 0.001, maximum: 5.0}
  - curve: sample_b
    components:
      - {function: constant, id: background, is_background: true}
      - function: gaussian
        id: peak
        parameters: {area: 3.0, center: 0.3, sigma: 1.0}
        constraints:
          center: {link: "${sample_a.peak.center}"}
          sigma: {minimum: 0.001, maximum: 5.0}
fit:
  mode: global
  curves: [sample_a, sample_b]
  settings: {solver: local, loss: linear, seed: 1729}
export:
  project: outputs/linked.fitproj
  bundle: outputs/linked-analysis
  versioned: true
```

Run `curvemole validate linked.yml`, then `curvemole run linked.yml --json`.
Inspect `success` and the saved result parameters. The two resolved center values
must agree, and the target estimate is equality-linked rather than free. This
example requires CurveMole 1.1.0: 1.0.1 did not remap workflow curve identities.

`link_scope` and `link_reference_scopes` govern retargeting when a model is copied
through the corresponding Python/desktop operations. They do not change how a
reference is resolved during this YAML runner.

## W9. Custom formula functions

Define formulas before using their identifier as a component `function`:

```yaml
custom_functions:
  - identifier: exponential_decay
    display_name: Exponential decay
    formula: "amplitude * exp(-x / tau)"
    kind: generic
    defaults: {amplitude: 1.0, tau: 2.0}
    bounds:
      tau: [0.001, 1000.0]
    derived:
      half_life: "tau * log(2)"
```

Required keys are `identifier` and `formula`. `display_name` defaults to the
identifier; `kind` defaults to `generic`; `defaults`, `bounds` and `derived`
default to empty mappings. `kind: peak` classifies a function as a peak but does
not rename parameters or automatically establish graphical parameter roles.
Formula variables other than `x` become parameters in alphabetical order;
unspecified defaults are 1.0 and unspecified bounds are unbounded. Each bounds
entry is a two-number `[minimum, maximum]` list. `derived` maps result names to
scalar parameter formulas; derived formulas have no X array. A nonfinite derived
result is reported as unavailable. Invalid symbols or expressions can raise an
expression error and fail an operation; use only parameters declared by the main
formula and check each derived formula on representative parameter values.
In the current release edition, a formula may replace a non-builtin registration,
but builtin identifier collisions are rejected. Choose a distinct identifier for
each custom function. A workflow without an explicit Python registry uses an
isolated registry; a supplied registry remains owned by its caller.
Formula definitions are not arbitrary Python and need no executable-plugin
approval.

**Custom-function persistence:** 1.2.0 copies safe formula definitions into
`Project.custom_functions`, using the project-format `derived_formulas` key, and
`dump_workflow` writes them back as YAML `custom_functions` with `derived`.
Saved projects/model exports therefore retain these safe definitions for later
sessions. This does not embed executable plugin source. The 1.1.0 runner only
registered YAML functions in memory and did not persist their definitions; keep
its original recipe and re-register the definitions before refitting that older
project in a fresh session.

The exact expression vocabulary is:

- Arithmetic `+`, `-`, `*`, `/`, `**`, `%`; unary `+`, `-`, `not`.
- Comparisons `==`, `!=`, `<`, `<=`, `>`, `>=`; `and`, `or`; conditional
  `a if condition else b` (also works elementwise).
- Constants `pi`, `e`, `inf`.
- Functions `abs`, `sqrt`, `exp`, `log`, `log10`, `sin`, `cos`, `tan`, `arcsin`,
  `arccos`, `arctan`, `sinh`, `cosh`, `tanh`, `erf`, `erfc`, `minimum`, `maximum`,
  `clip`, `where`, `heaviside`.

Use `**` for powers, never `^`. Calls use positional arguments only, for example
`where(x > 0, amplitude * exp(-x/tau), 0)`. Attribute access (`np.exp`), subscripts,
imports, comprehensions, arbitrary function calls, string literals and Python
execution are rejected. Keep formulas finite across the actual X domain.

## W10. Fit plan

| Key in `fit` | Default | Meaning |
| --- | --- | --- |
| `mode` | `independent` | `independent`, `sequential`, `global`, or legacy `copy` |
| `curves` | All imported curves | Nonempty selector list; 1.2.0+ also accepts `all`, `first`, `last` |
| `curve`, `match` | Absent; 1.2.0+ | Alternative single-curve or wildcard selection; use only one selector |
| `settings` | `{}` | `FitSettings` keyword arguments, listed below |
| `spectrum_weights` | `{}` | Curve selector → finite positive weight; two selectors for the same curve are an error, and a curve outside the plan gives a warning |
| `equal_contribution` | `false` | Divide each curve's weighted residual by the square root of its retained point count |

Independent fits use each curve's own model and starting parameters.

**Sequential mode uses the first selected curve as an already prepared source;
it does not fit that source.** The source must have a nonempty model with values
already suitable for propagation. Later curves are processed in `fit.curves`
order. The preceding model is cloned with its function identities, values,
structural metadata, bounds, fixed state, links, enabled/background flags and
composition. Source component IDs select which functions continue to propagate.
Missing components are added to each target by ID; an existing target component
with that ID is retained, rather than overwritten, and target-local components
remain. For the usual propagate-and-fit case, define the model only on the source
and leave target models empty. A one-curve sequential plan succeeds with no fit
outputs because there are no subsequent curves.

Default sequential safeguards are active even for the plain `FitPlan` created
by YAML. Residual monitoring pauses when normalized RMSE exceeds the previous
value by both a factor of 2.5 and an absolute increase of 0.02. Parameter monitoring
pauses at a normalized free-parameter change of at least 0.75; its denominator
uses the larger value magnitude or a parameter-specific scale near zero, not
simply the starting value. Failures and nonconvergence also pause. Propagation
flags, monitoring thresholds, exclusions and durable pause/resume are not YAML
fields; use Python `SequentialFitPlan` or desktop sequential controls to configure
them. A pause returns `success: false`; the saved project can retain copied/fitted
state for review, but the YAML runner cannot interactively continue. Inspect the
project or use Python before continuing the sequence. `copy` is an accepted
legacy mode but follows the independent execution branch; use `sequential` for
actual propagation.

Global fits solve all selected curves together. This alone does not make their
parameters shared; sharing requires canonical links using declared stable curve
identities as shown in W8. Spectrum weight multiplies residuals by `sqrt(weight)`;
the default weight is 1.0. `equal_contribution` is point-count scaling, not
automatic noise estimation. Use `use_data_errors: false` to ignore imported
uncertainties/weights during fitting, including their exclusion of unusable
uncertainty rows; intrinsically invalid X/Y remain excluded.

### W10.1 Model comparison (`compare_models`)

`compare_models` fits every listed candidate model independently on each selected
curve and ranks the candidates per curve with AIC, AICc, BIC, their differences,
Akaike/BIC weights and nested-model F-tests (see the manual, "Comparing models").
The curves' own models and any `fit` result are not changed: candidates are fitted
on copies and stored as model candidates of the project (same-named candidates are
replaced), so a saved project opens with the comparison ready in the desktop view.

```yaml
compare_models:
  curves: all                 # optional selector; default all imported curves
  akaike: auto                # auto (AICc when N/k < 40), AIC or AICc
  settings: {loss: linear}    # optional FitSettings; default fit.settings, else defaults
  output: comparison.csv      # per-curve comparison table (.csv comma, else tab)
  summary_output: series.csv  # which candidate wins in how many curves, median deltas
  nested_output: f_tests.csv  # nested-model F-tests
  candidates:
    - name: one peak
      components:
        - {function: constant, parameters: {offset: 0.0}}
        - {function: gaussian, parameters: {area: 1.5, center: 0.0, sigma: 1.0}}
    - name: two peaks
      components:
        - {function: constant, parameters: {offset: 0.0}}
        - {function: gaussian, parameters: {area: 1.0, center: -1.0, sigma: 0.6}}
        - {function: gaussian, parameters: {area: 0.8, center: 1.0, sigma: 0.6}}
```

| Key in `compare_models` | Default | Meaning |
| --- | --- | --- |
| `candidates` | Required, at least two | Each has a unique `name`, `components` (same fields as W7 components) and optional `operation_order` |
| `curves`, `curve`, `match` | All curves | Curves to fit the candidates on |
| `settings` | `fit.settings` or `{}` | `FitSettings` for every candidate fit (W11) |
| `akaike` | `auto` | Criterion for the Akaike deltas, weights and preferred model |
| `output`, `summary_output`, `nested_output` | Absent | Table files, written relative to the workflow |

An automatic background added by `preprocess.background` (without `subtract`) belongs
to every candidate model, as it does to the curve's own model, so all of them describe
the same data. Do not list another background for it in the candidates.

A candidate that cannot be fitted (for example because a start value lies outside its own
bounds), or does not converge, on a curve is left out of
that curve's comparison; the fit, the other candidates and the exports are kept.
It is reported in `warnings` and `failed_candidates`, and in `output` as a row that is
not compared, and `run` ends with exit code 4. `run --json` adds `model_comparison`
with the preferred candidate per curve.

## W11. Complete solver settings and defaults

Only the following built-in settings are passed to `FitSettings`; spell names
exactly. Validation reports an unrecognised setting as an unknown field, and
`run` stops with exit code 3. Do not add GUI-only controls
such as propagation thresholds or Monte Carlo replicate counts here.

Built-in optimizers use dimensionless coordinates based on parameter and data
scales; numerical Jacobians, automatic DE limits and bound diagnostics use those
scales rather than a floor of one physical unit. Positive built-in widths have a
float64 normal minimum (about `2.225e-308`), rather than machine epsilon. Explicit
bounds remain preferable for difficult searches. Extreme overflow, underflow,
nonidentifiability and poor starting values still require scientific judgment.
Optimizer coordinate tolerances, including explicit `x_scale`, apply after this
normalization; supplied Nelder-Mead simplex vertices remain physical parameters.

| Setting | Default | Meaning/accepted values |
| --- | --- | --- |
| `solver` | `local` | `local`, `trf`, `dogbox`, `lm`, `differential_evolution`, `multistart`, `basinhopping`, `dual_annealing`, `nelder_mead`, `powell`, `lbfgsb`, or an enabled registered plugin solver ID |
| `local_method` | `auto` | `auto`, `trf`, `dogbox`, `lm`; local solve/refinement method |
| `loss` | `linear` | `linear`, `soft_l1`, `huber`, `cauchy` |
| `f_scale` | `1.0` | Finite positive robust-loss residual scale |
| `max_nfev` | `1000` | Positive integer evaluation limit |
| `ftol` | `0.0000000001` | Positive least-squares cost tolerance, above machine precision |
| `xtol` | `0.00000001` | Positive least-squares step tolerance, above machine precision |
| `gtol` | `0.0000000001` | Positive least-squares gradient tolerance, above machine precision |
| `x_scale` | `jac` | `jac` or a finite positive scalar |
| `seed` | `1729` | Integer from 0 through 4294967295 |
| `workers` | `1` | Positive integer; multiple processes for independent multi-curve fits |
| `confidence_level` | `0.95` | Parameter interval confidence, strictly between 0 and 1 |
| `absolute_sigma` | `null` | Auto-select absolute covariance scaling from imported Y-error availability; explicit true/false overrides when data errors are used |
| `use_data_errors` | `true` | Boolean: use imported errors/weights; false forces residual-scaled covariance |
| `x_uncertainty` | `effective_variance` | How imported `sigma_x` enters the fit: `ignore`, `effective_variance` (sigma_eff² = sigma_y² + (f′ sigma_x)²) or `odr` (full orthogonal-distance regression with one fitted X shift per point). Only spectra that have `sigma_x` and Y errors (or inverse-variance weights) are affected; see the manual's "X uncertainties" section |
| `de_maxiter` | `400` | Positive integer DE generation limit |
| `de_popsize` | `15` | Positive integer DE population multiplier |
| `de_lower_percent` | `50.0` | Finite positive percentage for automatic lower search limits |
| `de_upper_percent` | `50.0` | Finite positive percentage for automatic upper search limits |
| `de_mutation_min` | `0.5` | Minimum mutation factor; `0 <= min <= max < 2` |
| `de_mutation_max` | `1.0` | Maximum mutation factor |
| `de_recombination` | `0.7` | Recombination fraction in `[0, 1]` |
| `de_tol` | `0.01` | Finite nonnegative relative DE tolerance |
| `de_atol` | `0.0` | Finite nonnegative absolute DE tolerance |
| `nm_xatol` | `0.0001` | Finite positive Nelder-Mead X tolerance |
| `nm_fatol` | `0.0001` | Finite positive Nelder-Mead objective tolerance |
| `nm_adaptive` | `false` | Adaptive Nelder-Mead option |
| `nm_initial_simplex` | `null` | Finite `(N+1) × N` numeric list for N free parameters; do not include fixed/equality-linked parameters |
| `minimize_maxiter` | `0` | Nonnegative integer; 0 keeps the minimizer's automatic iteration limit |
| `powell_xtol` | `0.0001` | Finite positive Powell X tolerance |
| `powell_ftol` | `0.0001` | Finite positive Powell objective tolerance |
| `lbfgsb_ftol` | `2.220446049250313e-9` | Finite positive L-BFGS-B objective tolerance |
| `lbfgsb_gtol` | `0.00001` | Finite positive L-BFGS-B gradient tolerance |
| `lbfgsb_maxls` | `20` | Positive integer maximum line-search steps |
| `lbfgsb_maxcor` | `10` | Positive integer stored correction pairs |
| `ms_starts` | `32` | Integer >= 2; multi-start local fits including the current values |
| `ms_search_scale` | `1.0` | Positive; unbounded parameters are searched within value ± k × parameter scale |
| `ms_cluster_tolerance` | `0.01` | Between 0 and 1; fraction of the search interval for distinct minima |
| `bh_iterations` | `50` | Positive integer basin-hopping jumps |
| `bh_temperature` | `1.0` | Positive basin-hopping temperature in residual-variance units |
| `bh_stepsize` | `0.1` | Basin-hopping jump fraction of the search interval, in (0, 1] |
| `da_maxiter` | `200` | Positive integer dual-annealing iterations |
| `da_maxfun` | `20000` | Positive integer dual-annealing evaluations |
| `da_initial_temp` | `5230.0` | Dual-annealing initial temperature in (0.01, 50000] |

`local` with `auto` chooses an appropriate least-squares method. Explicit LM
(`solver: lm` or `local_method: lm`) is incompatible with bounds and robust loss.
Built-in peak widths (`sigma`, `gamma`, `fwhm`) and `eta` always carry default
bounds, so LM with gaussian, lorentzian, voigt or pseudo_voigt components ends with
`success: false` (exit code 4). Use LM only for models whose parameters are all
unbounded (constant, linear, polynomial, cubic_spline or unbounded formulas). Differential Evolution finds an initial
solution then locally refines it. Finite user bounds take priority over its
automatic search intervals; set scientifically meaningful finite bounds for
difficult searches. Minimisers and local methods have different convergence
properties; inspect results rather than relying only on solver termination.
Multiple-worker independent fits support built-ins and safe custom formulas;
executable plugin model functions cannot be reconstructed automatically in worker
processes. `workers` is not a general parallelisation switch for every mode.

## W12. Output contract and reruns

New fit results record `provenance`: original model/constraint snapshots,
input content hashes, ordered parameters, initial solver coordinates, scales,
resolved solver bounds/method, settings, seeds, function/plugin fingerprints,
CurveMole source identity, Python/NumPy/SciPy versions and backend/thread details.
Profile and resampling outputs also retain their baseline identity and actual
analysis configuration. Historical results created before this feature have no
reconstructible original state. Keep original data and scripts: hashes identify
inputs but do not store a separate copy of every historical dataset.
For checked initial-state replay use the Python `Fitter.replay` interface.
Rerunning YAML or fitting the current optimum is a new calculation.

| Key in `export` | Default | Meaning |
| --- | --- | --- |
| `project` | Absent | Save the generated project; parent directories are created and `.fitproj` is appended when missing (`Cu 0.5` becomes `Cu 0.5.fitproj`) |
| `project_overwrite` | `true`; 1.2.0+ | Allow replacing `export.project`; false refuses an existing project |
| `bundle` | Absent | Export the standard analysis bundle with its default selections |
| `versioned` | `false` | Add UTC `export-YYYYMMDD-HHMMSS` subdirectory under the bundle directory |
| `overwrite` | `false` | Request updating existing bundle files, subject to ownership checks |

These are the only YAML export keys. `project_overwrite` is an addition in 1.2.0; the
stable baseline always uses its existing direct project-save behaviour. Controls such as delimiter, selected bundle
items, portable project copies, saved uncertainty samples, and current-view plot
exports are Python/desktop features, not accepted YAML options.

**Project and bundle replacement differ.** `export.project` saves directly with
`save_project`; it can replace an existing project without consulting
`export.overwrite`. In 1.2.0, set `project_overwrite: false` to refuse replacement,
or choose a distinct project path when a previous file must be kept.
`versioned` applies only to the bundle, not to the project filename.

Bundle exports refuse conflicting files unless updating is requested and
CurveMole can establish ownership. `overwrite: true` is not permission to replace
arbitrary existing files. Each YAML run starts a fresh project and therefore
normally lacks the ownership record from a previous run; fixed-directory reruns
may still be refused even with `overwrite: true`. A readable bundle manifest is
not sufficient proof of ownership. Prefer a new directory or `versioned: true`;
timestamp resolution is one second, so avoid simultaneous exports into the same
versioned parent. Use Python with the saved project when you need its retained
ownership state for a controlled update.

Exports are successive operations, not one transaction. If bundle export fails,
a project saved earlier can remain. If no `export` is present, the CLI/desktop
worker only retains its in-memory project for that run. `run --json` is a summary;
use the saved `.fitproj` or exported result tables/JSON for detailed parameters,
per-curve arrays, covariance, diagnostics and warnings.
Retain the recipe with the saved results. Safe custom formulas are persisted by
current workflows as described in W9; executable plugin source still needs its own
archived manifest, module and dependencies.

## W13. Trusted executable plugins

List manifest files, not Python modules or plugin directories:

```yaml
plugins:
  - plugins/lab_tools.curvemole-plugin.json
```

For the command line, supply each manifest's **plugin identifier**, not a filename:

```bash
curvemole run workflow.yml --trust-plugin org.example.lab-tools --json
```

The identifier above is a placeholder; replace it with the identifier declared
inside your actual manifest. Trusting an identifier runs whatever source carries
it; `run` then warns and reports the source fingerprint. Pass
`--trust-plugin IDENTIFIER=FINGERPRINT` to run only that reviewed source: a changed
plugin is refused (exit code 6). For the desktop runner, first review and enable the
same local plugin through **File > Plugin Manager**. The worker verifies that
the approved manifest/source fingerprint still matches at launch. Merely placing
a path in `plugins` does not authorise execution. Plugins run Python with the
user's permissions. Safe formula functions are a different mechanism.

The workflow does not export plugin source. Keep manifest/source versions and
dependencies with the research record. Plugin-specific solver semantics require
that plugin's own documentation in addition to this core contract.

## W14. Python workflow functions and round-trip limits

The workflow module also exposes:

```python
from curvemole.core.workflow import (
    WorkflowOutcome, dump_workflow, load_workflow, run_workflow, validate_workflow,
)

value = load_workflow("workflow.yml")       # dict; checks root/schema
errors = validate_workflow(value)           # list[str]; static checks, no data import
if errors:
    raise ValueError("; ".join(errors))
outcome = run_workflow("workflow.yml")      # WorkflowOutcome
print(outcome.project.name)
print(outcome.result.success if outcome.result else None)
print(outcome.outputs)                      # list[pathlib.Path]
# In 1.2.0: outcome.imported_files and outcome.warnings are also available.
```

Exact runner signature:
`run_workflow(path, *, trust_plugins: Collection[str] | Mapping[str, str | None] | None = None,
registry: FunctionRegistry | None = None, content: bytes | None = None) -> WorkflowOutcome`.
`content` (1.7.2+) is the file's content when the caller already read and checked it;
`path` still gives the folder of the relative paths.
A `trust_plugins` mapping pins each plugin identifier to its reviewed source
fingerprint (`None` accepts any source). Passing a registry permits caller-provided functions; check such a recipe with
`validate_workflow(value, registry=registry)`. `dump_workflow(project,
path) -> pathlib.Path` writes YAML containing imports and model/component
specifications. Current dumping emits schema 3; the stable 1.1.0 dumper emits schema
2. `WorkflowOutcome` has `project`, `result` (`FitResult | None`),
and `outputs` (`list[Path]`). Since 1.2.0 it also has `imported_files` (`list[Path]`) and
`warnings` (`list[str]`) with empty-list defaults, preserving the original
three-positional-argument constructor. `comparisons` (one `ComparisonResult` per
curve), `series_summary` (`SeriesSummary` or `None`) and `failed_candidates` (a list of
mappings with `candidate`, `spectrum`, `curve_id` and `message`) describe
`compare_models`.

`dump_workflow` is a starting recipe, **not a complete project round trip**. It
does not embed data arrays, transformed data, masks, preprocessing stages, results,
a fit plan, exports or plugin declarations. Since 1.2.0 it includes persisted safe custom-function definitions;
the 1.1.0 dumper did not. It uses original (absolute) source paths
and saved import mappings, or a fallback `data/<curve-name>.csv` path that it does
not create. It does not export the original series structure. A curve originally
selected from one of multiple Y columns must have its dumped mapping checked:
re-importing a stored multi-Y mapping can produce additional curves. Dumped
imports include each saved curve ID in `curve_ids`, and model selectors use those
IDs; on replay the runner maps them to new runtime IDs and remaps parameter links.
This preserves link addressing for correctly matched imports, but does not embed
or guarantee the source data. Review each import mapping and identity list,
insert any missing plugin definitions and the desired `fit` and `export`,
and check constraints before running. Use `.fitproj` for preserving the
actual project state.

## W15. Using the AI YAML audit

The downloadable **AI YAML automation audit** is a standalone copy of this
contract with instructions for an AI author. Upload `ai-yaml-audit.md` to the AI
with your requested analysis, software version, file header/column layout,
representative numeric rows, initial values/bounds and desired output paths. The
AI does not need the CurveMole source for workflows covered here. An audit is a
version-specific implementation inventory and usage contract, not a security
certification or a guarantee that generated scientific choices are correct.

Example prompt:

> Use the attached CurveMole YAML audit as the API contract. I am running
> CurveMole 1.7.3. Create one schema-3 workflow for the attached column
> layout. Use only documented fields
> and function names. Ask for missing scientific assumptions. Return the complete
> YAML, the validate/run commands, the expected outputs, and any limitations.
> If the task needs capabilities missing from YAML, explain why and request the
> Python audit rather than inventing keys.

For scripts, supply `ai-python-audit.md` instead. Supply both audits when the task
combines Python orchestration and YAML execution. Review the generated paths,
models, units, error interpretation and overwrite behaviour; then validate and
run on a small representative dataset. Record the actual version, YAML, input
data and output with the result. For another CurveMole version, obtain matching
audits before asking the AI to adapt a workflow.
