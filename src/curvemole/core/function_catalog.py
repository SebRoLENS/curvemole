"""Categories, search keywords and documentation for fit functions.

Every function definition (built-in, custom formula or plugin) belongs to one
picker category and may carry search keywords and a
:class:`~curvemole.core.method_docs.MethodDoc`. Definitions that declare
nothing fall back to "Custom & plugins" and a summary built from their
description, so older plugins keep working unchanged.

This module is Qt-free: the GUI picker, the manual generator and scripts all
use the same catalogue.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable
from typing import Any

from curvemole.core.method_docs import MethodDoc
from curvemole.i18n import N_, _

SYMMETRIC_PEAKS = N_("Symmetric peaks")
ASYMMETRIC_PEAKS = N_("Asymmetric peaks")
TECHNIQUE_PEAKS = N_("Technique-specific peaks")
STEPS_EDGES = N_("Steps & edges")
DECAYS_KINETICS = N_("Decays & kinetics")
BACKGROUNDS = N_("Backgrounds & baselines")
GROWTH_OTHER = N_("Growth & other")
CUSTOM_PLUGINS = N_("Custom & plugins")

#: Display order of the picker categories.
CATEGORIES: tuple[str, ...] = (
    SYMMETRIC_PEAKS,
    ASYMMETRIC_PEAKS,
    TECHNIQUE_PEAKS,
    STEPS_EDGES,
    DECAYS_KINETICS,
    BACKGROUNDS,
    GROWTH_OTHER,
    CUSTOM_PLUGINS,
)

_CORE = {
    "gaussian": (SYMMETRIC_PEAKS, ("normal", "gauss", "doppler", "instrumental", "symmetric")),
    "lorentzian": (SYMMETRIC_PEAKS, ("cauchy", "lifetime", "natural linewidth", "raman", "symmetric")),
    "voigt": (SYMMETRIC_PEAKS, ("convolution", "gaussian lorentzian", "xps", "raman", "spectroscopy", "symmetric")),
    "pseudo_voigt": (SYMMETRIC_PEAKS, ("pv", "pseudo voigt", "xrd", "xps", "raman", "mixture", "symmetric")),
    "constant": (BACKGROUNDS, ("offset", "flat", "baseline", "background")),
    "linear": (BACKGROUNDS, ("line", "slope", "straight", "baseline", "background")),
    "polynomial": (BACKGROUNDS, ("poly", "quadratic", "cubic", "baseline", "background")),
    "cubic_spline": (BACKGROUNDS, ("spline", "nodes", "interpolation", "baseline", "background")),
}


#: Built-in peaks whose ``area`` parameter is the exact integral (unit area at area = 1).
AREA_NORMALISED_PEAKS = frozenset({
    "gaussian", "lorentzian", "voigt", "pseudo_voigt", "pearson_vii", "moffat", "logistic_peak",
    "pearson_iv", "split_pseudo_voigt", "split_gaussian", "split_lorentzian", "exp_modified_gaussian",
    "skew_normal", "asymmetric_gaussian", "asymmetric_lorentzian", "lognormal_peak", "tch_pseudo_voigt",
    "hypermet",
})


def annotate_builtin(definition: Any) -> Any:
    """Add category, keywords and documentation to one of the original built-ins."""
    from curvemole.core.function_docs import builtin_docs

    category, keywords = _CORE.get(definition.identifier, ("", ()))
    definition.category = definition.category or category
    definition.keywords = definition.keywords or keywords
    if definition.doc is None:
        definition.doc = builtin_docs().get(definition.identifier)
    return definition


def function_category(definition: Any) -> str:
    """The declared category, or "Custom & plugins" when none (or an unknown one) is declared."""
    declared = str(getattr(definition, "category", "") or "")
    if not declared:
        declared = str(getattr(definition, "custom_metadata", {}).get("category", "") or "")
    return declared if declared in CATEGORIES else CUSTOM_PLUGINS


def function_keywords(definition: Any) -> tuple[str, ...]:
    declared = getattr(definition, "keywords", ()) or ()
    if not declared:
        declared = getattr(definition, "custom_metadata", {}).get("keywords", ()) or ()
    if isinstance(declared, str):
        declared = (declared,)
    words = [str(word) for word in declared]
    metadata = getattr(definition, "custom_metadata", {})
    if metadata.get("plugin_owner"):
        words += ["plugin", str(metadata.get("plugin_name") or metadata["plugin_owner"])]
    elif metadata.get("formula"):
        words += ["custom", "formula", "user"]
    return tuple(words)


def function_doc(definition: Any) -> MethodDoc:
    """The function's documentation, or a minimal one built from its description."""
    doc = getattr(definition, "doc", None)
    if isinstance(doc, MethodDoc):
        return doc
    summary = str(getattr(definition, "description", "") or "")
    formula = getattr(definition, "custom_metadata", {}).get("formula")
    if not summary:
        summary = (_("User formula: {formula}").format(formula=formula) if formula
                   else _("No description was provided for this function."))
    return MethodDoc(title=str(definition.display_name), summary=summary)


def normalise_text(text: str) -> str:
    """Case- and accent-insensitive form used for searching ("Šunjić" -> "sunjic")."""
    decomposed = unicodedata.normalize("NFKD", str(text).casefold())
    return "".join(character for character in decomposed if not unicodedata.combining(character))


def matches(query: str, fields: Iterable[str]) -> bool:
    """True when every word of ``query`` occurs in at least one of ``fields``.

    Matching is a substring test on normalised text, so "asym" finds
    "Asymmetric peaks", "xps" finds keywords and "sunjic" finds "Šunjić".
    """
    words = normalise_text(query).split()
    if not words:
        return True
    haystack = [normalise_text(field) for field in fields]
    return all(any(word in field for field in haystack) for word in words)


def search_fields(definition: Any) -> tuple[str, ...]:
    """Every text a function can be found by: name, identifier, category, keywords, description."""
    return (str(definition.display_name), str(definition.identifier), function_category(definition),
            *function_keywords(definition), str(getattr(definition, "description", "") or ""))
