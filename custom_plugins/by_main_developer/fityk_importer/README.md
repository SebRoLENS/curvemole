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
Constant, Linear, Quadratic, Cubic, Polynomial4–Polynomial6 and Spline. It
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

An older script referencing a separate plain text X/Y file also works if that
file is available relative to the script; basic column selectors are supported.
For reliable import, save a **state** in Fityk so the points are embedded.

Fityk custom functions, functions written directly in the model of a script,
expression links, zero-shift functions, data transformations, `guess` and
script-defined active ranges are not converted. The other peak functions of Fityk
(Pearson7, Split…, EMG, LogNormal, DoniachSunjic…) are not supported yet. Their
omission is reported in the import result (up to 12 messages) and stored under
`ui_state.plugin_data[...].last_import.warnings`. The original Fityk file remains
the authoritative record for these parts. Files must be UTF-8; others are read as
Latin-1, with a warning. CurveMole does not inherit Fityk fit
statistics; fit again after checking the imported model.

Installation: In CurveMole open **File → Plugin Manager → Choose folder**,
choose this folder (or its parent) and **Scan**, then review and trust the plugin.
The code uses only CurveMole's installed dependencies.
