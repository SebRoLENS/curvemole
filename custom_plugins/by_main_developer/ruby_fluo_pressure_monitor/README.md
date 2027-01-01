# ruby_fluo_pressure_monitor

**[Download the latest validated plugin ZIP](https://github.com/SebRoLENS/curvemole/releases/download/community-plugins-latest/ruby_fluo_pressure_monitor.zip)**

Extract the ZIP and select the enclosed plugin folder in CurveMole’s Plugin Manager.

Fits ruby fluorescence spectra with **two pseudo-Voigt peaks,
independent free FWHM values and a fixed mixing parameter η = 0.5**. It estimates
a linear background, refines the doublet and calculates pressure from R1, the
peak at the longer wavelength. All processing is local.

## Requirements and installation

Requires **CurveMole 1.5.0 or later**. The panel refreshes from a copy of only the
active spectrum, linked models and this plugin's settings. CurveMole 1.7.1 and earlier
copy all models, so in projects where that is slow the panel refreshes less often;
model edits then appear within 3 seconds. Polling pauses while the panel is hidden.
The plugin declares one **Ruby fluorescence** series per project. CurveMole preserves
the series after a user rename.

1. In **File > Plugin Manager > Choose plugin folder…**, choose this directory.
2. Select `ruby_fluo_pressure_monitor`, review its source and choose
   **Review and trust selected plugin…**.
3. The monitor opens automatically as a docked CurveMole panel when enabled.
   Reopen it from **View > Panels > Ruby fluorescence: monitor — temperature / Start / Stop**.
4. Choose the acquisition folder and set **Filename contains**, e.g. `ruby`.
5. **Sample temperature** defaults to **296 K (22.85 °C)**. With a ruby spectrum
   selected it shows that spectrum's saved temperature. Editing it saves to that
   spectrum on Enter or focus loss, and marks its pressure as needing recalculation.
6. **Calibration and fit settings…** selects Mao–Xu–Bell (1986) or IPPS
   Ruby2020 and edits the selected spectrum's settings.
   A value you **edit** also becomes the default for subsequent acquisitions. The
   spectrum's other settings do not: selecting, reviewing or recalculating an older
   spectrum, or pressing **Start** while it is shown, never changes the acquisition
   defaults. The panel shows the temperature and scale that new acquisitions will use.
7. Click **Start**. Enable **Also import existing matching files** if needed.
   The panel displays running status and the active ruby spectrum's pressure.
8. Click **Stop** to stop acquisition processing. Existing spectra remain editable.

For custom column mappings, settle delay, changed-file imports or retrying failures,
use **File > Automatic folder import…**, selecting the ruby workflow and the same
filename substring. The monitor panel also controls a ruby session started there.
The panel's direct Start uses columns 1/2 and a two-second stable-file delay.

### Manual corrections while monitoring

Select a spectrum and edit its masks and model using CurveMole's normal tools.
The background parameters keep the constraints used by the automatic fit. There is no
special mask button, temperature-apply button, or selection-apply checkbox.
Monitoring continues throughout manual review. By default, new acquisitions do
not steal the spectrum being edited; the first acquisition is shown if no spectrum
was active. **Show new spectra automatically** is optional.

Each spectrum owns its temperature, calibration, model, masks, and **last calculated
pressure with uncertainty**. Selecting an earlier spectrum restores its temperature
in the field and shows its own pressure prominently:

- **Green:** the saved calculation matches this spectrum's current inputs.
- **Amber + warning:** settings, data, masks or model changed. The previous value
  remains visible, with its original calculation temperature, until recalculated.
- **Recalculate** evaluates pressure from the current R1 center and displayed
  temperature and pressure scale. With **Calculate full pressure uncertainty**
  checked, it also calculates the uncertainty components in the background.
  The result is saved for this spectrum only.

Run CurveMole's normal **Fit** after changing masks/model parameters if you want a
new optimized fit. Recalculate keeps the workspace's peak detection, masks and
fitted model. It can also evaluate a manually adjusted center. In that case fit
uncertainty is unavailable until a fresh fit. A temperature-only change needs no
spectral refit. Even after a manual Fit, pressure remains flagged until Recalculate.

New files are automatically fitted and get their initial pressure without pressing
Recalculate. Existing spectra and their edits are never overwritten. Save the
`.fitproj` project to retain all per-spectrum edits, last calculations and pending
recalculation states. Undo/redo restores settings/calculations too.

Reports and CSV exports contain the last explicit calculation, with
`needs_recalculation` and `pending_temperature_K` fields so an old result cannot
silently pass as current. Legacy measurements without a calculation fingerprint
are conservatively flagged until Recalculate is pressed.

The filename match is a case-insensitive **substring**: `ruby` accepts `ruby.0`,
`ruby_0.spe`, `test_RUBY_47.spe` and `myruby.spe`, but excludes `sample.spe`.
Only the chosen directory is scanned; subdirectories, temporary files and symbolic
links are excluded. The plugin independently checks the configured name filter.

Monitoring never starts by default. Closing the control panel keeps a started
session running; switching projects stops it. Files must remain stable for the
configured delay (default 2 seconds). Failures appear in the log and are retried
when the file changes or when **Retry failed files** is pressed. Changed-file
import is opt-in and adds a new spectrum instead of overwriting previous data.
Each acquisition is undoable.

## Fitting workflow

The X axis must be increasing wavelength in **nm**. An axis labelled with another
known unit (for example cm⁻¹ or eV) is refused; a missing unit is accepted. Search limits, prominence,
allowed peak separation and width limits are configurable.

1. Detect a candidate doublet and estimate initial widths from the data.
2. Exclude neighborhoods around both peaks (default ±2 estimated FWHM,
   clipped by the outer margin) and fit a straight background to **all remaining
   valid points in the search interval**.
3. **Invert that band mask within the search interval**: include the previously
   excluded band neighborhoods and exclude the background points. Originally
   invalid/user-masked samples stay excluded. Fit the two pseudo-Voigt peaks on
   top of the fitted line; widths remain free and η is fixed (default 0.5).
4. The straight background is **fixed by default** after its first fit. Legacy
   settings are migrated to this default. Advanced settings can explicitly enable
   joint background refinement if desired. The stored model keeps the same
   constraints as the recorded fit. Unlocking the line for manual refinement
   changes the model and requires a new fit before uncertainty analysis.
   At ±2 FWHM a Lorentzian tail is still about 6% of the peak, and a curved
   background is not a line, so the fixed line can be biased. After each fit the plugin
   repeats the peak fit with the line free, only as a check: if the pressure would
   change by more than 2σ (and 0.001 GPa) it warns and reports both values. The
   result itself does not change unless you turn off **Fix the background…**.
5. Use the longer-wavelength center, R1, for pressure calculation. The final band
   mask remains active and editable; it is never reinstalled over manual edits.

### Pressure uncertainty

The panel, import log, report and CSV include pressure and its **1σ fit uncertainty**.
For wavelength-corrected center `L = R1 − thermal_shift`, the propagation is

`u(P) = abs((A / lambda_ref) * (L / lambda_ref) ** (B − 1)) * u(R1)`
(for Ruby2020, `abs(A / lambda_ref * (1 + 2 B (L / lambda_ref − 1))) * u(R1)`).

`u(R1)` is the center's standard error from CurveMole's fit covariance, including
its correlations with other free fit parameters. This is first-order uncertainty
propagation ([NIST](https://physics.nist.gov/cuu/Uncertainty/combination.html)).
It excludes temperature, wavelength/reference calibration and pressure-scale
uncertainties; a fixed background is treated as exact, so its first-stage fit
uncertainty is not propagated. Thus it is **not a total measurement uncertainty**.
If R1 is fixed or covariance is unavailable, the UI says uncertainty unavailable
and the CSV field is blank; it never invents a zero uncertainty. After mask/model
edits, the saved pressure and uncertainty remain visible with a stale warning.
Recalculate after a fresh fit updates both; without a refit, the new pressure
can be evaluated but no fit uncertainty is claimed.

The fit covariance assumes **independent noise** in neighbouring points. Smoothing,
interpolation or the detector's resolution correlate them, and u(R1) is then too
small. The plugin measures the autocorrelation ρ(k) of the background residuals of the
complete model (the peaks, whose tails reach the background, are subtracted), after
removing smooth structure with a local quadratic over 75 points. It warns with the factor
`√(1 + 2 Σρ(k))` when the correlation is significant and the factor is above 1.2. If a misfit
of the peak shape or background, not noise, dominates the residuals under the peaks, it has
already enlarged u(R1): the factor is then reduced accordingly, and there may be no warning.
The check needs at least 150 contiguous background points on one side of the doublet; with
fewer it is not made, nor for a calculated spectrum without any noise. **Correct the fit uncertainty for correlated noise** (off by
default) multiplies the fit uncertainty by that factor. In simulated spectra with
first-order autoregressive noise (ρ = 0.6) the uncorrected uncertainty was about half
the true scatter; the corrected one agreed with it within a few percent. The block
bootstrap below covers only the separately fitted line, not this effect.

**Calculate full pressure uncertainty** is off by default. Enable it for
new acquisitions or for a previously fitted ruby. The pressure appears as soon
as the fit is ready, with `± ?` while uncertainty runs in the background. The
panel then shows the combined uncertainty and how many bootstrap replicas
completed, or explains why the result is unavailable. A result that is ready while
CurveMole runs a fit or an analysis is stored as soon as that ends.

**Configure uncertainty** saves the settings in the current project. It controls
the number of replicas (500 by default), block length (automatic or set in
samples), random seed, minimum percentage of successful replicas, and maximum
fit evaluations per replica. Leaving the evaluation limit at its default reuses
the original fit's limit. The settings apply to new acquisitions and when
recalculating existing spectra.

- For a fixed background, moving-block residual draws (500 by default) resample the recorded
  background regions without crossing masked gaps. Each replica perturbs the
  fixed line coefficients and refits the peaks on unchanged peak intensities.
  The pressure spread estimates the uncertainty of the separately fitted line.
  When both line coefficients are fitted with the peaks, the fit covariance
  already includes that contribution.
- The published pressure scale accuracy is ±5% for Mao–Xu–Bell as assessed by
  Hemley et al. (2005), and ±2.5% for IPPS Ruby2020. Within each scale's pressure
  range and with its published coefficients, the plugin treats these bounds as
  rectangular Type B uncertainties and divides by √3. It combines the fit,
  background and scale terms in quadrature, assuming independence. The scale
  term is shared by measurements using the same calibration. Down to −0.25 GPa, where
  a ruby at ambient pressure can fall, the scale term uses |P|.
- **Temperature, λ₀ and wavelength calibration** often dominate below a few GPa, but only
  you know them. Enter their standard uncertainties (1σ) in **Calibration and fit
  settings…**; 0 means unknown, and the result then names what is not included. Near
  room temperature and ambient pressure 1 K is about 0.019 GPa and 0.01 nm on λ₀ is
  about 0.027 GPa. They are propagated to first order and added in quadrature.
- If λ₀ was measured **with the same instrument**, tick that option: a calibration error
  then moves R1 and λ₀ together, and only the small part `(1 − λ/λ₀)` of it remains.
  Errors of λ₀, calibration and scale are common to all spectra that share them: they do
  not average out, and they largely cancel in differences between such spectra.

The panel and exports retain the individual contributions and give the reason
when an uncertainty cannot be calculated. Without entered values the calculation excludes
the instrument's wavelength calibration, temperature and reference wavelength uncertainties.
A negative pressure is flagged when it is below zero by more than 2σ and 0.02 GPa.

Unresolved doublets or failed fits retain the raw acquisition and an error without
a pressure. Strong overlap, parameters at bounds and solver diagnostics are flagged
for inspection. No imported spectrum is used to determine a reference calibration
or an unknown temperature.

## Temperature corrections and pressure scale

| Correction | Allowed range | Form |
|---|---|---|
| Ragan et al. (1992) | 15–600 K | Cubic R1 wavenumber converted to wavelength |
| Datchi et al. (2007), piecewise | 15–600 K | Plateau below 50 K; cubic to 296 K; linear above 296 K |
| Datchi et al. (2007), high-temperature cubic | 296–600 K | Cubic in T−296; original source extends to 900 K |

Both sample and reference temperatures must be in the selected correction's range.
This plugin limits operation to 600 K and does not extrapolate temperature.
These choices are not an exhaustive catalog of historical ruby calibrations.
Relative to 296 K, Ragan and Datchi differ by about 0.07 nm (0.2 GPa) at 15 K, 0.10 nm
(0.3 GPa) at 50 K and 0.07 nm at 500 K. Below 50 K the plugin warns: the Ragan cubic turns
back below 49.5 K (up to 0.025 nm), and the piecewise Datchi correction jumps by
0.0095 nm at 50 K, as published.

The default pressure scale is **Mao–Xu–Bell (1986)**, with A = 1904 GPa and
B = 7.665. Its default ambient-pressure reference is **694.281 nm at 296 K**,
from Datchi et al. (2007). Room temperature (296 K) is a default assumption,
not a temperature measurement; enter the actual temperature when known.

```text
thermal_shift = f(sample_temperature) − f(reference_temperature)
corrected_wavelength = R1_center − thermal_shift
P = A/B × [(corrected_wavelength/reference_wavelength)^B − 1]
```

**Reference λ₀.** Both scales depend only on λ/λ₀, so λ₀ belongs to the ruby, the instrument
and the temperature, not to the scale. The two defaults differ (694.281 and 694.25 nm):
switching scale therefore also shifts the pressure by about 0.085 GPa, even at ambient
pressure. The settings show this warning, and every result states the λ₀, temperature and
X-axis convention used. **Use the Mao–Xu–Bell λ₀ below for both scales** removes the
difference; it is off by default. Best practice, also recommended by Shen et al., is to
measure λ₀ on a ruby from the same batch at ambient pressure, under the same conditions,
and enter it with its temperature.

**Air or vacuum.** The X axis and λ₀ must be wavelengths in the same medium. The default
λ₀ values agree with wavelengths in **air** (694.281 nm in air is 694.473 nm in vacuum); Shen
et al. do not state the medium. An axis in vacuum, or computed as 10⁷/ν̃ from absolute
wavenumbers, used with these defaults adds about **0.53 GPa**. Either enter a λ₀ in vacuum, or
set **X axis wavelengths** to *Vacuum, with λ₀ in air*: R1 is then converted with the
Ciddor (1996) index of standard air. By default nothing is converted.

The alternative **IPPS Ruby2020** scale (Shen et al., 2020) uses independently
editable defaults A = 1870 GPa, B = 5.63 and λ₀ = 694.25 nm. The paper gives this λ₀ only
as "near 694.25 nm at ambient conditions", without a temperature; the plugin applies its
reference temperature (296 K) to it. If your λ₀ refers to 298 K, set that temperature: the
difference is about 0.04 GPa.

```text
x = corrected_wavelength/ruby2020_reference_wavelength − 1
P = A × x × (1 + B × x)
```

Ruby2020 is endorsed for room-temperature measurements from 0 to 150 GPa. The
source reports a 0.7 GPa fit RMS and a maximum pressure-scale uncertainty of
±2.5% over that range. The plugin reports this separately from the 1σ uncertainty
propagated from the fitted R1 center. It warns rather than silently extrapolating
above 150 GPa. Its thermal correction remains the explicitly selected Ragan or
Datchi model; Ruby2020 itself is a room-temperature pressure scale.

This implementation assumes additive thermal and pressure shifts in wavelength;
it does not introduce a pressure–temperature cross term. It flags thermally
corrected pressures above 20 GPa, where separability is not guaranteed, and
pressures above the selected scale's range (80 GPa for Mao–Xu–Bell; 150 GPa for
Ruby2020). Free widths do
not eliminate ambiguity from overlapping lines at high temperature.

The **All coefficients (JSON)** tab exposes every setting. Polynomial coefficients
are ordered constant, linear, quadratic, cubic. The independent variable is T for
Ragan and T−296 for Datchi. Settings are stored in the project; save the `.fitproj`
to reuse them. Choosing a correction does not silently change the reference values.

Sources:

- Mao, Xu & Bell (1986), [doi:10.1029/JB091iB05p04673](https://doi.org/10.1029/JB091iB05p04673).
- Shen et al. (2020), IPPS Ruby2020, [doi:10.1080/08957959.2020.1791107](https://doi.org/10.1080/08957959.2020.1791107).
- Hemley, Mao & Struzhkin (2005), [ruby pressure scale accuracy](https://journals.iucr.org/s/issues/2005/02/00/xg5001/index.html).
- Ragan, Gustavsen & Schiferl (1992), [doi:10.1063/1.351951](https://doi.org/10.1063/1.351951), Eq. (3).
- Datchi et al. (2007), [doi:10.1080/08957950701659593](https://doi.org/10.1080/08957950701659593), Eqs. (1)–(4).
- Ciddor (1996), refractive index of air, [doi:10.1364/AO.35.001566](https://doi.org/10.1364/AO.35.001566).

The Datchi article is not openly available, so its constants were checked on secondary
sources: [arXiv:2303.01204](https://arxiv.org/abs/2303.01204) (supplement) quotes 694.281 nm at
296 K, the leading term 0.00746 nm/K up to 900 K and the line 0.00726(1) nm/K up to 600 K;
the code of [OceanDAC](https://github.com/Traecp/OceanDAC) uses the same coefficients for both
cubics, the −0.887 nm plateau and the 50 K limit. The Ruby2020 constants were checked in the
[accepted manuscript](https://par.nsf.gov/servlets/purl/10253512).

## Results and compatibility

Models, masks, results and the settings used for each acquisition are stored in
its project. **Tools > Analysis > Ruby fluorescence: results and references** shows
the report; **File > Exporters > Ruby fluorescence: export pressures as CSV** exports
the table. Each CSV row contains the coefficients, λ₀, temperatures and options needed to repeat
the calculation; stored notes and warnings are in English. Results describe the last automatic or explicitly requested pressure calculation.
Later edits are flagged until Recalculate is pressed.

CurveMole 1.4.2 and later support calibrated, one-dimensional, single-region
WinSpec **SPE 2.x** and LightField **SPE 3.0** files. Export CCD images and
uncalibrated data to a calibrated X/Y spectrum first.
In multi-frame SPE files each frame is a Y column; choose the desired frame in
the automatic import dialog.

The old private `local.ruby_monitor` plugin should be disabled before installing
this renamed community plugin. It has a new identifier; configure its settings
again. Existing spectrum metadata retains the `ruby_monitor` key so previously
saved analyses remain readable and exportable.

## Tests

From the repository root, with development dependencies installed:

```bash
QT_QPA_PLATFORM=offscreen python -m pytest custom_plugins/by_main_developer/ruby_fluo_pressure_monitor/test_plugin.py -q
python scripts/validate_community_plugins.py
```

Tests use synthetic spectra with known centers/widths, published coefficients,
round-trip project persistence, asynchronous import, undo/redo, settings,
report/CSV output and plugin load/unload. No experimental acquisitions are bundled.

License: GPL-3.0-or-later; see LICENSE.
