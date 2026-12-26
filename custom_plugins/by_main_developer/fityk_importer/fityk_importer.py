"""Read Fityk saved-state .fit files as data, without executing their commands."""

from __future__ import annotations

import ast
import math
import re
import shlex
from pathlib import Path

import numpy as np

from curvemole.core.data import Curve, Series
from curvemole.core.errors import ConstraintError, DataValidationError
from curvemole.core.models import Component

_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
#: A saved data value: Fityk also writes nan, -nan and inf.
_VALUE = rf"{_NUMBER}|[+-]?(?:nan|inf(?:inity)?)"
_POINT = re.compile(
    rf"X\[(\d+)\]\s*=\s*({_VALUE})\s*,\s*Y\[\1\]\s*=\s*({_VALUE})"
    rf"\s*,\s*S\[\1\]\s*=\s*({_VALUE})\s*,\s*A\[\1\]\s*=\s*([01])\s*$",
    re.I,
)
_FUNC = re.compile(r"^%([\w]+)\s*=\s*([A-Za-z]\w*)\((.*)\)$")
_VAR = re.compile(r"^\$([\w]+)\s*=\s*(.+)$")
_MODEL = re.compile(r"^(?:@(\d+|\*)\s*:\s*)?F\s*(\+?=)\s*(.*)$")
#: Commands that change data or a model and are not converted.
_UNSUPPORTED = re.compile(
    r"^(?:@[\d*+]+\s*(?::|=(?!\s*0\s*$))|(?:guess|delete|copy)\b|%\w+\.\w+\s*=|[XYAS]\s*(?:\[.*?\])?\s*[-+*/]?=|[FZ]\b)")
#: Longest expression evaluated; the ones Fityk saves are far shorter.
MAX_EXPRESSION = 2000
_TITLE = re.compile(r"^(?:@(\d+)\s*:\s*)?title\s*=\s*['\"](.*?)['\"]$")
#: Largest (decompressed) project read; a small .fit.gz must not exhaust memory.
MAX_PROJECT_BYTES = 256 * 1024 * 1024

# --- translations -------------------------------------------------------------
# User-visible texts are marked with _(), N_() and ngettext() and translated
# through the gettext catalog in locale/ (edited on Weblate; regenerate the
# template with scripts/update_plugin_translations.py). Without CurveMole's
# plugin API 1.2 or a catalog for the interface language, English is shown.
def _load_catalog():
    try:
        from curvemole.plugin_api import current_language, load_catalog
    except ImportError:  # CurveMole before plugin API 1.2: English only
        return None
    try:
        return load_catalog(Path(__file__).resolve().parent / "locale", "fityk_importer",
                            current_language())
    except Exception:  # noqa: BLE001 - a damaged catalog must not stop the plugin
        return None


_CATALOG = _load_catalog()


def _(message):
    """Translate a message into CurveMole's interface language."""
    return _CATALOG.gettext(message) if _CATALOG is not None and message else message


def N_(message):  # noqa: N802 - gettext marker: translated later with _()
    """Mark a constant for translation without translating it yet."""
    return message


def ngettext(singular, plural, count):
    """Translate a message whose form depends on ``count``."""
    if _CATALOG is not None:
        return _CATALOG.ngettext(singular, plural, count)
    return singular if count == 1 else plural


def _split_arguments(value):
    parts, start, depth = [], 0, 0
    for index, char in enumerate(value):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(value[start:index].strip())
            start = index + 1
    parts.append(value[start:].strip())
    return parts


class FitykImportError(DataValidationError, ValueError):
    """A file that cannot be imported: CurveMole reports it and keeps the plugin enabled."""


class _Variables(dict):
    """Fityk ``$variables``; each is evaluated once, however often it is used."""

    def __init__(self, *args):
        super().__init__(*args)
        self.values_known = {}


def _split_domain(expr):
    """``~5 [0:10]`` as ``("~5", "0", "10")``; the limits are None without a domain."""
    expr = expr.strip()
    start = expr.rfind("[")
    if not expr.endswith("]") or start < 0:
        return expr, None, None
    lower, separator, upper = expr[start + 1:-1].partition(":")
    return expr[:start].strip(), (lower.strip() if separator else None), (upper.strip() if separator else None)


def _resolve(expr, variables):
    """Follow plain references: ``(kind, text, variable)`` of a function argument.

    ``kind`` is "free" for ``~number``, "derived" for an expression that depends on
    a free variable, and "fixed" for a constant.
    """
    text, variable, seen = expr.strip(), None, set()
    while re.fullmatch(r"\$\w+", text) and text[1:] in variables and text[1:] not in seen:
        variable = text[1:]
        seen.add(variable)
        text = variables[variable].strip()
    if text.startswith("~"):
        return "free", text, variable
    pending, visited = [text], set()
    while pending:
        part = pending.pop()
        if "~" in part:
            return "derived", text, variable
        for name in re.findall(r"\$(\w+)", part):
            if name not in visited and name in variables:
                visited.add(name)
                pending.append(variables[name])
    return "fixed", text, variable


def _numeric(expr, variables, seen=frozenset()):
    """Evaluate only arithmetic and named numeric variables; never execute Python."""
    if len(expr) > MAX_EXPRESSION:
        raise ValueError(_("Unsupported Fityk expression"))
    expr = _split_domain(expr)[0]  # without the domain of a free variable
    expr = expr.lstrip("~").replace("{", "(").replace("}", ")").replace("^", "**")
    expr = re.sub(r"\$([A-Za-z_]\w*)", r"\1", expr)
    operators = {
        ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b,
        ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b,
        # math.pow stays real: (-8)^0.5 is a ValueError, not a complex number.
        ast.Pow: math.pow,
    }

    def visit(node):
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (float, int):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id == "pi":
                return math.pi
            if node.id == "ln2":
                return math.log(2)
            if node.id in seen or node.id not in variables:
                raise ValueError(_("Unresolved Fityk variable: {name}").format(name=node.id))
            known = getattr(variables, "values_known", {})
            if node.id not in known:
                known[node.id] = _numeric(variables[node.id], variables, seen | {node.id})
            return known[node.id]
        if isinstance(node, ast.UnaryOp) and type(node.op) in (ast.UAdd, ast.USub):
            v = visit(node.operand)
            return v if isinstance(node.op, ast.UAdd) else -v
        if isinstance(node, ast.BinOp) and type(node.op) in operators:
            return operators[type(node.op)](visit(node.left), visit(node.right))
        raise ValueError(_("Unsupported Fityk expression"))

    try:
        result = float(visit(ast.parse(expr, mode="eval")))
    except (RecursionError, MemoryError, TypeError) as exc:  # e.g. deeply nested input
        raise ValueError(_("Unsupported Fityk expression")) from exc
    if not math.isfinite(result):
        raise ValueError(_("Nonfinite Fityk parameter"))
    return result


def _model_component(name, definition, variables, notes=None):
    """The CurveMole component of a Fityk function; ``notes`` receives what is lost."""
    notes = [] if notes is None else notes
    kind, arguments = definition
    names = {
        "Gaussian": ("height", "center", "hwhm"),
        "GaussianA": ("area", "center", "hwhm"),
        "Lorentzian": ("height", "center", "hwhm"),
        "LorentzianA": ("area", "center", "hwhm"),
        "PseudoVoigt": ("height", "center", "hwhm", "shape"),
        "PseudoVoigtA": ("area", "center", "hwhm", "shape"),
        "Voigt": ("height", "center", "gwidth", "shape"),
        "VoigtA": ("area", "center", "gwidth", "shape"),
        "Constant": ("height",),
        "Linear": ("intercept", "slope"),
    }.get(kind)
    polynomial = re.fullmatch(r"Polynomial([2-6])", kind)
    order = {"Quadratic": 2, "Cubic": 3}.get(kind, int(polynomial[1]) if polynomial else None)
    if order:
        names = tuple(f"a{i}" for i in range(order + 1))
    if kind == "Spline":
        count = len(_split_arguments(arguments))
        if count < 4 or count % 2:
            raise ValueError(_("Spline requires at least two X/Y nodes"))
        names = tuple(f"{'x' if i % 2 == 0 else 'y'}{i // 2}" for i in range(count))
    if names is None:
        raise ValueError(_("Unsupported function {name}").format(name=kind))
    args = _split_arguments(arguments)
    supplied = {}
    aliases = {"a": "height"}
    if kind == "Linear":
        aliases.update({"a0": "intercept", "a1": "slope"})
    for index, arg in enumerate(args):
        if "=" in arg:
            key, expr = arg.split("=", 1)
            supplied[aliases.get(key.strip(), key.strip())] = expr.strip()
        elif index < len(names):
            supplied[names[index]] = arg
    if kind in ("PseudoVoigt", "PseudoVoigtA"):
        supplied.setdefault("shape", "0.5")
    values = {key: _numeric(supplied[key], variables) for key in names}
    h = values.get("height", 0.0)
    width = values.get("hwhm", values.get("gwidth", 0.0))
    if kind in ("Gaussian", "GaussianA", "Lorentzian", "LorentzianA",
                "PseudoVoigt", "PseudoVoigtA", "Voigt", "VoigtA") and width == 0:
        raise ValueError(_("Peak width must be positive"))
    # Fityk fits can converge to a negative width. The height-based functions
    # depend on its square; the area ones contain area/width, so the sign of the
    # area changes with it.
    sign = -1.0 if width < 0 else 1.0
    width = abs(width)
    if "area" in values:
        values["area"] *= sign
    if kind == "Gaussian":
        fid = "gaussian"
        initial = {"area": h * width * math.sqrt(math.pi / math.log(2)),
                   "center": values["center"], "sigma": width / math.sqrt(2 * math.log(2))}
    elif kind == "GaussianA":
        fid = "gaussian"
        initial = {"area": values["area"], "center": values["center"],
                   "sigma": width / math.sqrt(2 * math.log(2))}
    elif kind == "Lorentzian":
        fid = "lorentzian"
        initial = {"area": h * math.pi * width, "center": values["center"], "gamma": width}
    elif kind == "LorentzianA":
        fid = "lorentzian"
        initial = {"area": values["area"], "center": values["center"], "gamma": width}
    elif kind == "PseudoVoigt":
        shape = values["shape"]
        if not 0 <= shape <= 1:
            raise ValueError(_("PseudoVoigt shape must be within [0, 1]"))
        ga = (1 - shape) * math.sqrt(math.pi / math.log(2))
        lo = shape * math.pi
        fid = "pseudo_voigt"
        initial = {"area": h * width * (ga + lo), "center": values["center"],
                   "fwhm": 2 * width, "eta": lo / (ga + lo)}
    elif kind == "PseudoVoigtA":
        shape = values["shape"]
        if not 0 <= shape <= 1:
            raise ValueError(_("PseudoVoigtA shape must be within [0, 1]"))
        fid = "pseudo_voigt"
        initial = {"area": values["area"], "center": values["center"],
                   "fwhm": 2 * width, "eta": shape}
    elif kind in ("Voigt", "VoigtA"):
        from scipy.special import voigt_profile

        # Fityk: gwidth = sqrt(2)*sigma; shape = gamma/gwidth.
        sigma = width / math.sqrt(2)
        gamma = width * abs(values["shape"])
        area = (values["area"] if kind == "VoigtA" else
                h / float(voigt_profile(0.0, sigma, gamma)))
        if gamma == 0:
            fid = "gaussian"
            initial = {"area": area, "center": values["center"], "sigma": sigma}
        else:
            fid = "voigt"
            initial = {"area": area, "center": values["center"],
                       "sigma": sigma, "gamma": gamma}
    elif kind == "Constant":
        fid, initial = "constant", {"offset": h}
    elif order:
        fid = "polynomial"
        initial = {f"c{i}": values[f"a{i}"] for i in range(len(names))}
    elif kind == "Spline":
        fid = "cubic_spline"
        initial = {f"y{i}": values[f"y{i}"] for i in range(len(names) // 2)}
    else:
        fid, initial = "linear", values
    metadata = {"order": order} if order else {}
    if kind == "Spline":
        metadata["x_nodes"] = [values[f"x{i}"] for i in range(len(names) // 2)]
        if np.any(np.diff(metadata["x_nodes"]) <= 0):
            raise ValueError(_("Spline X nodes must be strictly increasing"))
    component = Component.create(fid, name=name, initial=initial, metadata=metadata)
    component.is_background = kind in ("Constant", "Linear", "Spline") or bool(order)
    component.metadata["fityk"] = {"function": kind, "arguments": arguments}
    # Which Fityk argument sets each parameter, with its conversion factor. The
    # conversions that also depend on another argument (height -> area,
    # shape -> gamma, shape -> eta of the height-based PseudoVoigt) are not here.
    if kind == "Constant":
        source = {"offset": ("height", 1.0)}
    elif kind == "Linear":
        source = {"intercept": ("intercept", 1.0), "slope": ("slope", 1.0)}
    elif order:
        source = {f"c{i}": (f"a{i}", 1.0) for i in range(len(names))}
    elif kind == "Spline":
        source = {f"y{i}": (f"y{i}", 1.0) for i in range(len(names) // 2)}
    else:
        source = {"center": ("center", 1.0)}
        if kind in ("Voigt", "VoigtA"):
            source["sigma"] = ("gwidth", sign / math.sqrt(2))
        elif fid == "gaussian":
            source["sigma"] = ("hwhm", sign / math.sqrt(2 * math.log(2)))
        elif fid == "lorentzian":
            source["gamma"] = ("hwhm", sign)
        else:
            source["fwhm"] = ("hwhm", 2 * sign)
        if kind.endswith("A"):
            source["area"] = ("area", sign)
        if kind == "PseudoVoigtA":
            source["eta"] = ("shape", 1.0)
    component.metadata["fityk"]["parameter_sources"] = {
        target: supplied[argument] for target, (argument, _factor) in source.items()}
    resolved = {argument: _resolve(supplied[argument], variables) for argument in names}

    def note(text, argument):
        notes.append(f"%{name}: " + text.format(parameter=argument, expression=supplied[argument][:60]))

    # A literal number is fixed in Fityk; ~number is adjustable. An expression of
    # adjustable variables keeps its value and becomes adjustable on its own.
    for argument, (state, _text, _variable) in resolved.items():
        if state == "derived":
            note(_("{parameter} was computed from other parameters ({expression}); it is now independent"),
                 argument)
    for target, (argument, factor) in source.items():
        state, text, _variable = resolved[argument]
        parameter = component.parameters[target]
        parameter.fixed = state == "fixed"
        _value, low, high = _split_domain(text)
        if state != "free" or (low is None and high is None):
            continue
        low = _numeric(low, variables) * factor if low else -math.inf * factor
        high = _numeric(high, variables) * factor if high else math.inf * factor
        low, high = max(parameter.minimum, min(low, high)), min(parameter.maximum, max(low, high))
        # Fityk can save a value outside its domain; keep the value, not the limit.
        if not low <= parameter.value <= high:
            note(_("the limits of {parameter} exclude its saved value; they were not imported"), argument)
        low, high = (low if low <= parameter.value else parameter.minimum,
                     high if parameter.value <= high else parameter.maximum)
        previous = parameter.minimum, parameter.maximum
        parameter.minimum, parameter.maximum = low, high
        try:
            parameter.validate()
        except ConstraintError:
            parameter.minimum, parameter.maximum = previous
            note(_("the limits of {parameter} are not valid; they were not imported"), argument)

    converted = {argument for argument, _factor in source.values()}
    indirect = [argument for argument in names if argument not in converted and argument[0] != "x"]
    for argument in indirect:
        state, text, _variable = resolved[argument]
        # The default domain of a shape [0:1] is implied by eta and gamma >= 0.
        if state == "free" and any(_split_domain(text)[1:]) and not (
                argument == "shape" and _split_domain(text)[1:] == ("0", "1")):
            note(_("the limits of {parameter} have no equivalent and were not imported"), argument)

    def adjustable(target, *arguments):
        """Free unless every argument is fixed; report a constraint that disappears."""
        fixed = [argument for argument in arguments if resolved[argument][0] == "fixed"]
        component.parameters[target].fixed = len(fixed) == len(arguments)
        if len(fixed) < len(arguments) and arguments[0] in fixed:
            note(_("{parameter} was fixed and has no equivalent; it can now change in a fit"), arguments[0])

    if kind == "PseudoVoigt":
        adjustable("eta", "shape")
        adjustable("area", "height", "hwhm", "shape")
    elif kind == "Voigt":
        # With a fixed shape only, the shape itself is reported below.
        adjustable("area", "height", "gwidth", *(["shape"] if fid == "voigt" else []))
    elif kind in ("Gaussian", "Lorentzian"):
        adjustable("area", "height", "hwhm")
    if fid == "voigt":
        adjustable("gamma", "shape", "gwidth")
    return component


def _load_external(spec, directory):
    """Simple text X/Y(/sigma) references; complex xylib formats need Fityk."""
    words = shlex.split(spec)
    if not words:
        raise ValueError(_("Missing data path"))
    drive = re.match(r"[A-Za-z]:(?=[\\/])", words[0])  # C:\\data\\x.dat:1:2::
    prefix = drive[0] if drive else ""
    fields = words[0][len(prefix):].split(":")
    file_name = (prefix + fields[0]).replace("_SCRIPT_DIR_", str(directory))
    source = Path(file_name)
    if not source.is_absolute():
        source = directory / source
    xcol = int(fields[1]) if len(fields) > 1 and fields[1] else 1
    ycol = int(fields[2]) if len(fields) > 2 and fields[2] else 2
    scol = int(fields[3]) if len(fields) > 3 and fields[3] else None
    if any(v < 0 for v in (xcol, ycol, scol or 0)):
        raise ValueError(_("Negative data column"))
    try:
        data = np.loadtxt(source, delimiter="," if source.suffix.lower() == ".csv" else None,
                          comments="#", ndmin=2)
    except ValueError:
        # NumPy's message quotes the file's content; never echo it.
        raise ValueError(_("The data file does not contain readable numeric columns.")) from None
    if data.shape[0] < 2:
        raise ValueError(_("At least two points are required"))
    def col(n):
        return np.arange(len(data), dtype=float) if n == 0 else data[:, n - 1]
    return col(xcol), col(ycol), None if scol is None else col(scol)


def _strip_comment(line):
    """The line without a trailing ``#`` comment; a ``#`` inside quotes is kept."""
    quote = None
    for index, char in enumerate(line):
        if quote:
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
        elif char == "#":
            return line[:index].strip()
    return line.strip()


def _commands(source):
    """Commands of a script: lines, or parts of a line separated by ``;`` outside quotes."""
    for raw in source.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # Strip inline comments outside quoted strings (Fityk state output).
        line, quote, start = _strip_comment(line), None, 0
        for index, char in enumerate(line):
            if quote:
                quote = None if char == quote else quote
            elif char in "'\"":
                quote = char
            elif char == ";":
                yield line[start:index].strip()
                start = index + 1
        yield line[start:].strip()


def _read_project(path):
    """Text of the project and the warnings raised by reading it."""
    if path.suffix.lower() == ".gz":
        import gzip
        opener = gzip.open
    else:
        opener = open
    try:
        with opener(path, "rb") as stream:
            content = stream.read(MAX_PROJECT_BYTES + 1)
    except (OSError, EOFError) as exc:
        raise FitykImportError(_("The Fityk project cannot be read: {error}").format(error=exc)) from exc
    if len(content) > MAX_PROJECT_BYTES:
        raise FitykImportError(_("The Fityk project is too large to import."))
    try:
        return content.decode("utf-8-sig"), []
    except UnicodeDecodeError:
        # Only titles can hold other characters: numbers and commands are ASCII.
        return content.decode("latin-1"), [_("The file is not UTF-8: check accented letters in titles.")]


def parse_project(path):
    path = Path(path)
    if path.suffix.lower() not in (".fit", ".gz"):
        raise FitykImportError(_("Choose a Fityk .fit project"))
    source, warnings = _read_project(path)
    if not re.match(r"\s*#\s*Fityk\b", source, re.I):
        raise FitykImportError(_("This is not a Fityk project (.fit saved state or script)"))
    datasets, expected = {}, {}
    definitions, variables, models = {}, _Variables(), {}
    current = 0

    def dataset(index):
        return datasets.setdefault(
            index, {"points": {}, "title": f"Dataset {index}", "external": None})

    dataset(0)
    for line in _commands(source):
        added = re.match(r"^@\+\s*([=<])\s*(.*)$", line)
        if added:
            first = datasets[0]
            unused = len(datasets) == 1 and not first["points"] and not first["external"]
            # In a script the first file goes to the initial, empty @0.
            current = 0 if added[1] == "<" and unused else max(datasets) + 1
            if added[1] == "<":
                dataset(current)["external"] = added[2]
            else:
                dataset(current)
                if added[2].strip() != "0":
                    warnings.append(_("Command not imported: {command}").format(command=line[:70]))
            continue
        use = re.fullmatch(r"use\s+@(\d+)", line)
        if use:
            current = int(use[1])
            dataset(current)
            continue
        title = _TITLE.fullmatch(line)
        if title:
            dataset(int(title[1]) if title[1] else current)["title"] = title[2]
            continue
        point = _POINT.fullmatch(line)
        if point:
            dataset(current)["points"][int(point[1])] = (
                float(point[2]), float(point[3]), float(point[4]), point[5] == "1")
            continue
        size = re.fullmatch(r"M\s*=\s*(\d+)", line)
        if size:
            expected[current] = int(size[1])
            continue
        external = re.match(r"^@(\d+)\s*<\s*(.*)$", line)
        if external:
            dataset(int(external[1]))["external"] = external[2]
            continue
        variable = _VAR.fullmatch(line)
        if variable:
            variables[variable[1]] = variable[2]
            continue
        function = _FUNC.fullmatch(line)
        if function:
            definitions[function[1]] = (function[2], function[3])
            continue
        model = _MODEL.fullmatch(line)
        if model:
            targets = (sorted(datasets) if model[1] == "*" else
                       [int(model[1]) if model[1] else current])
            names = re.findall(r"%([A-Za-z_]\w*)", model[3])
            rest = re.sub(r"%[A-Za-z_]\w*(?![\w.(])", "", model[3])
            for idx in targets:
                if rest.strip("+ \t") not in ("0", ""):
                    warnings.append(_("@{index}: inline model functions were not imported").format(index=idx))
                models[idx] = models.get(idx, []) + names if model[2] == "+=" else names
            continue
        if re.fullmatch(r"X\s*=\s*" + _NUMBER, line):
            continue  # saved-state sorting hint, not an axis transformation
        if re.match(r"^(?:@[\d*]+\s*:\s*)?(?:[XYASZ]\s*=|Z\s*\+?=)", line):
            warnings.append(_("Transformation or zero-shift was not applied: {command}")
                            .format(command=line[:70]))
        elif _UNSUPPORTED.match(line):
            warnings.append(_("Command not imported: {command}").format(command=line[:70]))
    prepared = []
    for idx, data in sorted(datasets.items()):
        points = data["points"]
        if points:
            missing = max(expected.get(idx, 0), max(points) + 1) - len(points)
            if missing:
                warnings.append(ngettext(
                    "@{index}: {count} data point is missing from the file or unreadable",
                    "@{index}: {count} data points are missing from the file or unreadable",
                    missing).format(index=idx, count=missing))
            array = np.asarray([points[i][:3] for i in sorted(points)], dtype=float)
            x, y, sigma = array.T
            active = np.asarray([points[i][3] for i in sorted(points)], dtype=bool)
            usable = np.isfinite(sigma) & (sigma > 0)
            unusable = int(np.count_nonzero(~usable))
            if not usable.any():
                sigma = None
                warnings.append(_("@{index}: no positive uncertainties; the spectrum is not weighted")
                                .format(index=idx))
            elif unusable:
                # CurveMole leaves such rows out of the fit; the others keep their weight.
                warnings.append(ngettext(
                    "@{index}: {count} point without a positive uncertainty is left out of fits",
                    "@{index}: {count} points without a positive uncertainty are left out of fits",
                    unusable).format(index=idx, count=unusable))
        elif data["external"]:
            try:
                x, y, sigma = _load_external(data["external"], path.parent)
            except (OSError, ValueError, IndexError) as exc:
                warnings.append(_("@{index}: data file unavailable or unsupported ({error})")
                                .format(index=idx, error=exc))
                continue
            active = np.ones(len(x), dtype=bool)
            if sigma is None:
                warnings.append(_("@{index}: the data file has no uncertainties. Fityk weights such data by "
                                  "max(1, sqrt(y)); here the fit is not weighted").format(index=idx))
        else:
            continue
        if len(x) < 2:
            warnings.append(_("@{index}: fewer than two points").format(index=idx))
            continue
        curve = Curve(data["title"], x, y, sigma_y=sigma, source=str(path),
                      metadata={"fityk_dataset": idx})
        mask = curve.masks[curve.active_mask]
        mask.excluded[:] = ~active
        # The fit uses the row flags. The plot draws boundaries from X intervals.
        order = np.flatnonzero(np.isfinite(x))
        order = order[np.argsort(x[order], kind="stable")]
        edges = np.flatnonzero(np.diff(np.r_[False, mask.excluded[order], False]))
        mask.ranges = [(float(x[order[start]]), float(x[order[stop - 1]]))
                       for start, stop in edges.reshape(-1, 2)]
        components = []
        for name in models.get(idx, []):
            notes = []
            try:
                component = _model_component(name, definitions[name], variables, notes)
            except (KeyError, ValueError, ArithmeticError, SyntaxError, DataValidationError,
                    ConstraintError) as exc:
                warnings.append(f"@{idx} %{name}: {exc}")
                continue
            components.append(component)
            warnings.extend(f"@{idx} {text}" for text in notes)
            nodes = component.metadata.get("x_nodes")
            used = x[active & np.isfinite(x)]
            if nodes and used.size and (used.min() < nodes[0] or used.max() > nodes[-1]):
                warnings.append(_("@{index} %{name}: active data extend beyond the spline nodes, where "
                                  "CurveMole continues the curve differently from Fityk")
                                .format(index=idx, name=name))
        prepared.append((curve, components))
    if not prepared:
        raise FitykImportError(_("No readable Fityk spectra found. {details}")
                         .format(details="; ".join(warnings[:3])))
    # A Fityk $variable used for the same CurveMole parameter in several
    # functions remains a shared, editable parameter. Derived conversions
    # (height -> area, gwidth*shape -> gamma) deliberately stay unlinked.
    shared, uses = {}, {}
    for curve, components in prepared:
        for component in components:
            sources = component.metadata["fityk"]["parameter_sources"]
            for parameter_name, expr in sources.items():
                state, _text, variable = _resolve(expr, variables)
                if state != "free" or variable is None or parameter_name not in component.parameters:
                    continue
                parameter = component.parameters[parameter_name]
                key = (variable, parameter_name)
                prior = shared.get(key)
                if prior and math.isclose(prior[1], parameter.value, rel_tol=1e-12, abs_tol=1e-12):
                    parameter.link = "${" + prior[0] + "}"
                    parameter.validate()
                else:
                    shared[key] = (f"{curve.id}.{component.id}.{parameter_name}", parameter.value)
                    uses.setdefault(variable, []).append(parameter_name)
            # Arguments without a parameter of their own cannot be linked.
            for argument in _split_arguments(component.metadata["fityk"]["arguments"]):
                expr = argument.split("=", 1)[-1].strip()
                state, _text, variable = _resolve(expr, variables)
                if state == "free" and variable is not None and expr not in sources.values():
                    uses.setdefault(variable, []).append(None)
    for variable, targets in uses.items():
        if len(targets) > 1:
            warnings.append(_("${variable} was shared by several parameters that are not all linked now")
                            .format(variable=variable))
    return prepared, warnings


def import_fityk(context):
    prepared, warnings = parse_project(context.path)
    new_project = not context.project.curves
    if new_project:
        context.project.ui_state.update(autoscale_enabled=True, autoscale_mode="all")
    # The saved S column is needed for fitting. Drawing a bar for every S
    # can obscure the peaks and interrupts dense plot rendering on CurveMole 1.4.2.
    hide_errors = any(curve.sigma_y is not None and (new_project or len(curve) > 4000)
                      for curve, _components in prepared)
    hide_errors = hide_errors and context.project.ui_state.get("show_error_bars", True)
    if hide_errors:
        context.project.ui_state["show_error_bars"] = False
    series = Series(f"Fityk: {Path(context.path).stem}")
    context.project.add_series(series)
    for curve, components in prepared:
        context.project.add_curve(curve, series)
        for component in components:
            context.project.add_component(curve.id, component)
    context.data["last_import"] = {
        "path": str(context.path), "spectra": len(prepared),
        "components": sum(len(parts) for _curve, parts in prepared), "warnings": warnings,
    }
    spectra = len(prepared)
    components = sum(len(parts) for _curve, parts in prepared)
    message = [
        ngettext("Imported {count} Fityk spectrum.", "Imported {count} Fityk spectra.",
                 spectra).format(count=spectra),
        ngettext("{count} component imported.", "{count} components imported.",
                 components).format(count=components),
    ]
    if hide_errors:
        message.append(_("Error bars hidden; uncertainties retained."))
    if warnings:
        message.append(_("Not imported or changed: {warnings}").format(warnings="; ".join(warnings[:12])))
        if len(warnings) > 12:
            message.append(ngettext("{count} more message is stored in the project.",
                                    "{count} more messages are stored in the project.",
                                    len(warnings) - 12).format(count=len(warnings) - 12))
    return " ".join(message)


def register(api):
    api.add("importers", "fityk", _("Fityk project (.fit)"), import_fityk,
            description=_("Spectra, active masks and supported peak/background models"))
