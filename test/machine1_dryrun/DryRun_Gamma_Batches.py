"""
DryRun_Gamma_Batches - CHANGES 460: the gammas of the hub-hole searches (camera/FindHubHoles.py, used by the cap, bung and
split pin checks) and of the bung checks' hole pattern (CheckBung / CheckNoCapBung via camera/BungSegmenter.GammaBatches)
made 3 at a time on ModelManager's model sets must give exactly what one gamma after another gave.

For every picture each check is run twice - gammas one after another (GAMMAS_PARALLEL False, the code before 460) and in
batches (True, production) - with FindHubHoles' cache emptied before each run, and the two compared:
  bung  : CheckBung.checkCapPressBung and CheckNoCapBung.checkComponentPressBung - OK / NOT OK, the deciding gamma, the marked picture
          (pixel for pixel)
  cap   : FindHubHoles.findHoles(picture, model, check="cap") - the whole result (centre, radius, holes, gamma, ...)
Per run it prints the time and how often FindHubHoles was asked / answered from its cache / computed (the same picture is
searched once per check, CHANGES 460 (b)).

  --sets bung,bung13,cap  (default all) bung = bung_images/, bung13 = bung_images_20261113/, cap = cap_images/
  --limit N               the first N pictures of each set
  --holes morphology      the dark-blob hole finder (no batches there - only the bung hole pattern is compared)
  --hub-centre x,y        this cycle's hub-check centre for every picture (FindHubHoles.hubCentreProvider), as the camera
                          server gives it after the hub check; without it the checks look for the hub's holes themselves
  --masks                 instead of the checks: for every picture and gamma, the masks of the hub-hole and the bung
                          generators made one after another and in a batch (ModelManager.generateMasks) - every mask,
                          score and box identical. Quick where the checks stop early (the sandbox: no YOLO -> the hub's
                          holes are not found and the checks end before their gamma loops)
Needs MobileSAM; the YOLO weights where they are (the laptop) - without them (the sandbox) the generators use their grid
points only, which still compares the two paths. Exit 0 when every result is identical.

Run from the project root:   python test/machine1_dryrun/DryRun_Gamma_Batches.py [--sets ...] [--limit N]
"""
import hashlib
import json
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
import numpy as np

QR = {"DOST": "7204838$400112VA1D$11770$09.03.2025$C5211701$MEK$40cR4-B$1$SPDL ASSY-KNULH$SNPL-MAT$",
      "DOSTPLUS": "8201206$400112VA1C$22881$15.10.2026$C5211702$MEK$40cR4-B$1$SPDL ASSY-KNULH$SNPL-MAT$"}


def arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def pictures(setName, limit):
    name = {"bung": "bung_images", "bung13": "bung_images_20261113", "cap": "cap_images"}[setName]
    folder = HERE / name if (HERE / name).is_dir() else HERE.parent / "machine2_dryrun" / name   # the pictures are there
    labels = {}
    if (folder / "hole_centres.json").is_file():
        labels = {k: v.get("model") for k, v in json.loads((folder / "hole_centres.json").read_text()).items()}
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".bmp"))
    out = []
    for p in files:
        model = labels.get(p.stem) or ("DOSTPLUS" if p.name.upper().startswith("DOSTPLUS") else
                                       "DOST" if p.name.upper().startswith("DOST") else None)
        if model:
            out.append((p, model))
    return out[:limit] if limit else out


def digest(value):
    if isinstance(value, np.ndarray):
        return hashlib.md5(np.ascontiguousarray(value).tobytes()).hexdigest()
    return value


def plain(result):
    """A FindHubHoles result without its timing fields, arrays by digest."""
    def conv(v):
        if isinstance(v, np.ndarray):
            return ("array", v.shape, digest(v))
        if isinstance(v, dict):
            return {k: conv(x) for k, x in sorted(v.items()) if "time" not in str(k).lower() and "second" not in str(k).lower()}
        if isinstance(v, (list, tuple)):
            return [conv(x) for x in v]
        if isinstance(v, (np.floating, np.integer)):
            return v.item()
        return v
    return conv(dict(result))


def sameMasks(a, b):
    """Two generate() outputs: same number of masks, each with the same keys and the same values (arrays exactly)."""
    if len(a) != len(b):
        return f"{len(a)} vs {len(b)} masks"
    for i, (x, y) in enumerate(zip(a, b)):
        if set(x) != set(y):
            return f"mask {i}: keys differ"
        for k in x:
            u, v = x[k], y[k]
            if isinstance(u, np.ndarray) or isinstance(v, np.ndarray) or hasattr(u, "cpu"):
                u = u.cpu().numpy() if hasattr(u, "cpu") else np.asarray(u)
                v = v.cpu().numpy() if hasattr(v, "cpu") else np.asarray(v)
                if u.shape != v.shape or not np.array_equal(u, v):
                    return f"mask {i}: {k} differs"
            elif u != v:
                return f"mask {i}: {k} {u!r} vs {v!r}"
    return None


def masksOnly(sets, limit, mm, BS):
    import torch
    from camera.CheckHubAndBottomBearing import determine_smart_gamma_order
    from camera.FindHubHoles import FindHubHoles
    seg = FindHubHoles._engine()
    bung = BS.BungSegmenter.get_instance()
    same = differ = 0
    for setName in sets:
        items = pictures(setName, limit)
        print(f"\n=== {setName}: {len(items)} pictures - masks one after another vs in a batch ===", flush=True)
        for path, model in items:
            image = cv2.imread(str(path))
            rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
            BS.useModel(model)
            jobs = [("hub holes", seg.mask_generator,
                     [seg.preprocess_image(rgb, gamma=g, bg_sx=10, bg_sy=10, cn_sx=10, cn_sy=10, apply_bilateral=True,
                                           alter_gamma=True)[0] for g in list(determine_smart_gamma_order(rgb))[:3]]),
                    ("bung", bung.mask_generator,
                     [bung._preprocess_image(rgb, g) for g in BS.get_gamma_sequence_for_model(
                         4 if model == "DOST" else 2)[:3]])]
            for title, generator, pres in jobs:
                images = [cv2.cvtColor(p, cv2.COLOR_GRAY2RGB) if p.ndim == 2 else p for p in pres]
                t0 = time.perf_counter()
                old = []
                for im in images:
                    with torch.inference_mode():
                        old.append((generator.generate(im), dict(getattr(generator, "last_counts", None) or {})))
                t1 = time.perf_counter()
                new, note = mm.generateMasks(generator, images)
                t2 = time.perf_counter()
                problems = [sameMasks(o[0], n[0]) or (None if o[1] == n[1] else f"counts {o[1]} vs {n[1]}")
                            for o, n in zip(old, new)]
                problems = [f"gamma {i + 1}: {p}" for i, p in enumerate(problems) if p]
                if problems or note:
                    differ += 1
                else:
                    same += 1
                print(f"{'DIFF' if problems or note else 'SAME'}  {path.name:28s} {model:8s} {title:9s} "
                      f"masks {[len(o[0]) for o in old]}  one after another {t1 - t0:6.2f} s  batch {t2 - t1:6.2f} s"
                      f"{'  ' + '; '.join(problems) if problems else ''}{'  note: ' + note if note else ''}", flush=True)
    print(f"\nRESULT {'PASS' if differ == 0 and same > 0 else 'FAIL'}: {same} identical, {differ} different")
    os._exit(0 if differ == 0 and same > 0 else 1)


def main():
    sets = arg("--sets", "bung,bung13,cap").split(",")
    limit = int(arg("--limit", "0"))
    if "--holes" in sys.argv:
        from _hub_holes_option import applyHolesOption
        applyHolesOption(arg("--holes"))
    from camera.ModelManager import ModelManager
    mm = ModelManager.get_instance()
    if not os.path.isfile(mm.yolo_path):          # the sandbox: no YOLO weights - grid points only, on every model set too
        from mobile_sam import sam_model_registry, SamPredictor

        class _NoBoxes:
            def predict(self, *a, **k):
                return []
        print(f"No YOLO weights ({mm.yolo_path}): a stand-in with no boxes - the generators use their grid points only")
        if mm.sam_model is None:
            mm.sam_model = sam_model_registry["vit_t"](checkpoint=mm.mobile_sam_path).to(mm.device).eval()
            mm.sam_predictor = SamPredictor(mm.sam_model)
        mm.yolo_model = _NoBoxes()
        loadSet = mm._loadModelSet

        def loadSetNoYolo(k):
            s = loadSet(k)
            if s.get("yolo") is None:
                s["yolo"] = _NoBoxes()
            return s
        mm._loadModelSet = loadSetNoYolo
    import camera.BungSegmenter as BS
    if "--hub-centre" in sys.argv:
        cx, cy = (float(v) for v in arg("--hub-centre").split(","))
        from camera.FindHubHoles import FindHubHoles as F
        F.hubCentreProvider = staticmethod(lambda: {"cx": cx, "cy": cy})
        print(f"Hub-check centre given: ({cx}, {cy})")
    if "--masks" in sys.argv:
        masksOnly(sets, limit, mm, BS)
        return
    from camera.CheckBung import CheckBung
    from camera.CheckNoCapBung import CheckNoCapBung
    from camera.FindHubHoles import FindHubHoles

    def setMode(parallel):
        FindHubHoles.GAMMAS_PARALLEL = parallel
        BS.GAMMAS_PARALLEL = parallel
        with FindHubHoles._cacheLock:
            FindHubHoles._cache.clear()
        for k in FindHubHoles.stats:
            FindHubHoles.stats[k] = 0

    def run(fn, parallel):
        setMode(parallel)
        t0 = time.perf_counter()
        value = fn()
        return value, time.perf_counter() - t0, dict(FindHubHoles.stats)

    def counts(s):
        return (f"wide {s['wide.asked']}/{s['wide.cached']}/{s['wide.computed']} "
                f"centre {s['centre.asked']}/{s['centre.cached']}/{s['centre.computed']}")

    same = differ = failed = 0
    times = {False: [], True: []}
    for setName in sets:
        items = pictures(setName, limit)
        print(f"\n=== {setName}: {len(items)} pictures (asked / from cache / computed per run) ===", flush=True)
        for path, model in items:
            image = cv2.imread(str(path))
            if image is None:
                continue
            if setName == "cap":
                checks = [("cap holes", lambda im=image, m=model: plain(FindHubHoles.findHoles(im.copy(), m, check="cap")))]
            else:
                def bung(check, im=image, m=model):
                    marked, ok, gamma = check(im.copy(), QR[m], None)
                    return {"ok": bool(ok), "gamma": gamma, "picture": digest(marked) if marked is not None else None}
                checks = [("CheckBung", lambda: bung(CheckBung.checkCapPressBung_Old)),      # CHANGES 461: the path of CHANGES 460
                          ("CheckNoCapBung", lambda: bung(CheckNoCapBung.checkComponentPressBung_Old))]   # CHANGES 465: idem
            for title, fn in checks:
                try:
                    old, tOld, sOld = run(fn, False)
                    new, tNew, sNew = run(fn, True)
                except Exception as e:
                    failed += 1
                    print(f"FAIL  {path.name:28s} {model:8s} {title:15s} exception: {e!r}", flush=True)
                    continue
                times[False].append(tOld)
                times[True].append(tNew)
                if old == new:
                    same += 1
                    verdict = "SAME"
                else:
                    differ += 1
                    verdict = "DIFF"
                short = (f"ok={old.get('ok')} gamma={old.get('gamma')}" if "ok" in old else
                         f"found={old.get('found')} gamma={old.get('gamma')}")
                print(f"{verdict}  {path.name:28s} {model:8s} {title:15s} {short:28s} sequential {tOld:6.2f} s "
                      f"[{counts(sOld)}]  batches {tNew:6.2f} s [{counts(sNew)}]", flush=True)
                if old != new:
                    for k in sorted(set(old) | set(new)):
                        if old.get(k) != new.get(k):
                            print(f"      {k}: sequential {old.get(k)!r}  batches {new.get(k)!r}", flush=True)
    for parallel in (False, True):
        t = times[parallel]
        if t:
            print(f"{'batches   ' if parallel else 'sequential'}: {len(t)} runs, mean {np.mean(t):.2f} s, median "
                  f"{np.median(t):.2f} s, max {max(t):.2f} s")
    print(f"\nRESULT {'PASS' if differ == 0 and failed == 0 and same > 0 else 'FAIL'}: {same} identical, {differ} "
          f"different, {failed} failed")
    os._exit(0 if differ == 0 and failed == 0 and same > 0 else 1)


if __name__ == "__main__":
    main()
