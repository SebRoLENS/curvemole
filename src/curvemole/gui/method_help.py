"""A read-only help pane that shows a :class:`~curvemole.core.method_docs.MethodDoc`.

Use it next to any algorithm or operation chooser so every dialog explains its
methods the same way ("Good for", "Avoid when", parameters, references).
"""

from __future__ import annotations

from PySide6.QtWidgets import QTextBrowser, QWidget

from curvemole.core.method_docs import MethodDoc
from curvemole.gui.external import open_url


class MethodHelpPane(QTextBrowser):
    """Shows the documentation of the currently selected method."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setOpenLinks(False)
        self.anchorClicked.connect(open_url)
        self.setMinimumWidth(240)
        self.setAccessibleName(self.tr("Method help"))
        self.show_doc(None)

    def show_doc(self, doc: MethodDoc | None) -> None:
        if doc is None:
            self.setHtml(f"<p><i>{self.tr('Select a method to see when to use it.')}</i></p>")
            return
        self.setHtml(doc.to_html(labels={
            "good_for": self.tr("Good for"),
            "avoid_when": self.tr("Avoid when"),
            "parameters": self.tr("Parameters"),
            "notes": self.tr("Notes"),
            "references": self.tr("References"),
        }))
