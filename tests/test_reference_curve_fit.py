"""Values, standard errors and reduced chi-square against scipy.optimize.curve_fit.

An independent reference for the covariance convention: absolute when every
curve has Y errors (or inverse-variance weights), scaled by RSS/(N-k)
otherwise, overridable with ``absolute_sigma``; reduced chi-square only with
a known noise scale. A scale error in the covariance would fail here.
"""
from __future__ import annotations

import math

import numpy as np
import pytest
from scipy.optimize import curve_fit

from curvemole import Component, Curve, Fitter, Model
from curvemole.core.fitting import FitSettings

RTOL_VALUE, RTOL_SE, RTOL_CHI = 1e-5, 1e-3, 1e-6
TIGHT = dict(ftol=1e-14, xtol=1e-14, gtol=1e-14)
S2P = math.sqrt(2 * math.pi)


def gauss(x, area, center, sigma):
    return area * np.exp(-0.5 * ((x - center) / sigma) ** 2) / (sigma * S2P)


def lorentzian(x, area, center, gamma):
    return area * gamma / (math.pi * ((x - center) ** 2 + gamma ** 2))


def two_lorentzians_linear(x, a1, c1, g1, a2, c2, g2, b0, b1):
    return lorentzian(x, a1, c1, g1) + lorentzian(x, a2, c2, g2) + b0 + b1 * x


def curvemole_fit(curve, components, settings=None):
    result = Fitter().fit_single(curve, Model(components=components), settings or FitSettings())
    assert result.success, result.message
    paths = result.free_parameter_paths
    values = np.array([result.parameters[path].value for path in paths])
    errors = np.array([result.parameters[path].standard_error for path in paths])
    return result, values, errors


def assert_matches(values, errors, popt, pcov):
    reference_errors = np.sqrt(np.diag(pcov))
    assert np.max(np.abs(values - popt) / np.abs(popt)) < RTOL_VALUE
    assert np.max(np.abs(errors - reference_errors) / reference_errors) < RTOL_SE


X1 = np.linspace(-5, 5, 151)
_RNG = np.random.default_rng(11)
NOISE = 0.02
Y1 = gauss(X1, 3.0, 0.4, 0.9) + _RNG.normal(0, NOISE, X1.size)
START_G = dict(area=2.0, center=0.0, sigma=1.3)

X2 = np.linspace(0, 20, 401)
SIGMA2 = 0.01 + 0.02 * _RNG.random(X2.size)  # heteroscedastic known sigma
Y2 = two_lorentzians_linear(X2, 5.0, 7.0, 0.6, 3.0, 9.5, 0.9, 0.5, 0.03) + _RNG.normal(0, 1, X2.size) * SIGMA2
START_L = (4.0, 6.8, 0.8, 2.5, 9.8, 0.7, 0.4, 0.0)


def _lorentzian_components():
    return [Component.create("lorentzian", initial=dict(area=START_L[0], center=START_L[1], gamma=START_L[2])),
            Component.create("lorentzian", initial=dict(area=START_L[3], center=START_L[4], gamma=START_L[5])),
            Component.create("linear", initial=dict(intercept=START_L[6], slope=START_L[7]))]


def test_gaussian_with_known_sigma_uses_the_absolute_covariance():
    sigma = np.full_like(X1, NOISE)
    result, values, errors = curvemole_fit(Curve("a", X1, Y1, sigma_y=sigma),
                                           [Component.create("gaussian", initial=START_G)])
    popt, pcov = curve_fit(gauss, X1, Y1, p0=list(START_G.values()), sigma=sigma, absolute_sigma=True, **TIGHT)
    assert_matches(values, errors, popt, pcov)
    chi2 = float(np.sum(((Y1 - gauss(X1, *popt)) / sigma) ** 2))
    assert result.statistics["reduced_chi_square"] == pytest.approx(chi2 / (X1.size - 3), rel=RTOL_CHI)


def test_gaussian_without_errors_scales_the_covariance():
    result, values, errors = curvemole_fit(Curve("b", X1, Y1), [Component.create("gaussian", initial=START_G)])
    popt, pcov = curve_fit(gauss, X1, Y1, p0=list(START_G.values()), absolute_sigma=False, **TIGHT)
    assert_matches(values, errors, popt, pcov)
    # No reduced chi-square when the noise scale is unknown.
    assert result.statistics["reduced_chi_square"] is None


def test_given_sigma_treated_as_relative_scales_the_covariance():
    sigma = np.full_like(X1, 5 * NOISE)  # deliberately wrong absolute level
    _result, values, errors = curvemole_fit(Curve("b2", X1, Y1, sigma_y=sigma),
                                            [Component.create("gaussian", initial=START_G)],
                                            FitSettings(absolute_sigma=False))
    popt, pcov = curve_fit(gauss, X1, Y1, p0=list(START_G.values()), sigma=sigma, absolute_sigma=False, **TIGHT)
    assert_matches(values, errors, popt, pcov)


def test_two_lorentzians_and_line_with_heteroscedastic_sigma():
    result, values, errors = curvemole_fit(Curve("c", X2, Y2, sigma_y=SIGMA2), _lorentzian_components())
    popt, pcov = curve_fit(two_lorentzians_linear, X2, Y2, p0=START_L, sigma=SIGMA2, absolute_sigma=True, **TIGHT)
    assert_matches(values, errors, popt, pcov)
    chi2 = float(np.sum(((Y2 - two_lorentzians_linear(X2, *popt)) / SIGMA2) ** 2))
    assert result.statistics["reduced_chi_square"] == pytest.approx(chi2 / (X2.size - 8), rel=RTOL_CHI)


def test_two_lorentzians_and_line_without_weights():
    _result, values, errors = curvemole_fit(Curve("c2", X2, Y2), _lorentzian_components())
    popt, pcov = curve_fit(two_lorentzians_linear, X2, Y2, p0=START_L, absolute_sigma=False, **TIGHT)
    assert_matches(values, errors, popt, pcov)
