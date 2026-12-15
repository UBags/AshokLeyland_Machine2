"""
DryRun_Cap_Colour - the cap colour per model (CHANGES 493): <MODEL>.CapColour = silver | brass, and the cap check's values
per model and colour (vision.<vendor>.<model>.cap.<silver|brass>.*). Synthetic pictures; no MobileSAM, YOLO, Redis,
camera or PLC.
  K1 the properties: DOST.CapColour=silver, DOSTPLUS.CapColour=brass; missing / not silver or brass -> the model's default
  K2 capValues(model, colour) = this machine's vision.<vendor>.<model>.cap.<colour>.* values; the model's own colour by
     default; the names before 493 (DOST / DOSTPLUS) taken as silver / brass
  K3 the check unchanged with the default colours: a silver cap on DOST OK, a brass cap on DOSTPLUS OK, each on the other
     model NOT OK (wrong cap); no cap NOT OK
  K4 DOSTPLUS.CapColour=silver: a silver cap on DOSTPLUS OK, judged with DOSTPLUS's silver values (radius, R-B,
     brightening); a brass cap on DOSTPLUS NOT OK (wrong cap); DOST unchanged
  K5 the seating step follows the colour: DOSTPLUS silver -> the silver seating (annulus) on DOSTPLUS's hub, the hub's
     holes required; DOSTPLUS brass -> the brass seating, holes not required
  K6 the circles follow the model's offset for the colour (capCentres)
Run from the project root:   python test/machine2_dryrun/DryRun_Cap_Colour.py
"""
import os
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
os.environ["COSTHETA_PLC_VENDOR"] = "siemens" if HERE.name.startswith("machine2") else "allenbradley"

import numpy as np                                                                       # noqa: E402
from Configuration import CosThetaConfigurator                                          # noqa: E402
from camera.CheckCap import CheckCap                                                     # noqa: E402
from camera.VisionConfig import machinePrefix                                            # noqa: E402

QR = {"DOST": "7204838$400112VA1D$11770$09.03.2025$C5211701$MEK$40cR4-B$1$SPDL ASSY-KNULH$SNPL-MAT$",
      "DOSTPLUS": "8201206$400112VA1C$22881$15.10.2026$C5211702$MEK$40cR4-B$1$SPDL ASSY-KNULH$SNPL-MAT$"}
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"   [{detail}]" if detail else ""), flush=True)


def prop(key):
    return CosThetaConfigurator.getValue(key=key, default=None)


def picture(colour):
    """A 720 x 1280 picture: dark background, a disc of the cap's colour (BGR) round CENTER (no disc for None)."""
    img = np.full((720, 1280, 3), 20, np.uint8)
    if colour is not None:
        import cv2
        bgr = (210, 200, 195) if colour == "silver" else (40, 150, 200)   # silver: R-B -15
        cv2.circle(img, tuple(int(v) for v in CheckCap.CENTER), 130, bgr, -1)
    return img


def run(model, colour):
    base = np.full((720, 1280, 3), 20, np.uint8)
    from utils.RedisUtils import (hubAndBottomBearingPictureKeyString, topBearingPictureKeyString,
                                  nutAndPlateWasherPictureKeyString)
    pictures = {hubAndBottomBearingPictureKeyString: base, topBearingPictureKeyString: base,
                nutAndPlateWasherPictureKeyString: base}
    _, ok = CheckCap.checkCap(picture(colour), pictures, QR[model], runSeating=False)
    return ok


def main() -> int:
    vendor = machinePrefix().rstrip(".")
    real = CosThetaConfigurator.getCapColour
    # K1
    check("K1 DOST.CapColour=silver, DOSTPLUS.CapColour=brass in the properties",
          str(prop("DOST.CapColour")).strip() == "silver" and str(prop("DOSTPLUS.CapColour")).strip() == "brass")
    check("K1 getCapColour: DOST silver, DOSTPLUS brass",
          real("DOST") == "silver" and real("DOSTPLUS") == "brass", f"{real('DOST')}, {real('DOSTPLUS')}")
    realGet = CosThetaConfigurator.getValue
    try:
        CosThetaConfigurator.getValue = classmethod(lambda cls, key, default=None: "" if key.endswith("CapColour")
                                                    else realGet(key=key, default=default))
        missing = (real("DOST"), real("DOSTPLUS"))
        CosThetaConfigurator.getValue = classmethod(lambda cls, key, default=None: "gold" if key.endswith("CapColour")
                                                    else realGet(key=key, default=default))
        bad = (real("DOST"), real("DOSTPLUS"))
    finally:
        CosThetaConfigurator.getValue = realGet
    check("K1 missing / not silver or brass -> DOST silver, DOSTPLUS brass", missing == bad == ("silver", "brass"),
          f"missing {missing}, gold {bad}")

    # K2
    ok = True
    for model in ("DOST", "DOSTPLUS"):
        for colour in ("silver", "brass"):
            v = CheckCap.capValues(model, colour)
            p = f"vision.{vendor}.{model.lower()}.cap.{colour}."
            ok &= float(v["radius"]) == float(prop(p + "radius")) and float(v["rb"]) == float(prop(p + "rb.threshold"))
            ok &= tuple(float(x) for x in v["deltas"]) == tuple(float(prop(p + f"delta.threshold.{k}"))
                                                                for k in ("hub", "top", "nut"))
            ok &= (float(v["seating"][0]), float(v["seating"][1])) == (float(prop(p + "seating.radius.min")),
                                                                       float(prop(p + "seating.radius.max")))
            ok &= tuple(float(x) for x in v["offset"]) == tuple(float(x) for x in
                                                                str(prop(p + "seating.hub.distance.offset.cap")).split(","))
    check("K2 capValues = vision.<vendor>.<model>.cap.<colour>.* for the 4 model / colour pairs", ok)
    check("K2 own colour by default; DOST / DOSTPLUS taken as silver / brass",
          CheckCap.capValues("DOSTPLUS") == CheckCap.capValues("DOSTPLUS", "brass") == CheckCap.capValues("DOSTPLUS", "DOSTPLUS")
          and CheckCap.capValues("DOST") == CheckCap.capValues("DOST", "silver") == CheckCap.capValues("DOST", "DOST"))

    savedSource = CheckCap.CENTRE_SOURCE
    CheckCap.CENTRE_SOURCE = "fixed"                    # circles on vision.cap.center: no hole search (no YOLO here)
    try:
        # K3
        k3 = dict(dostSilver=run("DOST", "silver"), plusBrass=run("DOSTPLUS", "brass"),
                  dostBrass=run("DOST", "brass"), plusSilver=run("DOSTPLUS", "silver"),
                  dostNone=run("DOST", None), plusNone=run("DOSTPLUS", None))
        check("K3 default colours: silver on DOST OK, brass on DOSTPLUS OK",
              k3["dostSilver"] and k3["plusBrass"], str(k3))
        check("K3 default colours: brass on DOST, silver on DOSTPLUS, no cap -> NOT OK",
              not (k3["dostBrass"] or k3["plusSilver"] or k3["dostNone"] or k3["plusNone"]))

        # K4
        CosThetaConfigurator.getCapColour = classmethod(lambda cls, model: "silver")
        seen = []
        realValues = CheckCap.capValues
        CheckCap.capValues = staticmethod(lambda model, colour=None: (seen.append((model, CheckCap._colourOf(colour)
                                                                                         or "silver")),
                                                                      realValues(model, colour))[1])
        k4 = dict(plusSilver=run("DOSTPLUS", "silver"), plusBrass=run("DOSTPLUS", "brass"))
        plusSeen = sorted(set(seen))
        CheckCap.capValues = staticmethod(realValues)
        k4["dostSilver"] = run("DOST", "silver")
        check("K4 DOSTPLUS.CapColour=silver: silver cap on DOSTPLUS OK, brass cap NOT OK, DOST still OK",
              k4["plusSilver"] and not k4["plusBrass"] and k4["dostSilver"], str(k4))
        check("K4 judged with DOSTPLUS's values (silver and brass), never DOST's, on a DOSTPLUS part",
              ("DOSTPLUS", "silver") in plusSeen and all(m == "DOSTPLUS" for m, _ in plusSeen), f"{plusSeen}")

        # K5
        calls = []
        realAnnulus, realColour = CheckCap.silverSeatingByAnnulus, CheckCap._seatingByColour
        CheckCap.silverSeatingByAnnulus = staticmethod(lambda img, hub=None, holes=None, model="DOST":
                                                       calls.append(("annulus", model)) or dict(seated=True, reason=""))
        CheckCap._seatingByColour = staticmethod(lambda img, colour, hubImage=None, centre=None, model=None:
                                                 calls.append(("colour", colour, model)) or dict(seated=True, reason=""))
        savedDistance = CheckCap.SEATING_HUB_DISTANCE_CHECK
        CheckCap.SEATING_HUB_DISTANCE_CHECK = False
        img = picture("silver")
        CheckCap.checkSeating(img, "silver", None, None, None, None, "DOSTPLUS")
        CheckCap.checkSeating(img, "brass", None, None, None, None, "DOSTPLUS")
        CheckCap.checkSeating(img, "DOST")                                       # the names before 493
        CheckCap.silverSeatingByAnnulus, CheckCap._seatingByColour = realAnnulus, realColour
        CheckCap.SEATING_HUB_DISTANCE_CHECK = savedDistance
        method = str(CheckCap.SEATING_SILVER_METHOD).strip().lower()
        expected = ([("annulus", "DOSTPLUS")] if method == "annulus" else [("colour", "silver", "DOSTPLUS")]) + \
                   [("colour", "brass", "DOSTPLUS")] + \
                   ([("annulus", "DOST")] if method == "annulus" else [("colour", "silver", "DOST")])
        check("K5 seating by colour: DOSTPLUS silver -> silver seating on DOSTPLUS, brass -> brass seating; 'DOST' = silver",
              calls == expected, str(calls))
        savedCheck = CheckCap.SEATING_CHECK
        CheckCap.SEATING_CHECK = True
        silverNeeds = CheckCap._holesRequired("DOSTPLUS")
        CosThetaConfigurator.getCapColour = real
        brassNeeds = CheckCap._holesRequired("DOSTPLUS")
        CheckCap.SEATING_CHECK = savedCheck
        check("K5 the hub's holes required for DOSTPLUS silver (annulus), not for brass",
              silverNeeds == (method == "annulus") and not brassNeeds, f"silver {silverNeeds}, brass {brassNeeds}")
    finally:
        CosThetaConfigurator.getCapColour = real
        CheckCap.CENTRE_SOURCE = savedSource

    # K6
    holes = dict(found=True, cx=640.0, cy=340.0, radius=148.5)
    s0, b0, _ = CheckCap.capCentres(holes)
    sP, bP, _ = CheckCap.capCentres(holes, "DOSTPLUS")
    sD, bD, _ = CheckCap.capCentres(holes, "DOST")
    off = lambda m, c: tuple(float(x) for x in CheckCap.capValues(m, c)["offset"])
    check("K6 capCentres: H + the model's offset per colour; no model = DOST's silver and DOSTPLUS's brass (before 493)",
          sP == (640.0 + off("DOSTPLUS", "silver")[0], 340.0 + off("DOSTPLUS", "silver")[1])
          and bD == (640.0 + off("DOST", "brass")[0], 340.0 + off("DOST", "brass")[1])
          and s0 == sD and b0 == bP, f"DOSTPLUS silver {sP}, DOST brass {bD}")

    print(f"\nRESULT {sum(results)}/{len(results)} checks passed", flush=True)
    return 0 if all(results) else 1


if __name__ == "__main__":
    code = main()
    os._exit(code)
