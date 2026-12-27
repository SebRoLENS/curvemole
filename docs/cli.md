# Command-line interface

List functions:

```bash
curvemole functions list
```

Fit one file and save a project:

```bash
curvemole fit spectrum.csv --x wavenumber --y absorbance \
  --function gaussian --background linear --output result.fitproj
```

`--output` always names a `.fitproj` file (the suffix is appended
when it is missing: `r2.dat` gives `r2.dat.fitproj`). An existing file is never replaced: the command stops with exit code 2 before
reading the data, unless `--force` is given.

Run a reproducible workflow:

```bash
curvemole run workflow.yml --json
```

`fit` and `fit-series` initialise peaks from the automatic suggestions. Use
`--peaks N` to fit the N most prominent peaks (a warning reports additional
candidates; if fewer than N are found, only those are fitted, also with a warning), and `--sigma-y COLUMN` to weight the fit with Y standard
uncertainties. `--sigma-x COLUMN` adds X standard uncertainties, which enter the fit
as chosen with `--x-uncertainty` (`effective_variance`, the default, `odr` for full
orthogonal-distance regression, or `ignore`); they need `--sigma-y`. The text output lists parameters as `spectrum / function / parameter:
value ± standard error`; `--json` adds the same readable `label` to every parameter.

Compare the model candidates saved in a project (see the manual, "Comparing
models"):

```bash
curvemole compare-models result.fitproj --output comparison.csv --summary-output series.csv
```

It prints, per spectrum, k, N, AIC, AICc, BIC and their differences, which
candidate each criterion prefers, the reason any candidate was not compared, and
nested-model F-tests. `--curve NAME_OR_ID` (repeatable) limits the spectra,
`--akaike auto|AIC|AICc` chooses the Akaike criterion used for deltas and weights
(`auto` uses AICc when N/k < 40), and `--json` returns the full tables.
A `.csv` output is comma-separated; any other suffix is tab-separated text. Existing
tables are replaced only with `--force` (exit code 2 otherwise). When several spectra
share a name, `--curve` needs the ID: the error message lists them.

`curvemole formats` lists the supported data formats; its first column is the key for
`--format`. Other commands are `gui`, `export`, `inspect`, and `validate`. Run
`curvemole <command> --help` for every option.

`curvemole export PROJECT DIRECTORY` writes the analysis bundle. Choose items with
`--only`/`--exclude` (comma-separated; `--list-items` prints them; for example
`--only fit_statistics` writes only `fit_statistics_by_spectrum.csv`, one row of
fit statistics per spectrum and per global fit), the CSV delimiter
with `--delimiter comma|semicolon|tab`, and leave uncertainty samples out of the
project copy with `--no-uncertainty-samples`. `manifest.json` and
`datapackage.json` (the schema of every CSV table) are always written.

The packaged desktop application (AppImage, macOS app, Windows installation) runs
the same commands when its first argument is a command or a global option, for
example `./CurveMole.AppImage export analysis.fitproj out`.

Automation mode never prompts. Data go to stdout, logs and actionable errors go to
stderr, and exit codes distinguish:

| Code | Meaning |
|---|---|
| 0 | Success |
| 2 | Usage error, including an output that already exists without `--force` |
| 3 | Data error, including a missing or unreadable input file (`run`: 6 for a missing input file or a pattern without matches) |
| 4 | The fit did not succeed (`"success": false`, e.g. a paused sequential fit), or a workflow comparison candidate could not be fitted |
| 5 | Project or model file error |
| 6 | Plugin or other domain error |
| 10 | Unexpected failure (add `--verbose` for the traceback) |

JSON output is standard JSON: non-finite numbers such as infinite parameter bounds
are written as `null`.

Exported YAML workflows include an optional `curve_ids` list alongside each
import's display `aliases`. Models refer to these unique identities, and loading
remaps every parameter-link reference to the newly imported curves, including
absolute references. A display name may therefore be repeated without ambiguity.
Older workflows without these fields still load; ambiguous display names must be
replaced with unique aliases. Regenerate an older exported workflow with links
if it lacks the original curve identities needed for remapping.
