"""
ModelManager.py - Singleton manager for shared MobileSAM and YOLO models.

This ensures only ONE set of models is loaded into GPU memory,
shared across CheckBung, CheckHubAndBottomBearing, and CheckNutAndPlateWasher.

GPU Memory Savings:
- BEFORE: 3 separate model sets = ~9-12 GB GPU memory
- AFTER: 1 shared model set = ~3-4 GB GPU memory
- SAVINGS: ~6-8 GB!

=================================================
Recommended Standardized Pattern
=================================================

from camera.ModelManager import ModelManager

class MySegmenter:
    def __init__(self):
        # 1. Get ModelManager singleton
        self.model_manager = ModelManager.get_instance()

        # 2. Get device
        self.device = self.model_manager.get_device()
        print(f"Using device: {self.device}")

        # 3. Get shared SAM predictor
        self.sam_predictor = self.model_manager.get_sam_predictor()

        # 4. Get shared YOLO model
        self.yolo_model = self.model_manager.get_yolo_model()

        # 5. Create mask generator with shared models
        self.mask_generator = MobileSAMv2AutomaticMaskGenerator(
            sam_predictor=self.sam_predictor,
            yolo_model=self.yolo_model,
            ...
        )

=================================================
Testing Verification
=================================================

# Test in Python console or test script:
from camera.ModelManager import ModelManager

# Create multiple instances
mm1 = ModelManager.get_instance()
mm2 = ModelManager.get_instance()

# Verify same instance
print(f"Same instance: {mm1 is mm2}")  # Should print: True
print(f"ID mm1: {id(mm1)}")
print(f"ID mm2: {id(mm2)}")  # Should be same as mm1

# Load models once
mm1.load_models()

# Verify models are shared
print(f"Same SAM: {mm1.sam_model is mm2.sam_model}")  # Should print: True
print(f"Same YOLO: {mm1.yolo_model is mm2.yolo_model}")  # Should print: True

=================================================
Memory Verification
=================================================

import torch

# Before creating any segmenters
torch.cuda.reset_peak_memory_stats()

# Create all three segmenters
from camera.BungSegmenter import CheckBung
from camera.HubAndBearingSegmenter import CheckHubAndBottomBearing
from camera.HexagonNutDetector import NutDetector

bung = CheckBung()
hub = CheckHubAndBottomBearing(mobile_sam_path="...", yolo_path="...")
nut = NutDetector()

# Check memory
allocated = torch.cuda.memory_allocated() / 1024**3
print(f"GPU Memory Allocated: {allocated:.2f} GB")
# Should be ~3.3-3.5 GB, not 9-12 GB

"""

# ============================================================================
# NUITKA COMPATIBILITY PATCH - MUST BE FIRST!
# ============================================================================
# Fix for "TypeError: Plain typing.Self is not valid as type argument"
# This occurs when Nuitka tries to freeze PyTorch/Ultralytics imports
from utils.SuppressedExceptions import noteSuppressed   # logs exceptions that are caught and ignored
import sys
import threading
import typing

from utils.CosThetaPrintUtils import printBoldGreen,printBoldRed,printBoldBlue, printBold

# Patch typing.Self for Python < 3.11 or Nuitka compatibility
if not hasattr(typing, 'Self'):
    # Python < 3.11: Add Self as TypeVar
    typing.Self = typing.TypeVar('Self')
    printBoldBlue("✓ Added typing.Self compatibility shim")
else:
    # Python >= 3.11: Ensure Self works with Nuitka's frozen imports
    # Check if we're in a frozen/compiled environment (Nuitka)
    if getattr(sys, 'frozen', False) or hasattr(sys, '__compiled__'):
        # In Nuitka, replace typing.Self with a simple TypeVar to avoid _type_check errors
        _SelfTypeVar = typing.TypeVar('_SelfTypeVar')
        typing.Self = _SelfTypeVar
        printBoldBlue("✓ Patched typing.Self for Nuitka frozen environment")

# Additional Nuitka compatibility: Prevent typing module errors during frozen imports
if getattr(sys, 'frozen', False) or hasattr(sys, '__compiled__'):
    # Monkey-patch typing._type_check to be more lenient
    _original_type_check = typing._type_check

    def _lenient_type_check(arg, msg, is_argument=True, module=None, *, allow_special_forms=False):
        """More lenient type checking for Nuitka frozen environment."""
        try:
            return _original_type_check(arg, msg, is_argument, module, allow_special_forms=allow_special_forms)
        except TypeError as e:
            if 'typing.Self' in str(e) or 'Self' in str(arg):
                # Allow Self to pass through without strict type checking
                return arg
            raise

    typing._type_check = _lenient_type_check
    printBoldBlue("✓ Patched typing._type_check for Nuitka compatibility")

# ============================================================================

import concurrent.futures
import os
import time
import warnings
import torch
from typing import Any, Callable, List, Optional, Tuple

from BaseUtils import get_project_root

from logutils.SlaveLoggers import logBoth
from BaseUtils import getFullyQualifiedName
from logutils.Logger import Logger
import logutils.Logger  # noqa: F401 - was "from logutils.Logger import *"; nothing used from it, imported for its import-time effects
import logutils.AbstractSlaveLogger  # noqa: F401 - was "from logutils.AbstractSlaveLogger import *"; nothing used from it, imported for its import-time effects

# CHANGES 459: PyTorch's share of the GPU's memory at most, for the whole process (every check in the vision check worker)
# - past it an out-of-memory error instead of a silent spill into system memory (study v4 / v5, CHANGES 449 (d): 0.8 on the
# 4 GB laptop; Uddi: 0.9 in production, both machines). 0 = no cap. Set before the first model is loaded.
from Configuration import CosThetaConfigurator    # noqa: E402
GPU_MEMORY_FRACTION = CosThetaConfigurator.getTuning("models.gpu.memory.fraction", 0.9, minimum=0.0)
# CHANGES 471 (Uddi 2026-12-12): at least this much of the GPU's memory left to everything else (Windows, the display,
# other programs) - the cap is min(models.gpu.memory.fraction, 1 - this / the card's memory): 0.9 on a 16 GB card, 0.8
# on a 4 GB laptop (study v5's 0.8 there); 0 = the fraction alone
GPU_MEMORY_FREE_MIN_GB = CosThetaConfigurator.getTuning("models.gpu.memory.free.min.gb", 0.8, minimum=0.0)

# --- Add MobileSAM to path ---
_PROJECT_ROOT = get_project_root()
_MOBILESAM_DIR = os.path.join(_PROJECT_ROOT, "models", "MobileSAM")
if os.path.exists(_MOBILESAM_DIR) and _MOBILESAM_DIR not in sys.path:
    sys.path.append(_MOBILESAM_DIR)

# Suppress warnings
warnings.filterwarnings("ignore", category=FutureWarning, module="timm")
warnings.filterwarnings("ignore", category=UserWarning, message="Overwriting .* in registry")

# Torch monkeypatch for PyTorch 2.6+
_original_torch_load = torch.load

def _patched_torch_load(f, map_location=None, pickle_module=None, *, weights_only=None, mmap=None, **kwargs):
    """Patched torch.load that forces weights_only=False for trusted checkpoints."""
    return _original_torch_load(
        f, map_location=map_location, pickle_module=pickle_module,
        weights_only=False, mmap=mmap, **kwargs
    )


torch.load = _patched_torch_load
printBoldBlue("✓ torch.load patched to use weights_only=False")
printBold("=" * 70)
# Load YOLO
from ultralytics import YOLO

# PyTorch 2.6+ safe globals
try:
    if hasattr(torch.serialization, "add_safe_globals"):
        safe_classes = [
            torch.nn.modules.container.Sequential,
            torch.nn.modules.container.ModuleList,
            torch.nn.modules.container.ModuleDict,
        ]
        try:
            from ultralytics.nn.tasks import (
                SegmentationModel, DetectionModel, ClassificationModel,
                PoseModel, OBBModel
            )

            safe_classes.extend([
                SegmentationModel, DetectionModel, ClassificationModel,
                PoseModel, OBBModel,
            ])
        except ImportError:
            try:
                from ultralytics.nn.tasks import SegmentationModel, DetectionModel

                safe_classes.extend([SegmentationModel, DetectionModel])
            except ImportError:
                noteSuppressed()

        torch.serialization.add_safe_globals(safe_classes)
except (ImportError, AttributeError):
    noteSuppressed()

try:
    # Load MobileSAM
    from mobile_sam import sam_model_registry, SamPredictor
    MOBILESAM_AVAILABLE = True
    printBoldGreen("✓ MobileSAM loaded")
except ImportError as e:
    MOBILESAM_AVAILABLE = False
    printBoldRed(f"✗ Failed to load MobileSAM: {e}")

class ModelManager:
    """
    Singleton manager for shared MobileSAM and YOLO models.

    All checker classes (CheckBung, CheckHub, CheckNut) get models from here.
    This ensures only ONE set of models in GPU memory.

    Usage:
        # In BungSegmenter, HubAndBearingSegmenter, HexagonNutDetector:
        model_manager = ModelManager.get_instance()
        sam_predictor = model_manager.get_sam_predictor()
        yolo_model = model_manager.get_yolo_model()
    """

    _instance: Optional['ModelManager'] = None
    _initialized = False
    _load_lock = threading.Lock()
    _sets_lock = threading.Lock()         # CHANGES 459: the model sets (getModelSets); not _load_lock - that is not re-entrant
    _parallel_lock = threading.Lock()     # CHANGES 459: one runParallel at a time
    _gpu_cap_done = False
    _parallelOwner = threading.local()    # CHANGES 459: marks a thread inside runParallel (nested call -> error)
    logSource: str = ""

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(self):
        if ModelManager._initialized:
            return

        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        ModelManager.logSource = getFullyQualifiedName(__file__, __class__)
        logBoth('logInfo', ModelManager.logSource, f"Using device: {self.device}", Logger.GENERAL)

        # Model paths
        self.mobile_sam_path = os.path.join(
            _PROJECT_ROOT, "models", "MobileSAM", "weights", "mobile_sam.pt"
        )
        self.yolo_path = os.path.join(
            _PROJECT_ROOT, "models", "MobileSAM", "MobileSAMv2", "weight", "ObjectAwareModel.pt"
        )

        # Models (loaded lazily)
        self.sam_model = None
        self.sam_predictor = None
        self.yolo_model = None
        self.model_sets: List[dict] = []      # CHANGES 459: getModelSets

        ModelManager._initialized = True

    @classmethod
    def get_instance(cls) -> 'ModelManager':
        """Get the singleton instance."""
        if cls._instance is None:
            cls._instance = ModelManager()
        return cls._instance

    def load_models(self):
        """Load models if not already loaded (thread-safe lazy loading)."""
        with self._load_lock:
            if self.sam_model is not None and self.yolo_model is not None:
                logBoth('logInfo', ModelManager.logSource, "Models already loaded", Logger.GENERAL)
                return

            if not MOBILESAM_AVAILABLE:
                raise ImportError(
                    "mobile_sam module not available. "
                    "Ensure MobileSAM is installed and added to sys.path."
                )

            logBoth('logInfo', ModelManager.logSource, "Loading MobileSAM and YOLO models...", Logger.GENERAL)
            ModelManager.capGpuMemory()

            # Verify model files exist
            if not os.path.exists(self.mobile_sam_path):
                raise FileNotFoundError(f"MobileSAM not found: {self.mobile_sam_path}")
            if not os.path.exists(self.yolo_path):
                raise FileNotFoundError(f"YOLO not found: {self.yolo_path}")

            try:
                self.sam_model = sam_model_registry["vit_t"](checkpoint=self.mobile_sam_path)
                self.sam_model.to(device=self.device)
                self.sam_model.eval()

                # Create sam_predictor
                self.sam_predictor = SamPredictor(self.sam_model)

            except Exception as e:
                logBoth('logTakeAction', ModelManager.logSource, f"Failed to load MobileSAM: {e}", Logger.PROBLEM)
                raise

            # Enable TF32 for Ampere GPUs
            if self.device.type == "cuda":
                if torch.cuda.get_device_properties(0).major >= 8:
                    torch.backends.cuda.matmul.allow_tf32 = True
                    torch.backends.cudnn.allow_tf32 = True
                    logBoth('logInfo', ModelManager.logSource, "Enabled TF32 for Ampere GPU", Logger.SUCCESS)

            try:

                self.yolo_model = YOLO(self.yolo_path, task='detect')
                self._force_yolo_detection_mode(self.yolo_model)
                self.yolo_model.to(self.device)
                logBoth('logInfo', ModelManager.logSource, "YOLO loaded", Logger.SUCCESS)

            except Exception as e:
                logBoth('logTakeAction', ModelManager.logSource, f"Failed to load YOLO: {e}", Logger.PROBLEM)
                raise

            logBoth('logInfo', ModelManager.logSource, "All models loaded successfully", Logger.SUCCESS)

    def _force_yolo_detection_mode(self, yolo_model):
        """Force YOLO model to detection mode (same as BungSegmenter)."""
        try:
            logBoth('logInfo', ModelManager.logSource, "Forcing YOLO to detection mode...", Logger.GENERAL)

            # Step 1: Patch model head
            if hasattr(yolo_model, 'model') and hasattr(yolo_model.model, 'model'):
                model_layers = yolo_model.model.model

                head = None
                for i, layer in enumerate(model_layers):
                    if hasattr(layer, '__class__'):
                        class_name = layer.__class__.__name__
                        if 'Segment' in class_name or 'Detect' in class_name:
                            head = layer
                            break

                if head and 'Segment' in head.__class__.__name__ and not hasattr(head, 'proto'):
                    from ultralytics.nn.modules.head import Detect
                    import types

                    detect_forward = Detect.forward
                    head.forward = types.MethodType(detect_forward, head)
                    head._patched_for_detection = True
                    logBoth('logInfo', ModelManager.logSource, "Replaced forward with Detect.forward()", Logger.SUCCESS)

            # Step 2: Force task in overrides
            if hasattr(yolo_model, 'overrides'):
                yolo_model.overrides['task'] = 'detect'
                logBoth('logInfo', ModelManager.logSource, "Set task='detect' in overrides", Logger.SUCCESS)

            # Step 3: Replace sam_predictor
            if hasattr(yolo_model, 'sam_predictor') and yolo_model.sam_predictor is not None:
                from ultralytics.models.yolo.detect import DetectPredictor

                old_predictor = yolo_model.sam_predictor
                new_predictor = DetectPredictor(overrides=yolo_model.overrides)

                if hasattr(old_predictor, 'model'):
                    new_predictor.model = old_predictor.model
                if hasattr(old_predictor, 'args'):
                    new_predictor.args = old_predictor.args
                if hasattr(old_predictor, 'device'):
                    new_predictor.device = old_predictor.device

                yolo_model.sam_predictor = new_predictor
                logBoth('logInfo', ModelManager.logSource, "Replaced sam_predictor with DetectPredictor", Logger.SUCCESS)

            # Step 4: Set model.task
            if hasattr(yolo_model, 'task'):
                yolo_model.task = 'detect'
                logBoth('logInfo', ModelManager.logSource, "Set model.task='detect'", Logger.SUCCESS)

            # Step 5: Patch checkpoint metadata
            if hasattr(yolo_model, 'ckpt') and yolo_model.ckpt:
                if isinstance(yolo_model.ckpt, dict) and 'train_args' in yolo_model.ckpt:
                    if hasattr(yolo_model.ckpt['train_args'], 'task'):
                        yolo_model.ckpt['train_args'].task = 'detect'
                        logBoth('logInfo', ModelManager.logSource, "Updated checkpoint metadata task", Logger.SUCCESS)

            logBoth('logInfo', ModelManager.logSource, "Successfully forced detection mode", Logger.SUCCESS)

        except Exception as e:
            logBoth('logTakeNote', ModelManager.logSource, f"Warning during YOLO patching: {e}", Logger.RISK)
            import traceback
            traceback.print_exc()

    def get_sam_predictor(self):
        """Get the SAM sam_predictor (loads models if needed)."""
        if self.sam_predictor is None:
            self.load_models()
        return self.sam_predictor

    def get_yolo_model(self):
        """Get the YOLO model (loads models if needed)."""
        if self.yolo_model is None:
            self.load_models()
        return self.yolo_model

    def get_device(self):
        """Get the device (cuda/cpu)."""
        return self.device

    def get_sam_model(self):
        """Get the SAM model for creating custom predictors (thread-safe)."""
        if self.sam_model is None:
            self.load_models()
        return self.sam_model

    # ------------------------------------------------------------------------------------- CHANGES 459: model sets
    @staticmethod
    def capGpuMemory() -> None:
        """PyTorch's share of the GPU's memory capped at models.gpu.memory.fraction (0.9; 0 = no cap), once per process,
        before the first model is loaded - study v5's cap (CHANGES 449 (d)), for every check of this process."""
        if ModelManager._gpu_cap_done:
            return
        ModelManager._gpu_cap_done = True
        if not torch.cuda.is_available() or not (0.0 < float(GPU_MEMORY_FRACTION) <= 1.0):
            if float(GPU_MEMORY_FRACTION) > 1.0:
                logBoth('logWarning', ModelManager.logSource, f"models.gpu.memory.fraction {GPU_MEMORY_FRACTION} > 1 - no "
                                                              f"GPU memory cap", Logger.RISK)
            return
        total = torch.cuda.get_device_properties(0).total_memory / 1024 ** 3
        fraction = ModelManager.gpuMemoryFraction(total)
        torch.cuda.set_per_process_memory_fraction(fraction, 0)
        logBoth('logInfo', ModelManager.logSource, f"PyTorch capped at {fraction:.0%} of the GPU's {total:.1f} GB "
                                                   f"({fraction * total:.2f} GB; models.gpu.memory.fraction "
                                                   f"{float(GPU_MEMORY_FRACTION):g}, at least "
                                                   f"{float(GPU_MEMORY_FREE_MIN_GB):g} GB left free)", Logger.GENERAL)

    @staticmethod
    def gpuMemoryFraction(totalGb: float) -> float:
        """CHANGES 471: PyTorch's share of a card of totalGb GB - models.gpu.memory.fraction, but never so much that less
        than models.gpu.memory.free.min.gb stays free: min(fraction, 1 - free / total), not below 0.1."""
        fraction = float(GPU_MEMORY_FRACTION)
        free = float(GPU_MEMORY_FREE_MIN_GB)
        if free > 0 and totalGb > 0:
            fraction = min(fraction, 1.0 - free / float(totalGb))
        return max(0.1, fraction)

    def _loadModelSet(self, k: int) -> dict:
        """One model set exactly as study v5's loadSet: its own MobileSAM model (vit_t, mobile_sam.pt) and predictor, its own
        YOLO (detection mode forced; None where the weights are missing - grid points only), its own CUDA stream."""
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        m = sam_model_registry["vit_t"](checkpoint=self.mobile_sam_path)
        m.to(dev).eval()
        pred = SamPredictor(m)
        yolo = None
        if os.path.isfile(self.yolo_path):
            try:
                yolo = YOLO(self.yolo_path, task="detect")
                self._force_yolo_detection_mode(yolo)
                yolo.to(dev)
            except Exception as e:
                logBoth('logWarning', ModelManager.logSource, f"Model set {k}: YOLO not loaded ({e}) - grid points only",
                        Logger.RISK)
        else:
            logBoth('logWarning', ModelManager.logSource, f"Model set {k}: no YOLO weights ({self.yolo_path}) - grid "
                                                          f"points only", Logger.RISK)
        stream = torch.cuda.Stream() if dev == "cuda" else None
        return dict(k=k, pred=pred, yolo=yolo, device=dev, stream=stream)

    def getModelSets(self, n: int) -> List[dict]:
        """n model sets (study v5's modelSets): each its own MobileSAM + predictor, YOLO and CUDA stream, so that n
        threads can run MobileSAM + YOLO at the same time. Built once (more when more are asked for) and kept; separate
        from the shared predictor / YOLO the other checks use, which are not touched."""
        if not MOBILESAM_AVAILABLE:
            raise ImportError("mobile_sam module not available")
        with ModelManager._sets_lock:
            if len(self.model_sets) < n:
                ModelManager.capGpuMemory()
                t0 = time.perf_counter()
                while len(self.model_sets) < n:
                    self.model_sets.append(self._loadModelSet(len(self.model_sets)))
                mem = f", GPU memory {torch.cuda.memory_allocated() / 1024 ** 3:.2f} GB" if torch.cuda.is_available() else ""
                logBoth('logInfo', ModelManager.logSource, f"{len(self.model_sets)} model sets (MobileSAM + YOLO) on "
                        f"{self.model_sets[0]['device']} in {time.perf_counter() - t0:.1f} s{mem}",
                        Logger.GENERAL)
            return self.model_sets[:n]

    @staticmethod
    def isOutOfMemory(e: BaseException) -> bool:
        """A CUDA out-of-memory error (torch.OutOfMemoryError; older PyTorch: a RuntimeError saying so) - study v5's _isOom."""
        return isinstance(e, getattr(torch, "OutOfMemoryError", ())) or "out of memory" in str(e).lower()

    @staticmethod
    def freeGpuCache() -> Optional[Tuple[float, float, float]]:
        """PyTorch's cached GPU blocks given back (study v5's freeGpuCache): (reserved before GB, after GB, seconds), or
        None without a CUDA GPU."""
        if not torch.cuda.is_available():
            return None
        t = time.perf_counter()
        before = torch.cuda.memory_reserved() / 1024 ** 3
        torch.cuda.empty_cache()
        return before, torch.cuda.memory_reserved() / 1024 ** 3, time.perf_counter() - t

    def runParallel(self, fn: Callable[[dict, Any], Any], items: List[Any], parallel: bool = True) -> Tuple[List[Any], Optional[str]]:
        """The framework for vision checks that work on several pictures at once (CHANGES 459; study v5's samStage).
        fn(modelSet, item) for every item, item i on model set i (getModelSets(len(items))), each in its own thread, and
        every thread finished before this returns - (results in the items' order, note). The threads' GPU work runs
        on the set's own CUDA stream only where fn enters it (torch.cuda.stream / inference_mode are per thread).
        A thread that ran out of GPU memory: once all are done, PyTorch's cache is given back and its item run again
        on set 0, one after another (note says so); any other exception is raised. parallel False (or no CUDA GPU): the
        same fn on set 0, one item after another (the same results). One call at a time; a call from inside fn raises."""
        if not ModelManager._parallel_lock.acquire(blocking=False):
            if getattr(ModelManager._parallelOwner, "active", False):
                raise RuntimeError("ModelManager.runParallel called from inside runParallel")
            ModelManager._parallel_lock.acquire()
        ModelManager._parallelOwner.active = True
        try:
            sets = self.getModelSets(len(items) if parallel else 1)
            if not parallel or len(items) <= 1:
                return [ModelManager._onSet(fn, sets[0], it) for it in items], None
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(items)) as ex:
                futs = [ex.submit(ModelManager._inThread, fn, sets[i], it) for i, it in enumerate(items)]
            errs = [f.exception() for f in futs]
            bad = [i for i, e in enumerate(errs) if e is not None and ModelManager.isOutOfMemory(e)]
            other = next((e for i, e in enumerate(errs) if e is not None and i not in bad), None)
            if other is not None:
                raise other
            res = [None if i in bad else f.result() for i, f in enumerate(futs)]
            note = None
            if bad:
                msg = str(errs[bad[0]]).split(". ")[0]
                for e in errs:
                    if e is not None:
                        e.__traceback__ = None
                del futs, errs
                ModelManager.freeGpuCache()
                tr = time.perf_counter()
                for i in bad:
                    res[i] = ModelManager._onSet(fn, sets[0], items[i])
                note = (f"GPU out of memory with {len(items)} sets in parallel ({msg}) - item(s) "
                        f"{', '.join(str(i) for i in bad)} run again on one set ({time.perf_counter() - tr:.2f} s)")
            return res, note
        finally:
            ModelManager._parallelOwner.active = False
            ModelManager._parallel_lock.release()

    @staticmethod
    def _inThread(fn, mset, item):
        ModelManager._parallelOwner.active = True        # marks the pool's threads: runParallel from inside fn raises
        try:
            return ModelManager._onSet(fn, mset, item)
        finally:
            ModelManager._parallelOwner.active = False

    @staticmethod
    def _onSet(fn, mset, item):
        """fn(mset, item), then the set's picture let go (CHANGES 460): the predictor's image embedding (the features of
        the last set_image) dropped, so that no picture stays in GPU memory between calls."""
        try:
            return fn(mset, item)
        finally:
            try:
                mset["pred"].reset_image()
            except Exception:
                pass

    @staticmethod
    def batchedMasks(mset: dict, rgb, conf: float, iou: float, areaMin: int, areaMax: int, useGrid: bool = True,
                     gridBelow: int = 5, pointsPerSide: int = 32, gridStep: Optional[int] = None,
                     overlapIou: float = 0.5, skipBlackGridPoints: bool = False, boxBatch: int = 16,
                     pointBatch: int = 32) -> Tuple[List[dict], dict]:
        """CHANGES 462 (Uddi 2026-12-12: the bung check made fast as study v5's split pin check is): the automatic mask
        generator's rules (MobileSAMv2AutomaticMaskGenerator.generate of checkHub() / SAMSegmentation_v0.996, and
        BungAnnulus_v2.generateMasks with skipBlackGridPoints / gridStep) with v5's speed (SplitPinV5.generate, CHANGES
        447 - 449): the picture encoded once; YOLO's boxes decoded boxBatch at a time in one predict_torch call (the last
        call padded with copies of its last box, so that every call has the same tensor sizes and PyTorch's cache reuses
        its blocks), the areas measured on the GPU and only the masks in areaMin - areaMax copied to the processor; under
        gridBelow box masks the grid's points (pointsPerSide per side, every gridStep-th, default pointsPerSide // 8)
        pointBatch at a time, the best of the 3 masks each, kept by area and when not overlapping a kept mask by IoU >
        overlapIou - in the generators' order. On the set's own CUDA stream, under inference mode.
        -> (masks: dict(segmentation, area, predicted_iou, stability_score, score, bbox, source yolo / grid, prompt
        box / grid), counts: dict(yolo, grid, boxes, grid_points, grid_outside))."""
        import contextlib
        import numpy as np
        pred, yolo = mset["pred"], mset.get("yolo")
        lo, hi = int(areaMin), int(areaMax)
        cuda = str(mset.get("device", "")).startswith("cuda") and mset.get("stream") is not None
        ctx = torch.cuda.stream(mset["stream"]) if cuda else contextlib.nullcontext()
        masks: List[dict] = []
        counts = dict(yolo=0, grid=0, boxes=0, grid_points=0, grid_outside=0)
        with torch.inference_mode(), ctx:
            pred.set_image(rgb)
            boxes = np.zeros((0, 4))
            if yolo is not None:
                r = yolo.predict(rgb, conf=float(conf), iou=float(iou), verbose=False)
                if r is not None and len(r) and r[0].boxes is not None:
                    boxes = r[0].boxes.xyxy.cpu().numpy()
            counts["boxes"] = len(boxes)
            if len(boxes):
                tb = pred.transform.apply_boxes_torch(torch.as_tensor(boxes, dtype=torch.float, device=pred.device),
                                                      pred.original_size)
                n = max(1, int(boxBatch))
                for b0 in range(0, len(tb), n):
                    chunk = tb[b0:b0 + n]
                    real = len(chunk)
                    if real < n:
                        chunk = torch.cat([chunk, chunk[-1:].expand(n - real, -1)], 0)
                    m_, s_, _ = pred.predict_torch(None, None, boxes=chunk, multimask_output=False)
                    m_, s_ = m_[:real, 0], s_[:real, 0]
                    a_ = m_.flatten(1).sum(dim=1)
                    keep = ((a_ >= lo) & (a_ <= hi)).cpu().numpy()
                    if keep.any():
                        idx = torch.as_tensor(np.nonzero(keep)[0], device=m_.device)
                        km, ks, ka = m_[idx].cpu().numpy(), s_[idx].cpu().numpy(), a_[idx].cpu().numpy()
                        for j, i in enumerate(np.nonzero(keep)[0]):
                            x1, y1, x2, y2 = boxes[b0 + i]
                            masks.append(dict(segmentation=km[j], area=int(ka[j]), predicted_iou=float(ks[j]),
                                              stability_score=float(ks[j]), score=float(ks[j]),
                                              bbox=[int(x1), int(y1), int(x2 - x1), int(y2 - y1)], source="yolo",
                                              prompt="box"))
                    del m_, s_, a_
            counts["yolo"] = len(masks)
            if useGrid and len(masks) < int(gridBelow):
                h, w = rgb.shape[:2]
                n = int(pointsPerSide)
                step = max(1, int(gridStep) if gridStep else n // 8)
                xs, ys = np.linspace(0, w, n + 2)[1:-1][::step], np.linspace(0, h, n + 2)[1:-1][::step]
                pts = np.array([(x, y) for y in ys for x in xs
                                if not (skipBlackGridPoints and not rgb[int(y), int(x)].any())], float).reshape(-1, 2)
                counts["grid_points"] = len(pts)
                best = []
                if len(pts):
                    tc = pred.transform.apply_coords_torch(torch.as_tensor(pts[:, None, :], dtype=torch.float,
                                                                           device=pred.device), pred.original_size)
                    tl = torch.ones((len(pts), 1), dtype=torch.int, device=pred.device)
                    k = max(1, int(pointBatch))
                    for c0 in range(0, len(pts), k):
                        ms, sc, _ = pred.predict_torch(tc[c0:c0 + k], tl[c0:c0 + k], multimask_output=True)
                        bi = sc.argmax(dim=1)
                        ar = torch.arange(len(bi), device=bi.device)
                        best += list(zip(ms[ar, bi].cpu().numpy(), sc[ar, bi].cpu().numpy()))
                        del ms, sc
                for m, sc in best:
                    a = int(m.sum())
                    if not lo <= a <= hi:
                        continue
                    if any((m & e["segmentation"]).sum() / (a + e["area"] - (m & e["segmentation"]).sum() + 1e-6)
                           > float(overlapIou) for e in masks):
                        continue
                    rows, cols = np.any(m, axis=1), np.any(m, axis=0)
                    yy, xx = np.where(rows)[0], np.where(cols)[0]
                    masks.append(dict(segmentation=m, area=a, predicted_iou=float(sc), stability_score=float(sc),
                                      score=float(sc), bbox=[int(xx[0]), int(yy[0]), int(xx[-1] - xx[0]),
                                                             int(yy[-1] - yy[0])], source="grid", prompt="grid"))
                counts["grid"] = len(masks) - counts["yolo"]
                counts["grid_outside"] = counts["grid_points"] - counts["grid"]
            if cuda:
                mset["stream"].synchronize()
        return masks, counts

    def generateMasks(self, generator, images: List[Any], parallel: bool = True) -> Tuple[List[Any], Optional[str]]:
        """CHANGES 460 (Uddi 2026-12-12): a mask generator's generate() on several pictures at once - picture i on model
        set i (runParallel), each with a copy of `generator` (its settings as they are now: thresholds, areas, grid) on that
        set's MobileSAM predictor and YOLO, under inference mode and on the set's own CUDA stream. The generators of the
        checks hold no state between calls, so each picture's masks are those generate() gives it alone.
        -> ([(masks, generator.last_counts or {}) per picture], note). PyTorch's GPU cache is given back afterwards."""
        import contextlib
        import copy

        def one(mset, image):
            g = copy.copy(generator)
            g.predictor, g.yolo_model = mset["pred"], mset["yolo"]
            own = mset.get("stream") is not None
            with torch.inference_mode(), (torch.cuda.stream(mset["stream"]) if own else contextlib.nullcontext()):
                masks = g.generate(image)
                if own:
                    mset["stream"].synchronize()
            return masks, dict(getattr(g, "last_counts", None) or {})

        try:
            return self.runParallel(one, list(images), parallel=parallel)
        finally:
            ModelManager.freeGpuCache()

# =============================================================================
# TESTING
# =============================================================================

# if __name__ == "__main__":
#     print("=" * 70)
#     print("Testing ModelManager Singleton")
#     print("=" * 70)
#
#     # Create first instance
#     manager1 = ModelManager.get_instance()
#     print(f"\nCreated manager1: {id(manager1)}")
#
#     # Create second instance
#     manager2 = ModelManager.get_instance()
#     print(f"Created manager2: {id(manager2)}")
#
#     # Verify singleton
#     print(f"\nSame instance? {manager1 is manager2}")
#     assert manager1 is manager2, "ModelManager is not a singleton!"
#
#     # Load models
#     print("\n" + "=" * 70)
#     print("Loading Models...")
#     print("=" * 70)
#     manager1.load_models()
#
#     # Verify models loaded
#     print(f"\nSAM loaded: {manager1.sam_model is not None}")
#     print(f"YOLO loaded: {manager1.yolo_model is not None}")
#     print(f"Device: {manager1.device}")
#
#     # Test that second instance has same models
#     print(f"\nSame SAM model: {manager1.sam_model is manager2.sam_model}")
#     print(f"Same YOLO model: {manager1.yolo_model is manager2.yolo_model}")
#
#     print("\n" + "=" * 70)
#     print("✓ ModelManager test complete!")
#     print("=" * 70)