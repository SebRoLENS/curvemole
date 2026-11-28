"""Structured in-app documentation for algorithms, functions and operations.

Every user-selectable method (fit function, background algorithm, calculator
operation, optimiser, uncertainty method, …) can describe itself with a
:class:`MethodDoc`. The GUI renders it consistently (``gui.method_help``) and the
manual can be generated from the same text, so the in-app explanation and the
documentation never drift apart.

Texts are plain English sentences; they are extracted for translation.
"""

from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field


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

    def parameter_tooltip(self, name: str) -> str:
        """Short tooltip for one parameter: meaning plus typical value, if known."""
        text = self.parameters.get(name, "")
        typical = self.typical_values.get(name)
        if typical:
            text = f"{text}\nTypical: {typical}" if text else f"Typical: {typical}"
        return text

    def to_html(self, *, labels: Mapping[str, str] | None = None) -> str:
        """Render as simple HTML; ``labels`` translates the section headings."""
        heading = {
            "good_for": "Good for",
            "avoid_when": "Avoid when",
            "parameters": "Parameters",
            "notes": "Notes",
            "references": "References",
        }
        heading.update(labels or {})
        parts = [f"<h3>{html.escape(self.title)}</h3>", f"<p>{html.escape(self.summary)}</p>"]

        def bullet_list(key: str, items: Sequence[str]) -> None:
            if items:
                parts.append(f"<p><b>{html.escape(heading[key])}</b></p><ul>")
                parts.extend(f"<li>{html.escape(item)}</li>" for item in items)
                parts.append("</ul>")

        bullet_list("good_for", self.good_for)
        bullet_list("avoid_when", self.avoid_when)
        if self.parameters:
            parts.append(f"<p><b>{html.escape(heading['parameters'])}</b></p><ul>")
            for name, meaning in self.parameters.items():
                typical = self.typical_values.get(name)
                suffix = f" <i>({html.escape(typical)})</i>" if typical else ""
                parts.append(f"<li><b>{html.escape(name)}</b>: {html.escape(meaning)}{suffix}</li>")
            parts.append("</ul>")
        bullet_list("notes", self.notes)
        bullet_list("references", self.references)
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
