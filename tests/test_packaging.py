from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_frozen_apps_bundle_the_complete_resource_directory() -> None:
    spec = (ROOT / "packaging" / "curvemole.spec").read_text(encoding="utf-8")
    workflow = (ROOT / ".github" / "workflows" / "build-desktop.yml").read_text(
        encoding="utf-8"
    )

    assert '"resources"), "curvemole/resources")' in spec
    assert "packaging/curvemole.spec" in workflow
    assert '$env:CURVEMOLE_ONEFILE = "1"' in workflow

def test_linux_release_includes_a_detached_sigstore_signature() -> None:
    workflow = (ROOT / ".github" / "workflows" / "build-desktop.yml").read_text(
        encoding="utf-8"
    )
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    assert re.search(r"actions/attest@[0-9a-f]{40} # v4\.", workflow)
    assert "steps.attest.outputs.bundle-path" in workflow
    assert ".sigstore.json" in workflow
    assert "[**Download CurveMole**](https://github.com/SebRoLENS/curvemole/releases/latest)" in readme
    assert "[installation instructions](docs/manual.md#3-installation-and-first-launch)" in readme
    manual = (ROOT / "docs/manual.md").read_text(encoding="utf-8")
    assert "### 3.4 Verifying SHA-256 checksums" in manual


def test_all_desktop_builds_explicitly_collect_dynamic_svg_renderer() -> None:
    # savefig resolves backend_svg by name at runtime. PyInstaller's automatic
    # backend choice may select Agg, QtAgg or MacOSX and omit SVG entirely.
    spec = ast.parse((ROOT / "packaging" / "curvemole.spec").read_text(encoding="utf-8"))
    analysis = next(node for node in ast.walk(spec)
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "Analysis")
    imports = ast.literal_eval(next(keyword.value for keyword in analysis.keywords
                                    if keyword.arg == "hiddenimports"))
    assert "matplotlib.backends.backend_svg" in imports

    workflow = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "build-desktop.yml").read_text(encoding="utf-8")
    )
    windows = workflow["jobs"]["windows"]["steps"]
    build = next(step["run"] for step in windows if step.get("name") == "Build standalone executable")
    assert "packaging/curvemole.spec" in build


def test_windows_builds_folder_and_standalone_executable_from_one_analysis() -> None:
    spec = (ROOT / "packaging/curvemole.spec").read_text(encoding="utf-8")
    created = []
    names = {"SPEC": str(ROOT / "packaging/curvemole.spec")}

    class Analysis:
        pure, scripts, binaries, datas = "pure", "scripts", "binaries", "datas"

        def __init__(self, *args, **kwargs):
            created.append("analysis")

    def exe(*args, exclude_binaries, name, **kwargs):
        assert name == "CurveMole"
        # The folder keeps its files beside the executable; the other one contains them.
        assert args[2:] == (([],) if exclude_binaries else ("binaries", "datas"))
        created.append("folder executable" if exclude_binaries else "standalone")
        return "executable"

    def build(mode, platform):
        created.clear()
        environment = {} if mode is None else {"CURVEMOLE_ONEFILE": mode}
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr("subprocess.run", lambda *args, **kwargs: None)
            patch.setattr("os.environ", environment)
            patch.setattr("sys.platform", platform)
            exec(compile(spec, "curvemole.spec", "exec"), dict(
                names, Analysis=Analysis, PYZ=lambda pure: pure, EXE=exe,
                COLLECT=lambda *args, **kwargs: created.append("folder"),
                BUNDLE=lambda *args, **kwargs: created.append("app")))
        return list(created)

    folder = ["analysis", "folder executable", "folder"]
    assert build("both", "win32") == [*folder, "standalone"]
    assert build("0", "win32") == build(None, "linux") == folder
    assert build("1", "win32") == ["analysis", "standalone"]
    assert build(None, "darwin") == [*folder, "app"]
    with pytest.raises(SystemExit, match="only supported on Windows"):
        build("both", "linux")

    workflow = yaml.safe_load((ROOT / ".github/workflows/build-desktop.yml").read_text(encoding="utf-8"))
    steps = {step.get("name"): step.get("run", "") for step in workflow["jobs"]["windows"]["steps"]}
    first = steps["Build installed application without per-launch extraction"]
    assert '$env:CURVEMOLE_ONEFILE = "both"' in first
    assert "$LASTEXITCODE -ne 0" in first
    # An older tag ignores "both"; only then a second build is needed.
    assert 'if (Test-Path ".\\dist\\CurveMole.exe") { exit 0 }' in steps["Build standalone executable"]


def test_stable_appimage_is_direct_and_untagged_builds_retain_an_artifact() -> None:
    desktop = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "build-desktop.yml").read_text(encoding="utf-8")
    )
    candidate = yaml.safe_load(
        (ROOT / ".github" / "workflows" / "test-linux-candidate.yml").read_text(
            encoding="utf-8"
        )
    )
    linux_steps = desktop["jobs"]["linux"]["steps"]
    artifacts = [step for step in linux_steps
                 if step.get("uses", "").startswith("actions/upload-artifact")]
    assert len(artifacts) == 1
    assert artifacts[0]["if"] == "needs.preflight.outputs.release != 'true'"
    direct_upload = next(
        step for step in linux_steps if step.get("name") == "Attach Linux files directly to tagged release"
    )
    assert direct_upload["if"] == "needs.preflight.outputs.release == 'true'"
    assert "gh release upload" in direct_upload["run"]
    publish_steps = desktop["jobs"]["publish-release-assets"]["steps"]
    assert any("gh release download" in step.get("run", "") for step in publish_steps)
    policy = (ROOT / ".github/scripts/workflow_plan.py").read_text(encoding="utf-8")
    assert '"[skip release]" in message' in policy
    assert "source_ref" in candidate["jobs"]["appimage"]["steps"][0]["with"]["ref"]


def test_packaging_smoke_creates_valid_png_svg_and_pdf(tmp_path) -> None:
    import xml.etree.ElementTree as ET

    from PIL import Image

    from curvemole import Component, Curve, Project
    from curvemole.core.functions import formula_definition
    from curvemole.core.registry import default_registry
    from curvemole.gui.packaging_smoke import _smoke_graphic_exports

    project = Project("Renderer packaging smoke")
    curve = Curve("sample", [0., 1., 2.], [1., 2., 1.])
    project.add_curve(curve)
    registry = default_registry().copy()
    registry.register(formula_definition("packaging_export", "Packaging export", "a * exp(-x*x)",
                                         defaults={"a": 1.}))
    project.model_for(curve.id).add(Component.create("packaging_export", registry=registry))
    _smoke_graphic_exports(project, tmp_path, registry=registry)

    with Image.open(tmp_path / "packaging-plot.png") as image:
        assert image.format == "PNG"
        assert image.size == (120, 80)
        image.verify()
    assert ET.parse(tmp_path / "packaging-plot.svg").getroot().tag.endswith("}svg")
    assert (tmp_path / "packaging-report.pdf").read_bytes().startswith(b"%PDF-")


def test_build_preserves_sibling_artifacts_when_freezing_fails(tmp_path, monkeypatch):
    import runpy
    import shutil
    import subprocess
    import sys

    script = tmp_path / "scripts/build_desktop.py"
    script.parent.mkdir()
    shutil.copy(ROOT / "scripts/build_desktop.py", script)
    sentinels = (tmp_path / "dist/previous.whl", tmp_path / "build/community-catalog.json")
    for path in sentinels:
        path.parent.mkdir()
        path.write_bytes(b"existing output")

    def fail_build(*args, **kwargs):
        raise subprocess.CalledProcessError(1, [sys.executable])

    monkeypatch.setattr(subprocess, "run", fail_build)
    with pytest.raises(subprocess.CalledProcessError):
        runpy.run_path(str(script))["main"]()
    assert all(path.read_bytes() == b"existing output" for path in sentinels)


def test_packaging_smoke_reads_excel_hdf5_and_matlab(tmp_path) -> None:
    from curvemole.gui.packaging_smoke import _smoke_file_formats

    _smoke_file_formats(tmp_path)
    spec = (ROOT / "packaging" / "curvemole.spec").read_text(encoding="utf-8")
    assert '"openpyxl"' in spec and '"h5py"' in spec
