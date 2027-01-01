# Changelog


All notable changes follow Keep a Changelog and Semantic Versioning.

## [Unreleased]

### Added

- The Fityk importer converts more functions: split Gaussian, Lorentzian and
  pseudo-Voigt, Pearson VII, EMG, log-normal, Doniach-Sunjic, sigmoid,
  exponential decay and two-node polylines. What cannot be converted exactly is
  left out, and the import gives the reason.
- New translations of the main developer's plugins reach installed plugins with
  each stable release, through Plugin updates.

### Fixed

- **Fityk importer:** a function that the file redefines with another formula was
  imported as the standard one. It is now left out with a message. Import again
  Fityk files that contain `define` or `undefine` commands.
- **Ruby pressure:** a result that was ready while CurveMole was busy was lost. It
  is now stored as soon as CurveMole is free. Smooth calculated spectra without
  noise no longer give a false warning about correlated noise.
- **SPE Manager:** automatic export resumes after Undo or after restoring a
  spectrum.
- **X calibration:** calibrating X keeps the same points in the fit range, and
  restoring X gives back the original range.
- **Export updates:** CurveMole tells how many superseded files it kept and why,
  also on the command line and in workflows.
- Table headings that were cut off in the Gaussian priors dialog and in the X
  calibration and cosmic ray plugins.

<!-- BEGIN AUTOMATED CHANGES: do not edit inside this block -->
### Added

- New plugin translations reach installed copies with each stable release. ([`e4c99ab7`](https://github.com/SebRoLENS/curvemole/commit/e4c99ab7f0a3a98660bbecd35332fb1649f68fa7))
- Import more Fityk functions in the Fityk importer (1.3.0). ([`6170cf5d`](https://github.com/SebRoLENS/curvemole/commit/6170cf5d4ed962f77618544e221095712d2a6d20))
- Say which superseded files were kept in the folder, and why. ([`cf5655b1`](https://github.com/SebRoLENS/curvemole/commit/cf5655b15f1ebcd740dd133e3c5761d3d5d56250))

### Changed

- Keep each automated test independent of the ones that ran before it. ([`83dfd0fe`](https://github.com/SebRoLENS/curvemole/commit/83dfd0fea29822c2220d66af97676375eb949e7e))
- Build the Windows folder and standalone executable from one PyInstaller analysis. ([`922b9e37`](https://github.com/SebRoLENS/curvemole/commit/922b9e37225c3e51720bf043502f8b9c36108b93))
- Run the test suite in one process per core and measure its coverage completely. ([`0bb90831`](https://github.com/SebRoLENS/curvemole/commit/0bb908314c211c4d1f693ebc974b3ab3558fe133))

### Fixed

- Resume automatic export when Undo or Restore makes the X unit known. ([`c3904cfa`](https://github.com/SebRoLENS/curvemole/commit/c3904cfaad3892c223f622b6770f728198fddcd2))
- Keep fit ranges outside the data empty while calibrated. ([`db9a6bda`](https://github.com/SebRoLENS/curvemole/commit/db9a6bda3fc16e3ddab492c454e9ffbb550ff45c))
- No correlated-noise warning for calculated spectra without noise. ([`e38cf4fa`](https://github.com/SebRoLENS/curvemole/commit/e38cf4fa392aa2c20eeeb361155f9c4997ba9376))
- Keep an uncertainty that is ready while CurveMole runs an analysis. ([`a0467072`](https://github.com/SebRoLENS/curvemole/commit/a046707281d3cbb484c0456a92bf88c25ccc6115))
- Show the whole "Standard deviation" heading of the priors table in every language. ([`5fd3e2b5`](https://github.com/SebRoLENS/curvemole/commit/5fd3e2b545c39d026fc3708d70ec2e9901ccb4c6))
- Say that an invalid candidate could not be fitted, not that it did not converge. ([`d0808e5a`](https://github.com/SebRoLENS/curvemole/commit/d0808e5ac21380bde8e815aa02913590e8662d28))
- Report redefined Fityk functions instead of importing the standard ones. ([`e7ebdf0c`](https://github.com/SebRoLENS/curvemole/commit/e7ebdf0c13579cbe3cfa5b0c6820d7277c12892d))
- Show the whole headings of the reference table in every language. ([`6c211269`](https://github.com/SebRoLENS/curvemole/commit/6c2112692f48621c73934c14074f1ca0dfe26d69))
- Show the whole headings of the candidate table before a spectrum is loaded. ([`bfd38b84`](https://github.com/SebRoLENS/curvemole/commit/bfd38b8457d9bd0fdd5db2b2026913c70ba00a53))
- Never import a Fityk Polyline that an older CurveMole draws differently. ([`78a60793`](https://github.com/SebRoLENS/curvemole/commit/78a6079366d36e1215bb69fae53cf15796d02c16))
- Keep the parameter names of the priors table readable with large fonts. ([`3c867832`](https://github.com/SebRoLENS/curvemole/commit/3c8678324e522a924c6d422719b22651caad153f))

### Documentation

- Do not publish plugins while a stable release is running. ([`341a99e3`](https://github.com/SebRoLENS/curvemole/commit/341a99e3db6e00085170ab151f9e7c21f7bd0893))
- Notes for 1.7.4. ([`ce95a4e9`](https://github.com/SebRoLENS/curvemole/commit/ce95a4e945988849221ea0ef435ec22d78c36691))
<!-- END AUTOMATED CHANGES -->

## [1.7.3] - 2027-01-01

### Added

- Swedish translation of the application, plugins and website, complete
  thanks to Daniel Nylander — tack så mycket! The cosmic ray, Fityk, Ruby
  pressure, SPE Manager and X calibration plugins have a new version that
  contains it.
- The website has a language menu at the top of every page, on phones too. A new
  language translated on Weblate joins the website by itself when its website
  texts are 90% complete.

### Fixed

- The website showed the citation note and the version link in English in every
  language, and each release discarded their translations.

### Changed

- Updated translations. ([`a541233f`](https://github.com/SebRoLENS/curvemole/commit/a541233fae43c7b57d1af1a520f61fd28b34c8ea))

### Documentation

- Discover website languages from catalogs automatically. ([`4621284b`](https://github.com/SebRoLENS/curvemole/commit/4621284b46687b4d8d2610bd09348044c80b7c60))
- Thank Daniel Nylander for the complete Swedish translation. ([`113d487e`](https://github.com/SebRoLENS/curvemole/commit/113d487e8ecced58a329a81736e468c19ffa045c))

## [1.7.2] - 2026-12-27

### Results worth checking after this update

Saved projects keep their stored numbers. The items below matter when you import, fit, analyse or export again.

- **MCMC with X uncertainties:** slopes were biased towards zero when the X values are measurements. Run those analyses again. The previous formula remains available as the Berkson option, for X values that were set rather than measured. Old results open and are marked as computed by 1.7.1.
- **Current-view figures:** spectra with decreasing X could be exported with each error bar on the wrong point. Export those figures again.
- **Imported files:** import again Bruker OPUS files stored as integers, GSAS STD files (uncertainties), NetCDF-4 and NeXus data with scale factors or offsets, and PANalytical XRDML raw counts measured with an attenuator.
- **SPE Manager exports:** export again spectra that had been calibrated, shifted, averaged or shortened. The Raman column is now named after the laser, for example `Raman_shift_cm-1_(laser_532_nm)`.
- **Decimal commas:** `0,125` is no longer read as 125. A typed `1,234` is refused because it is ambiguous, and files with only such values show a warning.
- **Confidence bands and intervals:** some change for fits of several spectra and for narrow lines at large X. Automatic block bootstrap intervals are wider for correlated residuals.
- **Recomputed backgrounds and data steps:** airPLS and rolling ball backgrounds, new interval-area normalisations and new averages of masked spectra give corrected values.
- **Random analyses:** bootstrap, Monte Carlo and MCMC use new default seeds, so repeated analyses differ slightly from 1.7.1. A seed you choose still repeats.

### Changes in behaviour

- **Command line:** existing outputs, including `compare-models` tables, are replaced only with `--force`. `--output name.txt` writes `name.txt.fitproj`. `--peaks N` fits only the peaks it finds, with a warning.
- **Workflows:** `compare_models` includes the background added during preparation, so the comparison values can change. A candidate that fails is reported with exit code 4 and no longer stops the run. Naming the same spectrum twice in `fit.spectrum_weights` is an error.
- **Model comparison:** fits with different X uncertainties or X treatment are not compared.
- **MCMC priors:** priors are no longer proposed from the fit of the same data.
- **Cosmic ray removal:** no longer marks real lines on bands as safe to remove in most cases, but finds fewer weak spikes.
- **Plugins:** plugin API 1.4. Plugins need permission to send signals to other processes. A plugin removed from trust in one window is not trusted again by another.
- **Export folders of earlier versions:** updating such a folder keeps files it no longer writes, including covariance tables of deleted fits. Export to a new folder for a clean result.
- **File permissions:** new projects follow the system defaults, so other users of a shared computer may be able to read them. Existing files keep their permissions.
- **Older versions:** CurveMole 1.7.1 cannot open a project that contains a normalisation to the area of an X interval made with 1.7.2 or later, because it would show different values. Projects saved by 1.7.1 open in 1.7.2 with unchanged data.
- **Profile analysis:** for a fit made by 1.7.1 with L-BFGS-B, simplex or Powell it can ask for a new fit, because 1.7.2 can find a slightly better minimum. Fit again, then run the profile.

### Added

- Add one shared set of rules for reading numbers written with commas or points. ([`422d69a3`](https://github.com/SebRoLENS/curvemole/commit/422d69a3a0153780317f386be7cffbf2fa223ec5))
- Add number fields that keep decimal commas and exponents as typed. ([`7f6af19a`](https://github.com/SebRoLENS/curvemole/commit/7f6af19a17fca6db23136b1b4ade51cbfe812d12))
- Include the automatic background in workflow model comparisons, and keep the fit when a candidate fails. ([`e1984f75`](https://github.com/SebRoLENS/curvemole/commit/e1984f7549c840596e8d2768c0a853ebda4b64f1))
- Add no undo step for plugin actions that leave their settings unchanged. ([`f3220bac`](https://github.com/SebRoLENS/curvemole/commit/f3220bac0da7618a57a9ba7a414d5dfb2d5b51f7))
- Integrate interval normalisation between the exact limits and check calculator inputs. ([`dc118811`](https://github.com/SebRoLENS/curvemole/commit/dc118811fa91ed97d07d7e62350bb9e258298776))

### Changed

- Warn when an imported comma may be a decimal or a thousands separator. ([`af583c10`](https://github.com/SebRoLENS/curvemole/commit/af583c100101753a18a1dd9692f284c8033fe7da))
- Draw spectra with more than 4000 points and uncertainties. ([`05c0c45b`](https://github.com/SebRoLENS/curvemole/commit/05c0c45bb5871e09782f2075223538e4e877ad25))
- Keep error bars that reach zero visible on logarithmic axes. ([`b8946d63`](https://github.com/SebRoLENS/curvemole/commit/b8946d63fb579d958d85b1c32f7a59de5d0e0c74))
- Make compare-models ask for --force before replacing tables and refuse ambiguous spectrum names. ([`8335b667`](https://github.com/SebRoLENS/curvemole/commit/8335b66798ac9b8bc00f35ffce35b331b4e143cb))
- Frame the data again when an axis becomes logarithmic or linear. ([`5e393ae3`](https://github.com/SebRoLENS/curvemole/commit/5e393ae383250fa9ff1641b95fd57023776783ca))
- Update or integrate only the AppImage CurveMole is running from. ([`be5503ff`](https://github.com/SebRoLENS/curvemole/commit/be5503ff457df9d125464f7849ffa45665508aed))
- Accept workflows with compare_models when the interface is not in English. ([`f282515e`](https://github.com/SebRoLENS/curvemole/commit/f282515ecc2f60c5a0795097baa432d6654dcdce))
- Keep the current project file and outside edits when a plugin command is undone. ([`ed8d65b8`](https://github.com/SebRoLENS/curvemole/commit/ed8d65b81415c414131bd61ca1526b95134036cc))
- Revert background: show a fit as current only if it still matches the data and model. ([`d614e8ca`](https://github.com/SebRoLENS/curvemole/commit/d614e8ca2a4db13edb4ff7d4098d63a91f771df7))
- Keep changes plugin actions make through services and report unusable input without disabling the plugin. ([`8f1722fa`](https://github.com/SebRoLENS/curvemole/commit/8f1722fae76c3cb999c73c32d353d914cc52948d))
- Report unusable workflow values as validation errors, and keep output scales in dumped workflows. ([`c18318ff`](https://github.com/SebRoLENS/curvemole/commit/c18318ff6f4d862efc4dc80fce0c5d3f60e0ca1a))
- Offer CurveMole's number parsing and number fields to plugins (plugin API 1.4). ([`37da5868`](https://github.com/SebRoLENS/curvemole/commit/37da5868665247696270252c521c2d3b2bb05404))
- Show untranslated texts in English instead of blank and keep plugin translations to the plugin. ([`f807253d`](https://github.com/SebRoLENS/curvemole/commit/f807253d9ddc556139616e5fce1be92c33ba13b9))
- Delete the panels and timers of a disabled or removed plugin. ([`cdc8c032`](https://github.com/SebRoLENS/curvemole/commit/cdc8c0322a7d4d82021df565f55ad1d354d80d1f))
- Keep fit states right when masks, Copy fit and background subtraction are applied or undone. ([`7b0f90a3`](https://github.com/SebRoLENS/curvemole/commit/7b0f90a37a78bdc19dffaa0b1da63a341fdfd48c))
- Keep solver diagnostics in ruby pressure results and check the X unit and near-zero pressures. ([`98efa820`](https://github.com/SebRoLENS/curvemole/commit/98efa8202d37cbcd8e6afbcf55a35bcaeceddc9b))
- Keep the chosen sigma_x and error columns when the header option changes. ([`63c03951`](https://github.com/SebRoLENS/curvemole/commit/63c039518bc06625925f3e04a5a1d3194314977f))
- Keep recovery copies safe from unusual project identifiers. ([`19b1d3fa`](https://github.com/SebRoLENS/curvemole/commit/19b1d3fa65cee5ee6cd9b5bf677928ad5ae9b6f6))
- Record fits per spectrum in projects made by workflows and the command line. ([`ee92acc0`](https://github.com/SebRoLENS/curvemole/commit/ee92acc095d29a446949922b5501cdb755f90fd8))
- Remove the installer's running-application check that could never trigger. ([`5ba1804d`](https://github.com/SebRoLENS/curvemole/commit/5ba1804dbf3163fd7cff49b35793ba81a5090474))
- Install an update only after CurveMole has closed and never mark unsaved work as saved. ([`aaae8ef8`](https://github.com/SebRoLENS/curvemole/commit/aaae8ef89bac87d6f21b4c136b103ae9c9ee77a2))
- State the ruby reference wavelength in use, and offer a shared reference and vacuum-to-air conversion. ([`0b08472b`](https://github.com/SebRoLENS/curvemole/commit/0b08472bbdc364008fc05b43aeb24ab4c82370bf))
- Finish L-BFGS-B, Nelder-Mead and Powell fits at the true least-squares minimum. ([`e5e1ec34`](https://github.com/SebRoLENS/curvemole/commit/e5e1ec341777652db2cc1665013411b329d46a7e))
- Let the ruby pressure uncertainty include temperature, reference and wavelength-calibration uncertainties. ([`b73a86a3`](https://github.com/SebRoLENS/curvemole/commit/b73a86a3ff708fb58f270d9747d7610ae2931e72))
- Import waiting files one after another in automatic folder import. ([`f2375f41`](https://github.com/SebRoLENS/curvemole/commit/f2375f41832d3d418b76709c52b8ed131e538988))
- Append the extension to saved names containing a dot instead of replacing part of the name. ([`613e3d72`](https://github.com/SebRoLENS/curvemole/commit/613e3d72a03d198445aa4f515ffe331505ba05a8))
- Skip an empty first column and refuse files without numbers in automatic import. ([`ae1652c4`](https://github.com/SebRoLENS/curvemole/commit/ae1652c45dd53aa78a2507b6c5d0a996240dcc53))
- Keep the newest and unreadable labels after deleting a recovery copy. ([`95013dba`](https://github.com/SebRoLENS/curvemole/commit/95013dbad61a0245d84d85f2a8eae74533e12ba9))
- Propose recovery copies when the crash damaged the session record. ([`2c5f283a`](https://github.com/SebRoLENS/curvemole/commit/2c5f283a0ecdc9649813af8d5868a6053028318e))
- Undo keeps later uncertainty analyses and MCMC settings, and a fit undone leaves a saved project unmodified. ([`08d5c7d0`](https://github.com/SebRoLENS/curvemole/commit/08d5c7d0fb78f2f1c478f58214e182743248ae4d))
- Complete the missing security and permission translations and correct Italian, French and Spanish texts. ([`569e3670`](https://github.com/SebRoLENS/curvemole/commit/569e3670c68de257a6c0d8ddbcc2fefc63cb3126))
- Do not record a command that fails, and keep the Redo history. ([`81450216`](https://github.com/SebRoLENS/curvemole/commit/81450216a502fe87b684bdd4ec80388519c686fc))
- Keep file permissions and symbolic links when saving projects, models and spectra. ([`0705054f`](https://github.com/SebRoLENS/curvemole/commit/0705054fd5eb1d19922ceba6d5f1343b4c67ad05))
- Show number messages as whole sentences and support dialogs with a window attribute. ([`82b1e450`](https://github.com/SebRoLENS/curvemole/commit/82b1e450989452fda2a6a7ec3c2471aa62fa7ce8))
- Translate the summary of non-numeric cells shown after an import. ([`baf3e1ea`](https://github.com/SebRoLENS/curvemole/commit/baf3e1eaa8ced991ed3a0ee18ba4e95df516624d))
- Allow plugins without permissions to use temporary folders, and check changes they make through folder descriptors. ([`50f4ad47`](https://github.com/SebRoLENS/curvemole/commit/50f4ad474c2ce953b77dbec242b8a27d2a73e3e7))
- Warn when correlated noise or a biased background affects a ruby pressure, with an optional correction. ([`37061fa1`](https://github.com/SebRoLENS/curvemole/commit/37061fa119561a2ebbcdf98c3032bfc37d84fcde))
- Make renames undoable, keep the search filter, and fix read-only export, series activation and mask tolerance. ([`a8d5088f`](https://github.com/SebRoLENS/curvemole/commit/a8d5088f0bdd990fe0d88de5e98070af28940c98))
- Allow saving projects above the loading size limit and opening them from read-only folders. ([`32ee8995`](https://github.com/SebRoLENS/curvemole/commit/32ee899579d4fb9b42111972b91102f18662170e))
- Take one project snapshot per event for plugin hooks. ([`0eeb7e88`](https://github.com/SebRoLENS/curvemole/commit/0eeb7e88386d65932037b1d51de0c54d3a9cde2f))
- Report projects and data files ignored when opening files from the system. ([`b6bd2cd8`](https://github.com/SebRoLENS/curvemole/commit/b6bd2cd8fd005b95bfa27dac2a88c38d6496c892))
- Run desktop integration tools with the system libraries and log their failures. ([`047175ae`](https://github.com/SebRoLENS/curvemole/commit/047175ae50214fa1f23ae8a3e487350d7fa8a5ed))
- Keep the ruby monitor panel fast in large projects and stop its calculation when it closes. ([`7496ea82`](https://github.com/SebRoLENS/curvemole/commit/7496ea82139b1b255a586f231ef8b5c620fe75d8))
- Do not report equal peaks that swapped places as an ambiguous fit. ([`79c8e018`](https://github.com/SebRoLENS/curvemole/commit/79c8e01811becb850e2de949977575b90f89a620))
- Keep the private SciPy finite-difference calls in one tested module. ([`aa9e33ba`](https://github.com/SebRoLENS/curvemole/commit/aa9e33ba5f980727fd7b739446b2eaabc2145008))
- Attribute fit warnings to the right spectrum and explain two more cases. ([`75ad7af4`](https://github.com/SebRoLENS/curvemole/commit/75ad7af4d9ecc94a6e93c7db67764d01db9bd755))
- Keep MCMC priors uniform in the physical parameters when a relational bound applies. ([`5b3318c6`](https://github.com/SebRoLENS/curvemole/commit/5b3318c64f430312a5cfc0224e1cc15ac0073b83))
- Normalise asymmetric errors correctly in MCMC with Berkson X errors and warn about the approximation. ([`a580b741`](https://github.com/SebRoLENS/curvemole/commit/a580b7413ea3e0633fd9c79f5d1b87ad4b6ea700))
- Refuse one MCMC run for independent spectra whose noise levels are unknown. ([`6b125eb4`](https://github.com/SebRoLENS/curvemole/commit/6b125eb4a3120fa5a39d0f8cc3daf587fc9847ab))
- Keep the MCMC burn-in chosen by the user instead of replacing it when the chain stops early. ([`2cc40ce7`](https://github.com/SebRoLENS/curvemole/commit/2cc40ce745c5227537ac410dd6e37c0bc87f0f5f))
- Keep plugins revoked in one CurveMole session from being trusted again by another. ([`b0a54286`](https://github.com/SebRoLENS/curvemole/commit/b0a54286a1ed23c37889e4ec62fcee4e67537a2b))
- Report a failed save once, without repeating it. ([`f4095416`](https://github.com/SebRoLENS/curvemole/commit/f4095416919b5d980f6c713aaaa2de924555cfb7))
- Keep recovery copies, fit results and project locks safe when opening, closing or losing the lock. ([`a6ad5771`](https://github.com/SebRoLENS/curvemole/commit/a6ad5771252b40b487310918cf7d52cde4bdea58))
- Isolate the plugin unload test from plugins installed by other tests. ([`98486365`](https://github.com/SebRoLENS/curvemole/commit/98486365d63904d0ad6876d585479c7cd5678e22))
- Keep every fitted point in resampling replicas with X uncertainties. ([`084b85ea`](https://github.com/SebRoLENS/curvemole/commit/084b85ea931f73fab7dc6a1f233b10d6042e2cdd))
- Refuse uncertainty analyses whose settings differ from the fit in X or noise treatment. ([`33d245c6`](https://github.com/SebRoLENS/curvemole/commit/33d245c6a72cacd8da392c4e89ee2d18dff42058))
- Draw dense spectra faithfully on logarithmic axes and with variable steps. ([`ab21fb07`](https://github.com/SebRoLENS/curvemole/commit/ab21fb0714ff802037b525f3f47555c3189e7c60))
- Export every input of a ruby pressure to CSV and update the plugin guide (version 1.4.0). ([`f2fc7920`](https://github.com/SebRoLENS/curvemole/commit/f2fc79207c76e5a45975fd9ba7b9694d0680cb02))
- Recover every intact spectrum of a damaged project, also from the desktop application. ([`55442d7b`](https://github.com/SebRoLENS/curvemole/commit/55442d7befc747fe27defdab7b25af05bb2e94af))
- Current-view export: put each error bar on its own point for descending X, and keep dense markers. ([`2863c517`](https://github.com/SebRoLENS/curvemole/commit/2863c5177bba5ca6f19f994ff32faf807cf57d2a))
- Interrupt data and residual lines at masked regions. ([`2bc0f61e`](https://github.com/SebRoLENS/curvemole/commit/2bc0f61ece848a3fb8a929371ac550bf7c33becc))
- Let cosmic-ray removal mask repaired points and keep manual candidates. ([`67668e22`](https://github.com/SebRoLENS/curvemole/commit/67668e226f4ac1fd6b0f7b6681ae4ef68ae9385a))
- Export the right error bars for spectra with descending X. ([`f6584328`](https://github.com/SebRoLENS/curvemole/commit/f6584328f70b784c71af69d01580cb81715c528a))
- Translate the new ruby monitor messages into Italian, French, Spanish and Chinese. ([`a2103f2f`](https://github.com/SebRoLENS/curvemole/commit/a2103f2f145b1a322472bc8fa676e085985fc129))
- Do not run single-key commands while typing in a floating panel, and stop rewriting shortcut settings. ([`ad1611e4`](https://github.com/SebRoLENS/curvemole/commit/ad1611e432f12d1bfe0bd318cea17b63a53959de))
- Open every link from the packaged Linux application without its private libraries. ([`5011fb03`](https://github.com/SebRoLENS/curvemole/commit/5011fb03906017df1ea73942702681f02deb2af5))
- Show X uncertainties and a clean confidence level in the worksheet. ([`f5a78180`](https://github.com/SebRoLENS/curvemole/commit/f5a78180273ddd91a3f4ee87ee1b7197614a971d))
- Destroy finished task objects on the application thread. ([`bc401d30`](https://github.com/SebRoLENS/curvemole/commit/bc401d3049cffd9c6a48cf7f637dc2cdb7058735))
- Show warnings about doubtful automatic backgrounds in the dialog and in workflows. ([`1c6493ad`](https://github.com/SebRoLENS/curvemole/commit/1c6493ada649cc38ca8af67740f82b7e4b9d308b))
- Mark a recorded uncertainty analysis as outdated after a failed refit. ([`00d31d46`](https://github.com/SebRoLENS/curvemole/commit/00d31d46d794a87fa0b4503ec6f3319936f03d62))
- Warn that percentile bootstrap intervals are too narrow with few data points. ([`f3eb0fde`](https://github.com/SebRoLENS/curvemole/commit/f3eb0fde86809124ef9b0899c230be17173268e3))
- Give each spectrum independent random draws and report intervals of linked parameters. ([`046befd4`](https://github.com/SebRoLENS/curvemole/commit/046befd4f9a6790f18809b9b5466da9df870c06c))
- Show warnings and the model comparison after a desktop automation. ([`e075ccbd`](https://github.com/SebRoLENS/curvemole/commit/e075ccbde9cb601ce81251548b968d0d1c65ae32))
- Open files in a separate session when the running CurveMole is busy. ([`5dd129ab`](https://github.com/SebRoLENS/curvemole/commit/5dd129ab49565d80c3110f7e019920380949ca56))
- Do not install plugin files that the checksum does not cover. ([`7ef756e2`](https://github.com/SebRoLENS/curvemole/commit/7ef756e213144b76d84dca12b0a492c07aae58f2))
- Keep fit history records independent of the objects they were made from. ([`861edba5`](https://github.com/SebRoLENS/curvemole/commit/861edba561f823ae342e6f9c1cbfad9faa317696))
- Import files with mixed names in the desktop application in the same order as in workflows. ([`d038cf20`](https://github.com/SebRoLENS/curvemole/commit/d038cf20c705f428f6275ac9ece1b47970e315d2))
- Use each spectrum's own degrees of freedom for profile and covariance intervals of a batch of fits. ([`bebe1d4e`](https://github.com/SebRoLENS/curvemole/commit/bebe1d4edd092b11d4247584b5c6dd863534e2f6))
- Leave masked points out of averages, sums and resampled spectra. ([`52c5413e`](https://github.com/SebRoLENS/curvemole/commit/52c5413e4f32978248bd253165497e7d89bf7b20))
- Read OPUS spectra stored as 32-bit integers with their correct values. ([`17cc35cd`](https://github.com/SebRoLENS/curvemole/commit/17cc35cd31d5de650cf834fd4b36fcc1e92e470b))
- Keep peak handles on their curve and measure heights from the background. ([`2040f166`](https://github.com/SebRoLENS/curvemole/commit/2040f166317aea62014e45bd27776187b5177d5c))
- Use one rule for whether exported errors, covariances and statistics are current. ([`dea151ba`](https://github.com/SebRoLENS/curvemole/commit/dea151ba330653138c694d3be3e510ef0300d46d))
- List every stored preference in one place. ([`137a5a49`](https://github.com/SebRoLENS/curvemole/commit/137a5a4913e2a280bcc74ed43c244c933cfb1c47))
- Offer Estimate background in the Data tree menu and simplify the window's code. ([`e395b1e1`](https://github.com/SebRoLENS/curvemole/commit/e395b1e12918c2e0561a18d46e45c7b016b582ce))
- Describe undoable renames, the lasting search filter and Undo of fits in the manual. ([`1efecff7`](https://github.com/SebRoLENS/curvemole/commit/1efecff71f930ec3a234b07ba6290df497dfbc28))
- Merge duplicated helpers and remove unused code. ([`857e2d71`](https://github.com/SebRoLENS/curvemole/commit/857e2d71f9fc095569bab891fd4b6126d54c9cef))
- Use the number of counters in GSAS STD uncertainties and read CONST banks. ([`47a37e4c`](https://github.com/SebRoLENS/curvemole/commit/47a37e4c2247632f1f1101704628c2c73fe08856))
- Export spectra and functions with long names, dollar signs or a leading underscore. ([`f27a4d34`](https://github.com/SebRoLENS/curvemole/commit/f27a4d3462367a495125c7955eef187efc2640d3))
- Import complete Fityk models and report every constraint that is lost. ([`8a91758d`](https://github.com/SebRoLENS/curvemole/commit/8a91758dad9f54cf30a3d30bc6329afcfbfa50c5))
- Widen automatic block-bootstrap intervals for correlated residuals with the Politis-White block length. ([`5aebb11e`](https://github.com/SebRoLENS/curvemole/commit/5aebb11e81aeab33da26165b88347a468afe524a))
- Apply scale, offset and fill values to NetCDF-4 and NeXus data. ([`cecdb3f8`](https://github.com/SebRoLENS/curvemole/commit/cecdb3f851019a48b1f480bb6d0fae02686613a5))
- Let plugins label each spectrum, save settings and find new spectra without extra undo steps or copies. ([`0cee0260`](https://github.com/SebRoLENS/curvemole/commit/0cee026072f2770a800fbc6783c08c8f839e8b35))
- Read names such as NA and every number exactly in the export reader and replot script. ([`8ae8613d`](https://github.com/SebRoLENS/curvemole/commit/8ae8613d779cf5633980d3d6c2415771ad18a2bb))
- Share the error scaling and normalisation tables of the data and filter modules. ([`7f44f0b8`](https://github.com/SebRoLENS/curvemole/commit/7f44f0b846eb0cce7b5205053f23fb977bcb65ac))
- Find NeXus axes and uncertainties written in older styles and report missing axes. ([`f0d53f4d`](https://github.com/SebRoLENS/curvemole/commit/f0d53f4d5328df2819646a3bb1026237ba3a0e7f))
- Apply XRDML attenuation factors to raw counts and keep incomplete BRML rows in place. ([`168c621a`](https://github.com/SebRoLENS/curvemole/commit/168c621ab396ce0cbbaa5dc249d66865bd2549c2))
- Use only the spectrum's own statistics when a candidate comes from a batch of fits. ([`48accd1a`](https://github.com/SebRoLENS/curvemole/commit/48accd1ac7435a983f2fc18ef3e9f82767233f82))
- Disable the F-test when the data have no Gaussian likelihood. ([`abee6a44`](https://github.com/SebRoLENS/curvemole/commit/abee6a446c9fb7859bdcc34d2e1cf90ea66c263b))
- Leave the reduced chi-square blank in the model comparison when the noise level is unknown. ([`3407c9a2`](https://github.com/SebRoLENS/curvemole/commit/3407c9a2b7d2ced5ec9a42f91a3138eea5662bd9))
- Do not report disagreeing criteria when AICc ranks fewer than two candidates. ([`3f2b84fc`](https://github.com/SebRoLENS/curvemole/commit/3f2b84fc1f2e5a9f66a116bc99e2e16b75e59548))
- Do not compare model candidates fitted with different X uncertainties or X treatments. ([`ae002446`](https://github.com/SebRoLENS/curvemole/commit/ae002446532e75b05a2d2c730c912d745cc196fa))
- Transfer projects whose name contains brackets and remove finished handoff files. ([`13f77906`](https://github.com/SebRoLENS/curvemole/commit/13f7790600f77e598cc556f22fcb4b3d8655f679))
- Remove source folders from the reproducibility report and import details of shared files. ([`0a30a7cc`](https://github.com/SebRoLENS/curvemole/commit/0a30a7ccb3fc0e536cd2c124a1b382bc7fe184e1))
- Take the background into account in points placed by hand. ([`93976ecf`](https://github.com/SebRoLENS/curvemole/commit/93976ecf72da2a845d9909dc26be38862fd3492c))
- Protect the formulas a project uses when a custom function is redefined. ([`0a90aa0c`](https://github.com/SebRoLENS/curvemole/commit/0a90aa0cc6ef80631c6b0721f468955859e98426))
- Share the uncertainty worker pool, MCMC plot sizes and information-criteria formulas. ([`b46cd44c`](https://github.com/SebRoLENS/curvemole/commit/b46cd44ce211463612a48a0b5cba8c144256d80b))
- Open real PerkinElmer .sp files, which were refused, and report uncertain OMNIC, ANDI and SPC details. ([`a7f0f51c`](https://github.com/SebRoLENS/curvemole/commit/a7f0f51c656f46c2a3c2fd0eadcf4d095b5544ff))
- Recalculate a subtracted background when its handles are dragged. ([`cfc08004`](https://github.com/SebRoLENS/curvemole/commit/cfc08004bd548e8a59886ae3c378aa1684628bd5))
- Make a replaced automatic background match its preview, and warn about a second active background. ([`4e0178aa`](https://github.com/SebRoLENS/curvemole/commit/4e0178aa7233ecc45342cf68a20a044a9c4f62bb))
- Report JCAMP-DX axes that contradict their data lines and keep every WITec, FLS, Cary and LabSpec value. ([`b93046a0`](https://github.com/SebRoLENS/curvemole/commit/b93046a03bb06bf8f18b4acc59051ce1a273b5b1))
- Limit the memory used by malformed Excel files and report formulas without a result. ([`ab193657`](https://github.com/SebRoLENS/curvemole/commit/ab1936573996a44535686319f8eb8f8ddc16b3b9))
- Remove superseded drawing code from the plot. ([`4a483442`](https://github.com/SebRoLENS/curvemole/commit/4a48344223423e56a4577b0d902f40f614ecf60f))
- Leave the export error-bar order to the dedicated fix. ([`21aa9062`](https://github.com/SebRoLENS/curvemole/commit/21aa9062bfbb916544bd543d907f406ce01a07fa))
- Show and copy the values linked parameters really have, and refuse edits that break a model. ([`46e82e56`](https://github.com/SebRoLENS/curvemole/commit/46e82e567b6e587901a58a153014451a17b1196c))
- State plugin API 1.4 in the reference documents. ([`4f45a965`](https://github.com/SebRoLENS/curvemole/commit/4f45a9658032c445058be5cd5c0af519d0db130f))
- Show progress and allow cancelling the analysis export, and compute each table once. ([`92be5862`](https://github.com/SebRoLENS/curvemole/commit/92be5862049329ad87726aafc422d107d83ea529))
- Read the laser of SPE 3.0 files only from fields that are certainly a wavelength. ([`65fea6b0`](https://github.com/SebRoLENS/curvemole/commit/65fea6b0f2aabe29b97afdb89948481f2c21c44a))
- Remove superseded files when an export is updated. ([`4f0416c1`](https://github.com/SebRoLENS/curvemole/commit/4f0416c11ac37da1e4d5bde8eca6f1f78803b742))
- Make SPE Manager's automatic exporter stop with its project, retry failed writes and stay light. ([`6891a9c2`](https://github.com/SebRoLENS/curvemole/commit/6891a9c212a535a9bdd7178878ab6e308807a28f))
- Use each Gaussian prior only for its own spectrum and never propose the fit itself as a prior. ([`6f2e922f`](https://github.com/SebRoLENS/curvemole/commit/6f2e922f3dd5b668960858f6d05384fe6b5090c8))
- Do not choose the calculator operand for the user and show the smoothing window that is used. ([`26539c79`](https://github.com/SebRoLENS/curvemole/commit/26539c79286f7acc62569833158cfeea687b4291))
- Share the model grid, axis labels and unit columns between figures and tables. ([`3e732c1c`](https://github.com/SebRoLENS/curvemole/commit/3e732c1c580e4d78964819ca363bea5e96021aec))
- Clear masks on temporarily deleted points too. ([`c877b073`](https://github.com/SebRoLENS/curvemole/commit/c877b073b904e1035ac7b4be04a93740d4043a46))
- Keep automatic import running when its folder disappears. ([`26edae53`](https://github.com/SebRoLENS/curvemole/commit/26edae53ef159ac857e20713bebb239492f95626))
- Report ambiguous rows, axes and separators in imported tables. ([`50c7d8f0`](https://github.com/SebRoLENS/curvemole/commit/50c7d8f00b1715964597eb34cf0b270e7906cb71))
- Mark a global fit as outdated when any of its spectra changed, and keep its row in every series. ([`299fbeeb`](https://github.com/SebRoLENS/curvemole/commit/299fbeeb14f37ab9811c2080c49dabe552d687a2))
- Fit every selected spectrum, also across series, and reopen the Fit dialog with the last plan. ([`f8142f2a`](https://github.com/SebRoLENS/curvemole/commit/f8142f2a506deefa450632d12aa43751dd16a43b))
- Move fit and mask ranges with X in the calculator and unit switches. ([`6edd7cd9`](https://github.com/SebRoLENS/curvemole/commit/6edd7cd9241af4e504ca2a95fd64dc2e94d26c75))
- Check the import previews by what they draw. ([`8d6166b6`](https://github.com/SebRoLENS/curvemole/commit/8d6166b64f2014b473ce7b2762c62ee8295b52d0))
- Keep closed function categories after a search and call MCMC intervals credible. ([`22061d95`](https://github.com/SebRoLENS/curvemole/commit/22061d954cf98f8b16568d766eb197e9633a2be1))
- Keep the estimated shape when spline nodes change, ignore masked points in a quick spline, and find peaks with the chosen function. ([`5a831888`](https://github.com/SebRoLENS/curvemole/commit/5a8318887a760f8fc2038c54f0bd6c856e8b07ee))
- Deliver waiting partial results before a task is closed on a busy computer. ([`a8732e42`](https://github.com/SebRoLENS/curvemole/commit/a8732e42ad9f34c53ee9b2bbc3efcf62ed73f325))
- Join complete translated sentences in the delete and operand messages. ([`ecf90944`](https://github.com/SebRoLENS/curvemole/commit/ecf90944272f5bc0b1b4fc88181316b8bc5578b0))
- Update and complete the interface translations. ([`155c3bbb`](https://github.com/SebRoLENS/curvemole/commit/155c3bbbf82f2c30b414c9b0d50249c322a6a299))
- Refuse to recalculate a ruby pressure after its X axis was converted from nm. ([`1399254e`](https://github.com/SebRoLENS/curvemole/commit/1399254ee1ef2a1d8966bc91144cb7b1eca1b854))
- Take the unit of averages and resampled spectra in SPE Manager from the spectra they were made from. ([`2ec64f89`](https://github.com/SebRoLENS/curvemole/commit/2ec64f89f9f2e756c1a4f8a225e7e568f0221388))
- Read blank-separated decimal commas and short rows as before. ([`9d569323`](https://github.com/SebRoLENS/curvemole/commit/9d5693232a77135ae74935045d906ca1282d2ae8))
- Propose another X only for HDF5 and NetCDF arrays with an axis name. ([`e0375de6`](https://github.com/SebRoLENS/curvemole/commit/e0375de6e385cd6d47e8e510f8b271a3c80cb780))
- Start the import file preview from the proposed X and Y. ([`72280714`](https://github.com/SebRoLENS/curvemole/commit/722807143c5b111089b44e1fe5d9d913998e5192))
- Translate the import warnings and correct five plural forms. ([`204ba828`](https://github.com/SebRoLENS/curvemole/commit/204ba8289f8a6d2793e250966aa779b14cf64f89))
- Keep the formula errors of saved steps bitwise identical. ([`1c9e1f91`](https://github.com/SebRoLENS/curvemole/commit/1c9e1f91daf0a64d160fcbb5573de3d86b694fec))
- Keep a plugin update or activation when another CurveMole session had changed the plugin. ([`bf05b21d`](https://github.com/SebRoLENS/curvemole/commit/bf05b21dd988846f11e9ee58a246d4e0676fce2b))
- Describe correctly how --output gets its suffix. ([`dc6e1036`](https://github.com/SebRoLENS/curvemole/commit/dc6e103650d778ad340a8ae32cc04a5c3116d038))
- Report the number of fitted spectra after a sequential series. ([`a3361183`](https://github.com/SebRoLENS/curvemole/commit/a3361183cfabc0ef1dc036af8b0638e5f6460c0c))
- Require the subprocess permission for every way of signalling or ending a process. ([`4ef63f85`](https://github.com/SebRoLENS/curvemole/commit/4ef63f85c2bb14eeb229bfbc146868dd1b7d7ea7))
- Keep the preparation of large global fits fast and cancellable. ([`3b92b892`](https://github.com/SebRoLENS/curvemole/commit/3b92b892d23794f4e670d3b3281f5aaf296e7c3d))
- Warn when thousands are inferred only from other columns. ([`63ec86bc`](https://github.com/SebRoLENS/curvemole/commit/63ec86bc8f38401c59ce98adbae11b795bb53872))
- Draw the full extent of dense data with many masked gaps. ([`687cac2b`](https://github.com/SebRoLENS/curvemole/commit/687cac2bd76c79dc85880c178e4376ac2f38d313))
- Lock the real project file when it is opened or saved through a symbolic link. ([`fc4c0567`](https://github.com/SebRoLENS/curvemole/commit/fc4c0567c9160c1979989c55cb810528ce986828))
- Keep superseded export files that another project may own and list deleted ones. ([`c72aa401`](https://github.com/SebRoLENS/curvemole/commit/c72aa401a29d27683a4f177dcf7259d06e33e18b))
- Let imports, opened files and handoffs wait while a project is read or exported. ([`f70d08bd`](https://github.com/SebRoLENS/curvemole/commit/f70d08bdddeb4da207d0073b443ed6dc194c74ed))
- Keep the fit and exports when a comparison candidate has an impossible start value. ([`9f7a439c`](https://github.com/SebRoLENS/curvemole/commit/9f7a439c3aa9bd5c224865a06aacad576d80a813))
- Complete the workflow signatures in the Python reference and correct an invalid example. ([`1f5bcd27`](https://github.com/SebRoLENS/curvemole/commit/1f5bcd2786b1e20209a4bc074a3ef0e54b1b19b0))
- Open projects saved by 1.7.1 with identical data, and test it. ([`354c7a87`](https://github.com/SebRoLENS/curvemole/commit/354c7a8731f0cf9bb072fc2be61209de5b42bc1f))
- Undo a plugin X conversion completely after earlier calculator steps were redone. ([`51dcb693`](https://github.com/SebRoLENS/curvemole/commit/51dcb69358627bd7de95e8487fc0d3335af578f6))
- Keep every edit when spectra are removed, imported or duplicated around a plugin command and Undo is used. ([`1f991614`](https://github.com/SebRoLENS/curvemole/commit/1f9916143c32261993f1186b28e55231a4c9f2cd))
- Undo the edit of a subtracted background after a plugin command, and return the spectrum to its fitted state. ([`d1a67e6a`](https://github.com/SebRoLENS/curvemole/commit/d1a67e6afe99be2988ab4e34e8c6164a9134f6e1))
- Keep Fit available when an update download ends during an export. ([`f9f2531a`](https://github.com/SebRoLENS/curvemole/commit/f9f2531a2735e12573b40b5b576dd9706b3f50d3))
- Updated translations. ([`066b3fd5`](https://github.com/SebRoLENS/curvemole/commit/066b3fd5961d961d07d981ca51f1dd25858c82fe))

### Fixed

- Fix imported decimal commas read as thousands and lost rows with a Unicode minus. ([`d96efb77`](https://github.com/SebRoLENS/curvemole/commit/d96efb77bd6b90ec69d9ecb2b3c0b28d279eb0e9))
- Fix fit-series --mode sequential: fit the first spectrum and stop duplicating functions. ([`5c266e48`](https://github.com/SebRoLENS/curvemole/commit/5c266e4807f6a9c86d4f9812bde9d2c18350f270))
- Fix curvemole fit replacing an existing project when --output has no .fitproj suffix. ([`910914b1`](https://github.com/SebRoLENS/curvemole/commit/910914b16aee76b23d1ba594986136fbc24f45a3))
- Fix wrong or missing spectra when one mapping is applied to different files. ([`9273b9f4`](https://github.com/SebRoLENS/curvemole/commit/9273b9f465ec5b9b46519d51c28af6e4a9578e02))
- Fix model confidence bands for narrow lines at large X and for batch fits. ([`78adc72e`](https://github.com/SebRoLENS/curvemole/commit/78adc72eb0953869b050c909ebcadc4342b7592f))
- Stop curvemole fit from adding peaks that were not found, and mark its background as background. ([`da3e5f57`](https://github.com/SebRoLENS/curvemole/commit/da3e5f57934ce25364ef97433907217c30dfdae0))
- Fix ruby monitor changing the temperature and scale of new acquisitions while reviewing old spectra. ([`debd9d5e`](https://github.com/SebRoLENS/curvemole/commit/debd9d5e749e407c094146eaefb4184f486fe61c))
- Fix workflow checks that refused valid curve names and caller-provided functions. ([`664385ef`](https://github.com/SebRoLENS/curvemole/commit/664385ef4edfb082ffc3ff6e9b6736591b4c0b7c))
- Fix fits that stay at tiny starting values and Dogbox failures at active limits. ([`dd38c585`](https://github.com/SebRoLENS/curvemole/commit/dd38c58581d6eb0c26aa81a845a3c74fa8cd8851))
- Fix sequential fits that always stopped when limits were not propagated. ([`0ab0d193`](https://github.com/SebRoLENS/curvemole/commit/0ab0d193e417f0f311cf06232779635fa8f81c97))
- Fix decimal commas and exponents typed in calculator, fit, uncertainty and other fields. ([`3a490c7d`](https://github.com/SebRoLENS/curvemole/commit/3a490c7d2c2d3c255e54b49e1e8bd225fa4dc2b0))
- Correct MCMC intervals with X uncertainties: measured X values no longer bias slopes towards zero. ([`7b95a8d6`](https://github.com/SebRoLENS/curvemole/commit/7b95a8d6d174a8153ee337755f9e58e673f404a6))
- Fix cosmic rays missed on top of bands and counting noise repaired as spikes. ([`f9a46c0d`](https://github.com/SebRoLENS/curvemole/commit/f9a46c0db8dc47f16913a4c04a2991fba52e7d6c))
- Stop formulas with a surplus argument from overwriting data. ([`a3a36353`](https://github.com/SebRoLENS/curvemole/commit/a3a363534212552fce9fff6f75264c52f52750e3))
- Fix Excel exports longer than a sheet and names read as formulas, and write them several times faster. ([`bb899beb`](https://github.com/SebRoLENS/curvemole/commit/bb899bebc7f0512a1c72c622c4797a1378026c8f))
- Correct automatic backgrounds on detector offsets, spectrum ends, repeated X and amorphous humps. ([`baa432ae`](https://github.com/SebRoLENS/curvemole/commit/baa432ae889a5dbf42990002a59c6dcd6e9d82d5))
- Stop worker processes when CurveMole is killed or crashes. ([`f90a5a29`](https://github.com/SebRoLENS/curvemole/commit/f90a5a29bc0d7d7a5066598b36e52ef4a903d273))
- Fix profile intervals of single-parameter fits with X uncertainties and scan far enough for high confidence levels. ([`1cfb16cd`](https://github.com/SebRoLENS/curvemole/commit/1cfb16cd342b6bc101c187001372cf74ef605355))
- Correct formula errors of values much smaller than their uncertainty. ([`bc56d2a7`](https://github.com/SebRoLENS/curvemole/commit/bc56d2a74d0c4c13cd162d53dc1e5d3f06bc400d))
- Fix edits applied to another spectrum's function when copied fits share functions. ([`6665a312`](https://github.com/SebRoLENS/curvemole/commit/6665a312caccbc9c15974725009ba854538369bf))
- Correct the function list, versions and exit codes in the reference documents. ([`09852dc9`](https://github.com/SebRoLENS/curvemole/commit/09852dc9a7aba7459825d8ae02a6d731a7efb8d0))
- Correct the documentation of spline tails, peak intensity and the Doniach-Sunjic line. ([`ad1eef3f`](https://github.com/SebRoLENS/curvemole/commit/ad1eef3f4abdd5f68986eb18e37fabbe3ec9443a))
- Fix Redo of a resample, which lost the resampled spectra. ([`cdcf7b21`](https://github.com/SebRoLENS/curvemole/commit/cdcf7b219a77c16ffccd00b25a518d7cc0738b2a))
- Correct the self-description of exports and make every documented table importable. ([`76c8301d`](https://github.com/SebRoLENS/curvemole/commit/76c8301dfa719fa9e1889b8083fd95ce947d6f8a))
- Fix wrong units in SPE Manager after restoring, averaging, deleting points or calibrating X. ([`18f35c99`](https://github.com/SebRoLENS/curvemole/commit/18f35c99708889a15511f91d022b0ab5b873eb87))
- Fix the SPE Manager laser box changing spectra when it is only visited or given a decimal comma. ([`929b70f3`](https://github.com/SebRoLENS/curvemole/commit/929b70f388a72a7fe404b975bbe7acbd80e76daf))
- Restore open and coinciding fit limits when an X calibration is removed. ([`28a7df05`](https://github.com/SebRoLENS/curvemole/commit/28a7df058104982f7811da2ad5e5bc91ec5c2903))
- Stop false correlated-noise warnings on clean ruby spectra with strong peaks. ([`b1d52dd1`](https://github.com/SebRoLENS/curvemole/commit/b1d52dd149173586f09ab1d4c29f8f36a2c0fb2a))

### Documentation

- Website: expect localized pages in sitemap test. ([`5fb2931d`](https://github.com/SebRoLENS/curvemole/commit/5fb2931d4d37991d5fac512b997ead28b3db0c48))
- Website: let the sitemap test run on an already assembled snapshot. ([`6d4eec27`](https://github.com/SebRoLENS/curvemole/commit/6d4eec2738d24835bc2b327bcb29e1cd46268fe1))
- Fix lost spectra when an import is redone after undoing a plugin command. ([`51044b43`](https://github.com/SebRoLENS/curvemole/commit/51044b434ea73c436667d4aaf9a2b777142a69aa))
- Fix undoing an X calibration switching the project back to its earlier file. ([`60a2f72d`](https://github.com/SebRoLENS/curvemole/commit/60a2f72d9809b947dbdbb3c4dde739f036d39e0a))
- Document the content argument of run_workflow. ([`c8db4ecd`](https://github.com/SebRoLENS/curvemole/commit/c8db4ecde0c59fe82713fd661b514fdb9bd5a5b0))
- Document SPE Manager 1.5: air wavelengths, unscaled intensities, exported columns and unit tracking. ([`45e23eca`](https://github.com/SebRoLENS/curvemole/commit/45e23ecaf4a06b875b7b7d38f2f2f99079b7a1ae))
- Document that weak cosmic rays may now need a lower threshold. ([`11db75c8`](https://github.com/SebRoLENS/curvemole/commit/11db75c882088e10a8eca30e509c85afd069b23d))
- List the results to check and the behaviour changes of 1.7.2. ([`887bc317`](https://github.com/SebRoLENS/curvemole/commit/887bc317286b84aa37c69243b82174f341c3c43b))
- Explain that old export folders keep superseded files. ([`fca758a2`](https://github.com/SebRoLENS/curvemole/commit/fca758a27d36f0c914427dad31d2ef220cda5e57))

## [1.7.1] - 2026-12-21

### Added

- Add direct tests for editing subtracted backgrounds. ([`526c2cdc`](https://github.com/SebRoLENS/curvemole/commit/526c2cdcc0aa675b9a78fc260f068fceb832a388))
- Add the parameter-change limit tooltip to the translation catalogs. ([`a36f4d0f`](https://github.com/SebRoLENS/curvemole/commit/a36f4d0fbe9a7efd88c56334c5e7fef765a60227))

### Changed

- Keep moved data points correct when a background subtraction is reverted. ([`224d9bd6`](https://github.com/SebRoLENS/curvemole/commit/224d9bd69ce7e3d4dd84884ed0718c18e16a8eb5))
- Say when a sequential fit keeps the functions already on its targets. ([`af44eb93`](https://github.com/SebRoLENS/curvemole/commit/af44eb9376679e3f11cb7c6874e01b71472f8f8b))
- Check parameter link scope before Quick Fit as the Fit dialog does. ([`d1149201`](https://github.com/SebRoLENS/curvemole/commit/d1149201e1777e271d4be5e423cc340b02072fba))
- Run plugins from their fingerprinted source, never from cached bytecode. ([`02cfd09c`](https://github.com/SebRoLENS/curvemole/commit/02cfd09c73999613daec6cce6480dfa9f6446121))
- Extrapolate cubic splines linearly beyond the end nodes. ([`a9c2bdca`](https://github.com/SebRoLENS/curvemole/commit/a9c2bdcaeebbbb3eb869b9b474df9bfaa6de94f9))
- Split HDF5 export tables by spectrum once instead of once per spectrum. ([`a7e84670`](https://github.com/SebRoLENS/curvemole/commit/a7e84670079bad7fed577d1ad46989dd63ec4a41))
- Trust workflow plugins by source fingerprint, not only by identifier. ([`79de1178`](https://github.com/SebRoLENS/curvemole/commit/79de1178da95cb30b78457c9520ba37c5d2dad94))
- Place peaks, masks and handles in data units on logarithmic axes. ([`4d748cb4`](https://github.com/SebRoLENS/curvemole/commit/4d748cb45fa9df0de5ec94937c90f7f210b0a21e))
- Evaluate a negative base to a fractional power as NaN in formulas. ([`ee6fbbc8`](https://github.com/SebRoLENS/curvemole/commit/ee6fbbc82e24842405b0f9984d4e7babbef3f538))
- Let X/Y and column formulas run on data with missing values. ([`79ca02b7`](https://github.com/SebRoLENS/curvemole/commit/79ca02b71bcc069500dc357d4e1a4c8dbd378535))
- Keep the data point editor from selecting masked samples. ([`d3536138`](https://github.com/SebRoLENS/curvemole/commit/d35361387f5e0f9c61eaebabd54f793ee5f92a18))
- Refuse malformed files that would exhaust memory or loop forever on import. ([`a63468bb`](https://github.com/SebRoLENS/curvemole/commit/a63468bbd3020483bc86c2d3761e9c78c5d95bf6))
- Keep fitting when the model is undefined at a trial point. ([`50a2fa93`](https://github.com/SebRoLENS/curvemole/commit/50a2fa938493ccddebb3e68f5a96a713249102d7))
- Speed up the asymmetric Gaussian and Lorentzian peaks about 50 to 100 times. ([`0c8adaa5`](https://github.com/SebRoLENS/curvemole/commit/0c8adaa5b1f840ddcaf005831a8fedc9ffea7151))
- Flush saved projects and autosaves to disk before publishing them. ([`d787d6e5`](https://github.com/SebRoLENS/curvemole/commit/d787d6e5007673948ac2dfc3056de84169fc6284))
- Compute Tougaard backgrounds in milliseconds and harden airPLS and arPLS. ([`456e68dc`](https://github.com/SebRoLENS/curvemole/commit/456e68dc646cf7f9060974c37b0aea47a467ae4a))
- Report each spectrum's own evaluations, convergence and statistics in batch fits. ([`69fdef0c`](https://github.com/SebRoLENS/curvemole/commit/69fdef0c76cbc7e40cd0b04eeb1760642a77311d))
- Fit small-amplitude data whose weights or sigma are not scaled. ([`e0ad8738`](https://github.com/SebRoLENS/curvemole/commit/e0ad87380c1ff04309f0ec34c20c00acce997878))
- Treat a zombie process as gone when checking lock owners. ([`ec053858`](https://github.com/SebRoLENS/curvemole/commit/ec053858afc9d90252703b1703ec8b887a8cdb59))
- Keep measured values with invalid Y errors in curve operations, combining and resampling. ([`f2ca7e9f`](https://github.com/SebRoLENS/curvemole/commit/f2ca7e9fca5e261ddc4e6b646c5b0402306906a2))
- Refuse multiplying X by zero in the calculator and workflows. ([`d5db5408`](https://github.com/SebRoLENS/curvemole/commit/d5db5408cd004a8c75ed4c2627bf74b8e9ef4bf9))
- Review plugin permissions the catalog does not list before installing. ([`11886cd3`](https://github.com/SebRoLENS/curvemole/commit/11886cd310e8f1caf47a61a7facb1b74da0556c1))
- Evaluate Pearson VII, EMG, TCH, BWF and Fano peaks with very small widths. ([`7e2ba7c7`](https://github.com/SebRoLENS/curvemole/commit/7e2ba7c7ee4542ef7b7ebb3f50ebe7c137ca1e15))
- Refuse function names used as parameters in new Function Builder formulas. ([`9c46fb4c`](https://github.com/SebRoLENS/curvemole/commit/9c46fb4c10ef276fe43df64a3d69ac412bc8f047))
- Keep source folders out of the project copy in export bundles. ([`241d79be`](https://github.com/SebRoLENS/curvemole/commit/241d79be782d4b24feb3fde24e3aac684ee65a9b))
- Import awkward text exports correctly: trailing delimiters, UTF-16, D exponents. ([`64e3b365`](https://github.com/SebRoLENS/curvemole/commit/64e3b36591324f135247d9d09036baa9d27030fd))
- Refuse HDF5 datasets stored in other files. ([`83333a41`](https://github.com/SebRoLENS/curvemole/commit/83333a41c9e9016c13585b2b05b5772b5dfcf7e9))
- Write the full report's reproducibility record as structured JSON. ([`58bd5076`](https://github.com/SebRoLENS/curvemole/commit/58bd5076171015356ad742fc741bb647258d26a5))
- Check a Function Builder definition can be registered before saving it to the library. ([`084cc11f`](https://github.com/SebRoLENS/curvemole/commit/084cc11f5b85f4c9a5ad011765589d087f3f7f88))
- Use twice gamma as the fallback width of peaks with only a half width. ([`1b5b178f`](https://github.com/SebRoLENS/curvemole/commit/1b5b178f0969bd41f56d083c4b7c3f5ed1b82328))
- Recognise cancelled tasks in every language and keep the project unmodified. ([`db2ea154`](https://github.com/SebRoLENS/curvemole/commit/db2ea15417b598f9d8f15990aee56bab4b185e9c))
- Round human-readable values to two significant figures of the error. ([`e764d77d`](https://github.com/SebRoLENS/curvemole/commit/e764d77de9039116aa3e7f67affb0cd66fdc2c22))
- Estimate initial parameters correctly for small-amplitude data. ([`4e9afbda`](https://github.com/SebRoLENS/curvemole/commit/4e9afbdac73efad9d5b048fa6cf9d06be06dcb04))
- Check whether a global fit is current once per fit in the Fit statistics view. ([`54812279`](https://github.com/SebRoLENS/curvemole/commit/54812279735d61b53d366b3a26fb65491c936cfc))
- Show each spectrum's own evaluations and convergence in batch fit statistics. ([`0deb9549`](https://github.com/SebRoLENS/curvemole/commit/0deb954985ec8321f49086ffa12273a7413caade))
- Refuse XML entity declarations anywhere in imported XML files. ([`3b231e38`](https://github.com/SebRoLENS/curvemole/commit/3b231e386c3ebf42712f603403bb93a3ad576c30))
- Write JSON cells of exported tables without bare Infinity tokens. ([`9e2f1c63`](https://github.com/SebRoLENS/curvemole/commit/9e2f1c6379ec2eb21018ac1345be79e38e4e1fc3))
- Accept NumPy integers in global search settings. ([`13b4a88d`](https://github.com/SebRoLENS/curvemole/commit/13b4a88d2aab1e73efe1c5760d33a4c631092fb8))
- Propagate cubic-interpolation errors in linear time. ([`2c3b0ba1`](https://github.com/SebRoLENS/curvemole/commit/2c3b0ba1dc5a79be41086a3879924eac74c24139))
- Write infinite bounds as inf in Excel workbooks instead of empty cells. ([`87b8faca`](https://github.com/SebRoLENS/curvemole/commit/87b8faca85ca54d6662bfd682b2c71eb71a83eb6))
- Continue a paused sequential fit only from a spectrum of that sequence. ([`ed8bddc9`](https://github.com/SebRoLENS/curvemole/commit/ed8bddc9c2d7c8bc8c5a762e44dddd18d2b87780))
- Limit the sequential parameter-change threshold to the reachable 200 %. ([`e3959c83`](https://github.com/SebRoLENS/curvemole/commit/e3959c83b29fa6d761747d33ba79e0d3b731fdc0))
- Mark automatic backgrounds stale when masks or fit ranges change. ([`d811819d`](https://github.com/SebRoLENS/curvemole/commit/d811819d70cfe8a02dc810297cd178d08392f50f))
- Keep peaks placed during a fit and redraw streamed fit results once. ([`013c5763`](https://github.com/SebRoLENS/curvemole/commit/013c576382b733d7a8248d5a254e2d12483f7098))
- Report over-nested formulas as an expression error instead of MemoryError. ([`5177d479`](https://github.com/SebRoLENS/curvemole/commit/5177d479316f82e90e9bae9b6bb62ad7ca8a8595))
- Remove outdated covariance matrices when exports are written again. ([`d3211b54`](https://github.com/SebRoLENS/curvemole/commit/d3211b54bbb714ea57a228d1ffb0f32f84e31e80))
- Quote special characters in Linux launchers and pin build downloads. ([`2076e646`](https://github.com/SebRoLENS/curvemole/commit/2076e646d4fe5b7c9178815d776c3933723de3ff))
- Keep the mask flag out of the numeric quantities of the tidy table. ([`31fdedf7`](https://github.com/SebRoLENS/curvemole/commit/31fdedf7abbc05e113b52c83b0e1f45c81ef36c5))
- Resume a paused sequential fit from the approved spectrum. ([`60bd1232`](https://github.com/SebRoLENS/curvemole/commit/60bd123214b4f6484a47eca902bada058c7ad9ea))
- Update translation catalogs for the audit fixes. ([`faa5b68f`](https://github.com/SebRoLENS/curvemole/commit/faa5b68f5b038e2d6459c954f186d2ddcf00fbba))
- Label multi-spectrum figure axes with every distinct label and unit. ([`413effa8`](https://github.com/SebRoLENS/curvemole/commit/413effa8ab579d4a6e45b6792c897463ebbf6737))
- Import many spectra of different lengths in linear time. ([`eb62a64b`](https://github.com/SebRoLENS/curvemole/commit/eb62a64bf60e6602938693b4fc676d9939571bbb))
- Draw error bars that extend on one side only. ([`a1cceecd`](https://github.com/SebRoLENS/curvemole/commit/a1cceecde804e57042bde2139de49128e916f21e))
- Leave spectra unchanged when a read-only project refuses a rename, colour or visibility change. ([`a17e49d7`](https://github.com/SebRoLENS/curvemole/commit/a17e49d7bb8c1a828867dd090eda33d1a49347df))
- Draw error bars with one zero side and ignore damaged panel layout settings. ([`bc97eafd`](https://github.com/SebRoLENS/curvemole/commit/bc97eafd964fc391bf1936ca37cdb2a786b95617))
- Keep the peak handle on its background on logarithmic axes. ([`88c0d3d1`](https://github.com/SebRoLENS/curvemole/commit/88c0d3d1740d8e88998f11fd2198586d40848250))
- Keep spectrum weights out of the weighted residual unit. ([`95ee4350`](https://github.com/SebRoLENS/curvemole/commit/95ee4350337cce537638f637310e7018068ac45b))
- Check parameter links across spectra before a Quick Fit. ([`dbd9719d`](https://github.com/SebRoLENS/curvemole/commit/dbd9719dd937e6c341ebc382126ea3a6267eb031))
- Keep measured values with a zero or missing error when combining or resampling. ([`76b5f88c`](https://github.com/SebRoLENS/curvemole/commit/76b5f88ca1362bfce21ec0c84c9a396e2bc1376b))
- Make the background-navigation state restore skip removed components. ([`9b1bd9e7`](https://github.com/SebRoLENS/curvemole/commit/9b1bd9e77f6a54daa0bd250fb65e7a8d6a5a494b))
- Leave hidden spectra out of fit plans, as documented. ([`e8123fd8`](https://github.com/SebRoLENS/curvemole/commit/e8123fd8079b5168ce7e26c4ac6fdfdb77d5d9b5))
- Recover cleanly when a fit cannot start or its result cannot be recorded. ([`982fb868`](https://github.com/SebRoLENS/curvemole/commit/982fb8687941a530d24c480cb79302f3020400bb))
- Show file names with HTML characters literally in the import dialog. ([`d891a632`](https://github.com/SebRoLENS/curvemole/commit/d891a6328bfbe14637193f6362aa251f1be6d824))
- Keep fitted spline nodes when dragging one node. ([`5df895d4`](https://github.com/SebRoLENS/curvemole/commit/5df895d48c00ec032ee5f2119a40e523f932ddbf))
- Refuse XML entity declarations anywhere in XRDML, BRML, RASX, SPECS and ProcSpec files. ([`3e2a9082`](https://github.com/SebRoLENS/curvemole/commit/3e2a9082eb7fb10cf3fabe5b9a8b1af26cc39867))
- Label XRDML Omega-2Theta scans with the 2θ axis they are read on. ([`70863f13`](https://github.com/SebRoLENS/curvemole/commit/70863f132165513f09dd54e2da8ca8ecba26b38c))
- Use 2*gamma as the fallback width of half-width peaks when editing points. ([`5876b15c`](https://github.com/SebRoLENS/curvemole/commit/5876b15cce82e093a78163483b8dd9a757732402))
- Respect explicit Excel header and skip-row settings when no sheet is named. ([`369307bc`](https://github.com/SebRoLENS/curvemole/commit/369307bcfe8961635c29d14af6ee9d81f8705539))
- Apply an alternative minimum only to parameters that are still free. ([`3aef9d67`](https://github.com/SebRoLENS/curvemole/commit/3aef9d67faf31ea6b14a375bdc3d5c85f83d5968))
- Report unknown text encodings in workflow import settings as validation errors. ([`aab69aca`](https://github.com/SebRoLENS/curvemole/commit/aab69aca7570813383da6d7b7de71c095c04bf28))
- Parse each BRML data cell once. ([`b775cb22`](https://github.com/SebRoLENS/curvemole/commit/b775cb223a6b65b6929686250b8842dc5c62d4ca))
- Label a tick that rounds to zero as 0, not -0.0. ([`b668ef17`](https://github.com/SebRoLENS/curvemole/commit/b668ef179580cd80997fc6c8b8036189eb2cca02))
- Update translation catalogs for the new import and background messages. ([`d8ecc934`](https://github.com/SebRoLENS/curvemole/commit/d8ecc93465682a111977e85b268f91db4b803e07))
- Hide standard errors that no longer describe the current fit. ([`ba7f8a31`](https://github.com/SebRoLENS/curvemole/commit/ba7f8a312d9d7139a79ef4813b4ab0151b6cf046))
- Update the polynomial point-limit test for the clearer message. ([`c4782014`](https://github.com/SebRoLENS/curvemole/commit/c478201472dbcad498c1ead8879602a0bff5d8f7))
- Tidy imports and test style. ([`5871e348`](https://github.com/SebRoLENS/curvemole/commit/5871e348f864390244cc499cfbc17d544f2ce50a))
- Keep the model table usable when parameter links cannot be resolved. ([`a7da5b07`](https://github.com/SebRoLENS/curvemole/commit/a7da5b07bc6340a204746a96f8f0b4467401f719))
- Align the local-derivative test with missing-row handling. ([`fe22f08e`](https://github.com/SebRoLENS/curvemole/commit/fe22f08ed12458bb30da25bac2be85f9220f93ff))
- Update translation catalogs for the 1.7.1 audit fixes. ([`b6a47e38`](https://github.com/SebRoLENS/curvemole/commit/b6a47e381a82cf100f32e0e61baa02d3b169f003))
- Keep export ownership entries from deleting files outside the covariance folder. ([`2d92e23a`](https://github.com/SebRoLENS/curvemole/commit/2d92e23a6314e1505d002e7907c945cd168f6839))
- Keep robust fits at the edge of the model domain from failing in the covariance step. ([`7b76d235`](https://github.com/SebRoLENS/curvemole/commit/7b76d2355cd11887d6f5188491c6b0217449358d))
- Report the converged spectrum of a batch whose only other spectrum failed as converged. ([`46b665ff`](https://github.com/SebRoLENS/curvemole/commit/46b665ffec8f298f8d7ebbb2efb828fd168be147))
- Open and save projects whose curve identifiers contain a dot, as 1.7.0 did. ([`9451aa22`](https://github.com/SebRoLENS/curvemole/commit/9451aa22685992a1ac95cf7f9837e8ef2b8aed1e))
- Flag a larger model that fits worse in the F-test also for small-amplitude data. ([`f9b4edab`](https://github.com/SebRoLENS/curvemole/commit/f9b4edabf5d8567c4d35920181c0d7f8672340e8))
- Keep an operand point without a usable error from hiding errors far away in cubic interpolation. ([`da7e25a1`](https://github.com/SebRoLENS/curvemole/commit/da7e25a1f371ee6e02c1abe99d42a9f5f85cb9ef))
- Refuse plugin modules that are not part of the reviewed fingerprint. ([`fb8063c0`](https://github.com/SebRoLENS/curvemole/commit/fb8063c0366eb4650c406454352b0edf35f15245))
- Keep the project modified when a cancelled fit had display edits. ([`b010dcf1`](https://github.com/SebRoLENS/curvemole/commit/b010dcf1e1b77e4771d40cf2761fcbd41958794e))
- Make the display preview fast again for spectra with many edited points. ([`3d685b6d`](https://github.com/SebRoLENS/curvemole/commit/3d685b6db9149e7e570dff7813f2b976f132b3e0))
- Keep newer CurveMole executables when a Windows update finishes. ([`dd945d87`](https://github.com/SebRoLENS/curvemole/commit/dd945d87eed26127a85c67b4eba2b327e0fc458b))
- Keep a 200 % parameter-change limit from pausing sequential fits. ([`c093900e`](https://github.com/SebRoLENS/curvemole/commit/c093900e5f4f08ae9c5ed18e815f10ece28d94e4))
- Show the automatic background window on a log x axis from zero. ([`657c9a18`](https://github.com/SebRoLENS/curvemole/commit/657c9a18f147963d5044f886ae43dd910015d144))
- Read numeric ';' comment lines before a table as comments, and keep a named first column as X. ([`e4ae98fb`](https://github.com/SebRoLENS/curvemole/commit/e4ae98fb9113026ebbc386283ce15984935f7aee))
- Share the error-bar width rule with the view range and fix a resume comment. ([`db7b707c`](https://github.com/SebRoLENS/curvemole/commit/db7b707c47c0e61b81d51a23827d7ea8d7e7d976))
- Ignore instrument-text footers and further data blocks instead of importing them as points. ([`3c6e5896`](https://github.com/SebRoLENS/curvemole/commit/3c6e589608feb2fb7eebf4336b7a709c5ba42f7d))
- Keep three-parameter Tougaard backgrounds saved with D = 0 working. ([`59cbeda7`](https://github.com/SebRoLENS/curvemole/commit/59cbeda72b74b5c419db2eb283d0a6f61488e449))
- Report an empty spectrum in a padded multi-spectrum file instead of crashing. ([`b040eed5`](https://github.com/SebRoLENS/curvemole/commit/b040eed5e3934f876bd236ad66a45760e3d72110))
- Update translation catalogs for the dotted curve identifier fix. ([`5417bf42`](https://github.com/SebRoLENS/curvemole/commit/5417bf4226213eab437735f542e6f254aefc9400))
- Read HDF5 data kept in other files when they sit in the opened file's folder. ([`42c4828c`](https://github.com/SebRoLENS/curvemole/commit/42c4828c0ccf42b2efc2aa67b8f8897043333763))
- Update translation catalogs for the plugin import messages. ([`ff1e43ac`](https://github.com/SebRoLENS/curvemole/commit/ff1e43ac6760f5e32d5ee0a11c6af7be9646ef0c))
- Update translation catalogs for the import and background review fixes. ([`130e67d5`](https://github.com/SebRoLENS/curvemole/commit/130e67d594ecc54540a5424f459e57189cc5c9d2))
- Update translation catalogs after the review fixes. ([`9758bfbb`](https://github.com/SebRoLENS/curvemole/commit/9758bfbb1a13a2d81208b1051bfa39f0b02b9d2e))
- Keep the import dialog HTML test portable to Windows file names. ([`3db6129a`](https://github.com/SebRoLENS/curvemole/commit/3db6129acf96667df68da477c9c41cbbae8ae01b))
- Allow rounding at the ends of a log-axis mask drag in the gesture test. ([`963d1be3`](https://github.com/SebRoLENS/curvemole/commit/963d1be31a9c25322b5e72c1d2e507e79ec40090))
- Allow one grid step at the drawn ends of a log-axis mask in the gesture test. ([`b18432cc`](https://github.com/SebRoLENS/curvemole/commit/b18432cc578e56621290d669fee82999bb644a58))

### Fixed

- Reject negative F and check fixed and linked parameters in the nested F-test. ([`598f0dc9`](https://github.com/SebRoLENS/curvemole/commit/598f0dc9185aab0dd6d81c2ff187b5a92a051af6))
- Fix silent truncation of instrument text tables at blank, "--" or text rows. ([`93e221a7`](https://github.com/SebRoLENS/curvemole/commit/93e221a733bb5b103671126e3c04421a4afe8b04))
- Stop exporting outdated standard errors and speed up exports of many spectra. ([`1d7ace6b`](https://github.com/SebRoLENS/curvemole/commit/1d7ace6b21f6cc64e1dd6f077bd255407e541498))
- Stop derived quantities of user functions from breaking the display. ([`f2aa30df`](https://github.com/SebRoLENS/curvemole/commit/f2aa30dfcc5e034edab62c63af612d31a19f8bee))
- Restore infinite numbers in saved results when reopening a project. ([`23a8716c`](https://github.com/SebRoLENS/curvemole/commit/23a8716c6597edceebfc039a5e38aab087cb6278))
- Harden automatic updates against hostile release data. ([`0b14b77f`](https://github.com/SebRoLENS/curvemole/commit/0b14b77fd4ba52053c63578def2d96bfc2e0be82))
- Harden the fitting engine against rare failure modes. ([`b0132e5e`](https://github.com/SebRoLENS/curvemole/commit/b0132e5eafd5faae28aa66a3b8f345ba571f8279))
- Stop showing stale fit errors as current after manual edits. ([`98a67b82`](https://github.com/SebRoLENS/curvemole/commit/98a67b822a4ab5a2e513614176c3f9444f73c3eb))
- Fix laser power read as wavelength, missed strong spikes and Fityk import crashes. ([`253bbbc8`](https://github.com/SebRoLENS/curvemole/commit/253bbbc86399722eaf7bee9f047b20fecd8f2f58))
- Fix uncertainty analyses with understated X errors and other edge cases. ([`3e2dec3f`](https://github.com/SebRoLENS/curvemole/commit/3e2dec3f4c245f32e488c95484ee9b821961271f))

### Documentation

- Document that smoothing and normalisation use masked points too. ([`ddae8089`](https://github.com/SebRoLENS/curvemole/commit/ddae80897917af1179d9f7b4ea48eaaddbba2249))
- Document how repeated X values and non-uniform grids affect interpolation and smoothing. ([`b505908b`](https://github.com/SebRoLENS/curvemole/commit/b505908bba574ff0156b61f616c50c76165fb139))
- Explain candidates whose AICc is undefined in model comparison. ([`513909f4`](https://github.com/SebRoLENS/curvemole/commit/513909f41964b0010ede4809b1069de3790f0ff2))
- Explain the 51-point limit when a polynomial is placed through points. ([`da2293df`](https://github.com/SebRoLENS/curvemole/commit/da2293df7104d067a014a894eae1ae4604e13a54))
- Explain why MCMC with X uncertainties can differ from the fit. ([`de0dfaf1`](https://github.com/SebRoLENS/curvemole/commit/de0dfaf11ca65b8938281cf7ab8425f512d87402))
- Document how project files store infinite result values. ([`a78f71e7`](https://github.com/SebRoLENS/curvemole/commit/a78f71e797ee954804491ea331247a35b5e04fc2))
- Document how instrument text tables and HDF5 data in other files are imported. ([`44db7a19`](https://github.com/SebRoLENS/curvemole/commit/44db7a19aca545194c4e241e861d9a7699a8059a))

## [1.7.0] - 2026-12-20

### Changed

- Target CurveMole 1.7.0 for the plugin permission release. ([`4541873e`](https://github.com/SebRoLENS/curvemole/commit/4541873e6e053eedacf568327aed82bcf4e01d03))
- Restrict plugins to the system access declared in their manifest. ([`4e156d7d`](https://github.com/SebRoLENS/curvemole/commit/4e156d7dc0621ec7a45669298f12e4d1bda17927))
- Declare the system access of the bundled and community plugins. ([`c08f09fc`](https://github.com/SebRoLENS/curvemole/commit/c08f09fc23230aa52e0ab2fdbc52e7f8ceba0b62))
- Invite translators to CurveMole on Weblate. ([`73d8c4d5`](https://github.com/SebRoLENS/curvemole/commit/73d8c4d5de15cce58d61e42eae9a5807e0538ad0))
- Export one table with the fit statistics of every spectrum. ([`26b7eaab`](https://github.com/SebRoLENS/curvemole/commit/26b7eaab732bac3e5cfdade14801e108d3a320bf))
- Compare the fit statistics of all spectra in a Fit statistics view. ([`52cc0d65`](https://github.com/SebRoLENS/curvemole/commit/52cc0d651a6dafa23082afdb75b387ea1c0f9670))
- Show the worked-example figures on the homepage without a click. ([`af2215db`](https://github.com/SebRoLENS/curvemole/commit/af2215dba682fe5d14fb4dd10954ac1b1111a0de))
- Typeset chi-squared in the example legends with samplot math text. ([`974dd86f`](https://github.com/SebRoLENS/curvemole/commit/974dd86f6d4c8516823f0a2a39450230b8ec0cbc))
- Make remaining interface strings translatable and add plugin catalogs tooling. ([`f60f7877`](https://github.com/SebRoLENS/curvemole/commit/f60f7877578f8d7f533b2a4795612e38e16fa2b9))
- Make the main developer's plugins translatable on Weblate. ([`f036d8c3`](https://github.com/SebRoLENS/curvemole/commit/f036d8c396db8b6db6e10a7dc707e05c66b9646d))
- chore(l10n): update Italian translation. ([`d86fe1e1`](https://github.com/SebRoLENS/curvemole/commit/d86fe1e1a5192bf02b7e4ab51277b96f5b6821c9))
- fix(ci): allow Weblate translation catalogs. ([`fc735559`](https://github.com/SebRoLENS/curvemole/commit/fc735559cf362bfa1132cb491ba0e7dcf2e530e9))
- fix(i18n): accept Weblate catalog formatting. ([`d4b7df5d`](https://github.com/SebRoLENS/curvemole/commit/d4b7df5d23e692fd4e1aee66f7f4524b8a8fb97d))
- test(i18n): pin shipped languages in system language choice test (#158). ([`9b3fcb4f`](https://github.com/SebRoLENS/curvemole/commit/9b3fcb4f44354c86b6d811e1e065e8a4b2f7c290))
- fix(i18n): write only the plural forms a language has (#160). ([`1d0a628c`](https://github.com/SebRoLENS/curvemole/commit/1d0a628c23f0ea8ff960a099ffe3bd923682eb28))
- chore(l10n): add Spanish translation. ([`efaea575`](https://github.com/SebRoLENS/curvemole/commit/efaea57559147f24b5f52e5e49f7a56d5f974224))
- chore(l10n): add French translation. ([`a2148fe7`](https://github.com/SebRoLENS/curvemole/commit/a2148fe74af66bb8937f2b4dad0e34f854aa31d8))
- chore(l10n): add Chinese (Simplified Han script) translation. ([`13f06067`](https://github.com/SebRoLENS/curvemole/commit/13f06067ed8910f2f9356d04f0dbb968b5818045))
- chore(l10n): update Spanish translation. ([`6c5868c2`](https://github.com/SebRoLENS/curvemole/commit/6c5868c27ecec0b598c06182a391b7fdb7523438))
- chore(l10n): update French translation. ([`a157a6a1`](https://github.com/SebRoLENS/curvemole/commit/a157a6a18a3f2a6876d035dd0a7ac64c5355db28))
- chore(l10n): update Chinese (Simplified Han script) translation. ([`2b54e130`](https://github.com/SebRoLENS/curvemole/commit/2b54e1305573374e9cb38452b015bbd4545ce563))

### Documentation

- Document the plugin trust model, permissions and evaluated isolation options. ([`0df2af6d`](https://github.com/SebRoLENS/curvemole/commit/0df2af6d353006918056d9fefce7513b1607e1ee))
- docs: link samplot as companion for publication figures. ([`5e6c60ab`](https://github.com/SebRoLENS/curvemole/commit/5e6c60ab0e4a7d680fc7384566474d697be0584c))
- docs(website): link samplot as companion for publication figures. ([`cd0e0140`](https://github.com/SebRoLENS/curvemole/commit/cd0e0140536fc125968744ccba4131d3ecb5e0a9))
- Draw the website's worked-example figures with samplot. ([`c258124e`](https://github.com/SebRoLENS/curvemole/commit/c258124ec4ba521fe2ff5190ea7cc6f5ee20f595))
- Draw the website examples in samplot's own style. ([`1503a124`](https://github.com/SebRoLENS/curvemole/commit/1503a124e2d87f8431baaedb5323d450b4e5a0a0))
- docs: add Weblate translation badge. ([`06742922`](https://github.com/SebRoLENS/curvemole/commit/06742922621366d171c9cc82343b26c74e0ce18f))
- feat(website): add Weblate translation setup. ([`9b46eb58`](https://github.com/SebRoLENS/curvemole/commit/9b46eb587c410f5055d9c18c13f3dc6542541bd9))
- fix(website): satisfy lint for localization script. ([`0e54d1d7`](https://github.com/SebRoLENS/curvemole/commit/0e54d1d79397a0006e4c385decb31c08ecddfebf))
- feat(website): auto-select visitor language. ([`49d86076`](https://github.com/SebRoLENS/curvemole/commit/49d86076bc45c716b9ab9c7a34240d1a63912863))
- refactor(website): make language selection registry-driven. ([`6fc8e2c1`](https://github.com/SebRoLENS/curvemole/commit/6fc8e2c18f18680a5d2f6f8ef928b36d2c75acd1))
- fix(i18n): allow translated website catalogs (#157). ([`f2429c9f`](https://github.com/SebRoLENS/curvemole/commit/f2429c9f3cd58d7d1f10c26a5ebb4c3a1c6b2487))
- fix(website): ship the language script with release-news publication (#161). ([`d33c0f11`](https://github.com/SebRoLENS/curvemole/commit/d33c0f1160240fb8ea64cf17b711dda4d2af8aa3))
- fix(l10n): review all translations, localize website script text (#165). ([`9723ddef`](https://github.com/SebRoLENS/curvemole/commit/9723ddef088698e3b33849f39ad13c5650b934f3))

## [1.6.0] - 2026-12-16

### Changed

- Make analysis exports machine-readable with a data package, HDF5 and plot-ready traces. ([`545f0e3a`](https://github.com/SebRoLENS/curvemole/commit/545f0e3ad04b081172e4aabb3c8eebc9d40c8805))
- Choose export items and delimiter on the command line and run CLI commands from the desktop app. ([`62e2fda8`](https://github.com/SebRoLENS/curvemole/commit/62e2fda86fe8a562879cdb43ea4dbf77cc84f279))
- Load analysis exports with pandas alone through curvemole.bundle_reader. ([`674c4c01`](https://github.com/SebRoLENS/curvemole/commit/674c4c01787881a879b806fda9b2fa38f98185c2))
- Compare exported analysis errors numerically after exact number formatting. ([`947709e4`](https://github.com/SebRoLENS/curvemole/commit/947709e413916ea63519a33a34705c06b03141dd))
- Give slower Windows runners time to finish the test suite. ([`0eba2d95`](https://github.com/SebRoLENS/curvemole/commit/0eba2d9586d1db6641bf4b92c4fc0be07b329df1))
- Retry Ubuntu package index downloads in CI before falling back to a mirror. ([`75e607eb`](https://github.com/SebRoLENS/curvemole/commit/75e607ebfdc568e4208747276cd1f649bf810c44))
- Read exported spectrum tables as UTF-8 in tests on Windows. ([`28725b6e`](https://github.com/SebRoLENS/curvemole/commit/28725b6e2a10029bfda188b0dfbe3c35a336d60f))

### Fixed

- Fix Excel workbooks that openpyxl and pandas could not open. ([`b823c63a`](https://github.com/SebRoLENS/curvemole/commit/b823c63a78717cd809865aa99302c8f183ff82f9))

### Documentation

- Document export schema 3 and target CurveMole 1.6.0. ([`e2997b97`](https://github.com/SebRoLENS/curvemole/commit/e2997b979af9d1305e8a2bdaf37fee2db3753f6c))

### Export format changes (schema version 3)

Exports are now designed for further processing by other software. Scripts that
read exports of CurveMole 1.5 or earlier should be checked:

- CSV files are UTF-8 without byte-order mark and every bundle table uses the
  chosen delimiter (previously `function_parameters.csv`, covariance matrices and
  diagnostics differed).
- Flags are `true`/`false` in long tables and `1`/`0` in the numeric per-spectrum
  tables (`spectra/`, `data/`); numbers use the shortest exact text.
- Units are written as `name [unit]` everywhere (Excel headers previously used
  `name (unit)`; quick-export headers now use `name[unit]` instead of `name_unit`).
- `results.json` and `manifest.json` are strict JSON: non-finite numbers are the
  strings `"Infinity"`, `"-Infinity"` and `"NaN"`.
- `function_parameters_covariance/index.csv` has the columns `curve, curve_id,
  scope, source, method, file, samples`, one row per covered spectrum.
- Residual diagnostics are named by file stem and carry a `curve_id` column.
- Source paths are reduced to file names.
- `manifest.json` (with SHA-256 checksums) and `datapackage.json` are always written.

## [1.5.0] - 2026-12-05

### Added

- Add a shared format for in-app method documentation. ([`b228416e`](https://github.com/SebRoLENS/curvemole/commit/b228416e1f4d3dcba02a9754e1bcec4086e2b82a))
- Add a Model comparison view with Save as candidate, restore and series fits. ([`461bde80`](https://github.com/SebRoLENS/curvemole/commit/461bde80ed6b945dcba8b37437f0cf3feee46313))
- Add an Automatic background dialog with live preview, algorithm help and a selection guide. ([`403dea15`](https://github.com/SebRoLENS/curvemole/commit/403dea1513941b6128656e1235a6f2c06c28db57))
- Add Pearson VII, split pseudo-Voigt, EMG, Doniach-Šunjić and 29 more built-in fit functions. ([`3f5d0a07`](https://github.com/SebRoLENS/curvemole/commit/3f5d0a07d1708cc1de89fcf901aff69ac09f386f))
- Add multi-start, basin-hopping and dual-annealing optimisers with a distinct-minima report. ([`62616582`](https://github.com/SebRoLENS/curvemole/commit/62616582c6ade4f0853caa947c685668ed748c49))
- Add Bayesian MCMC uncertainty analysis with Gaussian priors, corner and trace plots. ([`ef67c216`](https://github.com/SebRoLENS/curvemole/commit/ef67c21624069ac799aef7ef70be16c34e8a2092))
- Include the effective-variance normalisation in the MCMC likelihood with X uncertainties. ([`6c65dd8e`](https://github.com/SebRoLENS/curvemole/commit/6c65dd8e20e3c2d4c60fc4bf8e85e2c94cc0864a))
- Add smoothing, derivatives, more normalisations, averaging and resampling to the core and workflows. ([`639e1fce`](https://github.com/SebRoLENS/curvemole/commit/639e1fcee8952892a79560be9da8dbfd644cdce7))
- Add the Italian translation and Weblate-ready translation catalogs. ([`f447df6f`](https://github.com/SebRoLENS/curvemole/commit/f447df6f92f9edec1be44738dd13e81e087c0354))
- Include compiled translation catalogs in wheels. ([`6e386c36`](https://github.com/SebRoLENS/curvemole/commit/6e386c36f32b98a87c09ceb7e2aadea375a79860))
- Add SPE Manager plugin. ([`4381442e`](https://github.com/SebRoLENS/curvemole/commit/4381442e4af101c1484b34b92bee2362a0565758))

### Changed

- Save fitted models as named candidates and compare them with AIC, AICc, BIC and F-tests. ([`5371db0b`](https://github.com/SebRoLENS/curvemole/commit/5371db0b838f82816b7ac3fee580cab87e1be4d5))
- Compare candidate models from YAML workflows, the command line and HTML reports. ([`431f13d8`](https://github.com/SebRoLENS/curvemole/commit/431f13d88c786afe5f5ee99cbe55893d23b6b8ea))
- Estimate backgrounds automatically with ALS, arPLS, airPLS, SNIP, rolling ball, Shirley and Tougaard. ([`28e59e4b`](https://github.com/SebRoLENS/curvemole/commit/28e59e4b99d51ef9841992ef5ec1dcd316710b5e))
- Choose fit functions from a categorised, searchable picker with favourites and previews. ([`36760bf3`](https://github.com/SebRoLENS/curvemole/commit/36760bf3e16e9d9bef349b91934bf303383f25de))
- Offer Automatic background from the function picker's Backgrounds category. ([`4fba8058`](https://github.com/SebRoLENS/curvemole/commit/4fba80588420e5b7adc61268544269c8b2f11a70))
- Record automatic backgrounds as verifiable functions in fit provenance. ([`a9a364ed`](https://github.com/SebRoLENS/curvemole/commit/a9a364ed22f8979665d164404fde13c4129beeba))
- Use X uncertainties (sigma_x) in fits with effective variance or full ODR. ([`6484a998`](https://github.com/SebRoLENS/curvemole/commit/6484a998afc0801898ceea41d07fae922a0d4705))
- Choose how X uncertainties enter the fit in the Fit dialog. ([`96d84307`](https://github.com/SebRoLENS/curvemole/commit/96d8430772b2c4c710caa1b50ce2970a89729b16))
- Read 30 instrument and data formats (JCAMP-DX, Excel, HDF5/NeXus, OPUS, SPC, WDF, XRDML, VAMAS, …) and export Excel workbooks. ([`a1c1ee47`](https://github.com/SebRoLENS/curvemole/commit/a1c1ee47f8ba8085734c7e387a41a3a19b3246a9))
- Use ASCII hyphens in the formats documentation and a clearer unknown-binary message. ([`ef28abca`](https://github.com/SebRoLENS/curvemole/commit/ef28abcaa5e05b27b67f831a4967a249585f8bbc))
- Lock openpyxl and h5py for Excel and HDF5/NeXus support. ([`65b0acfb`](https://github.com/SebRoLENS/curvemole/commit/65b0acfbc52f7f6207a86e1988175e3d6b3f2f1f))
- Reorganise the Spectrum calculator with a searchable operation picker, help and live preview. ([`07456d67`](https://github.com/SebRoLENS/curvemole/commit/07456d6713cfe3674cb88a3cc0fe1d9af4168af2))
- Choose the interface language in View > Language, following the system language by default. ([`fe7d5470`](https://github.com/SebRoLENS/curvemole/commit/fe7d54707f57d39bf6577ea6d169d217fbe1d4d7))
- Free the previous project's data when the Spectrum calculator preview was open. ([`bc456849`](https://github.com/SebRoLENS/curvemole/commit/bc4568490ef05d0a12f768b71ad90702e68931c4))
- Install from source even when the system Qt lrelease tool is broken. ([`6a83533d`](https://github.com/SebRoLENS/curvemole/commit/6a83533d82e0fdb1acac82c8d28611e5ed5a22bd))
- Plugins can import files, convert X and share monitored folders. ([`cc7bcf60`](https://github.com/SebRoLENS/curvemole/commit/cc7bcf60b531f7f6f0cf6de60e9519bc49dab156))
- Make the multi-session import test self-contained. ([`c8bb4e86`](https://github.com/SebRoLENS/curvemole/commit/c8bb4e86b15c58043fb8ea3eb51ef747b052ce85))
- Make SPE Manager work with the stable CurveMole importer [publish plugin: spe_manager]. ([`559bd1cf`](https://github.com/SebRoLENS/curvemole/commit/559bd1cffcbb47fbcea833d708ddea5fe6efc5ec))
- Raise plugin API to 1.3 and let the community validator accept API minors. ([`c613b139`](https://github.com/SebRoLENS/curvemole/commit/c613b1391e010a2b6c60c5da7d16fdcc712902cb))
- Disable SPE Manager loading on CurveMole versions without the import service [publish plugin: spe_manager]. ([`f3bf3c02`](https://github.com/SebRoLENS/curvemole/commit/f3bf3c0290cbdafac1e7bb41e4f7bee488c282c9))
- Let plugins set the X axis label and unit per imported file. ([`e5a8609a`](https://github.com/SebRoLENS/curvemole/commit/e5a8609aec4fb2afdbdb4079b65291657379009c))
- SPE Manager 1.2: laser per spectrum, display-only unit switch, export units and layouts [publish plugin: spe_manager]. ([`8ee823a7`](https://github.com/SebRoLENS/curvemole/commit/8ee823a7b9d2b9eff755a6c2391067028ac3448e))
- SPE Manager 1.3.0: export options for Convert, compact panel, automatic exporter. ([`44480b81`](https://github.com/SebRoLENS/curvemole/commit/44480b81401cd7b7318ef9d658d04199dd6af938))
- Target CurveMole 1.5.0 for the next stable release. ([`7841212c`](https://github.com/SebRoLENS/curvemole/commit/7841212c0594a1736a15f87b7765a3a74e938f61))

### Documentation

- Document model candidates and the model comparison in the manual. ([`02e53778`](https://github.com/SebRoLENS/curvemole/commit/02e53778680e65333d0c12b09f8bf337ad09e840))
- Document every automatic background algorithm in the manual and the workflow reference. ([`404f3394`](https://github.com/SebRoLENS/curvemole/commit/404f339465912fe4eb102db0629d1844457387c4))
- Document fitting with X uncertainties. ([`7464c366`](https://github.com/SebRoLENS/curvemole/commit/7464c366152c5e168110d00ce16d699fdf9dbb88))
- Document the reorganised Spectrum calculator, new pre-processing operations and workflow steps. ([`ecf4b3a1`](https://github.com/SebRoLENS/curvemole/commit/ecf4b3a110065f43aa8e69fca2c4b4cbdfdfb659))

## [1.4.3] - 2026-11-30

### Added

- Add Vertical markers community plugin. ([`de64ae52`](https://github.com/SebRoLENS/curvemole/commit/de64ae52d87539fdf26e8ea72b6974c8b76091d4))

### Changed

- Show full spectra, masks and fitted peaks in the Fityk importer [publish plugin: fityk_importer]. ([`fae7789c`](https://github.com/SebRoLENS/curvemole/commit/fae7789cda268c53a23dcde1894577b4e7422a61))
- Find weak peaks and estimate peak heights above the local background. ([`00a63e44`](https://github.com/SebRoLENS/curvemole/commit/00a63e44a35786ddeddc61fe796f79bc71e62189))
- Warn when imported files contain non-numeric values. ([`fa52386e`](https://github.com/SebRoLENS/curvemole/commit/fa52386e1787e3de22aaa3201507655f94c5504f))
- Remove unused and shadowed code. ([`40b73a3e`](https://github.com/SebRoLENS/curvemole/commit/40b73a3e1d75d936b1c3fe8bf4b521c012bb4fd1))
- Compare dropped paths independently of the Windows separator. ([`a7d22c09`](https://github.com/SebRoLENS/curvemole/commit/a7d22c09a09b21047e599bca7ec8cec35f22a5eb))
- Read promoted documents as UTF-8 and route plugin PRs to testing in the manual. ([`63968ea1`](https://github.com/SebRoLENS/curvemole/commit/63968ea156ffb40f0d6f721c2512cb218b7a8c9d))
- Align main's Fityk importer with the published 1.0.3 catalog entry. ([`613a8b52`](https://github.com/SebRoLENS/curvemole/commit/613a8b526cb3d50ecef5100005aea0f80bd133ec))
- Address review of Vertical markers plugin. ([`177b93be`](https://github.com/SebRoLENS/curvemole/commit/177b93be27f1c38be61f30b1ebc5b2327d7d719f))
- Speed up parallel fits, Jacobians, plot redraws, imports and project saving. ([`057ec560`](https://github.com/SebRoLENS/curvemole/commit/057ec5601485da4a3e045aae786684abc83241f7))
- Make CLI exit codes, JSON and workflow validation dependable. ([`8d579596`](https://github.com/SebRoLENS/curvemole/commit/8d5795960bf3a0bc22aca7604a01b3a04795a07d))
- Keep residuals readable, fit windows to the screen and use standard shortcuts. ([`1ce5de94`](https://github.com/SebRoLENS/curvemole/commit/1ce5de948dba709e633851b774344ba3fefc70e1))
- Move custom peak roles into the core and remove shadowed GUI code. ([`da1f10a3`](https://github.com/SebRoLENS/curvemole/commit/da1f10a3a87dc6e39962821a118f4b087dd51fd1))
- Isolate worker registries, guard plugin state and break the plot import cycle. ([`ef9dc958`](https://github.com/SebRoLENS/curvemole/commit/ef9dc958ce539dc31c9bb905bf008b605ba690b1))
- Break the GUI import cycle between the plot, panels and window extensions. ([`4202dde8`](https://github.com/SebRoLENS/curvemole/commit/4202dde87392a63835beb69400bfd6a4a090aeb4))
- Consolidate background subtraction and revert into a BackgroundController. ([`1d369a30`](https://github.com/SebRoLENS/curvemole/commit/1d369a30c877246728f83b2eba962011f1156535))
- Move the packaging smoke test out of the core and pin pool teardown internals. ([`f6243261`](https://github.com/SebRoLENS/curvemole/commit/f6243261cba9717e42bd60b6658f4a40b29ea2d1))
- Extract background task execution into a TaskRunner. ([`b3457e5e`](https://github.com/SebRoLENS/curvemole/commit/b3457e5e7a232c283412be85fdfe691db62cdc32))
- Let extensions contribute actions, menus, toolbar entries and signals through a registry. ([`1f50196c`](https://github.com/SebRoLENS/curvemole/commit/1f50196c14a40f5aebf7210a477f943f153c8202))
- Route every undoable change through an UndoService and restore models in place. ([`b7026fcb`](https://github.com/SebRoLENS/curvemole/commit/b7026fcb202b93a235456a631532d5827eb54b37))
- Move the project lifecycle into a ProjectSession. ([`ef373bf6`](https://github.com/SebRoLENS/curvemole/commit/ef373bf645689e5d5230d638421e1e8d9a79f53d))
- Move the fit and uncertainty flows into FitController and UncertaintyController. ([`6eda6747`](https://github.com/SebRoLENS/curvemole/commit/6eda674760db2825446a112a935d7374271ece57))
- Inject plugin extensions into fits and version the plugin API semantically. ([`89ec40a3`](https://github.com/SebRoLENS/curvemole/commit/89ec40a3080709c917428dbd1d6eb9d3a77559d4))
- Name result keys, settings and per-user paths in one place. ([`f366569a`](https://github.com/SebRoLENS/curvemole/commit/f366569a7ca4fe27264b250993008cc701c1f68b))
- Split the large export, dialog, panel and plot modules and Fitter._fit_problem. ([`d841b296`](https://github.com/SebRoLENS/curvemole/commit/d841b29630284f0dd1f89f562817b69b22e0e851))
- Organise regression tests by component and run core tests without Qt. ([`cbdc7e0e`](https://github.com/SebRoLENS/curvemole/commit/cbdc7e0e4db31a4d336862a5e834a01c8c7073c6))
- Make Model panel multi-selection native and move model edits into a ModelEditController. ([`d12cd720`](https://github.com/SebRoLENS/curvemole/commit/d12cd720133c0bcea6182b50ef62eb00a0c2e956))
- Disable uv cache in jobs that build an arbitrary ref. ([`4baeb33c`](https://github.com/SebRoLENS/curvemole/commit/4baeb33cf9eb5eebd21ad826654aa4051a0538ab))
- Install uv without a cache in jobs that build an arbitrary ref. ([`f8eb38d4`](https://github.com/SebRoLENS/curvemole/commit/f8eb38d45f36b10dcb88880f958f8b7eec796a07))

### Fixed

- Correct bootstrap uncertainty for fits with few data points. ([`90247575`](https://github.com/SebRoLENS/curvemole/commit/9024757539c41aaf3d44d167f2644d7731cf18e9))
- Harden and speed up GitHub workflows. ([`e0ebe068`](https://github.com/SebRoLENS/curvemole/commit/e0ebe06801eecd36f42e2788b1041bad65b32213))
- Fix collapsing block-bootstrap uncertainties, Monte Carlo noise scale and area normalisation. ([`5ace268d`](https://github.com/SebRoLENS/curvemole/commit/5ace268db46d6afc8954a96a182a257778512ed1))
- Fix edits during running fits, undo scope, saved infinite bounds, mask copies and CSV imports. ([`c990fa67`](https://github.com/SebRoLENS/curvemole/commit/c990fa67d2c5cf08310c2c504c2bfbb853c2ea15))
- Fix intermittent GUI test crashes caused by timers firing after their window closed. ([`d65f99b6`](https://github.com/SebRoLENS/curvemole/commit/d65f99b6f58cac9f4a942a148e47745d1d3893cf))

### Documentation

- Explain the Differential Evolution search limits in Fit settings. ([`ce62b8f1`](https://github.com/SebRoLENS/curvemole/commit/ce62b8f1621f9e86643dd289d60d29144891f4d3))
- docs: add AI plugin API audit and link it from README and manual. ([`4d8410a8`](https://github.com/SebRoLENS/curvemole/commit/4d8410a8d6e5373ee328a1b3f76042db29642762))
- docs: link the AI plugin API audit from the website. ([`b3b2c6de`](https://github.com/SebRoLENS/curvemole/commit/b3b2c6de203d59b33568f7800610048d25ce8ee4))
- docs: correct and refresh the AI Python and YAML automation audits. ([`cdc84f9b`](https://github.com/SebRoLENS/curvemole/commit/cdc84f9b6deaff97334cfa32c4b114eb32c53860))
- docs: add ruff lint guidance to the AI plugin audit. ([`3ee5cb1b`](https://github.com/SebRoLENS/curvemole/commit/3ee5cb1bab0c792fc71c4b8ac6907a57c896631b))

## [1.4.2] - 2026-11-24

### Changed

- Use detector pixels for block bootstrap on calibrated SPE spectra. ([`8a2971fd`](https://github.com/SebRoLENS/curvemole/commit/8a2971fd01987cb7a82c84d0dab1132b6f9dd330))
- Recalculate ruby pressure when full uncertainty is toggled. ([`2c0599cf`](https://github.com/SebRoLENS/curvemole/commit/2c0599cfa1cc4ec0e453dcdb2525b8d4c8c3c70e))
- Import calibrated LightField SPE 3.0 spectra. ([`8782de9a`](https://github.com/SebRoLENS/curvemole/commit/8782de9a072f4b2a7e4ffcfba7fd89949723b691))
- Configure Ruby pressure uncertainty and show pressure during bootstrap. ([`10fc7acf`](https://github.com/SebRoLENS/curvemole/commit/10fc7acfc27b9d66b787ff5b9c79a946be724daa))
- Publish plugin fixes independently from CurveMole releases [publish plugin: ruby_fluo_pressure_monitor]. ([`01ec16b0`](https://github.com/SebRoLENS/curvemole/commit/01ec16b0fa509feef69d1ed367640bc61d1cb576))
- Keep the SPE 3.0 manual and automation references in sync. ([`e561495f`](https://github.com/SebRoLENS/curvemole/commit/e561495f06f37113b07c118468283b459d8f4ff6))

## [1.4.1] - 2026-11-24

### Added

- Add optional fit, background and scale uncertainty to ruby pressure. ([`34c767a8`](https://github.com/SebRoLENS/curvemole/commit/34c767a8500ecbd29a2f5b4b87fd19635ee2c89b))

### Changed

- Offer conditional and joint uncertainty analysis after background subtraction. ([`76ac31ff`](https://github.com/SebRoLENS/curvemole/commit/76ac31ff22c66980606aa6cfd85924d90e76f981))
- Show background uncertainty intervals in the model panel. ([`930916d2`](https://github.com/SebRoLENS/curvemole/commit/930916d2e62ef09eaf7f8b59e198733896d0bfcb))
- Verify the background uncertainty dialog on macOS. ([`088c29c3`](https://github.com/SebRoLENS/curvemole/commit/088c29c3091eee16fca8daa73893e21858d60c14))

### Fixed

- Preserve known Y rescaling in joint background uncertainty fits. ([`3588d287`](https://github.com/SebRoLENS/curvemole/commit/3588d287445c8cc469d077ff15ee8141833a428d))

## [1.4.0] - 2026-11-24

### Added

- Add bright spectrum palettes with reds distinct from the fitted curve. ([`eb1e185d`](https://github.com/SebRoLENS/curvemole/commit/eb1e185d02c2df05aa1d17850caaac45a7b7a800))

### Changed

- Align display-scope state and regression tests with Selected default. ([`4b6587f8`](https://github.com/SebRoLENS/curvemole/commit/4b6587f83e692dd888a4d09d14c9f8f0661c8603))
- Apply colour palettes to selected spectra across series. ([`1b6f63c1`](https://github.com/SebRoLENS/curvemole/commit/1b6f63c11d6bbd39d910e7083bf258f4ca165d69))
- Show live spectrum colour swatches beside visibility checkboxes. ([`7409b54f`](https://github.com/SebRoLENS/curvemole/commit/7409b54f406986a5ae369fbe66b762055b54bb40))
- Trigger beta release after validation. ([`9556d102`](https://github.com/SebRoLENS/curvemole/commit/9556d102440f93ffc66b80ae48bffa21c0c64dcd))
- Initialize Qt icon size in swatch rendering regression test. ([`6f1478a2`](https://github.com/SebRoLENS/curvemole/commit/6f1478a2d35c38c2d64babe3f2e4c48537ef659b))
- Publish beta after successful spectrum-colour swatch validation. ([`39af7b27`](https://github.com/SebRoLENS/curvemole/commit/39af7b278fc6552130aaa0fce929d5c5f0d13f5c))
- Use native item-checkbox geometry for spectrum colour icons. ([`ca8c05e7`](https://github.com/SebRoLENS/curvemole/commit/ca8c05e7551f288fda03151307e3bbab45c8658a))
- Match spectrum swatch icon dimensions to native Qt checkbox. ([`4a99a0f3`](https://github.com/SebRoLENS/curvemole/commit/4a99a0f39820ad3e58fdfddf8ce7dbc178ce1caa))
- Publish colour swatch beta after successful cross-platform validation. ([`16843b14`](https://github.com/SebRoLENS/curvemole/commit/16843b14b3416400aa29f6a3a422a69c44a1fd71))
- Open spectrum colour dialog directly from swatch. ([`fc60db95`](https://github.com/SebRoLENS/curvemole/commit/fc60db95d0294047badea3f2ca8a4d787063e226))
- Verify swatch clicks open picker without toggling visibility. ([`ce0232f8`](https://github.com/SebRoLENS/curvemole/commit/ce0232f8adf220f2b35f813def8f8e443bc83d06))
- Polish spectrum colour tooltip text. ([`9bbe004d`](https://github.com/SebRoLENS/curvemole/commit/9bbe004db864b630ca6e9ef2019857eaaffef933))
- Allow mouse-wheel scrolling while dragging rows. ([`dc8e1786`](https://github.com/SebRoLENS/curvemole/commit/dc8e1786979ddf8857bece0b77df2deeda04b863))
- Default Mask to all visible spectra in Overlay and Waterfall. ([`b5a3a039`](https://github.com/SebRoLENS/curvemole/commit/b5a3a03971c2e16a5eca4b9d34a5f88fc6f46f5c))
- Open the spectrum colour picker reliably on the first click. ([`7a8c7da2`](https://github.com/SebRoLENS/curvemole/commit/7a8c7da249b446fc41b46a282639af1a41bea68d))
- Mark the active spectrum and allow distinct red shades. ([`60a175c9`](https://github.com/SebRoLENS/curvemole/commit/60a175c9c259cac03d2261f3493b07d39895e617))
- Keep spectrum visibility controls in view when selecting rows. ([`98d4db2f`](https://github.com/SebRoLENS/curvemole/commit/98d4db2f7fa8dee7f88a55fb4218453bc9a306d9))
- Cleanly close the series-tree layout test window. ([`8ef41a29`](https://github.com/SebRoLENS/curvemole/commit/8ef41a29e338b39db340b107d79eaf9cbfe43ec8))
- Always mark the active spectrum and preserve multiselection on activation. ([`dd58b90b`](https://github.com/SebRoLENS/curvemole/commit/dd58b90b8161c098cfbe878e452ddbb71b35a755))
- Append Ruby pressure acquisitions to a single series. ([`ce4da461`](https://github.com/SebRoLENS/curvemole/commit/ce4da461420c64e9386fc11a1a6227cd14dc9864))
- Copy raw or processed spectra with independent data and identities. ([`1a10d6d3`](https://github.com/SebRoLENS/curvemole/commit/1a10d6d3459282c9d7bcbd0f2d901868ab9ff315))
- Move and duplicate selected data and delete multiple series from the project tree. ([`1c1115dd`](https://github.com/SebRoLENS/curvemole/commit/1c1115dd81a7cdce3f95fd472187875dcd2b2734))
- Release the simulated Ctrl key after testing multi-series selection. ([`98273d7e`](https://github.com/SebRoLENS/curvemole/commit/98273d7e7743df22d5e3f587aab1da0d0eca1bdb))
- Remember the last spectrum palette and offer more colours. ([`5a4f7ebe`](https://github.com/SebRoLENS/curvemole/commit/5a4f7ebeeef95cb28d0482b179c13f4bdb1ffffa))
- Keep rapid spectrum clicks in selection mode during multiselection. ([`51bc5763`](https://github.com/SebRoLENS/curvemole/commit/51bc57635306be3382918a14f8dd4e44dbbe8671))
- Stage bundle exports and verify the beta audit regressions. ([`ea951338`](https://github.com/SebRoLENS/curvemole/commit/ea951338767a507aa1afa352ed50b715dfd27f29))
- Let import processors declare their own series destinations. ([`ff5d1bc0`](https://github.com/SebRoLENS/curvemole/commit/ff5d1bc093bb582b8cbe994932f15b60cbbb6e91))
- Move selected rows together and merge all selected series. ([`ce3142dc`](https://github.com/SebRoLENS/curvemole/commit/ce3142dca58b9618e912b6f84e11a6e7e40a81da))
- Start the CurveMole 1.4.0 beta cycle. ([`8a228612`](https://github.com/SebRoLENS/curvemole/commit/8a228612a00411ef6ea674d10ddf6dc3de75ea33))
- Set Ruby fluorescence plugin version to 1.0.0. ([`0f3dac2c`](https://github.com/SebRoLENS/curvemole/commit/0f3dac2c27623eca0a2959c35a4a2d51f09d9460))
- Set Cosmic Ray Removal plugin version to 1.0.0. ([`b9c65b0c`](https://github.com/SebRoLENS/curvemole/commit/b9c65b0c57c1ac01bb343e67971b0882b567d907))
- Credit MAtti0201 for the community TSV exporter. ([`6f5c56f8`](https://github.com/SebRoLENS/curvemole/commit/6f5c56f8602fc3ec111b52978e7dcce6adfefd82))
- Check plugin contributor identity and trust official developer downloads. ([`b5497bfb`](https://github.com/SebRoLENS/curvemole/commit/b5497bfbacf2fa7ce96380cc728a93c0a017375d))

### Fixed

- Fix mask prompt for a single displayed spectrum; default comparison scope to Selected. ([`5b863bd8`](https://github.com/SebRoLENS/curvemole/commit/5b863bd8a45dffb2eb91899ed0754b3aa8095409))
- Avoid blocking native Qt menu in palette tests. ([`554cecea`](https://github.com/SebRoLENS/curvemole/commit/554cecea2696a0ade9e5c86cedd7c02f3002f353))
- Fix invisible spectrum colour squares using native Qt decorations. ([`2fe97e50`](https://github.com/SebRoLENS/curvemole/commit/2fe97e50e3993d1e71ec996b28a0498274c1eda3))
- Correct fit diagnostics, error propagation and uncertainty inference. ([`9f12949a`](https://github.com/SebRoLENS/curvemole/commit/9f12949a9b44fb483b11fa9d5db77e43dfaba7e7))
- Preserve imported spectra on Undo and retain every Ruby fit and SPE frame. ([`c32ef8fa`](https://github.com/SebRoLENS/curvemole/commit/c32ef8fa3a1735d70567092d59a56bd203de2523))
- Preserve queued testing builds across successive pushes. ([`1bd63b7f`](https://github.com/SebRoLENS/curvemole/commit/1bd63b7f62b7ce2acef99fde5e5e340605920755))

### Documentation

- Document direct colour picker access from spectrum swatches. ([`d9425aad`](https://github.com/SebRoLENS/curvemole/commit/d9425aadb31ce51ebcb8bc78b84919aaca3a0c80))
- Clarify clickable colour-swatch tooltip. ([`ab2d12b4`](https://github.com/SebRoLENS/curvemole/commit/ab2d12b4ee5feeb2b5822bc14adfe7b69d89e126))

## [1.3.2] - 2026-11-19

### Changed

- Allow reinstalling plugins deleted from disk. ([`070f2df9`](https://github.com/SebRoLENS/curvemole/commit/070f2df950e5f3e1154e79cff3531fb760ce7c88))
- Speed up block bootstrap sampling and automatic block-length selection. ([`dd49c8a3`](https://github.com/SebRoLENS/curvemole/commit/dd49c8a3fa6f5cb0ea2a9610d7cf232226ba2f1c))

### Fixed

- Restore plugin menu access after CurveMole starts. ([`526d5d78`](https://github.com/SebRoLENS/curvemole/commit/526d5d788ddfc35c027945830bb62ce101028fd9))
- Correct residual and block bootstrap intervals for asymmetric Y errors. Recalculate intervals previously obtained with either method and asymmetric errors. ([`dd49c8a3`](https://github.com/SebRoLENS/curvemole/commit/dd49c8a3fa6f5cb0ea2a9610d7cf232226ba2f1c))
- Keep standardized residuals, autocorrelation and Durbin–Watson stable when residuals are expressed in very small or very large units. ([`dd49c8a3`](https://github.com/SebRoLENS/curvemole/commit/dd49c8a3fa6f5cb0ea2a9610d7cf232226ba2f1c))
- Allow a plugin installation to be retried in the same session after the plugin registry could not be written. ([`dd49c8a3`](https://github.com/SebRoLENS/curvemole/commit/dd49c8a3fa6f5cb0ea2a9610d7cf232226ba2f1c))
- Validate exported .fitmodel files from the command line and report malformed models. ([`dd49c8a3`](https://github.com/SebRoLENS/curvemole/commit/dd49c8a3fa6f5cb0ea2a9610d7cf232226ba2f1c))
- Preserve other build artifacts when rebuilding the desktop application. ([`dd49c8a3`](https://github.com/SebRoLENS/curvemole/commit/dd49c8a3fa6f5cb0ea2a9610d7cf232226ba2f1c))
- Preserve project and data routing in CLI inspection. ([`db3a44eb`](https://github.com/SebRoLENS/curvemole/commit/db3a44ebf51e6ea9fb47daaafbc3dad3aea0e7db))

## [1.3.1] - 2026-11-12

### Fixed

- Restore macOS checks for community plugins and desktop screenshots. ([`6d6238d3`](https://github.com/SebRoLENS/curvemole/commit/6d6238d38d006c3f47d32907c56c3b8f8820e393))
- Fix advanced fits failing before calculation. ([`05f5c8db`](https://github.com/SebRoLENS/curvemole/commit/05f5c8dbf2483a049cc8ee332ca83f48cdbe46c9))

### Documentation

- Keep stable website publication independent of plugin checks and validate release archives. ([`b31ca910`](https://github.com/SebRoLENS/curvemole/commit/b31ca910db5f20d8bfde0e1900ef1bcdde16aa2c))

## [1.3.0] - 2026-11-12

### Added

- Support matching columns by position in batch imports. ([`f80f7b6a`](https://github.com/SebRoLENS/curvemole/commit/f80f7b6adb3fd80488adc10252be91eb537ee930))
- Add formula and error-bar icons to the tool toolbar. ([`9d202ea3`](https://github.com/SebRoLENS/curvemole/commit/9d202ea3c0a88d4d5b7a525dabf2033902702865))

### Changed

- Drag series, spectra, and functions into a new order. ([`8f1d42b3`](https://github.com/SebRoLENS/curvemole/commit/8f1d42b315dc74609eff4810d24a8275be81b947))
- Identify local AppImages and preserve unpublished changes during updates. ([`e061faa4`](https://github.com/SebRoLENS/curvemole/commit/e061faa40f9a4d1abc8b4c50a1a8da5a70635112))
- Collapse dock panels and keep tab widths independent. ([`6deab0fe`](https://github.com/SebRoLENS/curvemole/commit/6deab0fe0593ac996a6d6eb11d23d437599f0953))
- Ask before reusing an import header choice and target CurveMole 1.3.0. ([`3d31e8e1`](https://github.com/SebRoLENS/curvemole/commit/3d31e8e1f03713a93045d06275786262fcda7c0a))
- Use a supported macOS runner for beta validation. ([`388f048d`](https://github.com/SebRoLENS/curvemole/commit/388f048d4a40e65891dc90a88b26962d8b6951cb))
- Autoscale the plot when clicking a data series. ([`b5a38ebe`](https://github.com/SebRoLENS/curvemole/commit/b5a38ebef2a38c1b98093a0f05e880cce9f206fb))
- Recognize Quick Start asset URLs on Windows. ([`32088cbb`](https://github.com/SebRoLENS/curvemole/commit/32088cbb2b16d8e20bb273850220de49e8c96bb4))
- Keep personal AppImage update handling out of public builds. ([`baa4033b`](https://github.com/SebRoLENS/curvemole/commit/baa4033b0e30c69fad66feee0c1ab6bb2c1d61d7))
- Keep mouse wheel zoom available in Mask mode. ([`3ff02ebb`](https://github.com/SebRoLENS/curvemole/commit/3ff02ebbdeaa67c2a4819d63b04617f3562e4ecd))
- Highlight dock tab arrows and preserve panel titles. ([`3da3a6b5`](https://github.com/SebRoLENS/curvemole/commit/3da3a6b5e85bfdec8d0fe78c51ebc433068c7d97))
- Verify dock tab scrolling across Qt platform styles. ([`7e5bf6b1`](https://github.com/SebRoLENS/curvemole/commit/7e5bf6b19d19bb71d76ae6a1268ee1fa9cf964b1))
- Keep dock tabs scrollable in narrow panels. ([`78744053`](https://github.com/SebRoLENS/curvemole/commit/787440532ef068dd4b4c73a27a4c641ab3934712))
- Verify full dock titles when captions elide. ([`d852fed0`](https://github.com/SebRoLENS/curvemole/commit/d852fed0b6ef54303cc45540ee92d672ccd2f110))
- Use the official Ubuntu archive for Linux CI dependencies. ([`9e3a540e`](https://github.com/SebRoLENS/curvemole/commit/9e3a540efbab6d49623f315f9eb28f27f7377ceb))
- Fall back to the Princeton Ubuntu mirror when Canonical is unreachable. ([`c8225622`](https://github.com/SebRoLENS/curvemole/commit/c822562259605b467c63fbdea2c5697195be0900))
- Publish the validated CurveMole 1.3.0 beta. ([`32edb3da`](https://github.com/SebRoLENS/curvemole/commit/32edb3da40daea3bbda7da685007c39d62c58673))
- Give Undo and Redo stopwatch icons. ([`59e4a080`](https://github.com/SebRoLENS/curvemole/commit/59e4a0804a9bf4e950ef74033278e9286b1df66b))
- Use a plus badge for the Restore Background icon. ([`fffa586a`](https://github.com/SebRoLENS/curvemole/commit/fffa586a1f9c13197f5758eb9b53cf441ae1699e))
- Open or focus tool tabs from a right-aligned toolbar group. ([`c95abbf0`](https://github.com/SebRoLENS/curvemole/commit/c95abbf054229b8bdc513e6c198480c1d423f2ac))
- Open Model and parameters from the toolbar and highlight the active tool. ([`392dd5bd`](https://github.com/SebRoLENS/curvemole/commit/392dd5bdaf02b4b36822044e28f2b52e0c607d07))
- Verify toolbar alignment at a platform-appropriate width. ([`f3d75044`](https://github.com/SebRoLENS/curvemole/commit/f3d75044571c08f06791d33b36b6f926ae82447c))
- Open independent CurveMole projects and keep selected files in one import. ([`49561306`](https://github.com/SebRoLENS/curvemole/commit/49561306b7996f0b7ff942637c152cfa8a175331))

### Fixed

- Unify Calculator operations under Custom formulas, including expressions across table columns. ([`32c94e66`](https://github.com/SebRoLENS/curvemole/commit/32c94e66e0f4b8a2e0e7a5af31bbae0bf6265eac))
- Make Calculator formulas reusable with adjacent Load formula and Save formula controls. ([`32c94e66`](https://github.com/SebRoLENS/curvemole/commit/32c94e66e0f4b8a2e0e7a5af31bbae0bf6265eac))
- Show each result column once as c1, c2 and so on, with current X/Y assignments, and make column insertion searchable. ([`32c94e66`](https://github.com/SebRoLENS/curvemole/commit/32c94e66e0f4b8a2e0e7a5af31bbae0bf6265eac))
- Group default formula, function and plugin folders under curvemole_data. ([`32c94e66`](https://github.com/SebRoLENS/curvemole/commit/32c94e66e0f4b8a2e0e7a5af31bbae0bf6265eac))
- Make the Background control visible for the selected model functions, including mixed selections. ([`32c94e66`](https://github.com/SebRoLENS/curvemole/commit/32c94e66e0f4b8a2e0e7a5af31bbae0bf6265eac))
- Display effectively zero positive parameter bounds as 0 while preserving safe numerical limits. ([`32c94e66`](https://github.com/SebRoLENS/curvemole/commit/32c94e66e0f4b8a2e0e7a5af31bbae0bf6265eac))
- Fix scientific fit, uncertainty, and spectrum data integrity. ([`6a86fca6`](https://github.com/SebRoLENS/curvemole/commit/6a86fca66a804234af9c37ccade369151f0c44d9))

### Documentation

- docs: streamline README and highlight community plugins. ([`b00701d7`](https://github.com/SebRoLENS/curvemole/commit/b00701d7a9829443c92ee8447fae690bbfb634c1))
- docs: publish concise README with community plugins. ([`8954bd0d`](https://github.com/SebRoLENS/curvemole/commit/8954bd0d58d0ec3508e6984821c9fe0a3fe78c5a))
- docs: clarify homepage and highlight scientific workflows and plugins. ([`49509c39`](https://github.com/SebRoLENS/curvemole/commit/49509c391f3534ed8a9531c7813e76818ce3555f))
- docs: explain token-saving AI automation audits in README and homepage. ([`c65ba295`](https://github.com/SebRoLENS/curvemole/commit/c65ba295a698a27f39160853b4305f7559da6b91))
- docs: publish concise homepage and AI automation audit guidance. ([`1dbb5a7a`](https://github.com/SebRoLENS/curvemole/commit/1dbb5a7a97cf795212e0e692574c4f33871ebc51))
- docs: add illustrated Raman quick start with dark stable GUI captures. ([`b6c4af74`](https://github.com/SebRoLENS/curvemole/commit/b6c4af74db4452410c1539f1a0388eba1f9c2da2))
- docs: publish illustrated Raman quick start with dark-mode screenshots. ([`1e0ac036`](https://github.com/SebRoLENS/curvemole/commit/1e0ac036f5c5c6b039cb14e5b593f01858f0267a))
- docs: point README quick start links to website tutorial. ([`87db730e`](https://github.com/SebRoLENS/curvemole/commit/87db730e13f4945b7d8383df65e2e8e54c80a7cb))
- docs: keep Quick Start guide and add graphical workflow example link. ([`528d0f65`](https://github.com/SebRoLENS/curvemole/commit/528d0f6526628942282e816d4b151b91c1646c20))

## [1.2.2] - 2026-11-03

### Added

- Support all Git installation layouts in Windows workflow tests. ([`99779f9a`](https://github.com/SebRoLENS/curvemole/commit/99779f9ab3a9fc0dfc576a3af58fd50ab54cfec8))

### Changed

- Activate validated release and CI workflows. ([`6e54afec`](https://github.com/SebRoLENS/curvemole/commit/6e54afeccdde93e828f89b6bc68c2c59f915d3ab))
- Allow runner variation in Windows GUI validation. ([`e2b79fbc`](https://github.com/SebRoLENS/curvemole/commit/e2b79fbc63b73c1f550ccd48e235cb0f789af074))
- Activate Windows CI timeout headroom. ([`02b1a7a9`](https://github.com/SebRoLENS/curvemole/commit/02b1a7a90286de10edf84101ed46be2350e4db24))
- End completed Windows CI test workers reliably. ([`ec2e13df`](https://github.com/SebRoLENS/curvemole/commit/ec2e13df323a906eebaf851a3d1f5ee9f90a6027))
- Activate reliable Windows CI worker shutdown. ([`5510b896`](https://github.com/SebRoLENS/curvemole/commit/5510b896d00210f4fa6bfef4f2630880a53ae232))
- Compare current and Fusion desktop styles across platforms. ([`a07c2279`](https://github.com/SebRoLENS/curvemole/commit/a07c2279a5f709f005e3adef3710cc9c10325195))
- Install native X11 dependencies for desktop style screenshots. ([`a1c166f7`](https://github.com/SebRoLENS/curvemole/commit/a1c166f7d29611dc6b1ece9341810dc719bebcaf))

### Fixed

- Fix workflow coordination and consistent release packaging. ([`490e57b5`](https://github.com/SebRoLENS/curvemole/commit/490e57b5128f91d3998a1fd6a27ada8f1f66197d))
- Fix Git Bash selection in Windows workflow tests. ([`3381db2f`](https://github.com/SebRoLENS/curvemole/commit/3381db2f48a915bddea69d51d594bbb5967ebd8e))
- Fix inconsistent desktop themes with Fusion controls by default. ([`c82291dc`](https://github.com/SebRoLENS/curvemole/commit/c82291dcf9b7e476fb7124db2e34bd5e2be9146c))

### Documentation

- Fix website publication after stable documentation preparation. ([`60af148e`](https://github.com/SebRoLENS/curvemole/commit/60af148e6ba46e596b5b9b1e660d0ee076e59ddd))
- Recognize named stable promotions in website publication. ([`9bc14fc9`](https://github.com/SebRoLENS/curvemole/commit/9bc14fc968c61457dac8a2163bd3e13ab2c3a0f8))
- Activate stable promotion website event guard. ([`db691767`](https://github.com/SebRoLENS/curvemole/commit/db691767b4bd4d3ad218496b16ca4a1de218a079))

## [1.2.1] - 2026-11-03

### Fixed

- Fix opening valid projects beyond automatic size thresholds. ([`bb3c2842`](https://github.com/SebRoLENS/curvemole/commit/bb3c2842db97799c3f23375760be7d83361ee3dc))

## [1.2.0] - 2026-11-02

### Added

- Add provider-independent file handoff protocol. ([`a650228c`](https://github.com/SebRoLENS/curvemole/commit/a650228c73adb576ebbb571321da2b34813ec91d))
- Add a Shortcuts menu with separate mouse and keyboard references. ([`67a30d61`](https://github.com/SebRoLENS/curvemole/commit/67a30d6165da14304d245a598a1578a6dbc46c09))

### Changed

- Publish current stable automation documentation. ([`fee4bcb4`](https://github.com/SebRoLENS/curvemole/commit/fee4bcb403bce64c47427b37ffdae42c5ee7d832))
- Coordinate shared-folder transfer and lock ownership in desktop. ([`fd8c402d`](https://github.com/SebRoLENS/curvemole/commit/fd8c402dc0e346b0f4ed59caf50483ceacc3c650))
- Transfer project lock to Save As target and prevent concurrent overwrites. ([`38b552ca`](https://github.com/SebRoLENS/curvemole/commit/38b552ca5fa14216f23a6b01de9927eff999c944))
- Backfill beta-cycle changes from stable 1.1.0 through current testing. ([`3a52b91c`](https://github.com/SebRoLENS/curvemole/commit/3a52b91c47d8b2cae67f94fecd639c09dac30577))
- Backfill all nine published beta releases with actual commit histories. ([`780de88d`](https://github.com/SebRoLENS/curvemole/commit/780de88d20a673f33e11634eed86ce5472293804))
- Exclude GitHub release tooling metadata from user-facing feature summaries. ([`28722969`](https://github.com/SebRoLENS/curvemole/commit/2872296910a2eb42cd1ccba24479d96f51280e00))
- Synchronize clean cumulative feature and fix history through current beta. ([`10b3634d`](https://github.com/SebRoLENS/curvemole/commit/10b3634d150a6703aa438b0273a3d2dface5d448))
- Render historical stable releases on What’s New with curated 1.1.0 backfill. ([`ae59b894`](https://github.com/SebRoLENS/curvemole/commit/ae59b89433d59deaea5d6d46a0d5a69a4774b983))
- Show stable release archive in What’s New from 1.0.0 onward. ([`cabbd7ad`](https://github.com/SebRoLENS/curvemole/commit/cabbd7ad72bd9fc2ca519874359c47ab4092ce85))
- Style chronological What’s New release archive on desktop and mobile. ([`cbfbeef0`](https://github.com/SebRoLENS/curvemole/commit/cbfbeef0e94237fd557d3eefcd84482ff8d5ff92))
- Swap double-click view scopes: left for unmasked points, right for all points. ([`67a30d61`](https://github.com/SebRoLENS/curvemole/commit/67a30d6165da14304d245a598a1578a6dbc46c09))
- Prepare 1.2.0 beta with explicit shortcut additions and restored categories. ([`49760681`](https://github.com/SebRoLENS/curvemole/commit/49760681873e84ea83f3f035ef4f63919ed23bd7))
- Run stable release jobs after optional promotion is skipped [release 1.2.0]. ([`e3d23ed8`](https://github.com/SebRoLENS/curvemole/commit/e3d23ed88175ae573e245f470e4f0c458183f5b6))

### Fixed

- Fix batch YAML workflow automation for beta 1.1.1. ([`f3fc2ccd`](https://github.com/SebRoLENS/curvemole/commit/f3fc2ccde5841a4b523161db8c9fc2e6dc389945))
- Harden project lock identities and guarded commit. ([`d25eb73f`](https://github.com/SebRoLENS/curvemole/commit/d25eb73f0ffba35584d1fd065cd9634766c9429d))
- Avoid same-host handoff prompts and preserve editability if reply fails. ([`32218baf`](https://github.com/SebRoLENS/curvemole/commit/32218bafd23c5415a4142acbc7dc4169c6b62caf))
- Guard Save As destinations and gracefully handle transfer errors. ([`26945515`](https://github.com/SebRoLENS/curvemole/commit/26945515fdfd602c3cc6f98f207a977dac24ff7f))
- Handle concurrent requests and unresponsive remote sessions safely. ([`3dcb1428`](https://github.com/SebRoLENS/curvemole/commit/3dcb1428da4b0d05a4d3a9db937d4bf5e2223d45))
- Preserve accepted transfer even if rejecting others fails. ([`1dc2706a`](https://github.com/SebRoLENS/curvemole/commit/1dc2706a9aec914aa15d1f3e29697304c08cce50))
- Fix project-locking documentation formatting. ([`88831288`](https://github.com/SebRoLENS/curvemole/commit/88831288eb1a9e7fde7555b3a16e25fdc7a8dfd2))
- Fix shortcut reference tests for native macOS key labels. ([`c3e0d745`](https://github.com/SebRoLENS/curvemole/commit/c3e0d745ab48f25a1c40bb39a7f1b028127a8079))
- Fix scientific audit findings and publish tested beta corrections. ([`d72828c2`](https://github.com/SebRoLENS/curvemole/commit/d72828c25066bee8490b43ace2ec3b32f1972ccd))
- Handle Windows parser recursion and native macOS shortcut checks. ([`f3ac6c06`](https://github.com/SebRoLENS/curvemole/commit/f3ac6c068fe7826cebbcf24e1925d67cc9b86f7e))
- Fix beta withdrawal verification through immutable release ID. ([`591d0543`](https://github.com/SebRoLENS/curvemole/commit/591d054398893b058181e5c7149de02621bad594))

### Documentation

- Document Python scripting and YAML automation audits. ([`2b867074`](https://github.com/SebRoLENS/curvemole/commit/2b867074ef3811ae478e3d2fdd4d23f3d90782b5))
- docs: include CurveMole RRID in scholarly metadata, website and app exports. ([`b680a5c5`](https://github.com/SebRoLENS/curvemole/commit/b680a5c576dd6a6a8576f4fbf84cf2c7d818e623))
- docs: publish CurveMole RRID in public citation, manuals and website. ([`9a34f697`](https://github.com/SebRoLENS/curvemole/commit/9a34f697071f26e1dff93a2a258c1d002a87be7e))
- docs: publish all-versions Concept DOI beside release citations. ([`df8bdbbb`](https://github.com/SebRoLENS/curvemole/commit/df8bdbbba4a678268ee01c7cad3372e547859599))
- docs: add all-versions Zenodo Concept DOI to software, exports, manuals and website. ([`44e6c4d7`](https://github.com/SebRoLENS/curvemole/commit/44e6c4d756bcb9a2545a79e45e63aa311a3ae471))
- Unify software citations across documentation and website. ([`12fe9551`](https://github.com/SebRoLENS/curvemole/commit/12fe9551af2940d32aedca67ab86b17a6a86c3eb))
- Publish consistent citation guidance for the current stable release. ([`180ad6ea`](https://github.com/SebRoLENS/curvemole/commit/180ad6ea291086624ea698123be6e7e71adde1a7))
- Explain citation roles in About and analysis exports. ([`2cf2a621`](https://github.com/SebRoLENS/curvemole/commit/2cf2a621f42612cb473dd292048c89f4a3450b8b))
- Include citation generator in isolated promotion tests. ([`2977a143`](https://github.com/SebRoLENS/curvemole/commit/2977a1431b290a063f3470468102d959d7bfb3fa))
- Publish citation validation correction from testing. ([`6f36f22e`](https://github.com/SebRoLENS/curvemole/commit/6f36f22e1e533ac402335ab74a54e30420c6aa2d))
- Add consent-gated CurveMole website analytics. ([`3459c3a3`](https://github.com/SebRoLENS/curvemole/commit/3459c3a3ceafce260372f904f8986fd527fcc6d4))
- Publish consent-gated Google Analytics for CurveMole website. ([`fce83d59`](https://github.com/SebRoLENS/curvemole/commit/fce83d59893de022576c11147294731715f4dfae))
- Organize website pages and add sitemap. ([`21de68e7`](https://github.com/SebRoLENS/curvemole/commit/21de68e7998429d2d9ce7edbc166acb484c0f2e4))
- Publish reviewed website pages and sitemap from testing. ([`c81c5661`](https://github.com/SebRoLENS/curvemole/commit/c81c5661f196888b7060b59eac40a3cd676cce03))
- Publish tested website lint corrections from testing. ([`8f4ab605`](https://github.com/SebRoLENS/curvemole/commit/8f4ab605aa994d6aff53c958c7893fdf7e6007cd))
- Switch CurveMole website to cookie-free Cloudflare analytics. ([`f526eeca`](https://github.com/SebRoLENS/curvemole/commit/f526eeca201ff9fa8f7981fbdf73a933b37faca0))
- Document missing 1.1.0 stable changes from its published Git history. ([`bbc2e93c`](https://github.com/SebRoLENS/curvemole/commit/bbc2e93cee5339f201eb7a556042d09e20413dfd))
- Repair website history renderer and build dated stable archive safely. ([`94a41ff8`](https://github.com/SebRoLENS/curvemole/commit/94a41ff8e864b3fdffcf82d19038f70e8ea6276a))
- Document historical stable What’s New publication behavior. ([`d5c8b9f5`](https://github.com/SebRoLENS/curvemole/commit/d5c8b9f5d61a0ec881b7a582bb97f1a9e1f009d9))
- Repair website generator syntax and remove duplicated trailing content. ([`23b9f54b`](https://github.com/SebRoLENS/curvemole/commit/23b9f54b7e238b719b832b7564711f194aa1b883))
- Fix stable release staging of website citations. ([`ad1f16f2`](https://github.com/SebRoLENS/curvemole/commit/ad1f16f262b3ef91ee1a42b3cf9d9da7742ef8f8))

### Fixed

- Allow schema-3 YAML workflows to import folders and glob patterns, with recursive
  discovery, exclusions, natural ordering and reusable curve naming templates.
- Apply models to all curves or selected subsets, and prepare imported data with
  masks, fit ranges and reversible scalar/formula transformations.
- Validate nested workflow fields and reject misspelled keys and parameter names;
  retain schema 1/2 compatibility and reject new stages under older schemas.
- Preserve workflow custom formulas in saved projects and generated recipes,
  support per-spectrum column mappings and protect project outputs on request.
- Include the reviewed manual and standalone AI automation audits as beta downloads.

## [1.1.0] - 2026-10-28

### Added

- Add reversible **Stable** and **Beta** update channels with a visible installed-beta
  indicator. Switching back to Stable does not downgrade an installed beta.
  ([`90f7c2b6`](https://github.com/SebRoLENS/curvemole/commit/90f7c2b6dc5c1bc43eedd3c981686dc95d1a8d1e))
- Open files from the operating system in a single desktop instance and import
  multiple files through the batch mapping dialog.
  ([`ea3c4cde`](https://github.com/SebRoLENS/curvemole/commit/ea3c4cdef967b67697388d4170992f7bd3d46595))
- Add guided Calculator sections, selected-spectra operations, and a **Restore RAW
  data** control. Extend function initialization with Add/Delete/Move points,
  live previews, Undo support and coordinate-aware point selection.
  ([`56f33d11`](https://github.com/SebRoLENS/curvemole/commit/56f33d113f19bc82b9f45c6ea6c77ac3e38ccba3))
- Configure function options, initial parameters and bounds before adding a
  component to a model.
  ([`f3d9c4ba`](https://github.com/SebRoLENS/curvemole/commit/f3d9c4ba69310416f1d7c5d67347ab3d58e7992a))
- Add function point editing and workspace keyboard shortcuts, including more
  commands accessible with simple, context-aware keys.
  ([`dbc8a656`](https://github.com/SebRoLENS/curvemole/commit/dbc8a656fb81ef122601ca153bc00528cec7b2b1))

### Changed

- Reduce startup work and initial memory use with lazy scientific-backend imports,
  plugin loading after the first window paint, and reused plot items during
  Overlay and Waterfall redraws.
  ([`82494ca1`](https://github.com/SebRoLENS/curvemole/commit/82494ca18acf22a2fac87b393940f1e25b69c333))
- Improve the scientific task lifecycle and rendering architecture with explicit
  fit/render controllers, bounded worker queues, state restoration, and
  rate-limited rendering diagnostics.
  ([`6dfce6d5`](https://github.com/SebRoLENS/curvemole/commit/6dfce6d59749e52295ddad504b9cf316ecb228bf))
- Support explicit promotion of a tested beta snapshot to Stable, maintaining
  a separate release channel and stable source-version metadata.
  ([`b3f5e052`](https://github.com/SebRoLENS/curvemole/commit/b3f5e052840a47666c7bd9b57b52345e5b1447dd))

### Fixed

- Preserve peak shapes when editing function control points and reapply edited
  recorded background subtraction as a single reversible operation.
  ([`12ff4187`](https://github.com/SebRoLENS/curvemole/commit/12ff4187f3c1ddd0bfc42fca0f10957f03e7ac5a))
- Prevent shortcut collisions and stale saved assignments: reserve preferred
  bindings before restoring user choices, release keys from removed commands,
  and normalize shifted punctuation without intercepting text entry.
  ([`6f324f68`](https://github.com/SebRoLENS/curvemole/commit/6f324f68eb6cf3f09637724c9164d9615410c2d9),
  [`084f49ae`](https://github.com/SebRoLENS/curvemole/commit/084f49ae86b7918963a040c7607c8b722ca33438),
  [`b153f94c`](https://github.com/SebRoLENS/curvemole/commit/b153f94c6aff23adc9bdec0eeca49b058cb4081a))
- Prevent a Windows file-opening race by preserving the named-pipe connection
  until the forwarded file request receives its acknowledgement.
  ([`992ee78b`](https://github.com/SebRoLENS/curvemole/commit/992ee78b9095a95346b897b8c5e85eb3aa8080a4))
- Keep function-placement instructions readable at larger font sizes and avoid
  misplaced point gestures on small or high-DPI screens.
  ([`88397a75`](https://github.com/SebRoLENS/curvemole/commit/88397a75b79a192006d09b19e5041e3685e96f29))
- Address the 11 scientific audit findings: preserve convolution grids; validate
  grouped removals; restore analysis records after Undo; invalidate linked and
  global fits after model edits; maintain consistent covariance, metadata,
  point-editor links, bounds and workflow identities.
  ([`6dfce6d5`](https://github.com/SebRoLENS/curvemole/commit/6dfce6d59749e52295ddad504b9cf316ecb228bf))

## [1.0.1] - 2026-10-25

### Fixed

- Reduce startup work on all platforms by loading pandas only when needed for
  data import or export. Windows installations now keep their dependencies
  unpacked, avoiding extraction on every launch while retaining the installation
  path, shortcuts, settings and existing projects. Portable Windows downloads
  retain their single-executable format for compatibility with existing updaters.

### Known limitations

- A Windows portable executable named exactly `CurveMole.exe` may not reopen
  automatically after an in-app update. If it stays closed, double-click the
  executable to start the updated application; settings and projects are preserved.
  The installer and versioned portable filename passed the tested upgrade paths.

## [1.0.0] - 2026-10-23

### Changed

- Publish CurveMole 1.0.0 as the stable release. Align the manual, Quick Start,
  README and website with the current application and its stable status.
  Update notifications identify the available version and classify
  its first changed number as a bugfix, feature release or major update.
- Export a complete analysis bundle by default, including the spectra, function
  parameters and current-view figures also available as Quick export commands.
  Add a named destination subfolder and a detailed README while retaining export
  ownership checks. Give every curve its own styled Matplotlib PNG/SVG/PDF and a
  separate summary-PDF page. Replace the repetitive Python tidy table with keyed
  observation/component tables, curve metadata and a ready-to-run replot script.
- Group related bundle choices together and keep all figure exports adjacent.
  Separate PNG, SVG and PDF figures into format subfolders, including current-view
  figures. Start the export README with a readable file-and-folder contents table
  and retain the exact machine-readable inventory in `manifest.json`.

## [0.47.1] - 2026-10-22

## [0.47.0] - 2026-10-22

## [0.46.0] - 2026-10-21

### Changed

- Use global function roles for every model, including projects, model files and
  workflows saved by earlier previews. Remove saved ordered composition and its
  first-function restriction. Add/Subtract form the starting sum; Multiply,
  Divide and Convolve follow Calculation order, independent of list order.
  Recalculating an earlier ordered model can change its result; review the
  expression and refit after opening it.

### Fixed

- Explain and reject attempts to fix equality-linked parameters, including Lock
  all and parameter copying. Show Linked instead of a misleading fixed lock and
  require unlocking before adding an equality link, with the same rules in every
  project.

## [0.45.1] - 2026-10-21

### Fixed

- Size plot-style and autoscale selectors to their text and native font metrics,
  keeping long choices such as "Lines + points" fully visible.
- Show both cursor coordinates in full. Reserve space for scientific notation
  and wrap the controls on narrow plots or with enlarged fonts; keep detailed
  spectrum readings in the tooltip.

## [0.45.0] - 2026-10-21

### Changed

- Reduce resident memory by restoring uncertainty samples as compact NumPy arrays,
  retaining complete fit history in compressed records, and loading Matplotlib
  only when graphical exports need it. Keep numerical values and all historical fits.
- Store numerical results in binary NumPy payloads and stream history in project
  schema 3. Read legacy projects and preserve atomic saves, checksums and partial
  recovery while avoiding full-size JSON and array buffers during saving.
- Projects saved in schema 3 require CurveMole 0.44.0 or newer. Existing archives
  remain readable; saving and reopening them enables the smallest memory footprint.
- Render the worksheet through an on-demand table model instead of allocating a
  widget item for every data cell. Release hidden worksheet/notebook state when
  switching projects.
- Use lazy, isolated plugin snapshots and compact Undo states. Settings and active
  spectrum services avoid copying unrelated results, history and experimental data;
  Ruby pressure-monitor polling uses spectrum-only snapshots and pauses while hidden.

### Fixed

- Destroy completed one-shot dialogs and menus, release retired project/UI cycles
  on the GUI thread, clear paused-task state on project changes, and prevent a
  running calculation from applying results to a different project.
- Copy only the selected independent spectrum and covariance block when retaining
  a fit baseline, instead of copying the entire batch for every spectrum.
- Identify plotted components by spectrum and component together. Fix Overlay and
  Waterfall crashes, wrong-spectrum selection and misplaced labels when legacy or
  copied models reuse component identifiers.
- Release removed graphical objects during repeated manual-point/peak placement;
  preserve click handling for dense plot markers created by adaptive rendering.
- Close export figures and remove isolated temporary files on failed exports;
  reduce PDF raster memory without reducing pixel precision.
- Preserve plugin settings and replacement Undo after whole-project restoration,
  replace redrawn plugin layers instead of accumulating them, and release closed
  plugin result dialogs.
- Resolve native Undo/Redo targets by spectrum/function identity after a plugin
  restores the project graph. Preserve calculator, parameter, background, mask,
  manual-point and selection edits across repeated plugin Undo/Redo sequences.
- Preserve arbitrary metadata when excluding raw uncertainty samples, support
  escaped/reserved JSON keys and non-UTF-8 filenames, and recover intact spectra
  when compressed result/history members are damaged.
- Keep a plugin or API caller's Matplotlib backend and existing figures unchanged
  while exporting through isolated noninteractive canvases.

## [0.44.0] - 2026-10-21

### Added

- Add a short Python operator syntax reminder below the calculator formula field.
- Show an editable composition menu beside every model function. New models use
  global Add/Subtract/Multiply/Divide/Convolve roles independent of insertion order;
  Calculation order provides explicit per-function precedence with an expression
  preview and Undo/Redo. Older saved models retain their calculation until converted.
- Select individual source functions in Copy fit and Copy fit to next. Preserve
  composition and calculation order, validate links, and restore copied masks and
  ranges with the same Undo operation.
- Import files into an existing series or a new one. Stage an entire batch before
  appending, preserving existing spectra, notes and palette on cancellation/failure.

### Changed

- Restyle plot controls as two compact, responsive rows with light/dark palettes,
  aligned controls, Waterfall-only offsets and a one-line coordinate readout.
- Use schema 2 for projects, fit models and exported workflows to record global
  composition. Read schema 1 models and workflows with their original semantics.

## [0.43.1] - 2026-10-20

### Changed

- Label View options as display only, with explicit notices in its menu and preview
  banner that data are not modified and operations are not undone. Clarify preview
  presets, operation tooltips and controls for closing previews.
- Add a function selector inside Function details, synchronized with the toolbar selector.
  Browse all built-ins, formulas and loaded plugin functions before adding one;
  browsing does not insert components or restart graphical placement.
- Rename the complete insertion block to Functions. Keep Add function, the
  selector, initialization options and Function details together inside one
  titled frame, with both icon buttons matching the other toolbar icons in size.

### Added

- Restore insertion composition in the Functions group through the Add button's
  arrow: Add, Subtract, Multiply, Divide or Convolve, with the chosen symbol on
  the icon and a shared selection in Function details and the advanced Add dialog.
  Peak initialization follows the selected composition.
- Add All to Copy parameters, copying every source parameter with the selected
  fields in one undoable edit. Incompatible targets are skipped in full.

### Fixed

- Preserve the notebook icon beside spectra with descriptions. Keep uncertainty
  warning icons in the State column so both indicators remain visible and notes
  stay directly accessible after analysis updates and reopening a project.
- Synchronize stalled-worker lifecycle tests explicitly instead of releasing their
  simulated workers on timers that can expire during slow CI saves or closes.

## [0.43.0] - 2026-10-20

### Added

- Replace the Visual only toolbar button with a separate View options menu between
  background and mask controls. Preview original data, restore visually subtracted
  backgrounds, or exclude individual recorded operations. All-spectra scope groups
  operation types with counts and handles different processing histories without
  changing stored data, fit inputs, exports or Undo/Redo.

### Changed

- Make Quick Add peak initialization match the visible point option: checked uses
  centre/FWHM click-drag placement; unchecked inserts one automatically estimated
  peak per Add click, using the unmasked residual of the current model. Non-peak
  function behavior is retained, and changing the option never inserts a peak.
- Replace the toolbar Add component button with Function details for the selected
  Quick Add function: formula, parameter defaults and bounds, derived quantities,
  initialization guidance, formula copying and an explicit Add function button
  for advanced component setup. Quick Add uses the former peak-and-plus icon.

## [0.42.1] - 2026-10-20

### Fixed

- Use the folder selected in Plugin Manager when installing new catalog plugins.
  Reject empty paths and CurveMole's internal storage, and retain the confirmed
  destination throughout downloads even if the folder field changes.
- Render CurveMole and plugin manuals in an internal Markdown reader with search,
  zoom and local navigation. List active plugin manuals under Help > Plugin help.

## [0.42.0] - 2026-10-19

### Added

- Give all GUI plugins an owner-scoped main-graph service for non-mutating
  preview segments, clickable markers, interval highlights and measured-sample
  selection. Previews follow log axes, masks, background subtraction and Waterfall
  offsets; sessions expire when their spectrum or plugin becomes unavailable.
- Move Cosmic-ray removal 0.5.0 detection, preview and candidate review into the
  main graph. The panel keeps its controls and table, highlights selected
  candidates, and removes annotations when hidden. Scientific detection and
  correction logic remain entirely in the plugin; this version requires
  CurveMole 0.42.0 or later.

## [0.41.1] - 2026-10-19

### Added

- Add **Remove manually** beside Cosmic-ray removal's automatic/manual detection
  controls. It opens the native data-point editor in the main graph with Y movement
  selected, enabling direct dragging/deletion with Undo/Redo. Plugin version 0.4.0
  refreshes its preview after edits and disables the shortcut on older hosts.
- Expose native point editing to plugin panels through `edit_data_points`.

### Fixed

- Replace updated plugin files in their user-selected folder, asking for another
  folder if replacement is unavailable. Preserve the updated installation across
  disable/restart/re-enable and prevent an older scanned copy from overriding it.
  Roll back filesystem and registry changes together if installation fails.

## [0.41.0] - 2026-10-19

### Added

- Add **Data > Edit data points...** for selecting, dragging and deleting individual
  measured points directly in the graph, with X/Y/XY constraints, coordinate
  previews, Delete/Backspace and Done/Esc. Each completed gesture supports Undo/Redo
  and is stored as a reversible transformation. Deletion keeps errors, weights,
  masks and retained source columns aligned; originals remain available.

### Fixed

- Run cyclic garbage collection on the GUI thread to prevent Qt objects from
  being destroyed by background import and save workers, which can cause crashes
  or hangs on macOS.

## [0.40.0] - 2026-10-07

### Added

- Add an optional "as separated files" import mode for tables with more than two
  columns. Map a shared X, explicit repeated XY/XYY groups, or custom X/Y pairs
  to spectra named after their Y columns, with independent errors and confidence
  levels. Error selectors initially use the column(s) immediately to the right
  of Y; column names never infer the mapping.

### Changed

- Keep ordinary graphical imports on one active Y, retaining all source columns.

## [0.39.1] - 2026-10-07

### Changed

- Group the Quick Add launch button, function selector and options in one compact
  bordered toolbar control without increasing the height of neighboring buttons.
  Default Background and Initialize with points to off for every function, and
  remember only explicit Quick Add choices independently of the normal Add dialog.

## [0.39.0] - 2026-10-07

### Added

- Show Background and Initialize with points checkboxes below the Quick Add
  function selector, retaining the choices for each function and applying them
  to the next insertion. Finish Quick Add with right-click or Return/Enter,
  including point-based insertion when the required points are present.

## [0.38.2] - 2026-10-06

### Fixed

- Bound process-pool shutdown and drain remaining uncertainty progress messages
  so completed analyses cannot hang during worker teardown. Cancel unresponsive
  processes, and retire a nonresponding fit/analysis after five seconds of user
  cancellation, ignoring late callbacks and releasing the workspace safely.
- Release task busy state after worker exits and GUI callback failures, with a
  watchdog for missed completion notifications. Keep finalization below 100%.
- Run every fit mode and uncertainty analysis on detached inputs, allowing manual
  saves and autosaves during calculation without waiting for the task to finish.
- Populate a restored laboratory notebook tab immediately and rebind it when
  opening or creating a project, without requiring a close/reopen of the panel.
- Keep the analysis method, the parameter-header display choice and spectrum
  warning tags synchronized. Preserve a selected method without saved results
  rather than showing another method, including after project reopening.
- Open the project-wide uncertainty display choices directly from the
  Analysis - / + parameter-table heading, replacing the separate selector.
  Keep the active method checked and the analysis-panel link when no results exist.

## [0.38.1] - 2026-10-06

### Documentation

- Align the parameter-table and assessment references with the project-wide
  uncertainty selector and spectrum-level failed-replica warnings. Clarify the
  separate analysis/display methods, deletion scope, persistence, and troubleshooting.
- Describe profile parameters consistently with free and equality-linked states.

## [0.38.0] - 2026-10-06

### Changed

- Report failed resampling replicas once for the spectrum with failed/attempted
  and successful counts, instead of flagging every parameter. Retain independent
  parameter diagnostics, and show failure and stability-limit warnings together.
- Default resampling analyses to Adaptive and show an explicit fixed-count notice
  recommending stability checks. Highlight adaptive limits and replica timeouts
  in the results and spectrum list, using warning icons and amber status text.
- Move the saved uncertainty selector into Model and parameters beside its error
  column. Use one display method for every spectrum in the project, list methods
  available anywhere in it, and leave errors blank on spectra lacking the selected
  method. Automatically display a sole method and include recorded fit covariance
  confidence limits. When no analysis exists, offer a direct link to its panel.

### Added

- Delete the method selected in Uncertainty Analysis from all spectra, including
  recorded reports, sample arrays and timeout tags. Undo/redo restores or removes
  the analysis without modifying the spectra or fitted parameters.

## [0.37.2] - 2026-10-06

### Fixed

- Resolve fit-result types once before background serialization, avoiding repeated
  GUI import-hook calls while walking saved results and threaded coverage deadlocks.
- Reconnect legacy background subtraction history to an unambiguous builtin
  model function when reopening projects whose function IDs changed before the
  history-preservation fix. The recovery list and per-function status now agree.
- Explicitly label ambiguous historical associations instead of claiming
  "Not subtracted". Keep ambiguity across renumbering and save/reopen cycles,
  and record function types for new subtractions without changing saved data.

## [0.37.1] - 2026-10-06

### Fixed

- Restore legacy uncertainty reports and Monte Carlo display choices consistently
  after reopening a project. Saved results can also be viewed in read-only projects.
- Show outdated selected uncertainty intervals in Model and parameters as explicit
  recorded results around the earlier fit value; exports of current parameter
  errors continue to exclude outdated analyses.
- Preserve destination background subtraction identity and enabled state when
  copying a model between spectra. Copied and duplicated functions do not inherit
  another spectrum's subtraction status; reverting backgrounds updates the live
  model correctly after model replacement and project reopening.

## [0.37.0] - 2026-10-06

### Added

- Responsive manual Save, Save As and portable-copy writing on a dedicated worker,
  with a saving indicator, preserved edits made during writing, and safe deferred
  Close/Open transitions until the save outcome is known.
- Six valid autosave copies per project, with named and dated backup 1–6 entries,
  explicit original/recovery filenames in restore proposals, and individual or
  multiple-copy deletion in the recovery manager.
- Persistent unresolved recovery sessions, including normal exits without an
  explicit Save/Discard decision and repeated startup proposals after Decide later.
- A periodic recovery-copy count and startup cleanup advice at 50 copies and
  at 100, 150, 200…; warning bands persist across restarts and reset after cleanup
  below 50 copies. Damaged completed copies remain visible for manual cleanup.

### Fixed

- Prevent pending background saves from recreating explicitly deleted backups,
  preserve useful copies after failed or partial saves, and safely remove abandoned
  staging files belonging to processes that have exited.

## [0.36.3] - 2026-10-06

### Fixed

- Run autosave compression, writing, integrity validation and recovery rotation
  on a dedicated background thread, keeping large projects responsive.
- Capture coherent lightweight autosave snapshots without copying immutable
  original spectra or rendered arrays; coalesce overlapping requests and defer
  snapshots until fit workers finish updating the project.
- Invalidate pending backups on Save, Discard, recovery and close so background
  completion cannot recreate cleared copies or affect the wrong project.

## [0.36.2] - 2026-10-05

### Added

- Left double-click to frame all experimental points, right double-click to frame
  unmasked points, and right-drag to pan during normal spectrum navigation.

### Fixed

- Wrap plot display controls and coordinate readouts when dock resizing reduces
  the available width, including Windows font and display scaling.
- Preserve original axis units and use scientific notation for numeric labels
  that are too long for the available screen space, without adding SI prefixes.
- Keep cosmic-ray removal previews responsive with many loaded spectra by polling
  active-spectrum state and copying only spectra needed for detection.

## [0.36.1] - 2026-10-02

### Added

- Configurable per-replica timeout for Monte Carlo and bootstrap analyses (60 seconds
  by default), in fixed/adaptive modes and with one or multiple CPU processes.

### Fixed

- Stop unresponsive resampling workers when a replica exceeds its deadline, excluding
  queue waiting time; preserve fitted curves and completed uncertainty results.
- Show a persistent, method-specific failure tag after a replica timeout, clearing it
  when that analysis later succeeds.
- Discover draft releases correctly during packaging and retain current publication
  tools when building an existing release tag.

## [0.36.0] - 2026-10-02

### Added

- Experimental error bars in import previews and the graph, with a display toggle.
- Symmetric/asymmetric Y confidence-interval imports with configurable coverage
  (95% default), reversible propagation, project storage and table exports.
- An Advanced fit option to use or ignore imported errors/point weights; two-sided
  Gaussian weighting and Monte Carlo, plus standardized residual/block bootstrap.

### Fixed

- Coordinate GitHub workflows through one change plan; validate the prepared release
  on all supported systems before publishing complete, checksum-verified downloads.
- Keep development documentation separate from tagged release manuals, preserve
  release identity across retries, and serialize repository writes without cancelling
  queued releases. Reuse generated files and avoid duplicate CI and plugin publication.
- Check custom-formula multicore fitting and bootstrap from frozen desktop builds;
  bound packaging smoke tests and make DOI discovery incremental.

## [0.35.4] - 2026-10-02

### Added

- Optional adaptive Monte Carlo and bootstrap replica counts: configurable initial
  successes, batch size, endpoint tolerance, consecutive stable checks and maximum
  attempts. Save convergence status, actual counts and checkpoint history with results.

### Fixed

- Restore parallel uncertainty analysis for custom formulas in selected/all fitted
  spectra by reconstructing declarative function definitions in spawned workers.
- Apply the same custom-formula support to multicore independent fitting, avoiding
  a silent fallback to serial execution for the entire spectrum batch.
- Honor the uncertainty worker count for a single spectrum or joint global analysis.
- Make spectrum uncertainty-completion tags follow the currently selected analysis
  method, updating immediately when switching methods without discarding saved reports.

## [0.35.3] - 2026-10-02

### Fixed

- Mute unchecked spectrum names immediately, adapting to light and dark themes.
- Skip unchecked spectra during Up/Down navigation in the spectrum tree and plot,
  preserving their position when navigating from a manually selected hidden spectrum.

## [0.35.2] - 2026-10-02

### Fixed

- Recognize typed function/parameter names in advanced links, with or without
  `${...}`, and bind them to stable parameter identities using the selected source
  spectrum. Preserve existing Add references and copy scopes, and report unknown
  or ambiguous names explicitly.
- Export function parameters, fit-result rows and component trace columns in the
  displayed function order, using the current names after Reorder. Preserve the
  mathematical composition, fitted values and uncertainties.

## [0.35.1] - 2026-10-01

### Fixed

- When deleting the first enabled model function, let its surviving successor
  start the model with Add if it previously used multiplication, division or
  convolution. Explain the adjustment before deletion and restore the original
  composition with Undo.
- Roll back function deletion if it would leave dangling parameter links. Keep
  measured data and independent model curves visible when another model has an
  invalid parameter link.

### Changed

- After **Copy fit to next** successfully copies to the next spectrum in the series,
  open that spectrum automatically in the plot and parameter panel.

## [0.35.0] - 2026-10-01

### Added

- Build advanced parameter links by selecting a source function and parameter and
  clicking **Add** to insert readable references at the expression cursor. Combine
  several references with typed arithmetic; selecting another source preserves
  references already inserted and their individual copy behavior.
- Add **At least source**, **At most source**, and **Similar to source** quick
  relationships. Their source-dependent hard bounds update throughout fitting,
  combine with static bounds, and keep the target parameter free. Similarity accepts
  a positive absolute tolerance or a percentage between 0 and 100, exclusive, of
  the source's absolute value. Reject cyclic or infeasible constraints explicitly;
  cross-spectrum relations require all referenced spectra in a global fit.

### Changed

- Rename the default spectrum source to **Same spectrum as this parameter**, and
  group fixed spectrum choices under series headings in project order, using the
  shared spectrum selector style.
- Show the target parameter and the full relation explicitly in **Set link…**;
  advanced expressions are editable and quick relationship expressions are read-only.
- Report physical parameter covariance and marginal confidence intervals for dynamic
  constraints, including uncertainty from a moving source. Export current effective
  bounds separately from global limits and use global limits in uncertainty diagnostics.

### Documentation

- Explain the expression builder, relative and fixed reference copying, quick
  source-dependent bounds, tolerance units, and fitting requirements in the manual,
  Quick Start, and README.

## [0.34.0] - 2026-10-01

### Added

- Choose **This spectrum (follows copies)** (default) or **Specific spectrum**
  in Set link, with a readable source preview and an explanation of copy behavior.
  Save the choice with each parameter, edit it with Undo/Redo, and respect it when
  copying models or parameters and propagating sequential models.

### Fixed

- Fix the v0.33.1 **Reorder** regression: store the sorted function list as display
  order, leaving mathematical evaluation order, parameters, links and fitted state
  unchanged. Multiplication, division and convolution retain their fitted curves.
  Save and copy display order and restore it with Undo/Redo.
- Map local links to destination component IDs when copying without replacing
  model structure, and preserve the source parameter when switching spectrum choices.
- Hide **Last pause reason** after a sequential fit completes or is terminated,
  while retaining it during manual corrections of a paused sequence.

### Documentation

- Explain local and fixed spectrum sources with the two-Gaussian copy example
  in the manual and Quick Start; update README feature descriptions.

## [0.33.1] - 2026-09-30

### Fixed

- Make **Reorder** sort the actual function list by ascending X position (or the
  configured parameter), across function types, as well as renumber automatic names.
  Sort custom-named functions without renaming them, keep unsortable functions in
  place, preserve equal-value order, and support order-only changes with Undo/Redo.
- Mark fits modified when changing enabled function order in a model with
  multiplication, division or convolution; preserve fitted state for additive models.

### Documentation

- Update the manual, README and Reorder tooltips to describe list sorting.

## [0.33.0] - 2026-09-30

### Added

- Add **Select all** and **Select all except backgrounds** to Model & Parameters,
  including project-wide selection in **Show all functions**. Selecting rows
  preserves each function's enabled state.
- Explain function enable/disable and spectrum visibility checkboxes on hover.

### Fixed

- Keep the selected function's ordinal position when switching spectra through
  the tree, plot or series navigation. Select the last available function when
  the target model is shorter and clear the parameter table for an empty model.
- Update function selection and its current row together to avoid a transient
  parameter lookup error when selecting a single function from another spectrum.

### Documentation

- Align the user manual and README with current model controls, data import,
  fit workflows, extensions, exports and desktop update behavior.
- Regenerate the versioned LaTeX/PDF manual and application screenshots.

## Earlier development notes (through 0.32.1)

### Named functions and uncertainty assessments

- Add undoable arbitrary function names, retained across reopen, labels and exports.
- Share named confidence-interval tables and deterministic, explained diagnostics
  across covariance, Monte Carlo, both bootstrap methods and profile likelihood.
- Add per-parameter absolute precision targets; never classify precision by dividing
  by a coordinate-dependent fitted value. Preserve reports and export assessments.
- Default to 200 resampling replicas, preserve fit evaluation defaults, and expose
  profile grid size, scan limits and analysis confidence level.

### Fit audit and advanced configuration

- Keep automatic local least squares and linear loss as defaults; expose solver-specific
  controls, robust loss scale and Reset default without changing curve/model selection.
- Export every recorded optimizer/loss setting as optional CSV and in full HTML/JSON.
- Exclude unused disabled parameters from fitting while retaining transitive link dependencies.
- Fix masked block bootstrap, transformed resampling uncertainties, linked uncertainties at
  upper bounds, one-parameter profiles and copying values together with new bounds.
- Speed up point-mask transfer and block-bootstrap construction.
- Align manual/Quick Start with current navigation, splines, solvers and plugin updates;
  regenerate PDF/LaTeX and support both PDF document-ID string representations.

### Added

- Add native desktop integration: `.fitproj` Open With registration, Linux AppImage
  launcher migration, a per-user Windows installer, Start/menu icons, and macOS
  Finder/Launchpad document declarations.
- Keep portable Windows updates supported through a compact ZIP while offering a
  one-time, settings-preserving migration to the installed application.
- Open native tools, the laboratory notebook and plugin panels in one shared, persistent tabbed workspace.
- Browse the validated online plugin catalog inside Plugin Manager and download
  selected plugins into a user-chosen persistent folder with checksum verification.
- Add the `cosmic_ray_removal` community plugin with review-first modified-Z and
  repeated-spectrum detection, manual candidates, per-correction acceptance and
  an original/cleaned overlay.
- Let nonmodal plugin panels commit a validated, undoable full-spectrum Y
  replacement without exposing the main window.
- Check loaded plugins for validated community updates at startup and hourly, show
  version-aware status, and stage selected updates for the next application start.
- Give each plugin a persistent, distinct symbol and show its name when hovering over
  contributed menus, functions, solvers, workflows and plugin-manager entries.

### Fixed

- Ruby monitor 0.4.0 defaults to 296 K without confirmation, reports pressure with
  propagated 1σ fit uncertainty, and leaves its inverted band mask active for
  manual masking/unmasking. Fit the line outside the bands before inversion.
- Host plugin panels as dock widgets with an optional generic auto-show flag.
- Provide direct latest-validated plugin ZIP links in READMEs, backed by a separate
  rolling download release gated by the three-platform community checks.


### Added

- Add a nonmodal ruby monitor panel with a prominent sample-temperature field,
  Start/Stop, live pressure and runtime follow-newest control for manual editing.
- Recalculate ruby reports/CSV from the current manual fit, withholding pressure
  until refitting after mask/model edits; retain per-acquisition temperature.
- Add scoped plugin panel services for monitoring and undoable settings changes
  that preserve fitted states and spectrum selection.


### Fixed

- Preserve spectrum multi-selection, selected-only overlay/waterfall views and tree
  expansion/scroll position across masks, edits and undo/redo; suppress intermediate
  selection signals while rebuilding the spectrum tree.

- Clarify Advanced Calculator destinations versus formula inputs, require an explicit
  Insert click, show a live destination/expression summary, and label spectrum scope clearly.

### Added

- Opt-in File menu folder import with stable-file polling, filename substring
  filtering, asynchronous plugin processing, newest-spectrum display and undo.
- Calibrated one-dimensional WinSpec SPE 2.x import and headless import processor API.

- Advanced column formulas with named column insertion/destination dropdowns, retained
  import columns in projects, saved expressions and reversible transformation replay.
- Grouped multi-spectrum selection for every calculator operation, with atomic batches.
- Asynchronous spectrum preview inside the multi-file chooser, editable X/Y columns
  and transfer of per-file choices to the mapping dialog.
- Community plugin submission folder, TSV exporter example and cross-platform manifest,
  load/unload and functional validation, with a success-gated catalog artifact.

- Run existing YAML automations from a separate bottom toolbar, remember the file,
  and execute in an isolated process with completion/error reporting and stop control.
- Full-spectrum live import preview with cached parsing and shared adaptive rendering.

- Additive plugin API for exporters, importers, fit solvers, data commands, analyses,
  workflows, panels, plot layers and notification hooks, with marked contributions.
- File Plugin Manager with persistent installations, disable/remove controls,
  transactional loading and safe startup after abnormal termination.
- Plugin author manual, contracts and runnable examples.

### Improved

- Add Copy fit to next with the successor in the same series preselected.
- Default copy and fit target selectors to the active series, with one-click All
  series scope and theme-aware colored group headings. Sequential source choices
  follow the scope; hidden targets are excluded.
- Group all model functions by series and spectrum while preserving multi-selection.
- Guard note click handling during widget destruction.


### Fixed

- Keep three autosave copies per project and remove them on Save or explicit Discard.
- Offer grouped recoverable sessions only after abnormal exits or from the File menu,
  with Recover, Decide later, and Delete recovery copies controls.
- Track autosave revisions per project identity, retain distinct same-second
  copies, and preserve recovery when an Open or Save dialog is cancelled.

### Added

- Selected display scope with stable Shift-click ranges and Ctrl-click selections.
- Theme-aware colored series headers and clickable description icons; empty notes are removed.
- File > Recent projects, with up to ten recent files and a clear-list action.

- Laboratory notebook at the end of the toolbar: project notes and editable
  descriptions grouped by series, spectrum, and fit function. Descriptions remain
  available and marked as deleted when their original objects are removed.
- Add description in series, spectrum, and function context menus; notebook data
  is saved in .fitproj projects and exported directly or through Export analysis as TXT.
- One-click All series / Active series controls beside Display for Overlay and
  Waterfall, shared by rendering, masks, view ranges, and placement offsets.

### Fixed

- Remove selected now resolves spectra by ID instead of comparing NumPy arrays,
  so spectra with identical names can be removed and restored with Undo/Redo.

- Scale live fit progress to the configured evaluation budget, excluding numerical
  Jacobian probes; reach 100% at the exact limit, including non-multiples of 20.
- Aggregate sequential progress over all target budgets, credit early convergence
  in full, retain completed work on Continue, and avoid false completion on pause.
- Add a theme-adaptive Terminate sequential fit button beside Continue to discard
  a paused queue while retaining completed fits and manual model corrections.

- Keep a paused sequential queue available across manual Quick Fit and model edits;
  resume from the current corrected spectrum using the saved sequence settings.
- Resolve parameter edits and lock/unlock controls against the selected spectrum,
  rather than the first source sharing a sequentially propagated function ID.
- Keep Continue sequential fit visible throughout the pause, with a prominent
  theme-adaptive teal/mint button and correct enabled state after work and Undo/Redo.

- Open an explicit, prefilled name dialog from Rename series instead of starting
  an inline editor while the context menu still owns focus.

- Keep background workers alive until their thread exits, including when Abort
  cancels bootstrap uncertainty analysis. Retain the previous valid fit.
- Dispatch background progress, results, errors and cleanup through GUI-thread
  Qt slots, preventing crashes from wrapped callbacks updating widgets off-thread.

### Added

- Name the destination series in the import dialog, with numbered defaults shared
  with New series. Rename existing series by double-click, F2, or the context menu.

### Changed

- Adapt vector toolbar icons to the active palette, with brighter outlines and
  accents in dark mode, explicit disabled colours, and a grey active Mask state.
- Refresh screenshots as part of release preparation.

- Unify toolbar icons, add a dedicated Import data icon, and group Mask beside
  Fit and Quick Fit while keeping background controls together.
- Quick Fit now runs with default independent-fit settings on first use;
  subsequent runs reuse the last configured fit settings.

### Fixed

- Replace Mask/Unmask selectors with a graphical mode button, an Overlay/Waterfall
  scope prompt, right-drag masking and left-drag unmasking.
- Make completed and paused fits undoable/redoable; restore cancelled worker state.
  Keep at most 20 undo operations without duplicating experimental data arrays.
- Make the real desktop Quick Add Function action follow the adjacent full registry
  selector, including changes during placement, while preserving repeated peaks.

### Interface fixes awaiting release

- Allow any source functions to be excluded from sequential copying independently
  of pause monitoring. Preserve existing target functions during copying and keep
  target-local functions out of later propagation, including after resume.

- Require explicit Mask activation for all graphical masking and unmasking gestures.
- Keep Export analysis bundle in the File menu and remove its toolbar button.
- Add matching View all / View active toolbar icons and replace the system icons
  for visual background subtraction and background restoration.

### Fixed

- View all and initial plot bounds use full-resolution experimental data, not
  viewport-clipped render samples or extrapolated model functions.
- Added View active beside View all to frame unmasked experimental samples only.
- Unified plot context-menu, plot auto button, and View/Axes range commands.

### Documentation

- Aligned the README, Quick Start, plugin guide, changelog, and full user manual with
  the behavior available in CurveMole 0.17.0.
- Added a complete spline-background workflow covering visual-only stripping, real
  reversible subtraction, peak placement, fitting, and export.

## [0.17.0] - 2026-09-04

### Added

- Explicit semantic roles for custom peak parameters: centre, height or area, and
  FWHM, sigma, or HWHM.
- Role-aware graphical placement, automatic peak initialization, derived quantities,
  reusable function files, and project round trips.

### Changed

- Improved custom-peak amplitude initialization while retaining name-based
  compatibility for functions created before role metadata existed.

## [0.16.0] - 2026-09-04

### Added

- **Quick Add Function** selector containing every registered built-in, custom, and
  plugin function.
- Persistent `my_curvemole_functions` library loaded at startup, with one safe JSON
  definition per reusable formula.
- Function-aware automatic peak search with a selectable registered peak shape.

### Changed

- Quick Add remembers the last function and supports peaks, splines, backgrounds, and
  generic functions.

## [0.15.0] - 2026-09-04

### Changed

- Raised the default fit budget to 1,000 evaluations and enabled successful early
  convergence when parameter steps become negligible.
- Kept mouse-wheel zoom active throughout Quick Fit and graphical peak placement.

## [0.14.2] - 2026-09-04

### Fixed

- Restored the **Revert background** toolbar action and corrected its signal handling.

## [0.14.1] - 2026-09-04

### Fixed

- Made all per-spectrum export headers safe for whitespace-based parsers.

## [0.14.0] - 2026-09-04

### Added

- Live trial-model refresh every 20 evaluations while preserving the chosen viewport.
- One-file-per-spectrum numeric export for measured data, components, background,
  total fit, and residuals, with optional masking and background subtraction.

### Changed

- Kept wheel zoom interactive during Quick Fit and linked plot refreshes.

## [0.13.0] - 2026-09-04

### Added

- Content-aware import of valid numeric text tables regardless of file extension.
- Automatic detection and manual control of leading metadata rows to ignore.

### Changed

- Preserved decimal-comma, header, delimiter, drag-and-drop, and batch-import behavior
  for arbitrary text-file suffixes.

## [0.12.5] - 2026-09-03

### Fixed

- Completed Windows standalone self-replacement using PowerShell-compatible SHA-256
  verification, stale-file cleanup, restart, and failure logging.

## [0.12.4] - 2026-09-03

### Added

- Live previews and draggable controls for manual function placement.

### Fixed

- Clarified and corrected the parameter-copy workflow.
- Preserved Quick Fit zoom and sorted multi-file imports numerically.

## [0.12.3] - 2026-09-03

### Fixed

- Corrected finalization of Windows self-updates.

## [0.12.2] - 2026-09-03

### Fixed

- Made toolbar Undo visibly restore background-subtracted data even when the
  visual-only background preview remains enabled.

## [0.12.1] - 2026-09-03

### Fixed

- Corrected current/all-spectrum background subtraction, state restoration, and
  prevention of double-counted background functions.

## [0.12.0] - 2026-09-03

### Added

- Configurable sequential propagation of bounds, fixed state, links, background tags,
  enabled state, composition, and grouping.
- Per-function exclusions from the sequential parameter-jump pause trigger.
- Visual-only background-subtracted display and Up/Down spectrum navigation from the
  focused plot.

### Changed

- Displayed peak functions on top of their fitted background in normal view while
  keeping the background-subtracted view non-destructive.

## [0.11.2] - 2026-09-02

### Changed

- Replaced implicit parameter-copy targeting with an explicit source summary and
  project-wide destination checklist.

## [0.11.1] - 2026-09-02

### Fixed

- Added a persistent status-bar button for resuming a paused sequential fit.

## [0.11.0] - 2026-09-02

### Added

- Continuous Quick Peak placement and generalized click-drag initialization for
  registered peak functions.
- Project-wide model-function view with multi-selection and undoable batch actions.
- Undoable parameter copying across selected compatible functions.
- Propagating sequential fitting from an approved source spectrum, with residual and
  parameter-change safeguards and durable pause/resume.

## [0.10.2] - 2026-09-02

### Fixed

- Kept masked samples visible as lightweight grey traces without defeating adaptive
  rendering performance.

## [0.10.1] - 2026-09-02

### Fixed

- Removed a masked-data rendering performance regression.

## [0.10.0] - 2026-09-02

### Added

- Adaptive peak-preserving rendering and view clipping for dense Overlay and
  Waterfall plots without reducing data used for fitting or export.

## [0.9.4] - 2026-09-02

### Added

- Initial adaptive-rendering implementation; the feature release was republished with
  the intended minor version as 0.10.0.

## [0.9.3] - 2026-09-02

### Fixed

- Preserved the plot viewport across refreshes instead of resetting user zoom.

## [0.9.2] - 2026-09-02

### Fixed

- Restored the version badge as a permanent status-bar control.

## [0.9.1] - 2026-09-02

### Fixed

- Applied successful fit results reliably to the project and display.
- Improved version-badge visibility and string fit-mode compatibility.

## [0.9.0] - 2026-09-02

### Added

- Startup and hourly GitHub release checks with a semantic-version status badge and
  one notification per available release.
- In-app verified self-update for supported Linux AppImage and Windows standalone
  packages, including replacement and removal of older executables.

## [0.8.5] - 2026-08-27

### Added

- GitHub artifact attestation for Linux AppImage releases.

### Changed

- Improved download and platform-security guidance.

## [0.8.4] - 2026-08-27

### Fixed

- Bundled every toolbar icon in frozen desktop packages.

## [0.8.3] - 2026-08-27

### Added

- Reproducible application-generated README screenshots for normal, Overlay,
  Waterfall, and dark-mode views.

## [0.8.2] - 2026-08-27

### Changed

- Improved quick-toolbar icon legibility.

## [0.8.1] - 2026-08-27

### Changed

- Replaced quick-toolbar text labels with compact icons and tooltips.

## [0.8.0] - 2026-08-27

### Added

- Undoable creation, renaming, merging, movement, and stable reordering of series and
  spectra without invalidating fit results.

## [0.7.0] - 2026-08-27

### Added

- Per-spectrum colours and non-red series palettes persisted in projects.

### Fixed

- Applied and redrew completed fit parameters immediately; reserved red for the model
  sum.

## [0.6.0] - 2026-08-27

### Added

- Undoable removal of selected curves.
- Systematic component names and optional peak labels on the plot.

## [0.5.0] - 2026-08-27

### Added

- Selective analysis-bundle export with fit results as the only default output,
  optional reports/data/models, and collision-safe ownership tracking.
- Automated versioned Markdown-to-LaTeX/PDF manual generation and release attachment.

## [0.4.0] - 2026-08-27

### Changed

- Unified peaks, backgrounds, and generic formulas in one function registry.
- Made background a component property and improved spline placement/navigation.

## [0.3.0] - 2026-08-27

### Added

- Reversible subtraction of marked model backgrounds, including all-spectrum use.
- Point-by-point spline background controls and parameter lock/unlock actions.

## [0.2.4] - 2026-08-27

### Changed

- Improved bulk selection, graphical parameter linking, update checks, README
  discoverability, and repository metadata.

## [0.2.3] - 2026-08-27

### Fixed

- Corrected release metadata after the GUI action/workflow repair.

## [0.2.2] - 2026-08-27

### Fixed

- Repaired GUI actions, quick tools, and release-update checks.

## [0.2.1] - 2026-08-26

### Fixed

- Allowed additional startup time for frozen desktop smoke tests.

## [0.2.0] - 2026-08-26

### Added

- Click-drag placement of initial peak centre and FWHM.
- Point-by-point cubic-spline background placement with a live preview.
- Direct interval masking by right-dragging the graph.

### Fixed

- Recursive component-panel refresh that crashed when a model component was selected.
- Quick Start, update, and issue links launched from the Linux AppImage now use the
  host desktop libraries instead of the bundled Qt/C++ runtime.

## [0.1.1] - 2026-08-26

### Fixed

- Export-manifest path handling is portable between Windows, Linux, and macOS.
- Windows frozen-application smoke testing now waits for the GUI process correctly.

## [0.1.0] - 2026-08-26

### Added

- Initial scientific data, model, fitting, uncertainty, project, and export engine.
- Initial single-window Qt desktop application.
- Python API, command-line interface, YAML workflows, and extension registry.
- Cross-platform test and packaging workflows.
