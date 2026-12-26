import json

from curvemole.core.functions import formula_definition
from curvemole.core.initialization import PeakSuggestion, initialise_peak_component
from curvemole.core.models import Component
from curvemole.core.peak_roles import attach_roles
from curvemole.core.plugins import import_custom_function
from curvemole.core.registry import default_registry


def _registry_with(definition):
    registry = default_registry().copy()
    registry.register_custom(definition, replace=True)
    return registry


def test_core_initialisation_uses_declared_roles_without_the_gui():
    # Parameter names deliberately give the legacy name-based guesser nothing to go on.
    definition = formula_definition("bump", "Bump", "q * exp(-((x - p) / r) ** 2)", kind="peak",
                                    defaults={"q": 1, "p": 0, "r": 1})
    attach_roles(definition, {"q": "height", "p": "center", "r": "hwhm", "ignored": "center"})
    assert definition.custom_metadata["peak_roles"] == {"q": "height", "p": "center", "r": "hwhm"}
    registry = _registry_with(definition)
    component = Component.create("bump", registry=registry)
    suggestion = PeakSuggestion(x=42.0, height=7.0, fwhm=4.0, prominence=7.0, sign=1)
    initialise_peak_component(component, suggestion, registry=registry)
    values = {name: parameter.value for name, parameter in component.parameters.items()}
    assert values == {"q": 7.0, "p": 42.0, "r": 2.0}


def test_function_files_and_project_functions_keep_their_roles(tmp_path):
    path = tmp_path / "bump.cmfunction.json"
    path.write_text(json.dumps({
        "format": "CurveMole custom function", "schema_version": 1, "identifier": "bump",
        "display_name": "Bump", "formula": "q * exp(-((x - p) / r) ** 2)", "kind": "peak",
        "defaults": {"q": 1, "p": 0, "r": 1}, "peak_roles": {"p": "center"},
    }))
    assert import_custom_function(path).custom_metadata["peak_roles"] == {"p": "center"}
    registry = default_registry().copy()
    registry.set_project_functions([{"identifier": "bump", "formula": "q * exp(-((x - p) / r) ** 2)",
                                     "kind": "peak", "peak_roles": {"r": "fwhm"}}])
    assert registry.get("bump").custom_metadata["peak_roles"] == {"r": "fwhm"}


def test_custom_functions_are_built_the_same_way_from_every_source(tmp_path):
    import json

    from curvemole.core.plugins import import_custom_function
    from curvemole.core.registry import FunctionRegistry, definition_from_spec

    spec = {"identifier": "bell", "formula": "h*exp(-((x-c)/w)**2)", "kind": "peak",
            "defaults": {"w": 2.0}, "bounds": {"w": [0, 10]}, "peak_roles": {"c": "center", "h": "height"}}
    derived = {"area": "h*w*sqrt(pi)"}
    path = tmp_path / "bell.json"
    path.write_text(json.dumps({**spec, "display_name": "Bell", "derived_formulas": derived,
                                "format": "CurveMole custom function", "schema_version": 1}))
    registry = FunctionRegistry()
    registry.set_project_functions([{**spec, "derived_formulas": derived}])
    built = [import_custom_function(path), registry.get("bell"), definition_from_spec({**spec, "derived": derived})]
    for definition in built:
        assert definition.custom_metadata["peak_roles"] == spec["peak_roles"]
        assert definition.custom_metadata["derived_formulas"] == derived
        width = next(item for item in definition.specs({}) if item.name == "w")
        assert (width.default, width.minimum, width.maximum) == (2.0, 0, 10)
