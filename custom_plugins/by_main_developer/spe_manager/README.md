# SPE Manager

View, export, convert and automatically import SPE spectra (WinSpec 2.x and LightField
3.0) in CurveMole. Open it from **View > Plugins > Panels > SPE Manager**.

Every file is read with CurveMole's own SPE importer, so the plugin supports exactly
the SPE variants CurveMole supports, now and in future releases. Files the importer
rejects (2D data, several regions, no wavelength calibration, damaged files) are
skipped and listed in the panel log with the reason.

## Units and the laser wavelength

* **nm**: the detector's calibrated wavelength.
* **cm⁻¹**: absolute wavenumber, `10⁷ / λ(nm)`, without a correction for air (see below).
* **Raman shift**: `10⁷ / λ_laser − 10⁷ / λ`. It needs the laser wavelength.

The wavelengths are used as they are calibrated in the file, which does not say whether
they are wavelengths in air or in vacuum. A calibration with the usual tables of lamp lines
is in air; `10⁷ / λ` is then about 0.03% higher than the true (vacuum) wavenumber: 4 cm⁻¹ at
690 nm. For Raman shifts most of the difference cancels, provided the laser wavelength is
also the one in air: about 0.2 cm⁻¹ remain at a shift of 670 cm⁻¹ and 0.6 cm⁻¹ at 2300 cm⁻¹
(laser at 660 nm). The plugin applies no correction.

Only X is converted. Intensities stay counts per detector pixel: they are not multiplied by
dλ/dν̃ (`λ² / 10⁷`). This does not matter for narrow lines, but it changes the shape and the
maximum of broad bands compared with a spectrum recorded per unit of wavenumber.

The laser wavelength is **never assumed**. It is the value stored in the SPE or the value you
type for a spectrum. In SPE 2.x files it is the header field `laser_position`. In the XML
footer of SPE 3.0 files only fields that are certainly an excitation wavelength in nm are
read (such as `laserLine` of the wavelength mapping or `LaserWavelength`); if they disagree,
or there are only others such as the laser power, enter the value yourself.

**Laser λ (nm)** shows the laser of the selected spectrum and stays empty when there is none.
Type a value, with a decimal point or comma, to set it for the selected spectra; clear the
box to go back to the value in the file. Only a value you really change is applied. It
recalculates Raman shifts; spectra shown in nm or cm⁻¹ keep their X.

A spectrum without a laser wavelength is shown in nm. Asking for Raman shift for it keeps it
in nm and tells you to enter the laser wavelength; typing it converts the spectrum at once.

## Display

The nm / cm⁻¹ / Raman shift switch converts every SPE spectrum of the project, each with its
own laser, as one undoable step (CurveMole 1.7.1 and older need one step for each unit and one
for the settings). Click the unit already chosen to convert spectra loaded by other means.
Conversions are replayable CurveMole X transformations: the raw nm grid stays in the history.
New files are loaded in the chosen unit, also while the automatic importer is running.

The panel says which unit the selected spectrum is really in. It is worked out from the
spectrum's own history, so it stays right after **Restore original data**, Undo, duplicating,
averaging, resampling, deleting points, calibrating or shifting X, and reopening a project,
including projects saved by older versions of the plugin. For an average or resampled
spectrum not converted yet it is the unit of the spectra it was made from; if you have deleted
them, the X values must fit the detector's range in one unit only. If the unit cannot be
established, for example because two units fit or after a formula that is neither a unit
conversion nor a small correction, the spectrum is neither converted nor exported until you state it with **Set X unit…**.

**Fits:** functions already on a spectrum keep positions, widths and bounds in the previous
unit; so do fit ranges in CurveMole 1.7.1 and older. The panel warns you: choose the unit
before fitting, or undo the conversion.

## Panel

* **Files… / Folder…** (Load into CurveMole): loads the chosen files, or every SPE file of a
  folder, as one series in the chosen unit. An SPE containing several spectra is loaded into a
  series of its own. Needs a CurveMole with plugin API 1.3.
* **Export loaded spectra**: the selected spectrum, the selected spectrum's series, or every
  SPE spectrum in the project, as `txt`, `dat`, `xy`, `csv` or `xlsx`. **Displayed unit** writes
  the X of each spectrum as you see it. Choose another unit, or **All units**, and for all units
  choose one multi-column file, separate files with the unit in the name (`file_nm`,
  `file_cm-1`, `file_raman_shift`) or separate files in unit sub-folders (`nm/`, `cm-1/`,
  `raman_shift/`). The destination folder is typed or chosen in the panel. Raman shift is left
  out, and reported, for spectra without a laser wavelength.
* **Convert files without loading**: converts a folder (optionally with subfolders) or a
  selection of SPE files straight to files. It has its own unit, layout, format and
  destination folder, with the same choices as Export. Nothing is loaded into CurveMole.
  Raman shift uses each file's own laser wavelength.
* **Automatic exporter**: exports each new SPE spectrum as soon as it appears in the project
  (loaded from the panel, by the automatic importer, by CurveMole's own importer, or created as
  an average), using its own unit, layout, format and folder. Spectra already loaded are left
  alone unless you tick **Also export spectra already loaded**. A file that cannot be written is
  reported and tried again a few times, less and less often. A spectrum whose X unit is not
  known is exported once you set it, or once Undo or **Restore original data** makes it known again. The exporter is off when the panel
  opens and stops when you open another project.
* **Automatic importer**: watches a folder and loads each new SPE in the chosen unit.
  Enter a word to import only files whose name contains it. Several plugins can watch the
  same folder; if two would import the same file CurveMole asks you to set distinct filters
  or to import duplicates.

## Exported files

* Values are those shown in CurveMole, including calibrations and shifts of X and processing of
  Y. Version 1.4.1 and older exported the raw wavelengths of the file instead.
* The first line names the columns with their unit. A Raman shift also states its laser:
  `Raman_shift_cm-1_(laser_532_nm)`.
* Columns are added only when they are needed: `Sigma_Y`, or `Error_minus_…`/`Error_plus_…` with
  their confidence level, for spectra with Y errors, and `masked` (1 = excluded) when points are
  masked. X uncertainties and fit weights are not exported; the panel says so.
* Existing files are never overwritten (`name_2`, `name_3`…), and a file appears complete or not
  at all.

## Limits

* Only spectra CurveMole imported from a binary SPE are handled, whatever the file name: text
  files ending in `.spe` are ignored.
* The laser of a file is not passed on to averages of spectra that this plugin never loaded or
  converted: type it for the average.
* Importing from the panel runs on CurveMole's GUI thread; very large batches pause the
  interface briefly. In CurveMole 1.7.1 and older the automatic exporter has to copy the
  whole project to notice new spectra, so in large projects it checks less often.
* CurveMole 1.4.3 can export and convert, but not load from the panel or convert spectra
  already loaded; those buttons are disabled with an explanation.

## Tests and citation

`pytest custom_plugins/by_main_developer/spe_manager`. Cite the exact CurveMole version
and this plugin's version (see Plugin Manager); the conversions are standard unit
definitions.
