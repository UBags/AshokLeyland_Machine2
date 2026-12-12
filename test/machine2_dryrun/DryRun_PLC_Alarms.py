"""Dry run of the PLC alarms (CHANGES 475): the tables plc_alarm_tags / plc_alarms, their persistence functions, and
the frontend's Alarms windows (frontend/PlcAlarmsFE.py) driven without a person. Automatic PASS/FAIL checks, exit
code 1 on failure. Needs PostgreSQL (postgres / postgres on 127.0.0.1:5432); uses a database of its own
(ashok_leyland_plc_alarms_dryrun), created and dropped here - the Test / Production databases are not touched.

  A  Tags: add, unique ignoring case, empty / too long refused, update sensor / description, rename (not onto another
     tag), delete; listed by name.
  B  CSV: a good file (Excel BOM, header in any case / spacing, blank lines) read; each kind of bad file refused whole
     (header, field count, empty tag, too long, a tag twice, not UTF-8, empty); the plan (new / changed / unchanged /
     missing); load adds and updates, removes the missing tags only when asked; a load that fails changes nothing;
     the download is the upload's format.
  C  Alarms: insert, newest first, tag filter (case ignored), dates as whole days, limit and count, clear (only the
     latest open alarm of the tag), update, delete by id, frequency (most / fewest first, ties by tag, tags with no
     alarms, a tag no longer defined), alarms older than a year counted and deleted (only those).
  D  Windows (Qt offscreen; questions, files and the password answered by the script): Define Tags - add / update /
     delete / upload / download; View Alarms - newest first, the tag ticks, the quick ranges, dates typed -> "Between
     dates", frequency bars in the table's order (first on top), the no-alarm tags, export, and deleting the alarms
     older than a year (Operator: button disabled and refused; wrong password: nothing; right password: only those).
  E  The flashing PLC alarm on the main screen (CHANGES 476; needs Redis on localhost:6379): the notice key, shown
     second after an abort, the latest replacing the one before, its expiry, cleared; the text in the frontend's
     language (prefix translated, alarm text and tag as given).

Run from anywhere:  python test/machine2_dryrun/DryRun_PLC_Alarms.py
"""
import csv, datetime as dt, os, pathlib, sys, tempfile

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


def csvFile(name, text, encoding="utf-8"):
    path = TMP / name
    path.write_bytes(text.encode(encoding))
    return str(path)


try:
    # ================================================================================================ set-up
    P.createAllTables(DB)
    P.createAllTables(DB)                        # at every start: a second run changes nothing
    cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = %s AND table_name LIKE 'plc_alarm%%'",
                (SCHEMA,))
    cur2 = conn.cursor()
    cur2.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = %s AND table_name = 'plc_alarms'",
                 (SCHEMA,))
    check("0 tables plc_alarm_tags and plc_alarms made (twice: no error); plc_alarms has cleared_at",
          sorted(r[0] for r in cur.fetchall()) == ["plc_alarm_tags", "plc_alarms"]
          and {"alarm_id", "raised_at", "tag_name", "alarm_text", "cleared_at"} <= {r[0] for r in cur2.fetchall()})

    # ================================================================================================ A. tags
    print("\n=== A. Tags ===", flush=True)
    check("A1 add a tag", P.insertAlarmTag(DB, "Door_Open", "Guard door switch S1", "Guard door open", "dryrun"))
    check("A2 the same tag in another case refused (unique ignoring case)",
          not P.insertAlarmTag(DB, "DOOR_OPEN", "x", "y", "dryrun") and len(P.getAlarmTags(DB)) == 1)
    check("A3 empty tag / tag over 100 / description over 255 characters refused",
          not P.insertAlarmTag(DB, "  ", "s", "d") and not P.insertAlarmTag(DB, "T" * 101, "s", "d")
          and not P.insertAlarmTag(DB, "Ok_Tag", "s", "d" * 256))
    P.insertAlarmTag(DB, "Air_Low", "Pressure switch PS2", "Low air pressure", "dryrun")
    check("A4 tags listed by name, case ignored", [t["tag_name"] for t in P.getAlarmTags(DB)] == ["Air_Low", "Door_Open"])
    check("A5 update the sensor and description (by name, any case); updated_by kept",
          P.updateAlarmTag(DB, "door_open", sensor="S1b", description="Front guard door open", updated_by="sup")
          and P.getAlarmTag(DB, "Door_Open")["sensor"] == "S1b" and P.getAlarmTag(DB, "Door_Open")["updated_by"] == "sup")
    check("A6 rename onto another tag refused; to a new name done",
          not P.updateAlarmTag(DB, "Door_Open", new_tag_name="AIR_LOW")
          and P.updateAlarmTag(DB, "Door_Open", new_tag_name="Guard_Door") and P.getAlarmTag(DB, "guard_door")
          and not P.getAlarmTag(DB, "Door_Open"))
    check("A7 update / delete of a tag not defined -> False",
          not P.updateAlarmTag(DB, "Nope", sensor="x") and not P.deleteAlarmTag(DB, "Nope"))
    check("A8 delete", P.deleteAlarmTag(DB, "GUARD_DOOR") and [t["tag_name"] for t in P.getAlarmTags(DB)] == ["Air_Low"])

    # ================================================================================================ B. CSV
    print("\n=== B. CSV upload / download ===", flush=True)
    good = csvFile("good.csv", " Tag_Name , SENSOR,description\r\nAir_Low,Pressure switch PS2,Air pressure below 4 bar\r\n\r\n"
                               "Oil_Hot,TT3,\"Hydraulic oil hot, check cooler\"\r\nEstop,PB1,Emergency stop pressed\r\n",
                   "utf-8-sig")
    rows, errors = P.readAlarmTagsCsv(good)
    check("B1 good file (BOM, header in any case / spacing, a blank line, a quoted comma): 3 rows, no error",
          len(rows) == 3 and not errors and rows[1]["description"] == "Hydraulic oil hot, check cooler", str((rows, errors)))
    bad = {"header": "tag,sensor,description\nA,b,c\n", "fields": "tag_name,sensor,description\nA,b\nB,c,d\n",
           "empty tag": "tag_name,sensor,description\n ,b,c\n", "too long": f"tag_name,sensor,description\nA,{'s' * 101},c\n",
           "twice": "tag_name,sensor,description\nA,b,c\na,d,e\n", "empty": "", "only header": "tag_name,sensor,description\n"}
    outcome = {k: P.readAlarmTagsCsv(csvFile(f"bad_{i}.csv", v)) for i, (k, v) in enumerate(bad.items())}
    outcome["not utf-8"] = P.readAlarmTagsCsv(csvFile("latin.csv", "tag_name,sensor,description\nA,b,caf\xe9\n", "latin-1"))
    check("B2 every bad file refused whole (rows empty, an error each): " + ", ".join(outcome),
          all(r == [] and e for r, e in outcome.values()), str({k: e for k, (r, e) in outcome.items()}))
    check("B3 the errors name the line", "line 2" in outcome["fields"][1][0] and "line 3" in outcome["twice"][1][0],
          str(outcome["fields"][1] + outcome["twice"][1]))
    P.insertAlarmTag(DB, "Old_Tag", "X", "Not in the file", "dryrun")
    plan = P.compareAlarmTags(DB, rows)
    check("B4 the plan: 2 new, 1 changed, 0 unchanged, 1 missing",
          (sorted(plan["new"]), plan["changed"], plan["unchanged"], plan["missing"])
          == (["Estop", "Oil_Hot"], ["Air_Low"], [], ["Old_Tag"]), str(plan))
    check("B5 load without removing: 2 added, 1 updated, Old_Tag kept",
          P.loadAlarmTags(DB, rows, "dryrun") == (2, 1, 0) and P.getAlarmTag(DB, "Old_Tag")
          and P.getAlarmTag(DB, "Air_Low")["description"] == "Air pressure below 4 bar")
    check("B6 load again: nothing new or changed", P.compareAlarmTags(DB, rows)["unchanged"] == ["Air_Low", "Oil_Hot", "Estop"])
    before = P.getAlarmTags(DB)
    broken = rows + [{"tag_name": "New_One", "sensor": "s", "description": "d"},
                     {"tag_name": "Too_Long", "sensor": "s" * 300, "description": "d"}]   # past the check: the DB refuses it
    try:
        P.loadAlarmTags(DB, broken, "dryrun", remove_missing=True); failedLoud = False
    except ValueError:
        failedLoud = True
    check("B7 a load the database refuses part-way raises and changes nothing (New_One not added, Old_Tag kept)",
          failedLoud and P.getAlarmTags(DB) == before)
    check("B8 load removing the missing: Old_Tag removed", P.loadAlarmTags(DB, rows, "dryrun", remove_missing=True) == (0, 0, 1)
          and not P.getAlarmTag(DB, "Old_Tag"))
    text = P.alarmTagsCsvText(DB)
    back, e = P.readAlarmTagsCsv(csvFile("download.csv", text, "utf-8-sig"))
    check("B9 the download reads back as the same tags (the upload's format)",
          not e and sorted((r["tag_name"], r["sensor"], r["description"]) for r in back)
          == sorted((t["tag_name"], t["sensor"], t["description"]) for t in P.getAlarmTags(DB)), text)

    # ================================================================================================ C. alarms
    print("\n=== C. Alarms ===", flush=True)
    now = dt.datetime.now().replace(microsecond=0)
    today = now.date()
    plan = [("Air_Low", 0, 1), ("Estop", 0, 3), ("Air_Low", 2, 0), ("Oil_Hot", 10, 0), ("Air_Low", 31, 0),
            ("Gone_Tag", 5, 0), ("Estop", 400, 0), ("Air_Low", 500, 0)]
    ids = {}
    for tag, days, minutes in plan:
        ids[(tag, days)] = P.insertAlarm(DB, tag, f"{tag} text", now - dt.timedelta(days=days, minutes=minutes))
    check("C1 insert returns ids", all(isinstance(i, int) for i in ids.values()))
    allRows = P.getAlarms(DB, limit=None)
    check("C2 newest first; sensor from the tags ('' for a tag no longer defined)",
          [a["raised_at"] for a in allRows] == sorted([a["raised_at"] for a in allRows], reverse=True)
          and allRows[0]["tag_name"] == "Air_Low" and allRows[0]["sensor"] == "Pressure switch PS2"
          and next(a for a in allRows if a["tag_name"] == "Gone_Tag")["sensor"] == "")
    check("C3 tags filter, case ignored", {a["tag_name"] for a in P.getAlarms(DB, tags=["air_low", "OIL_HOT"], limit=None)}
          == {"Air_Low", "Oil_Hot"} and P.countAlarms(DB, tags=["AIR_LOW"]) == 4)
    last30 = P.getAlarms(DB, start=today - dt.timedelta(days=30), end=today, limit=None)
    check("C4 dates are whole days: today's alarms in (end = today), the 31-day-old one out",
          len(last30) == 5 and P.countAlarms(DB, start=today - dt.timedelta(days=30), end=today) == 5, str(len(last30)))
    check("C5 limit: the latest N", [a["alarm_id"] for a in P.getAlarms(DB, limit=2)] == [a["alarm_id"] for a in allRows[:2]])
    older = P.insertAlarm(DB, "Air_Low", "open older", now - dt.timedelta(hours=5))
    check("C6 clear: the latest open alarm of the tag only", P.clearAlarm(DB, "Air_Low") == 1
          and P.getAlarms(DB, tags=["Air_Low"], limit=1)[0]["cleared_at"] is not None
          and next(a for a in P.getAlarms(DB, limit=None) if a["alarm_id"] == older)["cleared_at"] is None)
    check("C7 clear with no open alarm of the tag -> 0", P.clearAlarm(DB, "No_Such_Tag") == 0)
    check("C8 update one alarm's text; an unknown id -> False",
          P.updateAlarm(DB, older, alarm_text="edited") and not P.updateAlarm(DB, 99999999, alarm_text="x")
          and next(a for a in P.getAlarms(DB, limit=None) if a["alarm_id"] == older)["alarm_text"] == "edited")
    check("C9 delete by id", P.deleteAlarms(DB, alarm_ids=[older]) == 1 and P.deleteAlarms(DB) == 0)
    f = P.getAlarmFrequency(DB, today - dt.timedelta(days=30), today)
    check("C10 frequency, most first then tag: Air_Low 2, Estop 1, Gone_Tag 1, Oil_Hot 1",
          f == [("Air_Low", "Pressure switch PS2", 2), ("Estop", "PB1", 1), ("Gone_Tag", "", 1), ("Oil_Hot", "TT3", 1)], str(f))
    f = P.getAlarmFrequency(DB, today - dt.timedelta(days=30), today, descending=False)
    check("C11 fewest first", [n for _, _, n in f] == [1, 1, 1, 2], str(f))
    P.insertAlarmTag(DB, "Quiet_Tag", "Q1", "Never raised", "dryrun")
    f = P.getAlarmFrequency(DB, today - dt.timedelta(days=30), today, include_zero=True)
    check("C12 tags with no alarms included on request (0 last when most first)", f[-1] == ("Quiet_Tag", "Q1", 0), str(f))
    f = P.getAlarmFrequency(DB, today - dt.timedelta(days=30), today, tags=["estop", "quiet_tag"], include_zero=True)
    check("C13 frequency for chosen tags only", f == [("Estop", "PB1", 1), ("Quiet_Tag", "Q1", 0)], str(f))
    f = P.getAlarmFrequency(DB, today - dt.timedelta(days=365 * 2), today)
    check("C14 over two years: Air_Low 4 (with the 500-day one), Estop 2", dict((t, n) for t, _, n in f).get("Air_Low") == 4
          and dict((t, n) for t, _, n in f).get("Estop") == 2, str(f))
    total = P.countAlarms(DB)
    check("C15 older than a year: 2 counted and deleted, the rest kept",
          P.countAlarmsOlderThanOneYear(DB) == 2 and P.deleteAlarmsOlderThanOneYear(DB) == 2
          and P.countAlarms(DB) == total - 2 and P.countAlarmsOlderThanOneYear(DB) == 0)

    # ================================================================================================ D. windows
    print("\n=== D. Alarms windows (offscreen) ===", flush=True)
    from PySide6.QtCore import QDate
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication(sys.argv)
    import frontend.PlcAlarmsFE as FE
    answers = {"ask": [], "password": None, "open": None, "save": None}
    told = []
    FE.ask = lambda parent, title, text, checkbox=None: answers["ask"].pop(0)
    FE.inform = lambda parent, title, text, error=False: told.append((title, text, error))
    FE.openFileName = lambda parent: answers["open"]
    FE.saveFileName = lambda parent, suggested: answers["save"]
    FE.askPassword = lambda parent, text: answers["password"]
    dbName = lambda: DB

    w = FE.AlarmTagsWindow(user="sup1", dbName=dbName)
    check("D1 Define Tags lists the tags", w.table.rowCount() == len(P.getAlarmTags(DB)) == 4)
    w.tagEdit.setText("Servo_Fault"); w.sensorEdit.setText("SD1"); w.descEdit.setText("Servo drive fault")
    check("D2 Add -> stored with updated_by, selected", w.add() and P.getAlarmTag(DB, "Servo_Fault")["updated_by"] == "sup1"
          and w._selectedTag()["tag_name"] == "Servo_Fault")
    w.tagEdit.setText("servo_fault")
    check("D3 Add of a tag already defined (other case) refused with a message", not w.add() and told and told[-1][2])
    def row(name):
        return [t["tag_name"].lower() for t in w.tags].index(name.lower())
    w.table.clearSelection(); w.table.selectRow(row("Servo_Fault"))       # the form shows the stored tag again
    w.descEdit.setText("Servo drive SD1 fault")
    check("D4 Update selected (the form shows the stored spelling)", w.tagEdit.text() == "Servo_Fault" and w.update_()
          and P.getAlarmTag(DB, "Servo_Fault")["description"] == "Servo drive SD1 fault"
          and P.getAlarmTag(DB, "Servo_Fault")["tag_name"] == "Servo_Fault")
    answers["ask"] = [(False, False)]
    check("D5 Delete selected, answered No -> kept", not w.delete() and P.getAlarmTag(DB, "Servo_Fault"))
    w.table.clearSelection(); w.table.selectRow(row("Servo_Fault"))
    answers["ask"] = [(True, False)]
    check("D6 Delete selected, answered Yes -> gone", w.delete() and not P.getAlarmTag(DB, "Servo_Fault"))
    told.clear()
    check("D7 Upload a bad file -> refused with the errors, nothing changed",
          w.upload(csvFile("bad_window.csv", "tag_name,sensor\nA,b\n")) is None and told and told[-1][2])
    answers["ask"] = [(True, True)]          # load, and remove the tags not in the file
    up = csvFile("window.csv", "tag_name,sensor,description\nAir_Low,PS2,Low air\nLight_Curtain,LC1,Light curtain broken\n")
    check("D8 Upload, Yes with 'remove the tags not in the file' -> 1 added, 1 updated, 3 removed; table reloaded",
          w.upload(up) == (1, 1, 3) and w.table.rowCount() == 2)
    answers["save"] = str(TMP / "saved.csv")
    check("D9 Download writes the defined tags", w.download() and "Light_Curtain,LC1" in open(answers["save"], encoding="utf-8-sig").read())
    w.close()

    # alarms for the view: two tags over the last few days, one 200 days ago, one 2 years ago
    for tag, days in (("Air_Low", 1), ("Air_Low", 3), ("Light_Curtain", 2), ("Light_Curtain", 200), ("Air_Low", 800)):
        P.insertAlarm(DB, tag, f"{tag} raised", now - dt.timedelta(days=days))
    v = FE.AlarmsViewWindow(user="op1", role="Operator", dbName=dbName)
    check("D10 View Alarms opens on the last 30 days, newest first",
          v.rangeCombo.currentText() == "Last 30 days" and v.fromDate.date() == QDate.currentDate().addDays(-30)
          and [a["raised_at"] for a in v.alarms] == sorted([a["raised_at"] for a in v.alarms], reverse=True)
          and v.table.rowCount() == len(v.alarms) == P.countAlarms(DB, start=today - dt.timedelta(days=30), end=today))
    v.setSelectedTags(["light_curtain"]); v.refresh()
    check("D11 one tag ticked -> only its alarms", {a["tag_name"] for a in v.alarms} == {"Light_Curtain"} and len(v.alarms) == 1)
    v._untickAll()
    v.rangeCombo.setCurrentIndex([n for n, _ in FE.RANGES].index("Last 6 months")); v.refresh()
    check("D12 Last 6 months: from = 6 months back (the 200-day alarm out)",
          v.fromDate.date() == QDate.currentDate().addMonths(-6) and not any(
              a["raised_at"] < now - dt.timedelta(days=190) for a in v.alarms))
    v.rangeCombo.setCurrentIndex([n for n, _ in FE.RANGES].index("Last year")); v.refresh()
    check("D13 Last year includes the 200-day alarm, not the 800-day one",
          any(abs((a["raised_at"] - (now - dt.timedelta(days=200))).total_seconds()) < 5 for a in v.alarms)
          and not any(a["raised_at"] < now - dt.timedelta(days=370) for a in v.alarms))
    v.fromDate.setDate(QDate.currentDate().addDays(-3))
    check("D14 a date typed -> 'Between dates'", v.rangeCombo.currentText() == "Between dates")
    v.toDate.setDate(QDate.currentDate().addDays(-1)); v.refresh()
    d3, d1 = today - dt.timedelta(days=3), today - dt.timedelta(days=1)
    expect = [a["alarm_id"] for a in P.getAlarms(DB, start=d3, end=d1, limit=None)]
    check("D15 between two dates (3 and 1 days back, whole days): the database's alarms of those days, the D ones in",
          [a["alarm_id"] for a in v.alarms] == expect and len(expect) >= 3
          and all(d3 <= a["raised_at"].date() <= d1 for a in v.alarms), str([(a['tag_name'], a['raised_at']) for a in v.alarms]))
    v.fromDate.setDate(QDate.currentDate().addDays(-1)); v.toDate.setDate(QDate.currentDate().addDays(-3)); v.refresh()
    check("D16 dates the wrong way round are swapped", [a["alarm_id"] for a in v.alarms] == expect)
    v.rangeCombo.setCurrentIndex([n for n, _ in FE.RANGES].index("Last 30 days")); v.refresh()
    chart = v.chartView.chart()
    cats = chart.axes()[0].categories() if chart.series() else []
    check("D17 frequency: table most first; chart bars = rows, the first row on top",
          [n for _, _, n in v.frequency] == sorted([n for _, _, n in v.frequency], reverse=True)
          and len(cats) == len(v.frequency) and cats[-1].startswith(v.frequency[0][0]), str((v.frequency, cats)))
    v.orderCombo.setCurrentIndex(1)
    check("D18 fewest first", [n for _, _, n in v.frequency] == sorted(n for _, _, n in v.frequency))
    P.insertAlarmTag(DB, "Never_Tag", "N1", "Never raised", "dryrun"); v.loadTags(); v.refreshFrequency()
    n0 = len(v.frequency); v.zeroBox.setChecked(True)
    check("D19 tags with no alarms shown on request", len(v.frequency) > n0 and v.frequency[0][2] == 0, str(v.frequency))
    answers["save"] = str(TMP / "alarms.csv")
    with_rows = v.export() and list(csv.reader(open(answers["save"], encoding="utf-8-sig")))
    check("D20 export: a header and one line per listed alarm", with_rows and len(with_rows) == len(v.alarms) + 1
          and with_rows[0][0] == "raised_at")
    told.clear()
    check("D21 Operator: delete button disabled, deleteOld refused", not v.deleteOldButton.isEnabled() and v.deleteOld() == 0
          and P.countAlarmsOlderThanOneYear(DB) == 1)
    v.close()
    s = FE.AlarmsViewWindow(user="sup1", role="Supervisor", dbName=dbName)
    from Configuration import CosThetaConfigurator
    answers["password"] = "wrong"
    check("D22 Supervisor: button enabled; wrong password -> nothing deleted",
          s.deleteOldButton.isEnabled() and s.deleteOld() == 0 and P.countAlarmsOlderThanOneYear(DB) == 1)
    answers["password"] = CosThetaConfigurator.getInstance().getMachineSettingsPassword()
    answers["ask"] = [(False, False)]
    check("D23 right password, answered No -> nothing deleted", s.deleteOld() == 0 and P.countAlarmsOlderThanOneYear(DB) == 1)
    kept = P.countAlarms(DB) - 1
    answers["ask"] = [(True, False)]
    check("D24 right password, Yes -> only the alarm older than a year deleted",
          s.deleteOld() == 1 and P.countAlarmsOlderThanOneYear(DB) == 0 and P.countAlarms(DB) == kept)
    answers["password"] = None
    check("D25 nothing older than a year -> told so, no password asked", s.deleteOld() == 0)
    s.close()

    # ================================================================================================ E. notice
    print("\n=== E. The latest PLC alarm flashing on the main screen ===", flush=True)
    import redis, time
    from utils import RedisUtils as RU
    r = redis.Redis("localhost", 6379)
    for name in RU.FRONTEND_NOTICE_ORDER:
        r.delete(f"{RU.FRONTEND_NOTICE_PREFIX}{name}")
    RU.setFrontendNotice(r, "abort", "Cycle aborted: dry run", 30)
    RU.setFrontendNotice(r, "settings", "Machine settings not updated: previous settings used", 30)
    check("E1 an alarm shown: 'PLC alarm: <text> (<tag>)', second after an abort, before the other notices",
          RU.showPlcAlarmOnFrontend(r, "Air_Low", "Low air pressure", 5)
          and RU.readFrontendNotices(r) == ["Cycle aborted: dry run", "PLC alarm: Low air pressure (Air_Low)",
                                           "Machine settings not updated: previous settings used"], str(RU.readFrontendNotices(r)))
    RU.showPlcAlarmOnFrontend(r, "Door_Open", "Guard door open (front)", 1)
    check("E2 a newer alarm replaces it (the latest raised is the one shown)",
          RU.readFrontendNotices(r)[1] == "PLC alarm: Guard door open (front) (Door_Open)")
    time.sleep(1.3)
    check("E3 not renewed -> gone after its expiry", not any(n.startswith("PLC alarm") for n in RU.readFrontendNotices(r)))
    RU.showPlcAlarmOnFrontend(r, "Air_Low", "Low air pressure", 30); RU.clearPlcAlarmOnFrontend(r)
    check("E4 cleared -> gone, the other notices kept", RU.readFrontendNotices(r) == ["Cycle aborted: dry run",
          "Machine settings not updated: previous settings used"], str(RU.readFrontendNotices(r)))
    import frontend.FrontendI18n as I18N
    from frontend.FrontendNotices import translateNotice
    I18N.setLanguage("kn", save=False)
    shown = translateNotice("PLC alarm: Guard door open (front) (Door_Open)")
    I18N.setLanguage("en", save=False)
    check("E5 in Kannada: the prefix translated, the alarm's text (with its own brackets) and tag as given",
          shown.endswith(": Guard door open (front) (Door_Open)") and not shown.startswith("PLC alarm"), shown)
    for name in RU.FRONTEND_NOTICE_ORDER:
        r.delete(f"{RU.FRONTEND_NOTICE_PREFIX}{name}")
finally:
    conn.close()
    admin.cursor().execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
    admin.close()

failed = [n for n, ok in results if not ok]
print(f"\nRESULT {len(results) - len(failed)}/{len(results)} checks passed" + (f"; FAILED: {failed}" if failed else ""), flush=True)
os._exit(1 if failed else 0)
