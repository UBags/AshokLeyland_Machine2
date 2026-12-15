# Copyright (c) 2025 Uddipan Bagchi. All rights reserved.
# See LICENSE in the project root for license information.

"""
_cap_model_option - the part's model for the silver cap windows (DryRun_Cap_Seating_UI, DryRun_Cap_Steps_UI;
CHANGES 500, Uddi 2026-12-15). Before, both windows searched every picture for a DOST hub (4 holes): a DOSTPLUS picture
(5 holes) gave "holes not found" -> NOT seated, so a DOSTPLUS silver cap could not be tried before switching DOSTPLUS to
a silver cap (DOSTPLUS.CapColour=silver, CHANGES 493).

The model only decides the hub's holes (FindHubHoles: DOST 4, DOSTPLUS 5, each model's hole limits) through the QR code
given to CheckCap.findCapHoles, and the model handed to CheckCap.silverSeatingByAnnulus. The annulus and face-check
limits stay DOST's for both models (vision.<vendor>.dost.cap.annulus.* / .face.*) - exactly as production judges a
silver cap today, whatever the model (see CheckCap.checkCap, "SWITCHING DOSTPLUS TO A SILVER CAP").

Choices: DOST, DOSTPLUS, or "file name" (DOSTPLUS when the picture's name starts with DOSTPLUS, else DOST).
Start value: --model DOST | DOSTPLUS | file (default DOST, the windows' behaviour before).
"""

import os
import sys
import tkinter as tk
from tkinter import ttk

QR = {"DOST": "7204838$400112VA1D$11770$09.03.2025$C5211701$MEK$40cR4-B$1$SPDL ASSY-KNULH$SNPL-MAT$",
      "DOSTPLUS": "8201206$400112VA1C$22881$15.10.2026$C5211702$MEK$40cR4-B$1$SPDL ASSY-KNULH$SNPL-MAT$"}
FILE_NAME = "file name"
CHOICES = ("DOST", "DOSTPLUS", FILE_NAME)


def initialChoice() -> str:
    """--model DOST | DOSTPLUS | file from the command line; DOST without it."""
    if "--model" in sys.argv:
        i = sys.argv.index("--model")
        value = sys.argv[i + 1].strip() if i + 1 < len(sys.argv) else ""
        if value.upper() in ("DOST", "DOSTPLUS"):
            return value.upper()
        if value.lower() in ("file", FILE_NAME):
            return FILE_NAME
        print(f"--model {value!r}: not DOST / DOSTPLUS / file - DOST used", flush=True)
    return "DOST"


def modelFor(path: str, choice: str) -> str:
    """The model to check this picture as."""
    if choice == FILE_NAME:
        return "DOSTPLUS" if os.path.basename(str(path)).upper().startswith("DOSTPLUS") else "DOST"
    return "DOSTPLUS" if choice == "DOSTPLUS" else "DOST"


def colourNote(model: str) -> str:
    """'' when the model's cap is silver in this machine's properties; otherwise a line saying that production would
    judge this model's cap as brass, and that the window judges it as a silver cap (to try silver caps before the switch)."""
    from Configuration import CosThetaConfigurator
    colour = CosThetaConfigurator.getCapColour(model)
    if colour == "silver":
        return ""
    return (f"note: {model}.CapColour = {colour} in this machine's properties - production judges a {model} part's cap "
            f"as {colour}; this window judges the picture as a silver cap (annulus + face check with DOST's limits, "
            f"{model}'s hub holes) to try silver caps before the switch")


def addModelControl(parent, root, onChange=None) -> tk.StringVar:
    """A 'Model' box (DOST / DOSTPLUS / file name), started from --model; onChange() when it changes."""
    ttk.Label(parent, text="Model").pack(side="left", padx=(12, 2))
    var = tk.StringVar(master=root, value=initialChoice())
    box = ttk.Combobox(parent, textvariable=var, values=CHOICES, state="readonly", width=10)
    box.pack(side="left")
    if onChange is not None:
        box.bind("<<ComboboxSelected>>", lambda e: onChange())
    return var
