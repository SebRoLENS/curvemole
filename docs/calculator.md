# Spectrum calculator and restoring original data

The Spectrum calculator (**Data > Data Calculator**) is the single place for
pre-processing: arithmetic, operations between spectra, normalisation, smoothing
and derivatives, combining spectra, resampling onto a common grid, the automatic
background and custom formulas. It uses the same native controls and theme as the
rest of CurveMole, grouped into three steps:

1. **Spectra** — choose the active spectrum, the selected spectra, or a group to
   choose separately. The selected-spectra option shows its current count.
2. **Operation** — choose the operation and set only the inputs it needs.
3. **Result** — review what will happen, preview it on the plot and apply.

The Apply and Restore buttons remain accessible while scrolling through a long form.

## 1. Spectra

**Selected spectra** means highlighted rows in the main spectrum list, including
all spectra belonging to a highlighted series. A spectrum's visibility checkbox
controls the graph and is independent of operation selection. An empty selection
disables Apply/Restore; it never falls back to modifying the active spectrum.

**Choose multiple spectra…** retains the separate selection window. It opens when
applying an operation or restoring data. The window supports the active series or
all series, a scrollable spectrum list, and selecting/deselecting all shown rows.
Cancelling it leaves the data and Undo history unchanged. Spectra are never listed
inline inside the Calculator.

## 2. Operation

Click the operation box to open the categorised, searchable picker (the same picker
as for fit functions): type a name, keyword or category (`smooth`, `savitzky`,
`derivative`, `snv`, `blank`, `average`, `grid`…), use the arrow keys and Enter, or
click. Star operations to keep them under **Favourites**; the five most recently
used ones appear under **Recently used**. These lists are stored separately from the
function picker's (settings prefix `calculator_picker`). Operations can be hidden
from the context menu; hidden ones stay reachable through search.

| Category | Operations | Effect of Apply |
| --- | --- | --- |
| Arithmetic | Add to y, subtract from y, multiply y, divide y, shift x, scale x | modifies |
| Between spectra | Add, subtract, multiply or divide by another spectrum, with linear, nearest or cubic interpolation | modifies |
| Normalisation | By maximum, by area, to a value or peak at x, to the area or mean of an x interval, min-max [0, 1], SNV | modifies |
| Smoothing & derivatives | Savitzky-Golay, moving average, Gaussian filter, first and second derivative | modifies |
| Combine spectra | Average (plain or 1/σ² weighted), sum | creates a new spectrum |
| Grid | Resample onto a common grid (linear, PCHIP, cubic) | creates a new series |
| Background | Automatic background… | opens the Automatic background dialog |
| Formulas | Custom formulas and the saved formula library | modifies |

A help pane under the picker explains the selected operation: what it does, what it
is good for, when to avoid it, and its parameters with typical values. Every
parameter field has a tooltip with the same text. For smoothing and derivatives an
orange note repeats the main caveat: smoothing broadens peaks and biases fitted
widths and χ² — fit the raw data and use smoothing mainly for display and peak
finding.

Choosing **Automatic background…** (in the picker, or with Apply) opens the
Automatic background dialog for the spectra chosen in step 1; nothing changes until
a background is added there.

The scientific details (formulas, uncertainty propagation, correlated errors) are
in the manual, section 7.5 and 7.6.

## 3. Result

The result section shows the expression or operation, how many spectra are used,
and states clearly what Apply does:

- **Modifies the chosen spectra** — the step is added to each spectrum's history.
  It can be undone; the original data are always kept and **Restore original**
  removes every step.
- **Creates a new spectrum** (average, sum) — added to the series of the first
  chosen spectrum; the chosen spectra are unchanged. Combining needs at least two
  spectra.
- **Creates a new series “… (resampled)”** — one per series of the chosen spectra,
  all on the same X grid; the chosen spectra are unchanged.

Undo removes created spectra and series again.

**Preview the result on the plot (dashed)** (on by default) draws the result of
the current settings as an orange dashed line over the plot while you change the
parameters, for up to eight spectra (the active spectrum when the separate
selection window is used). The preview is computed on copies, survives plot
refreshes and is removed on Apply, when the option is turned off or when the
calculator is closed. If the settings cannot be applied (for example a window
longer than the spectrum) the reason appears under the option instead.

## Restore original

A dedicated **Restore original data** icon sits directly beside **View options**
in the same toolbar group. Its menu offers the active spectrum, the selected
spectra, and the separate multiple-spectrum chooser. Restore remains available
inside the Calculator and uses the scope selected there.

Restoration uses the same operation as the existing Calculator: it removes recorded
data transformations and recomputes the original imported data. A batch is one
Undo action, so Undo restores the previous processing state for all affected
spectra. View options changes only the graph display; it does not restore data.

## Automation

The same operations are available without the desktop: in Python
(`curvemole.core.calculator.apply_smoothing`, `apply_derivative`,
`apply_normalization`, `curvemole.core.preprocessing.combine_curves`,
`resample_curves`) and as YAML workflow preprocessing steps (`smooth`,
`derivative`, `normalize`, `average`, `resample`; see the workflow reference, W7.1).

## Autoscale for new projects

New projects start with **Autoscale** enabled in **All points** mode. Turning it off
is saved with that project. Opening an existing project retains its saved choice;
older projects without an Autoscale setting retain their previous manual-view
behavior. Creating another new project starts with Autoscale enabled again.
