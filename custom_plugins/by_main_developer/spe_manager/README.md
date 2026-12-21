# SPE Manager

View, export, convert and automatically import SPE spectra (WinSpec 2.x and LightField
3.0) in CurveMole. Open it from **View > Plugins > Panels > SPE Manager**.

Every file is read with CurveMole's own SPE importer, so the plugin supports exactly
the SPE variants CurveMole supports, now and in future releases. Files the importer
rejects (2D data, several regions, no wavelength calibration, damaged files) are
skipped and listed in the panel log with the reason.

## Units and the laser wavelength

* **nm**: the detector's calibrated wavelength.
* **cm⁻¹**: absolute wavenumber, `10⁷ / λ(nm)`. It needs nothing else.
* **Raman shift**: `10⁷ / λ_laser − 10⁷ / λ`. It needs the laser wavelength.

The laser wavelength is **never assumed**. It is the value stored in the SPE (SPE 2.x
header field `laser_position`; for SPE 3.0 the plugin looks for a laser or excitation
wavelength in the XML footer, ignoring settings such as the laser power) or the value you type for a spectrum. The panel shows the laser of
the selected spectrum in **Laser λ of the selected spectrum (nm)**; the box stays empty when
there is none. Type a value to set it for the selected spectra (several selected spectra all
receive it); clear the box to go back to the value in the file.

A spectrum without a laser wavelength is shown in nm. Asking for Raman shift for it keeps it
in nm and tells you to enter the laser wavelength; typing it converts the spectrum at once.

## Display

The nm / cm⁻¹ / Raman shift switch only chooses how spectra are *displayed*. Spectra are
converted when they are loaded (each file with its own laser) and the switch converts every
SPE spectrum of the project again as one undoable step. Conversions are replayable CurveMole
X transformations: the raw nm grid stays in the history, and the current unit and laser are
stored in each spectrum's metadata. Spectra loaded outside the plugin are treated as raw nm.

## Panel

* **Load SPE files / folder**: loads the selection as one series, in the displayed unit.
  An SPE containing several spectra is loaded into a series of its own. Needs a CurveMole
  with plugin API 1.3.
* **Export loaded spectra**: the selected spectrum, the selected spectrum's series, or every
  SPE spectrum in the project, as `txt`, `dat`, `xy`, `csv` or `xlsx`. By default the file has
  two columns in the displayed unit. Choose another unit, or **All units**, and for all units
  choose one multi-column file, separate files with the unit in the name (`file_nm`,
  `file_cm-1`, `file_raman_shift`) or separate files in unit sub-folders (`nm/`, `cm-1/`,
  `raman_shift/`). The destination folder is typed or chosen in the panel. Raman shift is left
  out, and reported, for spectra without a laser wavelength. Existing files are never
  overwritten.
* **Convert files without loading**: converts a folder (optionally with subfolders) or a
  selection of SPE files straight to files. It has its own unit, layout, format and
  destination folder, with the same choices as Export. Nothing is loaded into CurveMole.
  Raman shift uses each file's own laser wavelength.
* **Automatic exporter**: exports each new SPE spectrum as soon as it appears in the project
  (loaded from the panel, by the automatic importer or by CurveMole's own importer), using its
  own unit, layout, format and folder. Spectra already loaded are left alone unless you tick
  **Also export spectra already loaded**. It is off every time the project is opened.
* **Automatic importer**: watches a folder and loads each new SPE in the displayed unit.
  Enter a word to import only files whose name contains it. Several plugins can watch the
  same folder; if two would import the same file CurveMole asks you to set distinct filters
  or to import duplicates.

## Limits

* Exported project spectra assume the raw SPE wavelength grid. If points were deleted the
  current X is treated as nm.
* Importing from the panel runs on CurveMole's GUI thread; very large batches pause the
  interface briefly.
* CurveMole 1.4.3 can export and convert, but not load from the panel or convert spectra
  already loaded; those buttons are disabled with an explanation.

## Tests and citation

`pytest custom_plugins/by_main_developer/spe_manager`. Cite the exact CurveMole version
and this plugin's version (see Plugin Manager); the conversions are standard unit
definitions.
