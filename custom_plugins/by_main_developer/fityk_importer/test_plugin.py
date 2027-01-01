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


# --- functions added in 1.3: independent transcription of fityk/tplate.cpp, v1.3.2 ----------

def _gaussian(x, height, center, hwhm):
    return height * np.exp(-math.log(2) * ((x - center) / hwhm) ** 2)


def _lorentzian(x, height, center, hwhm):
    return height / (1 + ((x - center) / hwhm) ** 2)


def _pseudo_voigt(x, height, center, hwhm, shape):
    return (1 - shape) * _gaussian(x, height, center, hwhm) + shape * _lorentzian(x, height, center, hwhm)


def _pearson7(x, height, center, hwhm, shape):
    return height / (1 + ((x - center) / hwhm) ** 2 * (2 ** (1 / shape) - 1)) ** shape


def _pearson7a(x, area, center, hwhm, shape):
    height = area / (hwhm * math.exp(math.lgamma(shape - 0.5) - math.lgamma(shape))
                     * math.sqrt(math.pi / (2 ** (1 / shape) - 1)))
    return _pearson7(x, height, center, hwhm, shape)


def _split(function):
    def split(x, height, center, width1, width2, *shapes):
        left, right = shapes[:1], shapes[1:]
        return np.where(x < center, function(x, height, center, width1, *left),
                        function(x, height, center, width2, *right))
    return split


def _emg(x, a, b, c, d):
    from scipy.special import erfc, erfcx

    side = math.copysign(1, d)
    argument = ((b - x) / c + c / d) / math.sqrt(2) * side
    with np.errstate(all="ignore"):
        # exp(e)*erfc(u) = exp(e - u^2)*erfcx(u), with e - u^2 = -(b-x)^2/(2 c^2).
        direct = np.exp((b - x) / d + c * c / (2 * d * d)) * erfc(argument)
        scaled = np.exp(-(((b - x) / c) ** 2) / 2) * erfcx(argument)
    return a * c * math.sqrt(2 * math.pi) / (2 * abs(d)) * np.where(argument > 1, scaled, direct)


def _lognormal(x, height, center, width, asym):
    asym = 0.001 if abs(asym) < 1e-12 else asym  # bfunc.cpp, more_precomputations
    argument = 2 * asym * (x - center) / width
    with np.errstate(all="ignore"):
        return np.where(argument > -1, height * np.exp(-math.log(2) * (np.log1p(argument) / asym) ** 2), 0)


def _lognormal_a(x, area, center, width, asym):
    height = math.sqrt(math.log(2) / math.pi) * 2 * area / width * math.exp(-asym**2 / 4 / math.log(2))
    return _lognormal(x, height, center, width, asym)


def _doniach_sunjic(x, h, a, f, e):
    return h * np.cos(math.pi * a / 2 + (1 - a) * np.arctan((x - e) / f)) / (f * f + (x - e) ** 2) ** ((1 - a) / 2)


def _sigmoid(x, lower, upper, xmid, wsig):
    with np.errstate(over="ignore"):
        return lower + (upper - lower) / (1 + np.exp((xmid - x) / wsig))


FORMULAS = {
    "SplitGaussian": (_split(_gaussian), [
        (5, 1, 0.5, 2), (-3, -2, -1, 4), (1e-6, 3, 1e-3, 50), (1e8, 0, 7, -0.02)]),
    "SplitLorentzian": (_split(_lorentzian), [
        (5, 1, 0.5, 2), (-3, -2, -1, 4), (1e-6, 3, 1e-3, 50), (1e8, 0, 7, -0.02)]),
    "SplitPseudoVoigt": (_split(_pseudo_voigt), [
        (5, 1, 0.5, 2, 0.3, 0.3), (-3, -2, -1, 4, 0, 0), (1e-6, 3, 1e-3, 50, 1, 1), (9, 0, 7, -0.02, 0.9, 0.9)]),
    "Pearson7": (_pearson7, [
        (5, 1, 0.5, 2), (-3, -2, -1, 0.55), (1e-6, 3, 1e-3, 1), (1e8, 0, 7, 1000), (2, 0, 30, 0.7)]),
    "Pearson7A": (_pearson7a, [
        (5, 1, 0.5, 2), (-3, -2, -1, 0.55), (1e-6, 3, 1e-3, 1), (1e8, 0, 7, 1000), (2, 0, 30, 0.7)]),
    "EMG": (_emg, [
        (5, 1, 0.5, 2), (5, 1, 0.5, -2), (-3, -2, 1, 0.01), (-3, -2, 1, -0.01), (1e8, 0, 0.05, 30), (2, 0, 20, -0.1)]),
    "LogNormal": (_lognormal, [
        (5, 1, 2, 0.1), (5, 1, 2, -0.1), (-3, -2, -1, 0.5), (1e8, 0, 7, 2.99), (2, 0, 3, -2.99), (2, 0, 3, 0),
        (2, 0, 3, 1e-5)]),
    "LogNormalA": (_lognormal_a, [
        (5, 1, 2, 0.1), (5, 1, 2, -0.1), (-3, -2, -1, 0.5), (1e8, 0, 7, 2.99), (2, 0, -3, -2.99), (2, 0, 3, 0)]),
    "DoniachSunjic": (_doniach_sunjic, [
        (5, 0.1, -1, 2), (-3, 0, -0.01, -2), (1e8, 0.95, -20, 0), (1, 0.5, -3, 4)]),
    "Sigmoid": (_sigmoid, [
        (1, 5, 2, 0.5), (1, 5, 2, -0.5), (0, -3, -2, 1e-3), (1e8, -1e8, 0, 40), (-2, -2, 1, 1)]),
    "ExpDecay": (lambda x, a, t: a * np.exp(-x / t), [(5, 2), (-3, 0.1), (1e-6, 1e4)]),
    "Polyline": (lambda x, x1, y1, x2, y2: y1 + (y2 - y1) / (x2 - x1) * (x - x1), [(0, 1, 2, 5), (-3, 4, 1, -2)]),
}
CASES = [(name, values) for name, (_function, sets) in FORMULAS.items() for values in sets]


#: CurveMole before 1.7.1 holds the end values of a two-node spline beyond its nodes.
HOST_EXTENDS_LINES = default_registry().get("cubic_spline").evaluate(
    np.array([2.0]), {"y0": 0.0, "y1": 1.0}, {"x_nodes": [0.0, 1.0]})[0] == 2


def _sum_of(components, x):
    return sum(default_registry().get(c.function_id).evaluate(
        x, {key: p.value for key, p in c.parameters.items()}, c.metadata) for c in components)


def _import_function(tmp_path, name, values, prefix="~"):
    arguments = [prefix + repr(float(v)) for v in values]
    variables = ""
    if name == "SplitPseudoVoigt":
        variables, arguments[4:] = f"$shape = {arguments[4]}\n", ["$shape", "$shape"]
    return parse_text(tmp_path, f"{POINTS}{variables}%f = {name}({', '.join(arguments)})\nF = %f\n")


@pytest.mark.parametrize("name, values", CASES)
def test_added_functions_have_the_values_of_the_fityk_formula(tmp_path, name, values):
    """1.7.2 audit PLG-MISC-30."""
    if name == "Polyline" and not HOST_EXTENDS_LINES:
        pytest.skip("see test_polyline_is_never_wrong_beyond_its_nodes")
    prepared, warnings = _import_function(tmp_path, name, values)
    components = prepared[0][1]
    assert len(components) == (2 if name == "Sigmoid" else 1), warnings
    x = np.unique(np.r_[np.linspace(-60, 60, 1201), np.linspace(-0.1, 0.1, 101) + 1, -2, 0, 3])
    expected = FORMULAS[name][0](x, *values)
    assert np.isfinite(expected).all()
    # Relative at every point; only values below 1e-200 of the maximum, and the
    # cancellation where a sum crosses zero, are judged on the scale of the curve.
    cancels = name in ("Sigmoid", "Polyline", "DoniachSunjic")
    scale = max(np.abs(values)) if name == "Sigmoid" else np.abs(expected).max()
    np.testing.assert_allclose(_sum_of(components, x), expected, rtol=1e-10,
                               atol=(1e-13 if cancels else 1e-200) * scale)


#: cfityk 1.3.2, "set numeric_format = '%.15g'" and "print all: x, %a(x), %b(x), ...".
ADDED_STATE = """\
%a = SplitGaussian(~5, ~1, ~0.5, ~-2)
%b = SplitLorentzian(~5, ~1, ~0.5, ~2)
%c = SplitPseudoVoigt(~5, ~1, ~0.5, ~2, $s, $s)
%d = Pearson7(~5, ~1, ~0.5, ~1.5)
%e = Pearson7A(~5, ~1, ~-0.5, ~1.5)
%f = EMG(~5, ~1, ~0.5, ~2)
%g = EMG(~5, ~1, ~0.5, ~-2)
%h = LogNormal(~5, ~1, ~2, ~0.4)
%i = LogNormalA(~5, ~1, ~-2, ~0.4)
%j = LogNormalA(~5, ~1, ~2, ~0)
%k = DoniachSunjic(~5, ~0.2, ~-0.5, ~1)
%l = Sigmoid(~1, ~5, ~1, ~-0.5)
%m = ExpDecay(~5, ~2)
%n = Polyline(0, 1, 2, 5)
"""
ADDED_VALUES = """\
-3 2.71050543121377e-19 0.0769230769230769 0.0230769230769231 0.0208543150833935 -0.0159831836971331 1.89178068620369e-15 0.437504662770061 0 -0.0424609018676939 3.42760721739575e-05 0.162804073844182 4.99865859947813 22.4084453516903 -5
-1 7.62939453125e-05 0.294117647058824 0.0882886998793658 0.149114257536881 -0.114284288913014 9.39255918850247e-05 1.18915582344719 6.6911473122531e-05 -0.496274355900301 0.145973880327936 0.545819381494575 4.92805516015163 8.24360635350064 -1
0 0.3125 1 0.51875 0.81560478333331 -0.625096581889537 0.0651551912791293 1.88221347833986 1.6144418556665 -1.35750479771374 1.1734821737387 1.65759927971671 4.52318831191153 5 1
0.5 2.5 2.5 2.5 2.5 -1.9160523413522 0.438544674232596 1.94709363599403 4.02983722741074 -1.91957229559873 1.97475241490161 3.8779364511778 3.92423431452002 3.89400391535702 2
1 5 5 5 5 -3.8321046827044 1.29728071981716 1.29728071981716 5 -2.21689752586392 2.34859319674913 8.27942785987195 3 3.03265329856317 3
1.5 4.78801640349287 4.70588235294118 4.76337618832736 2.5 -1.9160523413522 1.94709363599403 0.438544674232596 4.32941142566045 -1.78674723581624 1.97509464314104 6.27463298421783 2.07576568547998 2.36183276370507 4
2 4.20448207626857 4 4.143137453388 0.81560478333331 -0.625096581889537 1.88221347833986 0.0651551912791293 3.0617220279154 -0.715810431095643 1.17511009494409 3.84620201582111 1.47681168808847 1.83939720585721 5
4 1.05112051906714 1.53846153846154 1.19732282488546 0.0479749113371053 -0.0367689764774499 0.721323240320821 2.97335303926414e-09 0.338334403014316 0 0.00467351194172786 1.41541183991059 1.00989049262654 0.676676416183064 9
9 7.62939453125e-05 0.294117647058824 0.0882886998793658 0.00268466557071006 -0.00205758390100266 0.0592098174533252 1.97121314281707e-57 0.000667130040902937 0 1.81089523931006e-19 0.593456467468862 1.00000045014065 0.0555449826912115 19
"""


def test_added_functions_have_the_values_printed_by_fityk(tmp_path):
    prepared, warnings = parse_text(tmp_path, POINTS + "$s = ~0.3\n" + ADDED_STATE
                                    + "F = " + " + ".join(f"%{n}" for n in "abcdefghijklmn") + "\n")
    assert not [text for text in warnings if "$s" not in text]
    table = np.array([[float(v) for v in line.split()] for line in ADDED_VALUES.splitlines()])
    for name, expected in zip("abcdefghijklmn", table.T[1:], strict=True):
        parts = [c for c in prepared[0][1] if c.name.split()[0] == name]
        rows = (table[:, 0] >= 0) & (table[:, 0] <= 2) if name == "n" and not HOST_EXTENDS_LINES else slice(None)
        np.testing.assert_allclose(_sum_of(parts, table[rows, 0]), expected[rows], rtol=1e-12, err_msg=name)


@pytest.mark.parametrize("definition, reason", [
    ("SplitPearson7(~1, ~1, ~1, ~2, ~2, ~2)", "Unsupported function"),
    ("SplitVoigt(~1, ~1, ~1, ~2, ~0.1, ~0.1)", "Unsupported function"),
    ("PielaszekCube(~1, ~1, ~300, ~150)", "Unsupported function"),
    ("FCJAsymm(~1, ~1, ~1, ~0.5, ~0.1, ~0.1)", "Unsupported function"),
    ("Polyline(0, 1, 1, 2, 2, 5)", "two nodes"),
    ("SplitPseudoVoigt(~1, ~1, ~1, ~2, ~0.5, ~0.5)", "different parameters"),
    ("SplitPseudoVoigt(~1, ~1, ~1, ~2, 0.5, 0.4)", "different parameters"),
    ("SplitPseudoVoigt(~1, ~1, ~1, ~2, 1.5, 1.5)", "outside the range"),
    ("SplitGaussian(~1, ~1, ~0, ~2)", "hwhm1 must not be zero"),
    ("Pearson7(~1, ~1, ~1, ~0.52)", "shape is outside the range"),
    ("Pearson7(~1, ~1, ~1, ~-1)", "shape is outside the range"),
    ("Pearson7A(~1, ~1, ~1, ~2000)", "shape is outside the range"),
    ("EMG(~1, ~1, ~-1, ~2)", "c must be positive"),
    ("EMG(~1, ~1, ~1, ~0)", "d must not be zero"),
    ("LogNormal(~1, ~1, ~1, ~3.1)", "asym is outside the range"),
    ("LogNormal(~1, ~1, ~1, ~1e-9)", "asym is outside the range"),
    ("DoniachSunjic(~1, ~0.1, ~1, ~1)", "tail"),
    ("DoniachSunjic(~1, ~0.97, ~-1, ~1)", "a is outside the range"),
    ("Sigmoid(~0, ~1, ~1, ~0)", "wsig must not be zero"),
    ("ExpDecay(~1, ~-2)", "t must be positive")])
def test_functions_without_an_exact_equivalent_are_reported(tmp_path, definition, reason):
    prepared, warnings = parse_text(tmp_path, f"{POINTS}%f = {definition}\nF = %f\n")
    assert not prepared[0][1]
    assert len(warnings) == 1 and reason in warnings[0] and definition.split("(")[0] in warnings[0]


def test_functions_redefined_in_the_file_are_not_taken_for_the_builtin_ones(tmp_path):
    text = POINTS + "%f = ExpDecay(~1, ~2)\nF = %f\n"
    prepared, warnings = parse_text(tmp_path, "# define ExpDecay(a=0, t=1) = a*exp(-x/t)\n" + text)
    assert len(prepared[0][1]) == 1 and not warnings
    prepared, warnings = parse_text(
        tmp_path, "undefine ExpDecay\ndefine ExpDecay(a=1, t=2) = a*exp(-x^2/t)\n" + text)
    assert not prepared[0][1] and "redefined" in warnings[0]


def _single(tmp_path, text):
    prepared, warnings = parse_text(tmp_path, POINTS + text + "\nF = %f\n")
    return prepared[0][1], warnings


def test_limits_and_fixed_values_of_the_added_functions(tmp_path):
    def limits(component, name):
        parameter = component.parameters[name]
        return parameter.minimum, parameter.maximum

    (peak,), warnings = _single(
        tmp_path, "%f = SplitGaussian(~5 [0:9], ~1 [0:2], ~-0.5 [-3:-0.1], 2)")
    assert limits(peak, "center") == (0, 2) and limits(peak, "fwhm_left") == (0.2, 6)
    assert peak.parameters["fwhm_right"].fixed and not peak.parameters["area"].fixed
    assert len(warnings) == 1 and "limits of height" in warnings[0]

    (peak,), warnings = _single(tmp_path, "%f = Pearson7A(~5 [1:9], 1, ~0.5, ~2 [1:5])")
    assert limits(peak, "area") == (1, 9) and limits(peak, "m") == (1, 5) and not warnings
    assert peak.parameters["center"].fixed

    (peak,), warnings = _single(tmp_path, "%f = EMG(5, ~1, 0.5, ~-2 [-4:-1])")
    assert peak.function_id == "hypermet" and limits(peak, "tail_slope") == (1, 4) and not warnings
    assert peak.parameters["area"].fixed and peak.parameters["tail_fraction"].fixed

    (peak,), warnings = _single(tmp_path, "%f = LogNormalA(~5, ~1, ~-2, ~0.1 [-0.2:0.3])")
    assert limits(peak, "rho") == pytest.approx((math.exp(-0.3), math.exp(0.2))) and not warnings

    (peak,), warnings = _single(tmp_path, "%f = DoniachSunjic(5, ~0.1 [0:0.3], ~-2 [-4:-1], ~1)")
    assert limits(peak, "gamma") == (1, 4) and limits(peak, "alpha") == (0, 0.3)
    assert len(warnings) == 1 and "h was fixed" in warnings[0] and not peak.parameters["amplitude"].fixed

    (offset, step), warnings = _single(tmp_path, "%f = Sigmoid(~1 [0:3], ~5, ~1, ~0.5)")
    assert limits(offset, "offset") == (0, 3) and offset.is_background and not step.is_background
    assert not offset.parameters["offset"].fixed and not step.parameters["amplitude"].fixed and not warnings
    (step,), warnings = _single(tmp_path, "%f = Sigmoid(0, ~5, ~1, ~0.5)")
    assert step.parameters["amplitude"].value == 5 and not step.parameters["amplitude"].fixed and not warnings
    _parts, warnings = _single(tmp_path, "%f = Sigmoid(~1, 5, ~1, ~0.5)")
    assert len(warnings) == 1 and "upper was fixed" in warnings[0]


def test_shared_variables_of_the_added_functions(tmp_path):
    (peak,), warnings = _single(
        tmp_path, "$w = ~0.5\n$s = ~0.3 [0:1]\n%f = SplitPseudoVoigt(~5, ~1, $w, $w, $s, $s)")
    assert not warnings  # one width, linked; one shape
    assert peak.parameters["fwhm_right"].link.endswith("fwhm_left}")
    prepared, warnings = parse_text(
        tmp_path, POINTS + "$t = ~2\n%f = ExpDecay(~1, $t)\n%g = ExpDecay(~3, $t)\nF = %f + %g\n")
    first, second = prepared[0][1]
    assert not warnings and first.id in second.parameters["tau"].link
    _parts, warnings = _single(tmp_path, "$v = ~2\n%f = Sigmoid($v, $v, ~1, ~0.5)")
    assert len(warnings) == 1 and "$v was shared" in warnings[0]
    _parts, warnings = _single(tmp_path, "$v = ~2\n$u = $v*2\n%f = EMG(~1, ~1, $v, $u)")
    assert len(warnings) == 1 and "d was computed from other parameters" in warnings[0]


def test_omitted_arguments_get_the_defaults_of_fityk(tmp_path):
    (peak,), warnings = _single(tmp_path, "%f = Pearson7(height=~1, center=~2, hwhm=~3)")
    assert peak.parameters["m"].value == 2 and not peak.parameters["m"].fixed and not warnings


def test_emg_tail_that_fityk_sets_to_zero_is_reported(tmp_path):
    points = "".join(f"X[{i}]={i}, Y[{i}]=1, S[{i}]=1, A[{i}]=1\n" for i in range(60))
    for d, center, warned in ((20, 1, True), (-20, 58, True), (0.5, 1, False), (20, 45, False)):
        _prepared, warnings = parse_text(tmp_path, f"{points}%f = EMG(~1, ~{center}, ~0.5, ~{d})\nF = %f\n")
        assert bool(warnings) == warned, (d, warnings)


def test_projects_with_the_added_functions_are_saved_and_reopened(tmp_path):
    from curvemole.core.serialization import load_project, save_project

    source = tmp_path / "added.fit"
    source.write_text("# Fityk\n" + POINTS + "$s = ~0.3\n" + ADDED_STATE
                      + "F = " + " + ".join(f"%{n}" for n in "abcdefghijklmn") + "\n")
    project = Project()
    plugin.import_fityk(SimpleNamespace(path=source, project=project, data={}))
    curve, = project.curves
    save_project(project, tmp_path / "added.fitproj")
    restored = load_project(tmp_path / "added.fitproj")
    x = np.linspace(-5, 5, 101)
    np.testing.assert_array_equal(restored.model_for(curve.id).evaluate(x, curve_id=curve.id),
                                  project.model_for(curve.id).evaluate(x, curve_id=curve.id))


#: The definitions written by cfityk 1.3.2 ("info state") for the functions that are converted.
FITYK_DEFINITIONS = """\
Constant(a=avgy) = a
Linear(a0=intercept, a1=slope) = a0 + a1 * x
Quadratic(a0=intercept, a1=slope, a2=0) = a0 + a1*x + a2*x^2
Cubic(a0=intercept, a1=slope, a2=0, a3=0) = a0 + a1*x + a2*x^2 + a3*x^3
Polynomial4(a0=intercept, a1=slope, a2=0, a3=0, a4=0) = a0 + a1*x + a2*x^2 + a3*x^3 + a4*x^4
Polynomial5(a0=intercept, a1=slope, a2=0, a3=0, a4=0, a5=0) = a0 + a1*x + a2*x^2 + a3*x^3 + a4*x^4 + a5*x^5
Polynomial6(a0=intercept, a1=slope, a2=0, a3=0, a4=0, a5=0, a6=0) = a0 + a1*x + a2*x^2 + a3*x^3 + a4*x^4 + a5*x^5 + a6*x^6
Gaussian(height, center, hwhm) = height*exp(-ln(2)*((x-center)/hwhm)^2)
SplitGaussian(height, center, hwhm1=hwhm, hwhm2=hwhm) = x<center ? Gaussian(height,center,hwhm1) : Gaussian(height,center,hwhm2)
Lorentzian(height, center, hwhm) = height/(1+((x-center)/hwhm)^2)
Pearson7(height, center, hwhm, shape=2) = height/(1+((x-center)/hwhm)^2*(2^(1/shape)-1))^shape
PseudoVoigt(height, center, hwhm, shape=0.5[0:1]) = height*((1-shape)*exp(-ln(2)*((x-center)/hwhm)^2)+shape/(1+((x-center)/hwhm)^2))
EMG(a=height, b=center, c=hwhm*0.8, d=hwhm*0.08) = a*c*(2*pi)^0.5/(2*d) * exp((b-x)/d + c^2/(2*d^2)) * (abs(d)/d - erf((b-x)/(2^0.5*c) + c/(2^0.5*d)))
DoniachSunjic(h=height, a=0.1, f=1, e=center) = h * cos(pi*a/2 + (1-a)*atan((x-e)/f)) / (f^2+(x-e)^2)^((1-a)/2)
LogNormal(height, center, width=2*hwhm, asym=0.1) = height*exp(-ln(2)*(ln(2.0*asym*(x-center)/width+1)/asym)^2)
GaussianA(area, center, hwhm) = Gaussian(area/hwhm/sqrt(pi/ln(2)), center, hwhm)
LogNormalA(area, center, width=2*hwhm, asym=0.1) = LogNormal(sqrt(ln(2)/pi)*(2*area/width)*exp(-asym^2/4/ln(2)), center, width, asym)
LorentzianA(area, center, hwhm) = Lorentzian(area/hwhm/pi, center, hwhm)
Pearson7A(area, center, hwhm, shape=2) = Pearson7(area/(hwhm*exp(lgamma(shape-0.5)-lgamma(shape))*sqrt(pi/(2^(1/shape)-1))), center, hwhm, shape)
PseudoVoigtA(area, center, hwhm, shape=0.5[0:1]) = GaussianA(area*(1-shape), center, hwhm) + LorentzianA(area*shape, center, hwhm)
Sigmoid(lower, upper, xmid, wsig) = lower + (upper-lower)/(1+exp((xmid-x)/wsig))
SplitLorentzian(height, center, hwhm1=hwhm, hwhm2=hwhm) = x < center ? Lorentzian(height, center, hwhm1) : Lorentzian(height, center, hwhm2)
SplitPseudoVoigt(height, center, hwhm1=hwhm, hwhm2=hwhm, shape1=0.5[0:1], shape2=0.5[0:1]) = x < center ? PseudoVoigt(height, center, hwhm1, shape1) : PseudoVoigt(height, center, hwhm2, shape2)
ExpDecay(a=0, t=1) = a*exp(-x/t)
"""
USES = {
    "Constant": "~1", "Linear": "~1, ~2", "Quadratic": "~1, ~2, ~3", "Cubic": "~1, ~2, ~3, ~4",
    "Polynomial4": "~1, ~2, ~3, ~4, ~5", "Polynomial5": "~1, ~2, ~3, ~4, ~5, ~6",
    "Polynomial6": "~1, ~2, ~3, ~4, ~5, ~6, ~7", "Gaussian": "~5, ~1, ~2", "GaussianA": "~5, ~1, ~2",
    "Lorentzian": "~5, ~1, ~2", "LorentzianA": "~5, ~1, ~2", "PseudoVoigt": "~5, ~1, ~2, ~0.3",
    "PseudoVoigtA": "~5, ~1, ~2, ~0.3", "SplitGaussian": "~5, ~1, ~2, ~3", "SplitLorentzian": "~5, ~1, ~2, ~3",
    "SplitPseudoVoigt": "~5, ~1, ~2, ~3, 0.3, 0.3", "Pearson7": "~5, ~1, ~2, ~3", "Pearson7A": "~5, ~1, ~2, ~3",
    "EMG": "~5, ~1, ~2, ~3", "DoniachSunjic": "~5, ~0.1, ~-1, ~2", "LogNormal": "~5, ~1, ~2, ~0.1",
    "LogNormalA": "~5, ~1, ~2, ~0.1", "Sigmoid": "~0, ~1, ~2, ~3", "ExpDecay": "~1, ~2",
    "Voigt": "~5, ~1, ~2, ~0.1", "VoigtA": "~5, ~1, ~2, ~0.1", "Spline": "0, 1, 2, 3", "Polyline": "0, 1, 2, 3"}


def _values(components):
    return [(c.function_id, {key: p.value for key, p in c.parameters.items()}) for c in components]


@pytest.mark.parametrize("name", USES)
def test_a_redefined_builtin_function_is_reported_unless_it_is_the_same(tmp_path, name):
    use = f"%f = {name}({USES[name]})\n"
    plain, warnings = parse_text(tmp_path, POINTS + use + "F = %f\n")
    assert plain[0][1] and not warnings

    def imported(before, after=""):
        prepared, notes = parse_text(tmp_path, POINTS + before + use + after + "F = %f\n")
        if prepared[0][1]:
            assert _values(prepared[0][1]) == _values(plain[0][1]) and not notes
            return True
        assert len(notes) == 1 and f"{name} was redefined" in notes[0]
        return False

    other = f"undefine {name}\ndefine {name}(p, q=1) = p*x^2+q\n"
    assert not imported(other)
    assert not imported(other.replace("define", "def"))
    assert not imported(f"undefine Other, {name}\ndefine {name}(p, q=1) = p*x^2+q\n")
    assert imported(other + "reset\n")
    assert imported("", other)  # created before the definition
    assert imported("undefine Unused\ndefine Unused(a) = a*x\n")
    own = [line for line in FITYK_DEFINITIONS.splitlines() if line.startswith(name + "(")]
    assert bool(own) == (name not in ("Voigt", "VoigtA", "Spline", "Polyline"))
    for line in own:
        assert imported(f"undefine {name}\ndefine {line}\n")
        assert imported(f"undefine {name}\ndefine {line.replace(' ', '')}\n")
        assert not imported(f"undefine {name}\ndefine {line}*2\n")


def test_redefined_defaults_and_functions_used_by_a_definition(tmp_path):
    formula = "height*((1-shape)*exp(-ln(2)*((x-center)/hwhm)^2)+shape/(1+((x-center)/hwhm)^2))"
    define = f"undefine PseudoVoigt\ndefine PseudoVoigt(height, center, hwhm, shape=0.9) = {formula}\n"
    parts, warnings = _single(tmp_path, define + "%f = PseudoVoigt(~1, ~1, ~1, ~0.3)")
    assert parts and not warnings
    parts, warnings = _single(tmp_path, define + "%f = PseudoVoigt(height=~1, center=~1, hwhm=~1)")
    assert not parts and "redefined" in warnings[0]
    # The text of GaussianA is the standard one, but it calls another Gaussian.
    text = ("undefine GaussianA, Gaussian\ndefine Gaussian(height, center, hwhm) = height*x\n"
            "define GaussianA(area, center, hwhm) = Gaussian(area/hwhm/sqrt(pi/ln(2)), center, hwhm)\n")
    parts, warnings = _single(tmp_path, text + "%f = GaussianA(~1, ~1, ~1)")
    assert not parts and "GaussianA was redefined" in warnings[0]


def test_state_with_a_redefined_function_keeps_the_others(tmp_path):
    """Definitions and functions written by cfityk 1.3.2 ("info state")."""
    state = ("undefine Linear\n# define Constant(a=avgy) = a\n"
             "define Linear(a0, a1) = a0+a1*x^2\n"
             "$_1 = ~1\n$_2 = ~2\n$_3 = ~3\n"
             "%a = Linear($_1, $_2)\n%b = Gaussian($_1, $_2, $_3)\n@0: F = %a + %b\n")
    prepared, warnings = parse_text(tmp_path, POINTS + state)
    assert [c.name for c in prepared[0][1]] == ["b"]
    assert len(warnings) == 1 and "%a: Linear was redefined" in warnings[0]


def _spline_before_1_7_1(x, p, metadata):
    return np.interp(x, metadata["x_nodes"], [p["y0"], p["y1"]])


@pytest.mark.parametrize("old_host", [False, True])
@pytest.mark.parametrize("nodes, flag, beyond", [
    ((0, 1, 2, 5), 1, False), ((-1, 1, 3, 5), 1, False), ((0, 1, 1.5, 5), 1, True), ((0.5, 1, 2, 5), 1, True),
    ((0, 1, 1.5, 5), 0, True),  # an excluded point can be included later
    ((0, 1, 1.5, 1), 1, True)])  # equal values can differ after a fit
def test_polyline_is_never_wrong_beyond_its_nodes(tmp_path, monkeypatch, old_host, nodes, flag, beyond):
    if old_host:
        monkeypatch.setattr(default_registry().get("cubic_spline"), "evaluator", _spline_before_1_7_1)
    points = POINTS.replace("A[2]=1", f"A[2]={flag}")
    prepared, warnings = parse_text(
        tmp_path, f"{points}%f = Polyline({', '.join(f'~{v}' for v in nodes)})\nF = %f\n")
    curve, components = prepared[0]
    if beyond and (old_host or not HOST_EXTENDS_LINES):
        assert not components and len(warnings) == 1 and "Polyline: the data extend beyond" in warnings[0]
    else:
        x1, y1, x2, y2 = nodes
        np.testing.assert_allclose(_sum_of(components, curve.x), y1 + (y2 - y1) / (x2 - x1) * (curve.x - x1),
                                   rtol=1e-12)
        assert not warnings
