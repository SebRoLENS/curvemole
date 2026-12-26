"""In-app documentation of the fit algorithms and uncertainty methods.

The Fit dialog and the Uncertainty Analysis panel show these texts with
:class:`curvemole.gui.method_help.MethodHelpPane`; the manual reproduces them.
"""

from __future__ import annotations

from curvemole.core.method_docs import MethodDoc
from curvemole.i18n import N_

_LOCAL_PARAMETERS = {
    "ftol": N_("Relative change of the objective below which the solver stops."),
    "xtol": N_("Relative parameter step below which the solver stops."),
    "gtol": N_("Gradient norm below which the solver stops."),
    "x_scale": N_("Characteristic parameter scale; 'jac' adapts it to the Jacobian columns."),
}

_REFINEMENT_NOTE = (
    N_("When it converges, a short TRF least-squares refinement follows, within the same bounds and links; "
       "it is kept only when it does not worsen the objective."),
)

SOLVER_DOCS: dict[str, MethodDoc] = {
    "local": MethodDoc(
        title="Local least squares (automatic)",
        summary="Minimises the weighted sum of squared residuals from the current parameter values. "
                "CurveMole chooses Levenberg-Marquardt without bounds and Trust Region Reflective otherwise.",
        good_for=("Good starting values, for example after Quick Add or a previous fit.",
                  "Routine fits of many spectra: it is the fastest choice."),
        avoid_when=("Starting values are far from the solution or the model has several competing minima; "
                    "use a global search.",),
        parameters={"local_method": "auto, trf, dogbox or lm.", **_LOCAL_PARAMETERS},
        typical_values={"ftol": "1e-10", "xtol": "1e-8", "gtol": "1e-10"},
        references=("Branch, Coleman & Li (1999), SIAM J. Sci. Comput. 21, 1-23 (TRF).",),
    ),
    "differential_evolution": MethodDoc(
        title="Differential Evolution + local refinement",
        summary="A population of candidate solutions evolves inside a finite search box; the best one is "
                "then refined by the local least-squares solver.",
        good_for=("Rough starting values with sensible parameter limits.",
                  "Small to medium models (up to about a dozen free parameters)."),
        avoid_when=("Many free parameters: the population and run time grow quickly.",
                    "You need to know whether other, equally good solutions exist; use Multi-start."),
        parameters={"de_maxiter": "Maximum number of generations.",
                    "de_popsize": "Population size per free parameter.",
                    "seed": "Random seed; a fixed seed makes the search reproducible."},
        typical_values={"de_maxiter": "400", "de_popsize": "15"},
        references=("Storn & Price (1997), J. Global Optim. 11, 341-359.",),
    ),
    "multistart": MethodDoc(
        title="Multi-start local least squares",
        summary="Runs a local least-squares fit from the current values and from many starting points "
                "spread evenly (scrambled Sobol sequence) inside the search box, keeps the best solution and "
                "reports every distinct minimum that was found.",
        good_for=("Checking whether a fit is unique: the distinct-minima table shows alternative solutions "
                  "and how many starts reached each.",
                  "Peak positions or widths that a local fit cannot move far enough.",
                  "Parallel computers: independent starts run in several processes."),
        avoid_when=("The search box does not contain the solution: set bounds or widen the search scale.",
                    "Very expensive models with many parameters, where each local fit is slow."),
        parameters={"ms_starts": "Number of local fits, including the one from the current values.",
                    "ms_search_scale": "For parameters without finite bounds, starts are drawn within the "
                                       "current value ± this multiple of the parameter scale.",
                    "ms_cluster_tolerance": "Two solutions are the same minimum when every parameter differs "
                                            "by less than this fraction of its search interval.",
                    "seed": "Seed of the scrambled Sobol sequence; a fixed seed reproduces the starts.",
                    "workers": "CPU processes used for the local fits."},
        typical_values={"ms_starts": "16-64", "ms_search_scale": "1", "ms_cluster_tolerance": "0.01"},
        notes=("A warning is shown when two clearly different minima differ by less than the chi-square "
               "threshold of the confidence level (scaled by the residual variance when the noise level is "
               "estimated): the data cannot decide between them.",
               "Bounds and parameter links are respected by every local fit."),
        references=("Sobol (1967), USSR Comput. Math. Math. Phys. 7, 86-112.",
                    "Owen (1998), J. Complexity 14, 466-489 (scrambling)."),
    ),
    "basinhopping": MethodDoc(
        title="Basin-hopping",
        summary="Alternates random jumps of the parameters with local least-squares fits and accepts the new "
                "minimum with the Metropolis criterion, so it can walk from one basin of the objective to the "
                "next.",
        good_for=("Rugged objectives with many nearby local minima, such as overlapping peaks.",
                  "Escaping a poor local minimum when bounds are wide."),
        avoid_when=("You want a reproducible list of all minima for a report; Multi-start covers the search "
                    "box more evenly.",),
        parameters={"bh_iterations": "Number of jumps, each followed by a local fit.",
                    "bh_temperature": "Acceptance temperature, in units of the residual variance at the first "
                                      "minimum: larger values accept more uphill jumps.",
                    "bh_stepsize": "Jump size as a fraction of each parameter's search interval "
                                   "(adapted during the run).",
                    "ms_search_scale": "Search interval for parameters without finite bounds.",
                    "seed": "Random seed of the jumps."},
        typical_values={"bh_iterations": "50-200", "bh_temperature": "1", "bh_stepsize": "0.05-0.2"},
        references=("Wales & Doye (1997), J. Phys. Chem. A 101, 5111-5116.",),
    ),
    "dual_annealing": MethodDoc(
        title="Dual annealing",
        summary="Generalised simulated annealing over the finite search box, combined with local "
                "least-squares searches, followed by a final local refinement.",
        good_for=("Highly multimodal objectives with few to moderate free parameters.",),
        avoid_when=("Starting values are already good: a local fit is far cheaper.",
                    "Many free parameters with an inexpensive objective; Multi-start parallelises better."),
        parameters={"da_maxiter": "Maximum number of global annealing iterations.",
                    "da_maxfun": "Maximum objective evaluations of the annealing phase.",
                    "da_initial_temp": "Initial temperature; higher values explore more widely.",
                    "ms_search_scale": "Search interval for parameters without finite bounds.",
                    "seed": "Random seed."},
        typical_values={"da_maxiter": "200-1000", "da_maxfun": "20000", "da_initial_temp": "5230"},
        references=("Xiang et al. (1997), J. Phys. Chem. A 101, 1077-1085.",
                    "Tsallis & Stariolo (1996), Physica A 233, 395-406."),
    ),
    "trf": MethodDoc(
        title="Trust Region Reflective (TRF)",
        summary="Local least squares that handles parameter bounds and robust losses.",
        good_for=("Bounded parameters and robust losses; a good general choice.",),
        avoid_when=("Starting values are poor; combine with a global search.",),
        parameters=_LOCAL_PARAMETERS,
    ),
    "dogbox": MethodDoc(
        title="Dogbox",
        summary="Local least squares with rectangular trust regions and bounds.",
        good_for=("Small bounded problems.",),
        avoid_when=("Rank-deficient Jacobians, where TRF is usually more robust.",),
        parameters=_LOCAL_PARAMETERS,
    ),
    "lm": MethodDoc(
        title="Levenberg-Marquardt (LM)",
        summary="Classic fast local least squares (MINPACK).",
        good_for=("Unbounded models with linear loss and good starting values.",),
        avoid_when=("Parameters have bounds or a robust loss is selected: LM cannot use them.",),
        parameters=_LOCAL_PARAMETERS,
        references=("Moré (1978), Lecture Notes in Mathematics 630, 105-116.",),
    ),
    "nelder_mead": MethodDoc(
        title="Nelder-Mead",
        summary="Derivative-free simplex minimisation of the objective.",
        good_for=("Non-smooth objectives where derivatives are unreliable.",),
        avoid_when=("Many parameters: convergence is slow.",),
        parameters={"nm_xatol": "Parameter tolerance, relative to each parameter's scale (its starting "
                                "magnitude; the X range for positions).",
                    "nm_fatol": "Objective tolerance, on residuals divided by the data range."},
        notes=_REFINEMENT_NOTE,
    ),
    "powell": MethodDoc(
        title="Powell",
        summary="Derivative-free minimisation along conjugate directions.",
        good_for=("Objectives without reliable derivatives.",),
        avoid_when=("Many parameters or strongly correlated parameters.",),
        parameters={"powell_xtol": "Relative parameter tolerance.", "powell_ftol": "Relative objective tolerance."},
        notes=_REFINEMENT_NOTE,
    ),
    "lbfgsb": MethodDoc(
        title="L-BFGS-B",
        summary="Limited-memory quasi-Newton minimisation with bounds.",
        good_for=("Large smooth problems with bounds.",),
        avoid_when=("Least-squares structure matters: TRF uses it directly and is usually faster.",),
        parameters={"lbfgsb_ftol": "Relative objective tolerance.", "lbfgsb_gtol": "Projected gradient tolerance."},
        notes=_REFINEMENT_NOTE,
    ),
}

UNCERTAINTY_DOCS: dict[str, MethodDoc] = {
    "covariance": MethodDoc(
        title="Fit covariance",
        summary="Standard errors and intervals from the inverse of the Jacobian normal matrix at the best "
                "fit (linearised model, Gaussian errors).",
        good_for=("A fast first estimate for well-determined parameters.",),
        avoid_when=("Strongly non-linear or bounded parameters, asymmetric uncertainties, or several minima.",),
    ),
    "monte_carlo": MethodDoc(
        title="Parametric Monte Carlo",
        summary="Simulates new data sets from the fitted curve and the known Y errors and refits each one.",
        good_for=("Calibrated Y errors and non-linear models.",),
        avoid_when=("The Y errors are unknown or only relative.",),
        parameters={"replicates": "Number of simulated data sets (or adaptive stopping)."},
    ),
    "residual_bootstrap": MethodDoc(
        title="Residual bootstrap",
        summary="Resamples the fitted residuals with replacement, adds them to the fitted curve and refits.",
        good_for=("Unknown but independent noise of roughly constant size.",),
        avoid_when=("Residuals are correlated along X; use the block bootstrap.",),
        parameters={"replicates": "Number of resampled data sets (or adaptive stopping)."},
    ),
    "block_bootstrap": MethodDoc(
        title="Block bootstrap",
        summary="Resamples consecutive blocks of residuals, preserving short-range correlation.",
        good_for=("Correlated residuals, for example after smoothing or from a structured baseline.",),
        avoid_when=("Few data points or data fragmented by gaps.",),
        parameters={"block_length": "Residuals per block; 0 estimates it from the residual autocorrelation "
                                    "(Politis-White rule)."},
        notes=("Intervals are still too narrow when the correlation length is not small compared with the "
               "number of points.",),
        references=("D. N. Politis, H. White, Econometric Reviews 23, 53 (2004).",
                    "A. Patton, D. N. Politis, H. White, Econometric Reviews 28, 372 (2009)."),
    ),
    "profile_likelihood": MethodDoc(
        title="Profile likelihood",
        summary="Fixes one parameter on a grid, refits the others and finds where chi-square rises by the "
                "confidence threshold.",
        good_for=("Asymmetric or non-linear confidence intervals of one key parameter.",),
        avoid_when=("Many parameters must be analysed, or the parameter is linked across spectra.",),
        parameters={"points": "Grid points of the scan.", "lower": "Scan start (blank: automatic).",
                    "upper": "Scan end (blank: automatic)."},
    ),
    "mcmc": MethodDoc(
        title="Bayesian MCMC (emcee)",
        summary="Samples the posterior distribution of the free parameters with an affine-invariant "
                "ensemble sampler, using a Gaussian likelihood in the weighted residuals. Reports posterior "
                "medians with equal-tailed and highest-posterior-density credible intervals, also for derived "
                "values such as area and FWHM.",
        good_for=("Correlated, non-linear or asymmetric uncertainties of several parameters at once.",
                  "Including prior knowledge, for example a calibrated peak position as a Gaussian prior.",
                  "Inspecting parameter correlations with corner and trace plots."),
        avoid_when=("The fit uses a robust loss or arbitrary spectrum weights (no Gaussian likelihood).",
                    "Parameters are unbounded and poorly constrained: the flat prior is improper; set bounds "
                    "or priors.",
                    "Very expensive models: tens of thousands of model evaluations are needed."),
        parameters={"walkers": "Number of ensemble walkers; 0 chooses max(32, 2 x dimensions + 2).",
                    "max_steps": "Maximum steps per walker.",
                    "burn_in": "Initial steps discarded; 0 uses twice the autocorrelation time.",
                    "thin": "Keep every n-th step; 0 uses half the autocorrelation time.",
                    "seed": "Random seed; the same seed reproduces the chain.",
                    "priors": "Optional Gaussian priors 'mean ± sigma' on chosen parameters, in addition to "
                              "the uniform prior within the bounds.",
                    "x_error_model": "Meaning of the X uncertainties. Classical: the recorded X are "
                                     "measurements with errors, as the fit assumes. Berkson: the recorded X are "
                                     "set points and the true X scatters around them."},
        typical_values={"walkers": "32-64", "max_steps": "5000-20000"},
        notes=("With unknown noise (no calibrated errors) a common noise scale factor is sampled too, with a "
               "Jeffreys prior.",
               "The run stops once the chain is longer than 50 autocorrelation times and their estimate is "
               "stable; a warning is shown when the chain is shorter.",
               "Parameter links and constraints are respected through the fit's free-parameter mapping.",
               "With X uncertainties the likelihood is exp(-chi2/2) with the effective variance, as in the fit. "
               "Berkson X errors add the normalisation -sum(log sigma_eff); for measured X values that term "
               "would bias slopes towards zero."),
        references=("Goodman & Weare (2010), Commun. Appl. Math. Comput. Sci. 5, 65-80.",
                    "Foreman-Mackey et al. (2013), PASP 125, 306-312."),
    ),
}


def solver_doc(identifier: str) -> MethodDoc | None:
    return SOLVER_DOCS.get(identifier)


def uncertainty_doc(identifier: str) -> MethodDoc | None:
    return UNCERTAINTY_DOCS.get("monte_carlo" if identifier == "parametric_monte_carlo" else identifier)
