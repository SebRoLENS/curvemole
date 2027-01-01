# Fityk project importer

Adds **File → Plugins: Importers → Fityk project (.fit)**. Choose a Fityk
project saved with **Save state** / `info state > project.fit`. The import adds
one CurveMole series containing the saved spectra. It does not run the Fityk
script or modify the original file. Import is one CurveMole undo step.

A new project opens in **Autoscale → All points**. Excluded samples stay visible
in grey, with boundaries at the ends of each excluded interval. Select a
spectrum to see its saved components and their sum. **View unmasked** zooms
to the active data. The importer keeps the point uncertainties and initially
hides error bars on new projects and on dense imports.

The importer reads embedded X/Y points, positive point standard deviations,
the Fityk active-point flag (as a CurveMole mask), titles and supported models:
Gaussian, Lorentzian, PseudoVoigt and Voigt (including their area variants),
Constant, Linear, Quadratic, Cubic, Polynomial4–Polynomial6 and Spline, and the
functions of the table below. It
preserves the supported numeric values, the limits of parameters that convert
directly (positions, widths, areas, background coefficients) and parameters shared
through the same Fityk variable. Height-based
peaks are converted to CurveMole's area/width parameters; the conversion
preserves Fityk's Voigt peak height and PseudoVoigt shape. A negative width, which
Fityk fits can produce, becomes the positive width of the same curve.

These differences are reported when the file is imported, because a new fit has
other free parameters or weights than in Fityk:

- a parameter computed from others (`$w2 = $w*1.5`) keeps its value and becomes
  independent; it stays fixed only if everything it depends on is constant;
- limits or fixed values of a peak *height*, or of a Voigt *shape*, have no
  equivalent among CurveMole's parameters. A height shared by several peaks does
  not link their areas;
- limits that exclude the saved value are dropped and the value is kept;
- points with a zero or invalid uncertainty are left out of fits, and the others
  keep theirs. Points saved as `nan` or `inf` are imported but not used;
- a data file without uncertainties is imported unweighted, while Fityk uses
  `max(1, sqrt(y))`;
- outside its first and last node, a Spline continues differently.

## Functions converted since version 1.3

Only exact conversions are made; the formulas are those of the
[Fityk source](https://github.com/wojdyr/fityk/blob/v1.3.2/fityk/tplate.cpp). A
function outside the stated conditions is left out and reported.

| Fityk | CurveMole | Conditions |
|---|---|---|
| SplitGaussian, SplitLorentzian | Split Gaussian, Split Lorentzian | |
| SplitPseudoVoigt | Split pseudo-Voigt | `shape1` and `shape2` are the same variable, or equal constants, in [0, 1]: CurveMole has one shape for both sides |
| Pearson7, Pearson7A | Pearson VII | `shape` from 0.55 to 1000 |
| EMG | Exponentially modified Gaussian; with `d` < 0 (tail towards lower x) Hypermet with a fixed tail fraction of 1 | `c` > 0 |
| LogNormal, LogNormalA | Log-normal peak | `asym` between −2.99 and 2.99 |
| DoniachSunjic | Doniach-Šunjić | `f` < 0 and `a` from 0 to 0.95. With `f` > 0 Fityk's tail is towards lower x, the opposite of CurveMole's |
| Sigmoid | Constant (`lower`) plus Sigmoid (`upper` − `lower`) | none; the constant is omitted if `lower` is fixed at 0 |
| ExpDecay | Exponential decay | `t` > 0 |
| Polyline | Cubic spline with two nodes (a straight line) | exactly two nodes; before CurveMole 1.7.1, also no data beyond the nodes, where those versions do not continue the line |

A new fit keeps the parameters within the limits of the CurveMole function. For
example, the tail of an EMG cannot change side, and the `shape` of a Pearson7 stays
between 0.55 and 1000. Far in the tail of an EMG, about 37 `c` from its centre, Fityk
returns 0 instead of its own formula; CurveMole calculates the formula, and the
import says so if the data reach that region. Fityk uses `asym` = 0.001 when it is 0,
and so does the import.

An older script referencing a separate plain text X/Y file also works if that
file is available relative to the script; basic column selectors are supported.
For reliable import, save a **state** in Fityk so the points are embedded.

A file can replace a built-in function of Fityk (`undefine Gaussian`, then `define
Gaussian(…) = …`). Functions created with the new definition are not converted, and the
import says so, unless its formula is written as Fityk's own (spaces do not matter).

Fityk custom functions, functions written directly in the model of a script,
expression links, zero-shift functions, data transformations, `guess` and
script-defined active ranges are not converted. SplitPearson7, SplitVoigt, FCJAsymm,
PielaszekCube and a Polyline with more nodes have no exact equivalent in CurveMole. Their
omission is reported in the import result (up to 12 messages) and stored under
`ui_state.plugin_data[...].last_import.warnings`. The original Fityk file remains
the authoritative record for these parts. Files must be UTF-8; others are read as
Latin-1, with a warning. CurveMole does not inherit Fityk fit
statistics; fit again after checking the imported model.

Installation: In CurveMole open **File → Plugin Manager → Choose folder**,
choose this folder (or its parent) and **Scan**, then review and trust the plugin.
The code uses only CurveMole's installed dependencies.
