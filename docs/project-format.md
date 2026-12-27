# `.fitproj` format version 5

A project is an ordinary ZIP archive:

```text
manifest.json
history.jsonl
results/arrays/<index>.npy
data/<curve-id>/original_x.npy
data/<curve-id>/original_y.npy
data/<curve-id>/sigma_y.npy              optional
data/<curve-id>/weights.npy              optional
data/<curve-id>/masks/<mask-id>.npy
data/<curve-id>/transformations/*_operand.npy  optional
```

`manifest.json` contains `format`, `schema_version`, application version, project
metadata, model graphs, UI/export state, and a SHA-256 map for every
binary payload and the history stream. NumPy arrays are loaded with `allow_pickle=False`. A save is written
to a temporary sibling, reopened and validated, then atomically replaces the target.

## Numerical results and history

Version 3 stores fit-output arrays, covariance/correlation matrices and raw
uncertainty samples as binary NumPy payloads. JSON refers to each payload using
`{"__curvemole_array__":"results/arrays/000000.npy"}`. Repeated references to the
same array share one payload and one loaded buffer. User dictionaries with a
reserved marker key are escaped with `__curvemole_literal_dict__` so their content
is never interpreted as an array reference. Array dtypes and numeric bits are
preserved, including signed zero and non-finite numerical-array values.

Version 4 preserves independent-fit covariance and correlation as
`{"block_diagonal": [array_reference, ...]}`. Blocks follow the order of
`free_parameter_paths`; their sizes define the offsets. Off-block entries are
zero. Global fits retain a single dense matrix. Versions 1–3 remain readable,
but version 4 archives require a reader supporting block matrices. CSV matrix
exports retain the full rectangular layout and are streamed row by row.

The project's `fit_history` field contains
`{"storage":"history.jsonl","count":N}`. The referenced UTF-8 stream contains one
JSON record per line. All records are retained. The application keeps untouched
records compressed in memory and streams them when saving, instead of retaining
every historical Python object or building one large JSON string.

Schema 5 adds `model_candidates`: per spectrum (`{curve_id: [candidate, ...]}`) the
named alternative models saved for model comparison. Each candidate stores its id,
name, origin (`manual`, `series` or `workflow`), a `Model.to_dict` snapshot of the
fitted model, its fit statistics (`N`, `k`, `chi_square`, `RSS`, `R_squared`,
`negative_twice_log_likelihood`, `likelihood_parameters`), the fitted parameter
values and standard errors, the fit settings and timestamp, and a data
`fingerprint` (fit-input hash, number of fitted points, use of data errors, loss,
noise-scale treatment, spectrum weighting, and when known the masked-point count,
fit ranges and transformation list). Its `x`, `observed`, `fitted` and `residual`
arrays are stored as `.npy` payloads like other numerical results. Candidates of
spectra that are no longer in the project are not saved. Projects with schema 4 or
older simply have no candidates.

Schema 5 also adds the `x_uncertainty` field (`ignore`, `effective_variance` or `odr`) to
every saved fit setting, and fit provenance records `x_error_hashes` (SHA-256 of the
sigma_x used) when X uncertainties can enter the fit. Older archives load unchanged:
stored fit results and replay records without the field are read as `ignore`, which is
what those fits did, while saved fit plans that are re-run use the current default
(`effective_variance`, which only matters for spectra with sigma_x). Older CurveMole
versions treat version 5 archives as newer files (read-only) and may not restore their
fit settings.

Version 1 and 2 projects remain readable; legacy JSON uncertainty samples are
restored into float64 arrays without reducing precision. Save a backup before
opening a project with older software: newly saved version 5 projects require a
CurveMole version that supports schema 5 model candidates. Model and YAML workflow formats remain
at schema 2. No project archive contains or executes Python pickles.

CRC and SHA-256 checks read ZIP members in bounded chunks. Partial recovery can
retain everything that is still readable: a damaged result, history, uncertainty,
weight, mask, column or transformation array never hides the intact spectra.
The desktop application offers it when a project cannot be opened normally and lists
what was lost, as does `curvemole inspect`; from Python use
`load_project(path, partial_recovery=True, problems=messages)`. Recovered archives open
read-only for inspection and Save As. A spectrum that lost sigma values, weights, masks or
transformations keeps its original data and is marked as modified, because its
recorded fit used the lost data.

## Retained import columns

Curve metadata optionally contains `column_keys`, `column_labels` and `column_axes`.
Original arrays are stored as `data/<curve-id>/columns/<index>.npy`, in column_keys
order, covered by archive checksums. Curves without these optional keys remain
readable. `column_formula` transformations store a target and restricted expression;
replaying the transformation stack reconstructs both plotted and auxiliary columns.
Use a CurveMole build supporting this feature to reopen transformed projects.

## Recorded steps and calculation rules

A project stores the original data and the list of transformations, and replays them
when it is opened. A recorded fit is current only while the replayed data are identical
to the last bit, so a corrected calculation never changes a step already recorded: new
steps carry an entry in their `parameters`, and steps without it are replayed with the
rule they were recorded with.

| Entry (since 1.7.2) | Steps | Meaning | Opened by 1.7.1 |
| --- | --- | --- | --- |
| `accurate_errors: true` | `custom_formula`, `column_formula` | The propagated error is also right for values much smaller than their error | Opens. The entry is ignored: X, Y and all other errors are the same, but the errors of such values can differ, and a fit of such data can appear as not current |
| `interpolate_limits: true` | `normalize_interval_area` | The area is integrated between exactly the two limits | Refuses the whole project ("Interval normalisation: unknown parameter(s) interpolate_limits"), because it would otherwise show different Y values |

## Model composition

Version 2 records `composition_mode` and `operation_order` on each model.
`global` mode pools Add/Subtract functions, then applies the component IDs in
`operation_order`; remaining factors default to multiplication, division, then
convolution. Function insertion and display order are independent of this order.
CurveMole 1.1.0 uses these global roles for every loaded model, including legacy
`ordered` metadata and files without composition metadata. Insertion order does
not create a nested expression. Version 1 archives remain readable.

The same version 2 composition fields are retained in `.fitmodel` files and YAML
workflows. Older software does not implement global composition and must not be
used to recalculate these models. Legacy YAML schema 1 remains supported using
the current global composition semantics.

## Automatic backgrounds

An automatic background is an ordinary component with `function_id`
`tabulated_background`, parameters `scale` and `offset`, and `is_background`
true. Its `metadata` keeps `automatic_background` (metadata format, currently 1),
`algorithm`, `algorithm_parameters` (validated, with defaults filled in),
`respect_masks`, `respect_fit_ranges`, `source_hash` (SHA-256 of the curve's X/Y
at estimation time, used to report stale estimates) and the evaluated table as
plain JSON number lists `x` (ascending) and `y`. The same record is stored in
`.fitmodel` files and YAML dumps. This is an additive change: the project and
fit-model schema versions are unchanged and older projects load unchanged. A
CurveMole release without this function opens such projects, but cannot evaluate
that component and reports it as an unknown function.
