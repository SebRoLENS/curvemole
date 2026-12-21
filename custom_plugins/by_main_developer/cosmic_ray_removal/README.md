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
5. Press **Accept modifications**. This replaces only the accepted intervals in
   the selected spectrum and creates one normal CurveMole undo step.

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
Accepted intervals and detection settings are stored in spectrum metadata.
On current CurveMole versions, preview refreshes check only the active spectrum
and copy its data only when it changes. Repeated-spectrum detection copies only
the selected acquisitions. Hidden panels pause preview polling.
Version 0.5.1 avoids expanding a full project snapshot just to read its identity.
It uses CurveMole's generic plugin plot service; older hosts show an
upgrade message before offering these controls.

## Detection methods

**Single spectrum — modified Z-score** follows the robust derivative/modified
Z-score approach of Whitaker and Hayes. It is appropriate for isolated, narrow
positive spikes but cannot always distinguish a cosmic ray from a genuinely
sharp sample feature. Candidates must also pass a peak-prominence line-width
check on the original signal; this prevents a narrow high-pass residual at the
top of a broad experimental band from being mistaken for a cosmic ray.

**Selected repeated spectra — robust median reference** is recommended when
several acquisitions of the same sample are available. Select at least three
repeated spectra in CurveMole. They are interpolated to the active spectrum's
grid, robustly aligned in intensity, and combined with a median. A feature unique
to one exposure is then compared with the repeated-spectrum reference. Do not
combine spectra from different samples or experimental conditions.

Candidate-based repairs preserve the x grid. Single-spectrum repairs use shape-preserving PCHIP
interpolation from adjacent unaffected points; repeated-spectrum repairs use the
aligned median reference. No correction is committed during preview.

## Parameters and limitations

- **Sensitivity threshold**: higher values are more conservative. The default 10
  is deliberately conservative.
- **Median window**: local window used to separate narrow spikes from the signal.
- **Maximum spike width**: rejects broad features using their prominence width
  on the original spectrum. The default is 5 points because detector cosmic-ray
  events are normally much narrower than genuine spectral bands.
- **Grow candidate**: includes neighbouring affected pixels.

Candidates are colour coded by the independent evidence from anomaly strength
and measured line width: green is **Safe**, yellow is **Possible**, and red is
**Uncertain**. Only green candidates are selected by default. In a single
spectrum only events about one point wide can be **Safe**: a spike a few points
wide looks like a real but undersampled line (a laser or plasma line), so it is
listed for review but not selected; repeated spectra provide the evidence to
mark such events **Safe**. The panel provides
shortcuts to select only safe events or all events, including uncertain ones;
the final **Accept modifications** action is still required.

Always inspect events on top of bands. A single spectrum contains insufficient
information to prove whether an isolated sharp feature is instrumental or real.
This plugin therefore never silently commits automatic corrections.

## References

- D. A. Whitaker and K. Hayes, “A simple algorithm for despiking Raman spectra,”
  *Chemometrics and Intelligent Laboratory Systems* 179 (2018) 82–84.
  https://doi.org/10.1016/j.chemolab.2018.06.009
- S. J. Barton and B. Hennelly, “An Algorithm for the Detection and Removal of
  Cosmic Ray Artifacts in Spectral Data Sets,” *Applied Spectroscopy* 73 (2019)
  893–901. https://doi.org/10.1177/0003702819839098

The supplied example spectra were used only as diverse verification data. They
are not bundled, and no thresholds or x positions are fitted to them.
