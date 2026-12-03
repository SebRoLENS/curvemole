"""Hatch build hook: compile CurveMole's translations into the wheel.

``.mo`` catalogs are always built (pure Python). ``.qm`` files are built when
``pyside6-lrelease`` is available in the build environment; otherwise the
application reads the shipped ``.ts`` sources directly at run time.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface


class TranslationsBuildHook(BuildHookInterface):
    PLUGIN_NAME = "custom"

    def initialize(self, version: str, build_data: dict) -> None:
        root = Path(self.root)
        script = root / "scripts" / "update_translations.py"
        if script.is_file():
            subprocess.run([sys.executable, str(script), "--compile-only"], check=True, cwd=root)
