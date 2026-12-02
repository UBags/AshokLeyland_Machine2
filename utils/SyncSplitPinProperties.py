"""
SyncSplitPinProperties - brings the split pin and washer section of the local (not in git) properties files in step
with the example file (CHANGES 338; the three files are in git since CHANGES 339 / 340, so this is only needed
for a copy made before that).

The live ApplicationConfiguration.properties and the build copies ApplicationConfiguration.Machine1.properties /
.Machine2.properties are not in git, so a change of the split pin keys (CHANGES 337: 32 new head.top.* / head.outline.*
keys, red.min renamed region.x.red.outside.min, 6 side keys removed) cannot reach them by a pull. This script rewrites,
in each of those files, the split pin section of each vendor (the "# ---- Split pin and washer check" comment block and
every vision.<vendor>.[dost.|dostplus.]splitpinandwasher.* key) as the example file's section:
  * a key in both files keeps the local file's value (a value tuned on the machine stays);
  * a key only in the example is added with the example's value;
  * a key only in the local file (no longer read by the check) is dropped.
Everything else in the file is left as it is. Each file changed is first copied to <file>.bak. Files that do not exist
are skipped. Run again: nothing changes.

Run from the project root:   python utils/SyncSplitPinProperties.py            (the three local files)
                             python utils/SyncSplitPinProperties.py <file> ...  (other files)
"""
import pathlib
import re
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "ApplicationConfiguration.Machine2.example.properties"
LOCAL_FILES = ("ApplicationConfiguration.properties", "ApplicationConfiguration.Machine1.properties",
               "ApplicationConfiguration.Machine2.properties")
VENDORS = ("allenbradley", "siemens")
HEADER = "# ---- Split pin and washer check"


def keyRe(vendor: str):
    return re.compile(r"^vision\." + vendor + r"\.(?:dost\.|dostplus\.)?splitpinandwasher\.[^=\s]+\s*=")


def section(lines, vendor):
    """(start, end) of the vendor's split pin section (end exclusive): from its header comment (when it stands right
    before the first key) to its last key; None when the file has no key of it."""
    rx = keyRe(vendor)
    idx = [i for i, l in enumerate(lines) if rx.match(l)]
    if not idx:
        return None
    start, end = idx[0], idx[-1] + 1
    j = start - 1
    while j >= 0 and lines[j].startswith("#"):
        j -= 1
    if any(lines[k].startswith(HEADER) for k in range(j + 1, start)):
        start = j + 1
    return start, end


def keyOf(line):
    return line.split("=", 1)[0].strip()


def sync(path: pathlib.Path, example_lines) -> list:
    text = path.read_text(encoding="ascii")
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    report = []
    for vendor in VENDORS:
        ex = section(example_lines, vendor)
        if ex is None:
            continue
        exBlock = example_lines[ex[0]:ex[1]]
        loc = section(lines, vendor)
        localVals = {}
        if loc is not None:
            rx = keyRe(vendor)
            localVals = {keyOf(l): l.split("=", 1)[1] for l in lines[loc[0]:loc[1]] if rx.match(l)}
        rx = keyRe(vendor)
        block, exKeys = [], set()
        for l in exBlock:
            if rx.match(l):
                k = keyOf(l)
                exKeys.add(k)
                block.append(f"{k}={localVals[k]}" if k in localVals else l)
            else:
                block.append(l)
        added = sorted(exKeys - set(localVals))
        dropped = sorted(set(localVals) - exKeys)
        if loc is None:                          # no section yet: appended at the end
            lines = lines + [""] + block
        else:
            lines = lines[:loc[0]] + block + lines[loc[1]:]
        if added or dropped or loc is None:
            report.append(f"{vendor}: {len(added)} added, {len(dropped)} dropped"
                          + (f" (dropped: {', '.join(k.split('splitpinandwasher.')[1] for k in dropped)})" if dropped else ""))
    new = nl.join(lines) + (nl if text.endswith(("\n", "\r\n")) else "")
    if new != text:
        shutil.copyfile(path, str(path) + ".bak")
        path.write_text(new, encoding="ascii", newline="")
    return report


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    exampleLines = EXAMPLE.read_text(encoding="ascii").splitlines()
    files = [pathlib.Path(a) for a in argv] if argv else [ROOT / f for f in LOCAL_FILES]
    for f in files:
        if not f.exists():
            print(f"{f.name}: not there - skipped")
            continue
        rep = sync(f, exampleLines)
        print(f"{f.name}: " + ("; ".join(rep) + f" (old file kept as {f.name}.bak)" if rep else "already in step"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
