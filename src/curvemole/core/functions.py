"""Function definitions shipped with CurveMole and safe custom formulas."""

from __future__ import annotations

import functools
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from curvemole.core.errors import DataValidationError, ExpressionError
from curvemole.core.expressions import SafeExpression
from curvemole.core.parameters import Parameter
from curvemole.i18n import N_, _

Evaluator = Callable[[np.ndarray, Mapping[str, float], Mapping[str, Any]], np.ndarray]
DerivedEvaluator = Callable[[Mapping[str, float], Mapping[str, Any]], float]


@dataclass(frozen=True, slots=True)
class ParameterSpec:
    name: str
    default: float
    minimum: float = -math.inf
    maximum: float = math.inf
    unit: str = ""

    def make(self, value: float | None = None) -> Parameter:
        selected = self.default if value is None else float(value)
        selected = min(max(selected, self.minimum), self.maximum)
        return Parameter(
            self.name,
            selected,
            minimum=self.minimum,
            maximum=self.maximum,
            unit=self.unit,
        )


@dataclass(frozen=True, slots=True)
class FunctionOptionSpec:
    """A construction option, distinct from an optimizable parameter."""

    name: str
    label: str
    default: int | float | str | bool
    kind: str = "integer"
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] = ()
    description: str = ""
    from_points: Callable[[np.ndarray, np.ndarray], Any] | None = None
    #: Optional default computed from the target curve's (x, y) data, for
    #: example a domain that should span the data range. Hosts that know the
    #: curve (the GUI's Add function) pre-fill the option with it.
    from_data: Callable[[np.ndarray, np.ndarray], Any] | None = None

    def validate(self, value: Any) -> Any:
        valid = {
            "integer": isinstance(value, int) and not isinstance(value, bool),
            "number": isinstance(value, (int, float)) and not isinstance(value, bool),
            "boolean": isinstance(value, bool),
            "text": isinstance(value, str),
            "choice": isinstance(value, str) and value in self.choices,
        }
        if not valid.get(self.kind, False):
            raise DataValidationError(_("Invalid {label}: {value!r}.").format(
                label=_(self.label), value=value))
        if self.kind in {"integer", "number"} and (
            not math.isfinite(value)
            or (self.minimum is not None and value < self.minimum)
            or (self.maximum is not None and value > self.maximum)
        ):
            raise DataValidationError(_("{label} is outside its allowed range.").format(label=_(self.label)))
        return value


@dataclass(slots=True)
class FunctionDefinition:
    identifier: str
    display_name: str
    kind: str
    evaluator: Evaluator
    parameter_specs: tuple[ParameterSpec, ...] = ()
    parameter_factory: Callable[[Mapping[str, Any]], tuple[ParameterSpec, ...]] | None = None
    derived: dict[str, DerivedEvaluator] = field(default_factory=dict)
    description: str = ""
    custom_metadata: dict[str, Any] = field(default_factory=dict)

    configuration_specs: tuple[FunctionOptionSpec, ...] = ()
    point_initializer: Callable[[np.ndarray, np.ndarray, Mapping[str, Any]], Mapping[str, float]] | None = None
    minimum_points: int | None = None
    intrinsic_bounds: bool = False
    #: Picker category (see ``core.function_catalog.CATEGORIES``); empty means
    #: "Custom & plugins". Optional for plugins (plugin API 1.1).
    category: str = ""
    #: Search aliases and keywords, e.g. ("xps", "metal"). Optional.
    keywords: tuple[str, ...] = ()
    #: In-app documentation (``core.method_docs.MethodDoc``). Optional.
    doc: Any = None
    #: Optional peak estimator ``(position, height, fwhm) -> parameters`` used
    #: by peak finding, Quick Add and graphical placement.
    peak_estimator: Callable[[float, float, float], Mapping[str, float]] | None = None

    @property
    def has_point_configuration(self) -> bool:
        return any(option.from_points is not None for option in self.configuration_specs)

    def configuration_from_points(self, x: np.ndarray, y: np.ndarray,
                                  metadata: Mapping[str, Any]) -> dict[str, Any]:
        configured = dict(metadata)
        for option in self.configuration_specs:
            if option.from_points is not None:
                configured[option.name] = option.validate(option.from_points(x, y))
        return self.configuration(configured)


    def configuration(self, metadata: Mapping[str, Any] | None = None) -> dict[str, Any]:
        configured = dict(metadata or {})
        for option in self.configuration_specs:
            configured[option.name] = option.validate(configured.get(option.name, option.default))
        return configured

    def specs(self, metadata: Mapping[str, Any] | None = None) -> tuple[ParameterSpec, ...]:
        configured = self.configuration(metadata)
        if self.parameter_factory:
            return self.parameter_factory(configured)
        return self.parameter_specs

    def make_parameters(
        self,
        initial: Mapping[str, float] | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> dict[str, Parameter]:
        values = initial or {}
        return {spec.name: spec.make(values.get(spec.name)) for spec in self.specs(metadata)}

    def _validate_intrinsic_domain(self, parameters: Mapping[str, float]) -> None:
        if self.intrinsic_bounds:
            for spec in self.parameter_specs:
                value = parameters[spec.name]
                if not math.isfinite(value) or not spec.minimum <= value <= spec.maximum:
                    raise DataValidationError(
                        _("'{function}.{parameter}' is outside its intrinsic domain.").format(
                            function=self.display_name, parameter=spec.name)
                    )

    def evaluate(
        self,
        x: np.ndarray,
        parameters: Mapping[str, float],
        metadata: Mapping[str, Any] | None = None,
    ) -> np.ndarray:
        self._validate_intrinsic_domain(parameters)
        result = np.asarray(self.evaluator(x, parameters, metadata or {}), dtype=np.float64)
        if result.ndim == 0:
            result = np.full_like(x, float(result))
        if result.shape != x.shape:
            try:
                result = np.broadcast_to(result, x.shape).astype(np.float64, copy=True)
            except ValueError as exc:
                raise DataValidationError(
                    _("Function '{function}' returned shape {shape}; expected {expected}.").format(
                        function=self.display_name, shape=result.shape, expected=x.shape)
                ) from exc
        return result

    def derived_values(
        self, parameters: Mapping[str, float], metadata: Mapping[str, Any] | None = None
    ) -> dict[str, float | None]:
        self._validate_intrinsic_domain(parameters)
        result: dict[str, float | None] = {}
        for name, evaluator in self.derived.items():
            try:
                value = float(evaluator(parameters, metadata or {}))
                result[name] = value if np.isfinite(value) else None
            except (ArithmeticError, ValueError, TypeError, ExpressionError):
                # A user formula may divide by zero or name an unknown symbol.
                result[name] = None
        return result


_POSITIVE = np.finfo(np.float64).tiny
_SQRT_2PI = math.sqrt(2 * math.pi)


def _gaussian(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    sigma = p["sigma"]
    z = (x - p["center"]) / sigma
    return p["area"] * np.exp(-0.5 * z * z) / (sigma * _SQRT_2PI)


def _scaled_lorentzian(displacement, area, gamma):
    radius = np.hypot(displacement, gamma)
    return (area / radius) * (gamma / radius) / math.pi


def _lorentzian(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    return _scaled_lorentzian(x - p["center"], p["area"], p["gamma"])


def _voigt(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    from scipy.special import voigt_profile
    return p["area"] * voigt_profile(x - p["center"], p["sigma"], p["gamma"])


def _pseudo_voigt(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    fwhm = p["fwhm"]
    eta = p["eta"]
    sigma = fwhm / (2 * math.sqrt(2 * math.log(2)))
    gamma = fwhm / 2
    displacement = x - p["center"]
    gaussian = (p["area"] * np.exp(-0.5 * (displacement / sigma) ** 2)
                / (sigma * _SQRT_2PI))
    lorentzian = _scaled_lorentzian(displacement, p["area"], gamma)
    return (1 - eta) * gaussian + eta * lorentzian


def _constant(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    return np.full_like(x, p["offset"])


def _linear(x: np.ndarray, p: Mapping[str, float], _: Mapping[str, Any]) -> np.ndarray:
    return p["intercept"] + p["slope"] * x


def _point_polynomial_degree(x: np.ndarray, y: np.ndarray) -> int:
    if len(np.unique(x)) != len(x):
        raise DataValidationError(_("Polynomial points must have distinct x coordinates."))
    if len(x) > 51:
        raise DataValidationError(_("A polynomial through points has degree = points − 1, at most 50: "
                                    "use at most 51 points, or fit a polynomial of lower degree."))
    return len(x) - 1


def _point_polynomial_initial(x: np.ndarray, y: np.ndarray, metadata: Mapping[str, Any]) -> Mapping[str, float]:
    # Solve on a scaled domain before converting to the existing c0+c1*x+... basis.
    # Never replace that public coefficient convention silently.
    if len(x) == 1:
        coefficients = np.array([y[0]])
    else:
        import warnings
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", np.exceptions.RankWarning)
                coefficients = np.polynomial.Polynomial.fit(x, y, int(metadata["order"])).convert().coef
        except (np.exceptions.RankWarning, np.linalg.LinAlgError) as exc:
            raise DataValidationError(_("These points do not define a numerically reliable polynomial.")) from exc
    coefficients = np.pad(coefficients, (0, int(metadata["order"]) + 1 - len(coefficients)))
    calculated = np.polynomial.polynomial.polyval(x, coefficients)
    if not np.all(np.isfinite(coefficients)) or not np.allclose(
        calculated, y, rtol=1e-6, atol=max(float(np.max(np.abs(y))), 1.0)*1e-8
    ):
        raise DataValidationError(_("These points cannot define a numerically reliable polynomial. "
                                    "Remove points or spread their x coordinates farther apart."))
    return {f"c{i}": float(value) for i, value in enumerate(coefficients)}


def _polynomial_specs(metadata: Mapping[str, Any]) -> tuple[ParameterSpec, ...]:
    order = int(metadata.get("order", 2))
    if not 0 <= order <= 50:
        raise DataValidationError(_("Polynomial order must be between 0 and 50."))
    return tuple(ParameterSpec(f"c{degree}", 0.0) for degree in range(order + 1))


def _polynomial(x: np.ndarray, p: Mapping[str, float], metadata: Mapping[str, Any]) -> np.ndarray:
    order = int(metadata.get("order", len(p) - 1))
    return np.polynomial.polynomial.polyval(x, [p[f"c{degree}"] for degree in range(order + 1)])


def _spline_specs(metadata: Mapping[str, Any]) -> tuple[ParameterSpec, ...]:
    nodes = metadata.get("x_nodes", [])
    if len(nodes) < 2:
        raise DataValidationError(_("A cubic spline requires at least two x nodes."))
    return tuple(ParameterSpec(f"y{index}", 0.0) for index in range(len(nodes)))


def _spline(x: np.ndarray, p: Mapping[str, float], metadata: Mapping[str, Any]) -> np.ndarray:
    x_nodes = np.asarray(metadata.get("x_nodes", []), dtype=float)
    if len(x_nodes) < 2 or np.any(~np.isfinite(x_nodes)) or np.any(np.diff(x_nodes) <= 0):
        # N_ (not _): evaluator code must not reference the translation state, or provenance cannot verify it.
        raise DataValidationError(N_("Spline x nodes must be finite and strictly increasing."))
    y_nodes = np.asarray([p[f"y{index}"] for index in range(len(x_nodes))], dtype=float)
    x = np.asarray(x, dtype=float)
    if len(x_nodes) == 2:
        slope = (y_nodes[1] - y_nodes[0]) / (x_nodes[1] - x_nodes[0])
        return y_nodes[0] + slope * (x - x_nodes[0])
    from scipy.interpolate import CubicSpline
    spline = CubicSpline(x_nodes, y_nodes, bc_type="natural", extrapolate=True)
    shape = x.shape
    x = np.atleast_1d(x)
    values = np.asarray(spline(x), dtype=float)
    # A natural spline has zero curvature at its end nodes and continues as a
    # straight line: extrapolating the end cubics would diverge quickly.
    slopes = spline(x_nodes[[0, -1]], 1)
    below, above = x < x_nodes[0], x > x_nodes[-1]
    values[below] = y_nodes[0] + slopes[0] * (x[below] - x_nodes[0])
    values[above] = y_nodes[-1] + slopes[1] * (x[above] - x_nodes[-1])
    return values.reshape(shape)


def builtin_definitions() -> tuple[FunctionDefinition, ...]:
    """Every built-in function: the historical eight first, then the extended set."""
    from curvemole.core.function_catalog import annotate_builtin
    from curvemole.core.functions_extra import extra_definitions

    return (tuple(annotate_builtin(definition) for definition in _core_definitions())
            + extra_definitions() + _automatic_definitions())


def _automatic_definitions() -> tuple[FunctionDefinition, ...]:
    # Frozen automatic backgrounds (not offered by function pickers).
    from curvemole.core.tabulated_background import tabulated_definition

    return (tabulated_definition(),)


@functools.cache
def builtin_identifiers() -> frozenset[str]:
    """Identifiers of every built-in function (cached)."""
    return frozenset(definition.identifier for definition in builtin_definitions())


def _core_definitions() -> tuple[FunctionDefinition, ...]:
    area = ParameterSpec("area", 1.0)
    center = ParameterSpec("center", 0.0)
    sigma = ParameterSpec("sigma", 1.0, _POSITIVE)
    gamma = ParameterSpec("gamma", 1.0, _POSITIVE)
    fwhm = ParameterSpec("fwhm", 1.0, _POSITIVE)
    return (
        FunctionDefinition(
            "gaussian",
            "Gaussian",
            "peak",
            _gaussian,
            (area, center, sigma),
            derived={"area": lambda p, m: p["area"], "FWHM": lambda p, m: 2.354820045 * p["sigma"]},
            description="Area-normalised Gaussian peak; sigma is the standard deviation.",
            intrinsic_bounds=True,
        ),
        FunctionDefinition(
            "lorentzian",
            "Lorentzian",
            "peak",
            _lorentzian,
            (area, center, gamma),
            derived={"area": lambda p, m: p["area"], "FWHM": lambda p, m: 2 * p["gamma"]},
            description="Area-normalised Lorentzian peak; gamma is HWHM.",
            intrinsic_bounds=True,
        ),
        FunctionDefinition(
            "voigt",
            "Voigt",
            "peak",
            _voigt,
            (area, center, sigma, gamma),
            derived={
                "area": lambda p, m: p["area"],
                "FWHM": lambda p, m: 0.5346 * 2 * p["gamma"]
                + math.sqrt(0.2166 * (2 * p["gamma"]) ** 2 + (2.354820045 * p["sigma"]) ** 2),
            },
            description="Area-normalised convolution of Gaussian and Lorentzian profiles.",
            intrinsic_bounds=True,
        ),
        FunctionDefinition(
            "pseudo_voigt",
            "Pseudo-Voigt",
            "peak",
            _pseudo_voigt,
            (area, center, fwhm, ParameterSpec("eta", 0.5, 0.0, 1.0)),
            derived={"area": lambda p, m: p["area"], "FWHM": lambda p, m: p["fwhm"]},
            description="Area-normalised linear mixture with common FWHM and eta in [0, 1].",
            intrinsic_bounds=True,
        ),
        FunctionDefinition(
            "constant",
            "Constant",
            "generic",
            _constant,
            (ParameterSpec("offset", 0.0),),
        ),
        FunctionDefinition(
            "linear",
            "Linear",
            "generic",
            _linear,
            (ParameterSpec("intercept", 0.0), ParameterSpec("slope", 0.0)),
        ),
        FunctionDefinition(
            "polynomial",
            "Polynomial",
            "generic",
            _polynomial,
            parameter_factory=_polynomial_specs,
            configuration_specs=(FunctionOptionSpec("order", N_("Polynomial degree"), 2, minimum=0, maximum=50, from_points=_point_polynomial_degree),),
            point_initializer=_point_polynomial_initial,
            minimum_points=2,
        ),
        FunctionDefinition(
            "cubic_spline",
            "Cubic spline",
            "generic",
            _spline,
            parameter_factory=_spline_specs,
        ),
    )


def formula_definition(
    identifier: str,
    display_name: str,
    formula: str,
    *,
    kind: str = "generic",
    defaults: Mapping[str, float] | None = None,
    bounds: Mapping[str, tuple[float, float]] | None = None,
    derived_formulas: Mapping[str, str] | None = None,
    strict: bool = False,
) -> FunctionDefinition:
    """A user formula function.

    ``strict`` (for new definitions; saved ones still load) rejects a function
    name used as a parameter name, calls with too many or too few arguments,
    and derived formulas that use symbols other
    than the parameters (otherwise they give no value).
    """
    expression = SafeExpression.compile(formula)
    if strict:
        import ast

        expression.check_argument_counts()

        from curvemole.core.expressions import _FUNCTIONS

        called = {id(node.func) for node in ast.walk(expression._tree) if isinstance(node, ast.Call)}
        bare = sorted({node.id for node in ast.walk(expression._tree)
                       if isinstance(node, ast.Name) and node.id in _FUNCTIONS and id(node) not in called})
        if bare:
            raise ExpressionError(_("'{name}' is a mathematical function, not a parameter: call it as "
                                    "{name}(…) or choose another parameter name.").format(name=bare[0]))
    parameter_names = tuple(name for name in expression.variables if name != "x")
    default_values = defaults or {}
    parameter_bounds = bounds or {}
    specs = tuple(
        ParameterSpec(
            name,
            float(default_values.get(name, 1.0)),
            float(parameter_bounds.get(name, (-math.inf, math.inf))[0]),
            float(parameter_bounds.get(name, (-math.inf, math.inf))[1]),
        )
        for name in parameter_names
    )

    def evaluator(x: np.ndarray, values: Mapping[str, float], metadata: Mapping[str, Any]) -> np.ndarray:
        return np.asarray(expression.evaluate({"x": x, **values}), dtype=float)

    derived: dict[str, DerivedEvaluator] = {}
    for quantity, derived_source in (derived_formulas or {}).items():
        compiled = SafeExpression.compile(derived_source)
        if strict:
            compiled.check_argument_counts()
        unknown = sorted(set(compiled.variables) - set(parameter_names)) + list(compiled.references)
        if strict and unknown:
            raise ExpressionError(_("Derived formula '{quantity}' uses unknown symbol(s): {symbols}. "
                                    "It may use only the function's parameters.").format(
                quantity=quantity, symbols=", ".join(unknown)))
        derived[quantity] = lambda values, metadata, expr=compiled: float(expr.evaluate(values))

    return FunctionDefinition(
        identifier=identifier,
        display_name=display_name,
        kind=kind,
        evaluator=evaluator,
        parameter_specs=specs,
        derived=derived,
        description=f"User formula: {formula}",
        custom_metadata={
            "formula": formula,
            "defaults": dict(default_values),
            "bounds": {key: list(value) for key, value in parameter_bounds.items()},
            "derived_formulas": dict(derived_formulas or {}),
        },
    )
