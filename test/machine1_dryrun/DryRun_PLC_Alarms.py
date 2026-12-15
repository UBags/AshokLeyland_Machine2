"""Dry run of the PLC alarms (CHANGES 483; replaces the CHANGES 475 / 476 dry run): the tables
plc_alarm_points_siemens / plc_alarm_points_allenbradley / plc_alarms and their persistence functions, the frontend's
alarm recorder and worker, the IOServer -> frontend messages, and the Alarms windows (frontend/PlcAlarmsFE.py) driven
without a person. Automatic PASS/FAIL checks, exit code 1 on failure. Needs PostgreSQL (postgres / postgres on
127.0.0.1:5432) and Redis (localhost:6379); uses a database of its own (ashok_leyland_plc_alarms_dryrun), created and
dropped here - the Test / Production databases are not touched. The IOServer's alarm thread on a simulated PLC is
scenario Q of DryRun_IOServer_Fault_Scenarios.py.

  0  Set-up: CHANGES 475's tables (plc_alarm_tags, plc_alarms with tag_name) dropped, the three new tables made (twice:
     no error); the points seeded - Siemens 48 (25 defined, 23 in reserve, DB600,X0.0 - X0.2 the RH locking cylinder),
     Allen-Bradley 25 (PLC_PC_Alarm_<family>_<n>); seeding again adds nothing and keeps an edited description.
  A  Definitions: in point order (DB, byte, bit), update of family / description (unknown point, too long refused), the
     CSV download, the address form DB600.X1.0 -> DB600,X1.0.
  B  Recorder (the frontend's own connection): raised -> one row per point with its family / description; the same
     points again (an IOServer restart) -> no second row; no point True -> one row for the bare alarm; dismissed ->
     every open row at the IOServer's time; a lost connection reopened; close.
  C  Queries: newest first, families and dates, minutes to dismiss, count, statistics per alarm / per family (count,
     dismissed, mean, median; open alarms left out of the minutes; most / fewest first), alarms older than a year.
  D  Windows (Qt offscreen; questions, files and the password answered by the script): Alarm Definitions (Siemens: the
     Address column, Allen-Bradley: Tag; update of the selected point; family and description both or neither;
     download); View Alarms (rows, "open", family filter, quick ranges, statistics chart: counts on the left axis,
     mean / median minutes on the right, the table; export; delete older than a year by role and password).
  E  Messages and the frontend worker: raised / dismissed on io2fealarm.q and the io:plcAlarm key; the worker records
     them, shows several alarms one after the other ("PLC alarm 1/2: ..."), clears the notice when dismissed, takes up
     an alarm raised before it started, dismisses alarms left open when none is raised, and dismisses the open ones when
     the frontend closes; the notice in Kannada.

Run from anywhere:  python test/machine1_dryrun/DryRun_PLC_Alarms.py
"""
import csv, datetime as dt, os, pathlib, sys, tempfile, time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ.setdefault("COSTHETA_PLC_VENDOR", pathlib.Path(__file__).resolve().parent.name.startswith("machine1")
                      and "allenbradley" or "siemens")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import psycopg2
import persistence.Persistence as P

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if (detail and not ok) else ""), flush=True)


DB = "ashok_leyland_plc_alarms_dryrun"
SCHEMA = P.schema_name
admin = psycopg2.connect(user="postgres", password="postgres", host="127.0.0.1", port="5432", database="postgres")
admin.autocommit = True
admin.cursor().execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
admin.cursor().execute(f"CREATE DATABASE {DB}")
conn = psycopg2.connect(user="postgres", password="postgres", host="127.0.0.1", port="5432", database=DB)
conn.autocommit = True
cur = conn.cursor()
cur.execute(f"CREATE SCHEMA {SCHEMA}")
TMP = pathlib.Path(tempfile.mkdtemp(prefix="plc_alarms_dryrun_"))
NOW = dt.datetime.now().replace(microsecond=0)


def tables():
    cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = %s AND table_name LIKE 'plc_alarm%%'",
                (SCHEMA,))
    return sorted(r[0] for r in cur.fetchall())


try:
    # ================================================================================================ 0. set-up
    print("\n=== 0. Set-up ===", flush=True)
    cur.execute(f"CREATE TABLE {SCHEMA}.plc_alarm_tags (tag_id int, tag_name varchar(100))")
    cur.execute(f"CREATE TABLE {SCHEMA}.plc_alarms (alarm_id int, tag_name varchar(100), raised_at timestamp)")
    P.createAllTables(DB)
    P.createAllTables(DB)                        # at every start: a second run changes nothing
    check("0 CHANGES 475's plc_alarm_tags and old plc_alarms dropped; plc_alarm_points_siemens / _allenbradley and "
          "plc_alarms made (twice: no error)",
          tables() == ["plc_alarm_points_allenbradley", "plc_alarm_points_siemens", "plc_alarms"], str(tables()))
    cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = %s AND table_name = 'plc_alarms'",
                (SCHEMA,))
    check("0 plc_alarms: plc_point, fault_family, description, timestamp_alarm_initiated, timestamp_alarm_dismissed",
          {"alarm_id", "plc_point", "fault_family", "description", "timestamp_alarm_initiated",
           "timestamp_alarm_dismissed"} == {r[0] for r in cur.fetchall()})
    added = P.seedAlarmPoints(DB)
    S, A = P.getAlarmPoints(DB, "siemens"), P.getAlarmPoints(DB, "allenbradley")
    check("0 seeded: Siemens 48 points (25 defined, 23 in reserve), Allen-Bradley 25", added == 73 and len(S) == 48
          and sum(1 for p in S if p["description"]) == 25 and len(A) == 25, f"{added} {len(S)} {len(A)}")
    s = {p["point"]: p for p in S}
    check("0 DB600,X0.0 - X0.2 = RH Locking Cylinder (as answered), X1.5 - X1.7 = LH; 'Cylinder' spelt so",
          all(s[f"DB600,X0.{b}"]["fault_family"] == "RH Locking Cylinder" for b in range(3))
          and all(s[f"DB600,X1.{b}"]["fault_family"] == "LH Locking Cylinder" for b in (5, 6, 7))
          and not any("Cyclinder" in p["description"] for p in S))
    a = {p["point"]: p for p in A}
    check("0 Allen-Bradley names PLC_PC_Alarm_<family>_<n>: Emergency_Pressed_1 / _2, Lubrication_Oil_3, "
          "Pneumatic_Pressure_1",
          a.get("PLC_PC_Alarm_Emergency_Pressed_2", {}).get("description", "").startswith("Emergency Pressed in HMI Panel")
          and "PLC_PC_Alarm_Emergency_Pressed_1" in a and a.get("PLC_PC_Alarm_Lubrication_Oil_3", {}).get(
              "description", "").startswith("Lubrication Pump") and "PLC_PC_Alarm_Pneumatic_Pressure_1" in a,
          str(sorted(a)[:6]))
    P.updateAlarmPoint(DB, "DB600,X3.4", "Hydraulics", "Hydraulic oil hot (dry run)", "dryrun", "siemens")
    check("0 seeding again adds nothing and keeps an edited description",
          P.seedAlarmPoints(DB) == 0 and P.alarmPointsInfo(DB, "siemens")["DB600,X3.4"] == ("Hydraulics",
                                                                                           "Hydraulic oil hot (dry run)"))
    # CHANGES 494: descriptions of 483 never edited -> 494's at the next start; an edited one kept
    cur.execute(f"UPDATE {SCHEMA}.plc_alarm_points_siemens SET description = %s, updated_by = 'system' "
                f"WHERE address = 'DB600,X1.0'", ("Emergency Pressed in PB Station (S1 - I 0.0 and I 0.1)",))
    cur.execute(f"UPDATE {SCHEMA}.plc_alarm_points_siemens SET description = %s, updated_by = 'dryrun' "
                f"WHERE address = 'DB600,X1.1'", ("Emergency Pressed in Machine (S2 - I 0.0 and I 0.2)",))
    cur.execute(f"UPDATE {SCHEMA}.plc_alarm_points_allenbradley SET description = %s, updated_by = 'system' "
                f"WHERE tag_name = 'PLC_PC_Alarm_Lubrication_Oil_3'", ("Lubrication Pump's MPCB Tripped (Q2 - I 2.4)",))
    upgraded = P.upgradeAlarmPointDescriptions(DB)
    info, infoAb = P.alarmPointsInfo(DB, "siemens"), P.alarmPointsInfo(DB, "allenbradley")
    check("0 CHANGES 494: a description of 483 never edited brought up to date (Siemens and Allen-Bradley); an edited one "
          "kept; 'Cylinder' (not 'Cyclinder'), no double spaces",
          upgraded == 2 and info["DB600,X1.0"][1] == "Emergency Pressed in Push Button Station (S1 - I 0.0 and I 0.1)"
          and info["DB600,X1.1"][1] == "Emergency Pressed in Machine (S2 - I 0.0 and I 0.2)"
          and infoAb["PLC_PC_Alarm_Lubrication_Oil_3"][1] == "Lubrication Pump's MPCB Tripped (Contactor Q2 - I 2.4)"
          and not any("Cyclinder" in d or "  " in d for _, d in info.values()), f"{upgraded}")
    P.updateAlarmPoint(DB, "DB600,X1.1", "Emergency Pressed", "Emergency Pressed in HMI Panel (S2 - I 0.0 and I 0.2)",
                       "dryrun", "siemens")

    # ================================================================================================ A. definitions
    print("\n=== A. Alarm definitions ===", flush=True)
    order = [p["point"] for p in P.getAlarmPoints(DB, "siemens")]
    pts = P.getAlarmPoints(DB, "siemens")
    fams = [p["fault_family"] for p in pts]
    named = [f for f in fams if f]
    check("A1 CHANGES 494: grouped by fault family (alphabetical, reserve points last), then DB, byte, bit "
          "(Cap Pressing Unit X3.1 - X3.3 first, DB600,X5.7 last)",
          order[:3] == ["DB600,X3.1", "DB600,X3.2", "DB600,X3.3"] and order[-1] == "DB600,X5.7"
          and named == sorted(named, key=str.lower) and fams[len(named):] == [""] * (len(fams) - len(named))
          and order[fams.index("Lubrication Oil"):fams.index("Lubrication Oil") + 3] ==
          ["DB600,X2.4", "DB600,X2.5", "DB600,X2.6"], str(order[:4]))
    check("A2 update: family and description changed, updated_by kept",
          P.updateAlarmPoint(DB, "DB600,X5.1", "Pneumatics", "Air pressure low (S102)", "dryrun", "siemens")
          and [(p["fault_family"], p["description"], p["updated_by"]) for p in P.getAlarmPoints(DB, "siemens")
               if p["point"] == "DB600,X5.1"] == [("Pneumatics", "Air pressure low (S102)", "dryrun")])
    check("A3 an unknown point, or a description over 255 characters, refused",
          not P.updateAlarmPoint(DB, "DB600,X9.0", "x", "y", "dryrun", "siemens")
          and not P.updateAlarmPoint(DB, "DB600,X5.1", "x", "y" * 256, "dryrun", "siemens"))
    text = P.alarmPointsCsvText(DB, "allenbradley")
    rows = list(csv.reader(text.splitlines()))
    check("A4 CSV download: header tag_name,fault_family,description and every point",
          rows[0] == ["tag_name", "fault_family", "description"] and len(rows) == 26, str(rows[:2]))
    check("A5 address form: 'DB600.X1.0' / ' db600 , x1.0' -> DB600,X1.0",
          P.normaliseAlarmAddress("DB600.X1.0") == "DB600,X1.0" == P.normaliseAlarmAddress(" db600 , x1.0"))
    P.updateAlarmPoint(DB, "DB600,X5.1", "Pneumatic Pressure", "Pneumatic Pressure Low (Pressure Sensor S102 - I 4.2)", "dryrun", "siemens")

    # ================================================================================================ B. recorder
    print("\n=== B. The frontend's alarm recorder ===", flush=True)
    rec = P.AlarmRecorder(DB, "siemens")
    t0 = NOW - dt.timedelta(minutes=30)
    shown = rec.raised(["DB600,X1.0", "DB600,X2.4"], t0)
    cur.execute(f"SELECT plc_point, fault_family, description, timestamp_alarm_initiated FROM {SCHEMA}.plc_alarms ORDER BY plc_point")
    got = cur.fetchall()
    check("B1 raised: one row per point, its family / description, at the IOServer's time; returned for the notice",
          [r[0] for r in got] == ["DB600,X1.0", "DB600,X2.4"] and got[0][1] == "Emergency Pressed"
          and got[1][2].startswith("Lubrication Oil Level Low") and all(r[3] == t0 for r in got)
          and [x[0] for x in shown] == ["DB600,X1.0", "DB600,X2.4"], str(got))
    rec.raised(["DB600,X1.0", "DB600,X2.4"], t0 + dt.timedelta(seconds=40))
    check("B2 the same points again (an IOServer restart while raised): no second row",
          P.countAlarms(DB) == 2 and rec.openPoints() == {"DB600,X1.0", "DB600,X2.4"})
    t1 = t0 + dt.timedelta(minutes=4)
    check("B3 dismissed: both open rows at the IOServer's time", rec.dismissed(t1) == 2 and not rec.openPoints())
    rec._conn.close()                             # a lost connection
    rec.raised([], t1 + dt.timedelta(minutes=1))
    check("B4 no point True: one row for the bare alarm (point ''); a closed connection reopened",
          rec.openPoints() == {""} and P.countAlarms(DB) == 3)
    check("B5 dismissed now (no time given)", rec.dismissed() == 1)
    rec.close()
    check("B6 close, then used again: reconnects", rec.openPoints() == set())
    # CHANGES 494: the IOServer sends all the points True now whenever the set changes while the bit stays True
    t2 = NOW - dt.timedelta(minutes=10)
    rec.raised(["DB600,X1.0", "DB600,X2.4"], t2)
    shown = rec.raised(["DB600,X2.4", "DB600,X5.1"], t2 + dt.timedelta(seconds=20))
    cur.execute(f"SELECT plc_point, timestamp_alarm_dismissed FROM {SCHEMA}.plc_alarms WHERE timestamp_alarm_initiated >= %s "
                f"ORDER BY plc_point", (t2,))
    got = cur.fetchall()
    check("B7 a changed set while raised: the new point recorded, the one no longer True dismissed at that time, the "
          "one still True kept open; all those True now returned for the notice",
          rec.openPoints() == {"DB600,X2.4", "DB600,X5.1"}
          and dict(got)["DB600,X1.0"] == t2 + dt.timedelta(seconds=20) and [x[0] for x in shown] == ["DB600,X2.4", "DB600,X5.1"],
          str(got))
    rec.dismissed(NOW)
    # CHANGES 497: a frontend that closed during an alarm (rows dismissed then) and restarted while it is still raised
    # takes it up with the original time - the new row starts at the point's last dismissal, not overlapping the old one
    rec.raised(["DB600,X2.4"], NOW - dt.timedelta(minutes=5))
    cur.execute(f"SELECT timestamp_alarm_initiated FROM {SCHEMA}.plc_alarms WHERE plc_point = 'DB600,X2.4' "
                f"AND timestamp_alarm_dismissed IS NULL")
    got = cur.fetchall()
    check("B8 raised again with a time before the point's last dismissal: the new row starts at that dismissal",
          got == [(NOW,)], str(got))
    cur.execute(f"DELETE FROM {SCHEMA}.plc_alarms WHERE plc_point = 'DB600,X2.4' AND timestamp_alarm_dismissed IS NULL")

    # ================================================================================================ C. queries
    print("\n=== C. Queries and statistics ===", flush=True)
    cur.execute(f"DELETE FROM {SCHEMA}.plc_alarms")
    def put(point, family, desc, start, minutes):
        cur.execute(f"INSERT INTO {SCHEMA}.plc_alarms (plc_point, fault_family, description, timestamp_alarm_initiated, "
                    f"timestamp_alarm_dismissed) VALUES (%s, %s, %s, %s, %s)",
                    (point, family, desc, start, None if minutes is None else start + dt.timedelta(minutes=minutes)))
    put("DB600,X1.0", "Emergency Pressed", "E-stop PB station", NOW - dt.timedelta(days=1), 2)
    put("DB600,X1.0", "Emergency Pressed", "E-stop PB station", NOW - dt.timedelta(days=2), 4)
    put("DB600,X1.0", "Emergency Pressed", "E-stop PB station", NOW - dt.timedelta(days=3), 9)
    put("DB600,X1.1", "Emergency Pressed", "E-stop machine", NOW - dt.timedelta(days=4), 6)
    put("DB600,X2.4", "Lubrication Oil", "Oil level low", NOW - dt.timedelta(days=5), 30)
    put("DB600,X2.4", "Lubrication Oil", "Oil level low", NOW - dt.timedelta(hours=1), None)
    put("DB600,X5.1", "Pneumatic Pressure", "Air low", NOW - dt.timedelta(days=400), 1)
    al = P.getAlarms(DB, start=NOW - dt.timedelta(days=30), end=NOW + dt.timedelta(days=1))
    check("C1 newest first; minutes to dismiss; None while open; the 400-day-old one outside 30 days",
          len(al) == 6 and al[0]["timestamp_alarm_dismissed"] is None and al[0]["minutes_to_dismiss"] is None
          and abs(al[1]["minutes_to_dismiss"] - 2) < 1e-6, str([(x["plc_point"], x["minutes_to_dismiss"]) for x in al]))
    check("C2 family filter and count", P.countAlarms(DB, families=["Emergency Pressed"]) == 4
          and len(P.getAlarms(DB, families=["Lubrication Oil"])) == 2)
    st = P.getAlarmStatistics(DB, NOW - dt.timedelta(days=30), NOW + dt.timedelta(days=1), group_by="description")
    d = {x["label"]: x for x in st}
    check("C3 per alarm: counts most first; mean 5.0 / median 4.0 min for 'E-stop PB station' (2, 4, 9)",
          [x["label"] for x in st][0] == "E-stop PB station" and d["E-stop PB station"]["count"] == 3
          and abs(d["E-stop PB station"]["mean_minutes"] - 5.0) < 1e-6
          and abs(d["E-stop PB station"]["median_minutes"] - 4.0) < 1e-6, str(st))
    check("C4 an open alarm counted but left out of the minutes ('Oil level low': 2 alarms, 1 dismissed, 30 min)",
          d["Oil level low"]["count"] == 2 and d["Oil level low"]["dismissed"] == 1
          and abs(d["Oil level low"]["median_minutes"] - 30) < 1e-6)
    sf = P.getAlarmStatistics(DB, NOW - dt.timedelta(days=30), NOW + dt.timedelta(days=1), group_by="family",
                              descending=False)
    f = {x["label"]: x for x in sf}
    check("C5 per family, fewest first: Emergency Pressed 4 alarms, median 5.0 min (2, 4, 6, 9)",
          sf[-1]["label"] == "Emergency Pressed" and f["Emergency Pressed"]["count"] == 4
          and abs(f["Emergency Pressed"]["median_minutes"] - 5.0) < 1e-6, str(sf))
    check("C6 families listed from the definitions and the alarms",
          {"Emergency Pressed", "Lubrication Oil", "Pneumatic Pressure", "Hydraulics"} <= set(P.alarmFamilies(DB, "siemens")))
    check("C7 alarms older than a year: 1 counted, 1 deleted, the rest kept",
          P.countAlarmsOlderThanOneYear(DB) == 1 and P.deleteAlarmsOlderThanOneYear(DB) == 1 and P.countAlarms(DB) == 6)

    # ================================================================================================ D. windows
    print("\n=== D. Alarms windows (offscreen) ===", flush=True)
    from frontend.CosThetaMonitorDimensions import getAppInstance
    app = getAppInstance()
    import frontend.PlcAlarmsFE as FE
    answers = {"password": None, "ask": True, "save": None}
    FE.askPassword = lambda parent, text: answers["password"]
    FE.ask = lambda parent, title, text, checkbox=None: (answers["ask"], False)
    told = []
    FE.inform = lambda parent, title, text, error=False: told.append((text, error))
    FE.saveFileName = lambda parent, suggested: answers["save"]
    w = FE.AlarmDefinitionsWindow(user="dryrun-ui", dbName=lambda: DB, vendor="siemens")
    check("D1 Alarm Definitions (Siemens): 48 rows, first column 'Address'",
          w.table.rowCount() == 48 and w.table.horizontalHeaderItem(0).text() == "Address")
    wab = FE.AlarmDefinitionsWindow(user="dryrun-ui", dbName=lambda: DB, vendor="allenbradley")
    check("D2 Alarm Definitions (Allen-Bradley): 25 rows, first column 'Tag'",
          wab.table.rowCount() == 25 and wab.table.horizontalHeaderItem(0).text() == "Tag")
    w.selectPoint("DB600,X3.5"); app.processEvents()
    w.familyEdit.setText("Hydraulics"); w.descEdit.setText("")
    check("D3 family without a description refused (both or neither)", not w.update_() and told and told[-1][1])
    w.descEdit.setText("Hydraulic pressure low (dry run)")
    check("D4 the selected point updated, by the window's user",
          w.update_() and P.alarmPointsInfo(DB, "siemens")["DB600,X3.5"] == ("Hydraulics", "Hydraulic pressure low (dry run)")
          and w.selectedPoint()["updated_by"] == "dryrun-ui")
    answers["save"] = str(TMP / "points.csv")
    check("D5 download", w.download() and (TMP / "points.csv").read_text(encoding="utf-8-sig").startswith("address,"))
    v = FE.AlarmsViewWindow(user="dryrun-ui", role="Operator", dbName=lambda: DB, vendor="siemens")
    app.processEvents()
    check("D6 View Alarms: the 6 alarms of the last 30 days, newest first, the open one shown 'open'",
          v.table.rowCount() == 6 and v.table.item(0, 1).text() == "open" and v.table.item(0, 3).text() == "DB600,X2.4",
          f"{v.table.rowCount()} {v.table.item(0, 1).text() if v.table.rowCount() else ''}")
    from PySide6.QtGui import QColor as _QColor
    red = _QColor(FE.OPEN_ALARM_COLOUR)
    rowRed = [all(v.table.item(i, c).foreground().color() == red for c in range(v.table.columnCount()))
              for i in range(v.table.rowCount())]
    check("D6b CHANGES 494: the open alarm's whole row in red font, the dismissed ones not",
          rowRed[0] and not any(rowRed[1:]), str(rowRed))
    v.setSelectedFamilies(["Lubrication Oil"]); v.refresh()
    check("D7 family filter: 2 rows", v.table.rowCount() == 2)
    v.setSelectedFamilies([]); v.groupCombo.setCurrentIndex(1); v.refresh()
    chart = v.chartView.chart()
    axes = {ax.alignment(): ax for ax in chart.axes()}
    from PySide6.QtCore import Qt
    check("D8 statistics per family: two bar series, counts on the left axis, minutes on the right; the table's rows",
          len(chart.series()) == 2 and Qt.AlignLeft in axes and Qt.AlignRight in axes
          and axes[Qt.AlignRight].titleText() == "Minutes to dismiss" and v.statsTable.rowCount() == 2
          and v.statsTable.horizontalHeaderItem(0).text() == "Fault family",
          f"{len(chart.series())} {[a.alignment() for a in chart.axes()]} {v.statsTable.rowCount()}")
    sets = [s.label() for series in chart.series() for s in series.barSets()]
    check("D9 the bars: Alarms, Mean and Median minutes (blank places keep them side by side)",
          {"Alarms", "Mean minutes to dismiss", "Median minutes to dismiss"} <= set(sets), str(sets))
    v.rangeCombo.setCurrentIndex(2)
    check("D10 quick range 'Last 60 days' sets the dates", v.fromDate.date() == FE.rangeDates(("days", 60))[0])
    answers["save"] = str(TMP / "alarms.csv")
    check("D11 export", v.export() and len(list(csv.reader((TMP / "alarms.csv").read_text(encoding="utf-8-sig").splitlines()))) == 7)
    check("D12 Operator: delete-old button disabled; refused", not v.deleteOldButton.isEnabled() and v.deleteOld() == 0)
    put("DB600,X0.3", "Tightening Unit", "Prox stuck", NOW - dt.timedelta(days=500), 3)
    va = FE.AlarmsViewWindow(user="dryrun-ui", role="Administrator", dbName=lambda: DB, vendor="siemens")
    answers["password"] = "wrong"
    check("D13 Administrator, wrong password: nothing deleted", va.deleteOld() == 0 and P.countAlarmsOlderThanOneYear(DB) == 1)
    from Configuration import CosThetaConfigurator
    answers["password"] = CosThetaConfigurator.getInstance().getMachineSettingsPassword()
    check("D14 right password and yes: the old alarm deleted, the rest kept",
          va.deleteOld() == 1 and P.countAlarms(DB) == 6)
    check("D15 countAxis: counts in whole steps, minutes in fractions",
          FE.countAxis(7) == (1, 7) and FE.countAxis(23) == (5, 25) and FE.countAxis(0.35, integer=False) == (0.05, 0.35),
          f"{FE.countAxis(7)} {FE.countAxis(23)} {FE.countAxis(0.35, integer=False)}")
    for x in (w, wab, v, va):
        x.close()

    # ================================================================================================ E. messages, worker
    print("\n=== E. IOServer -> frontend messages and the frontend's alarm worker ===", flush=True)
    from redis import Redis
    import utils.RedisUtils as RU
    r = Redis("localhost", 6379)
    r.delete(RU.PLC_ALARM_STREAM, RU.PLC_ALARM_ACTIVE_KEY)
    RU.clearPlcAlarmOnFrontend(r)
    at = (NOW - dt.timedelta(minutes=2)).isoformat()
    RU.sendPlcAlarmFromIOServerToFEServer(r, "raised", at, ["DB600,X1.1", "DB600,X5.1"])
    check("E1 raised: on the stream and in io:plcAlarm",
          RU.readActivePlcAlarm(r) == {"event": "raised", "at": at, "points": ["DB600,X1.1", "DB600,X5.1"]})
    import frontend.AshokLeylandFrontEnd as AFE
    AFE.PlcAlarmWorker.ROTATE_SECS = 0.2
    cur.execute(f"DELETE FROM {SCHEMA}.plc_alarms")
    rec2 = P.AlarmRecorder(DB, "siemens")
    rec2.raised(["DB600,X0.0"], NOW - dt.timedelta(hours=3))           # left open by an earlier run
    worker = AFE.PlcAlarmWorker(); worker.recorder = P.AlarmRecorder(DB, "siemens")
    worker.check()
    notices = [n for n in RU.readFrontendNotices(r) if n.startswith("PLC alarm")]
    check("E2 the worker starts with an alarm raised: its 2 points recorded (with the stream's copy not twice), the "
          "one left open by an earlier run (not True now) dismissed (CHANGES 494), both shown at once (one notice, a "
          "line each: 'PLC alarm 1/2: ...' / 'PLC alarm 2/2: ...')",
          P.countAlarms(DB) == 3 and worker.recorder.openPoints() == {"DB600,X1.1", "DB600,X5.1"}
          and notices == ["PLC alarm 1/2: Emergency Pressed in HMI Panel (S2 - I 0.0 and I 0.2)\n"
                          "PLC alarm 2/2: Pneumatic Pressure Low (Pressure Sensor S102 - I 4.2)"], str(notices))
    time.sleep(0.25); worker.check()
    notices = [n for n in RU.readFrontendNotices(r) if n.startswith("PLC alarm")]
    check("E3 renewed: still both at once (no rotation, CHANGES 494)",
          notices == ["PLC alarm 1/2: Emergency Pressed in HMI Panel (S2 - I 0.0 and I 0.2)\n"
                      "PLC alarm 2/2: Pneumatic Pressure Low (Pressure Sensor S102 - I 4.2)"], str(notices))
    atd = NOW.isoformat()
    RU.sendPlcAlarmFromIOServerToFEServer(r, "dismissed", atd)
    worker.check()
    cur.execute(f"SELECT COUNT(*) FROM {SCHEMA}.plc_alarms WHERE timestamp_alarm_dismissed = %s", (NOW,))
    check("E4 dismissed: every open alarm at the IOServer's time, the key gone, the notice cleared",
          cur.fetchone()[0] == 2 and RU.readActivePlcAlarm(r) is None
          and not any(n.startswith("PLC alarm") for n in RU.readFrontendNotices(r)))
    rec2.raised(["DB600,X3.1"], NOW)                                  # left open; none raised now
    w2 = AFE.PlcAlarmWorker(); w2.recorder = P.AlarmRecorder(DB, "siemens")
    w2.check()
    check("E5 a worker starting with none raised dismisses alarms left open", not w2.recorder.openPoints())
    RU.sendPlcAlarmFromIOServerToFEServer(r, "raised", NOW.isoformat(), ["DB600,X2.1"])
    w2.check()
    check("E6 one alarm: 'PLC alarm: Light Curtain Interrupted (...)'",
          [n for n in RU.readFrontendNotices(r) if n.startswith("PLC alarm")] ==
          ["PLC alarm: Light Curtain Interrupted (Relay B203 - I 2.7 and Relay B204 - I 2.7)"])
    w2.closeDown()
    check("E7 the frontend closing: the open alarm dismissed, the notice cleared",
          not P.AlarmRecorder(DB).openPoints() and not any(n.startswith("PLC alarm") for n in RU.readFrontendNotices(r)))
    # CHANGES 497: the start's take-up only once Redis answers - an unreadable io:plcAlarm is not "no alarm raised"
    r.delete(RU.PLC_ALARM_STREAM, RU.PLC_ALARM_ACTIVE_KEY)
    rec2.raised(["DB600,X3.1"], NOW)                                  # open; is it still raised? not known yet
    import redis as _redis
    w3 = AFE.PlcAlarmWorker(); w3.recorder = P.AlarmRecorder(DB, "siemens")
    w3.connection = _redis.Redis("127.0.0.1", 1, socket_timeout=0.2, socket_connect_timeout=0.2)    # Redis not answering
    w3.check()
    check("E9 a worker starting while Redis does not answer: nothing dismissed, the take-up tried again",
          not w3.started and w3.recorder.openPoints() == {"DB600,X3.1"})
    w3.check()                                                        # Redis answers now; none raised
    check("E10 Redis answering: the start's take-up done (none raised -> the open alarm dismissed)",
          w3.started and not w3.recorder.openPoints())
    w3.closeDown()
    r.delete(RU.PLC_ALARM_STREAM, RU.PLC_ALARM_ACTIVE_KEY)
    import frontend.FrontendI18n as I18N
    from frontend.FrontendNotices import translateNotice
    I18N.setLanguage("kn", save=False)
    one, many = translateNotice("PLC alarm: Air low (S102)"), translateNotice("PLC alarm 2/3: Air low (S102)")
    I18N.setLanguage("en", save=False)
    I18N.setLanguage("kn", save=False)
    both = translateNotice("PLC alarm 1/2: Air low (S102)\nPLC alarm 2/2: Oil low (S9)")
    I18N.setLanguage("en", save=False)
    check("E8b CHANGES 494: all the alarms in one notice - each line's prefix translated, the descriptions as given",
          both.count("\n") == 1 and "PLC alarm" not in both and both.split("\n")[0].endswith(" 1/2: Air low (S102)")
          and both.split("\n")[1].endswith(" 2/2: Oil low (S9)"), both)
    check("E8 in Kannada: the prefix translated, the description as given (both forms)",
          one.endswith(": Air low (S102)") and not one.startswith("PLC alarm")
          and many.endswith(" 2/3: Air low (S102)") and not many.startswith("PLC alarm"), f"{one} | {many}")

    # ================================================================================================ F. CHANGES 498
    print("\n=== F. Reads per point, alarms left open at start-up (CHANGES 498) ===", flush=True)
    from costhetaio.commonplc.PLCDataIO import PLCDataIO

    class FlakyIO(PLCDataIO):
        """Each tag answers after `fails[tag]` failed reads (a tag-per-request PLC, as Allen-Bradley)."""
        def __init__(self, fails):
            super().__init__(ip="0.0.0.0", name="flaky"); self.fails, self.reads = dict(fails), []
        def _open(self): pass
        def _close(self): pass
        def _isConnected(self): return True
        def _read(self, tag):
            self.reads.append(tag)
            if self.fails.get(tag, 0) > 0:
                self.fails[tag] -= 1
                raise RuntimeError("simulated: read refused")
            return True
        def _write(self, tag, value): pass

    fio = FlakyIO({"A": 1, "B": 5})
    got = fio.readPoints(["A", "B", "C"])
    check("F1 readPoints: a point failing once read again (True), one failing twice left None after 2 reads, then the next",
          got == {"A": True, "B": None, "C": True} and fio.reads == ["A", "A", "B", "B", "C"], f"{got} {fio.reads}")
    import costhetaio.commonplc.PLCIOServer as PIO
    fio2 = FlakyIO({})
    got = PIO.readAlarmPoints(fio2, ["A", "B", "C"], missing={"B"})
    check("F2 readAlarmPoints: a point the PLC does not have never read, taken as False",
          got == {"A": True, "B": False, "C": True} and fio2.reads == ["A", "C"], f"{got} {fio2.reads}")
    rec3 = P.AlarmRecorder(DB, "siemens")
    rec3.raised(["DB600,X1.0", "DB600,X2.1"], NOW)                   # left open by a run that ended without closing
    rec3.close()
    n = P.closeOpenPlcAlarms(DB)
    check("F3 closeOpenPlcAlarms (MainProgram, before any server): both left-open alarms dismissed, the count returned",
          n == 2 and not P.AlarmRecorder(DB).openPoints() and P.closeOpenPlcAlarms(DB) == 0, str(n))
finally:
    conn.close()
    admin.cursor().execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
    admin.close()

failed = [n for n, ok in results if not ok]
print(f"\nRESULT {len(results) - len(failed)}/{len(results)} checks passed" + (f"; FAILED: {failed}" if failed else ""), flush=True)
os._exit(1 if failed else 0)
