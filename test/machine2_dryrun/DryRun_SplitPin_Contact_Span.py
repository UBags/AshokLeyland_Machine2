"""
DryRun_SplitPin_Contact_Span (CHANGES 351, Uddi 2026-12-03): how far the head's top touches the scallop profile.

For every picture, study v2's head search (Study_SplitPin_Steps_NoColour_v2, through DryRun_SplitPin_Check_UI's
headless studyRun) lists its part-1 regions over the plate washer. For each region that is a candidate (curved, within
the limits) this prints its contact with the fitted scallop outline, measured exactly as the head search measures it:
the region's pixels within HEAD3_TOUCH_PX (2) px of the outline, their angles round the washer's centre, split into
contacts where two touching pixels are HEAD3_TOUCH_GAP_DEG (6) deg or more apart. Per region: the number of contacts,
each contact's angular span (deg) and its length along the edge (px), and the total.

The region the head search chose is marked HEAD; the summary gives the min / median / max of the head's total span
and of the other candidates', to set a min - max range for a contact-span rule. A head found by the earlier search
(no part-1 head) is listed as such and left out of the summary.
CHANGES 352: --side LH|RH|auto (default auto) as DryRun_SplitPin_Check_UI; each region also shows its offset from the
side's pin axis (step 1: kept within 8 deg) and how rule 3b treats it (axis ratio / contact span); regions dropped by
step 1 are listed too ("off axis"), and the summary gives the heads' largest offset.

Run from the project root:
    python test/machine2_dryrun/DryRun_SplitPin_Contact_Span.py [<folder>] [--model DOST|DOSTPLUS] [--side LH|RH|auto]
        [--holes morphology]
<folder> as DryRun_SplitPin_Check_UI.py (its OK\\ / NOT_OK\\ sub-folders and its own pictures; default
splitpin_images). The labels are the whole check's (legs bent or not), not the head's.
"""
import os
import pathlib
import sys
import importlib.util

import cv2
import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
os.environ.setdefault("COSTHETA_PLC_VENDOR", "allenbradley" if HERE.name.startswith("machine1") else "siemens")

_spec = importlib.util.spec_from_file_location("DryRunSplitPin", HERE / "DryRun_SplitPin_Check_UI.py")
DR = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(DR)


def contacts(mask, inside, cc, touchPx, gapDeg):
    """[(span deg, px along the edge)] for each contact of the region with the outline (inside = 1 within it)."""
    dist = cv2.distanceTransform((1 - inside).astype(np.uint8), cv2.DIST_L2, 3)
    h, w = mask.shape
    yy, xx = np.mgrid[:h, :w]
    a = np.degrees(np.arctan2(yy - cc[1], xx - cc[0])) % 360
    sel = mask & (dist <= touchPx)
    t = np.sort(a[sel])
    if not len(t):
        return []
    r = float(np.median(np.hypot(xx[sel] - cc[0], yy[sel] - cc[1])))
    gaps = np.diff(np.r_[t, t[0] + 360])
    cut = np.nonzero(gaps >= gapDeg)[0]                      # a contact ends after each of these
    if not len(cut):                                         # all round (cannot be for a region past the outline)
        return [(360.0, 2 * np.pi * r)]
    out = []
    starts = (cut + 1) % len(t)
    for s, e in zip(starts, np.r_[cut[1:], cut[0]]):         # from after one gap to the next gap
        span = float((t[e] - t[s]) % 360)
        out.append((span, np.radians(span) * r))
    return sorted(out, reverse=True)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    for flag in ("--model", "--holes", "--sam", "--side"):
        if flag in sys.argv:
            i = sys.argv.index(flag)
            if i + 1 < len(sys.argv) and sys.argv[i + 1] in args:
                args.remove(sys.argv[i + 1])
    folder = pathlib.Path(args[0]) if args else DR.IMAGES
    if "--holes" in sys.argv:
        from _hub_holes_option import applyHolesOption
        applyHolesOption(sys.argv[sys.argv.index("--holes") + 1])
    model = DR.currentModel()
    items = DR.picturesIn(folder)
    N = DR.study()["N"]
    touchPx, gapDeg = N.HEAD3_TOUCH_PX, N.HEAD3_TOUCH_GAP_DEG
    print(f"{len(items)} pictures in {folder}; model {model}; side {DR.currentSide()}; contact = within {touchPx:g} px "
          f"of the scallop outline, contacts {gapDeg} deg apart; step 1 within {N.HEAD3_AXIS_WINDOW:g} deg of the pin axis; "
          f"3b: axis ratio {N.HEAD3_RATIO_RANGE[0]:g} - {N.HEAD3_RATIO_RANGE[1]:g} or contact {N.HEAD3_CONTACT_SPAN[0]:g} - "
          f"{N.HEAD3_CONTACT_SPAN[1]:g} deg", flush=True)
    headOff = []
    heads, others, viaEarlier = [], [], []
    for path, expected in items:
        s = DR.studyRun(path, model)
        geo = s.get("geo") or {}
        r = geo.get("headV3") or {}
        st = r.get("steps") or {}
        offAxis = [x for x in st.get("regions", []) if not x.get("linear")
                   and x.get("fails") and all("pin axis" in f for f in x["fails"])]
        regs = [x for x in st.get("regions", []) if not x.get("linear") and not x.get("fails")]
        tag = expected or "-"
        if geo.get("crop") is None or not st:
            print(f"  {path.name:44s} {tag:7s} no washer / no head search")
            continue
        inside, cc = st["inside"], geo["cc"]
        chosen = [x for x in regs if x.get("chosen")]
        head = geo.get("head") or {}
        print(f"  {path.name:44s} {tag:7s} head: " + (f"part 1 at {chosen[0]['angle']:.0f} deg ({st.get('why', '')[:70]})"
              if chosen else f"not from part 1 - {str(head.get('how', r.get('why', '')))[:90]}"))
        if not chosen:
            viaEarlier.append(path.name)
        for x in regs:
            c = contacts(x["mask"], inside, cc, touchPx, gapDeg)
            total = sum(sp for sp, _ in c)
            mark = "HEAD " if x.get("chosen") else "other"
            ratio = x.get("axisRatio") or 0.0
            how3b = ("-" if x["contacts"] != 1 else
                     "ratio" if N.HEAD3_RATIO_RANGE[0] <= ratio <= N.HEAD3_RATIO_RANGE[1] else
                     "span" if N.HEAD3_CONTACT_SPAN[0] <= x.get("contactSpan", 0.0) <= N.HEAD3_CONTACT_SPAN[1] else "fails")
            print(f"      {mark} region at {x['angle']:5.1f} deg, {x['area']:4d} px, axis ratio "
                  f"{ratio:.2f}: {len(c)} contact(s) "
                  + ", ".join(f"{sp:.1f} deg / {ln:.0f} px" for sp, ln in c) + f"; total {total:.1f} deg; "
                  f"{x.get('posOff', float('nan')):.1f} deg off the pin axis; 3b {how3b}")
            if x.get("chosen"):
                headOff.append((x.get("posOff", 0.0), path.name))
            (heads if x.get("chosen") else others).append((total, path.name, x["angle"], len(c)))
        for y in offAxis:
            print(f"      off axis region at {y['angle']:5.1f} deg, {y['area']:4d} px: {y.get('posOff', float('nan')):.1f} deg "
                  f"off the pin axis (step 1)")

    def stats(v):
        if not v:
            return "none"
        t = np.array([a for a, *_ in v])
        return f"{len(t)} regions: min {t.min():.1f}, median {np.median(t):.1f}, max {t.max():.1f} deg"
    print("SUMMARY (total contact span)")
    print("  heads (part 1)  :", stats(heads))
    print("  other candidates:", stats(others))
    if heads:
        lo = min(heads)
        print(f"    smallest head span: {lo[0]:.1f} deg ({lo[1]}, region at {lo[2]:.0f} deg, {lo[3]} contact(s))")
        hi = max(heads)
        print(f"    largest head span : {hi[0]:.1f} deg ({hi[1]}, region at {hi[2]:.0f} deg, {hi[3]} contact(s))")
    if others:
        hi = max(others)
        print(f"    largest other span: {hi[0]:.1f} deg ({hi[1]}, region at {hi[2]:.0f} deg, {hi[3]} contact(s))")
    if headOff:
        mx = max(headOff)
        print(f"  heads' offset from the pin axis: max {mx[0]:.1f} deg ({mx[1]})")
    if viaEarlier:
        print(f"  head not from part 1 on {len(viaEarlier)} picture(s): " + ", ".join(viaEarlier))
    print("RESULT: DONE")


if __name__ == "__main__":
    main()
