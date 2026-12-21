"""Scientific checks for the extended set of built-in fit functions (#116)."""

from __future__ import annotations

import math
import warnings

import numpy as np
import pytest
from scipy import stats
from scipy.integrate import quad

from curvemole import Component, Curve, Fitter, Model
from curvemole.core.function_catalog import CATEGORIES, CUSTOM_PLUGINS, function_category
from curvemole.core.functions import builtin_definitions, builtin_identifiers
from curvemole.core.functions_extra import numeric_fwhm
from curvemole.core.initialization import (
    PeakSuggestion,
    component_from_suggestion,
    initialise_peak_component,
)
from curvemole.core.method_docs import MethodDoc
from curvemole.core.registry import default_registry

DEFINITIONS = {definition.identifier: definition for definition in builtin_definitions()}
NEW_IDENTIFIERS = [identifier for identifier in DEFINITIONS if identifier not in {
    "gaussian", "lorentzian", "voigt", "pseudo_voigt", "constant", "linear", "polynomial", "cubic_spline",
    "tabulated_background"}]  # the automatic background is tested in test_tabulated_background.py
AREA_PEAKS = [d.identifier for d in DEFINITIONS.values() if d.kind == "peak" and "area" in d.derived]
FWHM_PEAKS = [d.identifier for d in DEFINITIONS.values() if d.kind == "peak" and "FWHM" in d.derived]

#: Non-default shape parameters exercising asymmetry and tails.
SHAPES = {
    "pearson_vii": {"area": 2.5, "center": 1.0, "fwhm": 0.8, "m": 1.7},
    "moffat": {"area": 2.5, "center": 1.0, "alpha": 0.6, "beta": 3.0},
    "logistic_peak": {"area": 2.5, "center": 1.0, "fwhm": 0.8},
    "pearson_iv": {"area": 2.5, "center": 1.0, "width": 0.7, "m": 2.5, "nu": 1.5},
    "split_pseudo_voigt": {"area": 2.5, "center": 1.0, "fwhm_left": 0.5, "fwhm_right": 1.3, "eta": 0.3},
    "split_gaussian": {"area": 2.5, "center": 1.0, "fwhm_left": 0.5, "fwhm_right": 1.3},
    "split_lorentzian": {"area": 2.5, "center": 1.0, "fwhm_left": 0.5, "fwhm_right": 1.3},
    "exp_modified_gaussian": {"area": 2.5, "center": 1.0, "sigma": 0.3, "tau": 0.7},
    "skew_normal": {"area": 2.5, "center": 1.0, "sigma": 0.6, "alpha": 3.0},
    "asymmetric_gaussian": {"area": 2.5, "center": 1.0, "fwhm": 0.8, "asymmetry": 1.2},
    "asymmetric_lorentzian": {"area": 2.5, "center": 1.0, "fwhm": 0.8, "asymmetry": -1.2},
    "lognormal_peak": {"area": 2.5, "center": 1.0, "fwhm": 0.8, "rho": 1.8},
    "tch_pseudo_voigt": {"area": 2.5, "center": 1.0, "fwhm_g": 0.6, "fwhm_l": 0.4},
    "hypermet": {"area": 2.5, "center": 1.0, "sigma": 0.3, "tail_fraction": 0.3, "tail_slope": 0.8},
    "breit_wigner_fano": {"height": 2.0, "center": 1.0, "gamma": 0.4, "q": -8.0},
    "doniach_sunjic": {"amplitude": 2.0, "center": 1.0, "gamma": 0.4, "alpha": 0.15},
}


def numerical_peak_quantities(definition, parameters, metadata, grid):
    """Grid FWHM of |f| (independent of the implementation's numeric_fwhm)."""
    values = np.abs(definition.evaluate(grid, parameters, metadata))
    index = int(np.argmax(values))
    half = values[index] / 2
    left = np.flatnonzero(values[:index] < half)[-1]
    right = index + np.flatnonzero(values[index:] < half)[0]
    left_x = np.interp(half, values[left:left + 2], grid[left:left + 2])
    right_x = np.interp(half, values[right - 1:right + 1][::-1], grid[right - 1:right + 1][::-1])
    return {"FWHM": float(right_x - left_x)}


def evaluate(identifier, x, parameters, metadata=None):
    return DEFINITIONS[identifier].evaluate(np.asarray(x, dtype=float), parameters, metadata or {})


def defaults(identifier, metadata=None):
    return {spec.name: spec.default for spec in DEFINITIONS[identifier].specs(metadata)}


def test_about_thirty_new_functions_with_categories_keywords_and_docs():
    assert len(NEW_IDENTIFIERS) >= 30
    assert builtin_identifiers() == frozenset(DEFINITIONS)
    for definition in DEFINITIONS.values():
        assert function_category(definition) in CATEGORIES
        assert function_category(definition) != CUSTOM_PLUGINS
        assert definition.keywords, definition.identifier
        assert isinstance(definition.doc, MethodDoc), definition.identifier
        assert definition.doc.good_for and definition.doc.avoid_when, definition.identifier
        names = {spec.name for spec in definition.specs(
            {"x_nodes": [0, 1]} if definition.identifier == "cubic_spline" else {})}
        assert set(definition.doc.parameters) & names, definition.identifier


def test_historical_order_is_preserved():
    assert list(DEFINITIONS)[:8] == ["gaussian", "lorentzian", "voigt", "pseudo_voigt",
                                    "constant", "linear", "polynomial", "cubic_spline"]


@pytest.mark.parametrize("identifier", AREA_PEAKS)
def test_area_parameter_is_the_integral(identifier):
    parameters = SHAPES.get(identifier, {**defaults(identifier), "area": 2.5})

    def integrand(value):
        return float(evaluate(identifier, [value], parameters)[0])

    centre = parameters["center"]
    total = (quad(integrand, -np.inf, centre, limit=400, epsabs=1e-12)[0]
             + quad(integrand, centre, np.inf, limit=400, epsabs=1e-12)[0])
    assert total == pytest.approx(parameters["area"], rel=2e-6)
    assert DEFINITIONS[identifier].derived_values(parameters)["area"] == parameters["area"]


@pytest.mark.parametrize("identifier", FWHM_PEAKS)
def test_derived_fwhm_matches_numerical_fwhm(identifier):
    parameters = SHAPES.get(identifier, defaults(identifier))
    reported = DEFINITIONS[identifier].derived_values(parameters)["FWHM"]
    x = np.linspace(parameters["center"] - 40, parameters["center"] + 40, 800001)
    measured = numerical_peak_quantities(DEFINITIONS[identifier], parameters, {}, x)["FWHM"]
    assert reported == pytest.approx(measured, abs=2e-4, rel=3e-4)
    refined = numeric_fwhm(DEFINITIONS[identifier].evaluator, parameters,
                           parameters["center"] - 40, parameters["center"] + 40)
    # The Voigt FWHM is the Olivero-Longbothum approximation (0.02%).
    assert reported == pytest.approx(refined, rel=3e-4 if identifier == "voigt" else 1e-6)


x = np.linspace(-15, 17, 4001)


def test_pearson_vii_limits():
    lorentzian = evaluate("lorentzian", x, {"area": 2, "center": 1, "gamma": 0.4})
    assert evaluate("pearson_vii", x, {"area": 2, "center": 1, "fwhm": 0.8, "m": 1}) == pytest.approx(lorentzian, rel=1e-12)
    gaussian = evaluate("gaussian", x, {"area": 2, "center": 1, "sigma": 0.8 / 2.354820045})
    large_m = evaluate("pearson_vii", x, {"area": 2, "center": 1, "fwhm": 0.8, "m": 1000})
    assert np.max(np.abs(large_m - gaussian)) < 2e-3 * np.max(gaussian)


def test_moffat_equals_pearson_vii_and_beta_one_is_lorentzian():
    beta, alpha = 3.0, 0.6
    fwhm = DEFINITIONS["moffat"].derived_values({"area": 1, "center": 0, "alpha": alpha, "beta": beta})["FWHM"]
    assert evaluate("moffat", x, {"area": 1, "center": 0, "alpha": alpha, "beta": beta}) == pytest.approx(
        evaluate("pearson_vii", x, {"area": 1, "center": 0, "fwhm": fwhm, "m": beta}), rel=1e-10)
    assert evaluate("moffat", x, {"area": 1, "center": 0, "alpha": 0.5, "beta": 1}) == pytest.approx(
        evaluate("lorentzian", x, {"area": 1, "center": 0, "gamma": 0.5}), rel=1e-10)


def test_pearson_iv_symmetric_limit_and_mode():
    width, m = 0.7, 2.5
    fwhm = 2 * width * math.sqrt(2 ** (1 / m) - 1)
    assert evaluate("pearson_iv", x, {"area": 1, "center": 0.5, "width": width, "m": m, "nu": 0}) == pytest.approx(
        evaluate("pearson_vii", x, {"area": 1, "center": 0.5, "fwhm": fwhm, "m": m}), rel=1e-9)
    skewed = SHAPES["pearson_iv"]
    grid = np.linspace(-1, 3, 400001)
    assert grid[np.argmax(evaluate("pearson_iv", grid, skewed))] == pytest.approx(skewed["center"], abs=1e-4)


def test_split_profiles_reduce_to_symmetric_ones():
    pv = evaluate("pseudo_voigt", x, {"area": 2, "center": 1, "fwhm": 0.9, "eta": 0.3})
    split = evaluate("split_pseudo_voigt", x, {"area": 2, "center": 1, "fwhm_left": 0.9, "fwhm_right": 0.9, "eta": 0.3})
    assert split == pytest.approx(pv, rel=1e-12)
    assert evaluate("split_gaussian", x, {"area": 2, "center": 1, "fwhm_left": 0.9, "fwhm_right": 0.9}) == pytest.approx(
        evaluate("gaussian", x, {"area": 2, "center": 1, "sigma": 0.9 / 2.354820045}), rel=1e-8)
    assert evaluate("split_lorentzian", x, {"area": 2, "center": 1, "fwhm_left": 0.9, "fwhm_right": 0.9}) == pytest.approx(
        evaluate("lorentzian", x, {"area": 2, "center": 1, "gamma": 0.45}), rel=1e-12)
    # Continuous at the centre with unequal widths.
    asymmetric = {"area": 2, "center": 1, "fwhm_left": 0.4, "fwhm_right": 1.6, "eta": 0.5}
    left, right = evaluate("split_pseudo_voigt", [1 - 1e-9, 1 + 1e-9], asymmetric)
    assert left == pytest.approx(right, rel=1e-6)


def test_emg_matches_scipy_and_tends_to_gaussian():
    sigma, tau = 0.3, 0.7
    expected = 2.5 * stats.exponnorm.pdf(x, tau / sigma, loc=1.0, scale=sigma)
    assert evaluate("exp_modified_gaussian", x, {"area": 2.5, "center": 1.0, "sigma": sigma, "tau": tau}) == pytest.approx(
        expected, rel=1e-8, abs=1e-300)
    narrow = evaluate("exp_modified_gaussian", x, {"area": 1, "center": 0, "sigma": 0.5, "tau": 1e-7})
    assert narrow == pytest.approx(evaluate("gaussian", x, {"area": 1, "center": 0, "sigma": 0.5}), rel=1e-5, abs=1e-12)


def test_skew_normal_and_logistic_match_scipy():
    assert evaluate("skew_normal", x, {"area": 2, "center": 1, "sigma": 0.6, "alpha": 3}) == pytest.approx(
        2 * stats.skewnorm.pdf(x, 3, loc=1, scale=0.6), rel=1e-9, abs=1e-300)
    assert evaluate("skew_normal", x, {"area": 2, "center": 1, "sigma": 0.6, "alpha": 0}) == pytest.approx(
        evaluate("gaussian", x, {"area": 2, "center": 1, "sigma": 0.6}), rel=1e-12)
    scale = 0.8 / (2 * math.log(3 + 2 * math.sqrt(2)))
    assert evaluate("logistic_peak", x, {"area": 2, "center": 1, "fwhm": 0.8}) == pytest.approx(
        2 * stats.logistic.pdf(x, loc=1, scale=scale), rel=1e-9, abs=1e-300)


def test_stancik_brauns_symmetric_limits():
    assert evaluate("asymmetric_gaussian", x, {"area": 2, "center": 1, "fwhm": 0.8, "asymmetry": 0}) == pytest.approx(
        evaluate("gaussian", x, {"area": 2, "center": 1, "sigma": 0.8 / 2.354820045}), rel=1e-8)
    assert evaluate("asymmetric_lorentzian", x, {"area": 2, "center": 1, "fwhm": 0.8, "asymmetry": 0}) == pytest.approx(
        evaluate("lorentzian", x, {"area": 2, "center": 1, "gamma": 0.4}), rel=1e-8)
    # Positive asymmetry broadens the low-x side.
    shape = evaluate("asymmetric_gaussian", [0.5, 1.5], {"area": 1, "center": 1, "fwhm": 0.8, "asymmetry": 1.5})
    assert shape[0] > shape[1]


def test_lognormal_mode_and_gaussian_limit():
    grid = np.linspace(-2, 4, 600001)
    parameters = SHAPES["lognormal_peak"]
    values = evaluate("lognormal_peak", grid, parameters)
    assert grid[np.argmax(values)] == pytest.approx(parameters["center"], abs=1e-4)
    near = evaluate("lognormal_peak", x, {"area": 1, "center": 0, "fwhm": 1, "rho": 1 + 1e-6})
    exact = evaluate("lognormal_peak", x, {"area": 1, "center": 0, "fwhm": 1, "rho": 1.0})
    gaussian = evaluate("gaussian", x, {"area": 1, "center": 0, "sigma": 1 / 2.354820045})
    assert exact == pytest.approx(gaussian, rel=1e-8)
    assert near == pytest.approx(gaussian, rel=1e-4, abs=1e-12)
    mirrored = evaluate("lognormal_peak", -grid + 2, {**parameters, "rho": 1 / parameters["rho"]})
    assert mirrored == pytest.approx(values, rel=1e-8, abs=1e-14)


def test_tch_limits():
    gaussian = evaluate("gaussian", x, {"area": 1, "center": 0, "sigma": 0.7 / 2.354820045})
    assert evaluate("tch_pseudo_voigt", x, {"area": 1, "center": 0, "fwhm_g": 0.7, "fwhm_l": 0}) == pytest.approx(gaussian, rel=1e-8)
    lorentz = evaluate("tch_pseudo_voigt", x, {"area": 1, "center": 0, "fwhm_g": 1e-9, "fwhm_l": 0.7})
    assert lorentz == pytest.approx(evaluate("lorentzian", x, {"area": 1, "center": 0, "gamma": 0.35}), rel=1e-4)
    # The TCH total FWHM approximates the exact Voigt FWHM to about 1%.
    from scipy.special import voigt_profile
    sigma, gamma = 0.6 / 2.354820045, 0.2
    voigt = voigt_profile(x, sigma, gamma)
    fwhm = DEFINITIONS["tch_pseudo_voigt"].derived_values({"area": 1, "center": 0, "fwhm_g": 0.6, "fwhm_l": 0.4})["FWHM"]
    measured = numerical_peak_quantities(DEFINITIONS["voigt"], {"area": 1, "center": 0, "sigma": sigma, "gamma": gamma}, {},
                                         np.linspace(-5, 5, 200001))["FWHM"]
    assert fwhm == pytest.approx(measured, rel=0.01)
    assert np.max(voigt) > 0


def test_technique_specific_limits():
    lorentz_height = evaluate("lorentzian", x, {"area": math.pi * 0.4 * 2, "center": 1, "gamma": 0.4})
    bwf = evaluate("breit_wigner_fano", x, {"height": 2, "center": 1, "gamma": 0.4, "q": -1e9})
    assert bwf == pytest.approx(lorentz_height, rel=1e-6)
    ds = evaluate("doniach_sunjic", x, {"amplitude": 2, "center": 1, "gamma": 0.4, "alpha": 0})
    assert ds == pytest.approx(lorentz_height, rel=1e-10)
    tailed = evaluate("doniach_sunjic", [0.0, 2.0], {"amplitude": 1, "center": 1, "gamma": 0.4, "alpha": 0.2})
    assert tailed[1] > tailed[0]  # binding-energy convention: tail to higher x
    fano = evaluate("fano", x, {"amplitude": 0.5, "center": 1, "gamma": 0.4, "q": 0})
    assert np.min(fano) == pytest.approx(0, abs=1e-6)  # q = 0 is a symmetric dip
    assert fano[0] == pytest.approx(0.5, rel=1e-3)
    with pytest.raises(Exception, match="non-zero"):
        evaluate("breit_wigner_fano", x, {"height": 1, "center": 0, "gamma": 1, "q": 0})
    hypermet = evaluate("hypermet", x, {"area": 1, "center": 0, "sigma": 0.5, "tail_fraction": 0, "tail_slope": 1})
    assert hypermet == pytest.approx(evaluate("gaussian", x, {"area": 1, "center": 0, "sigma": 0.5}), rel=1e-12)
    tail = evaluate("hypermet", [-2.0, 2.0], {"area": 1, "center": 0, "sigma": 0.3, "tail_fraction": 0.5, "tail_slope": 1})
    assert tail[0] > 100 * tail[1]  # low-x tail


def test_decays_steps_and_growth():
    t = np.linspace(0, 20, 201)
    assert evaluate("exp_decay", t, {"amplitude": 3, "tau": 2}) == pytest.approx(3 * np.exp(-t / 2))
    assert evaluate("stretched_exponential", t, {"amplitude": 3, "tau": 2, "beta": 1}) == pytest.approx(3 * np.exp(-t / 2))
    two = evaluate("exp_decay_2", t, {"amplitude1": 1, "tau1": 1, "amplitude2": 2, "tau2": 5})
    assert two == pytest.approx(np.exp(-t) + 2 * np.exp(-t / 5))
    three = evaluate("exp_decay_3", t, {"amplitude1": 1, "tau1": 1, "amplitude2": 2, "tau2": 5, "amplitude3": 3, "tau3": 50})
    assert three == pytest.approx(np.exp(-t) + 2 * np.exp(-t / 5) + 3 * np.exp(-t / 50))
    rise = evaluate("rise_decay", t, {"amplitude": 2, "t0": 1, "tau_rise": 0.5, "tau_decay": 4})
    assert rise[t <= 1] == pytest.approx(0)
    assert rise[t > 1] == pytest.approx(2 * (np.exp(-(t[t > 1] - 1) / 4) - np.exp(-(t[t > 1] - 1) / 0.5)))
    temperature = np.array([-5.0, 0.0, 300.0, 600.0])
    assert evaluate("arrhenius", temperature, {"prefactor": 1e6, "ea": 40000}) == pytest.approx(
        [0, 0, 1e6 * math.exp(-40000 / (8.314462618 * 300)), 1e6 * math.exp(-40000 / (8.314462618 * 600))])
    assert evaluate("power_law", [-1.0, 1.0, 3.0], {"amplitude": 2, "x0": 1, "exponent": 1.5}) == pytest.approx(
        [0, 0, 2 * 2 ** 1.5])
    for identifier, width in (("sigmoid", "width"), ("erf_step", "sigma"), ("arctan_step", "width")):
        values = evaluate(identifier, [-1e6, 2.0, 1e6], {"amplitude": 3, "center": 2, width: 0.5})
        assert values == pytest.approx([0, 1.5, 3], abs=1e-5)
    assert evaluate("erf_step", [2.5], {"amplitude": 1, "center": 2, "sigma": 0.5})[0] == pytest.approx(stats.norm.cdf(1))
    assert evaluate("fermi_dirac_edge", [-1e3, 0.0, 1e3], {"amplitude": 2, "center": 0, "kt": 0.025}) == pytest.approx([2, 1, 0])
    assert evaluate("logarithmic_growth", [0.0, 3.0], {"amplitude": 2, "x0": 0, "scale": 1}) == pytest.approx([0, 2 * math.log(4)])
    gompertz = evaluate("gompertz", [-1e6, 1.0, 1e6], {"amplitude": 2, "center": 1, "rate": 3})
    assert gompertz == pytest.approx([0, 2 / math.e, 2])


def test_planck_variants_match_the_planck_law_and_wien():
    h, c, k = 6.62607015e-34, 299792458.0, 1.380649e-23
    temperature = 3200.0
    wavelength = np.linspace(100, 5000, 4901)
    metres = wavelength * 1e-9
    exact = 1 / metres ** 5 / np.expm1(h * c / (metres * k * temperature))
    values = evaluate("planck_wavelength", wavelength, {"amplitude": 7, "temperature": temperature})
    assert values / exact == pytest.approx(np.full_like(values, values[2000] / exact[2000]), rel=1e-8)
    assert wavelength[np.argmax(values)] == pytest.approx(2897771.955 / temperature, abs=1)
    assert np.max(values) == pytest.approx(7, rel=1e-5)
    wavenumber = np.linspace(1, 8000, 8000)
    metres_inv = wavenumber * 100
    exact = metres_inv ** 3 / np.expm1(h * c * metres_inv / (k * temperature))
    values = evaluate("planck_wavenumber", wavenumber, {"amplitude": 7, "temperature": temperature})
    assert values / exact == pytest.approx(np.full_like(values, values[3000] / exact[3000]), rel=1e-8)
    assert wavenumber[np.argmax(values)] == pytest.approx(1.960998 * temperature, abs=1)
    assert evaluate("planck_wavelength", [-1.0, 0.0], {"amplitude": 1, "temperature": 300}) == pytest.approx([0, 0])


def test_chebyshev_maps_domain_and_initialises_from_points():
    definition = DEFINITIONS["chebyshev"]
    metadata = definition.configuration({"order": 3, "x_min": 100.0, "x_max": 300.0})
    parameters = {"c0": 1.0, "c1": -2.0, "c2": 0.5, "c3": 0.25}
    grid = np.linspace(100, 300, 11)
    expected = np.polynomial.chebyshev.chebval((grid - 200) / 100, [1, -2, 0.5, 0.25])
    assert evaluate("chebyshev", grid, parameters, metadata) == pytest.approx(expected)
    points_x, points_y = np.array([120.0, 180.0, 240.0, 290.0]), np.array([1.0, 3.0, 2.0, 5.0])
    configured = definition.configuration_from_points(points_x, points_y, {})
    assert configured["order"] == 3 and configured["x_min"] == 120 and configured["x_max"] == 290
    initial = definition.point_initializer(points_x, points_y, configured)
    assert evaluate("chebyshev", points_x, initial, configured) == pytest.approx(points_y)
    with pytest.raises(Exception, match="x_min < x_max"):
        evaluate("chebyshev", grid, parameters, {"order": 3, "x_min": 1.0, "x_max": 1.0})
    data_option = {option.name: option for option in definition.configuration_specs}["x_max"]
    assert data_option.from_data(grid, grid) == 300


EXTREMES = {
    "pearson_vii": [{"m": 0.55}, {"m": 1000}],
    "moffat": [{"beta": 0.55}, {"beta": 1000}],
    "pearson_iv": [{"m": 0.55, "nu": 100}, {"m": 1000, "nu": -100}],
    "exp_modified_gaussian": [{"tau": 1e-12}, {"tau": 1e6}, {"sigma": 1e-6, "tau": 10}],
    "skew_normal": [{"alpha": 100}, {"alpha": -100}],
    "asymmetric_gaussian": [{"asymmetry": 20}, {"asymmetry": -20}],
    "asymmetric_lorentzian": [{"asymmetry": 20}, {"asymmetry": -20}],
    "lognormal_peak": [{"rho": 0.05}, {"rho": 20}],
    "doniach_sunjic": [{"alpha": 0.95}],
    "hypermet": [{"tail_slope": 1e-9, "tail_fraction": 1}, {"tail_slope": 1e6}],
    "stretched_exponential": [{"beta": 0.01}, {"beta": 5}],
    "exp_decay": [{"tau": 1e-6}],
    "gompertz": [{"rate": 1e6}],
    "planck_wavelength": [{"temperature": 1.0}, {"temperature": 1e9}],
    "planck_wavenumber": [{"temperature": 1.0}, {"temperature": 1e9}],
    "power_law": [{"exponent": -3}, {"exponent": 50}],
}


@pytest.mark.parametrize("identifier", NEW_IDENTIFIERS)
def test_no_nan_or_overflow_at_extremes(identifier):
    metadata = {"order": 3, "x_min": -1e6, "x_max": 1e6} if identifier == "chebyshev" else {}
    base = defaults(identifier, metadata)
    grid = np.concatenate([-np.logspace(6, -6, 300), [0.0], np.logspace(-6, 6, 300)])
    for override in [{}, *EXTREMES.get(identifier, [])]:
        parameters = {**base, **override}
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            values = evaluate(identifier, grid, parameters, metadata)
        assert np.all(np.isfinite(values)), (identifier, override)


def _fit(identifier, truth, start, x_values, noise=0.0, extra=None):
    rng = np.random.default_rng(116)
    y = evaluate(identifier, x_values, truth) + noise * rng.standard_normal(len(x_values))
    model = Model()
    component = Component.create(identifier, initial=start)
    model.add(component)
    for other in extra or ():
        model.add(other)
    result = Fitter().fit_single(Curve("synthetic", x_values, y), model)
    assert result.success
    return component


@pytest.mark.parametrize("identifier,truth,start", [
    ("pearson_vii", {"area": 3, "center": 0.4, "fwhm": 1.2, "m": 2.2}, {"area": 2, "center": 0.2, "fwhm": 1.0, "m": 1.5}),
    ("pearson_iv", {"area": 3, "center": 0.4, "width": 1.0, "m": 2.0, "nu": 1.0}, {"area": 2.5, "center": 0.3, "width": 0.8, "m": 1.6, "nu": 0.5}),
    ("split_pseudo_voigt", {"area": 3, "center": 0.4, "fwhm_left": 0.8, "fwhm_right": 1.6, "eta": 0.4},
     {"area": 2, "center": 0.5, "fwhm_left": 1.0, "fwhm_right": 1.0, "eta": 0.5}),
    ("exp_modified_gaussian", {"area": 3, "center": 0.0, "sigma": 0.5, "tau": 1.2}, {"area": 2, "center": 0.3, "sigma": 0.7, "tau": 0.8}),
    ("skew_normal", {"area": 3, "center": 0.0, "sigma": 1.2, "alpha": 2.5}, {"area": 2, "center": 0.4, "sigma": 1.0, "alpha": 1.0}),
    ("asymmetric_gaussian", {"area": 3, "center": 0.2, "fwhm": 1.4, "asymmetry": 0.8}, {"area": 2, "center": 0.0, "fwhm": 1.0, "asymmetry": 0.0}),
    ("asymmetric_lorentzian", {"area": 3, "center": 0.2, "fwhm": 1.4, "asymmetry": -0.8}, {"area": 2, "center": 0.0, "fwhm": 1.0, "asymmetry": 0.0}),
    ("lognormal_peak", {"area": 3, "center": 0.2, "fwhm": 1.5, "rho": 1.6}, {"area": 2, "center": 0.0, "fwhm": 1.0, "rho": 1.2}),
    ("tch_pseudo_voigt", {"area": 3, "center": 0.2, "fwhm_g": 1.0, "fwhm_l": 0.6}, {"area": 2, "center": 0.0, "fwhm_g": 0.8, "fwhm_l": 0.3}),
    ("hypermet", {"area": 3, "center": 0.2, "sigma": 0.5, "tail_fraction": 0.3, "tail_slope": 1.5},
     {"area": 2.5, "center": 0.1, "sigma": 0.6, "tail_fraction": 0.2, "tail_slope": 1.0}),
    ("breit_wigner_fano", {"height": 3, "center": 0.2, "gamma": 0.8, "q": -6}, {"height": 2, "center": 0.0, "gamma": 1.0, "q": -10}),
    ("doniach_sunjic", {"amplitude": 3, "center": 0.2, "gamma": 0.6, "alpha": 0.15}, {"amplitude": 2, "center": 0.0, "gamma": 0.8, "alpha": 0.05}),
    ("moffat", {"area": 3, "center": 0.2, "alpha": 0.9, "beta": 2.5}, {"area": 2, "center": 0.0, "alpha": 1.0, "beta": 2.0}),
    ("logistic_peak", {"area": 3, "center": 0.2, "fwhm": 1.3}, {"area": 2, "center": 0.0, "fwhm": 1.0}),
    ("fano", {"amplitude": 0.5, "center": 0.2, "gamma": 0.7, "q": 2.0}, {"amplitude": 0.4, "center": 0.0, "gamma": 1.0, "q": 1.5}),
])
def test_synthetic_peak_fit_recovers_parameters(identifier, truth, start):
    component = _fit(identifier, truth, start, np.linspace(-8, 10, 901), noise=1e-4)
    for name, value in truth.items():
        assert component.parameters[name].value == pytest.approx(value, rel=5e-3, abs=5e-3), name


@pytest.mark.parametrize("identifier,truth,start,grid", [
    ("exp_decay_2", {"amplitude1": 2, "tau1": 1.0, "amplitude2": 1, "tau2": 8.0},
     {"amplitude1": 1, "tau1": 0.5, "amplitude2": 1.5, "tau2": 5.0}, np.linspace(0, 40, 801)),
    ("stretched_exponential", {"amplitude": 2, "tau": 3.0, "beta": 0.6}, {"amplitude": 1, "tau": 2.0, "beta": 0.9}, np.linspace(0, 30, 601)),
    ("rise_decay", {"amplitude": 2, "t0": 1.0, "tau_rise": 0.7, "tau_decay": 6.0},
     {"amplitude": 1.5, "t0": 0.8, "tau_rise": 0.5, "tau_decay": 4.0}, np.linspace(0, 40, 801)),
    ("sigmoid", {"amplitude": 2, "center": 1.0, "width": 0.7}, {"amplitude": 1, "center": 0.0, "width": 1.0}, np.linspace(-8, 8, 401)),
    ("erf_step", {"amplitude": 2, "center": 1.0, "sigma": 0.7}, {"amplitude": 1, "center": 0.0, "sigma": 1.0}, np.linspace(-8, 8, 401)),
    ("arctan_step", {"amplitude": 2, "center": 1.0, "width": 0.7}, {"amplitude": 1, "center": 0.0, "width": 1.0}, np.linspace(-8, 8, 401)),
    ("fermi_dirac_edge", {"amplitude": 2, "center": 1.0, "kt": 0.3}, {"amplitude": 1, "center": 0.5, "kt": 0.5}, np.linspace(-4, 4, 401)),
    ("gompertz", {"amplitude": 2, "center": 1.0, "rate": 1.3}, {"amplitude": 1, "center": 0.0, "rate": 1.0}, np.linspace(-6, 8, 401)),
    ("arrhenius", {"prefactor": 1e5, "ea": 30000.0}, {"prefactor": 3e4, "ea": 27000.0}, np.linspace(250, 600, 201)),
    ("planck_wavelength", {"amplitude": 3, "temperature": 2500.0}, {"amplitude": 1, "temperature": 2000.0}, np.linspace(300, 4000, 401)),
    ("planck_wavenumber", {"amplitude": 3, "temperature": 800.0}, {"amplitude": 1, "temperature": 600.0}, np.linspace(50, 6000, 401)),
    ("power_law", {"amplitude": 2, "x0": 0.0, "exponent": 1.7}, {"amplitude": 1, "x0": 0.0, "exponent": 1.0}, np.linspace(0.5, 10, 300)),
    ("logarithmic_growth", {"amplitude": 2, "x0": 0.0, "scale": 0.5}, {"amplitude": 1, "x0": 0.0, "scale": 1.0}, np.linspace(0.1, 20, 300)),
])
def test_synthetic_fit_of_other_functions(identifier, truth, start, grid):
    model_start = dict(start)
    component = _fit(identifier, truth, model_start, grid)
    for name, value in truth.items():
        assert component.parameters[name].value == pytest.approx(value, rel=2e-3, abs=1e-6), name


def test_chebyshev_fit_matches_least_squares():
    grid = np.linspace(400, 900, 201)
    metadata = {"order": 4, "x_min": 400.0, "x_max": 900.0}
    truth = {"c0": 1.0, "c1": 0.3, "c2": -0.2, "c3": 0.05, "c4": 0.01}
    y = DEFINITIONS["chebyshev"].evaluate(grid, truth, metadata)
    model = Model()
    component = Component.create("chebyshev", metadata=metadata)
    model.add(component)
    assert Fitter().fit_single(Curve("baseline", grid, y), model).success
    for name, value in truth.items():
        assert component.parameters[name].value == pytest.approx(value, abs=1e-8)


@pytest.mark.parametrize("identifier", [d.identifier for d in DEFINITIONS.values() if d.peak_estimator is not None])
def test_peak_estimate_reproduces_position_and_height(identifier):
    suggestion = PeakSuggestion(x=50.0, height=4.0, fwhm=2.0, prominence=4.0, sign=1)
    component = component_from_suggestion(suggestion, identifier)
    values = {name: parameter.value for name, parameter in component.parameters.items()}
    grid = np.linspace(20, 80, 60001)
    curve = evaluate(identifier, grid, values)
    index = int(np.argmax(np.abs(curve)))
    assert grid[index] == pytest.approx(50, abs=0.02)
    assert curve[index] == pytest.approx(4.0, rel=1e-3)
    # The same estimate is used for graphical placement and peak finding.
    initialised = initialise_peak_component(Component.create(identifier), suggestion)
    assert {n: p.value for n, p in initialised.parameters.items()} == pytest.approx(values)
    negative = component_from_suggestion(PeakSuggestion(50.0, -4.0, 2.0, 4.0, -1), identifier)
    values = {name: parameter.value for name, parameter in negative.parameters.items()}
    assert np.min(evaluate(identifier, grid, values)) == pytest.approx(-4.0, rel=1e-3)


def test_new_peaks_declare_roles_for_widths_and_scale():
    from curvemole.core.peak_roles import scale_parameter_name, width_parameter_names

    split = DEFINITIONS["split_pseudo_voigt"]
    assert width_parameter_names(split) == ["fwhm_left", "fwhm_right"]
    assert scale_parameter_name(DEFINITIONS["breit_wigner_fano"], {"height", "center", "gamma", "q"}) == "height"
    assert scale_parameter_name(DEFINITIONS["pearson_vii"], {"area", "center", "fwhm", "m"}) == "area"


def test_extended_functions_are_verifiable_in_provenance_and_workers():
    from curvemole.core.provenance import function_records
    from curvemole.core.worker_functions import worker_formula_specs

    registry = default_registry()
    model = Model()
    for identifier in NEW_IDENTIFIERS:
        metadata = {"order": 2} if identifier == "chebyshev" else {}
        model.add(Component.create(identifier, metadata=metadata))
    records = function_records(registry, {"curve": model})
    assert all(record["verifiable"] for record in records.values())
    assert worker_formula_specs(registry, {"curve": model}, ["curve"]) == {}


def test_multi_component_fit_with_jacobian_cache():
    """Several new components fitted together (finite differences reuse unchanged components)."""
    grid = np.linspace(-6, 14, 1201)
    truth = {"split_pseudo_voigt": {"area": 3, "center": 0.0, "fwhm_left": 0.8, "fwhm_right": 1.4, "eta": 0.3},
             "exp_modified_gaussian": {"area": 2, "center": 5.0, "sigma": 0.4, "tau": 0.9},
             "erf_step": {"amplitude": 0.5, "center": 8.0, "sigma": 0.6}}
    y = sum(evaluate(identifier, grid, values) for identifier, values in truth.items())
    model = Model()
    components = {}
    for identifier, values in truth.items():
        start = {name: value * 1.1 if name != "center" else value + 0.2 for name, value in values.items()}
        components[identifier] = Component.create(identifier, initial=start)
        model.add(components[identifier])
    assert Fitter().fit_single(Curve("sum", grid, y), model).success
    for identifier, values in truth.items():
        for name, value in values.items():
            assert components[identifier].parameters[name].value == pytest.approx(value, rel=1e-4, abs=1e-5)


def test_cubic_spline_extrapolates_linearly_with_any_node_count():
    """Audit FUN-3: natural-spline extrapolation is linear, not the end cubic, nor flat."""
    from curvemole.core.functions import _spline

    three = {"y0": 0.0, "y1": 1.0, "y2": 0.0}
    meta = {"x_nodes": [0.0, 1.0, 2.0]}
    from scipy.interpolate import CubicSpline

    spline = CubicSpline([0.0, 1.0, 2.0], [0.0, 1.0, 0.0], bc_type="natural")
    inside = np.linspace(0, 2, 9)
    np.testing.assert_allclose(_spline(inside, three, meta), spline(inside))
    left, right = spline(0.0, 1), spline(2.0, 1)
    np.testing.assert_allclose(_spline(np.array([-5.0, 5.0]), three, meta),
                               [0.0 + left * -5.0, 0.0 + right * 3.0])
    assert float(_spline(np.float64(-1.0), three, meta)) == pytest.approx(-left)
    two = _spline(np.array([-1.0, 0.5, 3.0]), {"y0": 1.0, "y1": 3.0}, {"x_nodes": [0.0, 1.0]})
    np.testing.assert_allclose(two, [-1.0, 2.0, 7.0])
