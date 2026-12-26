"""Additive, owner-scoped extension contracts. No Qt dependency."""
from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from dataclasses import replace as dataclass_replace
from functools import wraps
from typing import Any

from curvemole.core.errors import CurveMoleError
from curvemole.i18n import _

KINDS = frozenset({"importers", "exporters", "transformations", "analysis", "actions",
                   "workflows", "import_processors", "panels", "plot_layers", "hooks", "fit_solvers"})


@dataclass(frozen=True)
class Contribution:
    owner: str
    identifier: str
    label: str
    kind: str
    callback: Callable[..., Any]
    description: str = ""
    auto_show: bool = False
    symbol: str = "◆"
    plugin_name: str = ""
    source_sha256: str | None = None


class ExtensionRegistry:
    def __init__(self) -> None:
        self.entries: dict[str, Contribution] = {}

    def values(self, kind: str) -> tuple[Contribution, ...]:
        return tuple(entry for entry in self.entries.values() if entry.kind == kind)

    def remove_owner(self, owner: str) -> None:
        self.entries = {key: value for key, value in self.entries.items() if value.owner != owner}


extensions = ExtensionRegistry()

# The registry used by the fit/analysis currently running in this thread or
# task. Fitter and UncertaintyAnalyzer activate their injected registry while
# they run; outside them the process-wide registry applies.
_ACTIVE_EXTENSIONS: ContextVar[ExtensionRegistry | None] = ContextVar("curvemole_extensions", default=None)


def current_extensions() -> ExtensionRegistry:
    return _ACTIVE_EXTENSIONS.get() or extensions


@contextmanager
def use_extensions(registry: ExtensionRegistry | None):
    token = _ACTIVE_EXTENSIONS.set(registry)
    try:
        yield registry
    finally:
        _ACTIVE_EXTENSIONS.reset(token)


def with_owner_extensions(method: Callable[..., Any]) -> Callable[..., Any]:
    """Run a Fitter/UncertaintyAnalyzer method with its injected extensions active."""
    @wraps(method)
    def run(self: Any, *args: Any, **kwargs: Any) -> Any:
        registry = getattr(self, "extensions", None)
        if registry is None:
            registry = getattr(getattr(self, "fitter", None), "extensions", None)
        if registry is None:
            return method(self, *args, **kwargs)
        with use_extensions(registry):
            return method(self, *args, **kwargs)
    return run


class PluginAPI:
    """Registration facade; legacy register(FunctionDefinition) is additive too."""
    from curvemole.version import PLUGIN_API_VERSION as version

    def __init__(self, manager: Any, owner: str) -> None:
        self._manager = manager
        self.identifier = owner

    def register(self, definition: Any, *, replace: bool = False) -> None:
        if replace:
            raise CurveMoleError(_("Plugins cannot replace registered functions."))
        if definition.identifier in self._manager.registry.identifiers():
            raise CurveMoleError(_("Function already registered: {identifier}").format(
                identifier=definition.identifier))
        original = definition.evaluator
        def evaluate(*args: Any, **kwargs: Any) -> Any:
            return self._manager.invoke(self.identifier, original, *args, **kwargs)
        marked = dataclass_replace(
            definition, display_name=f"{self._manager.symbol(self.identifier)} {definition.display_name}", evaluator=evaluate,
            custom_metadata={**definition.custom_metadata, "plugin_owner": self.identifier,
                             "plugin_source_sha256": self._manager.source_fingerprints.get(self.identifier),
                             "plugin_symbol": self._manager.symbol(self.identifier),
                             "plugin_name": self._manager.plugin_name(self.identifier)})
        self._manager.registry.register(marked)
        self._manager.function_owners[definition.identifier] = self.identifier

    def add(self, kind: str, identifier: str, label: str, callback: Callable[..., Any],
            *, description: str = "", auto_show: bool = False) -> str:
        if kind not in KINDS:
            import difflib

            close = difflib.get_close_matches(str(kind), sorted(KINDS), n=1)
            valid = ", ".join(sorted(KINDS))
            if close:
                raise CurveMoleError(_("Unknown extension kind '{kind}'. Did you mean '{suggestion}'? "
                                       "Valid kinds: {kinds}.").format(kind=kind, suggestion=close[0], kinds=valid))
            raise CurveMoleError(_("Unknown extension kind '{kind}'. Valid kinds: {kinds}.").format(
                kind=kind, kinds=valid))
        if not isinstance(identifier, str) or not identifier.strip():
            raise CurveMoleError(_("Extension identifier for '{kind}' must be a non-empty string.").format(
                kind=kind))
        if not callable(callback):
            raise CurveMoleError(_("Extension '{identifier}' needs a callable callback, not {type}.").format(
                identifier=identifier, type=type(callback).__name__))
        key = f"{self.identifier}:{identifier}"
        target = getattr(self._manager, "extensions", extensions)
        if key in target.entries:
            raise CurveMoleError(_("Extension already registered: {key}").format(key=key))
        def checked(*args: Any, **kwargs: Any) -> Any:
            result = callback(*args, **kwargs)
            if kind == "fit_solvers":
                import numpy as np
                request = args[0]
                vector = np.asarray(result.x, dtype=float)
                lower, upper = request.bounds
                if (vector.shape != request.initial.shape or not np.all(np.isfinite(vector))
                        or np.any(vector < lower) or np.any(vector > upper)
                        or int(result.nfev) != result.nfev or result.nfev < 0):
                    raise CurveMoleError(_("Invalid solver result vector, bounds or evaluation count."))
                # Check the complete protocol while still within the guarded boundary.
                bool(result.success), int(result.status), str(result.message)
            return result

        def guarded(*args: Any, **kwargs: Any) -> Any:
            # Solvers run inside a fit: there every invalid result is the plugin's fault.
            run = self._manager.invoke if kind == "fit_solvers" else self._manager.invoke_command
            return run(self.identifier, checked, *args, **kwargs)
        target.entries[key] = Contribution(
            self.identifier, key, f"{self._manager.symbol(self.identifier)} {label}", kind,
            guarded, description, auto_show, self._manager.symbol(self.identifier),
            self._manager.plugin_name(self.identifier),
            self._manager.source_fingerprints.get(self.identifier))
        return key
