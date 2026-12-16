"""Command names of the command-line interface, importable without its dependencies."""

#: First arguments that select the command-line interface in the desktop executable.
CLI_COMMANDS = frozenset({"gui", "run", "fit", "fit-series", "export", "inspect", "validate",
                          "compare-models", "functions", "formats"})
#: Global options that also select the command-line interface.
CLI_OPTIONS = frozenset({"--version", "--help", "-h", "--json", "--verbose"})
