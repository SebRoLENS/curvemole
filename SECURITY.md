# Security policy

Please report security issues privately to romi@lens.unifi.it before opening a public
issue. CurveMole runs locally, has no telemetry, and never uploads scientific data.
Python plugins execute code and must only be trusted when their source and provenance
are understood.

## Plugins

Plugins run inside CurveMole's process after you trust them explicitly; trust is
bound to the plugin's source fingerprint, including its manifest. A manifest can
declare `permissions` (`network`, `subprocess`, `write_files`, `native_code`), and
CurveMole refuses undeclared operations of those kinds while the plugin's code runs.
This is a guard rail against mistakes, **not a sandbox**: in-process Python can
bypass it deliberately, and plugins without the `permissions` key run unrestricted.
See [the plugin trust model](docs/plugins.md#trust-model-and-permissions).
