"""
Study_Bung_Annulus - STUDY (CHANGES 363, Uddi 2026-12-04): the annulus between the bung and the hub's holes on a folder of
bung pictures, as the silver cap's (see _bung_annulus.py for the steps and the values). Console; the same study is in
DryRun_Bung_Check_UI.py ("Annulus study" box).

Pictures: the folder itself and its subfolders OK / NOT_OK (or GOOD / BAD - they give the labels). Per picture one
"BUNGANNULUS" line (every value, key=value) and, unless --no-check, production's verdict (CheckBung, state 24, or
CheckNoCapBung with --state 13) beside it; at the end the "BUNG ANNULUS SUMMARY" (each value's OK / NOT OK range, a limit
midway where they separate) and a csv in <folder>/bung_results/bung_annulus_<date-time>.csv. --save writes the pictures
with the outlines (annulus edges and inner ellipse magenta, no text) there.

Run from the project root:
    python test/machine2_dryrun/Study_Bung_Annulus.py <folder> [--model DOST|DOSTPLUS|name] [--gamma 1.0]
           [--state 24|13] [--no-check] [--save] [--hub-image <hub picture>] [--holes morphology] [--sam <weights>]
--model name (default): DOSTPLUS when the file name holds it, else DOST. --holes morphology / --sam: the sandbox (no YOLO).
"""
import argparse
import os
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
os.chdir(ROOT)
os.environ.setdefault("COSTHETA_PLC_VENDOR", "siemens" if HERE.name.startswith("machine2") else "allenbradley")

import cv2

QR = {"DOST": "7204838$400112VA1D$11770$09.03.2025$C5211701$MEK$40cR4-B$1$SPDL ASSY-KNULH$SNPL-MAT$",
      "DOSTPLUS": "8201206$400112VA1C$22881$15.10.2026$C5211702$MEK$40cR4-B$1$SPDL ASSY-KNULH$SNPL-MAT$"}
EXTENSIONS = (".jpg", ".jpeg", ".png", ".bmp")


def pictures(folder: pathlib.Path) -> list:
    from _bung_hubcentre_study import OK_FOLDERS, NOT_OK_FOLDERS
    files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS]
    for sub in folder.iterdir():
        if sub.is_dir() and sub.name.strip().lower() in OK_FOLDERS + NOT_OK_FOLDERS:
            files += [p for p in sub.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS]
    return sorted(files)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--model", default="name", choices=["DOST", "DOSTPLUS", "name"])
    ap.add_argument("--gamma", type=float, default=None)
    ap.add_argument("--state", default="24", choices=["24", "13"])
    ap.add_argument("--no-check", action="store_true")
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--hub-image", default=None)
    ap.add_argument("--holes", default=None, choices=["morphology"])
    ap.add_argument("--sam", default=None)
    args = ap.parse_args()
    from _hub_holes_option import applyHolesOption, installHubPictureOption
    applyHolesOption(args.holes)
    installHubPictureOption()                      # --hub-image: its hub check's centre for the hole finder
    import _bung_annulus as BA
    from _bung_hubcentre_study import labelOf
    from camera.CheckCap import CheckCap
    if args.sam:
        import torch
        from mobile_sam import sam_model_registry
        load = torch.load
        torch.load = lambda f, *a, **k: load(f, *a, **{**k, "weights_only": False})
        model = sam_model_registry["vit_t"](checkpoint=args.sam).to("cuda" if torch.cuda.is_available() else "cpu").eval()
        CheckCap.samModelProvider = staticmethod(lambda: model)
    predictor = CheckCap._sam_predictor()
    check = None
    if not args.no_check:
        if args.state == "24":
            from camera.CheckBung import CheckBung
            check = CheckBung.checkCapPressBung
        else:
            from camera.CheckNoCapBung import CheckNoCapBung
            check = CheckNoCapBung.checkComponentPressBung
    folder = pathlib.Path(args.folder)
    files = pictures(folder)
    if not files:
        print(f"No pictures in {folder}")
        return 1
    outDir = folder / "bung_results"
    outDir.mkdir(exist_ok=True)
    print(f"Bung annulus study: {len(files)} pictures, gamma {args.gamma or BA.GAMMA}, negatives r {BA.NEGATIVE_RADII}, "
          f"prompts {BA.PROMPT_INSET} px inside the hole circle every {BA.PROMPT_STEP_DEG} deg, hole clearance "
          f"{BA.HOLE_CLEARANCE} px, mask widths away from the holes (> {BA.HOLE_RAY_DEG} deg), production check "
          f"{'off' if check is None else 'state ' + args.state}", flush=True)
    rows = []
    csvPath = outDir / f"bung_annulus_{time.strftime('%Y%m%d_%H%M%S')}.csv"
    print(f"csv (written after every picture): {csvPath}", flush=True)
    for n, path in enumerate(files, 1):
        image = cv2.imread(str(path))
        if image is None:
            print(f"cannot read {path}")
            continue
        image = cv2.resize(image, (1280, 720)) if image.shape[:2] != (720, 1280) else image
        model = args.model if args.model != "name" else ("DOSTPLUS" if "DOSTPLUS" in path.name.upper() else "DOST")
        verdict, why = "", ""
        if check is not None:
            try:
                _, ok, _ = check(image.copy(), QR[model], None)
                verdict = "OK" if ok else "NOT OK"
            except Exception as e:
                verdict, why = "NOT OK", f"exception: {e}"
        v = BA.measure(image, model, predictor, args.gamma)
        final = "" if check is None else ("OK" if verdict == "OK" and v.get("annulus_ok") else "NOT OK")
        v.update(file=path.name, label=labelOf(path), check_verdict=verdict, check_reason=why, final_verdict=final)
        rows.append(v)
        print(f"{n}/{len(files)} " + BA.line(path.name, v), flush=True)
        BA.writeCsv(csvPath, rows)
        if args.save:
            cv2.imwrite(str(outDir / f"annulus_{path.stem}.png"), BA.draw(image, v))
    BA.writeCsv(csvPath, rows)
    for line in BA.summaryLines(rows):
        print(line, flush=True)
    print(f"csv: {csvPath}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
