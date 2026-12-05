# SPE Manager

View, export, convert and automatically import SPE spectra (WinSpec 2.x and LightField
3.0) in CurveMole. Open it from **View > Plugins > Panels > SPE Manager**.

Every file is read with CurveMole's own SPE importer, so the plugin supports exactly
the SPE variants CurveMole supports, now and in future releases. Files the importer
rejects (2D data, several regions, no wavelength calibration, damaged files) are
skipped and listed in the panel log with the reason.

## X axis

The switch selects what is loaded and exported:

* **nm**: the detector's calibrated wavelength.
* **cm⁻¹** (default): absolute wavenumber, `10⁷ / λ(nm)`.
* **Raman shift**: `10⁷ / λ_laser − 10⁷ / λ`. The laser wavelength is read from each SPE
  (SPE 2.x header field `laser_position`; for SPE 3.0 the plugin looks for a laser or
  excitation element in the XML footer). The value entered in the panel is only used for
  files that carry none, so spectra recorded with different lasers convert correctly.

Loaded spectra receive the conversion as a replayable CurveMole X transformation, so the
raw nm grid stays in the history. Changing the switch (or the fallback laser wavelength) converts
every SPE spectrum already in the project as one undoable step, whatever axis it is in now;
the current axis is stored in each spectrum's metadata. Spectra loaded outside the plugin
are treated as raw nm. Needs a CurveMole with `services.apply_x_formula`.

## Panel

* **Load SPE files / folder**: loads the selection as one series. An SPE containing
  several spectra is loaded into a series of its own. Needs a CurveMole with
  `services.import_files`.
* **Export**: the selected spectrum, the selected spectrum's series, or every SPE
  spectrum in the project, as two-column `txt`, `dat`, `xy`, `csv` or `xlsx`, in the unit
  chosen above. Existing files are never overwritten. Project spectra are exported from
  their raw wavelength grid and current intensity.
* **Convert without loading**: converts a folder (optionally with subfolders) or a
  selection of SPE files straight to text/xlsx, in the unit chosen next to the button.
  Nothing is loaded into CurveMole.
* **Automatic importer**: watches a folder and loads each new SPE with the chosen
  conversion. Enter a word to import only files whose name contains it. Several plugins
  can watch the same folder; if both would import the same file CurveMole asks you to set
  distinct filters or to import duplicates.
* **Ruby plugin**: reports whether the ruby pressure monitor is installed and how to
  install or open it. Both plugins can share a folder when their filters differ.

## Limits

* Exported project spectra assume the raw SPE wavelength grid. If points were deleted the
  current X is treated as nm.
* Importing from the panel runs on CurveMole's GUI thread; very large batches pause the
  interface briefly.

## Tests and citation

`pytest custom_plugins/by_main_developer/spe_manager`. Cite the exact CurveMole version
and this plugin's version (see Plugin Manager); the conversions are standard unit
definitions.
