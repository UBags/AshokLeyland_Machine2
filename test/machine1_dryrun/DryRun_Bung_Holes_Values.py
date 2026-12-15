"""
DryRun_Bung_Holes_Values - DOSTPLUS's bung seating values per its bung's hole count (CHANGES 502): the face prompt, the
reference oval and the hub-centre outside limit each have a 2-hole and a 4-hole value
(vision.<vendor>.dostplus.bung.<2|4>.seating.face.prompt / .seating.reference.oval / .hubcentre.outside.max); the one of
DOSTPLUS.NoOfHolesInBung is used. Synthetic; no MobileSAM, YOLO, Redis, camera or PLC.
  H1 the properties hold both values for this machine; the 2-hole ones are the values before 502
  H2 the count as in the properties (2): the plain names hold the 2-hole values; DOSTPLUS's face prompt is the
     hole-pattern centre
  H3 DOSTPLUS.NoOfHolesInBung=4: useModel points the plain names at the 4-hole values; the face prompt follows
     (points on Machine 2); DOST's values unchanged
  H4 a count missing or other than 2 / 4 -> the 2-hole values
  H5 the knuckle frame places both ovals; the plain name is the placed oval of the count (2 and 4); no frame -> the
     properties values
Run from the project root:   python test/machine1_dryrun/DryRun_Bung_Holes_Values.py
"""
import math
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
import camera.BungSegmenter as BS                                                        # noqa: E402
import camera.VisionFrame as VF                                                          # noqa: E402

results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}   {detail}", flush=True)


def prop(rest):
    return CosThetaConfigurator.getVisionValue(f"vision.{rest}", default=None)    # vision.<vendor>.<rest>


def plain():
    return (BS.SEATING_FACE_PROMPT_DOSTPLUS, tuple(BS.SEATING_REFERENCE_OVAL_DOSTPLUS), BS.DOSTPLUS_HUBCENTRE_OUTSIDE_MAX)


def values(n):
    return (getattr(BS, f"SEATING_FACE_PROMPT_DOSTPLUS_{n}"), tuple(getattr(BS, f"SEATING_REFERENCE_OVAL_DOSTPLUS_{n}")),
            getattr(BS, f"DOSTPLUS_HUBCENTRE_OUTSIDE_MAX_{n}"))


def promptCount(model):
    components = [((600.0, 340.0), np.zeros((4, 4), np.uint8)), ((680.0, 340.0), np.zeros((4, 4), np.uint8))]
    points, _ = BS.face_prompt_points((640.0, 340.0), components, model)
    return len(points)


def main() -> int:
    machine2 = os.environ["COSTHETA_PLC_VENDOR"] == "siemens"
    real = CosThetaConfigurator.getNoOfHolesInBung

    # H1
    keys = [f"dostplus.bung.{n}.{k}" for n in (2, 4) for k in ("seating.face.prompt", "seating.reference.oval",
                                                                  "hubcentre.outside.max")]
    missing = [k for k in keys if prop(k) in (None, "")]
    before = ("centre", "227,225,0" if machine2 else "232,230,0", "0.14")
    two = tuple(str(prop(f"dostplus.bung.2.{k}")).replace(" ", "") for k in
                ("seating.face.prompt", "seating.reference.oval", "hubcentre.outside.max"))
    old = [k for k in ("seating.face.prompt", "seating.reference.oval", "hubcentre.outside.max")
           if prop(f"dostplus.bung.{k}") not in (None, "")]
    check("H1 the six keys present, the 2-hole values as before 502, the old keys gone", not missing and two == before
          and not old, f"missing {missing}, 2-hole {two}, old keys {old}")

    try:
        # H2
        CosThetaConfigurator.getNoOfHolesInBung = classmethod(lambda cls, m: 2 if m == "DOSTPLUS" else real(m))
        BS.useModel("DOSTPLUS")
        check("H2 count 2: the plain names = the 2-hole values, face prompt one point (the centre)",
              plain() == values(2) and BS.DOSTPLUS_BUNG_HOLES == 2 and promptCount("DOSTPLUS") == 1,
              f"{plain()}, prompt points {promptCount('DOSTPLUS')}")

        # H3
        dostBefore = (BS.SEATING_FACE_PROMPT_DOST, tuple(BS.SEATING_REFERENCE_OVAL_DOST))
        CosThetaConfigurator.getNoOfHolesInBung = classmethod(lambda cls, m: 4 if m == "DOSTPLUS" else real(m))
        BS.useModel("DOSTPLUS")
        n = promptCount("DOSTPLUS")
        BS.useModel("DOST")
        check("H3 count 4: the 4-hole values, the face prompt follows (Machine 2: points), DOST unchanged",
              plain() == values(4) and BS.DOSTPLUS_BUNG_HOLES == 4
              and (n > 1) == (str(values(4)[0]).lower() == "points") and (n > 1) == machine2
              and (BS.SEATING_FACE_PROMPT_DOST, tuple(BS.SEATING_REFERENCE_OVAL_DOST)) == dostBefore,
              f"{plain()}, prompt points {n}")

        # H4
        ok = True
        for count in (None, 3, 5):
            CosThetaConfigurator.getNoOfHolesInBung = classmethod(lambda cls, m, c=count: c if m == "DOSTPLUS" else real(m))
            BS.useModel("DOSTPLUS")
            ok = ok and plain() == values(2) and BS.DOSTPLUS_BUNG_HOLES == 2
        check("H4 count missing / 3 / 5 -> the 2-hole values", ok)

        # H5
        nom = VF.nominalPins()[("DOSTPLUS", "LHS")]
        (mx, my), d, a = nom["pin_mid"], nom["distance"] * 1.05, math.radians(nom["angle"] + 3.0)
        pins = ((mx - d / 2 * math.cos(a), my - d / 2 * math.sin(a)), (mx + d / 2 * math.cos(a), my + d / 2 * math.sin(a)))
        frame = VF.buildFrame("DOSTPLUS", "LHS", pins, None)
        placed = {}
        for count in (2, 4):
            CosThetaConfigurator.getNoOfHolesInBung = classmethod(lambda cls, m, c=count: c if m == "DOSTPLUS" else real(m))
            VF.applyToChecks(frame)
            raw = tuple(float(x) for x in str(prop(f"dostplus.bung.{count}.seating.reference.oval")).split(","))
            placed[count] = (tuple(BS.SEATING_REFERENCE_OVAL_DOSTPLUS), tuple(VF.placeOval(frame, raw)))
        CosThetaConfigurator.getNoOfHolesInBung = real
        VF.applyToChecks(None)
        unplaced = tuple(BS.SEATING_REFERENCE_OVAL_DOSTPLUS)
        rawNow = tuple(float(x) for x in str(prop(f"dostplus.bung.{BS.DOSTPLUS_BUNG_HOLES}.seating.reference.oval")).split(","))
        check("H5 the frame places the oval of the count (2 and 4); no frame -> the properties value",
              frame is not None and all(np.allclose(p, q) for p, q in placed.values())
              and not np.allclose(placed[2][0], placed[4][0]) and np.allclose(unplaced, rawNow),
              f"placed 2 {tuple(round(x, 1) for x in placed[2][0])}, 4 {tuple(round(x, 1) for x in placed[4][0])}, "
              f"no frame {unplaced}")
    finally:
        CosThetaConfigurator.getNoOfHolesInBung = real
        BS.useDostplusBungHoles()

    print(f"\nRESULT {sum(results)}/{len(results)} checks passed", flush=True)
    return 0 if all(results) else 1


if __name__ == "__main__":
    code = main()
    os._exit(code)
