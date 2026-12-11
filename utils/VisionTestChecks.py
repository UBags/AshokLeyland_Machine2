"""
The checks of the vision test (CHANGES 416, Uddi 2026-12-07): Machine Settings -> Test each Vision Check opens the vision
test window (frontend/TestImagesFE.py), which has its own camera server (camera/TestImagesCameraServer.py). Each check is
run on a fresh picture with exactly the camera server's code (the three pictures, the resizing, the vision check worker
with its deadline), independently of the machine's cycle.

Earlier checks: where a check cannot work without an earlier one's result, that test must be run first (in the same
test session, for the same QR code) - MANDATORY below, checked by the test camera server on the data it holds. Where the
check has a fallback (the knuckle frame -> the centres in the properties; the hub check's centre -> the check's own hole
search; the top bearing ring -> the whole picture), it runs with the fallback and the answer says which was used.

Kept free of camera / torch imports: the frontend imports it.
"""
from statemachine.StateMachine import MachineState as MS

# (picture state, name shown) in the machine's order
VISION_TEST_CHECKS = (
    (MS.READ_TAKE_PICTURE_FOR_CHECKING_KNUCKLE, "Knuckle"),
    (MS.READ_TAKE_PICTURE_FOR_CHECKING_HUB_AND_BOTTOM_BEARING, "Hub and bottom bearing"),
    (MS.READ_TAKE_PICTURE_FOR_CHECKING_TOP_BEARING, "Top bearing"),
    (MS.READ_TAKE_PICTURE_FOR_CHECKING_NUT_AND_PLATEWASHER, "Nut and plate washer"),
    (MS.READ_TAKE_PICTURE_FOR_CHECKING_BUNG_FOR_COMPONENT_PRESS, "Bung before the component press"),
    (MS.READ_TAKE_PICTURE_FOR_CHECKING_NO_BUNG, "Bung removed after the component press"),
    (MS.READ_TAKE_PICTURE_FOR_CHECKING_SPLITPIN_AND_WASHER, "Split pin and washer"),
    (MS.READ_TAKE_PICTURE_FOR_CHECKING_CAP, "Cap"),
    (MS.READ_TAKE_PICTURE_FOR_CHECKING_BUNG_FOR_CAP_PRESS, "Bung before the cap press"),
)

CHECK_NAMES = {state: name for state, name in VISION_TEST_CHECKS}

# Earlier tests a check cannot do without (the data the check refuses to run without; see the check modules):
#   top bearing   - the hub + bottom bearing picture (CheckTopBearing: "Hub+Bottom Bearing reference image not found")
#   nut / washer  - the top bearing picture and its bearing ring, kept only when the top bearing check is OK
#                   (CheckNutAndPlateWasher: "Top Bearing image missing" / "Bearing geometry not available")
#   cap           - the hub, top bearing and nut / washer pictures (CheckCap: "Missing base images")
MANDATORY = {
    MS.READ_TAKE_PICTURE_FOR_CHECKING_TOP_BEARING:
        (MS.READ_TAKE_PICTURE_FOR_CHECKING_HUB_AND_BOTTOM_BEARING,),
    MS.READ_TAKE_PICTURE_FOR_CHECKING_NUT_AND_PLATEWASHER:
        (MS.READ_TAKE_PICTURE_FOR_CHECKING_HUB_AND_BOTTOM_BEARING, MS.READ_TAKE_PICTURE_FOR_CHECKING_TOP_BEARING),
    MS.READ_TAKE_PICTURE_FOR_CHECKING_CAP:
        (MS.READ_TAKE_PICTURE_FOR_CHECKING_HUB_AND_BOTTOM_BEARING, MS.READ_TAKE_PICTURE_FOR_CHECKING_TOP_BEARING,
         MS.READ_TAKE_PICTURE_FOR_CHECKING_NUT_AND_PLATEWASHER),
    # CHANGES 459: the split pin check (study v5) centres its disc on the hub check's centre - none, NOT OK
    MS.READ_TAKE_PICTURE_FOR_CHECKING_SPLITPIN_AND_WASHER:
        (MS.READ_TAKE_PICTURE_FOR_CHECKING_HUB_AND_BOTTOM_BEARING,),
}

# Earlier tests a check uses when it has them, with a fallback when it does not (shown in the window and the answer)
OPTIONAL = {
    MS.READ_TAKE_PICTURE_FOR_CHECKING_HUB_AND_BOTTOM_BEARING: (MS.READ_TAKE_PICTURE_FOR_CHECKING_KNUCKLE,),
    MS.READ_TAKE_PICTURE_FOR_CHECKING_TOP_BEARING: (MS.READ_TAKE_PICTURE_FOR_CHECKING_KNUCKLE,),
    MS.READ_TAKE_PICTURE_FOR_CHECKING_NUT_AND_PLATEWASHER: (MS.READ_TAKE_PICTURE_FOR_CHECKING_KNUCKLE,),
    MS.READ_TAKE_PICTURE_FOR_CHECKING_BUNG_FOR_COMPONENT_PRESS:
        (MS.READ_TAKE_PICTURE_FOR_CHECKING_KNUCKLE, MS.READ_TAKE_PICTURE_FOR_CHECKING_HUB_AND_BOTTOM_BEARING,
         MS.READ_TAKE_PICTURE_FOR_CHECKING_TOP_BEARING),
    MS.READ_TAKE_PICTURE_FOR_CHECKING_NO_BUNG: (MS.READ_TAKE_PICTURE_FOR_CHECKING_KNUCKLE,),
    MS.READ_TAKE_PICTURE_FOR_CHECKING_SPLITPIN_AND_WASHER: (MS.READ_TAKE_PICTURE_FOR_CHECKING_KNUCKLE,),
    MS.READ_TAKE_PICTURE_FOR_CHECKING_CAP: (MS.READ_TAKE_PICTURE_FOR_CHECKING_KNUCKLE,),
    MS.READ_TAKE_PICTURE_FOR_CHECKING_BUNG_FOR_CAP_PRESS:
        (MS.READ_TAKE_PICTURE_FOR_CHECKING_KNUCKLE, MS.READ_TAKE_PICTURE_FOR_CHECKING_HUB_AND_BOTTOM_BEARING,
         MS.READ_TAKE_PICTURE_FOR_CHECKING_TOP_BEARING),
}


def prerequisitesText(state) -> str:
    """One line for the window: which earlier tests this check needs, and which it uses if it has them."""
    needs = [CHECK_NAMES[s] for s in MANDATORY.get(state, ())]
    uses = [CHECK_NAMES[s] for s in OPTIONAL.get(state, ())]
    parts = []
    if needs:
        parts.append("Needs first: " + ", ".join(needs) + ("" if state != MS.READ_TAKE_PICTURE_FOR_CHECKING_NUT_AND_PLATEWASHER
                                                            else " (the top bearing test OK)"))
    if uses:
        parts.append("Uses if done (else a fallback): " + ", ".join(uses))
    return ".  ".join(parts) if parts else "Needs no earlier test."


def componentChoices() -> list:
    """(label, QR code prefix) for each model and side the QR code patterns of the properties file know
    (qrcode.part.mapping...), e.g. ("DOST - LHS - 2.0T", "7204838$400112VA1D"). The test QR code is the prefix plus
    "$VISIONTEST$<time>" - the checks read the model and side from the prefix only."""
    try:
        from utils.QRCodeHelper import _partMappings
        return [(str(label).strip(), prefix) for prefix, label in _partMappings.items()]
    except Exception:
        return []


def testQRCode(prefix: str) -> str:
    """A QR code for a test component of this prefix; a new one (new time) means a new component."""
    import time
    return f"{prefix}$VISIONTEST${time.strftime('%Y%m%d%H%M%S')}"
