"""SPE Manager: batch import, wavelength conversion and safe batch export."""
from __future__ import annotations

import re
import struct
from contextlib import suppress
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np

from curvemole import Curve, Series
from curvemole.core.calculator import apply_custom_formula

OWNER = "org.curvemole.spe-manager"
META_KEY = "spe_manager"
HEADER_SIZE = 4100
MAX_DATA_BYTES = 256 * 1024 * 1024
MAX_XML_BYTES = 32 * 1024 * 1024
SPE3_NS = "{http://www.princetoninstruments.com/spe/2009}"
SPE3_DTYPES = {
    "MonochromeUnsigned16": np.dtype("<u2"),
    "MonochromeUnsigned32": np.dtype("<u4"),
    "MonochromeFloating32": np.dtype("<f4"),
}


def _spe2_layout(header: bytes, file_size: int):
    def value(offset, fmt):
        return struct.unpack_from("<" + fmt, header, offset)[0]

    nx, ny, frames = value(42, "H"), value(656, "H"), value(1446, "i")
    dtype = {0: "<f4", 1: "<i4", 2: "<i2", 3: "<u2"}.get(value(108, "h"))
    if (not dtype or nx < 2 or ny < 1 or not 1 <= frames <= 10000
            or value(1510, "h") > 1):
        raise ValueError("Unsupported SPE 2.x dimensions, frame count or pixel type.")
    if not value(3098, "B") or value(3101, "B") > 5 or value(3100, "B") != 4:
        raise ValueError("SPE 2.x requires a valid polynomial wavelength calibration in nm.")
    start, end, group = struct.unpack_from("<3H", header, 1512)
    if group < 1 or end < start or (end - start + 1) // group != nx:
        raise ValueError("Inconsistent SPE 2.x X ROI.")
    pixels = start + (group - 1) / 2 + np.arange(nx) * group
    coefficients = struct.unpack_from("<6d", header, 3263)
    x = np.polynomial.polynomial.polyval(
        pixels, coefficients[: value(3101, "B") + 1]
    )
    row_bytes = nx * np.dtype(dtype).itemsize
    frame_bytes = row_bytes * ny
    if frame_bytes * frames > MAX_DATA_BYTES:
        raise ValueError("SPE acquisition exceeds the 256 MiB import limit.")
    if file_size < HEADER_SIZE + frame_bytes * frames:
        raise ValueError("Incomplete SPE data; the acquisition may still be running.")
    return x, np.dtype(dtype), frames, ny, frame_bytes, row_bytes, 2.0


def _select_calibration(calibrations, block, name, ns):
    candidates = [] if calibrations is None else calibrations.findall(ns + name)
    links = block.get("calibrations")
    if links is not None:
        identifiers = {item.strip() for item in links.split(",")}
        candidates = [item for item in candidates if item.get("id") in identifiers]
    if len(candidates) > 1:
        raise ValueError(f"Ambiguous SPE 3.0 {name} calibration.")
    return candidates[0] if candidates else None


def _spe3_layout(stream, header: bytes, file_size: int):
    footer = struct.unpack_from("<Q", header, 678)[0]
    if footer < HEADER_SIZE or footer >= file_size:
        raise ValueError("SPE 3.0 XML footer is missing or incomplete.")
    if footer - HEADER_SIZE > MAX_DATA_BYTES or file_size - footer > MAX_XML_BYTES:
        raise ValueError("SPE 3.0 data or XML footer exceeds the import limit.")
    stream.seek(footer)
    try:
        root = ET.fromstring(stream.read(file_size - footer))
    except ET.ParseError as exc:
        raise ValueError("Invalid or incomplete SPE 3.0 XML footer.") from exc
    if root.tag not in {"SpeFormat", SPE3_NS + "SpeFormat"} or root.get("version") != "3.0":
        raise ValueError("SPE 3.0 XML footer does not match the binary header.")
    ns = SPE3_NS if root.tag.startswith("{") else ""
    frame_nodes = root.findall(f"{ns}DataFormat/{ns}DataBlock")
    if len(frame_nodes) != 1 or frame_nodes[0].get("type") != "Frame":
        raise ValueError("Unsupported SPE 3.0 frame layout.")
    frames_node = frame_nodes[0]
    regions = frames_node.findall(ns + "DataBlock")
    if len(regions) != 1 or regions[0].get("type") != "Region":
        raise ValueError("SPE 3.0 import requires exactly one region.")
    region = regions[0]
    try:
        nframes = int(frames_node.attrib["count"])
        dtype = SPE3_DTYPES[frames_node.attrib["pixelFormat"]]
        frame_size, frame_stride = int(frames_node.attrib["size"]), int(frames_node.attrib["stride"])
        width, height = int(region.attrib["width"]), int(region.attrib["height"])
        region_count = int(region.attrib["count"])
        region_size, region_stride = int(region.attrib["size"]), int(region.attrib["stride"])
    except (KeyError, ValueError) as exc:
        raise ValueError("Unsupported SPE 3.0 pixel format or invalid binary layout.") from exc
    if width < 2 or height < 1 or region_count != 1 or not 1 <= nframes <= 10000:
        raise ValueError("Unsupported SPE 3.0 dimensions or frame count.")
    expected_region_size = width * height * dtype.itemsize
    if (region_size != expected_region_size or frame_size != region_size
            or not region_size <= region_stride <= frame_stride
            or HEADER_SIZE + nframes * frame_stride > footer):
        raise ValueError("SPE 3.0 binary layout is inconsistent with its XML footer.")

    calibrations = root.find(ns + "Calibrations")
    mapping = _select_calibration(calibrations, frames_node, "WavelengthMapping", ns)
    if mapping is None:
        raise ValueError("SPE 3.0 file has no wavelength calibration in nm.")
    try:
        wavelength = mapping.findtext(ns + "Wavelength")
        wavelength_error = mapping.findtext(ns + "WavelengthError")
        if wavelength:
            x = np.asarray([float(v) for v in wavelength.split(",")], dtype=float)
        elif wavelength_error:
            pairs = [tuple(map(float, pair.split())) for pair in wavelength_error.split(",")]
            x = np.asarray([pair[0] for pair in pairs], dtype=float)
        else:
            raise ValueError("missing wavelength values")
    except (ValueError, IndexError) as exc:
        raise ValueError("Invalid SPE 3.0 wavelength calibration.") from exc
    if x.ndim != 1 or len(x) < 2 or not np.all(np.isfinite(x)):
        raise ValueError("Invalid SPE 3.0 wavelength calibration.")

    def orientation(element):
        if element is None:
            return set()
        flags = set(element.get("orientation", "Normal").split(",")) - {"Normal"}
        if not flags <= {"FlippedHorizontally", "FlippedVertically", "RotatedClockwise"}:
            raise ValueError("Unsupported SPE 3.0 calibration orientation.")
        return flags

    sensor = _select_calibration(calibrations, region, "SensorInformation", ns)
    sensor_mapping = _select_calibration(calibrations, region, "SensorMapping", ns)
    data_orientation = orientation(sensor)
    calibration_orientation = orientation(mapping)
    different = data_orientation ^ calibration_orientation
    if "RotatedClockwise" in different:
        raise ValueError("SPE 3.0 wavelength and sensor axes have different rotations.")
    horizontal_flag = ("FlippedVertically" if "RotatedClockwise" in data_orientation
                       else "FlippedHorizontally")
    if sensor_mapping is None:
        if len(x) != width:
            raise ValueError("SPE 3.0 wavelength count does not match the spectrum width.")
    else:
        try:
            start = int(sensor_mapping.attrib["x"])
            span = int(sensor_mapping.attrib["width"])
            binning = int(sensor_mapping.attrib["xBinning"])
        except (KeyError, ValueError) as exc:
            raise ValueError("Invalid SPE 3.0 sensor mapping.") from exc
        if start < 0 or binning < 1 or span != width * binning or start + span > len(x):
            raise ValueError("SPE 3.0 sensor mapping does not match wavelength calibration.")
        samples = start + (binning - 1) / 2 + np.arange(width) * binning
        x = np.interp(samples, np.arange(len(x)), x)
    if horizontal_flag in different:
        x = x[::-1]
    flip_rows = "FlippedVertically" in different
    row_bytes = width * dtype.itemsize
    return x, dtype, nframes, height, frame_stride, row_bytes, 3.0, region_size, flip_rows, horizontal_flag in different


def read_spe(path: str | Path):
    """Return calibrated X, data shaped (frame, mesh-row, X), and SPE metadata."""
    source = Path(path)
    size = source.stat().st_size
    with source.open("rb") as stream:
        header = stream.read(HEADER_SIZE)
        if len(header) != HEADER_SIZE:
            raise ValueError("Incomplete SPE header.")
        version = struct.unpack_from("<f", header, 1992)[0]
        if 2 <= version < 3:
            x, dtype, frames, rows, frame_stride, _row_bytes, version = _spe2_layout(header, size)
            flip_rows = flip_x = False
            region_size = frame_stride
        elif version == 3.0:
            (x, dtype, frames, rows, frame_stride, _row_bytes, version,
             region_size, flip_rows, flip_x) = _spe3_layout(stream, header, size)
        else:
            raise ValueError(f"Unsupported SPE version {version:g}.")
        delta = np.diff(x)
        if (not np.all(np.isfinite(x)) or
                not (np.all(delta > 0) or np.all(delta < 0))):
            raise ValueError("SPE wavelength calibration is non-finite or nonmonotonic.")
        cube = np.empty((frames, rows, len(x)), dtype=float)
        for frame_index in range(frames):
            stream.seek(HEADER_SIZE + frame_index * frame_stride)
            payload = stream.read(region_size)
            if len(payload) != region_size:
                raise ValueError("Incomplete SPE frame.")
            values = np.frombuffer(payload, dtype=dtype).reshape(rows, len(x))
            if flip_x:
                values = values[:, ::-1]
            if flip_rows:
                values = values[::-1, :]
            cube[frame_index] = values
    return x.astype(float), cube, {
        "version": version, "frames": int(frames), "rows_per_frame": int(rows),
        "points": int(len(x)), "mesh": bool(rows > 1),
    }


def curves_from_spe(path: str | Path):
    source = Path(path).resolve()
    x, cube, info = read_spe(source)
    curves = []
    for frame_index in range(cube.shape[0]):
        for row_index in range(cube.shape[1]):
            if info["mesh"]:
                label = f"{source.stem} — frame {frame_index + 1}, row {row_index + 1}"
            elif info["frames"] > 1:
                label = f"{source.stem} — frame {frame_index + 1}"
            else:
                label = source.stem
            metadata = {
                META_KEY: {
                    "source": str(source), "frame_index": frame_index,
                    "row_index": row_index, "rows_per_frame": info["rows_per_frame"],
                    "frames": info["frames"], "spe_version": info["version"],
                    "mesh": info["mesh"],
                }
            }
            curves.append(Curve(
                label, x, cube[frame_index, row_index],
                x_label="Wavelength", y_label="Intensity",
                x_unit="nm", y_unit="counts", source=str(source), metadata=metadata,
            ))
    return curves


def _is_spe_curve(curve):
    return isinstance(curve.metadata.get(META_KEY), dict)


def _convert_curve(curve):
    record = curve.metadata.get(META_KEY)
    if not isinstance(record, dict):
        return False
    if curve.x_unit == "cm⁻¹" or record.get("converted_to") == "cm-1":
        return False
    if curve.x_unit not in {"nm", "nanometres", "nanometers"}:
        return False
    if not np.all(np.isfinite(curve.x)) or np.any(curve.x <= 0):
        raise ValueError(f"{curve.name}: wavelength values must be finite and positive.")
    apply_custom_formula(curve, "x", "1.0e7/x")
    curve.x_label = "Wavenumber"
    curve.x_unit = "cm⁻¹"
    record["converted_to"] = "cm-1"
    record["original_x_unit"] = "nm"
    return True


def import_folder(context):
    from PySide6.QtWidgets import QFileDialog

    folder = QFileDialog.getExistingDirectory(None, "Select folder containing SPE files")
    if not folder:
        return "SPE import cancelled."
    root = Path(folder)
    files = sorted((p for p in root.iterdir() if p.is_file() and p.suffix.lower() == ".spe"),
                   key=lambda p: p.name.casefold())
    if not files:
        return f"No SPE files found in {root}."
    already = {
        (str(Path(c.source).resolve()), c.metadata.get(META_KEY, {}).get("frame_index"),
         c.metadata.get(META_KEY, {}).get("row_index"))
        for c in context.project.curves if _is_spe_curve(c) and c.source
    }
    folder_key = str(root.resolve())
    series = next((item for item in context.project.dataset.series
                   if item.metadata.get(META_KEY, {}).get("folder") == folder_key), None)
    is_new_series = series is None
    if series is None:
        series = Series(f"SPE — {root.name}")
        series.metadata.setdefault(META_KEY, {})["folder"] = folder_key
    imported = skipped = 0
    pending_curves = []
    errors = []
    for path in files:
        try:
            curves = curves_from_spe(path)
            for curve in curves:
                key = (str(Path(curve.source).resolve()),
                       curve.metadata[META_KEY]["frame_index"],
                       curve.metadata[META_KEY]["row_index"])
                if key in already:
                    skipped += 1
                    continue
                pending_curves.append(curve)
                already.add(key)
                imported += 1
        except Exception as exc:
            errors.append(f"{path.name}: {exc}")
    if not imported:
        return (f"No new spectra imported. Already present: {skipped}. "
                + ("Errors: " + "; ".join(errors[:8]) if errors else ""))
    if is_new_series:
        context.project.add_series(series)
    for curve in pending_curves:
        context.project.add_curve(curve, series)
    context.data["last_import"] = {
        "folder": str(root), "files": len(files), "spectra": imported, "skipped": skipped,
        "errors": errors[:20],
    }
    message = f"Imported {imported} spectra from {len(files)} SPE files into series '{series.name}'."
    if skipped:
        message += f" Skipped {skipped} spectra already present in the project."
    if errors:
        message += " Some files were skipped: " + "; ".join(errors[:8])
    return message


def convert_selected(context):
    ids = list(context.selected_curve_ids)
    if not ids and context.active_curve_id:
        ids = [context.active_curve_id]
    if not ids:
        return "Select one or more SPE spectra first."
    curves = [context.project.dataset.curve(cid) for cid in ids]
    converted = sum(_convert_curve(curve) for curve in curves)
    return f"Converted {converted} of {len(curves)} selected SPE spectra to cm⁻¹."


def convert_all(context):
    curves = [curve for curve in context.project.curves if _is_spe_curve(curve)]
    if not curves:
        return "No SPE Manager spectra are present in the project."
    converted = sum(_convert_curve(curve) for curve in curves)
    return f"Converted {converted} of {len(curves)} SPE spectra to cm⁻¹."


def _safe_stem(value):
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value)).strip("._")
    return cleaned or "spectrum"


def export_curve(curve, destination: Path, extension: str):
    record = curve.metadata.get(META_KEY)
    if not isinstance(record, dict):
        raise ValueError("This spectrum was not imported by SPE Manager.")
    source = Path(record["source"])
    frame = int(record["frame_index"]) + 1
    row = int(record["row_index"]) + 1
    stem = _safe_stem(source.stem)
    suffix = f"_frame_{frame:04d}"
    unit_suffix = "cm-1" if curve.x_unit == "cm⁻¹" else "nm"
    if int(record.get("rows_per_frame", 1)) > 1:
        suffix += f"_row_{row:04d}"
    target = destination / f"{stem}{suffix}_{unit_suffix}{extension}"
    destination.mkdir(parents=True, exist_ok=True)
    # Exclusive creation is the final no-overwrite guard, including concurrent exports.
    try:
        with target.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write("# Exported by CurveMole SPE Manager\n")
            stream.write(f"# source: {source}\n")
            stream.write(f"# frame: {frame}; row: {row}\n")
            stream.write(f"# x_unit: {curve.x_unit}; y_unit: {curve.y_unit}\n")
            stream.write("# x\ty\n")
            np.savetxt(stream, np.column_stack((curve.x, curve.y)), delimiter="\t", fmt="%.12g")
    except FileExistsError:
        return False, target
    except Exception:
        with suppress(OSError):
            target.unlink(missing_ok=True)
        raise
    return True, target


def create_panel(context):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QCheckBox,
        QComboBox,
        QFileDialog,
        QHBoxLayout,
        QLabel,
        QListWidget,
        QListWidgetItem,
        QMessageBox,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )

    services = context.services

    class SpeExportPanel(QWidget):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("SPE Manager")
            layout = QVBoxLayout(self)
            intro = QLabel(
                "Export spectra imported by SPE Manager. All spectra are selected by default; "
                "uncheck individual entries to export only a subset."
            )
            intro.setWordWrap(True)
            layout.addWidget(intro)
            self.items = QListWidget()
            layout.addWidget(self.items, 1)
            row = QHBoxLayout()
            select_all = QPushButton("Select all")
            select_none = QPushButton("Select none")
            refresh = QPushButton("Refresh")
            row.addWidget(select_all)
            row.addWidget(select_none)
            row.addWidget(refresh)
            layout.addLayout(row)
            self.format = QComboBox()
            self.format.addItem("DAT", ".dat")
            self.format.addItem("ASCII", ".txt")
            self.format.addItem("XY", ".xy")
            layout.addWidget(QLabel("Export format"))
            layout.addWidget(self.format)
            self.source_folder = QCheckBox("Save each file in its source folder / converted")
            self.source_folder.setChecked(True)
            layout.addWidget(self.source_folder)
            self.destination = QLabel("Default: each source folder / converted")
            layout.addWidget(self.destination)
            choose = QPushButton("Choose a common output folder…")
            layout.addWidget(choose)
            export = QPushButton("Export checked spectra")
            layout.addWidget(export)
            self.status = QLabel("")
            self.status.setWordWrap(True)
            layout.addWidget(self.status)
            self.common_folder = None
            select_all.clicked.connect(lambda: self._check_all(True))
            select_none.clicked.connect(lambda: self._check_all(False))
            refresh.clicked.connect(self.refresh)
            choose.clicked.connect(self.choose_folder)
            self.source_folder.toggled.connect(self._folder_mode)
            export.clicked.connect(self.export_checked)
            self.refresh()

        def _folder_mode(self, checked):
            self.destination.setText(
                "Default: each source folder / converted" if checked
                else (str(self.common_folder) if self.common_folder else "Choose a common output folder")
            )

        def _check_all(self, checked):
            for index in range(self.items.count()):
                self.items.item(index).setCheckState(
                    Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
                )

        def refresh(self):
            try:
                snapshot = services.snapshot()
                curves = [c for c in snapshot.project.curves if _is_spe_curve(c)]
                self.items.clear()
                for curve in curves:
                    record = curve.metadata[META_KEY]
                    item = QListWidgetItem(curve.name)
                    item.setData(Qt.ItemDataRole.UserRole, curve.id)
                    item.setToolTip(
                        f"{record['source']} — frame {record['frame_index'] + 1}, "
                        f"row {record['row_index'] + 1}"
                    )
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(Qt.CheckState.Checked)
                    self.items.addItem(item)
                self.status.setText(f"{len(curves)} SPE spectra available.")
            except Exception as exc:
                self.status.setText(str(exc))

        def choose_folder(self):
            folder = QFileDialog.getExistingDirectory(self, "Choose export folder")
            if folder:
                self.common_folder = Path(folder)
                self.source_folder.setChecked(False)
                self._folder_mode(False)

        def export_checked(self):
            try:
                selected = {
                    self.items.item(i).data(Qt.ItemDataRole.UserRole)
                    for i in range(self.items.count())
                    if self.items.item(i).checkState() == Qt.CheckState.Checked
                }
                if not selected:
                    self.status.setText("No spectra selected.")
                    return
                snapshot = services.snapshot()
                curves = [c for c in snapshot.project.curves if c.id in selected and _is_spe_curve(c)]
                extension = self.format.currentData()
                created, existing, errors = [], [], []
                for curve in curves:
                    try:
                        if self.source_folder.isChecked():
                            target_dir = Path(curve.metadata[META_KEY]["source"]).resolve().parent / "converted"
                        else:
                            if self.common_folder is None:
                                raise ValueError("Choose a common output folder first.")
                            target_dir = self.common_folder
                        written, path = export_curve(curve, target_dir, extension)
                        (created if written else existing).append(str(path))
                    except Exception as exc:
                        errors.append(f"{curve.name}: {exc}")
                message = f"Exported {len(created)} spectra; left {len(existing)} existing files untouched."
                if errors:
                    message += " Errors: " + "; ".join(errors[:8])
                self.status.setText(message)
                QMessageBox.information(self, "SPE Manager export", message)
            except Exception as exc:
                self.status.setText(str(exc))
                QMessageBox.warning(self, "SPE Manager", str(exc))

    return SpeExportPanel()


def register(api):
    api.add("actions", "import_folder", "Import SPE folder…", import_folder,
            description="Import every SPE file in a folder into one series")
    api.add("transformations", "convert_selected", "Convert selected SPE spectra: nm → cm⁻¹",
            convert_selected, description="Convert selected SPE spectra to wavenumber")
    api.add("transformations", "convert_all", "Convert all SPE spectra: nm → cm⁻¹",
            convert_all, description="Convert every SPE Manager spectrum to wavenumber")
    api.add("panels", "export", "SPE Manager export", create_panel,
            description="Select and batch-export SPE spectra", auto_show=False)
