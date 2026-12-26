"""Functional saved-state and safety tests for the Fityk importer."""

import importlib.util
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from curvemole.core.project import Project
from curvemole.core.registry import default_registry

MODULE = Path(__file__).with_name("fityk_importer.py")
SPEC = importlib.util.spec_from_file_location("fityk_importer", MODULE)
plugin = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(plugin)


def test_saved_state_import_and_undoable_snapshot(tmp_path):
    source = tmp_path / "saved.fit"
    source.write_text(
        "# Fityk 1.3.1\nuse @0\ntitle = 'first'\nM=3\n"
        "X[0]=0, Y[0]=1, S[0]=1, A[0]=1\n"
        "X[1]=1, Y[1]=2, S[1]=1, A[1]=0\n"
        "X[2]=2, Y[2]=1, S[2]=1, A[2]=1\n"
        "@+ = 0\nuse @1\ntitle = 'second'\nM=2\n"
        "X[0]=0, Y[0]=2, S[0]=1, A[0]=1\n"
        "X[1]=1, Y[1]=3, S[1]=1, A[1]=1\n"
        "$height = ~10[0:20]\n$ctr = ~1\n$width = ~0.5[0.1:2]\n"
        "%p = PseudoVoigt($height, $ctr, $width, ~0.3)\n"
        "@0: F = %p\n@1: F = %p\n", encoding="utf-8",
    )
    context = SimpleNamespace(path=source, project=Project(), data={})
    plugin.import_fityk(context)
    assert len(context.project.curves) == 2
    a, b = context.project.curves
    assert a.masks["Default"].excluded.tolist() == [False, True, False]
    assert a.masks["Default"].ranges == [(1., 1.)]
    assert not b.masks["Default"].excluded.any()
    assert not b.masks["Default"].ranges
    ca = context.project.model_for(a.id).components[0]
    cb = context.project.model_for(b.id).components[0]
    assert ca.id != cb.id
    assert ca.parameters["fwhm"].minimum == pytest.approx(0.2)
    assert ca.parameters["eta"].value == pytest.approx(
        0.3 * math.pi / (0.7 * math.sqrt(math.pi / math.log(2)) + 0.3 * math.pi))
    assert np.isfinite(context.project.model_for(a.id).evaluate(a.x)).all()
    assert context.data["last_import"]["spectra"] == 2


def test_dense_spectrum_keeps_data_and_mask_boundaries_after_reopening(tmp_path):
    from curvemole.core.serialization import load_project, save_project

    source = tmp_path / "masked.fit"
    x = np.arange(4101)
    active = (x >= 100) & (x <= 3000) & (x != 500)
    source.write_text("# Fityk 1.3.2\nuse @0\n" + "".join(
        f"X[{i}]={i}, Y[{i}]={i}, S[{i}]=2, A[{i}]={int(active[i])}\n"
        for i in x) + "%v = VoigtA(~10, ~1000, ~20, 0.5)\n@0: F = %v\n")
    project = Project()
    plugin.import_fityk(SimpleNamespace(path=source, project=project, data={}))
    destination = tmp_path / "model.fitproj"
    save_project(project, destination)
    restored = load_project(destination)
    curve, = restored.curves
    np.testing.assert_array_equal(curve.x, x)
    np.testing.assert_array_equal(curve.y, x)
    np.testing.assert_array_equal(curve.sigma_y, np.full(len(x), 2.))
    np.testing.assert_array_equal(curve.effective_mask, ~active)
    assert [tuple(r) for r in curve.masks[curve.active_mask].ranges] == [
        (0., 99.), (500., 500.), (3001., 4100.)]
    assert restored.ui_state["show_error_bars"] is False
    assert restored.ui_state["autoscale_mode"] == "all"
    model = restored.model_for(curve.id)
    assert [component.function_id for component in model.components] == ["voigt"]
    assert model.evaluate(curve.x, curve_id=curve.id).max() > 0


def test_untrusted_commands_never_execute(tmp_path):
    marker = tmp_path / "executed"
    source = tmp_path / "malicious.fit"
    source.write_text(
        "# Fityk 1.3.1\n"
        f"lua io.open('{marker}', 'w'):write('bad')\n"
        "X[0]=0, Y[0]=1, S[0]=1, A[0]=1\n"
        "X[1]=1, Y[1]=2, S[1]=1, A[1]=1\n"
        "%p = Gaussian(__import__('os').system('true'), 0, 1)\n"
        "F = %p\n", encoding="utf-8",
    )
    prepared, warnings = plugin.parse_project(source)
    assert len(prepared) == 1 and not prepared[0][1]
    assert warnings and not marker.exists()


def test_external_text_and_unsupported_function(tmp_path):
    (tmp_path / "data.dat").write_text("0 1\n1 2\n2 1\n")
    source = tmp_path / "project.fit"
    source.write_text(
        "# Fityk 1.3\n@0 < '_SCRIPT_DIR_/data.dat:1:2::'\n"
        "%v = Pearson7(1, 2, 3, 0.5)\nF = %v\n")
    prepared, warnings = plugin.parse_project(source)
    assert len(prepared) == 1 and len(prepared[0][0]) == 3
    assert not prepared[0][1] and any("Pearson7" in text for text in warnings)


def test_real_saved_state_voigt_values_and_area(tmp_path):
    source = tmp_path / "voigt.fit"
    source.write_text(
        "# Fityk 1.3.1. Created: 2026-09-23\n"
        "set verbosity = -1\nreset\n"
        "use @0\ntitle = 'Voigt fit'\nM=3\nX=2# =max(x), prevents sorting.\n"
        "X[0]=0, Y[0]=1, S[0]=1, A[0]=1\n"
        "X[1]=1, Y[1]=2, S[1]=1, A[1]=1\n"
        "X[2]=2, Y[2]=1, S[2]=1, A[2]=1\n"
        "$_1 = ~12.5\n$_2 = ~1.1\n$_3 = ~0.8[0.1:2]\n$_4 = ~0.25[0:1]\n"
        "%_1 = Voigt($_1, $_2, $_3, $_4)\n"
        "$_5 = ~20\n%_2 = VoigtA($_5, $_2, $_3, $_4)\n"
        "@0: F = %_1 + %_2\n")
    prepared, warnings = plugin.parse_project(source)
    curve, components = prepared[0]
    # Both peaks share $_4: gamma = gwidth*shape has no single Fityk variable to link.
    assert warnings == ["$_4 was shared by several parameters that are not all linked now"]
    assert len(components) == 2
    assert components[0].function_id == "voigt"
    assert components[0].parameters["sigma"].value == pytest.approx(0.8 / math.sqrt(2))
    assert components[0].parameters["gamma"].value == pytest.approx(0.2)
    assert components[0].parameters["sigma"].minimum == pytest.approx(0.1 / math.sqrt(2))
    assert components[0].parameters["area"].value > 0
    assert components[1].parameters["area"].value == pytest.approx(20)
    assert components[1].parameters["center"].link is not None
    peak = default_registry().get("voigt").evaluate(
        np.array([1.1]), {key: p.value for key, p in components[0].parameters.items()})
    assert peak[0] == pytest.approx(12.5, rel=1e-12)
    project = Project()
    project.add_curve(curve)
    for component in components:
        project.add_component(curve.id, component)
    assert np.isfinite(project.model_for(curve.id).evaluate(curve.x, curve_id=curve.id)).all()


def test_saved_state_background_and_area_peak(tmp_path):
    source = tmp_path / "background.fit"
    source.write_text(
        "# Fityk 1.3.1\nuse @0\nM=3\n"
        "X[0]=0, Y[0]=1, S[0]=1, A[0]=1\n"
        "X[1]=1, Y[1]=2, S[1]=1, A[1]=1\n"
        "X[2]=2, Y[2]=1, S[2]=1, A[2]=1\n"
        "$_1 = ~5\n$_2 = ~1\n$_3 = ~0.5\n"
        "%peak = GaussianA($_1, $_2, $_3)\n"
        "%bg = Spline(0, 1, 2, 2)\n@0: F = %bg + %peak\n")
    prepared, warnings = plugin.parse_project(source)
    assert not warnings
    curve, parts = prepared[0]
    assert len(parts) == 2 and parts[0].is_background
    assert parts[1].parameters["area"].value == pytest.approx(5)
    project = Project()
    project.add_curve(curve)
    for part in parts:
        project.add_component(curve.id, part)
    assert np.isfinite(project.model_for(curve.id).evaluate(curve.x, curve_id=curve.id)).all()


def test_hostile_expressions_are_skipped_not_crashing(tmp_path):
    """Audit PLG-11: complex powers and deep nesting become warnings, not crashes."""
    source = tmp_path / "hostile.fit"
    nested = "(" * 400 + "1" + ")" * 400
    source.write_text(
        "# Fityk 1.3.1\n"
        "X[0]=0, Y[0]=1, S[0]=1, A[0]=1\n"
        "X[1]=1, Y[1]=2, S[1]=1, A[1]=1\n"
        "$neg = (-8)^0.5\n"
        f"$deep = {nested}\n"
        "%a = Gaussian($neg, 0, 1)\n"
        "%b = Gaussian($deep, 0, 1)\n"
        "F = %a + %b\n", encoding="utf-8",
    )
    prepared, warnings = plugin.parse_project(source)
    assert len(prepared) == 1
    assert len(warnings) >= 1


def test_hash_inside_a_quoted_title_is_not_a_comment(tmp_path):
    source = tmp_path / "title.fit"
    source.write_text(
        "# Fityk 1.3.1\n"
        "@0: title = 'Sample #3'  # comment\n"
        "X[0]=0, Y[0]=1, S[0]=1, A[0]=1\n"
        "X[1]=1, Y[1]=2, S[1]=1, A[1]=1\n", encoding="utf-8",
    )
    prepared, _warnings = plugin.parse_project(source)
    assert prepared[0][0].name == "Sample #3"


def test_external_data_errors_do_not_echo_file_content(tmp_path):
    (tmp_path / "secret.dat").write_text("password hunter2\n")
    source = tmp_path / "project.fit"
    source.write_text("# Fityk 1.3\n@0 < '_SCRIPT_DIR_/secret.dat:1:2::'\n")
    with pytest.raises(ValueError) as error:
        plugin.parse_project(source)
    assert "hunter2" not in str(error.value)


def test_compressed_project_size_is_limited(tmp_path, monkeypatch):
    import gzip

    source = tmp_path / "big.fit.gz"
    with gzip.open(source, "wt", encoding="utf-8") as stream:
        stream.write("# Fityk 1.3\n" + "#" * 5000 + "\n")
    monkeypatch.setattr(plugin, "MAX_PROJECT_BYTES", 1000)
    with pytest.raises(ValueError, match="too large"):
        plugin.parse_project(source)


#: Written by cfityk 1.3.2 ("info state"), without its settings and definitions.
REAL_STATE = """\
# Fityk script. Fityk version: 1.3.2. Created: Sat Dec 26 15:19:34 2026
use @0
title = 'e'
M=5
X=4# =max(x), prevents sorting.
X[0]=0, Y[0]=0.2, S[0]=1, A[0]=1
X[1]=1, Y[1]=4, S[1]=2, A[1]=1
X[2]=2, Y[2]=9, S[2]=3, A[2]=1
X[3]=3, Y[3]=-5, S[3]=1, A[3]=1
X[4]=4, Y[4]=100, S[4]=10, A[4]=1
@+ = 0
use @1
title = 'f'
M=6
X=6# =max(x), prevents sorting.
X[0]=1, Y[0]=-nan, S[0]=1, A[0]=1
X[1]=2, Y[1]=5, S[1]=1, A[1]=1
X[2]=3, Y[2]=9, S[2]=0, A[2]=1
X[3]=4, Y[3]=5, S[3]=1, A[3]=1
X[4]=5, Y[4]=2, S[4]=1, A[4]=1
X[5]=6, Y[5]=1, S[5]=1, A[5]=0
$h = ~5 [0:20]
$w = ~0.8 [0.1:3]
$k = 1.5
$w2 = $w*$k
$al = $w
$_1 = ~3 [0:6]
$_2 = ~4
$_3 = ~3
$_4 = ~-0.9
$_5 = ~4
$_6 = ~3
$_7 = ~-0.9
$_8 = ~4
$_9 = ~3
$_10 = ~-0.9
$_11 = ~4
$_12 = ~3
$_13 = ~-0.9
$_14 = 0.3
$_15 = ~4
$_16 = ~3
$_17 = ~-0.9
$_18 = 0.3
$_19 = ~4
$_20 = ~3
$_21 = ~-0.9
$_22 = ~0.5
$_23 = ~4
$_24 = ~3
$_25 = ~-0.9
$_26 = ~-0.5
$_27 = ~2
$_28 = ~1 [0:3]
$_29 = ~0.2
$_30 = ~0.03
$_31 = 1
$_32 = ~0.2
$_33 = ~0.03
$_34 = ~-0.004
$_35 = 0
$_36 = 1
$_37 = 3
$_38 = 2
$_39 = 5
$_40 = 0
$_41 = ~1
$_43 = ~1
$ctr = ~5
$_44 = ~5 [0:2]
$_45 = ~2 [0:5]
$_46 = ~2 [0:5]
$_47 = ~1 [-3:3]
$_48 = ~4 [1:6]
$_49 = ~1
$_50 = ~2
$_51 = ~3
%g = Gaussian($h, $_1, $w)
%n = Gaussian($_2, $_3, $_4)
%na = GaussianA($_5, $_6, $_7)
%la = LorentzianA($_8, $_9, $_10)
%pa = PseudoVoigtA($_11, $_12, $_13, $_14)
%pv = PseudoVoigt($_15, $_16, $_17, $_18)
%va = VoigtA($_19, $_20, $_21, $_22)
%vv = Voigt($_23, $_24, $_25, $_26)
%l = Lorentzian($h, $_27, $w2)
%q = Quadratic($_28, $_29, $_30)
%c = Cubic($_31, $_32, $_33, $_34)
%s = Spline($_35, $_36, $_37, $_38, $_39, $_40)
%o = Gaussian($_41, $_44, $_43)
%co = Constant($_45)
%li = Linear($_46, $_47)
%ga = GaussianA($_48, $ctr, $al)
%_1 = Gaussian($_49, $_50, $_51)
# ------------  models  ------------
@1: F = %g + %n + %na + %la + %pa + %pv + %va + %vv + %l + %q + %c + %s + %o + %co + %li + %ga + %_1
"""
#: cfityk: "@1: print all: x, %g(x), %n(x), ..." for the functions of REAL_STATE, in order.
REAL_VALUES = """\
1 0.0656950324417 0.130464427096 -0.0680906368656 -0.238236089451 -0.119134272641 0.293404101046 -0.198376652679 0.513979979974 2.95081967213 1.23 1.226 1.68888888889 1.52587890625e-05 2 3 6.99935316071e-08
2 1.69281943367 1.69987904949 -0.887183193537 -0.633102536056 -0.810958996293 1.72693190923 -0.789816463101 2.04635900649 5 1.52 1.488 2.11111111111 0.001953125 2 4 0.000137269320693
3 5 4 -2.08763839711 -1.41471060526 -1.88576005956 4 -1.54384746187 4.00000038724 2.95081967213 1.87 1.762 2 0.0625 2 5 0.0308581812506
4 1.69281943367 1.69987904949 -0.887183193537 -0.633102536056 -0.810958996293 1.72693190923 -0.789816463101 2.04635900649 1.32352941176 2.28 2.024 1.2 0.5 2 6 0.795148841049
5 0.0656950324417 0.130464427096 -0.0680906368656 -0.238236089451 -0.119134272641 0.293404101046 -0.198376652679 0.513979979974 0.689655172414 2.75 2.25 0 1 2 7 2.34859319675
6 0.000292237329315 0.00180834904744 -0.000943794726701 -0.116810967407 -0.0357039465308 0.100348413141 -0.0726204077976 0.188154378256 0.412844036697 3.28 2.416 -1.2 0.5 2 8 0.795148841049
"""
REAL_FUNCTIONS = ["g", "n", "na", "la", "pa", "pv", "va", "vv", "l", "q", "c", "s", "o", "co", "li", "ga"]


@pytest.fixture
def real_state(tmp_path):
    source = tmp_path / "state.fit"
    source.write_text(REAL_STATE, encoding="utf-8")
    prepared, warnings = plugin.parse_project(source)
    return prepared, warnings, {c.name: c for c in prepared[1][1]}


def test_every_function_of_a_real_state_has_the_values_of_fityk(real_state):
    """1.7.2 audit PLG-MISC-7 and 8: Quadratic, Cubic and negative widths were lost."""
    _prepared, _warnings, components = real_state
    table = np.array([[float(v) for v in line.split()] for line in REAL_VALUES.splitlines()])
    for name, expected in zip(REAL_FUNCTIONS, table.T[1:], strict=True):
        component = components[name]
        values = {key: parameter.value for key, parameter in component.parameters.items()}
        result = default_registry().get(component.function_id).evaluate(table[:, 0], values, component.metadata)
        if component.function_id == "cubic_spline":  # continued differently after the last node, 5
            result, expected = result[:5], expected[:5]
        # Fityk approximates the Voigt function; the others agree to the printed digits.
        np.testing.assert_allclose(result, expected, atol=1e-4 if name[0] == "v" else 2e-7, err_msg=name)


def test_limits_and_lost_constraints_of_a_real_state(real_state):
    """1.7.2 audit PLG-MISC-4 and 9."""
    _prepared, warnings, components = real_state
    def limits(name, parameter):
        found = components[name].parameters[parameter]
        return found.minimum, found.maximum
    assert limits("ga", "area") == (1, 6)
    assert limits("co", "offset") == (0, 5)
    assert limits("li", "slope") == (-3, 3)
    assert limits("q", "c0") == (0, 3)
    # %o.center was saved as ~5 [0:2]: the value stays, the violated limit goes.
    assert components["o"].parameters["center"].value == 5
    assert limits("o", "center") == (0, math.inf)
    assert any("%o" in text and "center" in text for text in warnings)
    # $w2 = $w*$k follows a free parameter; $al = $w is the same variable.
    assert not components["l"].parameters["gamma"].fixed
    assert any("%l" in text and "hwhm" in text for text in warnings)
    assert "sigma" in components["ga"].parameters["sigma"].link
    assert any(text.startswith("$h ") for text in warnings)
    assert components["c"].parameters["c0"].fixed and not components["c"].parameters["c1"].fixed


def test_unusable_points_do_not_discard_the_spectrum_or_its_uncertainties(real_state):
    """1.7.2 audit PLG-MISC-6 and 11: Y[0] is -nan and S[2] is 0."""
    prepared, warnings, _components = real_state
    curve = prepared[1][0]
    assert len(curve) == 6 and np.isnan(curve.y[0])
    np.testing.assert_array_equal(curve.effective_mask, [True, False, True, False, False, True])
    np.testing.assert_array_equal(curve.sigma_y, [1, 1, 0, 1, 1, 1])
    assert any("uncertainty" in text for text in warnings)


POINTS = "".join(f"X[{i}]={i}, Y[{i}]={y}, S[{i}]=1, A[{i}]=1\n" for i, y in enumerate((1, 2, 1)))


def parse_text(tmp_path, text, name="script.fit"):
    source = tmp_path / name
    source.write_text("# Fityk script\n" + text, encoding="utf-8")
    return plugin.parse_project(source)


@pytest.mark.parametrize("model, imported, warned", [
    ("F = %a + Gaussian(~5, ~2, ~0.5)", 1, True),
    ("@*: F = %a", 1, False),
    ("%b = Constant(~1); F = %a + %b", 2, False),
    ("F = %a\n%a.center = ~2", 1, True),
    ("F = %a\nguess Gaussian", 1, True),
    ("F = %a\nfit; plot; set autoplot = 0", 1, False),
    ("F = copy(@0.F)", 0, True),
    ("%b = Gaussian(~{1+1}, {1}, ~1)\nF = %b", 1, False)])
def test_model_commands_of_scripts_are_imported_or_reported(tmp_path, model, imported, warned):
    """1.7.2 audit PLG-MISC-10."""
    prepared, warnings = parse_text(tmp_path, POINTS + "%a = Gaussian(~1, ~1, ~1)\n" + model + "\n")
    assert len(prepared[0][1]) == imported
    assert bool(warnings) == warned, warnings


def test_missing_points_and_files_added_by_scripts(tmp_path):
    _prepared, warnings = parse_text(tmp_path, "M=5\n" + POINTS)
    assert any("2 data points" in text for text in warnings)
    (tmp_path / "x.dat").write_text("0 1\n1 2\n2 1\n")
    prepared, warnings = parse_text(tmp_path, "@+ < 'x.dat'\n@+ < 'x.dat:1:2::'\n")
    assert [curve.metadata["fityk_dataset"] for curve, _parts in prepared] == [0, 1]
    assert all("not weighted" in text for text in warnings) and len(warnings) == 2


def test_windows_paths_keep_their_drive_letter(tmp_path):
    """1.7.2 audit PLG-MISC-29."""
    _prepared, warnings = parse_text(tmp_path, POINTS + "@1 < 'C:\\data\\new\\x.dat:1:2::'\n")
    assert len(warnings) == 1 and "invalid literal" not in warnings[0] and "x.dat" in warnings[0]


def test_spline_nodes_are_checked(tmp_path):
    """1.7.2 audit PLG-MISC-28."""
    prepared, warnings = parse_text(tmp_path, POINTS + "%a = Spline(1,2, 0,1, 2,3)\nF = %a\n")
    assert not prepared[0][1] and "increasing" in warnings[0]
    prepared, warnings = parse_text(tmp_path, POINTS + "%a = Spline(0,2, 1,1)\nF = %a\n")
    assert len(prepared[0][1]) == 1 and "beyond the spline nodes" in warnings[0]


def test_hostile_expressions_do_not_take_exponential_time(tmp_path):
    """1.7.2 audit PLG-MISC-27: 40 variables would have taken months."""
    chain = "$a0 = 1\n" + "".join(f"$a{i} = $a{i - 1}+$a{i - 1}\n" for i in range(1, 60))
    prepared, _warnings = parse_text(tmp_path, POINTS + chain + "%a = Constant($a59)\nF = %a\n")
    assert prepared[0][1][0].parameters["offset"].value == 2.0**59
    _prepared, warnings = parse_text(
        tmp_path, POINTS + "%a = Constant([" + " " * 100_000 + "x)\nF = %a\n")
    assert len(warnings) == 1


def test_wrong_files_are_input_errors_and_other_encodings_are_read(tmp_path):
    """1.7.2 audit PLG-MISC-5: CurveMole 1.7.2 keeps the plugin enabled for DataValidationError."""
    from curvemole.core.errors import DataValidationError

    for name, content in (("data.txt", b"1 2\n"), ("other.fit", b"1 2\n"), ("broken.fit.gz", b"no gzip"),
                          ("empty.fit", b"# Fityk\n")):
        (tmp_path / name).write_bytes(content)
        with pytest.raises(DataValidationError):
            plugin.parse_project(tmp_path / name)
    source = tmp_path / "latin.fit"
    source.write_bytes("# Fityk script\ntitle = 'caffè'\n".encode("latin-1") + POINTS.encode())
    prepared, warnings = plugin.parse_project(source)
    assert prepared[0][0].name == "caffè" and len(warnings) == 1
