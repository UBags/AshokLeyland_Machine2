# from multidispatch import dispatch

from frontend.CosThetaMonitorDimensions import getMonitorWidth, getMonitorHeight
from frontend.CosThetaStylesheets import instructionAwaitedStylesheet
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPixmap, Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QSizePolicy, QSpacerItem
from numpy import ndarray
from frontend.newwidgets.CosThetaOutcomeContainer import CosThetaOutcomeContainer
from Configuration import CosThetaConfigurator
from frontend.FrontendI18n import tr, N_, adjustedPointSize, bind
from frontend.CosThetaMonitorDimensions import getAppInstance, populateMonitorDimensions
from frontend.frontendutils.CosThetaLabelUtils import largestFittingPointSize, fittingPointSize
import frontend.frontendutils.CosThetaLabelUtils  # noqa: F401 - was "from frontend.frontendutils.CosThetaLabelUtils import *"; nothing used from it, imported for its import-time effects
# from frontend.frontendutils.CosThetaImageUtils import createImage
from typing import Union, get_args

app = getAppInstance()
populateMonitorDimensions() # needs to be called to ensure that a QtGui context is there for some calls to work

class CosThetaResultsContainer(QFrame):
    ROTATION_NOT_DONE_COLOR = "#d00000"      # red: "Rotation Not Done" on the tightening-torque tiles

    averageLabelHeight = 40.
    horizontalSpacing : int = 4
    verticalSpacing : int = 2
    monitorWidth = getMonitorWidth()
    monitorHeight = getMonitorHeight()

    topLabelFontSizeInOutcomeContainers : int = 24      # tile titles (black bar); was 12

    def __init__(self, longestInstruction : str = "  Assemble WASHER and SPLIT PIN. Mark Washer in YELLOW and Split Pin in BLUE. PRESS BOTH BUTTONS to take picture and evaluate  "):
        super().__init__()
        self.longestInstruction = longestInstruction
        self.initializeUI()

    def initializeUI(self):
        """Initialize the window and display its contents to the screen."""
        self.setContentsMargins(0,0,0,0)

        """Set up the containers and main layout for the window."""
        self.knuckle_check_container = CosThetaOutcomeContainer(title=N_("Knuckle Check"), imageHint=N_("Knuckle\nCheck"),
                                                                bg_color = Qt.GlobalColor.black, fg_color = Qt.GlobalColor.white, forceTopLabelFontSizeTo=CosThetaResultsContainer.topLabelFontSizeInOutcomeContainers) # =QColor(16, 201, 78))  # Green
        self.hub_and_bottom_bearing_check_container = CosThetaOutcomeContainer(title=N_("Hub Check"), imageHint=N_("Hub Check"),
                                                                               bg_color = Qt.GlobalColor.black,
                                                                               fg_color = Qt.GlobalColor.white, forceTopLabelFontSizeTo=CosThetaResultsContainer.topLabelFontSizeInOutcomeContainers) # QColor(10, 194, 228))  # Blue
        self.top_bearing_check_container = CosThetaOutcomeContainer(title=N_("Top Bearing Check"), imageHint=N_("Second\nBearing\nCheck"),
                                                                    bg_color = Qt.GlobalColor.black,
                                                                    fg_color = Qt.GlobalColor.white, forceTopLabelFontSizeTo=CosThetaResultsContainer.topLabelFontSizeInOutcomeContainers) # QColor(10, 194, 228))  # Blue
        self.nut_and_plate_washer_check_container = CosThetaOutcomeContainer(title=N_("Nut & Washer Check"),imageHint=N_("Nut &\nPlate Washer\nCheck"),
                                                                             bg_color = Qt.GlobalColor.black,
                                                                             fg_color = Qt.GlobalColor.white, forceTopLabelFontSizeTo=CosThetaResultsContainer.topLabelFontSizeInOutcomeContainers) # QColor(10, 194, 228))  # Blue
        self.tightening_torque1_check_container = CosThetaOutcomeContainer(title=N_("Tightening Torque 1"),imageHint=N_("Tightening\nTorque 1"),
                                                                           bg_color = Qt.GlobalColor.black,
                                                                           fg_color = Qt.GlobalColor.white, forceTopLabelFontSizeTo=CosThetaResultsContainer.topLabelFontSizeInOutcomeContainers) # QColor(10, 194, 228))  # Blue
        self.bung_for_component_press_check_container = CosThetaOutcomeContainer(title=N_("Bung - Comp Press"), imageHint=N_("Place\nBung for\n Component Press"),
                                                                                 bg_color = Qt.GlobalColor.black,
                                                                                 fg_color = Qt.GlobalColor.white, forceTopLabelFontSizeTo=CosThetaResultsContainer.topLabelFontSizeInOutcomeContainers) # QColor(10, 194, 228))  # Blue
        self.component_press_check_container = CosThetaOutcomeContainer(title=N_("Component Press"), imageHint=N_("Component\nPress"),
                                                                        bg_color = Qt.GlobalColor.black,
                                                                        fg_color = Qt.GlobalColor.white, forceTopLabelFontSizeTo=CosThetaResultsContainer.topLabelFontSizeInOutcomeContainers) # QColor(10, 194, 228))  # Blue
        self.no_bung_after_component_press_check_container = CosThetaOutcomeContainer(title=N_("Remove bung"), imageHint=N_("Remove\nBung"),
                                                                                      bg_color = Qt.GlobalColor.black,
                                                                                      fg_color = Qt.GlobalColor.white, forceTopLabelFontSizeTo=CosThetaResultsContainer.topLabelFontSizeInOutcomeContainers) # QColor(10, 194, 228))  # Blue
        self.tightening_torque2_check_container = CosThetaOutcomeContainer(title=N_("Tightening Torque 2"),imageHint=N_("Tightening\nTorque 2"),
                                                                           bg_color = Qt.GlobalColor.black,
                                                                           fg_color = Qt.GlobalColor.white, forceTopLabelFontSizeTo=CosThetaResultsContainer.topLabelFontSizeInOutcomeContainers) # QColor(10, 194, 228))  # Blue
        self.splitpin_and_washer_check_container = CosThetaOutcomeContainer(title=N_("Split Pin & Washer"), imageHint=N_("Split Pin\nAnd\nWasher\nCheck"),
                                                                           bg_color = Qt.GlobalColor.black,
                                                                           fg_color = Qt.GlobalColor.white, forceTopLabelFontSizeTo=CosThetaResultsContainer.topLabelFontSizeInOutcomeContainers) # QColor(10, 194, 228))  # Blue
        self.cap_check_container = CosThetaOutcomeContainer(title=N_("Cap Check"), bg_color = Qt.GlobalColor.black, imageHint=N_("Cap\nCheck"),
                                                                           fg_color = Qt.GlobalColor.white, forceTopLabelFontSizeTo=CosThetaResultsContainer.topLabelFontSizeInOutcomeContainers) # QColor(10, 194, 228))  # Blue
        self.bung_check_container = CosThetaOutcomeContainer(title=N_("Bung Check"), bg_color = Qt.GlobalColor.black, imageHint=N_("Bung\nCheck"),
                                                             fg_color = Qt.GlobalColor.white, forceTopLabelFontSizeTo=CosThetaResultsContainer.topLabelFontSizeInOutcomeContainers) # QColor(10, 194, 228))  # Blue
        self.cap_press_result_container = CosThetaOutcomeContainer(title=N_("Cap Press Result"), bg_color = Qt.GlobalColor.black, imageHint=N_("Cap\nPress\nResult"),
                                                                   fg_color = Qt.GlobalColor.white, forceTopLabelFontSizeTo=CosThetaResultsContainer.topLabelFontSizeInOutcomeContainers) # QColor(10, 194, 228))  # Blue
        # Machine 2: final free-rotation torque at station 3 gets its own tile (M1 wrote it into Cap Press Result)
        self.free_rotation_torque_container = CosThetaOutcomeContainer(title=N_("Free Rotation Torque"), bg_color = Qt.GlobalColor.black, imageHint=N_("Free\nRotation\nTorque"),
                                                                       fg_color = Qt.GlobalColor.white, forceTopLabelFontSizeTo=CosThetaResultsContainer.topLabelFontSizeInOutcomeContainers)

        self.labelHeight = CosThetaConfigurator.getInstance().getLabelInitialHeight()

        initialInstruction : str = f"  {self.longestInstruction}  "
        self.instructionLabel = QLabel(initialInstruction)
        self.instructionLabel.setContentsMargins(0, 0, 0, 0)
        self.instructionLabel.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
        self.instructionLabel.setStyleSheet(instructionAwaitedStylesheet.format(
            QColor(Qt.GlobalColor.white).name()))  # Set the background and foreground color of the container's label

        grid_layout = QGridLayout()
        grid_layout.setContentsMargins(2, 2, 2, 2)
        grid_layout.setSpacing(0)
        grid_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setLayout(grid_layout)
        self.gridLayout = grid_layout

        # Machine 2 tile order follows the 28-state sequence: 2 rows of 7; with the bypass of the component press and
        # second tightening, the 10 tiles left in 2 rows of 5 (CHANGES 476, _placeTiles); since CHANGES 480 the 10 tiles
        # are the default screen, the 14 shown once the component's model is known to run the full cycle
        self.compactTiles = None
        self._placeTiles(compact=True)

        # ********************************** DEFINE VERTICAL SPACE OF EACH ROW *********************************

        grid_layout.setRowStretch(0, 7)  # Row 1
        grid_layout.setRowStretch(1, 7)  # Row 2
        grid_layout.setRowStretch(2, 2)  # Row 3 (7 times the stretch of others)
        grid_layout.addItem(QSpacerItem(0, 0, QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding), 3, 0, 1, 7)

        self.update()

    # ****************************************

    def tilesInOrder(self) -> list:
        """The 14 tiles in the order of the cycle (the grid's order, row by row)."""
        return self.outcomeContainers()

    def _placeTiles(self, compact: bool) -> None:
        """CHANGES 476 (Uddi 2026-12-13): the grid - 2 rows of 7 tiles, or (compact: the component's model bypasses the
        component press and second tightening) the 10 other tiles in 2 rows of 5, the 4 skipped tiles hidden, the
        instruction across the row's width. Only when that changes what is shown. The tiles keep their states (the 4
        hidden ones "Bypassed"), so nothing else changes; the fonts fitted for the narrower 7-column tiles fit the wider
        ones too (since CHANGES 480 always fitted in the 7-column grid, calculateAndSetIdealFontsForTitlesAndResults)."""
        compact = bool(compact)
        if self.compactTiles is compact:
            return
        grid = self.gridLayout
        skipped = set(self.pressAndTightening2Tiles())
        tiles = [t for t in self.tilesInOrder() if not (compact and t in skipped)]
        columns = 5 if compact else 7
        for t in self.tilesInOrder():
            grid.removeWidget(t)
        grid.removeWidget(self.instructionLabel)
        for i, t in enumerate(tiles):
            grid.addWidget(t, i // columns, i % columns, 1, 1)
            t.setVisible(True)
        for t in skipped:
            t.setVisible(not compact)
        grid.addWidget(self.instructionLabel, 2, 0, 1, columns)
        for col in range(7):                               # equal widths for the columns in use, none for the others
            grid.setColumnStretch(col, 1 if col < columns else 0)
        self.compactTiles = compact
        self.update()

    def isCompact(self) -> bool:
        return bool(self.compactTiles)

    # ****************************************

    # Call this after self.show(), then QApplication.processEvents(), then self.resultsContainer.calculateAndSetIdealFontForInstructionLabel()
    def calculateAndSetIdealFontForInstructionLabel(self):
        """The instruction's font for the text it shows now (fitInstructionFont fits every instruction)."""
        self._fitInstruction([self.instructionLabel.text()])

    def _fitInstruction(self, texts) -> int:
        """The largest bold size at which every one of texts fits 95 % of the instruction label (each measured with
        QFontMetrics, CHANGES 157), then the language's adjustment."""
        font = QFont(self.instructionLabel.font())
        font.setWeight(QFont.Weight.Bold)
        size = adjustedPointSize(fittingPointSize(self.instructionLabel, texts, font=font, widthShare=0.95,
                                                  heightShare=0.95))
        font.setPointSize(size)
        self.instructionLabel.setFont(font)
        return size

    def outcomeContainers(self) -> list:
        return [self.knuckle_check_container, self.hub_and_bottom_bearing_check_container, self.top_bearing_check_container,
                self.nut_and_plate_washer_check_container, self.tightening_torque1_check_container,
                self.bung_for_component_press_check_container, self.component_press_check_container,
                self.no_bung_after_component_press_check_container, self.tightening_torque2_check_container,
                self.splitpin_and_washer_check_container, self.cap_check_container, self.bung_check_container,
                self.cap_press_result_container, self.free_rotation_torque_container]

    # Call after self.show() and QApplication.processEvents() (the tiles have their real size)
    def calculateAndSetIdealFontsForTitlesAndResults(self):
        """One fixed size for all 14 titles: the largest at which every title fits its tile; one fixed size for all 14
        result labels: the largest at which every result text (Result Awaited, OK, Not OK, Bypassed) fits. Each text
        is measured (CHANGES 156): in Kannada, Tamil and Hindi the number of characters does not follow the drawn
        width, so the text with the most characters is not always the widest."""
        # CHANGES 480: fitted in the 14-tile grid (its 7 columns give the narrower tiles), also while the default 10-tile
        # grid is shown, so that the sizes fit both
        return self._inFullGrid(self._fitTitlesAndResultsSettled)

    FIT_PASSES_MAX = 4

    def _relayoutNow(self) -> None:
        """The grid laid out again at once with the fonts just set, without processing events (nothing is drawn): a
        label's setFont only posts a layout request, so each tile's own layout is invalidated and activated first
        (its size hint from the new fonts), then the results grid."""
        for t in self.outcomeContainers():
            for label in (t.title_label, t.result_label):
                label.updateGeometry()
            layout = t.layout()
            if layout is not None:
                layout.invalidate()
                layout.activate()
            t.updateGeometry()
        self.gridLayout.invalidate()
        self.gridLayout.activate()

    def _fitTitlesAndResultsSettled(self):
        """CHANGES 485: the fit repeated until it no longer changes. A title (or result) label asks for its text's width,
        so a title wider than its tile at the old size widens that column and narrows the others; once the new size is
        set, the columns change and a second fit can give another size. Found with Telugu drawn in a tall fallback font
        (the sandbox's Telugu display fonts: "Nut & Washer Check" 50 px high): one pass set 11 pt where the screen then
        shown fitted 12 - 2 = 10, later refits 10 and 8; settled, one call gives 8 and stays. With normal metrics (Noto,
        Nirmala UI) every language settles in one pass and nothing changes. Each pass sets the sizes, lets the grid lay out again (activate) and measures again; at most
        FIT_PASSES_MAX passes; if the sizes still move, the smallest of the passes is kept, which fits every layout seen."""
        seen = []
        sizes = self._fitTitlesAndResults()
        for _ in range(CosThetaResultsContainer.FIT_PASSES_MAX - 1):
            seen.append(sizes)
            self._relayoutNow()
            again = self._fitTitlesAndResults()
            if again == sizes:
                return sizes
            sizes = again
        seen.append(sizes)
        smallest = (min(s[0] for s in seen), min(s[1] for s in seen))
        if smallest != sizes:
            for t in self.outcomeContainers():
                t.setTitlePointSize(smallest[0])
                t.setResultPointSize(smallest[1])
            self.titlePointSize = smallest[0]
            if getattr(self, "splitPinCheckOff", False):
                self._fitSplitPinTitle()
        return smallest

    def _inFullGrid(self, measure):
        """CHANGES 480: measure() run with the 14-tile grid laid out (the 7-column tiles are the narrower, so a size that
        fits them fits the 10-tile grid's too); the 10-tile grid back, if shown, before anything is drawn (no event
        processed in between)."""
        compact = bool(self.compactTiles)
        if compact:
            self._placeTiles(compact=False)
            self.gridLayout.activate()
        try:
            return measure()
        finally:
            if compact:
                self._placeTiles(compact=True)
                self.gridLayout.activate()

    def _fitTitlesAndResults(self):
        tiles = self.outcomeContainers()
        # each tile's own title (tr(t.title)): the split pin tile's " (OFF)" (CHANGES 307) is fitted on its own below
        titleSize = adjustedPointSize(min(largestFittingPointSize(t.title_label, tr(t.title)) for t in tiles))
        self.titlePointSize = titleSize
        resultSize = adjustedPointSize(min(largestFittingPointSize(tiles[0].result_label, tr(status))
                                           for status in (tiles[0].default_status, "OK", "Not OK", "Bypassed")))
        # the hints shown while a tile waits (e.g. "Knuckle\nCheck", up to 4 lines): every one measured inside 90 % of its
        # picture area, never above the designed EMPTY_IMAGE_FONT size (CHANGES 157)
        hintFont = CosThetaOutcomeContainer.EMPTY_IMAGE_FONT
        hintSize = adjustedPointSize(min(fittingPointSize(t.image_label, [tr(t.imageHint)], font=hintFont, widthShare=0.9,
                                                          heightShare=0.9, maxPointSize=hintFont.pointSize())
                                         for t in tiles))
        for t in tiles:
            t.setTitlePointSize(titleSize)
            t.setResultPointSize(resultSize)
            t.setHintPointSize(hintSize)
        if getattr(self, "splitPinCheckOff", False):
            self._fitSplitPinTitle()
        return titleSize, resultSize

    SPLITPIN_OFF_FORMAT = "{} (OFF)"          # the split pin tile's title while its check is switched off (CHANGES 307)

    def setSplitPinCheckOff(self, off: bool) -> None:
        """CHANGES 307: the split pin and washer tile's title with " (OFF)" while the check is switched off in Machine
        Settings; that title alone gets a smaller font if it needs one (the other titles keep theirs)."""
        self.splitPinCheckOff = bool(off)
        t = self.splitpin_and_washer_check_container
        bind(t.title_label, t.title, fmt=CosThetaResultsContainer.SPLITPIN_OFF_FORMAT if off else "{}")
        size = getattr(self, "titlePointSize", None)
        if size:
            t.setTitlePointSize(size)
            if off:
                self._fitSplitPinTitle()

    def _fitSplitPinTitle(self) -> None:
        t = self.splitpin_and_washer_check_container
        size = getattr(self, "titlePointSize", None)
        if size:
            own = adjustedPointSize(self._inFullGrid(lambda: largestFittingPointSize(t.title_label, t.title_label.text())))
            t.setTitlePointSize(min(size, own))

    def setKnuckleCheckData(self, value, result):
        if isinstance(value, str) or isinstance(value, float) or isinstance(value, int):
            self.knuckle_check_container.setTextAndResult(f"{value}", result)
        elif isinstance(value, get_args(Union[QImage, QPixmap, ndarray])):
            self.knuckle_check_container.setImageAndResult(value, result)
        else:
            self.knuckle_check_container.setDefault()

    def setHubAndBottomBearingCheckData(self, value, result):
        if isinstance(value, str) or isinstance(value, float) or isinstance(value, int):
            self.hub_and_bottom_bearing_check_container.setTextAndResult(f"{value}", result)
        elif isinstance(value, get_args(Union[QImage, QPixmap, ndarray])):
            self.hub_and_bottom_bearing_check_container.setImageAndResult(value, result)
        else:
            self.hub_and_bottom_bearing_check_container.setDefault()

    def setTopBearingCheckData(self, value, result):
        if isinstance(value, str) or isinstance(value, float) or isinstance(value, int):
            self.top_bearing_check_container.setTextAndResult(f"{value}", result)
        elif isinstance(value, get_args(Union[QImage, QPixmap, ndarray])):
            self.top_bearing_check_container.setImageAndResult(value, result)
        else:
            self.top_bearing_check_container.setDefault()

    def setNutAndPlateWasherCheckData(self, value, result):
        if isinstance(value, str) or isinstance(value, float) or isinstance(value, int):
            self.nut_and_plate_washer_check_container.setTextAndResult(f"{value}", result)
        elif isinstance(value, get_args(Union[QImage, QPixmap, ndarray])):
            self.nut_and_plate_washer_check_container.setImageAndResult(value, result)
        else:
            self.nut_and_plate_washer_check_container.setDefault()

    def setTighteningTorque1Data(self, value, result, rotationDone=None):
        """Torque value; with rotationDone (True / False) a second, smaller line: Rotation Done / Rotation Not Done.
        rotationDone None (PLC does not provide it): the torque value alone."""
        if (isinstance(value, str) or isinstance(value, float) or isinstance(value, int)) and rotationDone is not None:
            self.tightening_torque1_check_container.setTwoLineTextAndResult(
                f"{value}", N_("Rotation Done") if rotationDone else N_("Rotation Not Done"), result,
                secondLineColor="" if rotationDone else CosThetaResultsContainer.ROTATION_NOT_DONE_COLOR)
        elif isinstance(value, str) or isinstance(value, float) or isinstance(value, int):
            self.tightening_torque1_check_container.setTextAndResult(f"{value}", result)
        elif isinstance(value, get_args(Union[QImage, QPixmap, ndarray])):
            self.tightening_torque1_check_container.setImageAndResult(value, result)
        else:
            self.tightening_torque1_check_container.setDefault()

    def setFreeRotationTorqueData(self, value, result):
        if isinstance(value, str) or isinstance(value, float) or isinstance(value, int):
            self.free_rotation_torque_container.setTextAndResult(f"{value}", result)
        elif isinstance(value, get_args(Union[QImage, QPixmap, ndarray])):
            self.free_rotation_torque_container.setImageAndResult(value, result)
        else:
            self.free_rotation_torque_container.setDefault()

    def setBungForComponentPressData(self, value, result):
        if isinstance(value, str) or isinstance(value, float) or isinstance(value, int):
            self.bung_for_component_press_check_container.setTextAndResult(f"{value}", result)
        elif isinstance(value, get_args(Union[QImage, QPixmap, ndarray])):
            self.bung_for_component_press_check_container.setImageAndResult(value, result)
        else:
            self.bung_for_component_press_check_container.setDefault()

    def setComponentPressData(self, value, result):
        if isinstance(value, str) or isinstance(value, float) or isinstance(value, int):
            self.component_press_check_container.setTextAndResult(f"{value}", result)
        elif isinstance(value, get_args(Union[QImage, QPixmap, ndarray])):
            self.component_press_check_container.setImageAndResult(value, result)
        else:
            self.component_press_check_container.setDefault()

    def setNoBungAfterComponentPress(self, value, result):
        if isinstance(value, str) or isinstance(value, float) or isinstance(value, int):
            self.no_bung_after_component_press_check_container.setTextAndResult(f"{value}", result)
        elif isinstance(value, get_args(Union[QImage, QPixmap, ndarray])):
            self.no_bung_after_component_press_check_container.setImageAndResult(value, result)
        else:
            self.no_bung_after_component_press_check_container.setDefault()

    def setTighteningTorque2Data(self, value, result, rotationDone=None):
        """Torque value; with rotationDone (True / False) a second, smaller line: Rotation Done / Rotation Not Done.
        rotationDone None (PLC does not provide it): the torque value alone."""
        if (isinstance(value, str) or isinstance(value, float) or isinstance(value, int)) and rotationDone is not None:
            self.tightening_torque2_check_container.setTwoLineTextAndResult(
                f"{value}", N_("Rotation Done") if rotationDone else N_("Rotation Not Done"), result,
                secondLineColor="" if rotationDone else CosThetaResultsContainer.ROTATION_NOT_DONE_COLOR)
        elif isinstance(value, str) or isinstance(value, float) or isinstance(value, int):
            self.tightening_torque2_check_container.setTextAndResult(f"{value}", result)
        elif isinstance(value, get_args(Union[QImage, QPixmap, ndarray])):
            self.tightening_torque2_check_container.setImageAndResult(value, result)
        else:
            self.tightening_torque2_check_container.setDefault()

    def setSplitPinAndWasherCheckData(self, value, result):
        if isinstance(value, str) or isinstance(value, float) or isinstance(value, int):
            self.splitpin_and_washer_check_container.setTextAndResult(f"{value}", result)
        elif isinstance(value, get_args(Union[QImage, QPixmap, ndarray])):
            self.splitpin_and_washer_check_container.setImageAndResult(value, result)
        else:
            self.splitpin_and_washer_check_container.setDefault()

    def setCapCheckData(self, value, result):
        if isinstance(value, str) or isinstance(value, float) or isinstance(value, int):
            self.cap_check_container.setTextAndResult(f"{value}", result)
        elif isinstance(value, get_args(Union[QImage, QPixmap, ndarray])):
            self.cap_check_container.setImageAndResult(value, result)
        else:
            self.cap_check_container.setDefault()

    def setBungCheckData(self, value, result):
        if isinstance(value, str) or isinstance(value, float) or isinstance(value, int):
            self.bung_check_container.setTextAndResult(f"{value}", result)
        elif isinstance(value, get_args(Union[QImage, QPixmap, ndarray])):
            self.bung_check_container.setImageAndResult(value, result)
        else:
            self.bung_check_container.setDefault()

    def setCapPressResultData(self, value, result):
        if isinstance(value, str) or isinstance(value, float) or isinstance(value, int):
            self.cap_press_result_container.setTextAndResult(f"{value}", result)
        elif isinstance(value, get_args(Union[QImage, QPixmap, ndarray])):
            self.cap_press_result_container.setImageAndResult(value, result)
        else:
            self.cap_press_result_container.setDefault()

    def setInstruction(self, value):
        self._instructionSource = f"{value}"            # English (state.<N>.instruction); shown in the chosen language
        self.instructionLabel.setText(tr(self._instructionSource))

    def retranslate(self) -> None:
        """The tiles and the instruction again in the language now chosen (CHANGES 156)."""
        for tile in self.outcomeContainers():
            tile.retranslate()
        self.instructionLabel.setText(tr(getattr(self, "_instructionSource", self.instructionLabel.text())))

    def fitInstructionFont(self, instructions) -> None:
        """One instruction font size for every state: the largest at which every instruction, in the chosen language,
        fits the label - each one measured with QFontMetrics (CHANGES 157; before, the one with the most characters,
        which in Kannada, Tamil or Hindi is not always the widest) - then the language's adjustment. Kept from state to
        state."""
        shown = [f"  {tr(i)}  " for i in instructions if i] or [self.instructionLabel.text()]
        self._fitInstruction(shown)

    # ****************************************

    def setKnuckleCheckDefault(self):
        self.knuckle_check_container.setDefault()

    def setHubAndBottomBearingCheckDefault(self):
        self.hub_and_bottom_bearing_check_container.setDefault()

    def setTopBearingCheckDefault(self):
        self.top_bearing_check_container.setDefault()

    def setNutAndPlateWasherCheckDefault(self):
        self.nut_and_plate_washer_check_container.setDefault()

    def setTighteningTorque1Default(self):
        self.tightening_torque1_check_container.setDefault()

    def setFreeRotationTorqueDefault(self):
        self.free_rotation_torque_container.setDefault()

    def setBungForComponentPressDefault(self):
        self.bung_for_component_press_check_container.setDefault()

    def setComponentPressDefault(self):
        self.component_press_check_container.setDefault()

    def setNoBungAfterComponentPressDefault(self):
        self.no_bung_after_component_press_check_container.setDefault()

    def setTighteningTorque2Default(self):
        self.tightening_torque2_check_container.setDefault()

    def setSplitPinAndWasherCheckDefault(self):
        self.splitpin_and_washer_check_container.setDefault()

    def setCapCheckDefault(self):
        self.cap_check_container.setDefault()

    def setBungForCapPressCheckDefault(self):
        self.bung_check_container.setDefault()

    def setCapPressResultDefault(self):
        self.cap_press_result_container.setDefault()

    def pressAndTightening2Tiles(self) -> tuple:
        """The 4 tiles of the steps "Bypass Component Press and Second Tightening" skips."""
        return (self.bung_for_component_press_check_container, self.component_press_check_container,
                self.no_bung_after_component_press_check_container, self.tightening_torque2_check_container)

    def setPressAndTightening2Bypassed(self):
        """Machine Setting "Bypass Component Press and Second Tightening": the 4 skipped steps show "Bypassed"."""
        for tile in self.pressAndTightening2Tiles():
            tile.setBypassed()
        self._placeTiles(compact=True)              # CHANGES 476: the 4 tiles out of the grid, 10 tiles in 2 rows of 5

    def setPressAndTightening2Default(self):
        """CHANGES 411: the 4 tiles back to waiting (a bypass shown from the database that the IOServer did not make)."""
        for tile in self.pressAndTightening2Tiles():
            tile.setDefault()
        self._placeTiles(compact=False)             # CHANGES 476: back to 14 tiles in 2 rows of 7

    def setInstructionDefault(self):
        self._instructionSource = "Instruction Label"
        self.instructionLabel.setText(tr(self._instructionSource))

    # ****************************************

    def setInitialDefaultDisplay(self):
        self._placeTiles(compact=True)              # CHANGES 480: the default screen is the 10 tiles (the 4 waiting, hidden)
        self.setKnuckleCheckDefault()
        self.setHubAndBottomBearingCheckDefault()
        self.setTopBearingCheckDefault()
        self.setNutAndPlateWasherCheckDefault()
        self.setTighteningTorque1Default()
        self.setBungForComponentPressDefault()
        self.setComponentPressDefault()
        self.setNoBungAfterComponentPressDefault()
        self.setTighteningTorque2Default()
        self.setSplitPinAndWasherCheckDefault()
        self.setCapCheckDefault()
        self.setBungForCapPressCheckDefault()
        self.setCapPressResultDefault()
        self.setFreeRotationTorqueDefault()
        self.setInstructionDefault()

    def setInProcessDefaultDisplay(self):
        # print(f"setInProcessDefaultDisplay() called")
        self._placeTiles(compact=True)              # CHANGES 480: the default screen is the 10 tiles (the 4 waiting, hidden)
        self.setKnuckleCheckDefault()
        self.setHubAndBottomBearingCheckDefault()
        self.setTopBearingCheckDefault()
        self.setNutAndPlateWasherCheckDefault()
        self.setTighteningTorque1Default()
        self.setBungForComponentPressDefault()
        self.setComponentPressDefault()
        self.setNoBungAfterComponentPressDefault()
        self.setTighteningTorque2Default()
        self.setSplitPinAndWasherCheckDefault()
        self.setCapCheckDefault()
        self.setBungForCapPressCheckDefault()
        self.setCapPressResultDefault()
        self.setFreeRotationTorqueDefault()

    def displayDefault(self):
        self.setInitialDefaultDisplay()

