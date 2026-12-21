from __future__ import annotations

import json
import shutil
from pathlib import Path

from curvemole.cli import EXIT_OK, main
from curvemole.core.workflow import run_workflow


def test_example_workflow(tmp_path: Path) -> None:
    source = Path(__file__).parents[1] / "examples"
    shutil.copy(source / "gaussian.csv", tmp_path / "gaussian.csv")
    shutil.copy(source / "gaussian_workflow.yml", tmp_path / "workflow.yml")
    outcome = run_workflow(tmp_path / "workflow.yml")
    assert outcome.result is not None and outcome.result.success
    assert (tmp_path / "gaussian_result.fitproj").exists()


def test_cli_functions_json(capsys) -> None:
    assert main(["--json", "functions", "list"]) == EXIT_OK
    value = json.loads(capsys.readouterr().out)
    assert {item["identifier"] for item in value} >= {"gaussian", "lorentzian", "voigt", "pseudo_voigt"}


def test_folder_example_workflow(tmp_path: Path) -> None:
    source = Path(__file__).parents[1] / "examples"
    shutil.copy(source / "gaussian.csv", tmp_path / "gaussian.csv")
    shutil.copy(source / "folder_workflow.yml", tmp_path / "workflow.yml")

    outcome = run_workflow(tmp_path / "workflow.yml")

    assert outcome.result is not None and outcome.result.success
    assert outcome.imported_files == [tmp_path / "gaussian.csv"]
    assert (tmp_path / "folder_result.fitproj").exists()


def test_validate_round_trip_and_malformed_fitmodel(tmp_path, capsys):
    from curvemole import Component, Model
    from curvemole.cli import EXIT_PROJECT
    from curvemole.core.serialization import save_fitmodel

    path = save_fitmodel(Model(components=[Component.create("gaussian")]), tmp_path / "valid")
    assert main(["validate", str(path), "--json"]) == EXIT_OK
    assert json.loads(capsys.readouterr().out) == {"valid": True, "failures": []}
    valid = json.loads(path.read_text())
    for invalid in ([], dict(valid, model={}), dict(valid, schema_version="broken"),
                    dict(valid, custom_functions="oops")):
        path.write_text(json.dumps(invalid))
        assert main(["validate", str(path), "--json"]) == EXIT_PROJECT
        result = json.loads(capsys.readouterr().out)
        assert result["valid"] is False and result["failures"]


def _plugin_workflow(tmp_path: Path, marker: Path) -> tuple[Path, Path]:
    source = Path(__file__).parents[1] / "examples"
    shutil.copy(source / "gaussian.csv", tmp_path / "gaussian.csv")
    workflow = tmp_path / "workflow.yml"
    workflow.write_text((source / "gaussian_workflow.yml").read_text()
                        + "\nplugins: [plugin/demo.curvemole-plugin.json]\n")
    folder = tmp_path / "plugin"
    folder.mkdir()
    (folder / "demo.curvemole-plugin.json").write_text(json.dumps({
        "identifier": "demo", "version": "1.0.0", "api_compatibility": "1", "licence": "MIT",
        "capabilities": [], "module": "demo.py", "permissions": ["write_files"]}))
    return workflow, folder / "demo.py"


def _write_plugin(module: Path, marker: Path, tag: str) -> None:
    module.write_text(f"open({str(marker)!r}, 'a').write({tag!r} + '\\n')\ndef register(api):\n    pass\n")


def test_trust_plugin_pins_the_reviewed_fingerprint(tmp_path, capsys):
    """PLG-3: a fingerprint-pinned plugin whose source changed is refused."""
    import sys

    from curvemole.cli import EXIT_PLUGIN, EXIT_USAGE
    from curvemole.core.plugins import PluginManager

    marker = tmp_path / "marker.txt"
    workflow, module = _plugin_workflow(tmp_path, marker)
    _write_plugin(module, marker, "reviewed")
    manager = PluginManager()
    fingerprint = manager._fingerprint(manager.local_candidate(module.with_name("demo.curvemole-plugin.json")))

    assert main(["run", str(workflow), "--json", "--trust-plugin", f"demo={fingerprint}"]) == EXIT_OK
    assert json.loads(capsys.readouterr().out)["warnings"] == []
    sys.modules.pop("curvemole_plugin_demo", None)
    # Trust by identifier still works, but says how to pin the source.
    assert main(["run", str(workflow), "--json", "--trust-plugin", "demo"]) == EXIT_OK
    assert any(f"demo={fingerprint}" in warning for warning in json.loads(capsys.readouterr().out)["warnings"])
    sys.modules.pop("curvemole_plugin_demo", None)

    _write_plugin(module, marker, "changed")
    assert main(["run", str(workflow), "--trust-plugin", f"demo={fingerprint}"]) == EXIT_PLUGIN
    assert "source changed" in capsys.readouterr().err
    assert marker.read_text().split() == ["reviewed", "reviewed"]
    assert main(["run", str(workflow), "--trust-plugin", "demo=abc"]) == EXIT_USAGE
    sys.modules.pop("curvemole_plugin_demo", None)
