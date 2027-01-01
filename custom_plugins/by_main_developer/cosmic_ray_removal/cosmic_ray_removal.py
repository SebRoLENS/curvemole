"""Interactive, review-first removal of narrow cosmic-ray spikes."""

from __future__ import annotations

import copy
import inspect
from pathlib import Path

import numpy as np

OWNER = "org.curvemole.community.cosmic_ray_removal"
METADATA_KEY = "cosmic_ray_removal"

# --- translations -------------------------------------------------------------
# User-visible texts are marked with _(), N_() and ngettext() and translated
# through the gettext catalog in locale/ (edited on Weblate; regenerate the
# template with scripts/update_plugin_translations.py). Without CurveMole's
# plugin API 1.2 or a catalog for the interface language, English is shown.
def _load_catalog():
    try:
        from curvemole.plugin_api import current_language, load_catalog
    except ImportError:  # CurveMole before plugin API 1.2: English only
        return None
    try:
        return load_catalog(Path(__file__).resolve().parent / "locale", "cosmic_ray_removal",
                            current_language())
    except Exception:  # noqa: BLE001 - a damaged catalog must not stop the plugin
        return None


_CATALOG = _load_catalog()


def _(message):
    """Translate a message into CurveMole's interface language."""
    return _CATALOG.gettext(message) if _CATALOG is not None and message else message


def N_(message):  # noqa: N802 - gettext marker: translated later with _()
    """Mark a constant for translation without translating it yet."""
    return message


def ngettext(singular, plural, count):
    """Translate a message whose form depends on ``count``."""
    if _CATALOG is not None:
        return _CATALOG.ngettext(singular, plural, count)
    return singular if count == 1 else plural

# Confidence levels, sources and methods are stored in the spectrum metadata in
# English; the panel shows them with _().
CONFIDENCE_COLOURS = {
    N_("Safe"): "#22c55e",
    N_("Possible"): "#eab308",
    N_("Uncertain"): "#ef4444",
}
SOURCE_MODIFIED_Z = N_("Modified Z-score")
SOURCE_REPEATED_MEDIAN = N_("Repeated-spectrum median")
SOURCE_MANUAL = N_("Manual")
DETECTION_METHODS = (
    N_("Single spectrum — modified Z-score"),
    N_("Selected repeated spectra — robust median reference"),
)


class Candidate:
    def __init__(
        self,
        start,
        end,
        score,
        source,
        replacement,
        accepted=None,
        confidence="Uncertain",
        peak_width=None,
    ):
        self.start = int(start)
        self.end = int(end)
        self.score = float(score)
        self.source = str(source)
        self.replacement = np.asarray(replacement, dtype=float)
        self.confidence = str(confidence)
        self.peak_width = None if peak_width is None else float(peak_width)
        # Lower-confidence events remain visible, but only safe ones are
        # selected by default.
        self.accepted = self.confidence == "Safe" if accepted is None else bool(accepted)


def robust_z(values):
    values = np.asarray(values, dtype=float)
    center = np.median(values)
    mad = np.median(np.abs(values - center))
    scale = 1.4826 * mad
    if not np.isfinite(scale) or scale <= np.finfo(float).eps:
        scale = np.std(values)
    if not np.isfinite(scale) or scale <= np.finfo(float).eps:
        return np.zeros_like(values)
    return (values - center) / scale


#: Points used to estimate the noise around each channel.
NOISE_WINDOW = 31


def _local_noise(values):
    """Noise standard deviation around each channel, for signal-dependent noise.

    Counting noise grows with the signal, so one scale for the whole spectrum
    mistakes ordinary fluctuations on an intense band for spikes. Fourth
    differences cancel the baseline and all but the narrowest bands; their
    running median ignores isolated spikes.
    """
    from scipy.ndimage import median_filter

    values = np.asarray(values, dtype=float)
    # Binomial weights 1, -4, 6, -4, 1: noise of variance s^2 gives 70 s^2.
    difference = np.abs(np.diff(values, 4)) / (0.6745 * np.sqrt(70.0))
    noise = median_filter(difference, size=min(NOISE_WINDOW, len(difference)), mode="mirror")
    return np.maximum(np.pad(noise, 2, mode="edge"), _count_step(values))


def _count_step(values):
    """Size of one count when most neighbouring channels are equal, else 0.

    At very low counts the median noise vanishes and any count would stand out.
    """
    steps = np.abs(np.diff(values))
    changes = steps[steps > 64 * np.finfo(float).eps * float(np.max(np.abs(values)))]
    if max(20, 0.05 * len(steps)) <= len(changes) < 0.5 * len(steps):
        return float(np.median(changes))
    return 0.0


def _signal_z(residual, noise):
    """Robust score using the larger of the spectrum-wide and the local noise."""
    centered = residual - np.median(residual)
    scale = 1.4826 * np.median(np.abs(centered))
    if not np.isfinite(scale) or scale <= np.finfo(float).eps:
        scale = np.std(residual)
    scale = np.maximum(scale, noise)
    usable = scale > np.finfo(float).eps
    return np.divide(centered, scale, out=np.zeros_like(centered), where=usable)


def _validate_xy(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    if len(x) != len(y) or len(x) < 15:
        raise ValueError(_("The spectrum needs at least 15 finite x/y points."))
    invalid = int(np.count_nonzero(~(np.isfinite(x) & np.isfinite(y))))
    if invalid:
        raise ValueError(ngettext(
            "The spectrum has {count} point without a finite x or y value. Remove it first.",
            "The spectrum has {count} points without a finite x or y value. Remove them first.",
            invalid).format(count=invalid))
    difference = np.diff(x)
    if not (np.all(difference > 0) or np.all(difference < 0)):
        raise ValueError(_("The x axis must be strictly monotonic."))
    return x, y


def interpolate_interval(x, y, start, end, support=4):
    """PCHIP repair from points immediately outside an inclusive interval."""
    x, y = _validate_xy(x, y)
    start, end = int(start), int(end)
    if not 0 <= start <= end < len(y):
        raise ValueError(_("Invalid candidate interval."))
    left = np.arange(max(0, start - support), start)
    right = np.arange(end + 1, min(len(y), end + 1 + support))
    if not len(left) or not len(right):
        raise ValueError(_("A correction needs unaffected points on both sides."))
    indexes = np.r_[left, right]
    if len(indexes) < 2:
        raise ValueError(_("Not enough surrounding points to repair this interval."))
    order = np.argsort(x[indexes])
    if len(indexes) >= 3:
        from scipy.interpolate import PchipInterpolator
        return np.asarray(
            PchipInterpolator(x[indexes][order], y[indexes][order])(x[start : end + 1])
        )
    return np.interp(x[start : end + 1], x[indexes][order], y[indexes][order])


def _groups(flags, grow, max_width):
    indexes = np.flatnonzero(flags)
    if not len(indexes):
        return []
    groups, current = [], [int(indexes[0])]
    for index in indexes[1:]:
        if index <= current[-1] + grow + 1:
            current.append(int(index))
        else:
            groups.append(current)
            current = [int(index)]
    groups.append(current)
    result = []
    # The flagged run of a strong spike also covers its shoulders, so its length
    # grows with the amplitude: judge the width on the original signal instead
    # (_peak_morphology), and only drop runs far wider than any accepted spike.
    longest = 3 * max(int(max_width), 1) + 2 * grow
    for group in groups:
        # Keep the end points outside: a repair needs a measured point on each side.
        start, end = max(1, group[0] - grow), min(len(flags) - 2, group[-1] + grow)
        if end - start + 1 <= longest:
            result.append((start, end))
    return result


def _peak_morphology(y, start, end, max_width, peaks=None, window=11):
    """Return the local peak and its FWHM-like prominence width.

    A modified-Z residual can be narrow even at the apex of a broad Raman/IR
    band. Measuring width on the original signal rejects that high-pass
    artefact before it becomes a candidate. The prominence is measured within
    a neighbourhood: from the foot of the whole band, a spike on its apex would
    be given the width of the band and never be reported.
    """
    from scipy.signal import find_peaks, peak_prominences, peak_widths

    y = np.asarray(y, dtype=float)
    if peaks is None:
        peaks, _properties = find_peaks(y)
    peaks = peaks[(peaks >= start) & (peaks <= end)]
    if not len(peaks):
        return None
    peak = int(peaks[np.argmax(y[peaks])])
    if not np.isclose(y[peak], np.max(y[start : end + 1]), rtol=1e-12, atol=1e-12):
        return None
    reach = max(2 * int(window) + 1, 4 * int(max_width) + 1)
    prominence = float(peak_prominences(y, [peak], wlen=reach)[0][0])
    if not np.isfinite(prominence) or prominence <= np.finfo(float).eps:
        return None
    width = float(peak_widths(y, [peak], rel_height=0.5, wlen=reach)[0][0])
    if not np.isfinite(width) or width > float(max_width):
        return None
    return peak, width


#: Widest event (half-height width, in points) preselected as Safe in a single spectrum.
SINGLE_SAFE_WIDTH = 1.2


def _confidence(score, threshold, width, max_width, repeated=False):
    """Classify an event from independent strength and line-width evidence."""
    width_fraction = width / max(float(max_width), 1.0)
    score_ratio = score / max(float(threshold), np.finfo(float).eps)
    safe_width = 0.75 if repeated else 0.60
    safe_score = 1.20 if repeated else 1.35
    # A single spectrum cannot tell a spike a few points wide from a real but
    # undersampled line (laser, plasma): only near single-point events are
    # preselected there; repeated spectra provide the evidence for wider ones.
    if (
        width_fraction <= safe_width
        and width <= (4.0 if repeated else SINGLE_SAFE_WIDTH)
        and score_ratio >= safe_score
    ):
        return "Safe"
    if width_fraction <= 0.85 and score_ratio >= 1.0:
        return "Possible"
    return "Uncertain"


def _has_line_wings(y, peak, noise):
    """Whether the channels beside a single-point peak also carry some of its signal.

    Even a line only one point wide (half height) leaves about 6 % of its height
    in both neighbours; a cosmic ray confined to one channel leaves none.
    """
    if not 2 <= peak < len(y) - 2:
        return True  # too close to the end to tell
    base = np.interp([-1, 0, 1], [-2, 2], [y[peak - 2], y[peak + 2]])
    excess = y[peak - 1 : peak + 2] - base
    return bool(max(excess[0], excess[2]) > max(4 * noise[peak], 0.03 * excess[1]))


def detect_single(x, y, threshold=10.0, window=11, max_width=5, grow=1):
    """Whitaker–Hayes style modified-Z detection of positive, narrow spikes."""
    x, y = _validate_xy(x, y)
    from scipy.ndimage import median_filter
    from scipy.signal import find_peaks

    window = max(3, int(window) | 1)
    noise = _local_noise(y)
    residual_z = _signal_z(y - median_filter(y, size=window, mode="nearest"), noise)
    derivative_z = np.abs(robust_z(np.diff(y)))
    edges = np.zeros(len(y), dtype=bool)
    hit = derivative_z >= threshold * 0.65
    edges[:-1] |= hit
    edges[1:] |= hit
    flags = (residual_z >= threshold) & edges
    # The first and last points have no neighbour on one side to repair from.
    flags[[0, -1]] = False
    candidates = []
    peaks, _properties = find_peaks(y)
    for start, end in _groups(flags, int(grow), int(max_width)):
        morphology = _peak_morphology(y, start, end, max_width, peaks, window)
        if morphology is None:
            continue
        peak, width = morphology
        score = float(np.max(residual_z[start : end + 1]))
        confidence = _confidence(score, threshold, width, max_width)
        if confidence == "Safe" and _has_line_wings(y, peak, noise):
            confidence = "Possible"
        candidates.append(
            Candidate(
                start,
                end,
                score,
                SOURCE_MODIFIED_Z,
                interpolate_interval(x, y, start, end),
                confidence=confidence,
                peak_width=width,
            )
        )
    return candidates


def _onto_grid(curve, target_x):
    from scipy.interpolate import PchipInterpolator

    x, y = _validate_xy(curve.x, curve.y)
    order = np.argsort(x)
    if target_x.min() < x.min() or target_x.max() > x.max():
        raise ValueError(_("{name}: x range does not cover the selected spectrum.").format(
            name=curve.name))
    return np.asarray(PchipInterpolator(x[order], y[order])(target_x))


def _align_intensity(other, y):
    """Slope and offset bringing ``other`` onto the intensity scale of ``y``.

    Both spectra are noisy. Ordinary least squares then underestimates the slope,
    down to zero for a line on a flat baseline, and the line itself would look
    like a feature of ``y`` alone. Deming regression allows for both errors.
    """
    from scipy.ndimage import median_filter

    noise_y, noise_other = _local_noise(y), _local_noise(other)
    variance_y, variance_other = np.median(noise_y) ** 2, np.median(noise_other) ** 2
    height = np.abs(other - np.median(other))

    def refit(mask, slope):
        first, second = other[mask], y[mask]
        first, second = first - first.mean(), second - second.mean()
        sxx, syy, sxy = np.mean(first**2), np.mean(second**2), np.mean(first * second)
        structure = sxx - variance_other
        if sxy <= 0 or structure <= 5 * variance_other * np.sqrt(2 / mask.sum()):
            return slope  # nothing but noise: keep the assumed exposure ratio
        if variance_other <= np.finfo(float).tiny:
            return sxy / sxx
        ratio = variance_y / variance_other
        gap = syy - ratio * sxx
        return (gap + np.sqrt(gap**2 + 4 * ratio * sxy**2)) / (2 * sxy)

    # Medians over five points remove spikes before comparing the overall intensities.
    smooth_y, smooth_other = median_filter(y, 5, mode="nearest"), median_filter(other, 5, mode="nearest")
    spread = np.std(smooth_other)
    starts = [1.0, refit(np.ones(len(y), dtype=bool), 1.0)]
    if spread > np.finfo(float).eps:
        starts.append(float(np.std(smooth_y) / spread))
    best = None
    for slope in starts:
        for _iteration in range(6):
            offset = np.median(y - slope * other)
            # Intense lines have more noise and may vary a little between
            # acquisitions; only a clear disagreement is a spike in either.
            tolerance = np.sqrt(noise_y**2 + (slope * noise_other) ** 2 + (0.1 * slope * height) ** 2)
            tolerance = np.maximum(tolerance, np.finfo(float).eps * max(1.0, np.max(np.abs(y))))
            distance = np.abs(y - slope * other - offset) / tolerance
            mask = distance < 4.5
            cost = float(np.mean(np.minimum(distance, 4.5) ** 2))
            if best is None or cost < best[0]:
                best = cost, slope, offset, mask
            if mask.sum() < 10:
                break
            updated = refit(mask, slope)
            if np.isclose(updated, slope, rtol=1e-9):
                break
            slope = updated
    _cost, slope, offset, mask = best
    if mask.sum() >= 10:
        offset = np.mean((y - slope * other)[mask])
    return slope, offset


def _aligned_repeats(target, selected):
    """The other acquisitions, on the grid and intensity scale of ``target``."""
    x, y = _validate_xy(target.x, target.y)
    if len(selected) < 3:
        raise ValueError(_("Select at least three repeated spectra, including the active spectrum."))
    aligned = []
    for curve in selected:
        if curve.id == target.id:
            continue
        other = _onto_grid(curve, x)
        slope, offset = _align_intensity(other, y)
        aligned.append(slope * other + offset)
    return np.vstack(aligned)


def _combine_repeats(aligned):
    """Reference from the other acquisitions: their median.

    The spectrum under test is left out; included, it would be its own reference
    wherever it is the median, which makes the noise look too small. Two
    spectra have no median: use their mean, or the lower one where they disagree
    (a spike in one of them).
    """
    if len(aligned) != 2:
        return np.median(aligned, axis=0)
    difference = aligned[0] - aligned[1]
    disagree = np.abs(_signal_z(difference, _local_noise(difference))) > 5
    return np.where(disagree, np.min(aligned, axis=0), np.mean(aligned, axis=0))


def ensemble_reference(target, selected):
    """Robust reference from the other repeated spectra after affine intensity alignment."""
    return _combine_repeats(_aligned_repeats(target, selected))


def detect_ensemble(target, selected, threshold=10.0, window=11, max_width=5, grow=1):
    from scipy.ndimage import median_filter
    from scipy.signal import find_peaks

    x, y = _validate_xy(target.x, target.y)
    aligned = _aligned_repeats(target, selected)
    reference = _combine_repeats(aligned)
    residual = y - reference
    # A narrow sample line is noisier than its surroundings: the scatter of the
    # other acquisitions at the same channels shows by how much.
    scatter = 1.4826 * median_filter(np.median(np.abs(aligned - reference), axis=0), size=3, mode="nearest")
    local = 1.4826 * median_filter(np.abs(residual - np.median(residual)), size=NOISE_WINDOW, mode="mirror")
    noise = np.maximum.reduce([_local_noise(residual), scatter, local])
    residual_z = _signal_z(residual, np.maximum(noise, _count_step(y)))
    derivative_z = np.abs(robust_z(np.diff(residual)))
    edges = np.zeros(len(y), dtype=bool)
    hit = derivative_z >= threshold * 0.5
    edges[:-1] |= hit
    edges[1:] |= hit
    flags = (residual_z >= threshold) & edges
    flags[[0, -1]] = False
    candidates = []
    peaks, _properties = find_peaks(y)
    for start, end in _groups(flags, int(grow), int(max_width)):
        morphology = _peak_morphology(y, start, end, max_width, peaks, window)
        if morphology is None:
            continue
        _peak, width = morphology
        score = float(np.max(residual_z[start : end + 1]))
        candidates.append(
            Candidate(
                start,
                end,
                score,
                SOURCE_REPEATED_MEDIAN,
                reference[start : end + 1].copy(),
                confidence=_confidence(score, threshold, width, max_width, repeated=True),
                peak_width=width,
            )
        )
    return candidates


def cleaned_values(y, candidates):
    result = np.asarray(y, float).copy()
    for candidate in candidates:
        if candidate.accepted:
            result[candidate.start : candidate.end + 1] = candidate.replacement
    return result


def cosmic_ray_panel(context):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import (
        QAbstractItemView,
        QCheckBox,
        QComboBox,
        QDoubleSpinBox,
        QFormLayout,
        QHBoxLayout,
        QLabel,
        QMessageBox,
        QPushButton,
        QSpinBox,
        QTableWidget,
        QTableWidgetItem,
        QVBoxLayout,
        QWidget,
    )

    services = context.services
    project_id = context.project_id if hasattr(context, "project_id") else context.project.id
    if not callable(getattr(services, "plot_session", None)):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        label = QLabel(_("This plugin requires CurveMole 0.42.0 or later. Update CurveMole to use its main graph."))
        label.setWordWrap(True)
        layout.addWidget(label)
        return panel

    class CosmicRayPanel(QWidget):
        def __init__(self):
            super().__init__()
            self.project_id = project_id
            self.curve_id = None
            self.curve_hash = None
            self.base_x = self.base_y = None
            self.candidates = []
            self.detection = None
            self._updating = False
            self._plot_session = None
            layout = QVBoxLayout(self)
            self.title = QLabel(_("Select a spectrum, then detect or mark cosmic rays."))
            self.title.setWordWrap(True)
            layout.addWidget(self.title)
            self.method = QComboBox()
            self.method.addItems([_(method) for method in DETECTION_METHODS])
            self.method.setToolTip(
                _("Choose whether to analyse one spectrum or compare the active spectrum "
                "with at least two selected repeat acquisitions. Repeated spectra give "
                "more reliable discrimination from real sample features.")
            )
            self.threshold = QDoubleSpinBox()
            self.threshold.setRange(3, 30)
            self.threshold.setValue(10)
            self.threshold.setDecimals(1)
            self.threshold.setToolTip(
                _("Minimum robust modified Z-score required for a candidate. Higher values "
                "reduce false positives but may miss weaker cosmic rays.")
            )
            self.window = QSpinBox()
            self.window.setRange(3, 101)
            self.window.setSingleStep(2)
            self.window.setValue(11)
            self.window.setToolTip(
                _("Odd number of neighbouring points used by the median filter to estimate "
                "the local spectral signal. It should be wider than a cosmic-ray spike.")
            )
            self.max_width = QSpinBox()
            self.max_width.setRange(1, 100)
            self.max_width.setValue(5)
            self.max_width.setToolTip(
                _("Maximum prominence-based peak width, in data points, accepted as a cosmic "
                "ray. Broader features are treated as experimental bands and rejected.")
            )
            self.grow = QSpinBox()
            self.grow.setRange(0, 10)
            self.grow.setValue(1)
            self.grow.setToolTip(
                _("Number of neighbouring data points added on each side of a detected event "
                "when generating the repaired interval.")
            )
            form = QFormLayout()
            form.addRow(_("Detection method"), self.method)
            form.addRow(_("Sensitivity threshold"), self.threshold)
            form.addRow(_("Median window (points)"), self.window)
            form.addRow(_("Maximum spike width (points)"), self.max_width)
            form.addRow(_("Grow candidate (points)"), self.grow)
            layout.addLayout(form)
            row = QHBoxLayout()
            detect = QPushButton(_("Detect automatically"))
            detect.setToolTip(
                _("Run detection with the current parameters. No spectrum data are changed.")
            )
            detect.clicked.connect(lambda: self.guard(self.detect))
            self.manual = QPushButton(_("Detect manually"))
            self.manual.setCheckable(True)
            self.manual.setToolTip(
                _("Enable this mode, then click a measured point in the main graph to add a candidate.")
            )
            self.manual.toggled.connect(lambda enabled: self.guard(lambda: self.set_manual_detection(enabled)))
            row.addWidget(detect)
            row.addWidget(self.manual)
            self.remove_manual = QPushButton(_("Remove manually"))
            self.remove_manual.setObjectName("remove_manually")
            self.remove_manual.setToolTip(
                _("Open CurveMole's data-point editor in the main graph. Drag points in Y "
                "or delete selected points; each change supports Undo/Redo and is applied "
                "immediately, without Accept modifications.")
                if callable(getattr(services, "edit_data_points", None)) else
                _("Requires an updated CurveMole host with the native point-editing plugin service.")
            )
            self.remove_manual.clicked.connect(lambda: self.guard(self.remove_manually))
            row.addWidget(self.remove_manual)
            layout.addLayout(row)
            instructions = QLabel(
                _("Review candidates in CurveMole's main graph: coloured markers show confidence, "
                "and teal segments preview accepted corrections. Select a table row or a marker "
                "to highlight its interval. Detection changes nothing until Accept modifications.")
            )
            instructions.setWordWrap(True)
            layout.addWidget(instructions)
            self.table = QTableWidget(0, 7)
            self.table.setHorizontalHeaderLabels(
                [_("Apply"), _("Confidence"), _("x range"), _("Points"), _("Peak width"), _("Score"), _("Source")]
            )
            header = self.table.horizontalHeader()
            for column in range(header.count()):  # wide enough for the heading in every language
                header.resizeSection(column, max(header.sectionSize(column), header.sectionSizeHint(column)))
            self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.table.itemChanged.connect(self.table_changed)
            self.table.itemSelectionChanged.connect(self.update_plot)
            layout.addWidget(self.table)
            row = QHBoxLayout()
            safe_button = QPushButton(_("Select safe only"))
            all_button = QPushButton(_("Select all, including uncertain"))
            none_button = QPushButton(_("Select none"))
            remove = QPushButton(_("Remove candidate"))
            safe_button.setToolTip(
                _("Select only green, high-confidence candidates for the cleaned preview.")
            )
            all_button.setToolTip(
                _("Select green, yellow and red candidates. Review uncertain events carefully.")
            )
            none_button.setToolTip(_("Clear every candidate selection without changing the spectrum."))
            remove.setToolTip(_("Remove the highlighted candidate from this review list."))
            safe_button.clicked.connect(lambda: self.select_confidence(False))
            all_button.clicked.connect(lambda: self.select_confidence(True))
            none_button.clicked.connect(lambda: self.set_all(False))
            remove.clicked.connect(self.remove_selected)
            row.addWidget(safe_button)
            row.addWidget(all_button)
            row.addWidget(none_button)
            row.addWidget(remove)
            layout.addLayout(row)
            self.mask_repaired = QCheckBox(_("Mask repaired points"))
            self.mask_repaired.setObjectName("mask_repaired")
            self.mask_repaired.setEnabled(self.can_mask())
            self.mask_repaired.setToolTip(
                _("Exclude the repaired points from fits through the active mask. They stay visible, "
                  "and the same Undo step restores them.")
                if self.can_mask() else
                _("Requires CurveMole 1.7.2 or later. Mask the repaired intervals yourself before fitting.")
            )
            layout.addWidget(self.mask_repaired)
            repaired_note = QLabel(
                _("Repaired points are interpolated, not measured, and keep the uncertainty of the "
                  "spike. Unless they are masked, a fit counts them as independent data.")
            )
            repaired_note.setWordWrap(True)
            layout.addWidget(repaired_note)
            self.accept = QPushButton(_("Accept modifications"))
            self.accept.setObjectName("accept_modifications")
            self.accept.setToolTip(
                _("Replace the selected intervals in the spectrum and create one undoable action.")
            )
            self.accept.clicked.connect(lambda: self.guard(self.apply))
            layout.addWidget(self.accept)
            self.status = QLabel(_("No analysis yet. Nothing is changed until you accept."))
            self.status.setWordWrap(True)
            layout.addWidget(self.status)
            self.timer = QTimer(self)
            self.timer.setInterval(400)
            self.timer.timeout.connect(self.refresh_visible)
            self.timer.start()
            self.refresh()

        @staticmethod
        def can_mask():
            """Whether this CurveMole can mask the repaired points in the same Undo step."""
            try:
                return "mask_rows" in inspect.signature(services.apply_y_replacement).parameters
            except (AttributeError, TypeError, ValueError):
                return False

        def guard(self, callback):
            try:
                callback()
            except Exception as exc:
                QMessageBox.warning(self, _("Cosmic-ray removal"), str(exc))

        def current(self, snapshot):
            return next(
                (c for c in snapshot.project.curves if c.id == snapshot.active_curve_id), None
            )

        def snapshot(self, *, include_selected=False):
            if hasattr(services, "spectrum_snapshot"):
                return services.spectrum_snapshot(include_selected=include_selected)
            return services.snapshot()

        def refresh_visible(self):
            # A closed or tabbed-away dock has no preview to keep repainting.
            if self.isVisible():
                self.refresh()

        def showEvent(self, event):
            super().showEvent(event)
            self.refresh()
            self.update_plot()

        def hideEvent(self, event):
            self.close_plot_session()
            super().hideEvent(event)

        def close_plot_session(self):
            session, self._plot_session = self._plot_session, None
            if session is not None and not session.closed:
                session.close()
            self.manual.blockSignals(True)
            self.manual.setChecked(False)
            self.manual.blockSignals(False)

        def session(self):
            if self._plot_session is None or self._plot_session.closed:
                session = services.plot_session(self.curve_id)
                self._plot_session = session
                session.sampleClicked.connect(self.sample_clicked)
                session.markerClicked.connect(self.table.selectRow)
                session.pickingChanged.connect(self.picking_changed)
                session.invalidated.connect(self.plot_invalidated)
            return self._plot_session

        def picking_changed(self, enabled):
            self.manual.blockSignals(True)
            self.manual.setChecked(enabled)
            self.manual.blockSignals(False)

        def plot_invalidated(self):
            self._plot_session = None
            self.picking_changed(False)
            self.candidates = []
            self.update_table()
            self.accept.setEnabled(False)

        def set_manual_detection(self, enabled):
            if not enabled:
                if self._plot_session is not None and not self._plot_session.closed:
                    self._plot_session.set_picking(False)
                return
            try:
                self.refresh()
                self.session().set_picking(True, instruction=(
                    _("Detect manually: click a measured point to mark a correction candidate. "
                    "Right-drag pans; the wheel zooms. Done or Esc ends detection.")
                ))
                self.status.setText(_("Click cosmic-ray samples in the main graph, then review and accept candidates."))
            except Exception:
                self.picking_changed(False)
                raise

        def refresh(self):
            self.remove_manual.setEnabled(False)
            try:
                if hasattr(services, "active_spectrum_state"):
                    project_id, new_id, content_hash, name = services.active_spectrum_state()
                    if (project_id, new_id, content_hash) == (
                        self.project_id, self.curve_id, self.curve_hash
                    ):
                        self.title.setText(name or _("No spectrum selected"))
                        self.accept.setEnabled(
                            bool(self.candidates and any(c.accepted for c in self.candidates))
                        )
                        self.remove_manual.setEnabled(
                            new_id is not None and callable(getattr(services, "edit_data_points", None))
                        )
                        return
                snapshot = self.snapshot()
                curve = self.current(snapshot)
                new_id = curve.id if curve else None
                if snapshot.project.id != self.project_id or new_id != self.curve_id:
                    self.close_plot_session()
                    self.project_id, self.curve_id = snapshot.project.id, new_id
                    self.curve_hash = curve.content_hash if curve else None
                    self.candidates = []
                    if curve is None:
                        self.base_x = self.base_y = None
                        self.title.setText(_("No spectrum selected"))
                    else:
                        self.base_x, self.base_y = curve.x.copy(), curve.y.copy()
                        self.title.setText(curve.name)
                    self.update_table()
                    self.update_plot()
                elif curve is not None and curve.content_hash != self.curve_hash:
                    self.close_plot_session()
                    self.curve_hash = curve.content_hash
                    self.candidates = []
                    self.base_x, self.base_y = curve.x.copy(), curve.y.copy()
                    self.update_table()
                    self.update_plot()
                    self.status.setText(_("The spectrum changed; run detection again."))
                self.accept.setEnabled(
                    bool(self.candidates and any(c.accepted for c in self.candidates))
                )
                self.remove_manual.setEnabled(
                    self.curve_id is not None and callable(getattr(services, "edit_data_points", None))
                )
            except Exception as exc:
                self.status.setText(str(exc))
                self.accept.setEnabled(False)

        def remove_manually(self):
            self.refresh()
            if self.curve_id is None:
                raise ValueError(_("Select a spectrum first."))
            if not callable(getattr(services, "edit_data_points", None)):
                raise ValueError(_("Update CurveMole to use native manual point removal."))
            services.edit_data_points(self.curve_id, axes="y")
            self.manual.setChecked(False)
            self.status.setText(
                _("Manual removal is active in the main graph. Drag a point in Y or select it "
                "and press Delete. The editor also offers X/XY movement. Changes are applied "
                "immediately with Undo/Redo; use Done or Esc to finish.")
            )

        def detect(self):
            snapshot = self.snapshot(include_selected=self.method.currentIndex() == 1)
            curve = self.current(snapshot)
            if curve is None:
                raise ValueError(_("Select a spectrum first."))
            if curve.id != self.curve_id or curve.content_hash != self.curve_hash:
                self.candidates = []  # marked on other data
            self.base_x, self.base_y, self.curve_id = curve.x.copy(), curve.y.copy(), curve.id
            self.curve_hash = curve.content_hash
            args = (
                self.threshold.value(),
                self.window.value(),
                self.max_width.value(),
                self.grow.value(),
            )
            # A new detection must not discard what the user marked by hand.
            manual = [c for c in self.candidates if c.source == SOURCE_MANUAL]
            # Record what was used here: the controls may change before Accept.
            detection = {
                "method": DETECTION_METHODS[self.method.currentIndex()],
                "threshold": args[0],
                "median_window": args[1],
                "max_width": args[2],
                "grow": args[3],
            }
            if self.method.currentIndex() == 0:
                self.candidates = detect_single(curve.x, curve.y, *args)
            else:
                chosen = [c for c in snapshot.project.curves if c.id in snapshot.selected_curve_ids]
                if curve.id not in {c.id for c in chosen}:
                    chosen.append(curve)
                self.candidates = detect_ensemble(curve, chosen, *args)
                detection["references"] = [
                    {"id": c.id, "name": c.name} for c in chosen if c.id != curve.id
                ]
            self.detection = detection
            self.candidates = sorted(manual + [
                c for c in self.candidates
                if not any(m.start <= c.start and c.end <= m.end for m in manual)
            ], key=lambda c: c.start)
            self.update_table()
            self.update_plot()
            self.status.setText(self.candidate_summary())

        def sample_clicked(self, index):
            if not self.manual.isChecked() or self.base_x is None:
                return
            half = self.grow.value()
            start, end = max(0, index - half), min(len(self.base_y) - 1, index + half)
            try:
                replacement = interpolate_interval(self.base_x, self.base_y, start, end)
            except Exception as error:
                QMessageBox.warning(self, _("Cosmic-ray removal"), str(error))
                return
            self.candidates.append(
                Candidate(
                    start,
                    end,
                    float("nan"),
                    SOURCE_MANUAL,
                    replacement,
                    accepted=True,
                    confidence="Uncertain",
                )
            )
            self.candidates.sort(key=lambda c: c.start)
            self.update_table()
            self.update_plot()
            self.status.setText(_("Manual candidate added; review and accept it if appropriate."))

        def update_table(self):
            self._updating = True
            self.table.setRowCount(len(self.candidates))
            for row, c in enumerate(self.candidates):
                check = QTableWidgetItem()
                check.setFlags(check.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                check.setCheckState(
                    Qt.CheckState.Checked if c.accepted else Qt.CheckState.Unchecked
                )
                lo, hi = (
                    sorted((self.base_x[c.start], self.base_x[c.end]))
                    if self.base_x is not None
                    else (0, 0)
                )
                values = [
                    check,
                    QTableWidgetItem(_(c.confidence)),
                    QTableWidgetItem(f"{lo:.6g} – {hi:.6g}"),
                    QTableWidgetItem(str(c.end - c.start + 1)),
                    QTableWidgetItem("—" if c.peak_width is None else f"{c.peak_width:.2f}"),
                    QTableWidgetItem(_("manual") if not np.isfinite(c.score) else f"{c.score:.1f}"),
                    QTableWidgetItem(_(c.source)),
                ]
                colour = QColor(CONFIDENCE_COLOURS[c.confidence])
                colour.setAlpha(65)
                for column, item in enumerate(values):
                    item.setBackground(colour)
                    item.setToolTip(
                        _("{confidence} cosmic-ray candidate; measured peak width: not available").format(
                            confidence=_(c.confidence))
                        if c.peak_width is None else
                        _("{confidence} cosmic-ray candidate; measured peak width: {width} points").format(
                            confidence=_(c.confidence), width=f"{c.peak_width:.2f}")
                    )
                    self.table.setItem(row, column, item)
            self.table.resizeColumnsToContents()
            self._updating = False

        def table_changed(self, item):
            if self._updating or item.column() != 0:
                return
            self.candidates[item.row()].accepted = item.checkState() == Qt.CheckState.Checked
            self.update_plot()

        def set_all(self, accepted):
            for c in self.candidates:
                c.accepted = accepted
            self.update_table()
            self.update_plot()

        def select_confidence(self, include_uncertain):
            for candidate in self.candidates:
                candidate.accepted = include_uncertain or candidate.confidence == "Safe"
            self.update_table()
            self.update_plot()

        def candidate_summary(self):
            counts = {
                label: sum(c.confidence == label for c in self.candidates)
                for label in CONFIDENCE_COLOURS
            }
            return ngettext(
                "{count} candidate: {safe} safe, {possible} possible, {uncertain} uncertain. "
                "Only safe candidates are selected by default; review the overlay before accepting.",
                "{count} candidates: {safe} safe, {possible} possible, {uncertain} uncertain. "
                "Only safe candidates are selected by default; review the overlay before accepting.",
                len(self.candidates),
            ).format(count=len(self.candidates), safe=counts["Safe"], possible=counts["Possible"],
                     uncertain=counts["Uncertain"])

        def remove_selected(self):
            row = self.table.currentRow()
            if row >= 0:
                self.candidates.pop(row)
                self.update_table()
                self.update_plot()

        def update_plot(self):
            if self._updating:
                return
            self.accept.setEnabled(any(candidate.accepted for candidate in self.candidates))
            if self.base_x is None or not self.candidates:
                if self._plot_session is not None and not self._plot_session.closed:
                    self._plot_session.set_preview()
                return
            preview = cleaned_values(self.base_y, self.candidates)
            segments, markers = [], []
            selected = self.table.currentRow()
            for row, candidate in enumerate(self.candidates):
                if candidate.accepted:
                    indices = np.arange(max(0, candidate.start-1), min(len(preview), candidate.end+2))
                    indices = indices[np.isfinite(self.base_x[indices]) & np.isfinite(preview[indices])]
                    if len(indices):
                        segments.append({'indices': indices, 'y': preview[indices], 'colour': '#0ea5a4'})
                peak = candidate.start + int(np.nanargmax(self.base_y[candidate.start:candidate.end+1]))
                markers.append({'index': peak, 'colour': CONFIDENCE_COLOURS[candidate.confidence],
                                'symbol': 'o' if candidate.confidence == 'Safe' else 'x',
                                'selected': row == selected})
            interval = None
            if 0 <= selected < len(self.candidates):
                candidate = self.candidates[selected]
                interval = (candidate.start, candidate.end)
            self.session().set_preview(segments=segments, markers=markers, selected_interval=interval)

        def apply(self):
            snapshot = self.snapshot()
            curve = self.current(snapshot)
            if curve is None or curve.id != self.curve_id:
                raise ValueError(_("The selected spectrum changed; run detection again."))
            if curve.content_hash != self.curve_hash:
                raise ValueError(_("The spectrum data changed; run detection again."))
            chosen = [c for c in self.candidates if c.accepted]
            if not chosen:
                raise ValueError(_("Select at least one correction."))
            result = cleaned_values(self.base_y, chosen)
            metadata = copy.deepcopy(curve.metadata.get(METADATA_KEY, {}))
            history = list(metadata.get("history", []))
            automatic = any(c.source != SOURCE_MANUAL for c in chosen)
            mask_rows = None
            if self.mask_repaired.isChecked() and self.can_mask():
                mask_rows = sorted({row for c in chosen for row in range(c.start, c.end + 1)})
            history.append(
                {
                    **(self.detection if automatic else {"method": SOURCE_MANUAL}),
                    "masked": mask_rows is not None,
                    "intervals": [
                        {
                            "x_min": float(min(curve.x[c.start], curve.x[c.end])),
                            "x_max": float(max(curve.x[c.start], curve.x[c.end])),
                            "points": c.end - c.start + 1,
                            "score": None if not np.isfinite(c.score) else c.score,
                            "source": c.source,
                            "confidence": c.confidence,
                            "peak_width_points": c.peak_width,
                        }
                        for c in chosen
                    ],
                }
            )
            metadata["history"] = history
            if not hasattr(services, "apply_y_replacement"):
                raise ValueError(_("This plugin requires a newer CurveMole version."))
            services.apply_y_replacement(
                curve.id,
                result,
                description=_("Accept cosmic-ray corrections"),
                metadata_key=METADATA_KEY,
                metadata=metadata,
                **({} if mask_rows is None else {"mask_rows": mask_rows}),
            )
            self.candidates = []
            self.base_y = result
            updated = self.snapshot()
            updated_curve = self.current(updated)
            self.curve_hash = updated_curve.content_hash if updated_curve else None
            self.update_table()
            self.update_plot()
            self.status.setText(ngettext(
                "Accepted {count} correction. Use Undo to restore the original spectrum.",
                "Accepted {count} corrections. Use Undo to restore the original spectrum.",
                len(chosen),
            ).format(count=len(chosen)) + " " + (
                _("The repaired points are masked.") if mask_rows is not None else
                _("The repaired points are not masked: mask them before fitting if they matter.")
            ))

    return CosmicRayPanel()


def register(api):
    api.add(
        "panels", "review", _("Cosmic-ray removal: review and clean"), cosmic_ray_panel, auto_show=True
    )
