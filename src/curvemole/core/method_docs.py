"""Structured in-app documentation for algorithms, functions and operations.

Every user-selectable method (fit function, background algorithm, calculator
operation, optimiser, uncertainty method, …) can describe itself with a
:class:`MethodDoc`. The GUI renders it consistently (``gui.method_help``) and the
manual can be generated from the same text, so the in-app explanation and the
documentation never drift apart.

Texts are plain English sentences. ``scripts/update_translations.py`` extracts
every literal of a ``MethodDoc(...)`` call (references excepted) into the gettext
catalog; :meth:`MethodDoc.translated` (used by :meth:`to_html` and
:meth:`parameter_tooltip`) shows them in the interface language, while
:meth:`to_markdown` keeps the English text for the manual. Shared constants used
inside docs are marked with :func:`curvemole.i18n.N_`.
"""

from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

from curvemole.i18n import _


@dataclass(frozen=True, slots=True)
class MethodDoc:
    """What a method does, when to use it and what its parameters mean."""

    title: str
    summary: str
    good_for: Sequence[str] = ()
    avoid_when: Sequence[str] = ()
    parameters: Mapping[str, str] = field(default_factory=dict)
    typical_values: Mapping[str, str] = field(default_factory=dict)
    notes: Sequence[str] = ()
    references: Sequence[str] = ()

    def translated(self) -> MethodDoc:
        """This documentation in the interface language (references stay as written)."""
        return replace(
            self,
            title=_(self.title),
            summary=_(self.summary),
            good_for=tuple(_(item) for item in self.good_for),
            avoid_when=tuple(_(item) for item in self.avoid_when),
            parameters={name: _(text) for name, text in self.parameters.items()},
            typical_values={name: _(text) for name, text in self.typical_values.items()},
            notes=tuple(_(item) for item in self.notes),
        )

    def parameter_tooltip(self, name: str) -> str:
        """Short tooltip for one parameter: meaning plus typical value, if known."""
        text = _(self.parameters.get(name, ""))
        typical = self.typical_values.get(name)
        if typical:
            typical_text = _("Typical: {value}").format(value=_(typical))
            text = f"{text}\n{typical_text}" if text else typical_text
        return text

    def to_html(self, *, labels: Mapping[str, str] | None = None) -> str:
        """Render as simple HTML in the interface language.

        ``labels`` may override the section headings.
        """
        doc = self.translated()
        heading = {
            "good_for": _("Good for"),
            "avoid_when": _("Avoid when"),
            "parameters": _("Parameters"),
            "notes": _("Notes"),
            "references": _("References"),
        }
        heading.update(labels or {})
        parts = [f"<h3>{html.escape(doc.title)}</h3>", f"<p>{html.escape(doc.summary)}</p>"]

        def bullet_list(key: str, items: Sequence[str]) -> None:
            if items:
                parts.append(f"<p><b>{html.escape(heading[key])}</b></p><ul>")
                parts.extend(f"<li>{html.escape(item)}</li>" for item in items)
                parts.append("</ul>")

        bullet_list("good_for", doc.good_for)
        bullet_list("avoid_when", doc.avoid_when)
        if doc.parameters:
            parts.append(f"<p><b>{html.escape(heading['parameters'])}</b></p><ul>")
            for name, meaning in doc.parameters.items():
                typical = doc.typical_values.get(name)
                suffix = f" <i>({html.escape(typical)})</i>" if typical else ""
                parts.append(f"<li><b>{html.escape(name)}</b>: {html.escape(meaning)}{suffix}</li>")
            parts.append("</ul>")
        bullet_list("notes", doc.notes)
        bullet_list("references", doc.references)
        return "".join(parts)

    def to_markdown(self) -> str:
        """Render for the manual (Markdown)."""
        lines = [f"### {self.title}", "", self.summary, ""]
        for label, items in (("Good for", self.good_for), ("Avoid when", self.avoid_when)):
            if items:
                lines += [f"**{label}**", ""] + [f"- {item}" for item in items] + [""]
        if self.parameters:
            lines += ["**Parameters**", ""]
            for name, meaning in self.parameters.items():
                typical = self.typical_values.get(name)
                lines.append(f"- `{name}`: {meaning}" + (f" (typical: {typical})" if typical else ""))
            lines.append("")
        for label, items in (("Notes", self.notes), ("References", self.references)):
            if items:
                lines += [f"**{label}**", ""] + [f"- {item}" for item in items] + [""]
        return "\n".join(lines)
