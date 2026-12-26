"""A categorised, searchable picker for functions (and, later, other operations).

The picker is generic: it shows :class:`PickerItem` objects, each with an
identifier, a label, a category, search keywords, an optional
:class:`~curvemole.core.method_docs.MethodDoc` and an optional preview curve.
Fit functions are turned into items by :func:`function_picker_items`; other
features (for example the spectrum calculator) can build their own items and
use a separate settings ``prefix`` so favourites and recents stay separate.

Features: a search field that filters by name, alias, keyword or category;
collapsible category groups; Favourites (star) and the five most recently
used items at the top; a preview pane with a small shape thumbnail and the
"when to use" help; hiding functions or whole categories (hidden ones stay
reachable through search); keyboard navigation (type to filter, arrows, Enter).

:func:`register_picker_action` adds pseudo-entries that run a callback instead
of selecting a function, e.g. "Automatic background (ALS, SNIP, Shirley…)".
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from PySide6.QtCore import (
    QT_TR_NOOP,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QSignalBlocker,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QSplitter,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from curvemole.core.function_catalog import (
    CATEGORIES,
    function_category,
    function_doc,
    function_keywords,
    matches,
)
from curvemole.core.method_docs import MethodDoc
from curvemole.core.plugin_identity import function_tooltip
from curvemole.gui.app_settings import SettingKey, settings_for
from curvemole.gui.method_help import MethodHelpPane
from curvemole.i18n import _

ITEM_ROLE = int(Qt.ItemDataRole.UserRole)
KIND_ROLE = int(Qt.ItemDataRole.UserRole) + 1
RECENT_LIMIT = 5
FAVOURITES_SECTION = QT_TR_NOOP("Favourites")
RECENT_SECTION = QT_TR_NOOP("Recently used")
_STAR_ON, _STAR_OFF = "★", "☆"


@dataclass(frozen=True)
class PickerItem:
    """One entry of the picker."""

    identifier: str
    label: str
    category: str
    keywords: tuple[str, ...] = ()
    doc: MethodDoc | None = None
    tooltip: str = ""
    #: Returns (x, y) for the thumbnail, or None. Called lazily.
    preview: Callable[[], tuple[np.ndarray, np.ndarray] | None] | None = field(default=None, compare=False)
    #: Pseudo-entry: called with the picker's context instead of selecting.
    action: Callable[[Any], Any] | None = field(default=None, compare=False)

    @property
    def is_action(self) -> bool:
        return self.action is not None

    def search_fields(self) -> tuple[str, ...]:
        summary = self.doc.summary if self.doc is not None else ""
        translated = tuple(dict.fromkeys(_(text) for text in (self.label, self.category, summary) if text))
        return (self.label, self.identifier, self.category, *self.keywords, summary, *translated)

    @property
    def display_label(self) -> str:
        """The label in the interface language (labels come from the core or N_())."""
        return _(self.label) if self.label else self.label

    @property
    def display_tooltip(self) -> str:
        if self.tooltip:
            return _(self.tooltip)
        return _(self.doc.summary) if self.doc is not None else self.display_label


# ---------------------------------------------------------------------------
# Pseudo-entries that trigger actions
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _PickerAction:
    scope: str
    category: str
    identifier: str
    label: str
    doc: MethodDoc | None
    callback: Callable[[Any], Any]
    keywords: tuple[str, ...]


_ACTIONS: dict[tuple[str, str], _PickerAction] = {}


def register_picker_action(category: str, identifier: str, label: str, doc: MethodDoc | None,
                           callback: Callable[[Any], Any], *, keywords: Sequence[str] = (),
                           scope: str = "functions") -> None:
    """Add a pseudo-entry that runs ``callback(context)`` instead of choosing a function.

    ``context`` is the object that owns the picker (the main window for the
    function pickers). Registering the same identifier again replaces it.
    """
    if not identifier or not callable(callback):
        raise ValueError("A picker action needs an identifier and a callable callback.")
    _ACTIONS[(scope, identifier)] = _PickerAction(scope, category, identifier, label, doc, callback,
                                                  tuple(keywords))


def unregister_picker_action(identifier: str, *, scope: str = "functions") -> None:
    _ACTIONS.pop((scope, identifier), None)


def picker_actions(scope: str = "functions") -> list[PickerItem]:
    return [PickerItem(action.identifier, action.label, action.category, action.keywords, action.doc,
                       action.doc.summary if action.doc else "", None, action.callback)
            for (item_scope, _identifier), action in _ACTIONS.items() if item_scope == scope]


# ---------------------------------------------------------------------------
# Function items and preview curves
# ---------------------------------------------------------------------------

#: x range and parameter overrides that make a representative thumbnail.
_PREVIEW_HINTS: dict[str, tuple[float, float, dict[str, float], dict[str, Any]]] = {
    "polynomial": (-1.0, 1.0, {"c0": 0.2, "c1": 0.4, "c2": -0.6}, {"order": 2}),
    "cubic_spline": (-1.0, 1.0, {"y0": 0.0, "y1": 1.0, "y2": 0.4}, {"x_nodes": [-1.0, 0.0, 1.0]}),
    "chebyshev": (-1.0, 1.0, {"c0": 0.5, "c1": 0.2, "c2": 0.3, "c3": 0.25}, {"order": 3, "x_min": -1.0, "x_max": 1.0}),
    "constant": (-1.0, 1.0, {"offset": 1.0}, {}),
    "linear": (-1.0, 1.0, {"intercept": 0.5, "slope": 0.4}, {}),
    "exp_decay": (0.0, 5.0, {}, {}),
    "exp_decay_2": (0.0, 30.0, {}, {}),
    "exp_decay_3": (0.0, 200.0, {}, {}),
    "stretched_exponential": (0.0, 8.0, {}, {}),
    "rise_decay": (-2.0, 40.0, {}, {}),
    "arrhenius": (200.0, 1200.0, {}, {}),
    "power_law": (-1.0, 4.0, {"exponent": 1.6}, {}),
    "logarithmic_growth": (-1.0, 10.0, {}, {}),
    "gompertz": (-3.0, 5.0, {}, {}),
    "planck_wavelength": (100.0, 3000.0, {}, {}),
    "planck_wavenumber": (10.0, 8000.0, {}, {}),
    "fermi_dirac_edge": (-0.3, 0.3, {}, {}),
    "breit_wigner_fano": (-8.0, 8.0, {"q": -3.0}, {}),
    "fano": (-8.0, 8.0, {"q": 1.5}, {}),
    "doniach_sunjic": (-6.0, 10.0, {"alpha": 0.2}, {}),
    "pearson_iv": (-6.0, 6.0, {"nu": 2.0}, {}),
    "skew_normal": (-4.0, 4.0, {"alpha": 4.0}, {}),
    "asymmetric_gaussian": (-4.0, 4.0, {"asymmetry": 1.2}, {}),
    "asymmetric_lorentzian": (-4.0, 4.0, {"asymmetry": 1.2}, {}),
    "split_pseudo_voigt": (-4.0, 6.0, {"fwhm_right": 2.5}, {}),
    "split_gaussian": (-4.0, 6.0, {"fwhm_right": 2.5}, {}),
    "split_lorentzian": (-4.0, 6.0, {"fwhm_right": 2.5}, {}),
    "exp_modified_gaussian": (-4.0, 8.0, {}, {}),
    "hypermet": (-8.0, 4.0, {"tail_fraction": 0.3}, {}),
    "lognormal_peak": (-3.0, 5.0, {"rho": 2.0}, {}),
}


def preview_curve(definition: Any, samples: int = 160) -> tuple[np.ndarray, np.ndarray] | None:
    """Evaluate a function with its default parameters over a representative range."""
    lower, upper, overrides, metadata = _PREVIEW_HINTS.get(definition.identifier, (-5.0, 5.0, {}, {}))
    try:
        configured = definition.configuration(metadata)
        values = {spec.name: spec.default for spec in definition.specs(configured)}
        values.update({name: value for name, value in overrides.items() if name in values})
        x = np.linspace(lower, upper, samples)
        with np.errstate(all="ignore"):
            y = np.asarray(definition.evaluate(x, values, configured), dtype=float)
    except Exception:
        return None
    if y.shape != x.shape or not np.any(np.isfinite(y)):
        return None
    return x, y


def function_picker_items(definitions: Iterable[Any]) -> list[PickerItem]:
    """Picker items for fit-function definitions (built-in, custom and plugin)."""
    return [PickerItem(definition.identifier, definition.display_name, function_category(definition),
                       function_keywords(definition), function_doc(definition), function_tooltip(definition),
                       (lambda definition=definition: preview_curve(definition)))
            for definition in definitions
            # Functions created by other commands (the frozen automatic background) are not offered.
            if (getattr(definition, "custom_metadata", None) or {}).get("selectable", True) is not False]


def render_preview(curve: tuple[np.ndarray, np.ndarray] | None, size: QSize, palette: QPalette) -> QPixmap:
    """Draw a small thumbnail of a curve with the widget palette."""
    pixmap = QPixmap(size)
    pixmap.fill(palette.color(QPalette.ColorRole.Base))
    if curve is None:
        return pixmap
    x, y = curve
    finite = np.isfinite(x) & np.isfinite(y)
    if np.count_nonzero(finite) < 2:
        return pixmap
    x, y = x[finite], y[finite]
    low, high = float(np.min(y)), float(np.max(y))
    low, high = min(low, 0.0) if low >= 0 and high > 0 else low, high
    if not high > low:
        low, high = low - 1.0, high + 1.0
    margin = 8
    width, height = size.width() - 2 * margin, size.height() - 2 * margin
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    axis = QColor(palette.color(QPalette.ColorRole.Mid))
    painter.setPen(QPen(axis, 1))
    if low < 0 < high:
        zero = margin + height * (high - 0.0) / (high - low)
        painter.drawLine(QPointF(margin, zero), QPointF(margin + width, zero))
    path = QPainterPath()
    span = float(x[-1] - x[0]) or 1.0
    for index, (xv, yv) in enumerate(zip(x, y, strict=True)):
        point = QPointF(margin + width * (xv - x[0]) / span, margin + height * (high - yv) / (high - low))
        if index:
            path.lineTo(point)
        else:
            path.moveTo(point)
    painter.setPen(QPen(palette.color(QPalette.ColorRole.Highlight), 2))
    painter.drawPath(path)
    painter.end()
    return pixmap


# ---------------------------------------------------------------------------
# Persistent preferences
# ---------------------------------------------------------------------------

class PickerPreferences:
    """Favourites, recents and hidden entries stored in the application settings."""

    def __init__(self, settings: Any, prefix: str = SettingKey.FUNCTION_PICKER) -> None:
        self.settings = settings
        self.prefix = prefix

    def _load(self, name: str) -> list[str]:
        raw = self.settings.value(f"{self.prefix}/{name}", "[]")
        try:
            value = json.loads(raw) if isinstance(raw, str) else list(raw or [])
        except (TypeError, ValueError):
            return []
        return [str(item) for item in value] if isinstance(value, list) else []

    def _save(self, name: str, values: Iterable[str]) -> None:
        self.settings.setValue(f"{self.prefix}/{name}", json.dumps(list(values)))

    @property
    def favourites(self) -> list[str]:
        return self._load("favourites")

    def is_favourite(self, identifier: str) -> bool:
        return identifier in self.favourites

    def toggle_favourite(self, identifier: str) -> bool:
        favourites = self.favourites
        if identifier in favourites:
            favourites.remove(identifier)
        else:
            favourites.append(identifier)
        self._save("favourites", favourites)
        return identifier in favourites

    @property
    def recent(self) -> list[str]:
        return self._load("recent")[:RECENT_LIMIT]

    def record_use(self, identifier: str) -> None:
        recent = [item for item in self._load("recent") if item != identifier]
        self._save("recent", [identifier, *recent][:RECENT_LIMIT])

    @property
    def hidden(self) -> set[str]:
        return set(self._load("hidden"))

    @property
    def hidden_categories(self) -> set[str]:
        return set(self._load("hidden_categories"))

    def set_hidden(self, identifier: str, hidden: bool) -> None:
        values = self.hidden
        (values.add if hidden else values.discard)(identifier)
        self._save("hidden", sorted(values))

    def set_category_hidden(self, category: str, hidden: bool) -> None:
        values = self.hidden_categories
        (values.add if hidden else values.discard)(category)
        self._save("hidden_categories", sorted(values))

    def restore_all(self) -> None:
        self._save("hidden", [])
        self._save("hidden_categories", [])


# ---------------------------------------------------------------------------
# The picker widget
# ---------------------------------------------------------------------------

class FunctionPickerWidget(QWidget):
    """Search field, grouped list and preview pane.

    ``itemChosen(identifier)`` is emitted for a click on an entry,
    ``itemActivated(identifier)`` for Enter or a double click.
    """

    itemChosen = Signal(str)
    itemActivated = Signal(str)

    def __init__(self, items: Sequence[PickerItem] = (), *, settings: Any = None,
                 prefix: str = SettingKey.FUNCTION_PICKER, current: str | None = None,
                 parent: QWidget | None = None, category_order: Sequence[str] | None = None,
                 search_placeholder: str | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("function_picker")
        #: Category display order; ``None`` uses the fit-function categories.
        self.category_order = tuple(category_order) if category_order is not None else None
        self.preferences = PickerPreferences(settings if settings is not None else settings_for(parent), prefix)
        self._items: dict[str, PickerItem] = {}
        self._collapsed: set[str] = set()
        self._current = current
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        header = QHBoxLayout()
        self.search = QLineEdit(self)
        self.search.setObjectName("function_picker_search")
        self.search.setPlaceholderText(search_placeholder or self.tr(
            "Search functions (name, keyword, technique, e.g. xps, decay)…"))
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName(self.tr("Search functions"))
        self.search.textChanged.connect(self._rebuild)
        self.search.installEventFilter(self)
        header.addWidget(self.search, 1)
        self.menu_button = QToolButton(self)
        self.menu_button.setObjectName("function_picker_menu")
        self.menu_button.setText("⋯")
        self.menu_button.setToolTip(self.tr("Favourites and hidden functions"))
        self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu_button.setMenu(QMenu(self.menu_button))
        self.menu_button.menu().aboutToShow.connect(self._populate_menu)
        header.addWidget(self.menu_button)
        layout.addLayout(header)
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.tree = QTreeWidget(splitter)
        self.tree.setObjectName("function_picker_tree")
        self.tree.setColumnCount(2)
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setMouseTracking(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.currentItemChanged.connect(lambda item, _: self._show_preview(item))
        self.tree.itemEntered.connect(lambda item, _: self._show_preview(item))
        self.tree.itemClicked.connect(self._clicked)
        self.tree.itemDoubleClicked.connect(self._double_clicked)
        self.tree.itemCollapsed.connect(lambda item: self._collapsed.add(item.text(0)))
        self.tree.itemExpanded.connect(lambda item: self._collapsed.discard(item.text(0)))
        self.tree.installEventFilter(self)
        side = QWidget(splitter)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(4, 0, 0, 0)
        self.preview = QLabel(side)
        self.preview.setObjectName("function_picker_preview")
        self.preview.setFixedSize(220, 110)
        self.preview.setFrameShape(QFrame.Shape.StyledPanel)
        self.preview.setAccessibleName(self.tr("Function shape preview"))
        side_layout.addWidget(self.preview)
        self.help = MethodHelpPane(side)
        self.help.setObjectName("function_picker_help")
        side_layout.addWidget(self.help, 1)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, 1)
        self.set_items(items)

    # -- content ---------------------------------------------------------

    def set_items(self, items: Sequence[PickerItem]) -> None:
        self._items = {item.identifier: item for item in items}
        self._rebuild()

    def items(self) -> list[PickerItem]:
        return list(self._items.values())

    def _category_order(self) -> list[str]:
        base = CATEGORIES if self.category_order is None else self.category_order
        extra = sorted({item.category for item in self._items.values()} - set(base))
        return [*base, *extra]

    def _leaf(self, parent: QTreeWidgetItem, item: PickerItem, *, hidden: bool = False) -> QTreeWidgetItem:
        label = item.display_label
        if hidden:
            label = self.tr("{name} (hidden)").format(name=item.display_label)
        leaf = QTreeWidgetItem(parent, [label, "" if item.is_action else
                                        (_STAR_ON if self.preferences.is_favourite(item.identifier) else _STAR_OFF)])
        leaf.setData(0, ITEM_ROLE, item.identifier)
        leaf.setData(0, KIND_ROLE, "item")
        leaf.setToolTip(0, item.display_tooltip)
        if not item.is_action:
            leaf.setToolTip(1, self.tr("Add to or remove from favourites"))
        if item.is_action:
            font = leaf.font(0)
            font.setItalic(True)
            leaf.setFont(0, font)
        return leaf

    def category_label(self, category: str) -> str:
        """A category name in the interface language.

        Fit-function categories come from the core (gettext); other pickers and
        the Favourites/Recently used sections mark theirs with QT_TR_NOOP.
        """
        translated = _(category)
        return translated if translated != category else self.tr(category)

    def _group(self, title: str, display: str | None = None) -> QTreeWidgetItem:
        group = QTreeWidgetItem(self.tree, [display or self.category_label(title), ""])
        group.setData(0, KIND_ROLE, "group")
        group.setData(0, ITEM_ROLE, title)
        group.setFlags(Qt.ItemFlag.ItemIsEnabled)
        font = QFont(group.font(0))
        font.setBold(True)
        group.setFont(0, font)
        group.setFirstColumnSpanned(True)
        return group

    def _rebuild(self, *_args: Any) -> None:
        query = self.search.text().strip()
        previous = self.current_identifier() or self._current
        self.tree.clear()
        hidden, hidden_categories = self.preferences.hidden, self.preferences.hidden_categories
        if not query:
            for title, identifiers in ((FAVOURITES_SECTION, self.preferences.favourites),
                                       (RECENT_SECTION, self.preferences.recent)):
                present = [identifier for identifier in identifiers if identifier in self._items]
                if present:
                    group = self._group(title)
                    for identifier in present:
                        self._leaf(group, self._items[identifier])
        for category in self._category_order():
            members = [item for item in self._items.values() if item.category == category]
            if query:
                members = [item for item in members if matches(query, item.search_fields())]
            elif category in hidden_categories:
                continue
            else:
                members = [item for item in members if item.identifier not in hidden]
            if not members:
                continue
            group = self._group(category)
            for item in members:
                self._leaf(group, item, hidden=bool(query) and (
                    item.identifier in hidden or category in hidden_categories))
        with QSignalBlocker(self.tree):  # a search opens every group: not the user's choice
            for index in range(self.tree.topLevelItemCount()):
                group = self.tree.topLevelItem(index)
                group.setExpanded(bool(query) or group.text(0) not in self._collapsed)
        target = self._find_leaf(previous) if not query else None
        self.tree.setCurrentItem(target or self._first_leaf())
        self._show_preview(self.tree.currentItem())

    def _leaves(self) -> list[QTreeWidgetItem]:
        result = []
        for index in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(index)
            if group.isExpanded() or self.search.text().strip():
                result.extend(group.child(row) for row in range(group.childCount()))
        return result

    def _first_leaf(self) -> QTreeWidgetItem | None:
        leaves = self._leaves()
        return leaves[0] if leaves else None

    def _find_leaf(self, identifier: str | None) -> QTreeWidgetItem | None:
        if not identifier:
            return None
        # Prefer the entry in its category over the Favourites/Recent copies.
        matches_found = [leaf for leaf in self._leaves() if leaf.data(0, ITEM_ROLE) == identifier]
        return matches_found[-1] if matches_found else None

    def visible_identifiers(self) -> list[str]:
        """Identifiers currently listed (each once, in display order)."""
        return list(dict.fromkeys(leaf.data(0, ITEM_ROLE) for leaf in self._leaves()))

    def current_identifier(self) -> str | None:
        item = self.tree.currentItem() if hasattr(self, "tree") else None
        if item is None or item.data(0, KIND_ROLE) != "item":
            return None
        return str(item.data(0, ITEM_ROLE))

    def set_current(self, identifier: str | None) -> None:
        self._current = identifier
        leaf = self._find_leaf(identifier)
        if leaf is not None:
            self.tree.setCurrentItem(leaf)

    # -- preview ---------------------------------------------------------

    def _show_preview(self, leaf: QTreeWidgetItem | None) -> None:
        if leaf is None or leaf.data(0, KIND_ROLE) != "item":
            self.help.show_doc(None)
            self.preview.setPixmap(render_preview(None, self.preview.size(), self.palette()))
            return
        item = self._items.get(str(leaf.data(0, ITEM_ROLE)))
        if item is None:
            return
        curve = None
        if item.preview is not None:
            try:
                curve = item.preview()
            except Exception:
                curve = None
        self.preview.setPixmap(render_preview(curve, self.preview.size(), self.palette()))
        self.help.show_doc(item.doc or MethodDoc(item.label, item.tooltip or item.label))

    # -- interaction -----------------------------------------------------

    def _clicked(self, leaf: QTreeWidgetItem, column: int) -> None:
        if leaf.data(0, KIND_ROLE) != "item":
            return
        identifier = str(leaf.data(0, ITEM_ROLE))
        if column == 1 and not self._items[identifier].is_action:
            self.toggle_favourite(identifier)
            return
        self.itemChosen.emit(identifier)

    def _double_clicked(self, leaf: QTreeWidgetItem, column: int) -> None:
        if leaf.data(0, KIND_ROLE) == "item" and column == 0:
            self.itemActivated.emit(str(leaf.data(0, ITEM_ROLE)))

    def activate_current(self) -> None:
        identifier = self.current_identifier()
        if identifier is not None:
            self.itemActivated.emit(identifier)

    def toggle_favourite(self, identifier: str) -> None:
        current = self.current_identifier()
        self.preferences.toggle_favourite(identifier)
        self._rebuild()
        self.set_current(current)

    def record_use(self, identifier: str) -> None:
        if identifier in self._items and not self._items[identifier].is_action:
            self.preferences.record_use(identifier)

    def _move(self, step: int) -> None:
        leaves = self._leaves()
        if not leaves:
            return
        current = self.tree.currentItem()
        index = leaves.index(current) if current in leaves else (-1 if step > 0 else len(leaves))
        self.tree.setCurrentItem(leaves[min(max(index + step, 0), len(leaves) - 1)])

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        if event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.activate_current()
                return True
            if watched is self.search and key in (Qt.Key.Key_Down, Qt.Key.Key_Up, Qt.Key.Key_PageDown, Qt.Key.Key_PageUp):
                self._move({Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1, Qt.Key.Key_PageDown: 10,
                            Qt.Key.Key_PageUp: -10}[key])
                return True
            if watched is self.tree and event.text() and event.text().isprintable() and key not in (
                    Qt.Key.Key_Space,):
                # Typing while the list has focus filters, like in the search field.
                self.search.setFocus()
                self.search.insert(event.text())
                return True
        return super().eventFilter(watched, event)

    # -- personal function set -------------------------------------------

    def _context_menu(self, position: QPoint) -> None:
        leaf = self.tree.itemAt(position)
        if leaf is None:
            return
        menu = QMenu(self)
        if leaf.data(0, KIND_ROLE) == "item":
            identifier = str(leaf.data(0, ITEM_ROLE))
            item = self._items[identifier]
            if not item.is_action:
                favourite = self.preferences.is_favourite(identifier)
                menu.addAction(self.tr("Remove from favourites") if favourite else self.tr("Add to favourites"),
                               lambda: self.toggle_favourite(identifier))
            hidden = identifier in self.preferences.hidden
            menu.addAction(self.tr("Show this function") if hidden else self.tr("Hide this function"),
                           lambda: self.set_hidden(identifier, not hidden))
            category = item.category
        else:
            category = str(leaf.data(0, ITEM_ROLE))
        if category in self._category_order():
            hidden = category in self.preferences.hidden_categories
            menu.addAction((self.tr("Show the category {name}") if hidden else
                            self.tr("Hide the category {name}")).format(name=self.category_label(category)),
                           lambda: self.set_category_hidden(category, not hidden))
        if not menu.isEmpty():
            menu.exec(self.tree.viewport().mapToGlobal(position))

    def set_hidden(self, identifier: str, hidden: bool) -> None:
        self.preferences.set_hidden(identifier, hidden)
        self._rebuild()

    def set_category_hidden(self, category: str, hidden: bool) -> None:
        self.preferences.set_category_hidden(category, hidden)
        self._rebuild()

    def _populate_menu(self) -> None:
        menu = self.menu_button.menu()
        menu.clear()
        current = self.current_identifier()
        if current is not None and not self._items[current].is_action:
            favourite = self.preferences.is_favourite(current)
            menu.addAction((self.tr("Remove {name} from favourites") if favourite
                            else self.tr("Add {name} to favourites")).format(name=self._items[current].display_label),
                           lambda: self.toggle_favourite(current))
            menu.addAction(self.tr("Hide {name}").format(name=self._items[current].display_label),
                           lambda: self.set_hidden(current, True))
        hidden = sorted(identifier for identifier in self.preferences.hidden if identifier in self._items)
        categories = sorted(self.preferences.hidden_categories)
        shown = menu.addMenu(self.tr("Show hidden"))
        shown.setEnabled(bool(hidden or categories))
        for category in categories:
            shown.addAction(self.tr("Category: {name}").format(name=self.category_label(category)),
                            lambda category=category: self.set_category_hidden(category, False))
        for identifier in hidden:
            shown.addAction(self._items[identifier].display_label,
                            lambda identifier=identifier: self.set_hidden(identifier, False))
        restore = menu.addAction(self.tr("Show all hidden functions and categories"), self._restore_all)
        restore.setEnabled(bool(hidden or categories))
        note = menu.addAction(self.tr("Hidden functions remain available through search."))
        note.setEnabled(False)

    def _restore_all(self) -> None:
        self.preferences.restore_all()
        self._rebuild()


class FunctionPickerPopup(QFrame):
    """The picker as a popup under a combo box or button."""

    chosen = Signal(str, bool)  # identifier, activated (Enter / double click)

    def __init__(self, items: Sequence[PickerItem], *, parent: QWidget, prefix: str = SettingKey.FUNCTION_PICKER,
                 current: str | None = None, settings: Any = None, category_order: Sequence[str] | None = None,
                 search_placeholder: str | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("function_picker_popup")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.picker = FunctionPickerWidget(items, settings=settings if settings is not None else settings_for(parent),
                                           prefix=prefix, current=current, parent=self,
                                           category_order=category_order, search_placeholder=search_placeholder)
        self.picker.set_current(current)
        layout.addWidget(self.picker)
        self.picker.itemChosen.connect(lambda identifier: self._finish(identifier, False))
        self.picker.itemActivated.connect(lambda identifier: self._finish(identifier, True))
        self.resize(640, 420)

    def _finish(self, identifier: str, activated: bool) -> None:
        self.picker.record_use(identifier)
        self.hide()
        self.chosen.emit(identifier, activated)

    def show_below(self, anchor: QWidget) -> None:
        position = anchor.mapToGlobal(QPoint(0, anchor.height()))
        screen = QApplication.screenAt(position) or QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            position.setX(max(area.left(), min(position.x(), area.right() - self.width())))
            if position.y() + self.height() > area.bottom():
                position.setY(max(area.top(), anchor.mapToGlobal(QPoint(0, 0)).y() - self.height()))
        self.move(position)
        self.show()
        self.picker.search.setFocus()


class FunctionComboBox(QComboBox):
    """A QComboBox whose drop-down is the categorised, searchable picker.

    It keeps the complete QComboBox API (``currentData``, ``findData``,
    ``currentIndexChanged``…), so existing code and tests keep working.
    ``set_definitions_provider`` supplies the function definitions shown in the
    picker; otherwise the combo's own entries are used. ``pickerActivated`` is
    emitted after Enter (the host may then add the function); a click only
    chooses, and closes the drop-down.
    """

    pickerChosen = Signal(str)
    pickerActivated = Signal(str)

    def __init__(self, parent: QWidget | None = None, *, prefix: str = SettingKey.FUNCTION_PICKER,
                 scope: str = "functions", action_context: Any = None) -> None:
        super().__init__(parent)
        self.prefix = prefix
        self.scope = scope
        self.action_context = action_context
        self.category_order: Sequence[str] | None = None
        self.search_placeholder: str | None = None
        self._items_provider: Callable[[], Sequence[PickerItem]] | None = None
        self.popup: FunctionPickerPopup | None = None
        self.setMaxVisibleItems(20)

    def set_definitions_provider(self, provider: Callable[[], Iterable[Any]]) -> None:
        self._items_provider = lambda: function_picker_items(provider())

    def set_items_provider(self, provider: Callable[[], Sequence[PickerItem]]) -> None:
        self._items_provider = provider

    def picker_items(self) -> list[PickerItem]:
        if self._items_provider is not None:
            items = list(self._items_provider())
        else:
            items = [PickerItem(str(self.itemData(index)), self.itemText(index), "",
                                tooltip=str(self.itemData(index, Qt.ItemDataRole.ToolTipRole) or ""))
                     for index in range(self.count())]
        present = {str(self.itemData(index)) for index in range(self.count())}
        items = [item for item in items if item.identifier in present]
        return items + picker_actions(self.scope)

    def showPopup(self) -> None:  # noqa: N802 - Qt API
        if self.popup is not None:
            self.popup.close()
            self.popup.deleteLater()
        current = self.currentData()
        self.popup = FunctionPickerPopup(self.picker_items(), parent=self, prefix=self.prefix,
                                         current=str(current) if current else None,
                                         category_order=self.category_order,
                                         search_placeholder=self.search_placeholder)
        self.popup.chosen.connect(self._picker_chosen)
        self.popup.show_below(self)

    def hidePopup(self) -> None:  # noqa: N802 - Qt API
        if self.popup is not None:
            self.popup.hide()
        super().hidePopup()

    def _picker_chosen(self, identifier: str, activated: bool) -> None:
        action = next((item for item in picker_actions(self.scope) if item.identifier == identifier), None)
        if action is not None:
            action.action(self.action_context if self.action_context is not None else self.window())
            return
        index = self.findData(identifier)
        if index < 0:
            return
        if index != self.currentIndex():
            self.setCurrentIndex(index)
        self.pickerChosen.emit(identifier)
        if activated:
            self.pickerActivated.emit(identifier)


__all__ = [
    "FunctionComboBox",
    "FunctionPickerPopup",
    "FunctionPickerWidget",
    "PickerItem",
    "PickerPreferences",
    "function_picker_items",
    "picker_actions",
    "preview_curve",
    "register_picker_action",
    "render_preview",
    "unregister_picker_action",
]
