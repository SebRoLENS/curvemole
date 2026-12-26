# Cosmic-ray removal

An interactive CurveMole panel for finding and selectively repairing narrow,
positive cosmic-ray spikes in one-dimensional spectra. Correction segments and
candidate markers appear directly on CurveMole's main graph before anything is
changed. Every candidate has its own
**Apply** checkbox, so a suspicious correction on top of a real band can be
rejected while the other corrections are retained.

## Use

1. Select a spectrum and choose a detection method.
2. Press **Detect automatically**. Review the main graph and candidate table.
   Teal segments preview accepted corrections. Click a coloured marker or select
   its table row to highlight the affected interval and enlarge its marker.
3. Uncheck corrections that should not be applied. **Select all** and **Select
   none** are available for convenience.
4. To add a missed event, enable **Detect manually** and click it in the
   main graph. `Grow candidate` controls the number of neighbouring points.
   Right-drag pans and the wheel zooms. **Done/Esc** ends manual detection;
   switching to another editing tool also ends point selection.
5. Optionally enable **Mask repaired points** (see
   [Repaired points and fits](#repaired-points-and-fits)).
6. Press **Accept modifications**. This replaces only the accepted intervals in
   the selected spectrum and creates one normal CurveMole undo step.

Running the detection again keeps the candidates you marked by hand.

For direct corrections, press **Remove manually**, next to the detection buttons.
This opens **Data > Edit data points...** in CurveMole's main graph with movement
initially constrained to **Y**. Drag a spike's individual points to adjust their
intensities, or select a point and press **Delete/Backspace** (or **Delete selected
point**) to remove it. The native editor also supports **X/XY**, **Undo/Redo** and
**Done/Esc**. These edits take effect immediately, independently of **Accept
modifications**; original data remain recoverable. After a change, the plugin
refreshes its preview and clears detection candidates that refer to the old data.
Deletion removes measured rows, keeping errors and other columns aligned; it does
not interpolate a replacement. At least two points must remain.

The panel contains controls and a candidate table; it does not create a second
spectrum plot. Native axes, zoom, errors, models, masks, background subtraction
and Waterfall display remain available. Closing or hiding the panel removes its
annotations and stops point selection. Reopening it restores unchanged candidates;
changing the active spectrum or its data clears stale candidates.

The panel opens automatically and remains a normal dockable CurveMole panel.
Accepted intervals and the settings used to detect them (method, threshold,
median window, maximum width, grow and the repeated spectra compared) are stored
in spectrum metadata.
On current CurveMole versions, preview refreshes check only the active spectrum
and copy its data only when it changes. Repeated-spectrum detection copies only
the selected acquisitions. Hidden panels pause preview polling.
The plugin uses CurveMole's generic plugin plot service and needs CurveMole 0.42.0
or later; older versions show an upgrade message instead of these controls.

## Repaired points and fits

A repaired point is interpolated (or taken from the other acquisitions), not
measured. It keeps the uncertainty recorded for the spike, and a fit counts it as
an independent observation. With a few repairs the effect is small; it grows with
many corrections or a large `Grow candidate`.

**Mask repaired points** excludes them from fits through the active mask, in the
same Undo step. This is recommended before a quantitative fit. It is off by default,
so earlier results stay reproducible, and requires CurveMole 1.7.2 or later. On
older versions, mask the intervals yourself.

## Detection methods

**Single spectrum — modified Z-score** follows the robust derivative/modified
Z-score approach of Whitaker and Hayes. It is appropriate for isolated, narrow
positive spikes but cannot always distinguish a cosmic ray from a genuinely
sharp sample feature. The score compares each point with the noise of the whole
spectrum and with the noise around it, whichever is larger: counting noise grows
with the signal, and ordinary fluctuations on an intense band are not spikes.
Candidates must also pass a peak-prominence line-width
check on the original signal; this prevents a narrow high-pass residual at the
top of a broad experimental band from being mistaken for a cosmic ray. The width
is measured in the neighbourhood of the event, so a spike on a band is not given
the width of the band.

**Selected repeated spectra — robust median reference** is recommended when
several acquisitions of the same sample are available. Select at least three
repeated spectra in CurveMole. They are interpolated to the active spectrum's
grid, robustly aligned in intensity, and the *other* acquisitions are combined
with a median. With three spectra only two others remain: the reference is their
mean, or the lower value where they disagree. A feature unique
to one exposure is then compared with this reference. Do not
combine spectra from different samples or experimental conditions.

Candidate-based repairs preserve the x grid. Single-spectrum repairs use shape-preserving PCHIP
interpolation from adjacent unaffected points; repeated-spectrum repairs use the
aligned median reference. No correction is committed during preview.

## Parameters and limitations

- **Sensitivity threshold**: higher values are more conservative. The default 10
  is deliberately conservative. Since version 1.2.0 the score uses the noise at each
  signal level, so at the same threshold weak spikes are found less often than
  before, above all with repeated spectra, in exchange for far fewer false
  candidates. If a weak spike is missed, lower the threshold and review the list.
- **Median window**: local window used to separate narrow spikes from the signal.
- **Maximum spike width**: rejects broad features using their prominence width
  on the original spectrum. The default is 5 points because detector cosmic-ray
  events are normally much narrower than genuine spectral bands.
- **Grow candidate**: includes neighbouring affected pixels.

Candidates are colour coded by the independent evidence from anomaly strength
and measured line width: green is **Safe**, yellow is **Possible**, and red is
**Uncertain**. Only green candidates are selected by default. In a single
spectrum only events confined to one point can be **Safe**: a spike a few points
wide, or with raised neighbours, looks like a real but undersampled line (a laser
or plasma line), so it is listed for review but not selected; repeated spectra
provide the evidence to mark such events **Safe**. **Safe** describes the shape of
the event, not proof of its origin: a weak real line one point wide, whose wings
are lost in the noise, cannot be told apart in a single spectrum. The panel provides
shortcuts to select only safe events or all events, including uncertain ones;
the final **Accept modifications** action is still required.

Always inspect events on top of bands. A single spectrum contains insufficient
information to prove whether an isolated sharp feature is instrumental or real.
This plugin therefore never silently commits automatic corrections.

The first and last points of a spectrum are not searched, because a repair needs
a measured point on both sides. A spike smaller than the slope of the band under
it is not a local maximum and is not found.

## References

- D. A. Whitaker and K. Hayes, “A simple algorithm for despiking Raman spectra,”
  *Chemometrics and Intelligent Laboratory Systems* 179 (2018) 82–84.
  https://doi.org/10.1016/j.chemolab.2018.06.009
- S. J. Barton and B. Hennelly, “An Algorithm for the Detection and Removal of
  Cosmic Ray Artifacts in Spectral Data Sets,” *Applied Spectroscopy* 73 (2019)
  893–901. https://doi.org/10.1177/0003702819839098

The supplied example spectra were used only as diverse verification data. They
are not bundled, and no thresholds or x positions are fitted to them.
