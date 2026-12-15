# Copyright (c) 2025 Uddipan Bagchi. All rights reserved.
# See LICENSE in the project root for license information.

"""
PLC alarms in the frontend: the Alarms menu's two windows (CHANGES 483, Uddi 2026-12-13; replaces CHANGES 475's
Define Tags / View Alarms).

- Alarm Definitions (AlarmDefinitionsWindow; Administrator / Supervisor, after the machine settings password): this PLC
  vendor's alarm points - Siemens: address (plc_alarm_points_siemens), Allen-Bradley: tag name
  (plc_alarm_points_allenbradley) - with their fault family and description. The points are fixed (seeded at set-up);
  the family and description of the selected point can be changed. Download CSV.
- View Alarms (AlarmsViewWindow; every role): plc_alarms newest first, filtered by fault families (none ticked = all)
  and dates (between two dates, or the last 30 / 60 / 90 days, 6 months, 1 year); at most persistence's
  ALARMS_LIST_LIMIT rows listed; Export CSV. Statistics tab: per alarm or per fault family, the number of alarms (bars,
  left axis) beside the mean and median minutes to dismiss them (bars, right axis; dismissed alarms only), most or
  fewest first, and the same as a table. "Delete alarms older than 1 year" (Administrator / Supervisor, the machine
  settings password again).

Both are ordinary (non-modal) windows: the main screen, its timers and the cycle go on while they are open. English
only, like the vision test window (the alarm texts are English; the main screen and its dialogs are the translated
part, CHANGES 156). Database calls go through persistence.Persistence on the database of the frontend's mode.
"""

import csv
import datetime as dt
from typing import Callable, List, Optional

from PySide6.QtCore import Qt, QDate, Signal, QMargins
from PySide6.QtGui import QPainter, QFont, QBrush, QColor
from PySide6.QtWidgets import (QWidget, QLabel, QPushButton, QLineEdit, QTableWidget, QTableWidgetItem, QHBoxLayout,
                               QVBoxLayout, QGridLayout, QHeaderView, QAbstractItemView, QMessageBox, QCheckBox,
                               QFileDialog, QComboBox, QDateEdit, QListWidget, QListWidgetItem, QTabWidget,
                               QInputDialog, QScrollArea, QSizePolicy)
from PySide6.QtCharts import QChart, QChartView, QBarSeries, QBarSet, QBarCategoryAxis, QValueAxis, QAbstractBarSeries

from Configuration import CosThetaConfigurator
from persistence import Persistence as P

DELETE_ROLES = ("administrator", "supervisor")         # the roles that may delete alarms older than a year
TIME_FORMAT = "%d-%m-%Y %H:%M:%S"
RANGES = (("Between dates", None), ("Last 30 days", ("days", 30)), ("Last 60 days", ("days", 60)),
          ("Last 90 days", ("days", 90)), ("Last 6 months", ("months", 6)), ("Last year", ("years", 1)))
BAR_WIDTH_PX = 70                                      # chart width per group (the chart scrolls when there are many)
GROUPS = (("Alarm", "description"), ("Fault family", "family"))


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


OPEN_ALARM_COLOUR = "#d00000"          # CHANGES 494: an alarm not yet dismissed - its whole row in red


def _fill(table: QTableWidget, rows: List[list], red: Optional[List[bool]] = None) -> None:
    """The rows into the table; red[r] True -> row r in red font (CHANGES 494: open alarms in View Alarms)."""
    table.setRowCount(len(rows))
    brush = QBrush(QColor(OPEN_ALARM_COLOUR))
    for r, values in enumerate(rows):
        for c, v in enumerate(values):
            item = QTableWidgetItem("" if v is None else str(v))
            if isinstance(v, int):
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if red is not None and r < len(red) and red[r]:
                item.setForeground(brush)
            table.setItem(r, c, item)


# ---------------------------------------------------------------------------------------------- Alarm Definitions

class AlarmDefinitionsWindow(QWidget):
    """Alarms -> Alarm Definitions. user: written as updated_by; dbName: a callable giving the database of the mode;
    vendor: the PLC vendor whose points are shown (default: plc.vendor)."""
    closed = Signal()

    def __init__(self, user: str, dbName: Callable[[], str] = P.getDatabaseName, vendor: Optional[str] = None,
                 parent=None):
        super().__init__(parent)
        self.user, self.dbName = user, dbName
        self.vendor = P.alarmVendor(vendor)
        self.pointLabel = P.ALARM_POINT_LABEL[self.vendor]
        self.setWindowTitle(f"Alarms - Alarm Definitions ({'Siemens' if self.vendor == 'siemens' else 'Allen-Bradley'})")
        self.resize(1150, 700)
        self.table = _readOnlyTable([self.pointLabel, "Fault family", "Description", "Updated by", "Updated on"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._selected)
        self.pointShown = QLabel("-")
        self.familyEdit, self.descEdit = QLineEdit(), QLineEdit()
        self.familyEdit.setMaxLength(P.ALARM_FAMILY_LENGTH)
        self.descEdit.setMaxLength(P.ALARM_DESCRIPTION_LENGTH)
        form = QGridLayout()
        for i, (label, w) in enumerate(((self.pointLabel, self.pointShown), ("Fault family", self.familyEdit),
                                        ("Description", self.descEdit))):
            form.addWidget(QLabel(label), i, 0)
            form.addWidget(w, i, 1)
        self.updateButton = QPushButton("Update selected")
        self.downloadButton, self.closeButton = QPushButton("Download CSV..."), QPushButton("Close")
        for b, f in ((self.updateButton, self.update_), (self.downloadButton, self.download),
                     (self.closeButton, self.close)):
            b.clicked.connect(f)
        row = QHBoxLayout()
        row.addWidget(self.updateButton); row.addStretch(); row.addWidget(self.downloadButton); row.addWidget(self.closeButton)
        self.status = QLabel("")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"The PLC's alarm points ({self.pointLabel.lower()} each): their fault family and "
                                f"description can be changed; the points themselves are fixed. An empty description = "
                                f"a point kept in reserve."))
        layout.addWidget(self.table)
        layout.addLayout(form); layout.addLayout(row); layout.addWidget(self.status)
        self.reload()

    def reload(self, select: Optional[str] = None) -> None:
        self.points = P.getAlarmPoints(self.dbName(), self.vendor)
        _fill(self.table, [[p["point"], p["fault_family"], p["description"], p["updated_by"], _fmt(p["updated_on"])]
                           for p in self.points])
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        if select is not None:
            for r, p in enumerate(self.points):
                if p["point"] == select:
                    self.table.selectRow(r)
                    break
        self._selected()

    def selectedPoint(self) -> Optional[dict]:
        rows = self.table.selectionModel().selectedRows()
        return self.points[rows[0].row()] if rows else None

    def selectPoint(self, point: str) -> bool:
        for r, p in enumerate(self.points):
            if p["point"] == point:
                self.table.selectRow(r)
                return True
        return False

    def _selected(self) -> None:
        p = self.selectedPoint()
        self.pointShown.setText(p["point"] if p else "-")
        self.familyEdit.setText(p["fault_family"] if p else "")
        self.descEdit.setText(p["description"] if p else "")
        for w in (self.familyEdit, self.descEdit, self.updateButton):
            w.setEnabled(p is not None)

    def update_(self) -> bool:
        p = self.selectedPoint()
        if p is None:
            return False
        family, text = self.familyEdit.text().strip(), self.descEdit.text().strip()
        if (family, text) == (p["fault_family"], p["description"]):
            self.status.setText("Nothing changed.")
            return False
        if bool(family) != bool(text):
            inform(self, "Alarm Definitions", "Give both the fault family and the description, or neither (a point kept "
                                              "in reserve).", error=True)
            return False
        if not P.updateAlarmPoint(self.dbName(), p["point"], family, text, updated_by=self.user, vendor=self.vendor):
            inform(self, "Alarm Definitions", f"{p['point']} could not be updated (see the log).", error=True)
            return False
        self.status.setText(f"{p['point']} updated.")
        self.reload(select=p["point"])
        return True

    def download(self, path: Optional[str] = None) -> bool:
        path = path or saveFileName(self, f"alarm_points_{self.vendor}.csv")
        if not path:
            return False
        with open(path, "w", encoding="utf-8-sig", newline="") as fh:
            fh.write(P.alarmPointsCsvText(self.dbName(), self.vendor))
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


def countAxis(highest: float, ticks: int = 10, integer: bool = True) -> tuple:
    """(step, top) for an axis from 0: steps of 1, 2 or 5 x 10^k, at most `ticks` of them, top = the first multiple of
    the step at or above the highest value (at least one step). integer: steps of at least 1 (counts); otherwise down to
    0.01 (minutes)."""
    import math
    highest = float(highest) if highest and highest > 0 else 1.0
    for e in range(0 if integer else -2, 12):
        for m in (1, 2, 5):
            step = m * 10 ** e
            if highest / step <= ticks:
                top = step * math.ceil(round(highest / step, 9))
                return (int(step), int(top)) if step >= 1 else (step, round(top, 6))
    return highest, highest


def _minutes(v) -> str:
    return "" if v is None else f"{v:.1f}"


def _alarmLabel(a: dict) -> str:
    if a["description"]:
        return a["description"]
    return f"(reserve) {a['plc_point']}" if a["plc_point"] else "(no alarm point)"


class AlarmsViewWindow(QWidget):
    """Alarms -> View Alarms. role: the logged-in role (Administrator / Supervisor may delete alarms older than a year,
    after the machine settings password)."""
    closed = Signal()

    def __init__(self, user: str, role: str, dbName: Callable[[], str] = P.getDatabaseName, vendor: Optional[str] = None,
                 parent=None):
        super().__init__(parent)
        self.user, self.role, self.dbName = user, role, dbName
        self.vendor = P.alarmVendor(vendor)
        self.setWindowTitle("Alarms - View Alarms")
        self.resize(1300, 800)
        # filters
        self.familyList = QListWidget()
        self.familyList.setMaximumHeight(120)
        self.rangeCombo = QComboBox()
        self.rangeCombo.addItems([name for name, _ in RANGES])
        self.fromDate, self.toDate = QDateEdit(), QDateEdit()
        for d in (self.fromDate, self.toDate):
            d.setCalendarPopup(True); d.setDisplayFormat("dd-MM-yyyy")
        self.applyButton, self.allFamiliesButton = QPushButton("Show"), QPushButton("All families")
        self.applyButton.clicked.connect(self.refresh)
        self.allFamiliesButton.clicked.connect(self._untickAll)
        self.rangeCombo.currentIndexChanged.connect(self._rangeChosen)
        self.fromDate.dateChanged.connect(self._dateEdited); self.toDate.dateChanged.connect(self._dateEdited)
        self._settingRange = False
        self.rangeCombo.setCurrentIndex(1)                  # last 30 days at first
        self._rangeChosen(1)
        filters = QGridLayout()
        filters.addWidget(QLabel("Fault families (none ticked = all)"), 0, 0)
        filters.addWidget(self.familyList, 1, 0, 3, 1)
        filters.addWidget(self.allFamiliesButton, 4, 0)
        filters.addWidget(QLabel("Period"), 0, 1); filters.addWidget(self.rangeCombo, 0, 2)
        filters.addWidget(QLabel("From"), 1, 1); filters.addWidget(self.fromDate, 1, 2)
        filters.addWidget(QLabel("To"), 2, 1); filters.addWidget(self.toDate, 2, 2)
        filters.addWidget(self.applyButton, 3, 2)
        filters.setColumnStretch(0, 3); filters.setColumnStretch(3, 2)
        # alarms tab
        self.table = _readOnlyTable(["Raised at", "Dismissed at", "Minutes", P.ALARM_POINT_LABEL[self.vendor],
                                     "Fault family", "Alarm"])
        self.countLabel = QLabel("")
        self.exportButton = QPushButton("Export CSV...")
        self.exportButton.clicked.connect(lambda: self.export())
        alarmsTab = QWidget(); al = QVBoxLayout(alarmsTab)
        al.addWidget(self.table)
        bottom = QHBoxLayout(); bottom.addWidget(self.countLabel); bottom.addStretch(); bottom.addWidget(self.exportButton)
        al.addLayout(bottom)
        # statistics tab: frequency (left axis) beside mean / median minutes to dismiss (right axis)
        self.groupCombo = QComboBox(); self.groupCombo.addItems([name for name, _ in GROUPS])
        self.orderCombo = QComboBox(); self.orderCombo.addItems(["Most alarms first", "Fewest alarms first"])
        self.groupCombo.currentIndexChanged.connect(lambda _: self.refreshStatistics())
        self.orderCombo.currentIndexChanged.connect(lambda _: self.refreshStatistics())
        self.chartView = QChartView(); self.chartView.setRenderHint(QPainter.Antialiasing)
        self.chartScroll = QScrollArea(); self.chartScroll.setWidgetResizable(True); self.chartScroll.setWidget(self.chartView)
        self.statsTable = _readOnlyTable(["Alarm", "Alarms", "Dismissed", "Mean min", "Median min"])
        self.statsTable.setMaximumWidth(560)
        statsTab = QWidget(); fl = QVBoxLayout(statsTab)
        opts = QHBoxLayout(); opts.addWidget(QLabel("Per")); opts.addWidget(self.groupCombo); opts.addWidget(self.orderCombo)
        opts.addStretch()
        fl.addLayout(opts)
        body = QHBoxLayout(); body.addWidget(self.chartScroll, 3); body.addWidget(self.statsTable, 2)
        fl.addLayout(body)
        self.tabs = QTabWidget(); self.tabs.addTab(alarmsTab, "Alarms"); self.tabs.addTab(statsTab, "Statistics")
        # bottom row
        self.deleteOldButton = QPushButton("Delete alarms older than 1 year...")
        self.deleteOldButton.setEnabled(str(role or "").strip().lower() in DELETE_ROLES)
        self.deleteOldButton.clicked.connect(self.deleteOld)
        self.closeButton = QPushButton("Close"); self.closeButton.clicked.connect(self.close)
        last = QHBoxLayout(); last.addWidget(self.deleteOldButton); last.addStretch(); last.addWidget(self.closeButton)
        layout = QVBoxLayout(self)
        layout.addLayout(filters); layout.addWidget(self.tabs); layout.addLayout(last)
        self.loadFamilies()
        self.refresh()

    # -- filters
    def loadFamilies(self) -> None:
        ticked = set(self.selectedFamilies())
        self.familyList.clear()
        for f in P.alarmFamilies(self.dbName(), self.vendor):
            item = QListWidgetItem(f)
            item.setData(Qt.UserRole, f)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if f in ticked else Qt.Unchecked)
            self.familyList.addItem(item)

    def selectedFamilies(self) -> List[str]:
        return [self.familyList.item(i).data(Qt.UserRole) for i in range(self.familyList.count())
                if self.familyList.item(i).checkState() == Qt.Checked]

    def setSelectedFamilies(self, families: List[str]) -> None:
        wanted = set(families)
        for i in range(self.familyList.count()):
            item = self.familyList.item(i)
            item.setCheckState(Qt.Checked if item.data(Qt.UserRole) in wanted else Qt.Unchecked)

    def _untickAll(self) -> None:
        self.setSelectedFamilies([])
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
        """(from, to) as datetimes: from the first date's midnight to the end of the second date (swapped if given the
        wrong way round)."""
        a, b = self.fromDate.date().toPython(), self.toDate.date().toPython()
        a, b = (a, b) if a <= b else (b, a)
        return dt.datetime.combine(a, dt.time()), dt.datetime.combine(b + dt.timedelta(days=1), dt.time())

    # -- the two views
    def refresh(self) -> None:
        self.refreshAlarms()
        self.refreshStatistics()

    def refreshAlarms(self) -> None:
        start, end = self.period()
        fam = self.selectedFamilies() or None
        self.alarms = P.getAlarms(self.dbName(), families=fam, start=start, end=end, limit=P.ALARMS_LIST_LIMIT)
        total = P.countAlarms(self.dbName(), families=fam, start=start, end=end)
        # not dismissed = raised now (open alarms are dismissed when the frontend closes)
        _fill(self.table, [[_fmt(a["timestamp_alarm_initiated"]),
                            _fmt(a["timestamp_alarm_dismissed"]) if a["timestamp_alarm_dismissed"] else "open",
                            _minutes(a["minutes_to_dismiss"]), a["plc_point"], a["fault_family"], _alarmLabel(a)]
                           for a in self.alarms],
              red=[a["timestamp_alarm_dismissed"] is None for a in self.alarms])     # CHANGES 494: open alarms in red
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        span = f"{start:%d-%m-%Y} to {(end - dt.timedelta(days=1)):%d-%m-%Y}"
        self.countLabel.setText(f"{total} alarm(s) {span}" + (f" - the latest {len(self.alarms)} shown; narrow the "
                                f"families or dates to see the rest" if total > len(self.alarms) else ""))

    def refreshStatistics(self) -> None:
        start, end = self.period()
        groupName, group = GROUPS[self.groupCombo.currentIndex()]
        self.statistics = P.getAlarmStatistics(self.dbName(), start, end, group_by=group,
                                               descending=self.orderCombo.currentIndex() == 0,
                                               families=self.selectedFamilies() or None)
        self.statsTable.setHorizontalHeaderItem(0, QTableWidgetItem(groupName))
        _fill(self.statsTable, [[s["label"], s["count"], s["dismissed"], _minutes(s["mean_minutes"]),
                                 _minutes(s["median_minutes"])] for s in self.statistics])
        self.statsTable.resizeColumnsToContents()
        chart = QChart()
        chart.setTitle(f"Alarms and minutes to dismiss per {groupName.lower()}, {start:%d-%m-%Y} to "
                       f"{(end - dt.timedelta(days=1)):%d-%m-%Y}")
        chart.legend().setVisible(True); chart.legend().setAlignment(Qt.AlignBottom)
        chart.setMargins(QMargins(4, 4, 4, 4))
        if self.statistics:
            rows = self.statistics
            zeros = [0.0] * len(rows)
            # two series with three bar places each, so that the three bars of a group stand side by side: the counts
            # (left axis) in the first place, the mean and median minutes (right axis) in the second and third
            left, right = QBarSeries(), QBarSeries()
            count = QBarSet("Alarms"); count.append([float(s["count"]) for s in rows])
            blankL1, blankL2 = QBarSet(""), QBarSet("")
            blankL1.append(zeros); blankL2.append(zeros)
            left.append(count); left.append(blankL1); left.append(blankL2)
            blankR = QBarSet("")
            blankR.append(zeros)
            mean = QBarSet("Mean minutes to dismiss"); mean.append([s["mean_minutes"] or 0.0 for s in rows])
            median = QBarSet("Median minutes to dismiss"); median.append([s["median_minutes"] or 0.0 for s in rows])
            right.append(blankR); right.append(mean); right.append(median)
            for series, precision in ((left, 6), (right, 3)):
                series.setBarWidth(0.9)
                series.setLabelsVisible(True)
                series.setLabelsPosition(QAbstractBarSeries.LabelsOutsideEnd)
                series.setLabelsPrecision(precision)          # minutes to 3 significant digits
                chart.addSeries(series)
            for marker in chart.legend().markers():
                if marker.label() == "":
                    marker.setVisible(False)
            for blank in (blankL1, blankL2, blankR):
                blank.setLabelColor(Qt.transparent)
            for shown in (count, mean, median):
                shown.setLabelColor(Qt.black)
            axisX = QBarCategoryAxis(); axisX.append([s["label"] for s in rows])
            axisX.setLabelsAngle(-60)
            axisL, axisR = QValueAxis(), QValueAxis()
            step, top = countAxis(max(s["count"] for s in rows) * 1.12)
            axisL.setRange(0, top); axisL.setLabelFormat("%d"); axisL.setTitleText("Alarms")
            axisL.setTickType(QValueAxis.TicksDynamic); axisL.setTickAnchor(0); axisL.setTickInterval(step)
            highest = max([s["mean_minutes"] or 0.0 for s in rows] + [s["median_minutes"] or 0.0 for s in rows])
            stepR, topR = countAxis(highest * 1.12, integer=False)
            axisR.setRange(0, topR); axisR.setLabelFormat("%.1f"); axisR.setTitleText("Minutes to dismiss")
            axisR.setTickType(QValueAxis.TicksDynamic); axisR.setTickAnchor(0); axisR.setTickInterval(stepR)
            chart.addAxis(axisX, Qt.AlignBottom); chart.addAxis(axisL, Qt.AlignLeft); chart.addAxis(axisR, Qt.AlignRight)
            left.attachAxis(axisX); left.attachAxis(axisL)
            right.attachAxis(axisX); right.attachAxis(axisR)
        self.chartView.setChart(chart)
        self.chartView.setMinimumWidth(max(600, 160 + BAR_WIDTH_PX * len(self.statistics)))
        self.chartView.setMinimumHeight(480)

    # -- export, delete
    def export(self, path: Optional[str] = None) -> bool:
        path = path or saveFileName(self, f"alarms_{dt.date.today():%Y%m%d}.csv")
        if not path:
            return False
        with open(path, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["timestamp_alarm_initiated", "timestamp_alarm_dismissed", "minutes_to_dismiss", "plc_point",
                        "fault_family", "description"])
            for a in self.alarms:
                w.writerow([_fmt(a["timestamp_alarm_initiated"]), _fmt(a["timestamp_alarm_dismissed"]),
                            _minutes(a["minutes_to_dismiss"]), a["plc_point"], a["fault_family"], a["description"]])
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
