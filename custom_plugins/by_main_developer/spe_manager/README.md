# SPE Manager

SPE Manager is a CurveMole plugin for batch importing Princeton Instruments `.spe`
files, converting wavelength axes to wavenumbers, and exporting spectra in common
text-based formats.

## Features

- Select a folder and import all top-level `.spe` files into one CurveMole series.
- Import multiple acquisitions/frames from one file as individual 1D curves.
- Treat a 2D SPE image/mesh as a sequence of 1D spectra: every mesh row in every
  frame becomes an independent curve. No 2D image reconstruction is performed.
- Skip spectra that are already present when the same folder is imported again.
- Convert selected or all SPE Manager curves from nm to cm⁻¹ using
  `wavenumber = 10^7 / wavelength`.
- Batch-export all or a checked subset as DAT, ASCII (`.txt`) or XY (`.xy`).
- Export to a `converted` subfolder beside each source file by default.
- Never overwrite an existing export. Repeated exports add only files that are
  still missing.

## Supported SPE layouts

The plugin reads calibrated, single-region Princeton Instruments SPE 2.x and
LightField SPE 3.0 files with supported numeric pixel types and a wavelength
calibration in nanometres. SPE 2.x image height and SPE 3.0 region height are
interpreted as the number of 1D spectra per frame. Multiple frames and mesh rows
are flattened in frame-major, then row-major order.

Unsupported or ambiguous layouts are reported per file and do not prevent other
files in the selected folder from being imported. The parser enforces a 256 MiB
binary-data limit and a 32 MiB SPE 3.0 XML-footer limit.

## Use

1. Install the plugin folder through **File → Plugin Manager → Choose folder…**.
2. Scan, inspect, then explicitly trust and enable **SPE Manager**.
3. Choose **Tools → Plugins → Actions → Import SPE folder…** and select the folder. The batch import is one undoable action; because Plugin API 1 has no general background job for custom mesh parsing, very large folders may temporarily occupy the GUI thread.
4. Convert data using **Data → Plugins → Transformations**:
   - Convert selected SPE spectra: nm → cm⁻¹
   - Convert all SPE spectra: nm → cm⁻¹
5. Open **View → Plugins → SPE Manager export** to select spectra and export them.

All spectra are checked for export by default. Uncheck any spectra that should be
left out. DAT, ASCII and XY are tab-delimited two-column text files with provenance
headers. If a target filename already exists, it is left untouched.

## Export naming

Each output name is based on the source SPE filename and its zero-based acquisition
indices (displayed as one-based indices), for example:

- `sample_frame_0001_nm.dat` for a single-row acquisition in wavelength units;
- `sample_frame_0002_row_0003_cm-1.xy` for the third mesh row in the second frame after conversion.

The source SPE files are never modified.

## Development and tests

Requires the Python environment bundled with CurveMole (Python 3.12+, NumPy,
PySide6 and the normal CurveMole dependencies).

Run the plugin tests from the CurveMole source checkout:

```bash
pytest custom_plugins/by_main_developer/spe_manager/test_plugin.py
python scripts/validate_community_plugins.py custom_plugins/by_main_developer/spe_manager
```

The plugin uses only the documented Plugin API 1 extension kinds and does not
modify CurveMole core files. Folder import is an undoable action; wavelength
conversion is an undoable transformation; export is a non-destructive file
operation.
