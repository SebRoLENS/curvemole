"""In-app documentation and formulas of the built-in fit functions.

The texts are plain English sentences (extracted for translation) and are
shown by the function picker, the Function details dialog and the manual.
"""

from __future__ import annotations

import functools

from curvemole.core.method_docs import MethodDoc

_AREA = "Integrated area under the peak (signed)."
_CENTER = "Peak position."
_FWHM = "Full width at half maximum."
_AREA_TYPICAL = "set from the data; negative for dips"

#: Formulas shown in Function details (``f(x) = ...``) for the extended set.
FORMULAS: dict[str, str] = {
    "pearson_vii": "f(x) = area * 2*sqrt(k) / (fwhm * B(1/2, m-1/2)) * (1 + 4*k*(x-center)^2/fwhm^2)^(-m)\nk = 2^(1/m) - 1; B is the Beta function.",
    "moffat": "f(x) = area * Gamma(beta) / (alpha*sqrt(pi)*Gamma(beta-1/2)) * (1 + ((x-center)/alpha)^2)^(-beta)\nFWHM = 2*alpha*sqrt(2^(1/beta) - 1)",
    "logistic_peak": "f(x) = area * exp(-|z|) / (s * (1 + exp(-|z|))^2), z = (x-center)/s\ns = fwhm / (2*ln(3 + 2*sqrt(2)))",
    "pearson_iv": "f(x) = area * k * (1 + z^2)^(-m) * exp(-nu*arctan(z)), z = (x - lambda)/width\nlambda = center + width*nu/(2*m) (center is the mode)\nk = |Gamma(m + i*nu/2)/Gamma(m)|^2 / (width * B(m-1/2, 1/2))",
    "split_pseudo_voigt": "f(x) = area * 2*w/(fwhm_left+fwhm_right) * ((1-eta)*G_w(x-center) + eta*L_w(x-center))\nw = fwhm_left for x < center, fwhm_right otherwise; G_w, L_w have unit area and FWHM w.",
    "split_gaussian": "f(x) = area * 2*w/(fwhm_left+fwhm_right) * G_w(x-center)\nw = fwhm_left for x < center, fwhm_right otherwise; G_w has unit area and FWHM w.",
    "split_lorentzian": "f(x) = area * 2*w/(fwhm_left+fwhm_right) * L_w(x-center)\nw = fwhm_left for x < center, fwhm_right otherwise; L_w has unit area and FWHM w.",
    "exp_modified_gaussian": "f(x) = area/(2*tau) * exp(sigma^2/(2*tau^2) - (x-center)/tau) * erfc((sigma/tau - (x-center)/sigma)/sqrt(2))\nEvaluated with the scaled complementary error function erfcx for stability.",
    "skew_normal": "f(x) = area * 2/sigma * phi(z) * Phi(alpha*z), z = (x-center)/sigma\nphi and Phi are the standard normal density and distribution.",
    "asymmetric_gaussian": "f(x) = area/N * exp(-4*ln(2)*(x-center)^2 / w(x)^2)\nw(x) = 2*fwhm / (1 + exp(asymmetry*(x-center)/fwhm)); N is computed numerically so that the area is exact.",
    "asymmetric_lorentzian": "f(x) = area/N * w(x)^2 / (w(x)^2 + 4*(x-center)^2)\nw(x) = 2*fwhm / (1 + exp(asymmetry*(x-center)/fwhm)); N is computed numerically so that the area is exact.",
    "lognormal_peak": "f(x) = area/N * exp(-ln(2)/ln(rho)^2 * ln(1 + (x-center)/d)^2) where 1 + (x-center)/d > 0, else 0\nd = fwhm / (2*sinh(ln rho)); N = |d|*sqrt(pi/c)*exp(1/(4c)), c = ln(2)/ln(rho)^2",
    "breit_wigner_fano": "f(x) = height * (1 + e/q)^2 / (1 + e^2), e = (x-center)/gamma",
    "fano": "f(x) = amplitude * (q + e)^2 / (1 + e^2), e = (x-center)/gamma",
    "doniach_sunjic": "f(x) = amplitude * Gamma(1-alpha) * cos(pi*alpha/2 + (1-alpha)*arctan(e)) / (1 + e^2)^((1-alpha)/2)\ne = (center - x)/gamma (tail towards higher x)",
    "tch_pseudo_voigt": "f(x) = area * ((1-eta)*G_F(x-center) + eta*L_F(x-center))\nF = (fG^5 + 2.69269 fG^4 fL + 2.42843 fG^3 fL^2 + 4.47163 fG^2 fL^3 + 0.07842 fG fL^4 + fL^5)^(1/5)\neta = 1.36603 q - 0.47719 q^2 + 0.11116 q^3, q = fL/F (fG = fwhm_g, fL = fwhm_l)",
    "hypermet": "f(x) = area * ((1-tail_fraction)*G(x) + tail_fraction*T(x))\nG: unit-area Gaussian (center, sigma); T: unit-area Gaussian convolved with exp((x-center)/tail_slope) towards lower x.",
    "exp_decay": "f(x) = amplitude * exp(-x/tau)",
    "exp_decay_2": "f(x) = amplitude1*exp(-x/tau1) + amplitude2*exp(-x/tau2)",
    "exp_decay_3": "f(x) = amplitude1*exp(-x/tau1) + amplitude2*exp(-x/tau2) + amplitude3*exp(-x/tau3)",
    "stretched_exponential": "f(x) = amplitude * exp(-(max(x, 0)/tau)^beta)",
    "rise_decay": "f(x) = amplitude * (exp(-t/tau_decay) - exp(-t/tau_rise)) for t = x - t0 > 0, else 0",
    "arrhenius": "f(T) = prefactor * exp(-ea/(R*T)) for T > 0, else 0\nR = 8.314462618 J/(mol K); x is the absolute temperature in K.",
    "sigmoid": "f(x) = amplitude / (1 + exp(-(x-center)/width))",
    "erf_step": "f(x) = amplitude/2 * (1 + erf((x-center)/(sqrt(2)*sigma)))",
    "arctan_step": "f(x) = amplitude * (1/2 + arctan((x-center)/width)/pi)",
    "fermi_dirac_edge": "f(x) = amplitude / (1 + exp((x-center)/kt))",
    "power_law": "f(x) = amplitude * (x-x0)^exponent for x > x0, else 0",
    "logarithmic_growth": "f(x) = amplitude * ln(1 + (x-x0)/scale) for x > x0, else 0",
    "gompertz": "f(x) = amplitude * exp(-exp(-rate*(x-center)))",
    "planck_wavelength": "f(x) = amplitude * (u^5/(exp(u)-1)) / (u_m^5/(exp(u_m)-1)), u = c2/(x*1e-9*temperature)\nc2 = hc/k = 1.438776877e-2 m K; x in nm; u_m = 4.965114 (Wien peak)",
    "planck_wavenumber": "f(x) = amplitude * (u^3/(exp(u)-1)) / (u_m^3/(exp(u_m)-1)), u = 100*c2*x/temperature\nc2 = hc/k = 1.438776877e-2 m K; x in cm^-1; u_m = 2.821439",
    "chebyshev": "f(x) = c0*T0(t) + c1*T1(t) + ... + cN*TN(t), t = (2x - (x_max + x_min)) / (x_max - x_min)",
}


@functools.cache
def builtin_docs() -> dict[str, MethodDoc]:
    """MethodDoc for every built-in function, keyed by identifier."""
    peak_common = {"area": _AREA, "center": _CENTER}
    docs = [
        MethodDoc(
            "gaussian", "Area-normalised Gaussian peak; sigma is the standard deviation (FWHM = 2.3548 sigma).",
            good_for=["Instrument-limited or Doppler-broadened lines", "Inhomogeneously broadened bands",
                      "A first, robust model of an unknown peak"],
            avoid_when=["The line has visible Lorentzian wings (use Voigt or pseudo-Voigt)",
                        "The peak is clearly asymmetric"],
            parameters={**peak_common, "sigma": "Standard deviation."},
            typical_values={"area": _AREA_TYPICAL, "sigma": "about FWHM/2.355"},
            references=["Any statistics textbook (normal distribution)."]),
        MethodDoc(
            "lorentzian", "Area-normalised Lorentzian (Cauchy) peak; gamma is the half width at half maximum.",
            good_for=["Lifetime (homogeneously) broadened lines", "Raman bands of crystals", "NMR lines"],
            avoid_when=["Instrumental broadening is significant (use Voigt)",
                        "Very long tails would be dominated by the background"],
            parameters={**peak_common, "gamma": "Half width at half maximum (HWHM)."},
            typical_values={"gamma": "about FWHM/2"}),
        MethodDoc(
            "voigt", "Convolution of a Gaussian and a Lorentzian of unit area, scaled by area.",
            good_for=["Lines with both instrumental (Gaussian) and lifetime (Lorentzian) broadening",
                      "XPS, Raman and gas-phase spectroscopy"],
            avoid_when=["sigma and gamma are not separately identifiable for noisy data (pseudo-Voigt is cheaper)"],
            parameters={**peak_common, "sigma": "Gaussian standard deviation.",
                        "gamma": "Lorentzian HWHM."},
            notes=["The FWHM uses the Olivero-Longbothum approximation (accurate to 0.02%)."],
            references=["J. J. Olivero, R. L. Longbothum, J. Quant. Spectrosc. Radiat. Transfer 17, 233 (1977)."]),
        MethodDoc(
            "pseudo_voigt", "Linear mixture of a Gaussian and a Lorentzian sharing one FWHM; eta is the Lorentzian fraction.",
            good_for=["A fast Voigt approximation", "XRD, XPS and Raman peaks"],
            avoid_when=["You need physical Gaussian and Lorentzian widths (use Voigt or TCH pseudo-Voigt)"],
            parameters={**peak_common, "fwhm": _FWHM, "eta": "Lorentzian fraction (0 = Gaussian, 1 = Lorentzian)."},
            typical_values={"eta": "0.2-0.8"}),
        MethodDoc(
            "constant", "A constant offset.",
            good_for=["Flat backgrounds and detector offsets"],
            avoid_when=["The background slopes or curves"],
            parameters={"offset": "Constant value."}),
        MethodDoc(
            "linear", "A straight line intercept + slope*x.",
            good_for=["Sloping backgrounds over a narrow window"],
            avoid_when=["The background is curved across the fitted range"],
            parameters={"intercept": "Value at x = 0.", "slope": "Change of y per unit x."},
            notes=["The intercept refers to x = 0, which can be far from the data and correlate strongly with the slope."]),
        MethodDoc(
            "polynomial", "Polynomial c0 + c1*x + ... + cN*x^N of a chosen degree.",
            good_for=["Smooth, slowly curving backgrounds", "Interpolating a few chosen background points"],
            avoid_when=["High degrees on x far from zero (ill-conditioned: prefer Chebyshev)",
                        "The baseline has sharp features"],
            parameters={"c0": "Constant coefficient; cN multiplies x^N."},
            typical_values={"order": "1-4"}),
        MethodDoc(
            "cubic_spline", "Natural cubic spline through user-placed nodes.",
            good_for=["Irregular backgrounds described by a few anchor points"],
            avoid_when=["Nodes sit under peaks (the spline would absorb them)"],
            parameters={"y0": "Spline value at the first node; y_i belongs to node i."},
            notes=["Point-initialised node values start fixed."]),
        MethodDoc(
            "pearson_vii", "Area-normalised Pearson VII peak with shape exponent m.",
            good_for=["X-ray diffraction peaks", "Lines between Lorentzian (m = 1) and Gaussian (m -> infinity)",
                      "A one-parameter alternative to pseudo-Voigt"],
            avoid_when=["The peak is asymmetric (use Pearson IV or split pseudo-Voigt)", "m drifts to very large values (use a Gaussian)"],
            parameters={**peak_common, "fwhm": _FWHM, "m": "Shape exponent: 1 = Lorentzian, about 10 or more is nearly Gaussian."},
            typical_values={"m": "1-10"},
            notes=["The area is finite only for m > 1/2; the lower bound is 0.55."],
            references=["M. M. Hall, J. Appl. Crystallogr. 10, 66 (1977)."]),
        MethodDoc(
            "moffat", "Area-normalised one-dimensional Moffat profile (alpha, beta).",
            good_for=["Point-spread functions and line profiles in astronomy and imaging",
                      "Peaks with wings stronger than a Gaussian"],
            avoid_when=["You prefer an explicit FWHM parameter (the 1D Moffat equals Pearson VII)"],
            parameters={**peak_common, "alpha": "Core width.", "beta": "Wing index (beta = 1 is a Lorentzian)."},
            typical_values={"beta": "2-5"},
            references=["A. F. J. Moffat, Astron. Astrophys. 3, 455 (1969)."]),
        MethodDoc(
            "logistic_peak", "Area-normalised logistic (sech squared) peak.",
            good_for=["Peaks with tails between Gaussian and Lorentzian", "Derivatives of logistic steps"],
            avoid_when=["A Voigt-type profile is physically expected"],
            parameters={**peak_common, "fwhm": _FWHM}),
        MethodDoc(
            "pearson_iv", "Area-normalised Pearson IV peak: a skewed Pearson VII with heavy tails.",
            good_for=["Asymmetric peaks with power-law tails", "Diffraction peaks with axial divergence asymmetry"],
            avoid_when=["Few points define the tails (m, nu and width correlate strongly)"],
            parameters={**peak_common, "width": "Scale parameter (not the FWHM).",
                        "m": "Tail exponent (> 1/2).", "nu": "Skewness; 0 is symmetric."},
            typical_values={"m": "1-10", "nu": "-5 to 5"},
            notes=["center is the mode (peak maximum), not the distribution location parameter.",
                   "The FWHM is computed numerically."],
            references=["K. Pearson, Phil. Trans. R. Soc. A 186, 343 (1895); J. Heinrich, CDF/MEMO/STATISTICS/PUBLIC/6820 (2004)."]),
        MethodDoc(
            "split_pseudo_voigt", "Pseudo-Voigt with independent left and right FWHM, continuous at the centre.",
            good_for=["Asymmetric XRD peaks", "Raman or XPS bands with one broader side"],
            avoid_when=["The asymmetry has a physical model (EMG, Doniach-Šunjić, BWF)"],
            parameters={**peak_common, "fwhm_left": "FWHM of the low-x half (full width of the symmetric profile).",
                        "fwhm_right": "FWHM of the high-x half.", "eta": "Lorentzian fraction."},
            notes=["The reported FWHM is (fwhm_left + fwhm_right)/2.",
                   "With equal widths it is exactly the pseudo-Voigt."]),
        MethodDoc(
            "split_gaussian", "Gaussian with independent left and right FWHM (two-piece normal).",
            good_for=["Simple asymmetric peaks without tails"],
            avoid_when=["Long tails are present (use EMG or split Lorentzian)"],
            parameters={**peak_common, "fwhm_left": "FWHM of the low-x half.", "fwhm_right": "FWHM of the high-x half."}),
        MethodDoc(
            "split_lorentzian", "Lorentzian with independent left and right FWHM.",
            good_for=["Asymmetric lifetime-broadened bands"],
            avoid_when=["The tails are Gaussian-like"],
            parameters={**peak_common, "fwhm_left": "FWHM of the low-x half.", "fwhm_right": "FWHM of the high-x half."}),
        MethodDoc(
            "exp_modified_gaussian", "Gaussian convolved with a one-sided exponential decay (tail to higher x).",
            good_for=["Chromatography peaks with tailing", "Time-resolved signals with exponential response",
                      "Detector responses with a slow component"],
            avoid_when=["The tail is towards lower x (use Hypermet)", "tau is much smaller than sigma (use a Gaussian)"],
            parameters={**peak_common, "sigma": "Gaussian standard deviation.", "tau": "Exponential time constant of the tail."},
            notes=["center is the mean of the Gaussian, so the maximum lies at slightly higher x.",
                   "tau -> 0 gives the Gaussian; the FWHM is computed numerically."],
            references=["E. Grushka, Anal. Chem. 44, 1733 (1972); K. Lan, J. W. Jorgenson, J. Chromatogr. A 915, 1 (2001)."]),
        MethodDoc(
            "skew_normal", "Area-normalised skew-normal distribution.",
            good_for=["Mildly asymmetric peaks without long tails"],
            avoid_when=["Strong tailing (use EMG or Pearson IV)"],
            parameters={**peak_common, "sigma": "Scale.", "alpha": "Skewness (0 = Gaussian, positive tails to higher x)."},
            typical_values={"alpha": "-5 to 5"},
            notes=["center is the location parameter, not the mode; the FWHM is computed numerically."],
            references=["A. Azzalini, Scand. J. Stat. 12, 171 (1985)."]),
        MethodDoc(
            "asymmetric_gaussian", "Gaussian whose width changes sigmoidally across the peak (Stancik-Brauns).",
            good_for=["Asymmetric infrared and Raman bands", "Asymmetry described by a single extra parameter"],
            avoid_when=["A physical asymmetry model exists for your technique"],
            parameters={**peak_common, "fwhm": "Width at the centre (FWHM of the symmetric limit).",
                        "asymmetry": "Dimensionless asymmetry a*fwhm; positive values broaden the low-x side."},
            typical_values={"asymmetry": "-2 to 2"},
            notes=["Normalised numerically so that area is exact; the FWHM is computed numerically."],
            references=["A. L. Stancik, E. B. Brauns, Vib. Spectrosc. 47, 66 (2008)."]),
        MethodDoc(
            "asymmetric_lorentzian", "Lorentzian whose width changes sigmoidally across the peak (Stancik-Brauns).",
            good_for=["Asymmetric Raman and infrared bands with Lorentzian wings"],
            avoid_when=["The asymmetry has a physical origin such as a Fano interference"],
            parameters={**peak_common, "fwhm": "Width at the centre (FWHM of the symmetric limit).",
                        "asymmetry": "Dimensionless asymmetry a*fwhm; positive values broaden the low-x side."},
            typical_values={"asymmetry": "-2 to 2"},
            references=["A. L. Stancik, E. B. Brauns, Vib. Spectrosc. 47, 66 (2008)."]),
        MethodDoc(
            "lognormal_peak", "Siano-Metzler log-normal band with exact FWHM and area.",
            good_for=["Broad asymmetric UV-Vis absorption and emission bands"],
            avoid_when=["The band is nearly symmetric (rho close to 1: use a Gaussian)"],
            parameters={**peak_common, "fwhm": _FWHM,
                        "rho": "Asymmetry: ratio of the right to the left half width (1 = Gaussian)."},
            typical_values={"rho": "1.1-2"},
            notes=["center is the mode. The band is zero beyond its origin on the steep side."],
            references=["D. B. Siano, D. E. Metzler, J. Chem. Phys. 51, 1856 (1969)."]),
        MethodDoc(
            "breit_wigner_fano", "Breit-Wigner-Fano line for Raman bands coupled to a continuum.",
            good_for=["The G band of graphitic and disordered carbons", "Doped or metallic samples with asymmetric Raman lines"],
            avoid_when=["You need a peak area (the BWF area diverges; it is parametrised by height)",
                        "The line is symmetric (use a Lorentzian)"],
            parameters={"height": "Height of the Lorentzian limit at center (the maximum is height*(1+1/q^2)).",
                        "center": "Resonance position (the maximum lies at center + gamma/q).",
                        "gamma": "Half width at half maximum of the Lorentzian limit.",
                        "q": "Fano asymmetry; 1/q -> 0 is a Lorentzian. Must be non-zero."},
            typical_values={"q": "-5 to -20 for carbons"},
            notes=["A fit cannot change the sign of q (q = 0 is excluded)."],
            references=["A. C. Ferrari, J. Robertson, Phys. Rev. B 61, 14095 (2000)."]),
        MethodDoc(
            "fano", "Generic Fano interference profile parametrised by amplitude.",
            good_for=["Interference between a discrete state and a continuum", "Photonic and plasmonic resonances, antiresonances"],
            avoid_when=["You need a finite area (it diverges: the profile tends to amplitude far away)"],
            parameters={"amplitude": "Value far from the resonance (the maximum is amplitude*(1+q^2)).",
                        "center": "Resonance position.", "gamma": "Half width of the resonance.",
                        "q": "Fano parameter; 0 gives a symmetric dip, large |q| a Lorentzian peak."},
            references=["U. Fano, Phys. Rev. 124, 1866 (1961)."]),
        MethodDoc(
            "doniach_sunjic", "Doniach-Šunjić core-level line shape for metals (XPS), parametrised by amplitude.",
            good_for=["XPS core levels of metals and conductors with an asymmetric tail"],
            avoid_when=["You need a peak area (the DS area diverges for alpha > 0)",
                        "Instrumental broadening matters (convolve with a Gaussian)"],
            parameters={"amplitude": "Height of the alpha = 0 Lorentzian limit.", "center": "Line position.",
                        "gamma": "Lifetime half width.", "alpha": "Asymmetry (singularity index), 0 = Lorentzian."},
            typical_values={"alpha": "0.05-0.2 for metals"},
            notes=["The tail extends to higher x (binding-energy axis). For a kinetic-energy axis, reverse the axis."],
            references=["S. Doniach, M. Šunjić, J. Phys. C 3, 285 (1970)."]),
        MethodDoc(
            "tch_pseudo_voigt", "Thompson-Cox-Hastings pseudo-Voigt with separate Gaussian and Lorentzian FWHM.",
            good_for=["Powder X-ray and neutron diffraction peaks", "Separating size (Lorentzian) and strain or instrument (Gaussian) widths"],
            avoid_when=["Only an overall width is needed (pseudo-Voigt has fewer correlated parameters)"],
            parameters={**peak_common, "fwhm_g": "Gaussian FWHM.", "fwhm_l": "Lorentzian FWHM (0 = Gaussian)."},
            notes=["The total FWHM and mixing eta follow from fwhm_g and fwhm_l (accuracy about 1% of the Voigt)."],
            references=["P. Thompson, D. E. Cox, J. B. Hastings, J. Appl. Crystallogr. 20, 79 (1987)."]),
        MethodDoc(
            "hypermet", "Gaussian plus a low-x exponential tail (Hypermet / Crystal-Ball-like detector response).",
            good_for=["Gamma-ray and X-ray detector peaks (HPGe, Si, EDX, PIXE)", "Incomplete charge collection tails"],
            avoid_when=["The tail is on the high-x side (use EMG)"],
            parameters={**peak_common, "sigma": "Gaussian standard deviation.",
                        "tail_fraction": "Fraction of the area in the tail (0-1).",
                        "tail_slope": "Exponential decay length of the tail in x units."},
            typical_values={"tail_fraction": "0.01-0.3", "tail_slope": "1-3 sigma"},
            notes=["Add an Error-function step for the shelf below the peak if needed."],
            references=["G. W. Phillips, K. W. Marlow, Nucl. Instrum. Methods 137, 525 (1976)."]),
        MethodDoc(
            "exp_decay", "Single exponential decay amplitude*exp(-x/tau).",
            good_for=["Fluorescence and phosphorescence lifetimes", "First-order kinetics", "Relaxation curves"],
            avoid_when=["The decay is non-exponential (try double or stretched exponential)"],
            parameters={"amplitude": "Value at x = 0.", "tau": "Decay time (1/e time)."},
            notes=["Add a Constant for an offset. amplitude refers to x = 0: shift x if the decay starts elsewhere."]),
        MethodDoc(
            "exp_decay_2", "Sum of two exponential decays.",
            good_for=["Two decay channels or populations"],
            avoid_when=["The time constants differ by less than a factor of about 2 (strongly correlated)"],
            parameters={"amplitude1": "Amplitude of the first component.", "tau1": "First decay time.",
                        "amplitude2": "Amplitude of the second component.", "tau2": "Second decay time."}),
        MethodDoc(
            "exp_decay_3", "Sum of three exponential decays.",
            good_for=["Complex decays with well separated time scales"],
            avoid_when=["The data cannot separate three time constants (check the uncertainties)"],
            parameters={"amplitude1": "First amplitude.", "tau1": "First decay time.",
                        "amplitude2": "Second amplitude.", "tau2": "Second decay time.",
                        "amplitude3": "Third amplitude.", "tau3": "Third decay time."}),
        MethodDoc(
            "stretched_exponential", "Kohlrausch-Williams-Watts stretched exponential decay.",
            good_for=["Relaxation in disordered systems", "Distributions of lifetimes", "Dielectric and mechanical relaxation"],
            avoid_when=["A sum of discrete exponentials is physically expected"],
            parameters={"amplitude": "Value at x = 0.", "tau": "Characteristic time.",
                        "beta": "Stretching exponent (1 = simple exponential, < 1 stretched)."},
            typical_values={"beta": "0.3-1"},
            notes=["Negative x is treated as x = 0."],
            references=["G. Williams, D. C. Watts, Trans. Faraday Soc. 66, 80 (1970)."]),
        MethodDoc(
            "rise_decay", "Exponential rise followed by exponential decay starting at t0.",
            good_for=["Consecutive first-order kinetics (A -> B -> C)", "Pump-probe and photoluminescence transients with a finite rise"],
            avoid_when=["tau_rise and tau_decay are nearly equal (the function vanishes)"],
            parameters={"amplitude": "Scale factor.", "t0": "Onset; the function is zero before it.",
                        "tau_rise": "Rise time.", "tau_decay": "Decay time."}),
        MethodDoc(
            "arrhenius", "Arrhenius temperature dependence prefactor*exp(-Ea/(R*T)).",
            good_for=["Rate constants, conductivities or diffusion coefficients versus temperature"],
            avoid_when=["x is not an absolute temperature in kelvin"],
            parameters={"prefactor": "Pre-exponential factor.", "ea": "Activation energy in J/mol."},
            typical_values={"ea": "10 000-200 000 J/mol"},
            notes=["Zero for T <= 0. Use eV by dividing the activation energy by 96 485 J/mol."]),
        MethodDoc(
            "sigmoid", "Logistic step from 0 to amplitude.",
            good_for=["Smooth transitions, titration and melting curves", "Step-like backgrounds"],
            avoid_when=["The step is Gaussian-broadened (use the error-function step)"],
            parameters={"amplitude": "Step height.", "center": "Midpoint.", "width": "Transition width (10-90% is about 4.4 width)."}),
        MethodDoc(
            "erf_step", "Gaussian-broadened step (cumulative normal distribution).",
            good_for=["Absorption edges broadened by a Gaussian resolution", "Shelves below detector peaks"],
            avoid_when=["The edge is lifetime-broadened (use the arctangent step)"],
            parameters={"amplitude": "Step height.", "center": "Midpoint.", "sigma": "Gaussian broadening."}),
        MethodDoc(
            "arctan_step", "Lorentzian-broadened step.",
            good_for=["XANES absorption edges", "Steps with slowly approaching plateaus"],
            avoid_when=["The edge is Gaussian-broadened"],
            parameters={"amplitude": "Step height.", "center": "Midpoint.", "width": "Half width of the broadening."}),
        MethodDoc(
            "fermi_dirac_edge", "Fermi-Dirac occupation edge falling from amplitude to zero.",
            good_for=["Fermi edges in UPS, ARPES and valence-band XPS", "Temperature-broadened cut-offs"],
            avoid_when=["The edge also has a large instrumental broadening (convolve with a Gaussian)"],
            parameters={"amplitude": "Value well below the edge.", "center": "Fermi level position.",
                        "kt": "Thermal energy k_B*T in x units."},
            typical_values={"kt": "0.0259 eV at 300 K"}),
        MethodDoc(
            "power_law", "Power law amplitude*(x-x0)^exponent above x0.",
            good_for=["Scaling laws and critical behaviour", "Power-law tails of backgrounds"],
            avoid_when=["x0 is unknown and free together with amplitude and exponent on a short range"],
            parameters={"amplitude": "Scale.", "x0": "Origin; zero at and below x0.", "exponent": "Power."}),
        MethodDoc(
            "logarithmic_growth", "Logarithmic growth amplitude*ln(1+(x-x0)/scale) above x0.",
            good_for=["Logarithmic creep and ageing", "Slowly saturating signals"],
            avoid_when=["The signal truly saturates (use a sigmoid or exponential rise)"],
            parameters={"amplitude": "Scale.", "x0": "Origin; zero at and below x0.", "scale": "x scale of the logarithm."}),
        MethodDoc(
            "gompertz", "Gompertz growth curve.",
            good_for=["Asymmetric sigmoidal growth (biology, adoption curves)"],
            avoid_when=["A symmetric step is expected (use the logistic sigmoid)"],
            parameters={"amplitude": "Upper asymptote.", "center": "Inflection point.", "rate": "Growth rate."}),
        MethodDoc(
            "planck_wavelength", "Planck black-body spectrum versus wavelength in nm, normalised to its maximum.",
            good_for=["Thermal emission backgrounds", "Pyrometry: estimating temperatures from emission spectra"],
            avoid_when=["x is not a wavelength in nm (use the wavenumber variant for cm^-1)",
                        "Emissivity varies strongly with wavelength (multiply by an emissivity model)"],
            parameters={"amplitude": "Maximum of the curve.", "temperature": "Black-body temperature in K."},
            notes=["The maximum lies at 2 897 771.955/temperature nm (Wien's law)."]),
        MethodDoc(
            "planck_wavenumber", "Planck black-body spectrum versus wavenumber in cm^-1, normalised to its maximum.",
            good_for=["Thermal emission in infrared spectra"],
            avoid_when=["x is a wavelength (use the wavelength variant)"],
            parameters={"amplitude": "Maximum of the curve.", "temperature": "Black-body temperature in K."},
            notes=["The maximum lies at 1.960998*temperature cm^-1."]),
        MethodDoc(
            "chebyshev", "Chebyshev series on a domain mapped to [-1, 1]: a well-conditioned polynomial baseline.",
            good_for=["Smooth backgrounds over wide ranges", "Higher-degree baselines that would be ill-conditioned as plain polynomials"],
            avoid_when=["The baseline has sharp features (use a spline or an automatic background)"],
            parameters={"c0": "Coefficient of T0; c_k multiplies T_k(t)."},
            typical_values={"order": "2-8"},
            notes=["Adding it in the GUI sets x_min and x_max from the active curve's x range; in scripts pass them in the metadata (default -1 and 1)."]),
    ]
    titles = {
        "gaussian": "Gaussian", "lorentzian": "Lorentzian", "voigt": "Voigt", "pseudo_voigt": "Pseudo-Voigt",
        "constant": "Constant", "linear": "Linear", "polynomial": "Polynomial", "cubic_spline": "Cubic spline",
        "pearson_vii": "Pearson VII", "moffat": "Moffat", "logistic_peak": "Logistic peak", "pearson_iv": "Pearson IV",
        "split_pseudo_voigt": "Split pseudo-Voigt", "split_gaussian": "Split Gaussian",
        "split_lorentzian": "Split Lorentzian", "exp_modified_gaussian": "Exponentially modified Gaussian",
        "skew_normal": "Skew-normal Gaussian", "asymmetric_gaussian": "Asymmetric Gaussian (variable width)",
        "asymmetric_lorentzian": "Asymmetric Lorentzian (variable width)", "lognormal_peak": "Log-normal peak",
        "breit_wigner_fano": "Breit-Wigner-Fano", "fano": "Fano resonance", "doniach_sunjic": "Doniach-Šunjić",
        "tch_pseudo_voigt": "Thompson-Cox-Hastings pseudo-Voigt", "hypermet": "Hypermet (Gaussian + tail)",
        "exp_decay": "Exponential decay", "exp_decay_2": "Double exponential decay",
        "exp_decay_3": "Triple exponential decay", "stretched_exponential": "Stretched exponential (KWW)",
        "rise_decay": "Rise and decay exponential", "arrhenius": "Arrhenius", "sigmoid": "Sigmoid (logistic step)",
        "erf_step": "Error-function step", "arctan_step": "Arctangent step", "fermi_dirac_edge": "Fermi-Dirac edge",
        "power_law": "Power law", "logarithmic_growth": "Logarithm", "gompertz": "Gompertz",
        "planck_wavelength": "Planck black body (wavelength, nm)",
        "planck_wavenumber": "Planck black body (wavenumber, cm⁻¹)", "chebyshev": "Chebyshev polynomial",
    }
    # The first field above is the identifier; replace it by the display title.
    result = {}
    for doc in docs:
        identifier = doc.title
        result[identifier] = MethodDoc(
            titles[identifier], doc.summary, good_for=tuple(doc.good_for), avoid_when=tuple(doc.avoid_when),
            parameters=dict(doc.parameters), typical_values=dict(doc.typical_values), notes=tuple(doc.notes),
            references=tuple(doc.references))
    return result
