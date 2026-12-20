# Published beta history

Generated from beta tags and the GitHub release catalog (when available). Beta run numbers may have gaps. Each section describes changes between consecutive published betas, or since the previous stable release. The cumulative stable-cycle history is in `CHANGELOG.md`.

## [1.7.0-beta.233](https://github.com/SebRoLENS/curvemole/releases/tag/v1.7.0-beta.233) — published 2026-12-20

Changes since `v1.7.0-beta.217` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.7.0-beta.217...v1.7.0-beta.233)).

### Changed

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

- docs: add Weblate translation badge. ([`531f8495`](https://github.com/SebRoLENS/curvemole/commit/531f8495494bce378337feb19f1e8c754b3f217c))
- feat(website): add Weblate translation setup. ([`9b46eb58`](https://github.com/SebRoLENS/curvemole/commit/9b46eb587c410f5055d9c18c13f3dc6542541bd9))
- fix(website): satisfy lint for localization script. ([`0e54d1d7`](https://github.com/SebRoLENS/curvemole/commit/0e54d1d79397a0006e4c385decb31c08ecddfebf))
- feat(website): auto-select visitor language. ([`49d86076`](https://github.com/SebRoLENS/curvemole/commit/49d86076bc45c716b9ab9c7a34240d1a63912863))
- refactor(website): make language selection registry-driven. ([`6fc8e2c1`](https://github.com/SebRoLENS/curvemole/commit/6fc8e2c18f18680a5d2f6f8ef928b36d2c75acd1))
- fix(i18n): allow translated website catalogs (#157). ([`f2429c9f`](https://github.com/SebRoLENS/curvemole/commit/f2429c9f3cd58d7d1f10c26a5ebb4c3a1c6b2487))
- fix(website): ship the language script with release-news publication (#161). ([`d33c0f11`](https://github.com/SebRoLENS/curvemole/commit/d33c0f1160240fb8ea64cf17b711dda4d2af8aa3))
- fix(l10n): review all translations, localize website script text (#165). ([`9723ddef`](https://github.com/SebRoLENS/curvemole/commit/9723ddef088698e3b33849f39ad13c5650b934f3))

## [1.7.0-beta.217](https://github.com/SebRoLENS/curvemole/releases/tag/v1.7.0-beta.217) — published 2026-12-20

Changes since `v1.7.0-beta.212` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.7.0-beta.212...v1.7.0-beta.217)).

### Changed

- Show the worked-example figures on the homepage without a click. ([`af2215db`](https://github.com/SebRoLENS/curvemole/commit/af2215dba682fe5d14fb4dd10954ac1b1111a0de))
- Typeset chi-squared in the example legends with samplot math text. ([`974dd86f`](https://github.com/SebRoLENS/curvemole/commit/974dd86f6d4c8516823f0a2a39450230b8ec0cbc))
- Make remaining interface strings translatable and add plugin catalogs tooling. ([`f60f7877`](https://github.com/SebRoLENS/curvemole/commit/f60f7877578f8d7f533b2a4795612e38e16fa2b9))
- Make the main developer's plugins translatable on Weblate. ([`f036d8c3`](https://github.com/SebRoLENS/curvemole/commit/f036d8c396db8b6db6e10a7dc707e05c66b9646d))

### Documentation

- Draw the website's worked-example figures with samplot. ([`c258124e`](https://github.com/SebRoLENS/curvemole/commit/c258124ec4ba521fe2ff5190ea7cc6f5ee20f595))
- Draw the website examples in samplot's own style. ([`1503a124`](https://github.com/SebRoLENS/curvemole/commit/1503a124e2d87f8431baaedb5323d450b4e5a0a0))

## [1.7.0-beta.212](https://github.com/SebRoLENS/curvemole/releases/tag/v1.7.0-beta.212) — published 2026-12-17

Changes since `v1.7.0-beta.211` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.7.0-beta.211...v1.7.0-beta.212)).

### Changed

- Invite translators to CurveMole on Weblate. ([`73d8c4d5`](https://github.com/SebRoLENS/curvemole/commit/73d8c4d5de15cce58d61e42eae9a5807e0538ad0))
- Export one table with the fit statistics of every spectrum. ([`26b7eaab`](https://github.com/SebRoLENS/curvemole/commit/26b7eaab732bac3e5cfdade14801e108d3a320bf))
- Compare the fit statistics of all spectra in a Fit statistics view. ([`52cc0d65`](https://github.com/SebRoLENS/curvemole/commit/52cc0d651a6dafa23082afdb75b387ea1c0f9670))

## [1.7.0-beta.211](https://github.com/SebRoLENS/curvemole/releases/tag/v1.7.0-beta.211) — published 2026-12-16

Changes since `v1.4.4-beta.198` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.4.4-beta.198...v1.7.0-beta.211)).

### Changed

- Make SPE Manager work with the stable CurveMole importer [publish plugin: spe_manager]. ([`559bd1cf`](https://github.com/SebRoLENS/curvemole/commit/559bd1cffcbb47fbcea833d708ddea5fe6efc5ec))
- Raise plugin API to 1.3 and let the community validator accept API minors. ([`c613b139`](https://github.com/SebRoLENS/curvemole/commit/c613b1391e010a2b6c60c5da7d16fdcc712902cb))
- Disable SPE Manager loading on CurveMole versions without the import service [publish plugin: spe_manager]. ([`f3bf3c02`](https://github.com/SebRoLENS/curvemole/commit/f3bf3c0290cbdafac1e7bb41e4f7bee488c282c9))
- Let plugins set the X axis label and unit per imported file. ([`e5a8609a`](https://github.com/SebRoLENS/curvemole/commit/e5a8609aec4fb2afdbdb4079b65291657379009c))
- SPE Manager 1.2: laser per spectrum, display-only unit switch, export units and layouts [publish plugin: spe_manager]. ([`8ee823a7`](https://github.com/SebRoLENS/curvemole/commit/8ee823a7b9d2b9eff755a6c2391067028ac3448e))
- SPE Manager 1.3.0: export options for Convert, compact panel, automatic exporter. ([`44480b81`](https://github.com/SebRoLENS/curvemole/commit/44480b81401cd7b7318ef9d658d04199dd6af938))
- Target CurveMole 1.5.0 for the next stable release. ([`7841212c`](https://github.com/SebRoLENS/curvemole/commit/7841212c0594a1736a15f87b7765a3a74e938f61))
- Make analysis exports machine-readable with a data package, HDF5 and plot-ready traces. ([`545f0e3a`](https://github.com/SebRoLENS/curvemole/commit/545f0e3ad04b081172e4aabb3c8eebc9d40c8805))
- Choose export items and delimiter on the command line and run CLI commands from the desktop app. ([`62e2fda8`](https://github.com/SebRoLENS/curvemole/commit/62e2fda86fe8a562879cdb43ea4dbf77cc84f279))
- Load analysis exports with pandas alone through curvemole.bundle_reader. ([`674c4c01`](https://github.com/SebRoLENS/curvemole/commit/674c4c01787881a879b806fda9b2fa38f98185c2))
- Compare exported analysis errors numerically after exact number formatting. ([`947709e4`](https://github.com/SebRoLENS/curvemole/commit/947709e413916ea63519a33a34705c06b03141dd))
- Give slower Windows runners time to finish the test suite. ([`0eba2d95`](https://github.com/SebRoLENS/curvemole/commit/0eba2d9586d1db6641bf4b92c4fc0be07b329df1))
- Retry Ubuntu package index downloads in CI before falling back to a mirror. ([`75e607eb`](https://github.com/SebRoLENS/curvemole/commit/75e607ebfdc568e4208747276cd1f649bf810c44))
- Read exported spectrum tables as UTF-8 in tests on Windows. ([`28725b6e`](https://github.com/SebRoLENS/curvemole/commit/28725b6e2a10029bfda188b0dfbe3c35a336d60f))
- Target CurveMole 1.7.0 for the plugin permission release. ([`4541873e`](https://github.com/SebRoLENS/curvemole/commit/4541873e6e053eedacf568327aed82bcf4e01d03))
- Restrict plugins to the system access declared in their manifest. ([`4e156d7d`](https://github.com/SebRoLENS/curvemole/commit/4e156d7dc0621ec7a45669298f12e4d1bda17927))
- Declare the system access of the bundled and community plugins. ([`c08f09fc`](https://github.com/SebRoLENS/curvemole/commit/c08f09fc23230aa52e0ab2fdbc52e7f8ceba0b62))

### Fixed

- Fix Excel workbooks that openpyxl and pandas could not open. ([`b823c63a`](https://github.com/SebRoLENS/curvemole/commit/b823c63a78717cd809865aa99302c8f183ff82f9))

### Documentation

- Document export schema 3 and target CurveMole 1.6.0. ([`e2997b97`](https://github.com/SebRoLENS/curvemole/commit/e2997b979af9d1305e8a2bdaf37fee2db3753f6c))
- Document the plugin trust model, permissions and evaluated isolation options. ([`0df2af6d`](https://github.com/SebRoLENS/curvemole/commit/0df2af6d353006918056d9fefce7513b1607e1ee))

## [1.4.4-beta.198](https://github.com/SebRoLENS/curvemole/releases/tag/v1.4.4-beta.198) — published 2026-12-05

Changes since `v1.4.4-beta.196` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.4.4-beta.196...v1.4.4-beta.198)).

### Added

- Add SPE Manager plugin. ([`4381442e`](https://github.com/SebRoLENS/curvemole/commit/4381442e4af101c1484b34b92bee2362a0565758))

### Changed

- Plugins can import files, convert X and share monitored folders. ([`cc7bcf60`](https://github.com/SebRoLENS/curvemole/commit/cc7bcf60b531f7f6f0cf6de60e9519bc49dab156))
- Make the multi-session import test self-contained. ([`c8bb4e86`](https://github.com/SebRoLENS/curvemole/commit/c8bb4e86b15c58043fb8ea3eb51ef747b052ce85))

## [1.4.4-beta.196](https://github.com/SebRoLENS/curvemole/releases/tag/v1.4.4-beta.196) — published 2026-12-04

Changes since `v1.4.3-beta.194` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.4.3-beta.194...v1.4.4-beta.196)).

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

### Documentation

- Document model candidates and the model comparison in the manual. ([`02e53778`](https://github.com/SebRoLENS/curvemole/commit/02e53778680e65333d0c12b09f8bf337ad09e840))
- Document every automatic background algorithm in the manual and the workflow reference. ([`404f3394`](https://github.com/SebRoLENS/curvemole/commit/404f339465912fe4eb102db0629d1844457387c4))
- Document fitting with X uncertainties. ([`7464c366`](https://github.com/SebRoLENS/curvemole/commit/7464c366152c5e168110d00ce16d699fdf9dbb88))
- Document the reorganised Spectrum calculator, new pre-processing operations and workflow steps. ([`ecf4b3a1`](https://github.com/SebRoLENS/curvemole/commit/ecf4b3a110065f43aa8e69fca2c4b4cbdfdfb659))

## [1.4.3-beta.194](https://github.com/SebRoLENS/curvemole/releases/tag/v1.4.3-beta.194) — published 2026-11-30

Changes since `v1.4.3-beta.193` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.4.3-beta.193...v1.4.3-beta.194)).

### Changed

- Install uv without a cache in jobs that build an arbitrary ref. ([`f8eb38d4`](https://github.com/SebRoLENS/curvemole/commit/f8eb38d45f36b10dcb88880f958f8b7eec796a07))

## [1.4.3-beta.193](https://github.com/SebRoLENS/curvemole/releases/tag/v1.4.3-beta.193) — published 2026-11-30

Changes since `v1.4.3-beta.192` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.4.3-beta.192...v1.4.3-beta.193)).

### Changed

- Disable uv cache in jobs that build an arbitrary ref. ([`4baeb33c`](https://github.com/SebRoLENS/curvemole/commit/4baeb33cf9eb5eebd21ad826654aa4051a0538ab))

## [1.4.3-beta.192](https://github.com/SebRoLENS/curvemole/releases/tag/v1.4.3-beta.192) — published 2026-11-30

Changes since `v1.4.3-beta.191` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.4.3-beta.191...v1.4.3-beta.192)).

### Changed

- Read promoted documents as UTF-8 and route plugin PRs to testing in the manual. ([`85dbfa3d`](https://github.com/SebRoLENS/curvemole/commit/85dbfa3da534d19ce2038141d76c9a2f518fd1c6))
- Align main's Fityk importer with the published 1.0.3 catalog entry. ([`613a8b52`](https://github.com/SebRoLENS/curvemole/commit/613a8b526cb3d50ecef5100005aea0f80bd133ec))

### Documentation

- docs: add AI plugin API audit and link it from README and manual. ([`cad8a6ae`](https://github.com/SebRoLENS/curvemole/commit/cad8a6ae3a7bc3339a7477ee9eb4cebfa8072b33))
- docs: link the AI plugin API audit from the website. ([`3f2bb080`](https://github.com/SebRoLENS/curvemole/commit/3f2bb080bd9c4587396568b0e9d800e825db96fe))
- docs: correct and refresh the AI Python and YAML automation audits. ([`6ef77d69`](https://github.com/SebRoLENS/curvemole/commit/6ef77d690c447c03ca8f0b065f5ee0e454a2c54d))

## [1.4.3-beta.191](https://github.com/SebRoLENS/curvemole/releases/tag/v1.4.3-beta.191) — published 2026-11-27

Changes since `v1.4.3-beta.190` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.4.3-beta.190...v1.4.3-beta.191)).

### Changed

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

### Fixed

- Fix intermittent GUI test crashes caused by timers firing after their window closed. ([`d65f99b6`](https://github.com/SebRoLENS/curvemole/commit/d65f99b6f58cac9f4a942a148e47745d1d3893cf))

## [1.4.3-beta.190](https://github.com/SebRoLENS/curvemole/releases/tag/v1.4.3-beta.190) — published 2026-11-27

Changes since `v1.4.3-beta.179` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.4.3-beta.179...v1.4.3-beta.190)).

### Added

- Add Vertical markers community plugin. ([`de64ae52`](https://github.com/SebRoLENS/curvemole/commit/de64ae52d87539fdf26e8ea72b6974c8b76091d4))

### Changed

- Read promoted documents as UTF-8 and route plugin PRs to testing in the manual. ([`63968ea1`](https://github.com/SebRoLENS/curvemole/commit/63968ea156ffb40f0d6f721c2512cb218b7a8c9d))
- Address review of Vertical markers plugin. ([`177b93be`](https://github.com/SebRoLENS/curvemole/commit/177b93be27f1c38be61f30b1ebc5b2327d7d719f))
- Speed up parallel fits, Jacobians, plot redraws, imports and project saving. ([`057ec560`](https://github.com/SebRoLENS/curvemole/commit/057ec5601485da4a3e045aae786684abc83241f7))
- Make CLI exit codes, JSON and workflow validation dependable. ([`8d579596`](https://github.com/SebRoLENS/curvemole/commit/8d5795960bf3a0bc22aca7604a01b3a04795a07d))
- Keep residuals readable, fit windows to the screen and use standard shortcuts. ([`1ce5de94`](https://github.com/SebRoLENS/curvemole/commit/1ce5de948dba709e633851b774344ba3fefc70e1))
- Move custom peak roles into the core and remove shadowed GUI code. ([`da1f10a3`](https://github.com/SebRoLENS/curvemole/commit/da1f10a3a87dc6e39962821a118f4b087dd51fd1))
- Isolate worker registries, guard plugin state and break the plot import cycle. ([`ef9dc958`](https://github.com/SebRoLENS/curvemole/commit/ef9dc958ce539dc31c9bb905bf008b605ba690b1))

### Fixed

- Fix collapsing block-bootstrap uncertainties, Monte Carlo noise scale and area normalisation. ([`5ace268d`](https://github.com/SebRoLENS/curvemole/commit/5ace268db46d6afc8954a96a182a257778512ed1))
- Fix edits during running fits, undo scope, saved infinite bounds, mask copies and CSV imports. ([`c990fa67`](https://github.com/SebRoLENS/curvemole/commit/c990fa67d2c5cf08310c2c504c2bfbb853c2ea15))

### Documentation

- docs: add AI plugin API audit and link it from README and manual. ([`4d8410a8`](https://github.com/SebRoLENS/curvemole/commit/4d8410a8d6e5373ee328a1b3f76042db29642762))
- docs: link the AI plugin API audit from the website. ([`b3b2c6de`](https://github.com/SebRoLENS/curvemole/commit/b3b2c6de203d59b33568f7800610048d25ce8ee4))
- docs: correct and refresh the AI Python and YAML automation audits. ([`cdc84f9b`](https://github.com/SebRoLENS/curvemole/commit/cdc84f9b6deaff97334cfa32c4b114eb32c53860))
- docs: add ruff lint guidance to the AI plugin audit. ([`3ee5cb1b`](https://github.com/SebRoLENS/curvemole/commit/3ee5cb1bab0c792fc71c4b8ac6907a57c896631b))

## [1.4.3-beta.179](https://github.com/SebRoLENS/curvemole/releases/tag/v1.4.3-beta.179) — published 2026-11-26

Changes since `v1.4.0-beta.163` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.4.0-beta.163...v1.4.3-beta.179)).

### Added

- Add optional fit, background and scale uncertainty to ruby pressure. ([`34c767a8`](https://github.com/SebRoLENS/curvemole/commit/34c767a8500ecbd29a2f5b4b87fd19635ee2c89b))

### Changed

- Set Ruby fluorescence plugin version to 1.0.0. ([`0f3dac2c`](https://github.com/SebRoLENS/curvemole/commit/0f3dac2c27623eca0a2959c35a4a2d51f09d9460))
- Set Cosmic Ray Removal plugin version to 1.0.0. ([`b9c65b0c`](https://github.com/SebRoLENS/curvemole/commit/b9c65b0c57c1ac01bb343e67971b0882b567d907))
- Credit MAtti0201 for the community TSV exporter. ([`6f5c56f8`](https://github.com/SebRoLENS/curvemole/commit/6f5c56f8602fc3ec111b52978e7dcce6adfefd82))
- Check plugin contributor identity and trust official developer downloads. ([`b5497bfb`](https://github.com/SebRoLENS/curvemole/commit/b5497bfbacf2fa7ce96380cc728a93c0a017375d))
- Offer conditional and joint uncertainty analysis after background subtraction. ([`76ac31ff`](https://github.com/SebRoLENS/curvemole/commit/76ac31ff22c66980606aa6cfd85924d90e76f981))
- Show background uncertainty intervals in the model panel. ([`930916d2`](https://github.com/SebRoLENS/curvemole/commit/930916d2e62ef09eaf7f8b59e198733896d0bfcb))
- Verify the background uncertainty dialog on macOS. ([`088c29c3`](https://github.com/SebRoLENS/curvemole/commit/088c29c3091eee16fca8daa73893e21858d60c14))
- Use detector pixels for block bootstrap on calibrated SPE spectra. ([`8a2971fd`](https://github.com/SebRoLENS/curvemole/commit/8a2971fd01987cb7a82c84d0dab1132b6f9dd330))
- Recalculate ruby pressure when full uncertainty is toggled. ([`2c0599cf`](https://github.com/SebRoLENS/curvemole/commit/2c0599cfa1cc4ec0e453dcdb2525b8d4c8c3c70e))
- Import calibrated LightField SPE 3.0 spectra. ([`8782de9a`](https://github.com/SebRoLENS/curvemole/commit/8782de9a072f4b2a7e4ffcfba7fd89949723b691))
- Configure Ruby pressure uncertainty and show pressure during bootstrap. ([`10fc7acf`](https://github.com/SebRoLENS/curvemole/commit/10fc7acfc27b9d66b787ff5b9c79a946be724daa))
- Publish plugin fixes independently from CurveMole releases [publish plugin: ruby_fluo_pressure_monitor]. ([`01ec16b0`](https://github.com/SebRoLENS/curvemole/commit/01ec16b0fa509feef69d1ed367640bc61d1cb576))
- Keep the SPE 3.0 manual and automation references in sync. ([`e561495f`](https://github.com/SebRoLENS/curvemole/commit/e561495f06f37113b07c118468283b459d8f4ff6))
- Show full spectra, masks and fitted peaks in the Fityk importer [publish plugin: fityk_importer]. ([`fae7789c`](https://github.com/SebRoLENS/curvemole/commit/fae7789cda268c53a23dcde1894577b4e7422a61))
- Find weak peaks and estimate peak heights above the local background. ([`00a63e44`](https://github.com/SebRoLENS/curvemole/commit/00a63e44a35786ddeddc61fe796f79bc71e62189))
- Warn when imported files contain non-numeric values. ([`fa52386e`](https://github.com/SebRoLENS/curvemole/commit/fa52386e1787e3de22aaa3201507655f94c5504f))
- Remove unused and shadowed code. ([`40b73a3e`](https://github.com/SebRoLENS/curvemole/commit/40b73a3e1d75d936b1c3fe8bf4b521c012bb4fd1))
- Compare dropped paths independently of the Windows separator. ([`a7d22c09`](https://github.com/SebRoLENS/curvemole/commit/a7d22c09a09b21047e599bca7ec8cec35f22a5eb))

### Fixed

- Preserve queued testing builds across successive pushes. ([`1bd63b7f`](https://github.com/SebRoLENS/curvemole/commit/1bd63b7f62b7ce2acef99fde5e5e340605920755))
- Preserve known Y rescaling in joint background uncertainty fits. ([`3588d287`](https://github.com/SebRoLENS/curvemole/commit/3588d287445c8cc469d077ff15ee8141833a428d))
- Correct bootstrap uncertainty for fits with few data points. ([`90247575`](https://github.com/SebRoLENS/curvemole/commit/9024757539c41aaf3d44d167f2644d7731cf18e9))
- Harden and speed up GitHub workflows. ([`e0ebe068`](https://github.com/SebRoLENS/curvemole/commit/e0ebe06801eecd36f42e2788b1041bad65b32213))

### Documentation

- Explain the Differential Evolution search limits in Fit settings. ([`ce62b8f1`](https://github.com/SebRoLENS/curvemole/commit/ce62b8f1621f9e86643dd289d60d29144891f4d3))

## [1.4.0-beta.163](https://github.com/SebRoLENS/curvemole/releases/tag/v1.4.0-beta.163) — published 2026-11-23

Changes since `v1.3.3-beta.162` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.3.3-beta.162...v1.4.0-beta.163)).

### Changed

- Let import processors declare their own series destinations. ([`ff5d1bc0`](https://github.com/SebRoLENS/curvemole/commit/ff5d1bc093bb582b8cbe994932f15b60cbbb6e91))
- Move selected rows together and merge all selected series. ([`ce3142dc`](https://github.com/SebRoLENS/curvemole/commit/ce3142dca58b9618e912b6f84e11a6e7e40a81da))
- Start the CurveMole 1.4.0 beta cycle. ([`8a228612`](https://github.com/SebRoLENS/curvemole/commit/8a228612a00411ef6ea674d10ddf6dc3de75ea33))

## [1.3.3-beta.162](https://github.com/SebRoLENS/curvemole/releases/tag/v1.3.3-beta.162) — published 2026-11-23

Changes since `v1.3.3-beta.161` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.3.3-beta.161...v1.3.3-beta.162)).

### Changed

- Remember the last spectrum palette and offer more colours. ([`5a4f7ebe`](https://github.com/SebRoLENS/curvemole/commit/5a4f7ebeeef95cb28d0482b179c13f4bdb1ffffa))
- Keep rapid spectrum clicks in selection mode during multiselection. ([`51bc5763`](https://github.com/SebRoLENS/curvemole/commit/51bc57635306be3382918a14f8dd4e44dbbe8671))
- Stage bundle exports and verify the beta audit regressions. ([`ea951338`](https://github.com/SebRoLENS/curvemole/commit/ea951338767a507aa1afa352ed50b715dfd27f29))

### Fixed

- Correct fit diagnostics, error propagation and uncertainty inference. ([`9f12949a`](https://github.com/SebRoLENS/curvemole/commit/9f12949a9b44fb483b11fa9d5db77e43dfaba7e7))
- Preserve imported spectra on Undo and retain every Ruby fit and SPE frame. ([`c32ef8fa`](https://github.com/SebRoLENS/curvemole/commit/c32ef8fa3a1735d70567092d59a56bd203de2523))

## [1.3.3-beta.161](https://github.com/SebRoLENS/curvemole/releases/tag/v1.3.3-beta.161) — published 2026-11-20

Changes since `v1.3.3-beta.159` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.3.3-beta.159...v1.3.3-beta.161)).

### Changed

- Always mark the active spectrum and preserve multiselection on activation. ([`dd58b90b`](https://github.com/SebRoLENS/curvemole/commit/dd58b90b8161c098cfbe878e452ddbb71b35a755))
- Append Ruby pressure acquisitions to a single series. ([`ce4da461`](https://github.com/SebRoLENS/curvemole/commit/ce4da461420c64e9386fc11a1a6227cd14dc9864))
- Copy raw or processed spectra with independent data and identities. ([`1a10d6d3`](https://github.com/SebRoLENS/curvemole/commit/1a10d6d3459282c9d7bcbd0f2d901868ab9ff315))
- Move and duplicate selected data and delete multiple series from the project tree. ([`1c1115dd`](https://github.com/SebRoLENS/curvemole/commit/1c1115dd81a7cdce3f95fd472187875dcd2b2734))
- Release the simulated Ctrl key after testing multi-series selection. ([`98273d7e`](https://github.com/SebRoLENS/curvemole/commit/98273d7e7743df22d5e3f587aab1da0d0eca1bdb))

## [1.3.3-beta.159](https://github.com/SebRoLENS/curvemole/releases/tag/v1.3.3-beta.159) — published 2026-11-20

Changes since `v1.3.3-beta.152` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.3.3-beta.152...v1.3.3-beta.159)).

### Added

- Add bright spectrum palettes with reds distinct from the fitted curve. ([`eb1e185d`](https://github.com/SebRoLENS/curvemole/commit/eb1e185d02c2df05aa1d17850caaac45a7b7a800))

### Changed

- Open spectrum colour dialog directly from swatch. ([`fc60db95`](https://github.com/SebRoLENS/curvemole/commit/fc60db95d0294047badea3f2ca8a4d787063e226))
- Verify swatch clicks open picker without toggling visibility. ([`ce0232f8`](https://github.com/SebRoLENS/curvemole/commit/ce0232f8adf220f2b35f813def8f8e443bc83d06))
- Polish spectrum colour tooltip text. ([`9bbe004d`](https://github.com/SebRoLENS/curvemole/commit/9bbe004db864b630ca6e9ef2019857eaaffef933))
- Allow mouse-wheel scrolling while dragging rows. ([`dc8e1786`](https://github.com/SebRoLENS/curvemole/commit/dc8e1786979ddf8857bece0b77df2deeda04b863))
- Default Mask to all visible spectra in Overlay and Waterfall. ([`b5a3a039`](https://github.com/SebRoLENS/curvemole/commit/b5a3a03971c2e16a5eca4b9d34a5f88fc6f46f5c))
- Open the spectrum colour picker reliably on the first click. ([`7a8c7da2`](https://github.com/SebRoLENS/curvemole/commit/7a8c7da249b446fc41b46a282639af1a41bea68d))
- Mark the active spectrum and allow distinct red shades. ([`60a175c9`](https://github.com/SebRoLENS/curvemole/commit/60a175c9c259cac03d2261f3493b07d39895e617))
- Keep spectrum visibility controls in view when selecting rows. ([`98d4db2f`](https://github.com/SebRoLENS/curvemole/commit/98d4db2f7fa8dee7f88a55fb4218453bc9a306d9))
- Cleanly close the series-tree layout test window. ([`8ef41a29`](https://github.com/SebRoLENS/curvemole/commit/8ef41a29e338b39db340b107d79eaf9cbfe43ec8))

### Documentation

- Document direct colour picker access from spectrum swatches. ([`d9425aad`](https://github.com/SebRoLENS/curvemole/commit/d9425aadb31ce51ebcb8bc78b84919aaca3a0c80))
- Clarify clickable colour-swatch tooltip. ([`ab2d12b4`](https://github.com/SebRoLENS/curvemole/commit/ab2d12b4ee5feeb2b5822bc14adfe7b69d89e126))

## [1.3.3-beta.152](https://github.com/SebRoLENS/curvemole/releases/tag/v1.3.3-beta.152) — published 2026-11-19

Changes since `v1.3.3-beta.146` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.3.3-beta.146...v1.3.3-beta.152)).

### Changed

- Initialize Qt icon size in swatch rendering regression test. ([`6f1478a2`](https://github.com/SebRoLENS/curvemole/commit/6f1478a2d35c38c2d64babe3f2e4c48537ef659b))
- Publish beta after successful spectrum-colour swatch validation. ([`39af7b27`](https://github.com/SebRoLENS/curvemole/commit/39af7b278fc6552130aaa0fce929d5c5f0d13f5c))
- Use native item-checkbox geometry for spectrum colour icons. ([`ca8c05e7`](https://github.com/SebRoLENS/curvemole/commit/ca8c05e7551f288fda03151307e3bbab45c8658a))
- Match spectrum swatch icon dimensions to native Qt checkbox. ([`4a99a0f3`](https://github.com/SebRoLENS/curvemole/commit/4a99a0f39820ad3e58fdfddf8ce7dbc178ce1caa))
- Publish colour swatch beta after successful cross-platform validation. ([`16843b14`](https://github.com/SebRoLENS/curvemole/commit/16843b14b3416400aa29f6a3a422a69c44a1fd71))

### Fixed

- Fix invisible spectrum colour squares using native Qt decorations. ([`2fe97e50`](https://github.com/SebRoLENS/curvemole/commit/2fe97e50e3993d1e71ec996b28a0498274c1eda3))

## [1.3.3-beta.146](https://github.com/SebRoLENS/curvemole/releases/tag/v1.3.3-beta.146) — published 2026-11-19

Changes since `v1.3.2-beta.139` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.3.2-beta.139...v1.3.3-beta.146)).

### Changed

- Align display-scope state and regression tests with Selected default. ([`4b6587f8`](https://github.com/SebRoLENS/curvemole/commit/4b6587f83e692dd888a4d09d14c9f8f0661c8603))
- Apply colour palettes to selected spectra across series. ([`1b6f63c1`](https://github.com/SebRoLENS/curvemole/commit/1b6f63c11d6bbd39d910e7083bf258f4ca165d69))
- Show live spectrum colour swatches beside visibility checkboxes. ([`7409b54f`](https://github.com/SebRoLENS/curvemole/commit/7409b54f406986a5ae369fbe66b762055b54bb40))
- Trigger beta release after validation. ([`9556d102`](https://github.com/SebRoLENS/curvemole/commit/9556d102440f93ffc66b80ae48bffa21c0c64dcd))

### Fixed

- Fix mask prompt for a single displayed spectrum; default comparison scope to Selected. ([`5b863bd8`](https://github.com/SebRoLENS/curvemole/commit/5b863bd8a45dffb2eb91899ed0754b3aa8095409))
- Avoid blocking native Qt menu in palette tests. ([`554cecea`](https://github.com/SebRoLENS/curvemole/commit/554cecea2696a0ade9e5c86cedd7c02f3002f353))

## [1.3.2-beta.139](https://github.com/SebRoLENS/curvemole/releases/tag/v1.3.2-beta.139) — published 2026-11-18

Changes since `v1.3.0-beta.132` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.3.0-beta.132...v1.3.2-beta.139)).

### Changed

- Allow reinstalling plugins deleted from disk. ([`070f2df9`](https://github.com/SebRoLENS/curvemole/commit/070f2df950e5f3e1154e79cff3531fb760ce7c88))
- Speed up block bootstrap sampling and automatic block-length selection. ([`dd49c8a3`](https://github.com/SebRoLENS/curvemole/commit/dd49c8a3fa6f5cb0ea2a9610d7cf232226ba2f1c))

### Fixed

- Restore macOS checks for community plugins and desktop screenshots. ([`6d6238d3`](https://github.com/SebRoLENS/curvemole/commit/6d6238d38d006c3f47d32907c56c3b8f8820e393))
- Fix advanced fits failing before calculation. ([`05f5c8db`](https://github.com/SebRoLENS/curvemole/commit/05f5c8dbf2483a049cc8ee332ca83f48cdbe46c9))
- Restore plugin menu access after CurveMole starts. ([`526d5d78`](https://github.com/SebRoLENS/curvemole/commit/526d5d788ddfc35c027945830bb62ce101028fd9))
- Correct residual and block bootstrap intervals for asymmetric Y errors. Recalculate intervals previously obtained with either method and asymmetric errors. ([`dd49c8a3`](https://github.com/SebRoLENS/curvemole/commit/dd49c8a3fa6f5cb0ea2a9610d7cf232226ba2f1c))
- Keep standardized residuals, autocorrelation and Durbin–Watson stable when residuals are expressed in very small or very large units. ([`dd49c8a3`](https://github.com/SebRoLENS/curvemole/commit/dd49c8a3fa6f5cb0ea2a9610d7cf232226ba2f1c))
- Allow a plugin installation to be retried in the same session after the plugin registry could not be written. ([`dd49c8a3`](https://github.com/SebRoLENS/curvemole/commit/dd49c8a3fa6f5cb0ea2a9610d7cf232226ba2f1c))
- Validate exported .fitmodel files from the command line and report malformed models. ([`dd49c8a3`](https://github.com/SebRoLENS/curvemole/commit/dd49c8a3fa6f5cb0ea2a9610d7cf232226ba2f1c))
- Preserve other build artifacts when rebuilding the desktop application. ([`dd49c8a3`](https://github.com/SebRoLENS/curvemole/commit/dd49c8a3fa6f5cb0ea2a9610d7cf232226ba2f1c))
- Preserve project and data routing in CLI inspection. ([`db3a44eb`](https://github.com/SebRoLENS/curvemole/commit/db3a44ebf51e6ea9fb47daaafbc3dad3aea0e7db))

### Documentation

- docs: publish concise README with community plugins. ([`8954bd0d`](https://github.com/SebRoLENS/curvemole/commit/8954bd0d58d0ec3508e6984821c9fe0a3fe78c5a))
- docs: publish concise homepage and AI automation audit guidance. ([`1dbb5a7a`](https://github.com/SebRoLENS/curvemole/commit/1dbb5a7a97cf795212e0e692574c4f33871ebc51))
- docs: publish illustrated Raman quick start with dark-mode screenshots. ([`1e0ac036`](https://github.com/SebRoLENS/curvemole/commit/1e0ac036f5c5c6b039cb14e5b593f01858f0267a))
- docs: point README quick start links to website tutorial. ([`87db730e`](https://github.com/SebRoLENS/curvemole/commit/87db730e13f4945b7d8383df65e2e8e54c80a7cb))
- docs: keep Quick Start guide and add graphical workflow example link. ([`528d0f65`](https://github.com/SebRoLENS/curvemole/commit/528d0f6526628942282e816d4b151b91c1646c20))
- Keep stable website publication independent of plugin checks and validate release archives. ([`b31ca910`](https://github.com/SebRoLENS/curvemole/commit/b31ca910db5f20d8bfde0e1900ef1bcdde16aa2c))

## [1.3.0-beta.132](https://github.com/SebRoLENS/curvemole/releases/tag/v1.3.0-beta.132) — published 2026-11-12

Changes since `v1.3.0-beta.130` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.3.0-beta.130...v1.3.0-beta.132)).

### Changed

- Open independent CurveMole projects and keep selected files in one import. ([`49561306`](https://github.com/SebRoLENS/curvemole/commit/49561306b7996f0b7ff942637c152cfa8a175331))

## [1.3.0-beta.130](https://github.com/SebRoLENS/curvemole/releases/tag/v1.3.0-beta.130) — published 2026-11-11

Changes since `v1.3.0-beta.127` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.3.0-beta.127...v1.3.0-beta.130)).

### Added

- Add formula and error-bar icons to the tool toolbar. ([`9d202ea3`](https://github.com/SebRoLENS/curvemole/commit/9d202ea3c0a88d4d5b7a525dabf2033902702865))

### Changed

- Give Undo and Redo stopwatch icons. ([`59e4a080`](https://github.com/SebRoLENS/curvemole/commit/59e4a0804a9bf4e950ef74033278e9286b1df66b))
- Use a plus badge for the Restore Background icon. ([`fffa586a`](https://github.com/SebRoLENS/curvemole/commit/fffa586a1f9c13197f5758eb9b53cf441ae1699e))
- Open or focus tool tabs from a right-aligned toolbar group. ([`c95abbf0`](https://github.com/SebRoLENS/curvemole/commit/c95abbf054229b8bdc513e6c198480c1d423f2ac))
- Open Model and parameters from the toolbar and highlight the active tool. ([`392dd5bd`](https://github.com/SebRoLENS/curvemole/commit/392dd5bdaf02b4b36822044e28f2b52e0c607d07))
- Verify toolbar alignment at a platform-appropriate width. ([`f3d75044`](https://github.com/SebRoLENS/curvemole/commit/f3d75044571c08f06791d33b36b6f926ae82447c))

## [1.3.0-beta.127](https://github.com/SebRoLENS/curvemole/releases/tag/v1.3.0-beta.127) — published 2026-11-11

Changes since `v1.3.0-beta.119` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.3.0-beta.119...v1.3.0-beta.127)).

### Changed

- Highlight dock tab arrows and preserve panel titles. ([`3da3a6b5`](https://github.com/SebRoLENS/curvemole/commit/3da3a6b5e85bfdec8d0fe78c51ebc433068c7d97))
- Verify dock tab scrolling across Qt platform styles. ([`7e5bf6b1`](https://github.com/SebRoLENS/curvemole/commit/7e5bf6b19d19bb71d76ae6a1268ee1fa9cf964b1))
- Keep dock tabs scrollable in narrow panels. ([`78744053`](https://github.com/SebRoLENS/curvemole/commit/787440532ef068dd4b4c73a27a4c641ab3934712))
- Verify full dock titles when captions elide. ([`d852fed0`](https://github.com/SebRoLENS/curvemole/commit/d852fed0b6ef54303cc45540ee92d672ccd2f110))
- Use the official Ubuntu archive for Linux CI dependencies. ([`9e3a540e`](https://github.com/SebRoLENS/curvemole/commit/9e3a540efbab6d49623f315f9eb28f27f7377ceb))
- Fall back to the Princeton Ubuntu mirror when Canonical is unreachable. ([`c8225622`](https://github.com/SebRoLENS/curvemole/commit/c822562259605b467c63fbdea2c5697195be0900))
- Publish the validated CurveMole 1.3.0 beta. ([`32edb3da`](https://github.com/SebRoLENS/curvemole/commit/32edb3da40daea3bbda7da685007c39d62c58673))

### Fixed

- Fix scientific fit, uncertainty, and spectrum data integrity. ([`6a86fca6`](https://github.com/SebRoLENS/curvemole/commit/6a86fca66a804234af9c37ccade369151f0c44d9))

## [1.3.0-beta.119](https://github.com/SebRoLENS/curvemole/releases/tag/v1.3.0-beta.119) — published 2026-11-11

Changes since `v1.3.0-beta.117` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.3.0-beta.117...v1.3.0-beta.119)).

### Changed

- Keep personal AppImage update handling out of public builds. ([`baa4033b`](https://github.com/SebRoLENS/curvemole/commit/baa4033b0e30c69fad66feee0c1ab6bb2c1d61d7))
- Keep mouse wheel zoom available in Mask mode. ([`3ff02ebb`](https://github.com/SebRoLENS/curvemole/commit/3ff02ebbdeaa67c2a4819d63b04617f3562e4ecd))

## [1.3.0-beta.117](https://github.com/SebRoLENS/curvemole/releases/tag/v1.3.0-beta.117) — published 2026-11-10

Changes since `v1.2.3-beta.103` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.2.3-beta.103...v1.3.0-beta.117)).

### Added

- Support matching columns by position in batch imports. ([`f80f7b6a`](https://github.com/SebRoLENS/curvemole/commit/f80f7b6adb3fd80488adc10252be91eb537ee930))

### Changed

- Drag series, spectra, and functions into a new order. ([`8f1d42b3`](https://github.com/SebRoLENS/curvemole/commit/8f1d42b315dc74609eff4810d24a8275be81b947))
- Identify local AppImages and preserve unpublished changes during updates. ([`e061faa4`](https://github.com/SebRoLENS/curvemole/commit/e061faa40f9a4d1abc8b4c50a1a8da5a70635112))
- Collapse dock panels and keep tab widths independent. ([`6deab0fe`](https://github.com/SebRoLENS/curvemole/commit/6deab0fe0593ac996a6d6eb11d23d437599f0953))
- Ask before reusing an import header choice and target CurveMole 1.3.0. ([`3d31e8e1`](https://github.com/SebRoLENS/curvemole/commit/3d31e8e1f03713a93045d06275786262fcda7c0a))
- Use a supported macOS runner for beta validation. ([`388f048d`](https://github.com/SebRoLENS/curvemole/commit/388f048d4a40e65891dc90a88b26962d8b6951cb))
- Autoscale the plot when clicking a data series. ([`b5a38ebe`](https://github.com/SebRoLENS/curvemole/commit/b5a38ebef2a38c1b98093a0f05e880cce9f206fb))
- Recognize Quick Start asset URLs on Windows. ([`32088cbb`](https://github.com/SebRoLENS/curvemole/commit/32088cbb2b16d8e20bb273850220de49e8c96bb4))

### Documentation

- docs: streamline README and highlight community plugins. ([`b00701d7`](https://github.com/SebRoLENS/curvemole/commit/b00701d7a9829443c92ee8447fae690bbfb634c1))
- docs: clarify homepage and highlight scientific workflows and plugins. ([`49509c39`](https://github.com/SebRoLENS/curvemole/commit/49509c391f3534ed8a9531c7813e76818ce3555f))
- docs: explain token-saving AI automation audits in README and homepage. ([`c65ba295`](https://github.com/SebRoLENS/curvemole/commit/c65ba295a698a27f39160853b4305f7559da6b91))
- docs: add illustrated Raman quick start with dark stable GUI captures. ([`b6c4af74`](https://github.com/SebRoLENS/curvemole/commit/b6c4af74db4452410c1539f1a0388eba1f9c2da2))

## [1.2.3-beta.103](https://github.com/SebRoLENS/curvemole/releases/tag/v1.2.3-beta.103) — published 2026-11-05

Changes since `v1.2.0-beta.88` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.2.0-beta.88...v1.2.3-beta.103)).

### Added

- Support all Git installation layouts in Windows workflow tests. ([`99779f9a`](https://github.com/SebRoLENS/curvemole/commit/99779f9ab3a9fc0dfc576a3af58fd50ab54cfec8))

### Changed

- Run stable release jobs after optional promotion is skipped [release 1.2.0]. ([`e3d23ed8`](https://github.com/SebRoLENS/curvemole/commit/e3d23ed88175ae573e245f470e4f0c458183f5b6))
- Activate validated release and CI workflows. ([`6e54afec`](https://github.com/SebRoLENS/curvemole/commit/6e54afeccdde93e828f89b6bc68c2c59f915d3ab))
- Allow runner variation in Windows GUI validation. ([`e2b79fbc`](https://github.com/SebRoLENS/curvemole/commit/e2b79fbc63b73c1f550ccd48e235cb0f789af074))
- Activate Windows CI timeout headroom. ([`02b1a7a9`](https://github.com/SebRoLENS/curvemole/commit/02b1a7a90286de10edf84101ed46be2350e4db24))
- End completed Windows CI test workers reliably. ([`ec2e13df`](https://github.com/SebRoLENS/curvemole/commit/ec2e13df323a906eebaf851a3d1f5ee9f90a6027))
- Activate reliable Windows CI worker shutdown. ([`5510b896`](https://github.com/SebRoLENS/curvemole/commit/5510b896d00210f4fa6bfef4f2630880a53ae232))
- Compare current and Fusion desktop styles across platforms. ([`a07c2279`](https://github.com/SebRoLENS/curvemole/commit/a07c2279a5f709f005e3adef3710cc9c10325195))
- Install native X11 dependencies for desktop style screenshots. ([`a1c166f7`](https://github.com/SebRoLENS/curvemole/commit/a1c166f7d29611dc6b1ece9341810dc719bebcaf))

### Fixed

- Fix beta withdrawal verification through immutable release ID. ([`591d0543`](https://github.com/SebRoLENS/curvemole/commit/591d054398893b058181e5c7149de02621bad594))
- Fix opening valid projects beyond automatic size thresholds. ([`bb3c2842`](https://github.com/SebRoLENS/curvemole/commit/bb3c2842db97799c3f23375760be7d83361ee3dc))
- Fix workflow coordination and consistent release packaging. ([`490e57b5`](https://github.com/SebRoLENS/curvemole/commit/490e57b5128f91d3998a1fd6a27ada8f1f66197d))
- Fix Git Bash selection in Windows workflow tests. ([`3381db2f`](https://github.com/SebRoLENS/curvemole/commit/3381db2f48a915bddea69d51d594bbb5967ebd8e))
- Fix inconsistent desktop themes with Fusion controls by default. ([`c82291dc`](https://github.com/SebRoLENS/curvemole/commit/c82291dcf9b7e476fb7124db2e34bd5e2be9146c))
- Unify Calculator operations under Custom formulas, including expressions across table columns. ([`32c94e66`](https://github.com/SebRoLENS/curvemole/commit/32c94e66e0f4b8a2e0e7a5af31bbae0bf6265eac))
- Make Calculator formulas reusable with adjacent Load formula and Save formula controls. ([`32c94e66`](https://github.com/SebRoLENS/curvemole/commit/32c94e66e0f4b8a2e0e7a5af31bbae0bf6265eac))
- Show each result column once as c1, c2 and so on, with current X/Y assignments, and make column insertion searchable. ([`32c94e66`](https://github.com/SebRoLENS/curvemole/commit/32c94e66e0f4b8a2e0e7a5af31bbae0bf6265eac))
- Group default formula, function and plugin folders under curvemole_data. ([`32c94e66`](https://github.com/SebRoLENS/curvemole/commit/32c94e66e0f4b8a2e0e7a5af31bbae0bf6265eac))
- Make the Background control visible for the selected model functions, including mixed selections. ([`32c94e66`](https://github.com/SebRoLENS/curvemole/commit/32c94e66e0f4b8a2e0e7a5af31bbae0bf6265eac))
- Display effectively zero positive parameter bounds as 0 while preserving safe numerical limits. ([`32c94e66`](https://github.com/SebRoLENS/curvemole/commit/32c94e66e0f4b8a2e0e7a5af31bbae0bf6265eac))

### Documentation

- docs: publish CurveMole RRID in public citation, manuals and website. ([`9a34f697`](https://github.com/SebRoLENS/curvemole/commit/9a34f697071f26e1dff93a2a258c1d002a87be7e))
- docs: publish all-versions Concept DOI beside release citations. ([`df8bdbbb`](https://github.com/SebRoLENS/curvemole/commit/df8bdbbba4a678268ee01c7cad3372e547859599))
- Publish consistent citation guidance for the current stable release. ([`180ad6ea`](https://github.com/SebRoLENS/curvemole/commit/180ad6ea291086624ea698123be6e7e71adde1a7))
- Publish citation validation correction from testing. ([`6f36f22e`](https://github.com/SebRoLENS/curvemole/commit/6f36f22e1e533ac402335ab74a54e30420c6aa2d))
- Publish consent-gated Google Analytics for CurveMole website. ([`fce83d59`](https://github.com/SebRoLENS/curvemole/commit/fce83d59893de022576c11147294731715f4dfae))
- Publish reviewed website pages and sitemap from testing. ([`c81c5661`](https://github.com/SebRoLENS/curvemole/commit/c81c5661f196888b7060b59eac40a3cd676cce03))
- Publish tested website lint corrections from testing. ([`8f4ab605`](https://github.com/SebRoLENS/curvemole/commit/8f4ab605aa994d6aff53c958c7893fdf7e6007cd))
- Switch CurveMole website to cookie-free Cloudflare analytics. ([`f526eeca`](https://github.com/SebRoLENS/curvemole/commit/f526eeca201ff9fa8f7981fbdf73a933b37faca0))
- Fix stable release staging of website citations. ([`ad1f16f2`](https://github.com/SebRoLENS/curvemole/commit/ad1f16f262b3ef91ee1a42b3cf9d9da7742ef8f8))
- Fix website publication after stable documentation preparation. ([`60af148e`](https://github.com/SebRoLENS/curvemole/commit/60af148e6ba46e596b5b9b1e660d0ee076e59ddd))
- Recognize named stable promotions in website publication. ([`9bc14fc9`](https://github.com/SebRoLENS/curvemole/commit/9bc14fc968c61457dac8a2163bd3e13ab2c3a0f8))
- Activate stable promotion website event guard. ([`db691767`](https://github.com/SebRoLENS/curvemole/commit/db691767b4bd4d3ad218496b16ca4a1de218a079))

## [1.2.0-beta.88](https://github.com/SebRoLENS/curvemole/releases/tag/v1.2.0-beta.88) — published 2026-11-02

Changes since `v1.1.1-beta.50` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.1.1-beta.50...v1.2.0-beta.88)).

### Added

- Add a Shortcuts menu with separate mouse and keyboard references. ([`67a30d61`](https://github.com/SebRoLENS/curvemole/commit/67a30d6165da14304d245a598a1578a6dbc46c09))

### Changed

- Backfill beta-cycle changes from stable 1.1.0 through current testing. ([`3a52b91c`](https://github.com/SebRoLENS/curvemole/commit/3a52b91c47d8b2cae67f94fecd639c09dac30577))
- Backfill all nine published beta releases with actual commit histories. ([`780de88d`](https://github.com/SebRoLENS/curvemole/commit/780de88d20a673f33e11634eed86ce5472293804))
- Exclude GitHub release tooling metadata from user-facing feature summaries. ([`28722969`](https://github.com/SebRoLENS/curvemole/commit/2872296910a2eb42cd1ccba24479d96f51280e00))
- Synchronize clean cumulative feature and fix history through current beta. ([`10b3634d`](https://github.com/SebRoLENS/curvemole/commit/10b3634d150a6703aa438b0273a3d2dface5d448))
- Render historical stable releases on What’s New with curated 1.1.0 backfill. ([`ae59b894`](https://github.com/SebRoLENS/curvemole/commit/ae59b89433d59deaea5d6d46a0d5a69a4774b983))
- Show stable release archive in What’s New from 1.0.0 onward. ([`cabbd7ad`](https://github.com/SebRoLENS/curvemole/commit/cabbd7ad72bd9fc2ca519874359c47ab4092ce85))
- Style chronological What’s New release archive on desktop and mobile. ([`cbfbeef0`](https://github.com/SebRoLENS/curvemole/commit/cbfbeef0e94237fd557d3eefcd84482ff8d5ff92))
- Swap double-click view scopes: left for unmasked points, right for all points. ([`67a30d61`](https://github.com/SebRoLENS/curvemole/commit/67a30d6165da14304d245a598a1578a6dbc46c09))
- Prepare 1.2.0 beta with explicit shortcut additions and restored categories. ([`49760681`](https://github.com/SebRoLENS/curvemole/commit/49760681873e84ea83f3f035ef4f63919ed23bd7))

### Fixed

- Fix shortcut reference tests for native macOS key labels. ([`c3e0d745`](https://github.com/SebRoLENS/curvemole/commit/c3e0d745ab48f25a1c40bb39a7f1b028127a8079))
- Fix scientific audit findings and publish tested beta corrections. ([`d72828c2`](https://github.com/SebRoLENS/curvemole/commit/d72828c25066bee8490b43ace2ec3b32f1972ccd))
- Handle Windows parser recursion and native macOS shortcut checks. ([`f3ac6c06`](https://github.com/SebRoLENS/curvemole/commit/f3ac6c068fe7826cebbcf24e1925d67cc9b86f7e))

### Documentation

- Document missing 1.1.0 stable changes from its published Git history. ([`bbc2e93c`](https://github.com/SebRoLENS/curvemole/commit/bbc2e93cee5339f201eb7a556042d09e20413dfd))
- Repair website history renderer and build dated stable archive safely. ([`94a41ff8`](https://github.com/SebRoLENS/curvemole/commit/94a41ff8e864b3fdffcf82d19038f70e8ea6276a))
- Document historical stable What’s New publication behavior. ([`d5c8b9f5`](https://github.com/SebRoLENS/curvemole/commit/d5c8b9f5d61a0ec881b7a582bb97f1a9e1f009d9))
- Repair website generator syntax and remove duplicated trailing content. ([`23b9f54b`](https://github.com/SebRoLENS/curvemole/commit/23b9f54b7e238b719b832b7564711f194aa1b883))

## [1.1.1-beta.50](https://github.com/SebRoLENS/curvemole/releases/tag/v1.1.1-beta.50) — published 2026-10-30

Changes since `v1.1.1-beta.20` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.1.1-beta.20...v1.1.1-beta.50)).

### Added

- Add provider-independent file handoff protocol. ([`a650228c`](https://github.com/SebRoLENS/curvemole/commit/a650228c73adb576ebbb571321da2b34813ec91d))

### Changed

- Coordinate shared-folder transfer and lock ownership in desktop. ([`fd8c402d`](https://github.com/SebRoLENS/curvemole/commit/fd8c402dc0e346b0f4ed59caf50483ceacc3c650))
- Transfer project lock to Save As target and prevent concurrent overwrites. ([`38b552ca`](https://github.com/SebRoLENS/curvemole/commit/38b552ca5fa14216f23a6b01de9927eff999c944))

### Fixed

- Harden project lock identities and guarded commit. ([`d25eb73f`](https://github.com/SebRoLENS/curvemole/commit/d25eb73f0ffba35584d1fd065cd9634766c9429d))
- Avoid same-host handoff prompts and preserve editability if reply fails. ([`32218baf`](https://github.com/SebRoLENS/curvemole/commit/32218bafd23c5415a4142acbc7dc4169c6b62caf))
- Guard Save As destinations and gracefully handle transfer errors. ([`26945515`](https://github.com/SebRoLENS/curvemole/commit/26945515fdfd602c3cc6f98f207a977dac24ff7f))
- Handle concurrent requests and unresponsive remote sessions safely. ([`3dcb1428`](https://github.com/SebRoLENS/curvemole/commit/3dcb1428da4b0d05a4d3a9db937d4bf5e2223d45))
- Preserve accepted transfer even if rejecting others fails. ([`1dc2706a`](https://github.com/SebRoLENS/curvemole/commit/1dc2706a9aec914aa15d1f3e29697304c08cce50))
- Fix project-locking documentation formatting. ([`88831288`](https://github.com/SebRoLENS/curvemole/commit/88831288eb1a9e7fde7555b3a16e25fdc7a8dfd2))

### Documentation

- docs: include CurveMole RRID in scholarly metadata, website and app exports. ([`b680a5c5`](https://github.com/SebRoLENS/curvemole/commit/b680a5c576dd6a6a8576f4fbf84cf2c7d818e623))
- docs: add all-versions Zenodo Concept DOI to software, exports, manuals and website. ([`44e6c4d7`](https://github.com/SebRoLENS/curvemole/commit/44e6c4d756bcb9a2545a79e45e63aa311a3ae471))
- Unify software citations across documentation and website. ([`12fe9551`](https://github.com/SebRoLENS/curvemole/commit/12fe9551af2940d32aedca67ab86b17a6a86c3eb))
- Explain citation roles in About and analysis exports. ([`2cf2a621`](https://github.com/SebRoLENS/curvemole/commit/2cf2a621f42612cb473dd292048c89f4a3450b8b))
- Include citation generator in isolated promotion tests. ([`2977a143`](https://github.com/SebRoLENS/curvemole/commit/2977a1431b290a063f3470468102d959d7bfb3fa))
- Add consent-gated CurveMole website analytics. ([`3459c3a3`](https://github.com/SebRoLENS/curvemole/commit/3459c3a3ceafce260372f904f8986fd527fcc6d4))
- Organize website pages and add sitemap. ([`21de68e7`](https://github.com/SebRoLENS/curvemole/commit/21de68e7998429d2d9ce7edbc166acb484c0f2e4))

## [1.1.1-beta.20](https://github.com/SebRoLENS/curvemole/releases/tag/v1.1.1-beta.20) — published 2026-10-29

Changes since `v1.1.0-beta.17` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.1.0-beta.17...v1.1.1-beta.20)).

### Changed

- Publish current stable automation documentation. ([`fee4bcb4`](https://github.com/SebRoLENS/curvemole/commit/fee4bcb403bce64c47427b37ffdae42c5ee7d832))

### Fixed

- Fix batch YAML workflow automation for beta 1.1.1. ([`f3fc2ccd`](https://github.com/SebRoLENS/curvemole/commit/f3fc2ccde5841a4b523161db8c9fc2e6dc389945))

### Documentation

- Document Python scripting and YAML automation audits. ([`2b867074`](https://github.com/SebRoLENS/curvemole/commit/2b867074ef3811ae478e3d2fdd4d23f3d90782b5))

## [1.1.0-beta.17](https://github.com/SebRoLENS/curvemole/releases/tag/v1.1.0-beta.17) — published 2026-10-27

Changes since `v1.1.0-beta.16` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.1.0-beta.16...v1.1.0-beta.17)).

### Fixed

- Fix all beta audit findings and consolidate fit and rendering transactions. ([`6dfce6d5`](https://github.com/SebRoLENS/curvemole/commit/6dfce6d59749e52295ddad504b9cf316ecb228bf))

## [1.1.0-beta.16](https://github.com/SebRoLENS/curvemole/releases/tag/v1.1.0-beta.16) — published 2026-10-27

Changes since `v1.1.0-beta.12` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.1.0-beta.12...v1.1.0-beta.16)).

### Changed

- Release shortcut keys reserved by removed commands. ([`6f324f68`](https://github.com/SebRoLENS/curvemole/commit/6f324f68eb6cf3f09637724c9164d9615410c2d9))
- Allocate preferred shortcuts before restoring saved assignments. ([`084f49ae`](https://github.com/SebRoLENS/curvemole/commit/084f49ae86b7918963a040c7607c8b722ca33438))
- Expand simple shortcuts for larger native menus. ([`b153f94c`](https://github.com/SebRoLENS/curvemole/commit/b153f94c6aff23adc9bdec0eeca49b058cb4081a))

### Fixed

- Fix point editing, reapply edited backgrounds and simplify keyboard shortcuts. ([`12ff4187`](https://github.com/SebRoLENS/curvemole/commit/12ff4187f3c1ddd0bfc42fca0f10957f03e7ac5a))

## [1.1.0-beta.12](https://github.com/SebRoLENS/curvemole/releases/tag/v1.1.0-beta.12) — published 2026-10-27

Changes since `v1.1.0-beta.11` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.1.0-beta.11...v1.1.0-beta.12)).

### Changed

- Infer point-based function options, reopen control points and add command shortcuts. ([`dbc8a656`](https://github.com/SebRoLENS/curvemole/commit/dbc8a656fb81ef122601ca153bc00528cec7b2b1))

## [1.1.0-beta.11](https://github.com/SebRoLENS/curvemole/releases/tag/v1.1.0-beta.11) — published 2026-10-27

Changes since `v1.0.2-beta.8` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.0.2-beta.8...v1.1.0-beta.11)).

### Changed

- Configure function options and initial parameter bounds before insertion. ([`f3d9c4ba`](https://github.com/SebRoLENS/curvemole/commit/f3d9c4ba69310416f1d7c5d67347ab3d58e7992a))
- Target 1.1.0 beta releases and fix manual validation. ([`8ca1d46d`](https://github.com/SebRoLENS/curvemole/commit/8ca1d46d359ae0c108be1bc256f7ba451e10992a))

### Documentation

- Link beta releases to verified Zenodo version DOIs. ([`ee7b342f`](https://github.com/SebRoLENS/curvemole/commit/ee7b342ff47d4113a5909f7a6646fbd030121a5a))

## [1.0.2-beta.8](https://github.com/SebRoLENS/curvemole/releases/tag/v1.0.2-beta.8) — published 2026-10-26

Changes since `v1.0.2-beta.6` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.0.2-beta.6...v1.0.2-beta.8)).

### Changed

- Improve Calculator and edit function initialization points. ([`56f33d11`](https://github.com/SebRoLENS/curvemole/commit/56f33d113f19bc82b9f45c6ea6c77ac3e38ccba3))
- Keep point-placement instructions above the editing controls. ([`88397a75`](https://github.com/SebRoLENS/curvemole/commit/88397a75b79a192006d09b19e5041e3685e96f29))

## [1.0.2-beta.6](https://github.com/SebRoLENS/curvemole/releases/tag/v1.0.2-beta.6) — published 2026-10-26

Changes since `v1.0.2-beta.4` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.0.2-beta.4...v1.0.2-beta.6)).

### Changed

- Open selected files in one desktop instance and import batch. ([`ea3c4cde`](https://github.com/SebRoLENS/curvemole/commit/ea3c4cdef967b67697388d4170992f7bd3d46595))
- Keep Windows file-open pipes alive until acknowledgement is read. ([`992ee78b`](https://github.com/SebRoLENS/curvemole/commit/992ee78b9095a95346b897b8c5e85eb3aa8080a4))

## [1.0.2-beta.4](https://github.com/SebRoLENS/curvemole/releases/tag/v1.0.2-beta.4) — published 2026-10-26

Changes since `v1.0.1` ([compare](https://github.com/SebRoLENS/curvemole/compare/v1.0.1...v1.0.2-beta.4)).

### Added

- Add reversible Stable and Beta update channels. ([`90f7c2b6`](https://github.com/SebRoLENS/curvemole/commit/90f7c2b6dc5c1bc43eedd3c981686dc95d1a8d1e))
- Add a manual testing-to-stable promotion workflow. ([`b3f5e052`](https://github.com/SebRoLENS/curvemole/commit/b3f5e052840a47666c7bd9b57b52345e5b1447dd))

### Changed

- Plan beta builds on the runner's bootstrap Python. ([`6d96a190`](https://github.com/SebRoLENS/curvemole/commit/6d96a1904acde95092cd0a2abe49eaa8c075cf68))
- Keep beta planning regression independent of future stable version bumps. ([`fe5ca4ae`](https://github.com/SebRoLENS/curvemole/commit/fe5ca4aea04ebaf70f73726d1ada145991aceac5))
- Reduce startup imports and load plugins after first paint. ([`82494ca1`](https://github.com/SebRoLENS/curvemole/commit/82494ca18acf22a2fac87b393940f1e25b69c333))

### Documentation

- Fix website publication after DOI metadata sync. ([`36ef3e21`](https://github.com/SebRoLENS/curvemole/commit/36ef3e217853e31fc2d20d97c4187d4e7632c7d3))
