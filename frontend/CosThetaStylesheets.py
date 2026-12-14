modeLabelStylesheet = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                      "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                      "background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 #1111DD, " \
                      "stop: 0.2 #5555AA, stop: 0.25 #8888FF, stop: 0.4 #5555DD, stop: 1.0 #1111DD); " \
                      "color: {}"

modeLabelStylesheet_with_no_qr_code = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                      "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                      "background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 #C2C041, " \
                      "stop: 0.2 #DEDC4A, stop: 0.25 #F2F041, stop: 0.4 #FCFA55, stop: 1.0 #FFFD55); " \
                      "color: {}"

modeLabelStylesheet_with_qr_code = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                      "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                      "background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 #409634, " \
                      "stop: 0.2 #4EB83F, stop: 0.25 #5CD94B, stop: 0.4 #64EB51, stop: 1.0 #6DFF58); " \
                      "color: {}"

modeLabelStylesheet_mirrored = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                      "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                      "background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 #1111DD, " \
                      "stop: 0.6 #5555AA, stop: 0.75 #8888FF, stop: 0.8 #5555DD, stop: 1.0 #1111DD); " \
                      "color: {}"

okLabelStylesheet = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                      "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                      "background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 #11AA11, " \
                      "stop: 0.15 #33EE33, stop: 0.20 #55EE55, stop: 0.3 #55AA55, stop: 1.0 #11AA11); " \
                      "color: {}"

okLabelStylesheet_mirrored = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                      "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                      "background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 #11AA11, " \
                      "stop: 0.7 #33EE33, stop: 0.8 #55EE55, stop: 0.85 #55AA55, stop: 1.0 #11AA11); " \
                      "color: {}"

notokLabelStylesheet = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                      "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                      "background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 #AA1111, " \
                      "stop: 0.15 #AA5555, stop: 0.20 #FF8888, stop: 0.3 #AA5555, stop: 1.0 #AA1111); " \
                      "color: {}"

notokLabelStylesheet_mirrored = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                      "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                      "background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 #AA1111, " \
                      "stop: 0.7 #AA5555, stop: 0.80 #FF8888, stop: 0.85 #AA5555, stop: 1.0 #AA1111); " \
                      "color: {}"

# "Result Awaited": much darker than before (#555588 / #8888AA / #AAAAFF), 2026-11-08
noResultLabelStylesheet = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                      "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                      "background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 #15153A, " \
                      "stop: 0.15 #26265A, stop: 0.20 #3A3A78, stop: 0.3 #26265A, stop: 1.0 #15153A); " \
                      "color: {}"

# "Bypassed" (a step the model's Machine Setting skips): neutral grey - neither OK nor Not OK, 2026-11-13
BYPASSED_TEXT = "Bypassed"
bypassedLabelStylesheet = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                      "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                      "background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 #444444, " \
                      "stop: 0.15 #5E5E5E, stop: 0.20 #777777, stop: 0.3 #5E5E5E, stop: 1.0 #444444); " \
                      "color: {}"

# CHANGES 411: the picture area of a "Bypassed" tile - plain dark grey, no hint text in it (the title and the "Bypassed"
# result stay)
bypassedImageStylesheet = "border-style: outset; border-width: 1px; border-radius: 2px; " \
                      "border-color: beige; min-width: 10em; padding: 2px; " \
                      "background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 #2E2E2E, " \
                         "stop: 0.15 #3A3A3A, stop: 0.30 #444444, stop: 1.0 #3A3A3A); " \
                         "color: #3A3A3A"

# Connection status tiles, connected: a much darker green than okLabelStylesheet (which stays for the OK results)
connectionOkLabelStylesheet = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                      "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                      "background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 #064006, " \
                      "stop: 0.15 #0B640B, stop: 0.20 #117A11, stop: 0.3 #0B640B, stop: 1.0 #064006); " \
                      "color: {}"

noResultLabelStylesheet_mirrored = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                      "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                      "background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 #555588, " \
                      "stop: 0.7 #8888AA, stop: 0.8 #AAAAFF, stop: 0.85 #8888AA, stop: 1.0 #555588); " \
                      "color: {}"

titleLabelStylesheet = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                         "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                         "background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1, stop: 0 #161616, " \
                         "stop: 0.25 #999999, stop: 0.35 #777777, stop: 0.45 #555555, stop: 1.0 #000000); " \
                         "color: {}"

outcomeLabelStylesheet = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                         "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                         "background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1, stop: 0 #161616, " \
                         "stop: 0.25 #999999, stop: 0.35 #777777, stop: 0.45 #555555, stop: 1.0 #000000); " \
                         "color: {}"

outcomeLabelStylesheet_mirrored = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                         "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                         "background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1, stop: 0 #161616, " \
                         "stop: 0.55 #999999, stop: 0.65 #777777, stop: 0.75 #555555, stop: 1.0 #000000); " \
                         "color: {}"

actionAwaitedStylesheet = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                         "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                         "background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1, stop: 0 #FFBB0A, " \
                         "stop: 0.25 #FFCC66, stop: 0.35 #FFCCAA, stop: 0.45 #FFCC66, stop: 1.0 #FFBB0A); " \
                         "color: {}"

actionAwaitedStylesheet_mirored = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                         "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                         "background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1, stop: 0 #FFBB0A, " \
                         "stop: 0.55 #FFCC66, stop: 0.65 #FFCCAA, stop: 0.75 #FFCC66, stop: 1.0 #FFBB0A); " \
                         "color: {}"

whiteBackgroundStylesheet = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                         "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                         "background: qlineargradient(x1: 0, y1: 0, x2: 0, y2: 1, stop: 0 #FFFFFF, " \
                         "stop: 0.25 #EEEEEE, stop: 0.35 #DDDDDD, stop: 0.45 #CCCCCC, stop: 1.0 #BBBBBB); " \
                         "color: {}"

instructionAwaitedStylesheet = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                      "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                      "background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 #6042ED, " \
                         "stop: 0.10 #A7AAED, stop: 0.35 #000C7B, stop: 0.45 #000C77, stop: 1.0 #000022); " \
                         "color: {}"

companyNameStylesheet = "border-style: outset; border-width: 3px; border-radius: 5px; " \
                      "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                      "background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 #3C9C1E, " \
                         "stop: 0.10 #205210, stop: 0.35 #14330A, stop: 0.45 #091704, stop: 1.0 #020501); " \
                         "color: {}"

# a picture in a tile (CHANGES 491): shown with its own aspect ratio; the rest of the area dark. Border and padding as
# emptyImageStylesheet, so the picture area is the same; no min-width (CHANGES 161).
pictureImageStylesheet = "border-style: outset; border-width: 1px; border-radius: 2px; " \
                         "border-color: beige; padding: 2px; background: #1E1E1E"

emptyImageStylesheet = "border-style: outset; border-width: 1px; border-radius: 2px; " \
                      "border-color: beige; font: bold; min-width: 10em; padding: 2px; " \
                      "background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 #6E6E6E, " \
                         "stop: 0.10 #808080, stop: 0.20 #969696, stop: 0.30 #B5B5B5, stop: 1.0 #CECECE); " \
                         "color: #000080"

# no "min-width: 10em" here (CHANGES 161): em follows the display's 36 pt font, so every number display (a torque, "Done")
# demanded about 556 px and widened its column at the cost of the other six (225 px instead of 274 at 1920 px); the
# text, wider than the tile it really had, was cut at both edges
numberDisplayStylesheet = "border-style: outset; border-width: 1px; border-radius: 2px; " \
                      "border-color: beige; font: bold; padding: 2px; " \
                      "background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 1, stop: 0 #658085, " \
                         "stop: 0.10 #8CB1D8, stop: 0.20 #9BC5CC, stop: 0.30 #A9D6DE, stop: 1.0 #BEF1FA); " \
                         "color: #000080"