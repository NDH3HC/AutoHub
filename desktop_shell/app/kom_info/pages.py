"""KoM Info page: open one KoM presentation off the UI thread, then show the Overview and the five section views.

UI only. Parsing lives in app.core.kom.loader; this file never reads a presentation directly.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.core.kom.loader import KoMLoadResult, load_kom
from app.core.kom.models import SectionStatus, SectionType
from app.core.pptx.pptx_errors import PptxHandlerError
from app.jobs.office_job import OfficeJobContext, OfficeJobFailure, OfficeJobRunner

_FILE_FILTER = "KoM presentations (*.pptx *.pptm)"
_UNRESOLVED = "-"
_SECTION_TITLES = (
    (SectionType.SCOPE, "Scope"),
    (SectionType.BASIC_SPECIFICATION, "Basic Specification"),
    (SectionType.REGULATIONS_AND_HARDWARE, "Regulations & Hardware"),
    (SectionType.EMS_COMPONENTS, "EMS Components"),
    (SectionType.FUNCTIONS_AND_VARIANTS, "Functions & ECU Variants"),
)
_STATUS_TEXT = {
    SectionStatus.NOT_FOUND: "Section not found in this KoM layout",
    SectionStatus.ENCRYPTED_UNVERIFIED: "This KoM presentation is encrypted, so this section could not be verified.",
    SectionStatus.FOUND_BUT_UNSUPPORTED: "Section found, but this layout is not fully supported.",
    SectionStatus.ERROR: "This section could not be read.",
}


@dataclass(frozen=True, slots=True)
class _Table:
    caption: str
    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]


def _label(text: str, name: str, parent: QWidget | None = None) -> QLabel:
    label = QLabel(text, parent)
    label.setObjectName(name)
    label.setWordWrap(True)
    return label


def _fact(label: str, value: str, parent: QWidget) -> QFrame:
    """Summary card with the same object names as the HW Info cards."""
    card = QFrame(parent)
    card.setObjectName("infoCard")
    card.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 12, 16, 12)
    layout.setSpacing(4)
    layout.addWidget(_label(label, "cardDescription", card))
    value_label = _label(value, "cardTitle", card)
    value_label.setWordWrap(False)
    layout.addWidget(value_label)
    return card


def _shown(value: object) -> str:
    return _UNRESOLVED if value is None or value == "" else str(value)


def _table(caption: str, headers: tuple[str, ...], rows: list[tuple[object, ...]]) -> _Table:
    width = len(headers)
    padded = tuple(tuple(_shown(v) for v in (r + (None,) * (width - len(r)))[:width]) for r in rows)
    return _Table(caption, headers, padded)


def _overview_values(result: KoMLoadResult) -> dict[str, str]:
    """Unresolved fields show '-'. A conflicted field shows '-' because no canonical value was selected."""
    fields = result.overview

    def value(name: str) -> str:
        field = fields.get(name)
        return _shown(field.canonical_value if field else None)

    variants = len(result.functions[0].variants) if result.functions else None
    return {
        "Project": value("project"),
        "MY": value("model_year"),
        "Market": value("market"),
        "Displacement": value("displacement"),
        "Cylinders": value("cylinders"),
        "Variants": _shown(variants),
    }


def _basic_tables(result: KoMLoadResult) -> list[_Table]:
    """One table per Basic block. Variant matrices, label/value lists, and raw tables are never merged."""
    tables: list[_Table] = []
    if result.basic is None:
        return tables
    for index, block in enumerate(result.basic.blocks, start=1):
        if block.fields:
            headers = ("Specification", *block.variant_keys, "Slide")
            rows = [
                (f.name, *(f.values_by_variant.get(v) for v in block.variant_keys), block.slide_number)
                for f in block.fields
            ]
            tables.append(_table(f"Variant matrix {index} (slide {block.slide_number})", headers, rows))
        elif block.label_values:
            rows = [(p.label, p.value, block.slide_number) for p in block.label_values]
            tables.append(_table(f"Label/value {index} (slide {block.slide_number})", ("Label", "Value", "Slide"), rows))
        else:
            width = max((len(r) for r in block.raw_rows), default=0)
            headers = tuple(f"Column {c + 1}" for c in range(width))
            tables.append(_table(f"Raw table {index} (slide {block.slide_number})", headers, [tuple(r) for r in block.raw_rows]))
    return tables


def _regulation_tables(result: KoMLoadResult) -> list[_Table]:
    """Pivoted entries as variant and country rows; row-oriented entries as one row per regulation."""
    tables: list[_Table] = []
    for table in result.regulations:
        if table.layout == "PIVOTED":
            rows = [
                (entry.variant, entry.country, value.field_group, value.sub_field, value.value)
                for entry in table.entries
                for value in entry.values
            ]
            headers = ("Variant", "Country", "Group", "Item", "Value")
            tables.append(_table(f"Pivoted regulations (slide {table.slide_number})", headers, rows))
        else:
            rows = [(value.field_group, value.value, value.source.row) for entry in table.entries for value in entry.values]
            tables.append(_table(f"Row-oriented regulations (slide {table.slide_number})", ("Regulation", "Value", "Row"), rows))
    return tables


def _ems_table(result: KoMLoadResult) -> _Table | None:
    """Only columns that the source actually carries; no empty S or B columns are ever introduced."""
    present = (
        ("sequence_number", "No."),
        ("component_name", "Component"),
        ("part_name", "Part Name"),
        ("part_number", "Part No."),
        ("part_type", "Type"),
        ("supplier", "Supplier"),
        ("remarks", "Remarks"),
    )
    seen = {name for table in result.ems for name in table.present_fields}
    columns = [(key, label) for key, label in present if key in seen]
    if not columns:
        return None
    rows = [
        tuple(getattr(component, key) for key, _ in columns) + (component.slide_number,)
        for table in result.ems
        for component in table.components
    ]
    return _table("EMS components", tuple(label for _, label in columns) + ("Slide",), rows)


def _functions_table(result: KoMLoadResult) -> _Table | None:
    if not result.functions:
        return None
    matrix = result.functions[0]
    headers = ("Category", "Function", *(v.display_name for v in matrix.variants))
    by_row: dict[tuple[str, str], dict[str, str]] = {}
    for cell in matrix.cells:
        by_row.setdefault((cell.category, cell.function_name), {})[cell.variant_key] = cell.raw_value
    rows = [
        (category, function_name, *(values.get(v.normalized_key) for v in matrix.variants))
        for (category, function_name), values in by_row.items()
    ]
    return _table("Functions and ECU variants", headers, rows)


def _scope_table(result: KoMLoadResult) -> _Table | None:
    if result.scope is None or not result.scope.candidates:
        return None
    rows = [
        (c.field_name, c.display, c.value, c.source.slide_number if c.source else None)
        for c in result.scope.candidates
    ]
    return _table("Scope fields", ("Field", "Source text", "Value", "Slide"), rows)


def _section_tables(section: SectionType, result: KoMLoadResult) -> list[_Table]:
    if section is SectionType.SCOPE:
        table = _scope_table(result)
        return [table] if table else []
    if section is SectionType.BASIC_SPECIFICATION:
        return _basic_tables(result)
    if section is SectionType.REGULATIONS_AND_HARDWARE:
        return _regulation_tables(result)
    if section is SectionType.EMS_COMPONENTS:
        table = _ems_table(result)
        return [table] if table else []
    if section is SectionType.FUNCTIONS_AND_VARIANTS:
        table = _functions_table(result)
        return [table] if table else []
    return []


def _read_operation(path: Path) -> Callable[[OfficeJobContext], KoMLoadResult]:
    """Runs the whole KoM load on a pool thread. Stage text is forwarded to the UI through the runner."""

    def operation(ctx: OfficeJobContext) -> KoMLoadResult:
        ctx.check_cancelled()
        try:
            return load_kom(path, progress=_stage_reporter(ctx))
        except PptxHandlerError as error:
            raise OfficeJobFailure("This KoM presentation could not be opened.") from error

    return operation


def _stage_reporter(ctx: OfficeJobContext) -> Callable[[str], None]:
    def report(stage: str) -> None:
        ctx.check_cancelled()
        ctx.stage(stage)

    return report


class KoMInfoSession(QObject):
    """The loaded KoM result on this page; `loaded` tells the page to refresh."""

    loaded = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.result: KoMLoadResult | None = None

    def apply(self, result: KoMLoadResult) -> None:
        self.result = result
        self.loaded.emit()


class _SectionView(QWidget):
    """One section tab: a status line and one captioned table per block."""

    def __init__(self, section: SectionType, parent: QWidget) -> None:
        super().__init__(parent)
        self._section = section
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 8, 0, 0)
        self._layout.setSpacing(8)
        self._message = _label("", "pageDescription", self)
        self._message.setObjectName(f"sectionMessage_{section.value}")
        self._layout.addWidget(self._message)
        self._tables: list[QTableWidget] = []
        self._query = ""

    @property
    def tables(self) -> list[QTableWidget]:
        return list(self._tables)

    def visible_row_count(self) -> int:
        return sum(
            1 for grid in self._tables for r in range(grid.rowCount()) if not grid.isRowHidden(r)
        )

    def show_message(self, text: str) -> None:
        self._message.setText(text)
        self._clear()

    def show_tables(self, status_text: str, tables: list[_Table]) -> None:
        self._message.setText(status_text)
        self._clear()
        for table in tables:
            caption = _label(table.caption, "cardDescription", self)
            grid = QTableWidget(len(table.rows), len(table.headers), self)
            grid.setObjectName(f"sectionTable_{self._section.value}")
            grid.setHorizontalHeaderLabels(list(table.headers))
            grid.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            grid.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
            grid.verticalHeader().setVisible(False)
            grid.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
            grid.horizontalHeader().setStretchLastSection(True)
            for r, row in enumerate(table.rows):
                for c, text in enumerate(row):
                    item = QTableWidgetItem(text)
                    item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    grid.setItem(r, c, item)
            self._layout.addWidget(caption)
            self._layout.addWidget(grid)
            self._tables.append(grid)
        self._layout.addStretch(1)
        self.apply_filter(self._query)

    def set_query(self, query: str) -> None:
        self._query = query
        self.apply_filter(query)

    def apply_filter(self, query: str) -> None:
        """Hide rows whose cells do not contain the query; an empty query shows every row."""
        needle = query.strip().lower()
        for grid in self._tables:
            for r in range(grid.rowCount()):
                if not needle:
                    grid.setRowHidden(r, False)
                    continue
                texts = [
                    (grid.item(r, c).text().lower() if grid.item(r, c) else "")
                    for c in range(grid.columnCount())
                ]
                grid.setRowHidden(r, not any(needle in t for t in texts))

    def _clear(self) -> None:
        while self._layout.count() > 1:
            item = self._layout.takeAt(1)
            if item.widget():
                item.widget().deleteLater()
        self._tables = []


class KoMInfoPage(QWidget):
    """Open one KoM presentation, show the Overview summary, and switch between the five section views."""

    def __init__(self, session: KoMInfoSession, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("pageCanvas")
        self._session = session
        self._runner = OfficeJobRunner(self)
        self._runner.started.connect(self._on_read_started)
        self._runner.stageChanged.connect(self._on_read_stage)
        self._runner.finished.connect(self._on_read_finished_state)
        self._runner.succeeded.connect(self._on_read_finished)
        self._runner.failed.connect(self._on_read_failed)

        self._status = _label("No KoM presentation loaded. Open a KoM .pptx file.", "pageDescription", self)
        self._source = _label("", "cardDescription", self)
        self._progress = QProgressBar(self)
        self._progress.setObjectName("suiteProgress")
        self._progress.setRange(0, 0)
        self._progress.hide()
        self._open = QPushButton("Open KoM", self)
        self._open.setObjectName("primaryButton")
        self._open.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open.clicked.connect(self._choose_file)

        self._facts = QHBoxLayout()
        self._facts.setSpacing(12)
        self._facts_host = QWidget(self)
        self._facts_host.setLayout(self._facts)
        self._facts_host.hide()

        self._search = QLineEdit(self)
        self._search.setObjectName("settingsSearch")
        self._search.setPlaceholderText("Search project, component, part number, function, variant ...")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._on_search)

        self._tabs = QTabWidget(self)
        self._views: dict[SectionType, _SectionView] = {}
        for section, title in _SECTION_TITLES:
            view = _SectionView(section, self._tabs)
            self._views[section] = view
            self._tabs.addTab(view, title)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 28, 32, 28)
        layout.setSpacing(12)
        layout.addWidget(_label("KOM INFO", "pageEyebrow", self))
        layout.addWidget(_label("Overview", "pageTitle", self))
        layout.addWidget(self._source)
        layout.addWidget(self._status)
        layout.addWidget(self._progress)
        layout.addWidget(self._open, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self._facts_host)
        layout.addWidget(self._search)
        layout.addWidget(self._tabs, 1)

        session.loaded.connect(self._refresh)
        self._refresh()

    def section_view(self, section: SectionType) -> _SectionView:
        return self._views[section]

    def _on_search(self, text: str) -> None:
        for view in self._views.values():
            view.set_query(text)

    # --- loading ----------------------------------------------------------------

    @property
    def is_busy(self) -> bool:
        return self._runner.is_busy

    def _choose_file(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "Select KoM presentation", "", _FILE_FILTER)
        if not filename or self.is_busy:
            return
        self._runner.start(
            _read_operation(Path(filename)),
            stage="Reading KoM presentation...",
            failure_message="This KoM presentation could not be read.",
        )

    def _on_read_stage(self, text: str) -> None:
        self._status.setText(text)

    def _on_read_started(self, stage: str) -> None:
        self._status.setText(stage)
        self._progress.setVisible(True)
        self._open.setEnabled(False)

    def _on_read_finished_state(self) -> None:
        self._progress.setVisible(False)
        self._open.setEnabled(True)

    def _on_read_finished(self, result: KoMLoadResult) -> None:
        self._status.setText(f"Loaded {result.source_name}")
        self._session.apply(result)

    def _on_read_failed(self, message: object) -> None:
        # The previously loaded valid document stays in the session and on screen.
        self._status.setText(str(message))

    # --- refresh ----------------------------------------------------------------

    def _render_summary(self, values: dict[str, str]) -> None:
        while self._facts.count():
            item = self._facts.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for label, value in values.items():
            self._facts.addWidget(_fact(label, value, self._facts_host))
        self._facts.addStretch(1)
        self._facts_host.show()

    def _refresh(self, *_args: object) -> None:
        result = self._session.result
        if result is None:
            self._source.setText("")
            self._facts_host.hide()
            for section, _title in _SECTION_TITLES:
                self._views[section].show_message("Open a KoM presentation to view this section.")
            return
        self._source.setText(f"Source\n{result.source_name}")
        self._render_summary(_overview_values(result))
        for section, _title in _SECTION_TITLES:
            outcome = next(s for s in result.document.sections if s.section_type is section)
            status_text = _STATUS_TEXT.get(outcome.status, "")
            if outcome.warnings:
                status_text = f"{status_text}  {len(outcome.warnings)} warning(s)".strip()
            tables = _section_tables(section, result)
            if tables:
                self._views[section].show_tables(status_text, tables)
            else:
                self._views[section].show_message(status_text or "No data in this section.")
