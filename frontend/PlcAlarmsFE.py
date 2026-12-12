# Copyright (c) 2025 Uddipan Bagchi. All rights reserved.
# See LICENSE in the project root for license information.

"""
PLC alarms in the frontend (CHANGES 475, Uddi 2026-12-13): the Alarms menu's two windows.

- Define Tags (AlarmTagsWindow; Administrator / Supervisor, after the machine settings password): the table
  plc_alarm_tags - tag name (unique, case ignored), sensor, description. Add / Update / Delete rows; Upload CSV
  (header tag_name,sensor,description; the whole file is checked first and taken whole or not at all; new tags are
  added, existing ones updated, and the tags not in the file are removed only if that box is ticked); Download CSV
  (the tags defined now, the upload's format - with no tags, the empty template).
- View Alarms (AlarmsViewWindow; every role): plc_alarms newest first, filtered by tags (none ticked = all) and dates
  (between two dates, or the last 30 / 60 / 90 days, 6 months, 1 year); at most persistence's ALARMS_LIST_LIMIT rows
  listed (the count of all is shown); Export CSV of what is listed. Frequency tab: alarms per tag for the same filter
  as bars and a table, most or fewest first, tags with no alarms optional. "Delete alarms older than 1 year"
  (Administrator / Supervisor, the machine settings password again).

Both are ordinary (non-modal) windows: the main screen, its timers and the cycle go on while they are open. English
only, like the vision test window (the alarm texts are English; the main screen and its dialogs are the translated
part, CHANGES 156). Database calls go through persistence.Persistence on the database of the frontend's mode.
"""

import csv
import datetime as dt
from typing import Callable, List, Optional

from PySide6.QtCore import Qt, QDate, Signal, QMargins
from PySide6.QtGui import QPainter, QFont
from PySide6.QtWidgets import (QWidget, QLabel, QPushButton, QLineEdit, QTableWidget, QTableWidgetItem, QHBoxLayout,
                               QVBoxLayout, QGridLayout, QHeaderView, QAbstractItemView, QMessageBox, QCheckBox,
                               QFileDialog, QComboBox, QDateEdit, QListWidget, QListWidgetItem, QTabWidget,
                               QInputDialog, QScrollArea, QSizePolicy)
from PySide6.QtCharts import QChart, QChartView, QHorizontalBarSeries, QBarSet, QBarCategoryAxis, QValueAxis

from Configuration import CosThetaConfigurator
from persistence import Persistence as P

DELETE_ROLES = ("administrator", "supervisor")         # the roles that may delete alarms older than a year
TIME_FORMAT = "%d-%m-%Y %H:%M:%S"
RANGES = (("Between dates", None), ("Last 30 days", ("days", 30)), ("Last 60 days", ("days", 60)),
          ("Last 90 days", ("days", 90)), ("Last 6 months", ("months", 6)), ("Last year", ("years", 1)))
BAR_HEIGHT_PX = 26                                     # chart height per tag (the chart scrolls when there are many)


# ---------------------------------------------------------------------------------------------- small helpers
# (module functions so that the dry run can answer them without a person)

def ask(parent, title: str, text: str, checkbox: Optional[str] = None) -> tuple:
    """Yes / No question, with an optional box to tick. Returns (yes, ticked)."""
    box = QMessageBox(QMessageBox.Question, title, text, QMessageBox.Yes | QMessageBox.No, parent)
    box.setDefaultButton(QMessageBox.No)
    tick = None
    if checkbox:
        tick = QCheckBox(checkbox)
        box.setCheckBox(tick)
    yes = box.exec() == QMessageBox.Yes
    return yes, bool(tick and tick.isChecked())


def inform(parent, title: str, text: str, error: bool = False) -> None:
    (QMessageBox.warning if error else QMessageBox.information)(parent, title, text)


def openFileName(parent) -> str:
    return QFileDialog.getOpenFileName(parent, "Upload alarm tags", "", "CSV files (*.csv);;All files (*)")[0]


def saveFileName(parent, suggested: str) -> str:
    return QFileDialog.getSaveFileName(parent, "Save as CSV", suggested, "CSV files (*.csv)")[0]


def askPassword(parent, text: str) -> Optional[str]:
    value, ok = QInputDialog.getText(parent, "Password", text, QLineEdit.Password)
    return value if ok else None


def _fmt(t) -> str:
    return t.strftime(TIME_FORMAT) if isinstance(t, dt.datetime) else ""


def _readOnlyTable(headers: List[str]) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.verticalHeader().setVisible(False)
    table.setAlternatingRowColors(True)
    return table


def _fill(table: QTableWidget, rows: List[list]) -> None:
    table.setRowCount(len(rows))
    for r, values in enumerate(rows):
        for c, v in enumerate(values):
            item = QTableWidgetItem("" if v is None else str(v))
            if isinstance(v, int):
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            table.setItem(r, c, item)


# ---------------------------------------------------------------------------------------------- Define Tags

class AlarmTagsWindow(QWidget):
    """Alarms -> Define Tags. user: written as updated_by; dbName: a callable giving the database of the mode."""
    closed = Signal()

    def __init__(self, user: str, dbName: Callable[[], str] = P.getDatabaseName, parent=None):
        super().__init__(parent)
        self.user, self.dbName = user, dbName
        self.setWindowTitle("Alarms - Define Tags")
        self.resize(1100, 650)
        self.table = _readOnlyTable(["Tag", "Sensor", "Description", "Updated by", "Updated on"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._selected)
        self.tagEdit, self.sensorEdit, self.descEdit = QLineEdit(), QLineEdit(), QLineEdit()
        for edit, key in ((self.tagEdit, "tag_name"), (self.sensorEdit, "sensor"), (self.descEdit, "description")):
            edit.setMaxLength(P.ALARM_TAG_LENGTHS[key])
        form = QGridLayout()
        for i, (label, edit) in enumerate((("Tag", self.tagEdit), ("Sensor", self.sensorEdit),
                                           ("Description", self.descEdit))):
            form.addWidget(QLabel(label), i, 0)
            form.addWidget(edit, i, 1)
        self.addButton, self.updateButton = QPushButton("Add"), QPushButton("Update selected")
        self.deleteButton, self.clearButton = QPushButton("Delete selected"), QPushButton("Clear")
        self.uploadButton, self.downloadButton = QPushButton("Upload CSV..."), QPushButton("Download CSV...")
        self.closeButton = QPushButton("Close")
        for b, f in ((self.addButton, self.add), (self.updateButton, self.update_), (self.deleteButton, self.delete),
                     (self.clearButton, self._clear), (self.uploadButton, self.upload),
                     (self.downloadButton, self.download), (self.closeButton, self.close)):
            b.clicked.connect(f)
        row1, row2 = QHBoxLayout(), QHBoxLayout()
        for b in (self.addButton, self.updateButton, self.deleteButton, self.clearButton):
            row1.addWidget(b)
        row1.addStretch()
        for b in (self.uploadButton, self.downloadButton):
            row2.addWidget(b)
        row2.addStretch(); row2.addWidget(self.closeButton)
        self.status = QLabel("")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("PLC alarm tags: the tag, its sensor, what the alarm means. CSV header: "
                                + ",".join(P.ALARM_TAGS_CSV_HEADER)))
        layout.addWidget(self.table)
        layout.addLayout(form); layout.addLayout(row1); layout.addLayout(row2); layout.addWidget(self.status)
        self.reload()

    # -- table
    def reload(self, select: Optional[str] = None) -> None:
        self.tags = P.getAlarmTags(self.dbName())
        _fill(self.table, [[t["tag_name"], t["sensor"], t["description"], t["updated_by"], _fmt(t["updated_on"])]
                           for t in self.tags])
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.status.setText(f"{len(self.tags)} tag(s) defined")
        if select:
            for r, t in enumerate(self.tags):
                if t["tag_name"].lower() == select.lower():
                    self.table.selectRow(r)
        self._enable()

    def _selectedTag(self) -> Optional[dict]:
        rows = self.table.selectionModel().selectedRows()
        return self.tags[rows[0].row()] if rows else None

    def _selected(self) -> None:
        t = self._selectedTag()
        if t:
            self.tagEdit.setText(t["tag_name"]); self.sensorEdit.setText(t["sensor"]); self.descEdit.setText(t["description"])
        self._enable()

    def _enable(self) -> None:
        chosen = self._selectedTag() is not None
        self.updateButton.setEnabled(chosen); self.deleteButton.setEnabled(chosen)

    def _clear(self) -> None:
        self.table.clearSelection()
        for e in (self.tagEdit, self.sensorEdit, self.descEdit):
            e.clear()

    def _fields(self) -> tuple:
        return self.tagEdit.text().strip(), self.sensorEdit.text().strip(), self.descEdit.text().strip()

    # -- add / update / delete
    def add(self) -> bool:
        tag, sensor, desc = self._fields()
        if not tag:
            inform(self, "Add", "Enter a tag name.", error=True); return False
        if P.getAlarmTag(self.dbName(), tag):
            inform(self, "Add", f"Tag {tag} is already defined (tag names are unique, case ignored).", error=True)
            return False
        if not P.insertAlarmTag(self.dbName(), tag, sensor, desc, self.user):
            inform(self, "Add", f"Tag {tag} could not be added (see the log).", error=True); return False
        self.reload(select=tag)
        return True

    def update_(self) -> bool:
        t = self._selectedTag()
        if t is None:
            return False
        tag, sensor, desc = self._fields()
        if not tag:
            inform(self, "Update", "Enter a tag name.", error=True); return False
        if tag.lower() != t["tag_name"].lower() and P.getAlarmTag(self.dbName(), tag):
            inform(self, "Update", f"Tag {tag} is already defined: {t['tag_name']} cannot be renamed to it.", error=True)
            return False
        if not P.updateAlarmTag(self.dbName(), t["tag_name"], sensor=sensor, description=desc, new_tag_name=tag,
                                updated_by=self.user):
            inform(self, "Update", f"Tag {t['tag_name']} could not be updated (see the log).", error=True); return False
        self.reload(select=tag)
        return True

    def delete(self) -> bool:
        t = self._selectedTag()
        if t is None:
            return False
        yes, _ = ask(self, "Delete", f"Delete the definition of tag {t['tag_name']}?\n(Its alarms already recorded are kept.)")
        if not yes:
            return False
        ok = P.deleteAlarmTag(self.dbName(), t["tag_name"])
        if not ok:
            inform(self, "Delete", f"Tag {t['tag_name']} could not be deleted (see the log).", error=True)
        self._clear(); self.reload()
        return ok

    # -- CSV
    def upload(self, path: Optional[str] = None) -> Optional[tuple]:
        path = path or openFileName(self)
        if not path:
            return None
        rows, errors = P.readAlarmTagsCsv(path)
        if errors:
            shown = errors[:20] + ([f"... and {len(errors) - 20} more"] if len(errors) > 20 else [])
            inform(self, "Upload CSV", "The file was not loaded (nothing changed):\n\n" + "\n".join(shown), error=True)
            return None
        plan = P.compareAlarmTags(self.dbName(), rows)
        text = (f"{len(rows)} tag(s) in the file:\n"
                f"  {len(plan['new'])} new, {len(plan['changed'])} changed, {len(plan['unchanged'])} unchanged.\n"
                f"{len(plan['missing'])} tag(s) defined now are not in the file"
                + (": " + ", ".join(plan["missing"][:10]) + (" ..." if len(plan["missing"]) > 10 else "") if plan["missing"] else "")
                + ".\n\nLoad the file?")
        yes, remove = ask(self, "Upload CSV", text,
                          checkbox=f"Also remove the {len(plan['missing'])} tag(s) not in the file" if plan["missing"] else None)
        if not yes:
            return None
        try:
            result = P.loadAlarmTags(self.dbName(), rows, self.user, remove_missing=remove)
        except ValueError as e:
            inform(self, "Upload CSV", str(e), error=True)
            return None
        self.reload()
        self.status.setText(f"Loaded: {result[0]} added, {result[1]} updated, {result[2]} removed; "
                            f"{len(self.tags)} tag(s) defined")
        return result

    def download(self, path: Optional[str] = None) -> bool:
        path = path or saveFileName(self, "alarm_tags.csv")
        if not path:
            return False
        with open(path, "w", encoding="utf-8-sig", newline="") as fh:
            fh.write(P.alarmTagsCsvText(self.dbName()))
        self.status.setText(f"Saved {path}")
        return True

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)


# ---------------------------------------------------------------------------------------------- View Alarms

def rangeDates(kind, today: Optional[QDate] = None) -> tuple:
    """(from, to) QDates of a quick range: ("days", n) -> the n days before today and today; ("months", 6) / ("years",
    1) -> the same day 6 months / 1 year ago, to today."""
    today = today or QDate.currentDate()
    unit, n = kind
    start = today.addDays(-n) if unit == "days" else today.addMonths(-n) if unit == "months" else today.addYears(-n)
    return start, today


def countAxis(highest: int, ticks: int = 10) -> tuple:
    """(step, top) for a count axis: whole-number steps of 1, 2 or 5 x 10^k, at most `ticks` of them, top = the first
    multiple of the step at or above the highest count (at least 1)."""
    highest = max(1, int(highest))
    step, k = 1, 1
    while True:
        for m in (1, 2, 5):
            step = m * k
            if highest / step <= ticks:
                return step, -(-highest // step) * step
        k *= 10


class AlarmsViewWindow(QWidget):
    """Alarms -> View Alarms. role: the logged-in role (Administrator / Supervisor may delete alarms older than a year,
    after the machine settings password)."""
    closed = Signal()

    def __init__(self, user: str, role: str, dbName: Callable[[], str] = P.getDatabaseName, parent=None):
        super().__init__(parent)
        self.user, self.role, self.dbName = user, role, dbName
        self.setWindowTitle("Alarms - View Alarms")
        self.resize(1250, 780)
        # filters
        self.tagList = QListWidget()
        self.tagList.setMaximumHeight(120)
        self.rangeCombo = QComboBox()
        self.rangeCombo.addItems([name for name, _ in RANGES])
        self.fromDate, self.toDate = QDateEdit(), QDateEdit()
        for d in (self.fromDate, self.toDate):
            d.setCalendarPopup(True); d.setDisplayFormat("dd-MM-yyyy")
        self.applyButton, self.allTagsButton = QPushButton("Show"), QPushButton("All tags")
        self.applyButton.clicked.connect(self.refresh)
        self.allTagsButton.clicked.connect(self._untickAll)
        self.rangeCombo.currentIndexChanged.connect(self._rangeChosen)
        self.fromDate.dateChanged.connect(self._dateEdited); self.toDate.dateChanged.connect(self._dateEdited)
        self._settingRange = False
        self.rangeCombo.setCurrentIndex(1)                  # last 30 days at first
        self._rangeChosen(1)
        filters = QGridLayout()
        filters.addWidget(QLabel("Tags (none ticked = all)"), 0, 0); filters.addWidget(self.tagList, 1, 0, 3, 1)
        filters.addWidget(self.allTagsButton, 4, 0)
        filters.addWidget(QLabel("Period"), 0, 1); filters.addWidget(self.rangeCombo, 0, 2)
        filters.addWidget(QLabel("From"), 1, 1); filters.addWidget(self.fromDate, 1, 2)
        filters.addWidget(QLabel("To"), 2, 1); filters.addWidget(self.toDate, 2, 2)
        filters.addWidget(self.applyButton, 3, 2)
        filters.setColumnStretch(0, 3); filters.setColumnStretch(3, 2)
        # alarms tab
        self.table = _readOnlyTable(["Raised at", "Cleared at", "Tag", "Sensor", "Alarm"])
        self.countLabel = QLabel("")
        self.exportButton = QPushButton("Export CSV...")
        self.exportButton.clicked.connect(lambda: self.export())
        alarmsTab = QWidget(); al = QVBoxLayout(alarmsTab)
        al.addWidget(self.table)
        bottom = QHBoxLayout(); bottom.addWidget(self.countLabel); bottom.addStretch(); bottom.addWidget(self.exportButton)
        al.addLayout(bottom)
        # frequency tab
        self.orderCombo = QComboBox(); self.orderCombo.addItems(["Most alarms first", "Fewest alarms first"])
        self.zeroBox = QCheckBox("Show tags with no alarms")
        self.orderCombo.currentIndexChanged.connect(lambda _: self.refreshFrequency())
        self.zeroBox.toggled.connect(lambda _: self.refreshFrequency())
        self.chartView = QChartView(); self.chartView.setRenderHint(QPainter.Antialiasing)
        self.chartScroll = QScrollArea(); self.chartScroll.setWidgetResizable(True); self.chartScroll.setWidget(self.chartView)
        self.freqTable = _readOnlyTable(["Tag", "Sensor", "Alarms"])
        self.freqTable.setMaximumWidth(420)
        freqTab = QWidget(); fl = QVBoxLayout(freqTab)
        opts = QHBoxLayout(); opts.addWidget(self.orderCombo); opts.addWidget(self.zeroBox); opts.addStretch()
        fl.addLayout(opts)
        body = QHBoxLayout(); body.addWidget(self.chartScroll, 3); body.addWidget(self.freqTable, 1)
        fl.addLayout(body)
        self.tabs = QTabWidget(); self.tabs.addTab(alarmsTab, "Alarms"); self.tabs.addTab(freqTab, "Frequency")
        # bottom row
        self.deleteOldButton = QPushButton("Delete alarms older than 1 year...")
        self.deleteOldButton.setEnabled(str(role or "").strip().lower() in DELETE_ROLES)
        self.deleteOldButton.clicked.connect(self.deleteOld)
        self.closeButton = QPushButton("Close"); self.closeButton.clicked.connect(self.close)
        last = QHBoxLayout(); last.addWidget(self.deleteOldButton); last.addStretch(); last.addWidget(self.closeButton)
        layout = QVBoxLayout(self)
        layout.addLayout(filters); layout.addWidget(self.tabs); layout.addLayout(last)
        self.loadTags()
        self.refresh()

    # -- filters
    def loadTags(self) -> None:
        ticked = set(self.selectedTags())
        self.tagList.clear()
        for t in P.getAlarmTags(self.dbName()):
            item = QListWidgetItem(f"{t['tag_name']}  ({t['sensor']})" if t["sensor"] else t["tag_name"])
            item.setData(Qt.UserRole, t["tag_name"])
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if t["tag_name"] in ticked else Qt.Unchecked)
            self.tagList.addItem(item)

    def selectedTags(self) -> List[str]:
        return [self.tagList.item(i).data(Qt.UserRole) for i in range(self.tagList.count())
                if self.tagList.item(i).checkState() == Qt.Checked]

    def setSelectedTags(self, tags: List[str]) -> None:
        wanted = {t.lower() for t in tags}
        for i in range(self.tagList.count()):
            item = self.tagList.item(i)
            item.setCheckState(Qt.Checked if item.data(Qt.UserRole).lower() in wanted else Qt.Unchecked)

    def _untickAll(self) -> None:
        self.setSelectedTags([])
        self.refresh()

    def _rangeChosen(self, index: int) -> None:
        kind = RANGES[index][1]
        if kind is None:
            return
        start, end = rangeDates(kind)
        self._settingRange = True
        self.fromDate.setDate(start); self.toDate.setDate(end)
        self._settingRange = False

    def _dateEdited(self, _=None) -> None:
        if not self._settingRange:
            self.rangeCombo.blockSignals(True); self.rangeCombo.setCurrentIndex(0); self.rangeCombo.blockSignals(False)

    def period(self) -> tuple:
        """(from, to) as dates, swapped if given the wrong way round."""
        a, b = self.fromDate.date().toPython(), self.toDate.date().toPython()
        return (a, b) if a <= b else (b, a)

    # -- the two views
    def refresh(self) -> None:
        self.refreshAlarms()
        self.refreshFrequency()

    def refreshAlarms(self) -> None:
        start, end = self.period()
        tags = self.selectedTags() or None
        self.alarms = P.getAlarms(self.dbName(), tags=tags, start=start, end=end, limit=P.ALARMS_LIST_LIMIT)
        total = P.countAlarms(self.dbName(), tags=tags, start=start, end=end)
        _fill(self.table, [[_fmt(a["raised_at"]), _fmt(a["cleared_at"]), a["tag_name"], a["sensor"], a["alarm_text"]]
                           for a in self.alarms])
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        span = f"{start:%d-%m-%Y} to {end:%d-%m-%Y}"
        self.countLabel.setText(f"{total} alarm(s) {span}" + (f" - the latest {len(self.alarms)} shown; narrow the "
                                f"tags or dates to see the rest" if total > len(self.alarms) else ""))

    def refreshFrequency(self) -> None:
        start, end = self.period()
        self.frequency = P.getAlarmFrequency(self.dbName(), start, end, tags=self.selectedTags() or None,
                                             descending=self.orderCombo.currentIndex() == 0,
                                             include_zero=self.zeroBox.isChecked())
        _fill(self.freqTable, [[t, s, n] for t, s, n in self.frequency])
        self.freqTable.resizeColumnsToContents()
        chart = QChart()
        chart.setTitle(f"Alarms per tag, {start:%d-%m-%Y} to {end:%d-%m-%Y}")
        chart.legend().setVisible(False)
        chart.setMargins(QMargins(4, 4, 4, 4))
        if self.frequency:
            series = QHorizontalBarSeries()
            bars = QBarSet("Alarms")
            # a horizontal bar chart draws its first category at the bottom: reversed, the list's first is on top
            rows = list(reversed(self.frequency))
            bars.append([float(n) for _, _, n in rows])
            series.append(bars)
            series.setLabelsVisible(True)
            chart.addSeries(series)
            axisY = QBarCategoryAxis(); axisY.append([f"{t} ({s})" if s else t for t, s, _ in rows])
            axisX = QValueAxis()
            step, top = countAxis(max(n for _, _, n in rows))
            axisX.setRange(0, top); axisX.setLabelFormat("%d")
            axisX.setTickType(QValueAxis.TicksDynamic); axisX.setTickAnchor(0); axisX.setTickInterval(step)
            chart.addAxis(axisY, Qt.AlignLeft); chart.addAxis(axisX, Qt.AlignBottom)
            series.attachAxis(axisY); series.attachAxis(axisX)
        self.chartView.setChart(chart)
        self.chartView.setMinimumHeight(max(320, 90 + BAR_HEIGHT_PX * len(self.frequency)))

    # -- export, delete
    def export(self, path: Optional[str] = None) -> bool:
        path = path or saveFileName(self, f"alarms_{dt.date.today():%Y%m%d}.csv")
        if not path:
            return False
        with open(path, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["raised_at", "cleared_at", "tag_name", "sensor", "alarm_text"])
            for a in self.alarms:
                w.writerow([_fmt(a["raised_at"]), _fmt(a["cleared_at"]), a["tag_name"], a["sensor"], a["alarm_text"]])
        return True

    def deleteOld(self) -> int:
        """Administrator / Supervisor: the alarms raised more than a year ago, after the machine settings password and
        a confirmation with their number. Returns the rows deleted (0 if nothing / refused / cancelled)."""
        if str(self.role or "").strip().lower() not in DELETE_ROLES:
            inform(self, "Delete old alarms", "Only an Administrator or a Supervisor can delete alarms.", error=True)
            return 0
        n = P.countAlarmsOlderThanOneYear(self.dbName())
        if n <= 0:
            inform(self, "Delete old alarms", "No alarm is more than 1 year old." if n == 0 else
                   "The old alarms could not be counted (see the log).", error=n < 0)
            return 0
        entered = askPassword(self, "Enter the machine settings password to delete the alarms older than 1 year:")
        if entered is None:
            return 0
        if entered != CosThetaConfigurator.getInstance().getMachineSettingsPassword():
            inform(self, "Delete old alarms", "Wrong password: nothing deleted.", error=True)
            return 0
        yes, _ = ask(self, "Delete old alarms", f"Delete the {n} alarm(s) raised more than 1 year ago?\nThis cannot be undone.")
        if not yes:
            return 0
        deleted = P.deleteAlarmsOlderThanOneYear(self.dbName())
        if deleted < 0:
            inform(self, "Delete old alarms", "The old alarms could not be deleted (see the log).", error=True)
            return 0
        inform(self, "Delete old alarms", f"{deleted} alarm(s) deleted.")
        self.refresh()
        return deleted

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)
