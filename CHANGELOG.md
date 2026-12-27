# Changelog


All notable changes follow Keep a Changelog and Semantic Versioning.

## [Unreleased]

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

<!-- BEGIN AUTOMATED CHANGES: do not edit inside this block -->
### Documentation

- fix(website): expect localized pages in sitemap test. ([`5fb2931d`](https://github.com/SebRoLENS/curvemole/commit/5fb2931d4d37991d5fac512b997ead28b3db0c48))
- fix(website): let the sitemap test run on an already assembled snapshot. ([`6d4eec27`](https://github.com/SebRoLENS/curvemole/commit/6d4eec2738d24835bc2b327bcb29e1cd46268fe1))
<!-- END AUTOMATED CHANGES -->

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
