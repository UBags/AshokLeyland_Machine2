"""
CheckBung.py v2.0 - UPDATED FOR V0.7 PIPELINE
Implements Bung hole verification using MobileSAMv2 with v0.7 preprocessing.

CHANGES FROM V1:
1. Uses BungSegmenter with two-stage cropping (outer R=250, inner R=110)
2. Fixed gamma sequence: [7.75, 6.5, 4.0, 2.0, 1.0] instead of brightness-based selection
3. Batch processing with early termination on definitive patterns
4. No morphological processing (direct SAM mask filtering)
5. Enhanced early termination: stops on definitive mismatch (e.g., 4-hole when expected 2)

PIPELINE:
1. Parse QR code → determine expected count (<MODEL>.NoOfHolesInBung: DOST=4, DOSTPLUS=2)
2. Preprocess ALL 4 gammas (7.75, 6.5, 4.0, 2.0, 1.0)
3. Batch process in single torch context with early termination
4. Apply cascade geometric validation on each gamma
5. Return image with masks painted + success status
"""

import numpy as np
import cv2
from typing import Dict, Tuple, Optional, Any
import os

import time
from pathlib import Path
from BaseUtils import getFullyQualifiedName, saveImage
from logutils.SlaveLoggers import logBoth
from logutils.Logger import MessageType
from utils.QRCodeHelper import getModel_LHSRHS_AndTonnage
from Configuration import CosThetaConfigurator
from concurrent.futures import ThreadPoolExecutor

# Import the v2 Bung segmentation engine
try:
    import camera.BungSegmenter as BS_MODULE
    from camera.BungSegmenter import (
        BungSegmenter,
        paint_bung_masks_on_image,
        GAMMA_SEQUENCE
    )

    from camera import BungAnnulus
    from camera import BungAnnulus_v2

    SAM_AVAILABLE = True
except ImportError as e:
    logBoth('logWarning', __name__, f"Warning: BungSegmenter not available: {e}", MessageType.RISK)
    SAM_AVAILABLE = False
    BungSegmenter = None

# =============================================================================
# PRINT CONTROL FLAGS
# =============================================================================
PRINT_QR_PARSING = CosThetaConfigurator.getTuning("debug.print.checkbung.qr.parsing", False)
PRINT_IMAGE_PREPROCESSING = CosThetaConfigurator.getTuning("debug.print.checkbung.image.preprocessing", False)
PRINT_BATCH_SEGMENTATION = CosThetaConfigurator.getTuning("debug.print.checkbung.batch.segmentation", False)
PRINT_RESULT_PAINTING = CosThetaConfigurator.getTuning("debug.print.checkbung.result.painting", False)
PRINT_SUCCESS_EVALUATION = CosThetaConfigurator.getTuning("debug.print.checkbung.success.evaluation", True)


def drawSeatingMarks(image_rgb: np.ndarray, seating: Dict[str, Any], model: str,
                     source_rgb: np.ndarray | None = None) -> None:
    """Seating marks on the result picture (RGB, no text): the model's reference oval (thick yellow contour, centred on
    the seated position), the hole-pattern centre (thick blue cross) and, with the seated position from the hub's holes
    (CHANGES 153), the hub's hole circle (thin blue); DOSTPLUS on the hub centre (CHANGES 220): the oval on the hub centre
    and the allowed region of the hole-pattern centre round it (orange). The seated position is the seating step's only: when the seating
    step did not run (hole pattern failed, or no pattern), the hub's holes are not looked for just to draw the marks
    (CHANGES 173; from CHANGES 157 to 172 they were, on source_rgb - up to 3 - 4 s with YOLO + MobileSAM) and no oval is
    drawn. source_rgb is kept in the signature for the callers."""
    dostplus = model == "DOSTPLUS"
    oval = BS_MODULE.SEATING_REFERENCE_OVAL_DOSTPLUS if dostplus else BS_MODULE.SEATING_REFERENCE_OVAL_DOST
    seated_at, hub = seating.get("seated_at"), seating.get("hub")
    if hub is not None and hub.get("found"):
        cv2.circle(image_rgb, (int(round(hub["cx"])), int(round(hub["cy"]))), int(round(hub["radius"])), (0, 128, 255), 1)
    if seated_at is not None:
        cv2.ellipse(image_rgb, ((float(seated_at[0]), float(seated_at[1])), (float(oval[0]), float(oval[1])),
                                float(oval[2])), (255, 255, 0), 3)
    axes = seating.get("region_axes")      # DOSTPLUS on the hub centre (CHANGES 220): the allowed region round H (orange)
    if axes is not None and seated_at is not None:
        c = (int(round(seated_at[0])), int(round(seated_at[1])))
        ew = int(round(axes[0]))
        cv2.ellipse(image_rgb, c, (ew, int(round(axes[1]))), 0, 180, 360, (255, 140, 0), 2)
        cv2.ellipse(image_rgb, c, (ew, int(round(axes[2]))), 0, 0, 180, (255, 140, 0), 2)
    centre = seating.get("hole_centre")
    if centre is not None:
        cv2.drawMarker(image_rgb, (int(round(centre[0])), int(round(centre[1]))), (0, 0, 255),
                       cv2.MARKER_CROSS, 30, 4)


def drawBungPicture(image_rgb: np.ndarray, components, seating: Optional[Dict[str, Any]],
                    annulus: Optional[Dict[str, Any]], hub: Optional[Dict[str, Any]], model: str,
                    breach: Optional[Dict[str, Any]] = None) -> np.ndarray:
    """The bung result picture of CheckBung / CheckNoCapBung (CHANGES 368; RGB, outlines only, no text): the bung's holes
    green (mask) with their centres red, the model's reference oval yellow (centred on the seated position, when the
    seating ran), the annulus (when the annulus check ran) green complete / red broken or too small with red marks where
    it is breached, the circle through the hub's holes blue (the first found of the annulus check's, the seating's, the
    hub-centre step's). Returns a new picture. (Until CHANGES 367: drawSeatingMarks - also the top-face outline, the
    hole-pattern centre's cross and the DOSTPLUS region.) Since CHANGES 372 / 373, with the breach check (both models): the bung's
    outline green / red and its pixels beyond the hub-hole circle on the east / south / west faces red, no annulus."""
    result = paint_bung_masks_on_image(image_rgb, components, color=(0, 255, 0)) if components else image_rgb.copy()
    dostplus = model == "DOSTPLUS"
    seated_at = (seating or {}).get("seated_at")
    if seated_at is not None:
        oval = BS_MODULE.SEATING_REFERENCE_OVAL_DOSTPLUS if dostplus else BS_MODULE.SEATING_REFERENCE_OVAL_DOST
        cv2.ellipse(result, ((float(seated_at[0]), float(seated_at[1])), (float(oval[0]), float(oval[1])),
                             float(oval[2])), (255, 255, 0), 3)
    BungAnnulus.draw(result, annulus)
    BungAnnulus_v2.draw(result, breach)             # CHANGES 372 / 373: the bung outline, its pixels beyond the circle
    circle = next((h for h in ((annulus or {}).get("holes"), (seating or {}).get("hub"), hub, (breach or {}).get("holes"))
                   if h is not None and h.get("found")), None)
    if circle is not None:
        cv2.circle(result, (int(round(circle["cx"])), int(round(circle["cy"]))), int(round(circle["radius"])),
                   (0, 0, 255), 2)
    if components:                       # hole centres last, over the other outlines (components: inner-disc coordinates)
        ox = BS_MODULE.OUTER_DISC_CENTER[0] - BS_MODULE.INNER_DISC_RADIUS
        oy = BS_MODULE.OUTER_DISC_CENTER[1] - BS_MODULE.INNER_DISC_RADIUS
        for (cx, cy), _ in components:
            cv2.circle(result, (int(round(cx + ox)), int(round(cy + oy))), 4, (255, 0, 0), -1)
    return result


class _TimedPredictor:
    """CHANGES 463: SamPredictor passed through unchanged, its calls timed into times (seconds): set_image, a box prompt
    (boxes) or a point prompt (grid); counted in calls. For the breach step's log line - nothing else changes."""

    def __init__(self, predictor, times: Dict[str, float], calls: Dict[str, int]):
        self._p, self._t, self._c = predictor, times, calls

    def set_image(self, *a, **k):
        t = time.perf_counter()
        try:
            return self._p.set_image(*a, **k)
        finally:
            self._t["setimage"] = self._t.get("setimage", 0.0) + time.perf_counter() - t

    def predict(self, *a, **k):
        what = "boxes" if k.get("box") is not None else "grid"
        t = time.perf_counter()
        try:
            return self._p.predict(*a, **k)
        finally:
            self._t[what] = self._t.get(what, 0.0) + time.perf_counter() - t
            self._c[what] = self._c.get(what, 0) + 1

    def __getattr__(self, name):
        return getattr(self._p, name)


class _TimedYolo:
    """CHANGES 463: the YOLO model passed through unchanged, its predict calls timed into times['yolo']."""

    def __init__(self, yolo, times: Dict[str, float]):
        self._y, self._t = yolo, times

    def predict(self, *a, **k):
        t = time.perf_counter()
        try:
            return self._y.predict(*a, **k)
        finally:
            self._t["yolo"] = self._t.get("yolo", 0.0) + time.perf_counter() - t

    def __getattr__(self, name):
        return getattr(self._y, name)


class CheckBung:
    """
    Checks bung assembly by detecting holes in the bung region.

    Uses MobileSAMv2 with V0.7 pipeline:
    - Two-stage circular cropping (outer R=250, inner R=110)
    - Fixed gamma sequence [7.75, 6.5, 4.0, 2.0, 1.0]
    - Batch processing with early termination
    - Cascade geometric validation
    """

    # Class-level segmenter (singleton pattern)
    # _segmenter: Optional[BungSegmenter] = None
    # _segmenter_initialized = False

    # @classmethod
    # def _get_segmenter(cls) -> Optional[BungSegmenter]:
    #     """Get or initialize the segmenter (singleton pattern)."""
    #     if not SAM_AVAILABLE:
    #         return None
    #
    #     if not cls._segmenter_initialized:
    #         # cls._segmenter = BungSegmenter(None, None)
    #         cls._segmenter = BungSegmenter.get_instance()
    #         cls._segmenter_initialized = True
    #
    #     return cls._segmenter

    @staticmethod
    def _crop300(img: np.ndarray, center: Tuple[int, int]) -> np.ndarray:
        """
        Crop a 300x300 region centred on `center` from `img`.
        Pads with zeros if the crop extends beyond image boundaries.
        """
        cx, cy = center
        half = 150
        h, w = img.shape[:2]
        x1 = max(cx - half, 0)
        y1 = max(cy - half, 0)
        x2 = min(cx + half, w)
        y2 = min(cy + half, h)
        cropped = img[y1:y2, x1:x2]
        result = np.zeros((300, 300, 3), dtype=np.uint8)
        ch, cw = cropped.shape[:2]
        result[:ch, :cw] = cropped
        return result

    @staticmethod
    def checkCapPressBung_Old(
            anImage: np.ndarray,
            componentQRCode: str | None = None,
            bearing_geometry: Optional[Dict[str, Any]] = None
    ) -> Tuple[np.ndarray | None, bool, None | float]:
        """
        Check bung by detecting holes using MobileSAMv2 with LAZY EVALUATION.

        NEW Processing Pipeline (OPTIMIZED):
        1. Determine expected count from QR code (<MODEL>.NoOfHolesInBung: DOST=4, DOSTPLUS=2)
        2. Get optimized gamma sequence (gamma 2.0 first for both)
        3. LAZY EVALUATION: Process ONE gamma at a time
        4. PARALLEL PREPROCESSING: Preprocess gamma N+1 while GPU processes gamma N
        5. EARLY TERMINATION: Stop immediately on definitive pattern
        6. Paint winning components on original image
        7. Return success based on count AND geometry validation

        Args:
            anImage: Input camera image (BGR from OpenCV)
            componentQRCode: QR code string to determine model (DOST/DOSTPLUS)
            bearing_geometry: Optional dict with 'center', 'inner_radius', 'outer_radius'
                              from CheckTopBearing. When provided, the returned image is
                              cropped to 300x300 centred on bearing_geometry['center'].
                              When None, the full annotated image is returned.

        Returns:
            Tuple of:
                - processed_image: 300x300 crop centred on bearing centre (if
                                   bearing_geometry provided), otherwise full annotated image
                - success: True if correct hole count detected with valid geometry
                - winning_gamma: Gamma value that produced the result
        """
        _src = getFullyQualifiedName(__file__, CheckBung)

        # Resolve crop centre once — used for every return path below
        if bearing_geometry is not None:
            crop_center = bearing_geometry["center"]
        else:
            crop_center = None

        def _maybe_crop(bgr_img: np.ndarray) -> np.ndarray:
            """Apply 300x300 crop if a bearing centre is available."""
            if crop_center is not None:
                return CheckBung._crop300(bgr_img, crop_center)
            return bgr_img

        if PRINT_QR_PARSING:
            logBoth('logDebug', _src, f"[CheckBung v2.0] Called with QRCode={componentQRCode}", MessageType.GENERAL)

        # Validate inputs
        if anImage is None:
            if PRINT_QR_PARSING:
                logBoth('logError', _src, "[CheckBung] anImage is None", MessageType.ISSUE)
            return None, False, None

        if componentQRCode is None:
            if PRINT_QR_PARSING:
                logBoth('logError', _src, "[CheckBung] componentQRCode is None", MessageType.ISSUE)
            return _maybe_crop(anImage), False, None

        # Get segmenter
        segmenter = BungSegmenter.get_instance() if SAM_AVAILABLE else None
        if segmenter is None:
            if PRINT_QR_PARSING:
                logBoth('logError', _src, "[CheckBung] Segmenter not available", MessageType.ISSUE)
            return _maybe_crop(anImage), False, None

        # Determine expected count from QR code
        try:
            model, lhs_rhs, tonnage = getModel_LHSRHS_AndTonnage(componentQRCode)
            if PRINT_QR_PARSING:
                logBoth('logDebug', _src, f"[CheckBung] Model: {model}, LHS/RHS: {lhs_rhs}, Tonnage: {tonnage}", MessageType.GENERAL)

            # holes per model from <MODEL>.NoOfHolesInBung (was DOST = 4, DOSTPLUS = 2 in the code); the count chooses
            # the hole-pattern routine in BungSegmenter (2: pair of holes, 4: square)
            expected_count = CosThetaConfigurator.getNoOfHolesInBung(model)
            if expected_count not in (2, 4):
                if PRINT_QR_PARSING:
                    logBoth('logError', _src, f"[CheckBung] Unknown model or no {model}.NoOfHolesInBung (2 or 4): {model}", MessageType.ISSUE)
                return _maybe_crop(anImage), False, None

            if PRINT_QR_PARSING:
                logBoth('logDebug', _src, f"[CheckBung] Expected count: {expected_count}", MessageType.GENERAL)

        except Exception as e:
            if PRINT_QR_PARSING:
                logBoth('logError', _src, f"[CheckBung] Failed to parse QR code: {e}", MessageType.ISSUE)
                import traceback
                traceback.print_exc()
            return _maybe_crop(anImage), False, None

        # This model's bung values (vision.<vendor>.<dost|dostplus>.bung.*, CHANGES 215)
        BS_MODULE.useModel(model)

        # DOSTPLUS on the hub centre (vision.dostplus.bung.method=hubcentre, CHANGES 220): the hub's holes first; the
        # segmented disc = the hub-hole circle; not found -> NOT OK
        hub = None
        if BS_MODULE.onHubCentre(model):
            hub = BS_MODULE.placeOnHubCentre(anImage, model)
            if not hub.get("found"):
                logBoth('logError', _src, f"[CheckBung] summary: NOT OK - model {model}, the hub's holes not found "
                        f"({hub.get('reason')}), bung not checked", MessageType.ISSUE)
                return _maybe_crop(anImage), False, None

        # CHANGES 372: DOST's disc on checkHub()'s hub centre (vision.dost.bung.disc.centre.source=hubcheck), else on
        # the hub-hole circle of this picture; neither -> NOT OK
        disc = None
        if BS_MODULE.onHubCheckCentre(model):
            disc = BS_MODULE.placeOnHubCheckCentre(anImage, model)
            if not disc.get("found"):
                logBoth('logError', _src, f"[CheckBung] summary: NOT OK - model {model}, {disc.get('reason')}, bung not "
                        f"checked", MessageType.ISSUE)
                return _maybe_crop(anImage), False, None
            logBoth('logInfo', _src, f"[CheckBung] Disc: {disc['reason']}", MessageType.GENERAL)

        # Convert BGR to RGB (camera provides BGR, segmenter expects RGB)
        anImage_rgb = cv2.cvtColor(anImage, cv2.COLOR_BGR2RGB)
        if PRINT_IMAGE_PREPROCESSING:
            logBoth('logDebug', _src, "[CheckBung] Converted BGR to RGB", MessageType.GENERAL)

        # STEP 1: Determine gamma sequence (now optimized with gamma 2.0 first)
        from camera.BungSegmenter import get_gamma_sequence_for_model
        gamma_sequence = get_gamma_sequence_for_model(expected_count)

        if PRINT_IMAGE_PREPROCESSING:
            logBoth('logDebug', _src, f"[CheckBung] Testing gammas in order: {gamma_sequence}", MessageType.GENERAL)
            logBoth('logDebug', _src, f"[CheckBung] Will stop as soon as definitive pattern found", MessageType.GENERAL)

        # Helper function for parallel preprocessing
        def preprocess_single_gamma(gamma):
            """Preprocess a single gamma variant."""
            return segmenter._preprocess_image(anImage_rgb, gamma)

        # CHANGES 460: the masks GAMMAS_BATCH gammas at a time on ModelManager's model sets (BungSegmenter.GammaBatches);
        # this loop judges the gammas in the same order and stops where it did before
        batches = BS_MODULE.GammaBatches(segmenter, gamma_sequence, preprocess_single_gamma)

        # STEP 2: LAZY EVALUATION with parallel preprocessing
        try:
            # Use ThreadPoolExecutor for parallel preprocessing
            with ThreadPoolExecutor(max_workers=2) as executor:
                future_next = None

                for idx, gamma in enumerate(gamma_sequence):
                    if PRINT_IMAGE_PREPROCESSING:
                        logBoth('logDebug', _src,
                                f"[CheckBung] Processing gamma {gamma} (position {idx + 1}/{len(gamma_sequence)})...",
                                MessageType.GENERAL)

                    # If we have a future from previous iteration, get its result
                    # Otherwise, preprocess current gamma
                    if future_next is not None:
                        preprocessed = future_next.result()
                        if PRINT_IMAGE_PREPROCESSING:
                            logBoth('logDebug', _src, f"[CheckBung] Used parallel-preprocessed gamma {gamma}", MessageType.GENERAL)
                    else:
                        preprocessed = preprocess_single_gamma(gamma)
                        if PRINT_IMAGE_PREPROCESSING:
                            logBoth('logDebug', _src, f"[CheckBung] Preprocessed gamma {gamma}", MessageType.GENERAL)

                    # Start preprocessing NEXT gamma in parallel while GPU is busy
                    # (if there is a next gamma)
                    if idx + 1 < len(gamma_sequence):
                        next_gamma = gamma_sequence[idx + 1]
                        future_next = executor.submit(preprocess_single_gamma, next_gamma)
                        if PRINT_IMAGE_PREPROCESSING:
                            logBoth('logDebug', _src, f"[CheckBung] Started parallel preprocessing of gamma {next_gamma}", MessageType.GENERAL)
                    else:
                        future_next = None

                    # Run GPU segmentation on current gamma
                    if PRINT_BATCH_SEGMENTATION:
                        logBoth('logDebug', _src, f"[CheckBung] Running GPU segmentation on gamma {gamma}...", MessageType.GENERAL)

                    # Process single gamma
                    detected_count, components, found_definitive = \
                        segmenter.segment_holes_single(
                            preprocessed,
                            gamma,
                            expected_count=expected_count,
                            model_type=model,
                            generated=batches.masksFor(idx, preprocessed)
                        )

                    if PRINT_BATCH_SEGMENTATION:
                        logBoth('logDebug', _src, f"[CheckBung] Result for gamma {gamma}:", MessageType.GENERAL)
                        logBoth('logDebug', _src, f"  Detected count: {detected_count}", MessageType.GENERAL)
                        logBoth('logDebug', _src, f"  Expected count: {expected_count}", MessageType.GENERAL)
                        logBoth('logDebug', _src, f"  Definitive pattern: {found_definitive}", MessageType.GENERAL)

                    # SUCCESS CRITERIA:
                    # - Count must match expected
                    # - Must have found definitive pattern (geometry validated)
                    success = (detected_count == expected_count and found_definitive)

                    # SPECIAL CASE: If expected 2 but found valid 4-hole square
                    # This is a FAIL (wrong model type - should be DOST not DOSTPLUS)
                    if expected_count == 2 and detected_count == 4 and found_definitive:
                        if PRINT_SUCCESS_EVALUATION:
                            logBoth('logError', _src,
                                    f"[CheckBung] ✗ FAIL - Found 4-hole DOST pattern but expected 2-hole DOSTPLUS",
                                    MessageType.ISSUE)
                        success = False

                    # Check for definitive result (success OR definitive failure)
                    if found_definitive:
                        if success:
                            if PRINT_SUCCESS_EVALUATION:
                                logBoth('logInfo', _src,
                                        f"[CheckBung] ✓ SUCCESS - Count {detected_count} matches expected with valid geometry",
                                        MessageType.SUCCESS)
                                logBoth('logInfo', _src,
                                        f"[CheckBung] >>> WINNER: Gamma {gamma} (stopped at position {idx + 1}/{len(gamma_sequence)}) <<<",
                                        MessageType.SUCCESS)
                        else:
                            if PRINT_SUCCESS_EVALUATION:
                                logBoth('logError', _src,
                                        f"[CheckBung] ✗ FAIL - Count {detected_count} != expected {expected_count} OR invalid geometry",
                                        MessageType.ISSUE)
                                logBoth('logError', _src,
                                        f"[CheckBung] >>> DEFINITIVE FAILURE at gamma {gamma} (stopped at position {idx + 1}/{len(gamma_sequence)}) <<<",
                                        MessageType.ISSUE)

                        # Cancel any pending preprocessing (early termination!)
                        if future_next is not None:
                            cancelled = future_next.cancel()
                            if cancelled and PRINT_IMAGE_PREPROCESSING:
                                logBoth('logDebug', _src,
                                        f"[CheckBung] Cancelled preprocessing of gamma {gamma_sequence[idx + 1]} (not needed)",
                                        MessageType.GENERAL)

                        # Seating (after the hole pattern passed; vision.<model>.bung.seating.check)
                        seating = None
                        if success and BS_MODULE.SEATING_CHECK:
                            try:
                                seating = (BS_MODULE.check_bung_seating_on_hub_centre(anImage_rgb, components, hub, model)
                                           if hub is not None else
                                           BS_MODULE.check_bung_seating(anImage_rgb, components, model))
                            except Exception as e:
                                seating = dict(seated=False, reason=f"segmenter error: {e}", face_contour=None)
                            success = bool(seating["seated"])
                            logBoth('logInfo' if success else 'logError', _src,
                                    f"[CheckBung] Seating: {'SEATED' if success else 'NOT SEATED'} - {seating['reason']}",
                                    MessageType.SUCCESS if success else MessageType.ISSUE)
                        # The annulus check (CHANGES 368, vision.<model>.bung.annulus.check): the last step for a
                        # bung OK till then - the ring between the bung and the hub's holes present and unbroken
                        annulus = None
                        breach = None
                        if success and BungAnnulus_v2.breachOn(model):
                            # CHANGES 372 / 373: the bung's mask inside the circle 5 px within the hub-hole circle on its east / south /
                            # west faces - in place of the annulus
                            ox = BS_MODULE.OUTER_DISC_CENTER[0] - BS_MODULE.INNER_DISC_RADIUS
                            oy = BS_MODULE.OUTER_DISC_CENTER[1] - BS_MODULE.INNER_DISC_RADIUS
                            holePoints = [(float(c[0]) + ox, float(c[1]) + oy) for c, _ in components]
                            centre = ((disc["cx"], disc["cy"]) if disc is not None else
                                      (float(BS_MODULE.OUTER_DISC_CENTER[0]), float(BS_MODULE.OUTER_DISC_CENTER[1])))
                            try:
                                breach = BungAnnulus_v2.check(anImage, centre, holePoints, (seating or {}).get("hub"),
                                                              model)
                            except Exception as e:
                                breach = dict(ok=False, reason=f"breach check error: {e}", bung=None, breach=None)
                            success = bool(breach["ok"])
                            logBoth('logInfo' if success else 'logError', _src,
                                    f"[CheckBung] Breach: {'OK' if success else 'NOT OK'} - {breach['reason']}",
                                    MessageType.SUCCESS if success else MessageType.ISSUE)
                        # CHANGES 373 (Uddi 2026-12-05): the annulus check is not run for either model - the breach check above
                        # (BungAnnulus_v2) replaces it. Kept, commented out:
                        # elif success and BungAnnulus.annulusOn(model):
                        #     known = hub if hub is not None else (seating or {}).get("hub")
                        #     try:
                        #         annulus = BungAnnulus.check(anImage, model, known)
                        #     except Exception as e:
                        #         annulus = dict(ok=False, reason=f"annulus error: {e}", annulus=None, hub=None)
                        #     success = bool(annulus["ok"])
                        #     logBoth('logInfo' if success else 'logError', _src,
                        #             f"[CheckBung] Annulus: {'OK' if success else 'NOT OK'} - {annulus['reason']}",
                        #             MessageType.SUCCESS if success else MessageType.ISSUE)
                        logBoth('logInfo', _src,
                                f"[CheckBung] summary: {'OK' if success else 'NOT OK'} - model {model}, {detected_count} holes "
                                f"(expected {expected_count}), gamma {gamma}"
                                + (f", seating: {seating['reason']}" if seating is not None else "")
                                + (f", annulus: {annulus['reason']}" if annulus is not None else "")
                                + (f", breach: {breach['reason']}" if breach is not None else ""), MessageType.GENERAL)

                        # The result picture (CHANGES 368): hub-hole circle blue, reference oval yellow, the bung's
                        # holes green with red centres, the annulus green / red
                        result_image = drawBungPicture(anImage_rgb, components, seating, annulus, hub, model,
                                                       breach=breach)

                        if PRINT_RESULT_PAINTING:
                            logBoth('logDebug', _src, f"[CheckBung] Painted {len(components)} masks on image", MessageType.GENERAL)

                        # Convert back to BGR for OpenCV, then crop
                        result_bgr = cv2.cvtColor(result_image, cv2.COLOR_RGB2BGR)

                        return _maybe_crop(result_bgr), success, gamma

                    # No definitive result yet, continue to next gamma
                    else:
                        if PRINT_BATCH_SEGMENTATION:
                            logBoth('logDebug', _src, f"[CheckBung] Gamma {gamma}: No definitive pattern - trying next gamma", MessageType.GENERAL)

                # If we get here, no gamma produced definitive result
                if PRINT_SUCCESS_EVALUATION:
                    logBoth('logError', _src, f"[CheckBung] ✗ FAIL - No definitive pattern found in any gamma", MessageType.ISSUE)

                no_pattern = drawBungPicture(anImage_rgb, [], None, None, hub, model)   # no pattern: the hub circle only (if found)
                result_bgr = cv2.cvtColor(no_pattern, cv2.COLOR_RGB2BGR)
                return _maybe_crop(result_bgr), False, None

        except Exception as e:
            if PRINT_BATCH_SEGMENTATION:
                logBoth('logError', _src, f"[CheckBung] Segmentation failed: {e}", MessageType.PROBLEM)
                import traceback
                traceback.print_exc()
            return _maybe_crop(cv2.cvtColor(anImage_rgb, cv2.COLOR_RGB2BGR)), False, None

    # ------------------------------------------------------------------ CHANGES 461 (Uddi 2026-12-12)

    lastTrace: Dict[str, Any] = {}      # the last checkCapPressBung_Combined's steps and times (dry runs, test windows)

    @staticmethod
    def checkCapPressBung(
            anImage: np.ndarray,
            componentQRCode: str | None = None,
            bearing_geometry: Optional[Dict[str, Any]] = None
    ) -> Tuple[np.ndarray | None, bool, None | float]:
        """The bung check before the cap press (state 24): vision.bung.check.method "combined" = checkCapPressBung_Combined
        (CHANGES 461 - 464; the default on both machines), "old" = checkCapPressBung_Old (the check until CHANGES 460). Same
        arguments and result. CheckNoCapBung.checkComponentPressBung (state 13) follows the same key since CHANGES 465."""
        if SAM_AVAILABLE and BS_MODULE.bungCheckMethod() == "old":
            return CheckBung.checkCapPressBung_Old(anImage, componentQRCode, bearing_geometry)
        return CheckBung.checkCapPressBung_Combined(anImage, componentQRCode, bearing_geometry)

    @staticmethod
    def checkCapPressBung_Combined(
            anImage: np.ndarray,
            componentQRCode: str | None = None,
            bearing_geometry: Optional[Dict[str, Any]] = None,
            owner: Optional[type] = None,
            saveRhsPicture: bool = False
    ) -> Tuple[np.ndarray | None, bool, None | float]:
        """checkCapPressBung_Old's steps and verdicts with (Uddi 2026-12-12):
          1. the hub's holes, the hub centre and the bung's holes from ONE segmentation per gamma
             (FindHubHoles.findHolesForBungCheck: SAMSegmentation_v0.996's picture and generator, gammas 2, 6, 3, 4, 1,
             7, three at a time on ModelManager's model sets) - started on this cycle's checkHub() centre, else on
             vision.hubholes.bungcheck.default.centre (644, 342);
          2. after a bung hole pattern that passed: the seating (model set 1: the top-face prompts, exactly as today)
             and the breach step (model set 0: exactly as today) at the same time; the verdict combined as today -
             the breach step's result counts only for a seated bung (vision.bung.check.seating.breach.parallel False:
             one after the other on one set).
        Everything after the masks (the rules, limits, log lines, the result picture) is checkCapPressBung_Old's.
        CHANGES 465: also the bung check before the component press (state 13) - CheckNoCapBung.checkComponentPressBung passes
        owner=CheckNoCapBung (its name in the log lines, its source, its lastTrace, its _crop300) and saveRhsPicture=True
        (an RHS part's picture saved as "NoCapBung", as checkComponentPressBung_Old does); None = CheckBung (state 24)."""
        owner = CheckBung if owner is None else owner
        label = owner.__name__
        import sys as _sys
        _src = getFullyQualifiedName(_sys.modules[owner.__module__].__file__, owner)
        t0 = time.perf_counter()
        trace: Dict[str, Any] = dict(method="combined", times={})
        owner.lastTrace = trace
        crop_center = bearing_geometry["center"] if bearing_geometry is not None else None

        def _maybe_crop(bgr_img: np.ndarray) -> np.ndarray:
            if crop_center is not None:
                return owner._crop300(bgr_img, crop_center)
            return bgr_img

        def _done(picture, ok, gamma, verdict_reason):
            trace.update(ok=bool(ok), gamma=gamma, reason=verdict_reason)
            trace["times"]["total"] = time.perf_counter() - t0
            return picture, ok, gamma

        if anImage is None:
            return _done(None, False, None, "no picture")
        if componentQRCode is None:
            return _done(_maybe_crop(anImage), False, None, "no QR code")
        segmenter = BungSegmenter.get_instance() if SAM_AVAILABLE else None
        if segmenter is None:
            logBoth('logError', _src, f"[{label}] Segmenter not available", MessageType.ISSUE)
            return _done(_maybe_crop(anImage), False, None, "segmenter not available")
        try:
            model, lhs_rhs, tonnage = getModel_LHSRHS_AndTonnage(componentQRCode)
            if saveRhsPicture and lhs_rhs == "RHS":
                saveImage(anImage, "NoCapBung")
            # CHANGES 501: DOSTPLUS to the 4-hole bung (DOST's bung for both models) = DOSTPLUS.NoOfHolesInBung=4 - the
            # pattern step then looks for a square on DOSTPLUS too (dostplus.bung.square.* = DOST's values) and a 2-hole
            # bung is NOT OK. No code change; the count also puts DOSTPLUS's 4-hole seating values in force
            # (dostplus.bung.4.seating.face.prompt / .seating.reference.oval / .hubcentre.outside.max, CHANGES 502:
            # BungSegmenter.useDostplusBungHoles) - starting values, to be checked first - checklist in CLAUDE.md.
            expected_count = CosThetaConfigurator.getNoOfHolesInBung(model)
            if expected_count not in (2, 4):
                logBoth('logError', _src, f"[{label}] Unknown model or no {model}.NoOfHolesInBung (2 or 4): {model}",
                        MessageType.ISSUE)
                return _done(_maybe_crop(anImage), False, None, "unknown model")
        except Exception as e:
            logBoth('logError', _src, f"[{label}] Failed to parse QR code: {e}", MessageType.ISSUE)
            return _done(_maybe_crop(anImage), False, None, f"QR code not parsed: {e}")
        trace["model"] = model

        # This model's bung values (vision.<vendor>.<dost|dostplus>.bung.*, CHANGES 215)
        BS_MODULE.useModel(model)

        # 1. the start centre: checkHub()'s of this cycle, else the default
        from camera.FindHubHoles import FindHubHoles
        given = None
        if FindHubHoles.hubCentreProvider is not None:
            try:
                given = FindHubHoles.hubCentreProvider()
            except Exception:
                given = None
        if given and given.get("cx") is not None and given.get("cy") is not None:
            start, fromHubCheck = (float(given["cx"]), float(given["cy"])), True
        else:
            start, fromHubCheck = tuple(float(v) for v in FindHubHoles.BUNGCHECK_DEFAULT_CENTRE), False
        found = FindHubHoles.findHolesForBungCheck(anImage, model, startingCenter=start,
                                                   croppingRadius=int(FindHubHoles.BUNGCHECK_CROP_RADIUS),
                                                   startingCenterFromHubCheck=fromHubCheck, bungHoles=expected_count)
        trace.update(found=found, start=start, startFromHubCheck=fromHubCheck)
        trace["times"].update({f"holes.{k}": v for k, v in found["times"].items() if isinstance(v, float)})
        holes = found["hub"]

        # as checkCapPressBung_Old: DOSTPLUS on the hub centre - the hub's holes not found -> NOT OK; DOST on checkHub()'s
        # centre - neither it nor the hub's holes -> NOT OK
        hub = None
        disc = None
        if BS_MODULE.onHubCentre(model):
            hub = holes
            if not holes.get("found"):
                logBoth('logError', _src, f"[{label}] summary: NOT OK - model {model}, the hub's holes not found "
                        f"({holes.get('reason')}), bung not checked", MessageType.ISSUE)
                return _done(_maybe_crop(anImage), False, None, "the hub's holes not found")
        if BS_MODULE.onHubCheckCentre(model):
            if found["disc"] is None:
                reason = (f"no hub centre from checkHub() in this cycle, and the hub's holes not found in this picture "
                          f"({holes.get('reason')})")
                logBoth('logError', _src, f"[{label}] summary: NOT OK - model {model}, {reason}, bung not checked",
                        MessageType.ISSUE)
                return _done(_maybe_crop(anImage), False, None, reason)
            disc = found["disc"]
            logBoth('logInfo', _src, f"[{label}] Disc: disc centred on ({disc['cx']:.1f}, {disc['cy']:.1f}) from "
                    f"{disc['source']}", MessageType.GENERAL)

        anImage_rgb = cv2.cvtColor(anImage, cv2.COLOR_BGR2RGB)
        bung = found["bung"]
        if bung is None:
            logBoth('logError', _src, f"[{label}] ✗ FAIL - No definitive pattern found in any gamma ({found['bungReason']})",
                    MessageType.ISSUE)
            no_pattern = drawBungPicture(anImage_rgb, [], None, None, hub, model)
            return _done(_maybe_crop(cv2.cvtColor(no_pattern, cv2.COLOR_RGB2BGR)), False, None, "no definitive pattern")
        detected_count, components, gamma = bung["count"], bung["components"], bung["gamma"]
        success = detected_count == expected_count
        if expected_count == 2 and detected_count == 4:
            logBoth('logError', _src, f"[{label}] ✗ FAIL - Found 4-hole DOST pattern but expected 2-hole DOSTPLUS",
                    MessageType.ISSUE)
            success = False
        elif not success:
            logBoth('logError', _src, f"[{label}] ✗ FAIL - Count {detected_count} != expected {expected_count} OR "
                    f"invalid geometry", MessageType.ISSUE)
        else:
            logBoth('logInfo', _src, f"[{label}] ✓ SUCCESS - Count {detected_count} matches expected with valid "
                    f"geometry (gamma {gamma:g})", MessageType.SUCCESS)

        # 2. the seating and the breach step at the same time
        seating = None
        annulus = None
        breach = None
        runSeating = success and BS_MODULE.SEATING_CHECK
        runBreach = success and BungAnnulus_v2.breachOn(model)
        if runSeating or runBreach:
            ox = BS_MODULE.OUTER_DISC_CENTER[0] - BS_MODULE.INNER_DISC_RADIUS
            oy = BS_MODULE.OUTER_DISC_CENTER[1] - BS_MODULE.INNER_DISC_RADIUS
            holePoints = [(float(c[0]) + ox, float(c[1]) + oy) for c, _ in components]
            centre = ((disc["cx"], disc["cy"]) if disc is not None else
                      (float(BS_MODULE.OUTER_DISC_CENTER[0]), float(BS_MODULE.OUTER_DISC_CENTER[1])))

            def step(mset, what):
                t = time.perf_counter()
                try:
                    if what == "breach" and BS_MODULE.BUNG_CHECK_BREACH_BATCHED:       # CHANGES 462: v5's speed
                        value = BungAnnulus_v2.checkBatched(
                            anImage, centre, holePoints, holes, model, predictor=mset["pred"], yolo=mset["yolo"],
                            boxBatch=int(FindHubHoles.BUNGCHECK_BOX_BATCH),
                            pointBatch=int(FindHubHoles.BUNGCHECK_POINT_BATCH), device=str(mset.get("device", "")),
                            stream=mset.get("stream"))
                    elif what == "breach":                   # CHANGES 463: its stages timed (same calls, same masks)
                        stageTimes, stageCalls = {}, {}
                        value = BungAnnulus_v2.check(
                            anImage, centre, holePoints, holes, model,
                            predictor=_TimedPredictor(mset["pred"], stageTimes, stageCalls),
                            yolo=_TimedYolo(mset["yolo"], stageTimes) if mset["yolo"] is not None else None)
                        value["stageTimes"], value["stageCalls"] = stageTimes, stageCalls
                    elif hub is not None:
                        value = BS_MODULE.withSeatingPredictor(mset["pred"], BS_MODULE.check_bung_seating_on_hub_centre,
                                                               anImage_rgb, components, hub, model)
                    else:
                        value = BS_MODULE.withSeatingPredictor(mset["pred"], BS_MODULE.check_bung_seating_from_holes,
                                                               anImage_rgb, components, model, holes)
                except Exception as e:
                    value = (dict(ok=False, reason=f"breach check error: {e}", bung=None, breach=None) if what == "breach"
                             else dict(seated=False, reason=f"segmenter error: {e}", face_contour=None))
                return value, time.perf_counter() - t

            from camera.ModelManager import ModelManager
            steps = (["breach"] if runBreach else []) + (["seating"] if runSeating else [])
            t = time.perf_counter()
            results, note = ModelManager.get_instance().runParallel(
                step, steps, parallel=bool(BS_MODULE.BUNG_CHECK_SEATING_BREACH_PARALLEL) and len(steps) > 1)
            trace["times"]["seating+breach"] = time.perf_counter() - t
            if note:
                logBoth('logWarning', _src, f"[{label}] {note}", MessageType.RISK)
            byName = dict(zip(steps, results))
            if "seating" in byName:
                seating, trace["times"]["seating"] = byName["seating"]
                success = bool(seating["seated"])
                logBoth('logInfo' if success else 'logError', _src,
                        f"[{label}] Seating: {'SEATED' if success else 'NOT SEATED'} - {seating['reason']}",
                        MessageType.SUCCESS if success else MessageType.ISSUE)
            if "breach" in byName:
                computed, trace["times"]["breach"] = byName["breach"]
                trace["breachComputed"] = computed
                if computed.get("stageTimes") is not None:     # CHANGES 463: where the breach step's time goes
                    st, sc = computed["stageTimes"], computed.get("stageCalls", {})
                    for k in ("setimage", "yolo", "boxes", "grid"):
                        trace["times"][f"breach.{k}"] = float(st.get(k, 0.0))
                    trace["times"]["breach.rest"] = max(0.0, trace["times"]["breach"] - sum(st.values()))
                    counts = computed.get("counts") or {}
                    logBoth('logInfo', _src,
                            f"[{label}] Breach times: set_image {st.get('setimage', 0.0):.2f} s, YOLO "
                            f"{st.get('yolo', 0.0):.2f} s ({counts.get('boxes', 0)} boxes), boxes {st.get('boxes', 0.0):.2f} s "
                            f"({sc.get('boxes', 0)} calls, {counts.get('box_masks', 0)} masks kept), grid "
                            f"{st.get('grid', 0.0):.2f} s ({sc.get('grid', 0)} points, {counts.get('grid_masks', 0)} masks "
                            f"kept), the rest {trace['times']['breach.rest']:.2f} s, breach {trace['times']['breach']:.2f} s"
                            + (" (beside the seating step)" if len(steps) > 1 and BS_MODULE.BUNG_CHECK_SEATING_BREACH_PARALLEL
                               else ""), MessageType.GENERAL)
                if success:                              # as checkCapPressBung_Old: the breach step only for a seated bung
                    breach = computed
                    success = bool(breach["ok"])
                    logBoth('logInfo' if success else 'logError', _src,
                            f"[{label}] Breach: {'OK' if success else 'NOT OK'} - {breach['reason']}",
                            MessageType.SUCCESS if success else MessageType.ISSUE)
                else:
                    logBoth('logInfo', _src, f"[{label}] Breach (computed beside the seating, not used - NOT SEATED): "
                            f"{'OK' if computed['ok'] else 'NOT OK'} - {computed['reason']}", MessageType.GENERAL)
            ModelManager.freeGpuCache()
        logBoth('logInfo', _src,
                f"[{label}] summary: {'OK' if success else 'NOT OK'} - model {model}, {detected_count} holes "
                f"(expected {expected_count}), gamma {gamma}"
                + (f", seating: {seating['reason']}" if seating is not None else "")
                + (f", breach: {breach['reason']}" if breach is not None else "")
                + f" (combined check, {time.perf_counter() - t0:.2f} s)", MessageType.GENERAL)
        trace.update(seating=seating, breach=breach)
        result_image = drawBungPicture(anImage_rgb, components, seating, annulus, hub, model, breach=breach)
        return _done(_maybe_crop(cv2.cvtColor(result_image, cv2.COLOR_RGB2BGR)), success, gamma,
                     (seating or {}).get("reason") or "")

    # ------------------------------------------------------------------ CHANGES 466: the old names, to be replaced
    # One-line wrappers so that callers outside this repository keep working (Uddi 2026-12-12: "Eventually, they need
    # to be replaced"). Every caller in the repository uses the new names.

    @staticmethod
    def checkBung(anImage: np.ndarray, componentQRCode: str | None = None,
            bearing_geometry: Optional[Dict[str, Any]] = None) -> Tuple[np.ndarray | None, bool, None | float]:
        """Old name of checkCapPressBung (CHANGES 466)."""
        return CheckBung.checkCapPressBung(anImage, componentQRCode, bearing_geometry)

    @staticmethod
    def checkBung_Old(anImage: np.ndarray, componentQRCode: str | None = None,
            bearing_geometry: Optional[Dict[str, Any]] = None) -> Tuple[np.ndarray | None, bool, None | float]:
        """Old name of checkCapPressBung_Old (CHANGES 466)."""
        return CheckBung.checkCapPressBung_Old(anImage, componentQRCode, bearing_geometry)

    @staticmethod
    def checkBung_Combined(anImage: np.ndarray, componentQRCode: str | None = None,
            bearing_geometry: Optional[Dict[str, Any]] = None, owner: Optional[type] = None,
            saveRhsPicture: bool = False) -> Tuple[np.ndarray | None, bool, None | float]:
        """Old name of checkCapPressBung_Combined (CHANGES 466)."""
        return CheckBung.checkCapPressBung_Combined(anImage, componentQRCode, bearing_geometry, owner=owner, saveRhsPicture=saveRhsPicture)


def test_checkBung():
    """Test function for CheckBung v2.0."""

    print("CheckBung v2.0 Test - V0.7 PIPELINE WITH FIXED GAMMA SEQUENCE")
    print("=" * 80)

    # Test folder path
    test_folder = "C:/AshokLeylandImages/DOSTPLUS/LHS/"  # Adjust as needed

    # Output directory
    output_dir = "C:/Test/Bung"
    os.makedirs(output_dir, exist_ok=True)
    print(f"✓ Output directory: {output_dir}")

    # Get all image files
    image_extensions = ['.png', '.jpg', '.jpeg', '.bmp']
    all_files = []

    if os.path.exists(test_folder):
        for ext in image_extensions:
            all_files.extend(Path(test_folder).glob(f'*{ext}'))

        # Filter for bung images
        test_files = [f for f in all_files if 'bung' in f.name.lower()]

        print(f"✓ Found {len(test_files)} bung image files")
        print(f"  Folder: {test_folder}")
    else:
        print(f"✗ Folder not found: {test_folder}")
        test_files = []

    if not test_files:
        print("No test files found. Exiting.")
        return

    # Test QR codes
    # DOST - expects 4 holes
    dost_qr = "7204838$400112VA1D$11770$09.03.2025$C5211701$MEK$40cR4-B$1$SPDL ASSY-KNULH$SNPL-MAT$"

    # DOSTPLUS - expects 2 holes
    dostplus_qr = "8201206$400112VA1C$11770$09.03.2025$C5211701$MEK$40Cr4-B$1$SPDL ASSY-KNULH$SNPL-MAT$"

    # Choose based on folder
    test_qr = dost_qr if 'DOST' in test_folder and 'DOSTPLUS' not in test_folder else dostplus_qr

    print(f"\nUsing QR code: {test_qr[:50]}...")

    # Process each file
    results_summary = []

    for idx, test_file in enumerate(test_files, 1):
        print(f"\n{'=' * 80}")
        print(f"[{idx}/{len(test_files)}] Processing: {test_file.name}")
        print(f"{'=' * 80}")

        # Load image
        test_image = cv2.imread(str(test_file))
        if test_image is None:
            print(f"  ✗ Failed to load image")
            results_summary.append((test_file.name, False, None, None))
            continue

        print(f"  ✓ Loaded image: {test_image.shape}")

        # Run check
        start_time = time.time()

        result_img, success, gamma_used = CheckBung.checkCapPressBung(
            test_image,
            componentQRCode=test_qr
        )

        elapsed_time = time.time() - start_time

        status = '✓ SUCCESS' if success else '✗ FAIL'
        print(f"  Result: {status}")
        print(f"  Time: {elapsed_time:.3f}s")
        print(f"  Gamma: {gamma_used}")

        # Save result
        if result_img is not None:
            output_filename = os.path.join(output_dir, f"result_{test_file.stem}.png")
            cv2.imwrite(output_filename, result_img)
            print(f"  ✓ Saved: {output_filename}")

        results_summary.append((test_file.name, success, elapsed_time, gamma_used))

    # Final Summary
    print(f"\n{'=' * 80}")
    print("FINAL SUMMARY")
    print(f"{'=' * 80}")
    print(f"Total files processed: {len(test_files)}")
    print()

    passed = sum(1 for _, success, _, _ in results_summary if success)
    failed = len(results_summary) - passed

    print(f"PASS: {passed}/{len(results_summary)}")
    print(f"FAIL: {failed}/{len(results_summary)}")
    print()

    print("Detailed Results:")
    print(f"{'File':<50} {'Result':<8} {'Time':<8} {'Gamma':<8}")
    print("-" * 80)
    for filename, success, elapsed, gamma in results_summary:
        result_str = 'PASS' if success else 'FAIL'
        time_str = f"{elapsed:.2f}s" if elapsed else 'N/A'
        gamma_str = f"{gamma:.2f}" if gamma is not None else 'N/A'
        print(f"{filename:<50} {result_str:<8} {time_str:<8} {gamma_str:<8}")

    print(f"{'=' * 80}")


# Uncomment to run tests
# if __name__ == "__main__":
#     test_checkBung()