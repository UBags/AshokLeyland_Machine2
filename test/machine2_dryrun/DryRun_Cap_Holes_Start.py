"""
DryRun_Cap_Holes_Start - the cap check's step 0 and the silver cap's verdict of CHANGES 362 (Uddi 2026-12-04), with stand-ins
(no models, no pictures, no Redis):
  S1 vision.cap.holes.centre.source = hubcheck, this cycle's hub-check centre given: the hole finder is asked with
     centreSource "hubcheck" and cuts its wide annulus round that centre - FindHubHoles' pass 1 over the picture is not run;
  S2 hubcheck without a hub-check centre: a warning, pass 1 over the picture first;
  S2b hubcheck, no centre passed but FindHubHoles.hubCentreProvider set (the camera server's ImageProcessor.hubCentre; the
     dry runs' "Hub picture..."): that centre, no pass 1, no warning;
  S3 source picture: the finder asked with "picture";
  S4 a DOST part whose hub holes are not found: checkCap NOT OK at once, no seating run, the reason in the summary line;
  S5 a DOSTPLUS part whose hub holes are not found: no early NOT OK (steps 1 - 3 go on, as before);
  V1 - V7 CapAnnulus.verdict: the rule of the study window (stage 1 only, islands off, w_opp_max 15, p90 55, width_max 65,
     width_min / mean 0.70), width.min.mode px / off, islands.check, stage2.check, the rule before 362 reproduced by its
     properties.
Run from the project root:   python test/machine2_dryrun/DryRun_Cap_Holes_Start.py
"""
import os
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ.setdefault("COSTHETA_PLC_VENDOR", "siemens" if HERE.name.startswith("machine2") else "allenbradley")

import numpy as np

import camera.CheckCap as CheckCapModule
from camera.CheckCap import CheckCap
from camera.FindHubHoles import FindHubHoles
from camera import CapAnnulus

QR = {"DOST": "7204838$400112VA1D$11770$09.03.2025$C5211701$MEK$40cR4-B$1$SPDL ASSY-KNULH$SNPL-MAT$",
      "DOSTPLUS": "8201206$400112VA1C$22881$15.10.2026$C5211702$MEK$40cR4-B$1$SPDL ASSY-KNULH$SNPL-MAT$"}
results = []
logLines = []
CheckCapModule.logBoth = lambda level, src, msg, t=None: logLines.append((level, msg))


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + ("" if ok else f"   [{detail}]"), flush=True)


def main() -> int:
    picture = np.zeros((720, 1280, 3), np.uint8)
    hubCentre = dict(cx=650.0, cy=330.0, count=4, kind="holes")
    saved = (CheckCap.CENTRE_SOURCE, CheckCap.HOLES_CENTRE_SOURCE, FindHubHoles.METHOD)
    CheckCap.CENTRE_SOURCE = "holes"
    FindHubHoles.METHOD = "sam"

    # S1 - S3: what the finder is asked, and where it cuts its annulus
    calls = []
    originalWide, originalPass1 = FindHubHoles._holesInWideAnnulus, FindHubHoles._centreFromPicture
    FindHubHoles._holesInWideAnnulus = staticmethod(lambda rgb, model, centre, refine=False:
                                                    calls.append(("wide", tuple(centre))) or dict(found=False, count=4, reason="stand-in"))
    FindHubHoles._centreFromPicture = staticmethod(lambda img, model: calls.append(("pass1",)) or dict(found=False, reason="stand-in"))
    try:
        FindHubHoles._cache.clear()
        CheckCap.HOLES_CENTRE_SOURCE = "hubcheck"
        calls.clear(); logLines.clear()
        holes = CheckCap.findCapHoles(picture, QR["DOST"], hubCentre)
        check("S1 hubcheck with this cycle's hub-check centre: the annulus round it, no pass 1 over the picture",
              calls == [("wide", (650.0, 330.0))] and "hub check" in str(holes.get("seedFrom")), f"{calls} {holes.get('seedFrom')}")
        FindHubHoles._cache.clear()
        calls.clear(); logLines.clear()
        CheckCap.findCapHoles(picture, QR["DOST"], None)
        warned = any(level == "logWarning" and "no hub centre" in msg for level, msg in logLines)
        check("S2 hubcheck without a hub-check centre: warning, pass 1 over the picture", warned and calls[:1] == [("pass1",)],
              f"{calls} {logLines}")
        FindHubHoles._cache.clear()
        calls.clear(); logLines.clear()
        provider = FindHubHoles.hubCentreProvider
        FindHubHoles.hubCentreProvider = staticmethod(lambda: dict(cx=655.0, cy=335.0, count=5, kind="bolts"))
        try:
            CheckCap.findCapHoles(picture, QR["DOST"], None)
        finally:
            FindHubHoles.hubCentreProvider = provider
        check("S2b hubcheck, centre from hubCentreProvider: the annulus round it, no pass 1, no warning",
              calls == [("wide", (655.0, 335.0))] and not any(level == "logWarning" for level, _ in logLines),
              f"{calls} {logLines}")
        FindHubHoles._cache.clear()
        CheckCap.HOLES_CENTRE_SOURCE = "picture"
        calls.clear(); logLines.clear()
        CheckCap.findCapHoles(picture, QR["DOST"], hubCentre)
        check("S3 picture: pass 1 over the picture first", calls[:1] == [("pass1",)], f"{calls}")
    finally:
        FindHubHoles._holesInWideAnnulus, FindHubHoles._centreFromPicture = originalWide, originalPass1
        FindHubHoles._cache.clear()

    # S4 / S5: holes not found
    seatingRuns = []
    realSeating, realSeatingCheck = CheckCap.checkSeating, CheckCap.SEATING_CHECK
    CheckCap.checkSeating = staticmethod(lambda *a, **k: seatingRuns.append(1) or dict(seated=True, reason="stand-in"))
    CheckCap.SEATING_CHECK = True
    method = CheckCap.SEATING_SILVER_METHOD
    CheckCap.SEATING_SILVER_METHOD = "annulus"
    try:
        missing = dict(found=False, count=4, reason="stand-in: not found")
        earlier = {k: picture.copy() for k in ("hubAndBottomBearingPicture", "topBearingPicture", "nutAndPlateWasherPicture")}
        logLines.clear()
        _, ok = CheckCap.checkCap(picture, earlier, QR["DOST"], runSeating=True, hubCentre=hubCentre, hubHoles=missing)
        early = any("holes not found" in msg and "NOT OK" in msg for _, msg in logLines)
        noStep1 = not any("cap found" in msg or "no cap found" in msg for _, msg in logLines)
        check("S4 DOST, holes not found: NOT OK at once (no steps 1 - 3, no seating run)", not ok and early and noStep1
              and not seatingRuns, f"ok={ok} {logLines}")
        logLines.clear()
        _, ok = CheckCap.checkCap(picture, earlier, QR["DOSTPLUS"], runSeating=True, hubCentre=hubCentre,
                                  hubHoles=dict(missing, count=5))
        check("S5 DOSTPLUS, holes not found: no early NOT OK (steps 1 - 3 run, as before)",
              any("no cap found" in msg or "cap found" in msg for _, msg in logLines)
              and not any("the silver cap's seating needs them" in msg for _, msg in logLines), f"{logLines}")
    finally:
        CheckCap.checkSeating, CheckCap.SEATING_CHECK = realSeating, realSeatingCheck
        CheckCap.SEATING_SILVER_METHOD = method
        CheckCap.CENTRE_SOURCE, CheckCap.HOLES_CENTRE_SOURCE, FindHubHoles.METHOD = saved

    # V1 - V7: the verdict
    C = CapAnnulus
    rule = {k: getattr(C, k) for k in ("ISLANDS_CHECK", "NOT_OK_OPPOSITE", "NOT_OK_WIDTH_P90", "NOT_OK_WIDTH_MAX",
                                       "WIDTH_MIN_MODE", "NOT_OK_WIDTH_MIN", "NOT_OK_WIDTH_MIN_REL", "STAGE2")}
    print("rule in the properties:", C.ruleText())
    base = dict(found=True, offset=2.0, score=12.5, islands=600, oppositeMax=13.0, widthP90=47.0, widthMax=49.0,
                widthMin=27.0, widthMean=36.0, widthMinRel=27.0 / 36.0, inlierShare=0.55, widthSd=4.0)
    try:
        for k, v in dict(ISLANDS_CHECK=False, NOT_OK_OPPOSITE=15.0, NOT_OK_WIDTH_P90=55.0, NOT_OK_WIDTH_MAX=65.0,
                         WIDTH_MIN_MODE="rel", NOT_OK_WIDTH_MIN=28.0, NOT_OK_WIDTH_MIN_REL=0.70, STAGE2=False).items():
            setattr(C, k, v)
        ok, why = C.verdict(base)
        check("V1 the window's rule: a seated ring (min / mean 0.75, islands 600, width_min 27 px) OK", ok, why)
        ok, why = C.verdict(dict(base, oppositeMax=15.5))
        check("V2 w_opp_max 15.5 > 15 -> NOT OK", not ok and "w_opp_max" in why, why)
        ok, why = C.verdict(dict(base, widthMin=24.0, widthMinRel=24.0 / 38.5))
        check("V3 width_min / mean 0.62 < 0.70 -> NOT OK", not ok and "width_min / mean" in why, why)
        C.WIDTH_MIN_MODE = "px"
        ok1, why1 = C.verdict(base)
        C.WIDTH_MIN_MODE = "off"
        ok2, why2 = C.verdict(base)
        check("V4 width.min.mode px: 27 < 28 NOT OK; off: OK", (not ok1) and "width_min 27" in why1 and ok2, f"{why1} | {why2}")
        C.WIDTH_MIN_MODE = "rel"
        C.ISLANDS_CHECK = True
        ok, why = C.verdict(base)
        check("V5 islands.check: islands 600 > 450 -> NOT OK", not ok and "islands" in why, why)
        C.ISLANDS_CHECK = False
        C.STAGE2 = True
        ok, why = C.verdict(base)
        check("V6 stage2.check: no stage-2 value good (inlier 0.55, sd 4.0, w_opp 13, p90 47, max 49) -> NOT OK",
              not ok and "stage 3" in why, why)
        for k, v in dict(ISLANDS_CHECK=True, NOT_OK_OPPOSITE=17.0, NOT_OK_WIDTH_P90=50.0, NOT_OK_WIDTH_MAX=52.0,
                         WIDTH_MIN_MODE="off", STAGE2=True).items():
            setattr(C, k, v)
        cases = [(dict(base, islands=150), True), (dict(base, oppositeMax=16.0, islands=150), True),
                 (dict(base, widthP90=51.0), False), (base, False), (dict(base, islands=300, widthSd=3.0), True)]
        got = [C.verdict(v)[0] for v, _ in cases]
        check("V7 the rule before 362 by its properties (islands on, 17 / 50 / 52, width_min off, stage 2 on)",
              got == [e for _, e in cases], f"{got}")
    finally:
        for k, v in rule.items():
            setattr(C, k, v)
    print(f"RESULT {sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
