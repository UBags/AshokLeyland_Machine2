from utils.SuppressedExceptions import noteSuppressed   # logs exceptions that are caught and ignored
import FreeSimpleGUI as sg
from persistence.Persistence import *
from BaseUtils import *
from datetime import datetime, timedelta
from time import strftime
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMainWindow
from utils.RedisUtils import *
# from utils.ReportUtils import ReportBuilder
# import threading
import textwrap
from frontend.FrontendI18n import tr, trf, N_
# Texts of the dialogs opened from the main screen are shown in the frontend's language (CHANGES 156): tr() / trf();
# in MainProgram's process (login, mode, start-up messages) the language is always English, so the shared helpers below
# show English there. Button texts are translated, their events (keys) stay English.

# from dateutil.relativedelta import relativedelta

aWindowIsInProgress: bool = False


# ****************************************** Start - Utility Methods ************************************************

def progressBar(message: str = "Progress status of your instruction", theme: str = "DarkBlue16"):
    sg.theme(theme)
    layout = [[sg.Text(message)],
              [sg.ProgressBar(1000, orientation='h', size=(20, 20), key='progbar')],
              [sg.Cancel()]]

    window = sg.Window('Working...', layout, keep_on_top=True, finalize=True, modal=True, force_toplevel=True,
                       disable_minimize=True, grab_anywhere=False, disable_close=True)
    for i in range(1000):
        event, values = window.read(timeout=1)
        if event == 'Cancel' or event == sg.WIN_CLOSED:
            break
        window['progbar'].update_bar(i + 1)
    window.close()


def showApplicationStartingScreen(textToShow: str = "Application is starting", auto_close_duration: int = 1):
    sg.theme('DarkBlue15')
    textToShow = f"\n{textToShow}\n"
    # layout = [
    #             [sg.Text(textToShow, size=(len(textToShow) + 5, 1), font=16)],
    #         ]
    # #
    # window = sg.Window(textToShow, layout, modal = True, keep_on_top=True, finalize=True, disable_minimize=True, force_toplevel=True, grab_anywhere=False, disable_close=True, auto_close_duration=auto_close_duration)
    # window.read(timeout=auto_close_duration)
    # time.sleep(auto_close_duration)
    # window.close()
    # return None
    return sg.popup(textToShow, title=textToShow, button_type=sg.POPUP_BUTTONS_NO_BUTTONS,
                    auto_close=True,
                    auto_close_duration=auto_close_duration, non_blocking=True, line_width=len(textToShow) + 25,
                    font=('Helvetica', 25, "bold"),
                    no_titlebar=True, grab_anywhere=False,
                    # keep_on_top=True, location=(None, None), any_key_closes=False, image=None, modal=True)
                    keep_on_top=True, any_key_closes=False, modal=True)


# def showMessage(textToShow : str = "Type Input", blocking : bool = True, auto_close_duration : int = 2):
#     sg.theme('DarkBlue15')
#     textToShow = f"\n{textToShow}\n"
#     sg.popup_auto_close(textToShow, auto_close_duration=auto_close_duration, font=("Helvetica",25, "bold"), line_width=len(textToShow) + 5, no_titlebar=True, button_type=sg.POPUP_BUTTONS_NO_BUTTONS, keep_on_top=True, modal = True, grab_anywhere=False, non_blocking=not blocking)

def showMessage(textToShow: str = "A Message", theme: str = 'DarkBlue15', auto_close_duration: int = 2):
    """Display a message with auto-close timer and OK button, matching DarkBlue15 style."""
    sg.theme(theme)

    # Edge Case: Empty or None textToShow
    if not textToShow or textToShow.isspace():
        textToShow = "No message provided"
    textToShow = f"\n{tr(textToShow)}\n"

    # Font: Use Helvetica directly; PySimpleGUI falls back to system default (e.g., Arial) if unavailable
    font = ("Helvetica", 16, "bold")
    button_font = ("Helvetica", 16)  # Smaller font for OK button

    # Edge Case: Invalid auto_close_duration
    if not isinstance(auto_close_duration, int) or auto_close_duration <= 0:
        # print(f"Invalid auto_close_duration ({auto_close_duration}), using default of 1 second")
        auto_close_duration = 1

    # Edge Case: Long text wrapping
    max_line_length = 60  # Prevent overly wide windows
    if len(textToShow) > max_line_length:
        textToShow = "\n" + "\n".join(textwrap.wrap(textToShow.strip(), width=max_line_length)) + "\n"
    text_width = max(len(line) for line in textToShow.split("\n")) + 5

    layout = [
        [sg.Text(textToShow, key='-TEXT-', font=font, justification="center", size=(text_width, None))],
        [sg.Button(tr("OK"), key="-OK-", size=(10, 1), font=button_font)]
    ]

    window = sg.Window(
        "",
        layout,
        no_titlebar=True,
        keep_on_top=True,
        modal=True,
        grab_anywhere=False,
        finalize=True,
        return_keyboard_events=True,
        element_justification="center",
        margins=(10, 10)
    )

    # Focus text element and bind Enter to OK button
    try:
        window['-TEXT-'].set_focus()
        # print("Text element focused")
    except Exception:
        # print(f"Focus failed: {e}")
        window.bring_to_front()  # Fallback

    window['-OK-'].bind("<Return>", "_Enter")

    # Blocking mode: Wait for auto_close_duration, OK, or window close
    event, values = window.read(timeout=auto_close_duration * 1000)
    # print(f"Event: {event}")  # Debug
    window.close()

    # NOTE: COMMENTED OUT BECAUSE threading LIBRARY INTERFERES WITH PYSIDE6.
    # else:
    #     # Non-blocking mode: Thread for auto-close
    #     def close_window():
    #         try:
    #             event, values = window.read(timeout=auto_close_duration * 1000)
    #             # print(f"Non-blocking event: {event}")
    #             window.close()
    #         except Exception as e:
    #             # print(f"Non-blocking thread error: {e}")
    #             pass
    #
    #     try:
    #         threading.Thread(target=close_window, daemon=True).start()
    #     except Exception as e:
    #         # print(f"Thread start failed: {e}")
    #         window.close()


# def getSimpleInput(textToShow : str = "Type Input", modal : bool = False):
#     sg.theme('LightBlue2')
#     inputReceived = sg.popup_get_text(
#         f'{textToShow}', modal=modal, keep_on_top=True)
#     if inputReceived is not None:
#         inputReceived = inputReceived.strip()
#     else:
#         inputReceived = ''
#     return inputReceived

def getSimpleInput(textToShow: str = "Type Input", modal: bool = False):
    sg.theme('LightBlue2')

    layout = [
        [sg.Text(tr(textToShow), font=16, pad=(10, 10))],
        [sg.InputText(key='-INPUT-', font=16, size=(30, 1))],
        [sg.Button(tr("OK"), key="-OK-", size=(10, 1)), sg.Button(tr("Cancel"), key="-CANCEL-", size=(10, 1))]
    ]

    window = sg.Window(
        "Input",
        layout,
        modal=modal,
        keep_on_top=True,
        grab_anywhere=False,
        finalize=True,
        return_keyboard_events=True
    )

    try:
        window['-INPUT-'].set_focus()  # Set focus to input field
        window['-INPUT-'].bind("<Return>", "_Enter")  # Bind Enter key to input field
    except Exception:
        window.bring_to_front()

    while True:
        event, values = window.read()
        if event in ("-OK-", "-INPUT-_Enter"):  # OK button or Enter key
            inputReceived = values['-INPUT-']
            if inputReceived is not None:
                inputReceived = inputReceived.strip()
            else:
                inputReceived = ''
            break
        elif event in ("-CANCEL-", sg.WIN_CLOSED):  # Cancel button or window close
            inputReceived = ''
            break

    window.close()
    return inputReceived


def getAssuredInputTillCancel(currentUser: str, currentRole: str = "Supervisor", textToShow: str = "Type Input",
                              confirmationStart: str = "Value", modal: bool = True):
    global aWindowIsInProgress
    submitted: bool = False
    inputValue: str | None = None

    if aWindowIsInProgress:
        return submitted, inputValue

    sg.theme('DarkBlue15')
    aWindowIsInProgress = True

    layout = [
        [sg.Text(tr(textToShow), size=(30, 1), font=16), sg.InputText(key='-inputReceived-', font=16)],
        [sg.Button(tr("Submit"), key="Submit"), sg.Button(tr("Cancel"), key="Cancel")]
    ]

    window = sg.Window(tr(textToShow), layout, modal=modal, keep_on_top=True, finalize=True, disable_minimize=True,
                       force_toplevel=True, grab_anywhere=False, disable_close=True)
    window['-inputReceived-'].set_focus()
    window['-inputReceived-'].bind("<Return>", "_Enter")

    while True:
        event, values = window.read()
        if (event == 'Cancel') or (event == sg.WIN_CLOSED):
            submitted = False
            inputValue = None
            showErrorMessage("Cancelling this operation", auto_close_duration=2)
            break
        else:
            if event in ("Submit", "-inputReceived-_Enter"):
                submitted = True
                # print('Clicked Submit')
                inputValue = values['-inputReceived-'].strip()
                if len(inputValue) == 0:
                    submitted = False
                    inputValue = None
                    showErrorMessage("No value provided. Please re-enter and submit.")
                    sg.theme('DarkBlue15')
                else:
                    confirmationMessage = trf("{what} provided is {value}. Are you sure to proceed ahead ?", what=tr(confirmationStart), value=inputValue)
                    confirmed: str = getConfirmation(confirmationMessage)
                    if confirmed.upper() == 'OK':
                        break
                    else:
                        submitted = False
                        inputValue = None
                        showErrorMessage("Please re-enter and submit.", auto_close_duration=2)
                        sg.theme('DarkBlue15')
    aWindowIsInProgress = False
    window.close()
    return submitted, inputValue


# def getConfirmation(message : str, question : str = "Please click OK to confirm, Cancel to re-enter", title : str = "Confirm Input", theme : str = "LightBlue", modal : bool = True):
#     sg.theme(theme)
#     response = sg.popup_ok_cancel(message, question, title=title, font = 24, modal = modal, keep_on_top=True, grab_anywhere=False)
#     if response is not None:
#         response = response.strip()
#     else:
#         response = "Cancel"
#     return response

def getConfirmation(message: str, question: str = "Please click OK to confirm, Cancel to re-enter",
                    title: str = "Confirm Input", theme: str = "LightBlue", modal: bool = True):
    sg.theme(theme)

    layout = [
        [sg.Text(tr(message), font=16)],
        [sg.Text(tr(question), font=16)],
        [sg.Button(tr("OK"), size=(10, 1), key="-OK-"), sg.Button(tr("Cancel"), size=(10, 1), key="-CANCEL-")]
    ]

    window = sg.Window(
        title,
        layout,
        modal=modal,
        keep_on_top=True,
        grab_anywhere=False,
        finalize=True,
        return_keyboard_events=True
    )

    try:
        window["-OK-"].set_focus()  # Set focus to OK button
        window["-OK-"].bind("<Return>", "_Enter")  # Bind Enter key to OK button
    except Exception:
        window.bring_to_front()

    while True:
        event, values = window.read()
        if event in ("-OK-", "-OK-_Enter") or event == sg.WIN_CLOSED:
            response = "OK"
            break
        elif (event == "-CANCEL-") or (event == sg.WIN_CLOSED):
            response = "Cancel"
            break

    window.close()

    if response is not None:
        response = response.strip()
    else:
        response = "Cancel"

    return response


# def showErrorMessage(errorMessage : str, auto_close_duration=3):
#     sg.theme('DarkRed2')
#     sg.popup_auto_close(errorMessage, auto_close_duration=auto_close_duration, font=24, line_width=len(errorMessage) if errorMessage is not None else 25, keep_on_top=True, modal = True, grab_anywhere=False)

def showErrorMessage(errorMessage: str, auto_close_duration: int = 3, theme: str = 'DarkRed2'):
    """Display an error message with auto-close timer and focused OK button in DarkRed2 theme."""
    sg.theme(theme)

    # Edge Case: Empty or None errorMessage
    if not errorMessage or errorMessage.isspace():
        errorMessage = "No error message provided"
    errorMessage = tr(errorMessage)

    # Font: Use Helvetica, size 16
    font = ("Helvetica", 16)
    button_font = ("Helvetica", 16)

    # Edge Case: Invalid auto_close_duration
    if not isinstance(auto_close_duration, int) or auto_close_duration <= 0:
        auto_close_duration = 3

    # Edge Case: Long text wrapping
    max_line_length = 60
    if len(errorMessage) > max_line_length:
        errorMessage = "\n" + "\n".join(textwrap.wrap(errorMessage, width=max_line_length)) + "\n"
    text_width = max(len(line) for line in errorMessage.split("\n")) if errorMessage else 25

    layout = [
        [sg.Text(errorMessage, key='-TEXT-', font=font, justification="center", size=(text_width, None))],
        [sg.Button(tr("OK"), key="-OK-", size=(10, 1), font=button_font)]
    ]

    window = sg.Window(
        "",
        layout,
        no_titlebar=True,
        keep_on_top=True,
        modal=True,
        grab_anywhere=False,
        finalize=True,
        return_keyboard_events=False,  # Disable keyboard events to prevent Enter propagation
        element_justification="center",
        margins=(10, 10)
    )

    # Focus OK button and bind Enter key
    try:
        window['-OK-'].set_focus()
    except Exception:
        window.bring_to_front()

    window['-OK-'].bind("<Return>", "_Enter")

    # Introduce a short delay to ensure window is fully rendered
    # sg.OneLineProgressMeter('Rendering', 1, 1, 'key', no_titlebar=True, no_button=True, grab_anywhere=False,
    #                         keep_on_top=True)

    # Event loop: Wait for OK button or timeout
    start_time = time.time()
    while True:
        event, values = window.read(timeout=100)  # Poll every 100ms
        if event in ("-OK-", "-OK-_Enter") or event == sg.WIN_CLOSED:
            break
        if time.time() - start_time >= auto_close_duration:
            break

    window.close()


# def flashSimpleMessage(simpleMessage : str = "A simple message", auto_close_duration=2, line_width : int = 40):
#     sg.theme('DarkBlue15')
#     sg.popup_auto_close(simpleMessage, auto_close_duration=auto_close_duration, font=24, line_width=line_width, keep_on_top=True, modal = True, grab_anywhere=False)

def flashSimpleMessage(simpleMessage: str = "A simple message", auto_close_duration: int = 2, line_width: int = 40,
                       theme: str = 'DarkBlue15'):
    """Display a simple message with auto-close timer and focused OK button in DarkBlue15 theme."""
    sg.theme(theme)

    # Edge Case: Empty or None simpleMessage
    if not simpleMessage or simpleMessage.isspace():
        simpleMessage = "No message provided"
    simpleMessage = tr(simpleMessage)

    # Edge Case: Invalid line_width
    if not isinstance(line_width, int) or line_width < 10:
        # print(f"Invalid line_width ({line_width}), using default of 40")
        line_width = 40

    # Font: Use Helvetica, size 24; PySimpleGUI falls back to system default if unavailable
    font = ("Helvetica", 16)
    button_font = ("Helvetica", 16)  # Smaller font for OK button

    # Edge Case: Invalid auto_close_duration
    if not isinstance(auto_close_duration, int) or auto_close_duration <= 0:
        # print(f"Invalid auto_close_duration ({auto_close_duration}), using default of 1 second")
        auto_close_duration = 1

    # Edge Case: Long text wrapping
    if len(simpleMessage) > line_width:
        simpleMessage = "\n" + "\n".join(textwrap.wrap(simpleMessage, width=line_width)) + "\n"
    text_width = max(len(line) for line in simpleMessage.split("\n")) if simpleMessage else line_width

    layout = [
        [sg.Text(simpleMessage, key='-TEXT-', font=font, justification="center", size=(text_width, None))],
        [sg.Button(tr("OK"), key="-OK-", size=(10, 1), font=button_font)]
    ]

    window = sg.Window(
        "",
        layout,
        no_titlebar=True,
        keep_on_top=True,
        modal=True,
        grab_anywhere=False,
        finalize=True,
        return_keyboard_events=True,
        element_justification="center",
        margins=(10, 10)
    )

    # Focus OK button and bind Enter key
    try:
        window['-OK-'].set_focus()
        # print("OK button focused")  # Debug
    except Exception:
        # print(f"Focus failed: {e}")
        window.bring_to_front()  # Fallback

    window['-OK-'].bind("<Return>", "_Enter")

    # Blocking mode: Wait for auto_close_duration, OK, or window close
    event, values = window.read(timeout=auto_close_duration * 1000)
    # print(f"Event: {event}")  # Debug
    window.close()


def displayScrollableColumnNoHeader(listOfSgText: list, title: str = "Scrollable Data", buttonName: str = "OK",
                                    size=(None, None)):
    sg.theme("DarkBlue16")
    layout = [
        [sg.Column(listOfSgText, scrollable=True, vertical_scroll_only=True)],
        [sg.Button(tr(buttonName), key=buttonName)]
    ]
    # window = sg.Window(title=title, layout=layout, size=size, keep_on_top=True, finalize=True, modal=True, disable_minimize=True, force_toplevel=True)
    window = sg.Window(title=tr(title), layout=layout, size=size, keep_on_top=True, finalize=True, modal=True,
                       disable_minimize=True, grab_anywhere=False)
    toBeSent = False
    while True:
        event, values = window.read()
        if event == 'Send':
            toBeSent = True
        break
    window.close()
    return toBeSent


def displayScrollableColumnWithHeader(header: str, contentToBeDisplayed: str, title: str = "Scrollable Data",
                                      buttonName: str = "Save", size=(None, None)):
    sg.theme("DarkBlue16")
    layout = [[sg.Text(header, font=("Courier New", 12, "bold"))],
              [sg.Column([[sg.Text(contentToBeDisplayed, font=("Courier New", 12))]], scrollable=True,
                         vertical_scroll_only=True, size=size)],
              [sg.Button(tr(buttonName), key=buttonName)],
              ]
    # window = sg.Window(title=title, layout=layout, modal = True, keep_on_top=True, finalize=True, disable_minimize=True, force_toplevel=True)
    window = sg.Window(title=tr(title), layout=layout, modal=True, keep_on_top=True, finalize=True, disable_minimize=True,
                       grab_anywhere=False)
    toBeActed = False
    while True:
        event, values = window.read()
        if event == buttonName:
            toBeActed = True
        break
    window.close()
    return toBeActed


# def getJustPassword(textToShow : str = "Enter passsword", modal : bool = False):
#     sg.theme('LightBlue2')
#     password = sg.popup_get_text(
#         f'{textToShow}', password_char='*', modal = True, keep_on_top=True)
#     if password is not None:
#         password = password.strip()
#     else:
#         password = ''
#     return password

def getJustPassword(textToShow: str = "Enter password", modal: bool = False):
    """Prompt for a password with a focused input field in LightBlue2 theme."""
    sg.theme('LightBlue2')

    # Edge Case: Empty or None textToShow
    if not textToShow or textToShow.isspace():
        textToShow = "Enter password"
    textToShow = tr(textToShow)

    # Font: Use Helvetica, size 16 for consistency with getSimpleInput
    font = ("Helvetica", 16)
    button_font = ("Helvetica", 16)

    # Edge Case: Long textToShow
    max_line_length = 60  # Prevent overly wide prompts
    if any(len(line) > max_line_length for line in textToShow.split("\n")):
        # each line wrapped on its own (textwrap.wrap of the whole text joined the lines of a multi-line message)
        textToShow = "\n".join("\n".join(textwrap.wrap(line, width=max_line_length)) or ""
                                for line in textToShow.split("\n"))
    text_width = max(len(line) for line in textToShow.split("\n")) if textToShow else 20

    layout = [
        [sg.Text(textToShow, key='-TEXT-', font=font, justification="center", size=(text_width, None))],
        [sg.InputText(key='-PASSWORD-', font=font, password_char='*', size=(30, 1))],
        [sg.Button(tr("OK"), key="-OK-", size=(10, 1), font=button_font),
         sg.Button(tr("Cancel"), key="-CANCEL-", size=(10, 1), font=button_font)]
    ]

    window = sg.Window(
        tr("Password Input"),
        layout,
        modal=True,  # Original uses modal=True, overriding parameter for consistency
        keep_on_top=True,
        grab_anywhere=False,
        finalize=True,
        return_keyboard_events=True,
        element_justification="center",
        margins=(10, 10)
    )

    # Focus password input field and bind Enter key
    try:
        window['-PASSWORD-'].set_focus()
        # print("Password input focused")  # Debug
    except Exception:
        # print(f"Focus failed: {e}")
        window.bring_to_front()  # Fallback

    window['-PASSWORD-'].bind("<Return>", "_Enter")

    while True:
        event, values = window.read()
        # print(f"Event: {event}")  # Debug
        if event in ("-OK-", "-PASSWORD-_Enter"):  # OK button or Enter key
            password = values['-PASSWORD-']
            if password is not None:
                password = password.strip()
            else:
                password = ''
            break
        elif event in ("-CANCEL-", sg.WIN_CLOSED):  # Cancel button or window close
            password = ''
            break

    window.close()
    return password


# ****************************************** End - Utility Methods ************************************************

# ****************************************** Begin - User Management Methods ****************************************

def createAccount(currentUser: str, currentRole: str = "Supervisor", modal: bool = True):
    global aWindowIsInProgress
    username: str = ''
    password: str = ''
    email: str = ''
    mobile: str = ''
    role: str = 'Operator'
    firstname: str = ''
    middlename: str = ''
    lastname: str = ''
    submitted: bool = False
    successfullyInserted: bool = False
    nExistingRecords: int = 0

    if aWindowIsInProgress:
        # flashSimpleMessage("A menu operation is already in progress", auto_close_duration=2)
        return submitted, successfullyInserted, nExistingRecords, username, firstname, middlename, lastname, password, email, mobile, role

    aWindowIsInProgress = True

    db_name = getDatabaseName()
    userData = getIdAndUsernamesAndPasswordsAndRolesForActiveUsers(db_name)
    currentUsernames = []
    for aRecord in userData:
        currentUsernames.append(aRecord[1])

    sg.theme('LightBlue3')
    layout = [
        [sg.Text(tr("Create Username"), size=(20, 1), font=16), sg.InputText(key='-username-', font=16)],
        [sg.Text(tr("First Name"), size=(20, 1), font=16), sg.InputText(key='-firstname-', font=16)],
        [sg.Text(tr("Middle Name"), size=(20, 1), font=16), sg.InputText(key='-middlename-', font=16)],
        [sg.Text(tr("Last Name"), size=(20, 1), font=16), sg.InputText(key='-lastname-', font=16)],
        [sg.Text(tr("Create Password"), size=(20, 1), font=16), sg.InputText(key='-password-', font=16, password_char='*')],
        [sg.Text(tr("Re-enter Password"), size=(20, 1), font=16),
         sg.InputText(key='-password1-', font=16, password_char='*')],
        [sg.Text(tr("E-mail"), size=(20, 1), font=16), sg.InputText(key='-email-', font=16)],
        [sg.Text(tr("Mobile"), size=(20, 1), font=16), sg.InputText(key='-mobile-', font=16)],
        [sg.Text(tr("Role"), size=(20, 1), font=16),
         sg.Combo(values=allowed_roles[2:], default_value=allowed_roles[2], font=16,
                  k='-role-')] if currentRole == "Supervisor" else
        [sg.Text(tr("Role"), size=(20, 1), font=16),
         sg.Combo(values=allowed_roles, default_value=allowed_roles[2], font=16, k='-role-')],
        [sg.Button(tr("Submit"), key="Submit"), sg.Button(tr("Cancel"), key="Cancel")]
    ]

    window = sg.Window(tr("Create New Account"), layout, modal=True, keep_on_top=True, finalize=True, disable_minimize=True,
                       grab_anywhere=False, disable_close=True)
    window['-username-'].set_focus()
    window['-role-'].bind("<Return>", "_Enter")

    while True:
        event, values = window.read()
        username: str = ''
        password: str = ''
        email: str = ''
        mobile: str = ''
        role: str = 'Operator'
        firstname: str = ''
        middlename: str = ''
        lastname: str = ''
        submitted: bool = False
        successfullyInserted: bool = False
        nExistingRecords: int = 0
        if event == 'Cancel' or event == sg.WIN_CLOSED:
            submitted = False
            showErrorMessage("Cancelling user addition.", auto_close_duration=2)
            break
        else:
            if event in ("Submit", "-role-_Enter"):
                submitted = True
                # print('Clicked Submit')
                username = values['-username-'].strip()
                firstname = values['-firstname-'].strip()
                middlename = values['-middlename-'].strip()
                lastname = values['-lastname-'].strip()
                password = values['-password-'].strip()
                password1 = values['-password1-'].strip()
                email = values['-email-'].strip()
                mobile = values['-mobile-'].strip()
                role = values['-role-'].strip()
                if username in currentUsernames:
                    showErrorMessage(trf("Username {username} already exists. Please change and submit.", username=username))
                    sg.theme('LightBlue3')
                    username = ''
                    password = ''
                    email = ''
                    mobile = ''
                    role = 'Operator'
                    firstname = ''
                    middlename = ''
                    lastname = ''
                    submitted = False
                    successfullyInserted = False
                    nExistingRecords = 0
                elif len(username) < 5:
                    username = ''
                    password = ''
                    email = ''
                    mobile = ''
                    role = 'Operator'
                    firstname = ''
                    middlename = ''
                    lastname = ''
                    submitted = False
                    successfullyInserted = False
                    nExistingRecords = 0
                    showErrorMessage("Username has to be at least 5 characters. Please re-enter and submit.")
                    sg.theme('LightBlue3')
                elif password != password1:
                    username = ''
                    password = ''
                    email = ''
                    mobile = ''
                    role = 'Operator'
                    firstname = ''
                    middlename = ''
                    lastname = ''
                    submitted = False
                    successfullyInserted = False
                    nExistingRecords = 0
                    showErrorMessage("The 2 password entries do not match. Please re-enter and submit.")
                    sg.theme('LightBlue3')
                elif len(password) < 6:
                    username = ''
                    password = ''
                    email = ''
                    mobile = ''
                    role = 'Operator'
                    firstname = ''
                    middlename = ''
                    lastname = ''
                    submitted = False
                    successfullyInserted = False
                    nExistingRecords = 0
                    showErrorMessage("The password must have at least 6 characters.")
                    sg.theme('LightBlue3')
                elif len(firstname) == 0 and len(middlename) == 0 and len(lastname) == 0:
                    username = ''
                    password = ''
                    email = ''
                    mobile = ''
                    role = 'Operator'
                    firstname = ''
                    middlename = ''
                    lastname = ''
                    submitted = False
                    successfullyInserted = False
                    nExistingRecords = 0
                    showErrorMessage("At least 1 of first, middle, or last name is needed.")
                    sg.theme('LightBlue3')
                else:
                    confirmationMessage = trf("Username : {username}\nFirst Name : {firstname}\nMiddle Name : {middlename}\nLast Name: {lastname}\nemail : {email}\nMobile : {mobile}\nRole : {role}", username=username, firstname=firstname, middlename=middlename, lastname=lastname, email=email, mobile=mobile, role=tr(role))
                    confirmed: str = getConfirmation(confirmationMessage)
                    if confirmed.upper() == 'OK':
                        try:
                            db_name = getDatabaseName()
                            successfullyInserted, nExistingRecords = insertNewUser(db_name=db_name, username=username,
                                                                                   password=password,
                                                                                   first_name=firstname,
                                                                                   middle_name=middlename,
                                                                                   last_name=lastname, role_name=role,
                                                                                   email=email, mobile=mobile)
                            if successfullyInserted:
                                try:
                                    # insertAuditRecord(db_name=db_name, action=ADDED_NEW_USER, user=currentUser, role=currentRole,
                                    #                   remarks=f"Created user {username} with role {role}")
                                    progressBar(message="Creating new account...")
                                except Exception:
                                    showErrorMessage(
                                        "Account could not be created. Likely reason is a database access problem.")
                                    sg.theme('LightBlue3')
                            elif nExistingRecords > 0:
                                try:
                                    showErrorMessage(
                                        "Account could not be created. User id already exists")
                                    # insertAuditRecord(db_name=db_name, action=ADDED_NEW_USER, user=currentUser, role=currentRole,
                                    #                   remarks=f"Could not create user {username} with role {role}")
                                    sg.theme('LightBlue3')
                                except Exception:
                                    noteSuppressed()
                        except Exception:
                            username = ''
                            password = ''
                            email = ''
                            mobile = ''
                            role = 'Operator'
                            firstname = ''
                            middlename = ''
                            lastname = ''
                            submitted = False
                            successfullyInserted = False
                            nExistingRecords = 0
                            showErrorMessage(
                                "Account could not be created. Likely reason is a database access problem.")
                            sg.theme('LightBlue3')
                        break
                    else:
                        username = ''
                        password = ''
                        email = ''
                        mobile = ''
                        role = 'Operator'
                        firstname = ''
                        middlename = ''
                        lastname = ''
                        submitted = False
                        successfullyInserted = False
                        nExistingRecords = 0
                        showErrorMessage("Please re-enter / re-check and submit.")
                        sg.theme('LightBlue3')
    # print('Exiting while True')
    aWindowIsInProgress = False
    window.close()
    return submitted, successfullyInserted, nExistingRecords, username, firstname, middlename, lastname, password, email, mobile, role


def login(modal: bool = True):
    global aWindowIsInProgress
    aWindowIsInProgress = False

    db_name = getDatabaseName()
    userData = getIdAndUsernamesAndPasswordsAndRolesForActiveUsers(db_name)
    printLight(userData)
    validUsernames = []
    for aRecord in userData:
        validUsernames.append(aRecord[1])
    username: str = ''
    password: str = ''
    rolename: str = ''
    submitted: bool = False
    successfullyLoggedIn: bool = False
    sg.theme("LightBlue2")
    if len(validUsernames) == 0:
        showErrorMessage("No users configured in database", auto_close_duration=5)
        # submitted, successfullyInserted, nExistingRecords, username, firstname, middlename, lastname, password, email, mobile, role = createAccount(currentUser, currentRole=allowed_roles[0])
        return submitted, successfullyLoggedIn, username, password, rolename
    else:
        layout = [
            # [sg.Text("Username", size =(15, 1), font=16),sg.InputText(key='-username-', font=16)],
            [sg.Text("Username", size=(20, 1), font=16),
             sg.Combo(values=validUsernames, default_value=validUsernames[0] if len(validUsernames) > 0 else '',
                      font=16, readonly=True, k='-username-')],
            [sg.Text("Password", size=(20, 1), font=16), sg.InputText(key='-password-', password_char='*', font=16)],
            [sg.Button('Login'), sg.Button('Cancel')]
        ]

        aWindowIsInProgress = True

        window = sg.Window("Login Screen", layout, return_keyboard_events=True, modal=True, keep_on_top=True,
                           finalize=True, disable_minimize=True, grab_anywhere=False, disable_close=True)
        window['-password-'].set_focus()
        window['-password-'].bind("<Return>", "_Enter")

        while True and aWindowIsInProgress:
            event, values = window.read()
            # print(f"Event: {event}")  # Debug: Print every event
            if event == "Cancel" or event == sg.WIN_CLOSED:
                username: str = ''
                password: str = ''
                rolename: str = ''
                submitted = True
                successfullyLoggedIn = False
                showErrorMessage("Cancelling login. The system will exit.")
                break
            else:
                if event in ("Login", "-password-_Enter"):
                    submitted = True
                    username = values['-username-']
                    password = values['-password-']
                    index = -1
                    for i, aUsername in enumerate(validUsernames):
                        if aUsername == username:
                            index = i
                            break
                    if index != -1:
                        if password == userData[index][2]:
                            rolename = userData[index][3]
                            successfullyLoggedIn = True
                        else:
                            username: str = ''
                            password: str = ''
                            rolename: str = ''
                            submitted = False
                            successfullyLoggedIn = False
                    if successfullyLoggedIn:
                        try:
                            flashSimpleMessage(f"Welcome, {username} ! You are logging in at {getCurrentTime()}",
                                               auto_close_duration=4)
                            sg.theme("LightBlue2")
                            # insertAuditRecord(db_name=db_name, action=LOGGED_IN, user=username, role=rolename, remarks=f"Successfully logged in")
                        except Exception:
                            noteSuppressed()
                    else:
                        try:
                            showErrorMessage(
                                "Incorrect login credentials. The system allows upto 5 consecutive unsuccessful login attempts.")
                            # insertAuditRecord(db_name=db_name, action=LOGGED_IN, user=username, role=rolename,
                            #                   remarks=f"Could not log into system due to wrong password")
                            sg.theme("LightBlue2")
                        except Exception:
                            noteSuppressed()
                        username: str = ''
                        password: str = ''
                        rolename: str = ''
                        submitted = False
                        successfullyLoggedIn = False
                    break
        window.close()
    aWindowIsInProgress = False
    return submitted, successfullyLoggedIn, username, password, rolename


def loginStraightThrough():
    """Straight-through login (CHANGES 401): no login dialog; the user login.straight.through.username (admin) is taken
    from the active users of the mode's database, without a password, if its role is Administrator. Returns login()'s
    tuple (submitted, successfullyLoggedIn, username, password, rolename), or None when straight-through login is off or
    not possible (user missing, inactive or not an Administrator, database not readable) - the caller then shows the
    login dialog as before. The login dialog (login()) is unchanged."""
    from Configuration import CosThetaConfigurator
    if not CosThetaConfigurator.getTuning("login.straight.through", True):
        return None
    wanted = str(CosThetaConfigurator.getTuning("login.straight.through.username", "admin")).strip()
    try:
        userData = getIdAndUsernamesAndPasswordsAndRolesForActiveUsers(getDatabaseName())
    except Exception as e:
        printBoldRed(f"Straight-through login: users could not be read ({e}); showing the login dialog")
        return None
    for aRecord in userData or []:
        if aRecord[1] == wanted:
            if aRecord[3] != allowed_roles[0]:
                printBoldRed(f"Straight-through login: user '{wanted}' has role '{aRecord[3]}', not "
                             f"'{allowed_roles[0]}'; showing the login dialog")
                return None
            printBoldGreen(f"Straight-through login as '{wanted}' ({aRecord[3]}) - login.straight.through=True")
            return True, True, wanted, aRecord[2], aRecord[3]
    printBoldRed(f"Straight-through login: no active user '{wanted}'; showing the login dialog")
    return None


def changePasswordForSelf(currentUser: str, currentRole: str, modal: bool = True):
    global aWindowIsInProgress
    password1: str = ''
    password2: str = ''
    submitted: bool = False

    if aWindowIsInProgress:
        # flashSimpleMessage("A menu operation is already in progress", auto_close_duration=2)
        return submitted, currentUser, password1

    db_name = getDatabaseName()
    userData = getIdAndUsernamesAndPasswordsAndRolesForActiveUsers(db_name)
    aWindowIsInProgress = True

    currentPassword = None
    if currentUser is not None:
        for aRecord in userData:
            if aRecord[1] == currentUser:
                currentPassword = aRecord[2]
                break
    sg.theme('LightBlue2')
    layout = [
        [sg.Text(tr("Current Password"), size=(20, 1), font=16),
         sg.InputText(key='-currentPassword-', font=16, password_char='*')],
        [sg.Text(tr("Enter New Password"), size=(20, 1), font=16),
         sg.InputText(key='-newpassword1-', font=16, password_char='*')],
        [sg.Text(tr("Re-enter New Password"), size=(20, 1), font=16),
         sg.InputText(key='-newpassword2-', font=16, password_char='*')],
        [sg.Button(tr("Submit"), key="Submit"), sg.Button(tr("Cancel"), key="Cancel")]
    ]

    window = sg.Window(trf("Change Password for user : {user}", user=currentUser), layout, modal=True, keep_on_top=True, finalize=True,
                       disable_minimize=True, grab_anywhere=False, disable_close=True)
    window['-currentPassword-'].set_focus()
    window['-newpassword2-'].bind("<Return>", "_Enter")

    while True:
        event, values = window.read()
        if event == 'Cancel' or event == sg.WIN_CLOSED:
            submitted = False
            password1 = ''
            password2 = ''
            break
        else:
            if event in ("Submit", "-newpassword2-_Enter"):
                submitted = True
                # print('Clicked Submit')
                currPassword = values['-currentPassword-']
                password1 = values['-newpassword1-']
                password2 = values['-newpassword2-']
                if (currPassword == currentPassword) and (password1 == password2) and (currPassword != password1) and (
                        len(password1) >= 6):
                    try:
                        updatePassword(db_name=db_name, username=currentUser, password=password1)
                        progressBar(trf("Changing password for {user}", user=currentUser), theme="DarkBlue16")
                        # insertAuditRecord(db_name=db_name, action=CHANGED_OWN_PASSWORD, user=currentUser, role=currentRole,
                        #                   remarks=f"Successfully changed own password")
                    except Exception:
                        noteSuppressed()
                    break
                elif len(password1) < 6:
                    submitted = False
                    password1 = ''
                    password2 = ''
                    showErrorMessage("Minimum length of password should be 6 characters. Enter data again.")
                    sg.theme('LightBlue2')
                elif (currPassword != currentPassword):
                    submitted = False
                    password1 = ''
                    password2 = ''
                    showErrorMessage("Current password does not match. Enter data again.")
                    sg.theme('LightBlue2')
                elif password1 != password2:
                    submitted = False
                    password1 = ''
                    password2 = ''
                    showErrorMessage("The 2 new passwords do not match. Enter data again.")
                    sg.theme('LightBlue2')
                elif (currPassword == password1):
                    submitted = False
                    password1 = ''
                    password2 = ''
                    showErrorMessage("The new password should not be same as previous password. Enter data again.")
                    sg.theme('LightBlue2')
    window.close()
    aWindowIsInProgress = False
    return submitted, currentUser, password1


def changePassword(currentUser: str, currentRole: str = "Supervisor", modal: bool = True):
    global aWindowIsInProgress
    if aWindowIsInProgress:
        # flashSimpleMessage("A menu operation is already in progress", auto_close_duration=2)
        return False, None, None

    db_name = getDatabaseName()
    userData = getIdAndUsernamesAndPasswordsAndRolesForActiveUsers(db_name)

    aWindowIsInProgress = True
    chosenUser = None
    validUsernames = []
    validOperatorUsernames = []
    for aRecord in userData:
        if (aRecord[1] != "superuser") and (aRecord[1] != currentUser):
            validUsernames.append(aRecord[1])
            if aRecord[3] == "Operator":
                validOperatorUsernames.append(aRecord[1])
    # if username not in validUsernames:
    #     showErrorMessage(f"No user in database with username {username}")
    #     return False, None, None
    # currentPassword = None
    # if username is not None:
    #     for aRecord in userData:
    #         if aRecord[1] == username:
    #             currentPassword = aRecord[2]
    #             break
    if len(validUsernames) == 0:
        showErrorMessage("No users available in database for changing password", auto_close_duration=2)
        aWindowIsInProgress = False
        return False, None, None
    password1: str = ''
    password2: str = ''
    submitted: bool = False
    sg.theme('LightBlue2')
    if currentRole == "Administrator":
        layout = [
            [sg.Text(tr("Username"), size=(20, 1), font=16),
             sg.Combo(values=validUsernames, default_value=validUsernames[0] if len(validUsernames) > 0 else '',
                      font=16, k='-username-')],
            [sg.Text(tr("Enter New Password"), size=(20, 1), font=16),
             sg.InputText(key='-newpassword1-', font=16, password_char='*')],
            [sg.Text(tr("Re-enter New Password"), size=(20, 1), font=16),
             sg.InputText(key='-newpassword2-', font=16, password_char='*')],
            [sg.Button(tr("Submit"), key="Submit"), sg.Button(tr("Cancel"), key="Cancel")]
        ]
    elif currentRole == "Manager" or currentRole == "Supervisor":
        if len(validOperatorUsernames) == 0:
            showErrorMessage("No operators available in database for changing password", auto_close_duration=2)
            aWindowIsInProgress = False
            return False, None, None
        layout = [
            [sg.Text(tr("Username"), size=(20, 1), font=16),
             sg.Combo(values=validOperatorUsernames,
                      default_value=validOperatorUsernames[0] if len(validOperatorUsernames) > 0 else '', font=16,
                      k='-username-')],
            [sg.Text(tr("Enter New Password"), size=(20, 1), font=16),
             sg.InputText(key='-newpassword1-', font=16, password_char='*')],
            [sg.Text(tr("Re-enter New Password"), size=(20, 1), font=16),
             sg.InputText(key='-newpassword2-', font=16, password_char='*')],
            [sg.Button(tr("Submit"), key="Submit"), sg.Button(tr("Cancel"), key="Cancel")]
        ]
    else:
        showErrorMessage(trf("Unknown Role : {role}", role=currentRole), auto_close_duration=2)
        aWindowIsInProgress = False
        return False, None, None

    # else:
    #     layout = [
    #                 [sg.Text("Current Password", size=(20, 1), font=16), sg.InputText(key='-currentPassword-', font=16, password_char='*')],
    #                 [sg.Text("Enter New Password", size=(20, 1), font=16), sg.InputText(key='-newpassword1-', font=16, password_char='*')],
    #                 [sg.Text("Re-enter New Password", size=(20, 1), font=16), sg.InputText(key='-newpassword2-', font=16, password_char='*')],
    #                 [sg.Button("Submit"), sg.Button("Cancel")]
    #             ]

    window = sg.Window(tr("Change Password for users : "), layout, modal=True, keep_on_top=True, finalize=True,
                       disable_minimize=True, grab_anywhere=False, disable_close=True)
    window['-username-'].set_focus()
    window['-newpassword2-'].bind("<Return>", "_Enter")

    while True:
        event, values = window.read()
        if event == 'Cancel' or event == sg.WIN_CLOSED:
            password1 = ''
            password2 = ''
            submitted = False
            break
        else:
            if event in ("Submit", "-newpassword2-_Enter"):
                submitted = True
                # print('Clicked Submit')
                # if currentRole == "Operator":
                #     currPassword = values['-currentPassword-']
                #     password1 = values['-newpassword1-']
                #     password2 = values['-newpassword2-']
                #     if (currPassword == currentPassword) and (password1 == password2):
                #         updatePassword(username=username, password=password1)
                #         progressBar(f"Changing password for {username}", theme="DarkBlue16")
                #         break
                #     elif (currPassword != currentPassword):
                #         showErrorMessage("Current password does not match. Enter data again.")
                #     elif password1 != password2:
                #         showErrorMessage("The 2 new passwords do not match. Enter data again.")
                # else:
                chosenUser = values['-username-']
                password1 = values['-newpassword1-']
                password2 = values['-newpassword2-']
                if (password1 != password2):
                    password1 = ''
                    password2 = ''
                    submitted = False
                    showErrorMessage("The 2 new passwords do not match. Enter data again.")
                    sg.theme('LightBlue2')
                elif len(password1) < 6:
                    password1 = ''
                    password2 = ''
                    submitted = False
                    showErrorMessage("Minimum length of password should be 6 characters. Enter data again.")
                    sg.theme('LightBlue2')
                else:
                    try:
                        updatePassword(db_name=db_name, username=chosenUser, password=password1)
                        progressBar(trf("Changing password for {user}", user=chosenUser), theme="DarkBlue16")
                        # insertAuditRecord(db_name=db_name, action=CHANGED_OTHERS_PASSWORD, user=currentUser, role=currentRole,
                        #                   remarks=f"Successfully changed password for {chosenUser}")
                    except Exception:
                        noteSuppressed()
                    break
    window.close()
    aWindowIsInProgress = False
    return submitted, chosenUser, password1


def inactivateUser(currentUser: str, currentRole: str = "Supervisor", modal: bool = True):
    global aWindowIsInProgress
    if aWindowIsInProgress:
        # flashSimpleMessage("A menu operation is already in progress", auto_close_duration=2)
        return False, None

    db_name = getDatabaseName()
    userData = getIdAndUsernamesAndPasswordsAndRolesForActiveUsers(db_name)

    aWindowIsInProgress = True
    validUsernames = []
    validOperatorUsernames = []
    for aRecord in userData:
        if canBeInactivated(aRecord[1]):        # CHANGES 503: not superuser, admin, costheta
            validUsernames.append(aRecord[1])
            if aRecord[3].lower() == "operator":
                validOperatorUsernames.append(aRecord[1])

    if len(validUsernames) == 0:
        showErrorMessage("No users registered in database")
        aWindowIsInProgress = False
        return False, None
    submitted = False
    username = None
    sg.theme('DarkRed1')
    if currentRole.lower() == "administrator":
        layout = [
            [sg.Text(tr("Username : "), size=(20, 1), font=16),
             sg.Combo(values=validUsernames, default_value=validUsernames[0] if len(validUsernames) > 0 else '',
                      font=16, k='-username-')],
            [sg.Button(tr("Submit"), key="Submit"), sg.Button(tr("Cancel"), key="Cancel")]
        ]
    elif currentRole.lower() == "manager" or currentRole.lower() == "supervisor":
        if len(validOperatorUsernames) == 0:
            showErrorMessage("No users registered in database")
            aWindowIsInProgress = False
            return False, None
        layout = [
            [sg.Text(tr("Username : "), size=(20, 1), font=16),
             sg.Combo(values=validOperatorUsernames,
                      default_value=validOperatorUsernames[0] if len(validOperatorUsernames) > 0 else '', font=16,
                      k='-username-')],
            [sg.Button(tr("Submit"), key="Submit"), sg.Button(tr("Cancel"), key="Cancel")]
        ]
    else:
        showErrorMessage(trf("Unknown Role : {role}", role=currentRole))
        aWindowIsInProgress = False
        return False, None

    window = sg.Window(tr("Inactivate User"), layout, return_keyboard_events=True, modal=True, keep_on_top=True,
                       finalize=True, disable_minimize=True, grab_anywhere=False, disable_close=True)
    window['-username-'].set_focus()
    window['-username-'].bind("<Return>", "_Enter")

    while True:
        event, values = window.read()
        if event == 'Cancel' or event == sg.WIN_CLOSED:
            username = None
            submitted = False
            break
        else:
            if event in ("Submit", "-username-_Enter"):
                submitted = True
                # print('Clicked Submit')
                username = values['-username-']
                confirmationStatement = trf("Inactivate user {username}. Are you sure ?", username=username)
                confirmed: str = getConfirmation(confirmationStatement)
                if (confirmed.upper() == 'OK'):
                    try:
                        inactivateUserInDatabase(db_name=db_name, username=username)
                        # insertAuditRecord(db_name=db_name, action=INACTIVATED_USER, user=currentUser, role=currentRole,
                        #                   remarks=f"Successfully inactivated user {username}")
                        progressBar(trf("Inactivating user {username}", username=username), theme="LightBrown6")
                    except Exception:
                        noteSuppressed()
                    break
                else:
                    showErrorMessage(trf("Leaving {username} activated", username=username), auto_close_duration=2)
                    sg.theme('DarkRed1')
                    username = None
                    submitted = False
    window.close()
    aWindowIsInProgress = False
    return submitted, username


def activateUser(currentUser: str, currentRole: str, modal: bool = True):
    global aWindowIsInProgress
    if aWindowIsInProgress:
        # flashSimpleMessage("A menu operation is already in progress", auto_close_duration=2)
        return False, None

    db_name = getDatabaseName()
    userData = getIdAndUsernamesAndPasswordsForInactiveUsers(db_name=db_name)

    aWindowIsInProgress = True
    validUsernames = []
    for aRecord in userData:
        validUsernames.append(aRecord[1])
    if len(validUsernames) == 0:
        showErrorMessage("Currently there are no inactive users", auto_close_duration=2)
        aWindowIsInProgress = False
        return False, None
    submitted = False
    username = None
    sg.theme('DarkGreen4')
    layout = [
        [sg.Text(tr("Username : "), size=(20, 1), font=16),
         sg.Combo(values=validUsernames, default_value=validUsernames[0] if len(validUsernames) > 0 else '', font=16,
                  k='-username-')],
        [sg.Button(tr("Submit"), key="Submit"), sg.Button(tr("Cancel"), key="Cancel")]
    ]
    window = sg.Window(tr("Activate User"), layout, return_keyboard_events=True, modal=True, keep_on_top=True,
                       finalize=True, disable_minimize=True, grab_anywhere=False, disable_close=True)
    window['-username-'].set_focus()
    window['-username-'].bind("<Return>", "_Enter")

    while True:
        event, values = window.read()
        if event == 'Cancel' or event == sg.WIN_CLOSED:
            username = None
            submitted = False
            break
        else:
            if event in ("Submit", "-username-_Enter"):
                submitted = True
                # print('Clicked Submit')
                username = values['-username-']
                confirmationStatement = trf("Activate user {username}. Are you sure ?", username=username)
                confirmed: str = getConfirmation(confirmationStatement)
                if (confirmed.upper() == 'OK'):
                    try:
                        activateInactiveUserInDatabase(db_name=db_name, username=username)
                        # insertAuditRecord(db_name=db_name, action=ACTIVATED_USER, user=currentUser, role=currentRole,
                        #                   remarks=f"Successfully re-activated user {username}")
                        progressBar(trf("Activating user {username}", username=username), theme="LightBlue6")
                    except Exception:
                        submitted = True
                        username = None
                        pass
                    break
                else:
                    showErrorMessage(trf("Leaving {username} inactivated", username=username), auto_close_duration=2)
                    sg.theme('DarkGreen4')
                    submitted = False
                    username = None
    window.close()
    aWindowIsInProgress = False
    return submitted, username


# ****************************************** End - User Management Methods ****************************************

# ****************************************** Begin - Mode Management Method ****************************************

def chooseMode(modal: bool = True):
    global aWindowIsInProgress
    if aWindowIsInProgress:
        return "TEST"

    sg.theme('DarkTeal9')
    modes = ['Test', 'Production']
    submitted = False
    mode = modes[0]
    layout = [
        [sg.Text("Run system in Mode (Cancel to exit application):", size=(40, 1), font=16),
         sg.Combo(values=modes, default_value=modes[0], font=16, k='-mode-')],
        [sg.Button("Submit"), sg.Button("Cancel")]
    ]

    aWindowIsInProgress = True
    window = sg.Window("Choose Mode as Test or Production. Cancel will close the application.", layout,
                       return_keyboard_events=True, modal=True, keep_on_top=True, finalize=True, disable_minimize=True,
                       grab_anywhere=False, disable_close=True)
    window['-mode-'].set_focus()
    window['-mode-'].bind("<Return>", "_Enter")

    while True:
        event, values = window.read()
        if event == 'Cancel' or event == sg.WIN_CLOSED:
            submitted = False
            break
        else:
            if event in ("Submit", "-mode-_Enter"):
                submitted = True
                mode = values['-mode-']
                confirmationStatement = f"Run system in mode = {mode}"
                confirmed: str = getConfirmation(confirmationStatement)
                if (confirmed.upper() == 'OK'):
                    progressBar(f"Initialising system in mode = {mode}...", theme="DarkBlue16")
                    break
                else:
                    showErrorMessage("Please choose a mode", auto_close_duration=2)
                    sg.theme('DarkTeal9')
    window.close()
    aWindowIsInProgress = False
    if submitted:
        flashSimpleMessage(f"Currently chosen mode is {mode.upper()}")
    return submitted, mode


# ****************************************** End - Mode Management Method ****************************************

# ****************************************** Begin - Role Management Methods ****************************************

def changeRole(currentUser: str, currentRole: str = "Supervisor", modal: bool = True):
    global aWindowIsInProgress
    if aWindowIsInProgress:
        # flashSimpleMessage("A menu operation is already in progress", auto_close_duration=2)
        return False, None, None

    db_name = getDatabaseName()
    userData = getIdAndUsernamesAndPasswordsAndRolesForActiveUsers(db_name)

    aWindowIsInProgress = True
    validUsernames = []
    validOperatorUsernames = []
    for aRecord in userData:
        if aRecord[1] != "superuser":
            validUsernames.append(aRecord[1])
            if aRecord[3] == "Operator":
                validOperatorUsernames.append(aRecord[1])
    if len(validUsernames) == 0:
        showErrorMessage("No users available in database for changing role", auto_close_duration=2)
        aWindowIsInProgress = False
        return False, None, None
    submitted = False
    username: str | None = None
    role: str | None = None
    sg.theme('LightBlue2')
    if currentRole == "Administrator":
        layout = [
            [sg.Text(tr("Username : "), size=(20, 1), font=16),
             sg.Combo(values=validUsernames, default_value=validUsernames[0] if len(validUsernames) > 0 else '',
                      font=16, k='-username-')],
            [sg.Text(tr("Change Role to :"), size=(20, 1), font=16),
             sg.Combo(values=allowed_roles, default_value=allowed_roles[0], font=16, k='-role-')],
            [sg.Button(tr("Submit"), key="Submit"), sg.Button(tr("Cancel"), key="Cancel")]
        ]
    elif currentRole == "Manager" or currentRole == "Supervisor":
        if len(validOperatorUsernames) == 0:
            showErrorMessage("No operators available in database for changing role", auto_close_duration=2)
            aWindowIsInProgress = False
            return False, None, None
        layout = [
            [sg.Text(tr("Username : "), size=(20, 1), font=16),
             sg.Combo(values=validOperatorUsernames,
                      default_value=validOperatorUsernames[0] if len(validOperatorUsernames) > 0 else '',
                      font=16, k='-username-')],
            [sg.Text(tr("Change Role to :"), size=(20, 1), font=16),
             sg.Combo(values=allowed_roles[1:], default_value=allowed_roles[1], font=16, k='-role-')],
            [sg.Button(tr("Submit"), key="Submit"), sg.Button(tr("Cancel"), key="Cancel")]
        ]
    else:
        showErrorMessage(trf("Unknown Role : {role}", role=currentRole))
        aWindowIsInProgress = False
        return False, None, None

    window = sg.Window(tr("Change Role"), layout, return_keyboard_events=True, modal=True, keep_on_top=True, finalize=True,
                       disable_minimize=True, grab_anywhere=False, disable_close=True)
    window['-username-'].set_focus()
    window['-role-'].bind("<Return>", "_Enter")

    aWindowIsInProgress = True
    while True and aWindowIsInProgress:
        event, values = window.read()
        if event == 'Cancel' or event == sg.WIN_CLOSED:
            username = None
            role = None
            submitted = False
            break
        else:
            if event in ("Submit", "-role-_Enter"):
                submitted = True
                # print('Clicked Submit')
                username = values['-username-']
                role = values['-role-']
                confirmationStatement = trf("Change role of user {username} to {role}", username=username, role=tr(role))
                confirmed: str = getConfirmation(confirmationStatement)
                if (confirmed.upper() == 'OK'):
                    try:
                        updateRole(db_name=db_name, username=username, role_name=role)
                        progressBar(trf("Changing role for {username}", username=username), theme="DarkBlue16")
                        # insertAuditRecord(db_name=db_name, action=CHANGED_USER_ROLE, user=currentUser, role=currentRole,
                        #                   remarks=f"Changed role of {username} to role {role}")
                    except Exception:
                        username = None
                        role = None
                        pass
                    break
                else:
                    showErrorMessage(trf("Role not changed for {username}", username=username), auto_close_duration=2)
                    sg.theme('LightBlue2')
                    username = None
                    role = None
    window.close()
    aWindowIsInProgress = False
    return submitted, username, role


# ****************************************** End - Role Management Methods ****************************************

# ****************************************** Begin - Production Report Generation Methods *************************************

def createProductionReportByDateLimits():
    done = False

    global aWindowIsInProgress
    if aWindowIsInProgress:
        # flashSimpleMessage("A menu operation is already in progress", auto_close_duration=2)
        return done
    aWindowIsInProgress = True

    sg.theme('LightBlue3')
    db_name = getDatabaseName()
    layout = [
        [sg.Text(tr('Production Report Needed From Date : '), size=(40, 1)), sg.InputText(key='-fromdate-'),
         sg.CalendarButton(tr("Select Date"), close_when_date_chosen=True, target="-fromdate-", format='%Y-%m-%d',
                           size=(10, 1))],
        [sg.Text(tr('Production Report Needed To Date : '), size=(40, 1)), sg.InputText(key='-todate-'),
         sg.CalendarButton(tr("Select Date"), close_when_date_chosen=True, target="-todate-", format='%Y-%m-%d',
                           size=(10, 1))],
        [sg.Button(tr("Submit"), key="Submit"), sg.Button(tr("Clear"), key="Clear"), sg.Button(tr("Exit"), key="Exit")]
    ]

    window = sg.Window(tr(' Generate production report for a period'), layout, modal=True, keep_on_top=True, finalize=True,
                       disable_minimize=True, grab_anywhere=False, disable_close=False)
    window['-fromdate-'].set_focus()

    def clear_input(window):
        for key, element in window.key_dict.items():
            if isinstance(element, sg.Input):
                element.update(value='')

    while True and aWindowIsInProgress:
        event, values = window.read()
        if (event == "Exit") or (event == sg.WIN_CLOSED):
            showErrorMessage("Cancelling.\nNo report generated.", auto_close_duration=1)
            break
        if event == 'Clear':
            clear_input(window)
        if event == 'Submit':
            fromDate = values['-fromdate-']
            toDate = values['-todate-']
            fromPythonDate = datetime.strptime(fromDate, "%Y-%m-%d")
            toPythonDate = datetime.strptime(toDate, "%Y-%m-%d")
            # addDays = relativedelta(days=1)
            addDays = timedelta(days=1)
            toPythonDate = toPythonDate + addDays
            # if toPythonDate <= fromPythonDate:
            if toPythonDate < fromPythonDate:
                showErrorMessage("'To Date' cannot be less than 'From Date'", auto_close_duration=2)
                sg.theme('LightBlue3')
            else:
                toDate1 = datetime.strftime(toPythonDate, "%Y-%m-%d")
                confirmationStatement = trf("Generate summary report for period (both days inclusive):\nStartingDate : {fromDate}\nEnd date : {toDate}", fromDate=fromDate, toDate=toDate)
                confirmed: str = getConfirmation(confirmationStatement)
                if (confirmed.upper() == 'OK'):
                    try:
                        csv_data = getDataByDateLimits(startDate=fromDate, endDate=toDate1, db_name=db_name)
                        try:
                            fName = writeReportToFile(csv_data=csv_data,
                                                      reportType="ProductionReportAllModelsByDateLimits")
                            done = True
                            showMessage(trf("Report saved to {file}", file=fName))
                            # insertAuditRecord(db_name=db_name, action=SAVED_FROM_TO_REPORT, user=currentUser,
                            #                   role=currentRole,
                            #                   remarks=f"Production report from {fromDate} to {toDate} for medicine {med_name} for customer {cust_name}")
                        except Exception:
                            showErrorMessage("Report generation failed.\n", auto_close_duration=1)
                    except Exception:
                        showErrorMessage("Report generation failed.\n", auto_close_duration=1)
                    break
                else:
                    showErrorMessage("Cancelling.\nPlease choose dates again.", auto_close_duration=1)
    aWindowIsInProgress = False
    # printLight(resultKeyString)
    window.close()
    return done


def createProductionReportByModelNameAndDateLimits():
    done = False

    global aWindowIsInProgress
    if aWindowIsInProgress:
        # flashSimpleMessage("A menu operation is already in progress", auto_close_duration=2)
        return done
    aWindowIsInProgress = True

    sg.theme('LightBlue3')
    db_name = getDatabaseName()
    models = getUniqueModelNames(db_name=db_name)
    layout = [
        [sg.Text(tr("Choose Model for which you want to generate report : "), size=(55, 1), font=16),
         sg.Combo(values=models,
                  default_value=models[0] if len(models) > 0 else '',
                  font=16, k='-modelname-')],
        [sg.Text(tr('From Date : '), size=(15, 1)), sg.InputText(key='-fromdate-'),
         sg.CalendarButton(tr("Select Date"), close_when_date_chosen=True, target="-fromdate-", format='%Y-%m-%d',
                           size=(10, 1))],
        [sg.Text(tr('To Date : '), size=(15, 1)), sg.InputText(key='-todate-'),
         sg.CalendarButton(tr("Select Date"), close_when_date_chosen=True, target="-todate-", format='%Y-%m-%d',
                           size=(10, 1))],
        [sg.Button(tr("Submit"), key="Submit"), sg.Button(tr("Clear"), key="Clear"), sg.Button(tr("Exit"), key="Exit")]
    ]

    window = sg.Window(tr(' Generate production report for a model for a period'), layout, modal=True, keep_on_top=True,
                       finalize=True, disable_minimize=True, grab_anywhere=False, disable_close=False)
    try:
        window['-modelname-'].set_focus()
    except Exception:
        window.bring_to_front()

    def clear_input(window):
        for key, element in window.key_dict.items():
            if isinstance(element, sg.Input):
                element.update(value='')

    while True and aWindowIsInProgress:
        event, values = window.read()
        if (event == "Exit") or (event == sg.WIN_CLOSED):
            showErrorMessage("Cancelling.\nNo report generated.")
            break
        if event == 'Clear':
            clear_input(window)
        if event == 'Submit':
            modelName = values['-modelname-']
            fromDate = values['-fromdate-']
            toDate = values['-todate-']
            fromPythonDate = datetime.strptime(fromDate, "%Y-%m-%d")
            toPythonDate = datetime.strptime(toDate, "%Y-%m-%d")
            # addDays = relativedelta(days=1)
            addDays = timedelta(days=1)
            toPythonDate = toPythonDate + addDays
            # if toPythonDate <= fromPythonDate:
            if toPythonDate < fromPythonDate:
                showErrorMessage("'To Date' cannot be less than 'From Date'")
                sg.theme('LightBlue3')
            else:
                toDate1 = datetime.strftime(toPythonDate, "%Y-%m-%d")
                confirmationStatement = trf("Generate report for model {model} for period (both days inclusive):\nStartingDate : {fromDate}\nEnd date : {toDate}", model=modelName, fromDate=fromDate, toDate=toDate)
                confirmed: str = getConfirmation(confirmationStatement)
                if (confirmed.upper() == 'OK'):
                    try:
                        csv_data = getDataByModelNameAndDateLimits(modelName=modelName, startDate=fromDate,
                                                                   endDate=toDate1, db_name=db_name)
                        try:
                            fName = writeReportToFile(csv_data=csv_data,
                                                      reportType="ProductionReportByModelNameAndDateLimits")
                            done = True
                            showMessage(trf("Report saved to {file}", file=fName))
                            # insertAuditRecord(db_name=db_name, action=SAVED_FROM_TO_REPORT, user=currentUser,
                            #                   role=currentRole,
                            #                   remarks=f"Production report from {fromDate} to {toDate} for medicine {med_name} for customer {cust_name}")
                        except Exception:
                            showErrorMessage("Report generation failed.\n", auto_close_duration=1)
                    except Exception:
                        showErrorMessage("Report generation failed.\n", auto_close_duration=1)
                    break
                else:
                    showErrorMessage("Cancelling.\nPlease choose dates again.", auto_close_duration=1)
    aWindowIsInProgress = False
    # printLight(resultKeyString)
    window.close()
    return done


def createProductionReportByModelName():
    done = False

    global aWindowIsInProgress
    if aWindowIsInProgress:
        # flashSimpleMessage("A menu operation is already in progress", auto_close_duration=2)
        return done
    aWindowIsInProgress = True

    sg.theme('LightBlue3')
    db_name = getDatabaseName()
    models = getUniqueModelNames(db_name=db_name)
    layout = [
        [sg.Text(tr("Choose Model for which you want to generate report : "), size=(55, 1), font=16),
         sg.Combo(values=models,
                  default_value=models[0] if len(models) > 0 else '',
                  font=16, k='-modelname-')],
        [sg.Button(tr("Submit"), key="Submit"), sg.Button(tr("Clear"), key="Clear"), sg.Button(tr("Exit"), key="Exit")]
    ]

    window = sg.Window(tr(' Generate production report for a model'), layout, modal=True, keep_on_top=True, finalize=True,
                       disable_minimize=True, grab_anywhere=False, disable_close=False)
    try:
        window['-modelname-'].set_focus()
        window['-modelname-'].bind("<Return>", "_Enter")
    except Exception:
        window.bring_to_front()

    def clear_input(window):
        for key, element in window.key_dict.items():
            if isinstance(element, sg.Input):
                element.update(value='')

    while True and aWindowIsInProgress:
        event, values = window.read()
        if (event == "Exit") or (event == sg.WIN_CLOSED):
            # printBoldYellow(f"Got Window Close event in createProductionReportByModelName()")
            showErrorMessage("Cancelling.\nNo report generated.", auto_close_duration=1)
            break
        if event == 'Clear':
            clear_input(window)
        if event == 'Submit':
            modelName = values['-modelname-']
            confirmationStatement = trf("Generate report for model {model}", model=modelName)
            confirmed: str = getConfirmation(confirmationStatement)
            if (confirmed.upper() == 'OK'):
                try:
                    csv_data = getDataByModelName(modelName=modelName, db_name=db_name)
                    try:
                        fName = writeReportToFile(csv_data=csv_data, reportType="AllTimeProductionReportByModelName")
                        done = True
                        showMessage(trf("Report saved to {file}", file=fName))
                        # insertAuditRecord(db_name=db_name, action=SAVED_FROM_TO_REPORT, user=currentUser,
                        #                   role=currentRole,
                        #                   remarks=f"Production report from {fromDate} to {toDate} for medicine {med_name} for customer {cust_name}")
                    except Exception:
                        showErrorMessage("Report generation failed.\n", auto_close_duration=1)
                except Exception:
                    showErrorMessage("Report generation failed.\n", auto_close_duration=1)

                break
            else:
                showErrorMessage("Cancelling.\nPlease choose dates again.", auto_close_duration=1)
    aWindowIsInProgress = False
    # printLight(resultKeyString)
    window.close()
    return done


def createProductionReportOfTodayByModelName():
    done = False

    global aWindowIsInProgress
    if aWindowIsInProgress:
        # flashSimpleMessage("A menu operation is already in progress", auto_close_duration=2)
        return done
    aWindowIsInProgress = True

    sg.theme('LightBlue3')
    db_name = getDatabaseName()
    models = getUniqueModelNames(db_name=db_name)
    layout = [
        [sg.Text(tr("Choose Model for which you want to generate today's report : "), size=(55, 1), font=16),
         sg.Combo(values=models,
                  default_value=models[0] if len(models) > 0 else '',
                  font=16, k='-modelname-')],
        [sg.Button(tr("Submit"), key="Submit"), sg.Button(tr("Clear"), key="Clear"), sg.Button(tr("Exit"), key="Exit")]
    ]

    window = sg.Window(tr(" Generate today's production report for a model"), layout, modal=True, keep_on_top=True,
                       finalize=True, disable_minimize=True, grab_anywhere=False, disable_close=False)
    try:
        window['-modelname-'].set_focus()
        window['-modelname-'].bind("<Return>", "_Enter")
    except Exception:
        window.bring_to_front()

    def clear_input(window):
        for key, element in window.key_dict.items():
            if isinstance(element, sg.Input):
                element.update(value='')

    while True and aWindowIsInProgress:
        event, values = window.read()
        if (event == "Exit") or (event == sg.WIN_CLOSED):
            showErrorMessage("Cancelling.\nNo report generated.", auto_close_duration=1)
            break
        if event == 'Clear':
            clear_input(window)
        if event == 'Submit':
            modelName = values['-modelname-']
            confirmationStatement = trf("Generate today's report for model {model}", model=modelName)
            confirmed: str = getConfirmation(confirmationStatement)
            if (confirmed.upper() == 'OK'):
                try:
                    csv_data = getDataOfTodayByModelNumber(modelName=modelName, db_name=db_name)
                    try:
                        fName = writeReportToFile(csv_data=csv_data, reportType="DayProductionReportByModelName")
                        done = True
                        showMessage(trf("Report saved to {file}", file=fName))
                        # insertAuditRecord(db_name=db_name, action=SAVED_FROM_TO_REPORT, user=currentUser,
                        #                   role=currentRole,
                        #                   remarks=f"Production report from {fromDate} to {toDate} for medicine {med_name} for customer {cust_name}")
                    except Exception:
                        showErrorMessage("Report generation failed.\n", auto_close_duration=1)
                except Exception:
                    showErrorMessage("Report generation failed.\n", auto_close_duration=1)
                break
            else:
                showErrorMessage("Cancelling.\nPlease choose dates again.", auto_close_duration=1)
    aWindowIsInProgress = False
    # printLight(resultKeyString)
    window.close()
    return done


def createProductionReportOfToday():
    done = False

    global aWindowIsInProgress
    if aWindowIsInProgress:
        # flashSimpleMessage("A menu operation is already in progress", auto_close_duration=2)
        return done
    aWindowIsInProgress = True

    sg.theme('LightBlue3')
    db_name = getDatabaseName()
    layout = [
        [sg.Text(tr("Generate today's full production report "), size=(55, 1), font=16), ],
        [sg.Button(tr("Submit"), key="Submit"), sg.Button(tr("Clear"), key="Clear"), sg.Button(tr("Exit"), key="Exit")]
    ]

    window = sg.Window(tr(" Generate today's production report for ALL models"), layout, modal=True, keep_on_top=True,
                       finalize=True, disable_minimize=True, grab_anywhere=False, disable_close=False)

    def clear_input(window):
        for key, element in window.key_dict.items():
            if isinstance(element, sg.Input):
                element.update(value='')

    while True and aWindowIsInProgress:
        event, values = window.read()
        if (event == "Exit") or (event == sg.WIN_CLOSED):
            showErrorMessage("Cancelling.\nNo report generated.", auto_close_duration=1)
            break
        if event == 'Clear':
            clear_input(window)
        if event == 'Submit':
            confirmationStatement = "Generate today's report for all models ?"
            confirmed: str = getConfirmation(confirmationStatement)
            if (confirmed.upper() == 'OK'):
                try:
                    csv_data = getAllDataOfToday(db_name=db_name)
                    try:
                        fName = writeReportToFile(csv_data=csv_data, reportType="DayProductionReport")
                        done = True
                        showMessage(trf("Report saved to {file}", file=fName))
                        # insertAuditRecord(db_name=db_name, action=SAVED_FROM_TO_REPORT, user=currentUser,
                        #                   role=currentRole,
                        #                   remarks=f"Production report from {fromDate} to {toDate} for medicine {med_name} for customer {cust_name}")
                    except Exception:
                        showErrorMessage("Report generation failed.\n", auto_close_duration=1)
                except Exception:
                    showErrorMessage("Report generation failed.\n", auto_close_duration=1)
                break
            else:
                showErrorMessage("Cancelling.\nPlease choose dates again.", auto_close_duration=1)
    aWindowIsInProgress = False
    # printLight(resultKeyString)
    window.close()
    return done


def writeReportToFile(csv_data: str, reportType: str):
    if csv_data is None:
        return
    if reportType is None:
        return
    baseDir = CosThetaConfigurator.getInstance().getBaseDirForReports()
    relativeDirectory = f"{getCurrentMode()}/{reportType}/"
    baseFileName = f"Production_Report_{getTodaysDateAsString()}"
    fullFileName = f"{baseDir}{relativeDirectory}{baseFileName}_{getCurrentTime()}.csv"
    os.makedirs(os.path.dirname(fullFileName), exist_ok=True)
    with open(fullFileName, 'w', newline='') as file:
        file.write(csv_data)
    return fullFileName


# ****************************************** End - Production Report Generation Methods *************************************


# ****************************************** Start - Machine Settings *************************************
# Settings written to the PLC at the start of each cycle (state 2): rotation RPM, tightening torque setpoints 1 and 2,
# number of rotations of rounds 1 and 2 and the order of the rounds for LHS and RHS (CHANGES 234), the Station 2 first
# tightening speeds and changeover torque (CHANGES 474) - per model (the models of qrcode.partmapping.N). Stored in machine_settings (a new
# row per change, with the model and who changed it); the IOServer reads the latest row of the QR code's model at the
# start of each component, so a change applies from that model's next component.

MACHINE_SETTINGS_ROLES = ("administrator", "supervisor")
MACHINE_SETTINGS_FIELDS = (
    # key, label, input kind
    ("rotation_rpm", N_("Rotation RPM (20 - 40)"), "int"),
    ("tightening_torque1_setpoint", N_("Tightening Torque 1 Setpoint, Nm (0.01 - 19.99)"), "decimal"),
    ("tightening_torque2_setpoint", N_("Tightening Torque 2 Setpoint, Nm (0.01 - 19.99)"), "decimal"),
    ("no_of_rotations_round1", N_("Free Rotation Torque : No. of Rotations in 1st Round (1 - 4)"), "count"),   # CHANGES 486
    ("no_of_rotations_round2", N_("Free Rotation Torque : No. of Rotations in 2nd Round (1 - 4)"), "count"),
    # Station 2 first tightening (CHANGES 474): nut runner fast, then slow past the changeover torque; hub rotation speed
    # before / after. Limits from persistence's MACHINE_SETTINGS_LIMITS / MACHINE_SETTINGS_BELOW; since CHANGES 482 the
    # ranges come from the properties file ({range} in the label is filled from them, fieldLabel) and every one takes up
    # to 2 decimals.
    ("initial_tightening_speed", N_("Initial Tightening Speed, rpm ({range})"), "decimal"),
    ("final_tightening_speed", N_("Final Tightening Speed, rpm ({range}, < initial)"), "decimal"),
    ("initial_hub_rotation_speed", N_("Initial Hub Rotation Speed, rpm ({range})"), "decimal"),
    ("final_hub_rotation_speed", N_("Final Hub Rotation Speed, rpm ({range})"), "decimal"),
    ("torque_for_speed_changeover", N_("Speed Changeover Torque, Nm ({range}, < Torque 1)"), "decimal"),
)


def fieldLabel(key: str, label: str) -> str:
    """A Machine Settings label in the frontend's language, its {range} filled from MACHINE_SETTINGS_LIMITS (CHANGES 482:
    the speed settings' ranges are in the properties file)."""
    text = tr(label)
    if "{range}" in text and key in MACHINE_SETTINGS_LIMITS:
        lo, hi = MACHINE_SETTINGS_LIMITS[key][:2]
        text = text.replace("{range}", f"{lo:g} - {hi:g}")
    return text
# per-model choices (drop-downs; CHANGES 234): key, label. Values: ROTATION_ORDERS (CW.CCW / CCW.CW), shown as stored.
# The side's order picks which round the PLC is given as clockwise and which as counter-clockwise.
MACHINE_SETTINGS_CHOICE_FIELDS = (
    ("rotation_order_lhs", N_("Order of Rotations for LHS")),
    ("rotation_order_rhs", N_("Order of Rotations for RHS")),
)


# per-model switches (checkboxes), stored with the numeric settings: key, label
MACHINE_SETTINGS_FLAG_FIELDS = (
    ("bypass_press_and_tightening2", N_("Bypass Component Press and Second Tightening")),
)
# Passwords (user, 2026-11-13 / 2026-11-15 / 2026-11-17): from the properties file, read at each use
#   machine.settings.password         to open the dialog, and again at Save (entering it confirms the change; no Yes / No)
#   machine.settings.bypass.password  in addition at Save, when "Bypass Component Press and Second Tightening" changes


def machineSettingsPassword() -> str:
    return CosThetaConfigurator.getInstance().getMachineSettingsPassword()


def machineSettingsBypassPassword() -> str:
    return CosThetaConfigurator.getInstance().getMachineSettingsBypassPassword()


def machineSettingsChanges(settings: dict, current: dict) -> list:
    """The changes Save would make, one line each ("Rotation RPM: 30 -> 35")."""
    lines = []
    for key, label, kind in MACHINE_SETTINGS_FIELDS:
        old, new = current.get(key), settings.get(key)
        if old is None or abs(float(old) - float(new)) > 1e-9:
            fmt = (lambda v: f"{float(v):.2f}") if kind == "decimal" else (lambda v: str(int(round(float(v)))))
            lines.append(f"{fieldLabel(key, label).split(' (')[0]}: {fmt(old) if old is not None else '-'} -> {fmt(new)}")
    for key, label in MACHINE_SETTINGS_CHOICE_FIELDS:
        old, new = current.get(key), settings.get(key)
        if old != new:
            lines.append(f"{tr(label)}: {old if old is not None else '-'} -> {new}")
    for key, label in MACHINE_SETTINGS_FLAG_FIELDS:
        if bool(current.get(key, False)) != bool(settings.get(key, False)):
            lines.append(f"{tr(label)}: {tr('Yes') if settings.get(key) else tr('No')}")
    return lines


def askMachineSettingsOpenPassword() -> bool:
    """Opening Machine Settings: the machine settings password. False (dialog not opened) if cancelled or wrong."""
    entered = getJustPassword("Enter the password to open the machine settings")
    if entered is None or entered == "":
        return False
    if entered != machineSettingsPassword():
        showErrorMessage("Wrong password: machine settings not opened")
        return False
    return True


def confirmMachineSettingsChange(model: str, settings: dict, current: dict) -> bool:
    """Save: the machine settings password again, with the changes listed - entering it is the confirmation (no
    Yes / No since 2026-11-17); if the bypass switch changes, also the bypass password, worded the same way."""
    lines = machineSettingsChanges(settings, current)
    changes = "\n".join(lines) if lines else tr("(no change)")
    entered = getJustPassword(trf("Change the machine settings for {model}:\n\n{changes}\n\nEntering the password confirms this change.\n"
                                  "Enter the machine settings password:", model=model, changes=changes))
    if entered is None or entered == "":
        return False
    if entered != machineSettingsPassword():
        showErrorMessage("Wrong password: machine settings not changed")
        return False
    bypassChanged = any(bool(current.get(key, False)) != bool(settings.get(key, False))
                        for key, _ in MACHINE_SETTINGS_FLAG_FIELDS)
    if bypassChanged:
        newValue = tr("Yes") if any(bool(settings.get(key, False)) for key, _ in MACHINE_SETTINGS_FLAG_FIELDS) else tr("No")
        entered = getJustPassword(trf("'Bypass Component Press and Second Tightening' -> {value} for {model}.\n\nEntering the password confirms this "
                                      "change.\nEnter the bypass password:", value=newValue, model=model))
        if entered is None or entered == "":
            return False
        if entered != machineSettingsBypassPassword():
            showErrorMessage("Wrong bypass password: machine settings not changed")
            return False
    return True


# Camera reboot (CHANGES 177): the Reboot Camera button of Machine Settings (after its open password). Only between
# components (the frontend at READ_QR_CODE - a vision check while the camera restarts would be NOT OK); the machine
# settings password once more, worded as the final confirmation (no Yes / No); then PUT /ISAPI/System/reboot
# (utils/CameraReboot.py). The camera server reconnects to the stream by itself when the camera is back.

def cameraRebootBlockedReason(cycleIdle) -> str:
    """'' when the camera may be rebooted now, else the reason (shown to the user). cycleIdle: a callable telling
    whether no component is in the cycle; None (not given) = not known -> not allowed."""
    try:
        idle = bool(cycleIdle()) if cycleIdle is not None else False
    except Exception:
        idle = False
    return "" if idle else N_("A component is in the cycle: reboot the camera only between components (while the QR code is awaited)")


def confirmCameraReboot() -> bool:
    """The machine settings password, worded as the final confirmation to reboot the camera. False if cancelled or
    wrong (said so)."""
    ip = CosThetaConfigurator.getInstance().getCameraIP()
    entered = getJustPassword(trf("Reboot the camera ({ip}).\n\nThe camera restarts; its picture is back after about one to two "
                                  "minutes.\n\nEntering the password is the final confirmation to reboot the camera.\n"
                                  "Enter the machine settings password:", ip=ip))
    if entered is None or entered == "":
        return False
    if entered != machineSettingsPassword():
        showErrorMessage("Wrong password: the camera was not rebooted")
        return False
    return True


def rebootCameraFromMachineSettings(cycleIdle, currentUser: str = "") -> bool:
    """The Reboot Camera button: allowed now? -> final confirmation by password -> the ISAPI reboot call; the outcome
    shown and logged. True when the camera accepted the reboot."""
    reason = cameraRebootBlockedReason(cycleIdle)
    if reason:
        showErrorMessage(reason)
        return False
    if not confirmCameraReboot():
        return False
    reason = cameraRebootBlockedReason(cycleIdle)        # a component may have arrived while the password was typed
    if reason:
        showErrorMessage(reason)
        return False
    from utils.CameraReboot import rebootCamera
    ok, line = rebootCamera()
    try:
        from logutils.SlaveLoggers import logBoth
        from logutils.Logger import Logger
        logBoth('logTakeAction', "frontend.SimplePopups", f"Camera reboot asked by {currentUser or '-'} from Machine Settings: {line}",
                Logger.SUCCESS if ok else Logger.PROBLEM)
    except Exception:
        pass
    if ok:
        showMessage("The camera is rebooting. Its picture is back after about one to two minutes.", auto_close_duration=5)
    else:
        showErrorMessage(trf("The camera could not be rebooted: {reason}", reason=line))
    return ok


# Split pin and washer check ON / OFF (CHANGES 307): a checkbox of Machine Settings, applied at once for every model
# after the machine settings password is entered again (as Reboot Camera); not stored - at every start as
# frontend.splitpin.check.on.at.start (OFF since CHANGES 370). The frontend
# writes the Redis key the camera server reads at every split pin check (AshokLeylandFrontEnd.setSplitPinCheck).

def switchSplitPinCheckFromMachineSettings(on: bool, setter, currentUser: str = "") -> bool:
    """The checkbox changed: confirm by password, then setter(on). True when the switch was changed."""
    entered = getJustPassword(trf("Split pin and washer check -> {value}.\n\nEntering the password confirms this change.\n"
                                  "Enter the machine settings password:", value=tr("ON") if on else tr("OFF")))
    if entered is None or entered == "":
        return False
    if entered != machineSettingsPassword():
        showErrorMessage("Wrong password: the split pin and washer check not changed")
        return False
    if not setter(on):
        showErrorMessage("The split pin and washer check could not be changed (Redis)")
        return False
    try:
        from logutils.SlaveLoggers import logBoth
        from logutils.Logger import Logger
        logBoth('logTakeAction', "frontend.SimplePopups",
                f"Split pin and washer check switched {'ON' if on else 'OFF'} by {currentUser or '-'} in Machine Settings",
                Logger.GENERAL if on else Logger.RISK)
    except Exception:
        pass
    return True


def canChangeMachineSettings(role: str) -> bool:
    return (role or "").strip().lower() in MACHINE_SETTINGS_ROLES


def parseMachineSettingsInputs(values: dict):
    """Frontend entries (text, keyed by setting key) -> (settings as floats, list of error messages).
    RPM and the rotation counts must be whole numbers; torques at most 2 decimals. Range checks as in the database."""
    settings, errors = {}, []
    labels = {key: label for key, label, _ in MACHINE_SETTINGS_FIELDS}
    for key, label, kind in MACHINE_SETTINGS_FIELDS:
        text = str(values.get(key, "")).strip()
        name = fieldLabel(key, label).split(" (")[0].split(",")[0]       # shown in the frontend's language
        try:
            if kind in ("int", "count"):
                if not text.lstrip("+").isdigit():
                    raise ValueError
                settings[key] = float(int(text))
            else:
                if text.count(".") > 1 or not text.replace(".", "", 1).isdigit():
                    raise ValueError
                if "." in text and len(text.split(".")[1]) > 2:
                    errors.append(trf("{name}: at most 2 decimals", name=name))
                    continue
                settings[key] = round(float(text), 2)
        except ValueError:
            errors.append((trf("{name}: '{text}' is not a valid whole number", name=name, text=text) if kind != 'decimal' else trf("{name}: '{text}' is not a valid number", name=name, text=text)))
    for key, label in MACHINE_SETTINGS_CHOICE_FIELDS:
        labels[key] = label
        text = str(values.get(key, "")).strip().upper()
        if text in MACHINE_SETTINGS_CHOICES[key]:
            settings[key] = text
        else:
            errors.append(trf("{name}: '{text}' is not one of {allowed}", name=tr(label), text=text,
                              allowed=", ".join(MACHINE_SETTINGS_CHOICES[key])))
    for problem in validateMachineSettings(settings):
        key = problem.split(":")[0]
        if key in settings:                       # unparsable entries are already reported
            errors.append(machineSettingsProblemText(problem, fieldLabel(key, labels.get(key, key)).split(" (")[0].split(",")[0],
                                                     {k: fieldLabel(k, l).split(" (")[0].split(",")[0] for k, l in labels.items()}))
    return settings, errors


def machineSettingsProblemText(problem: str, name: str, names: dict = None) -> str:
    """One problem of persistence's validateMachineSettings ("<key>: ...", English - also used for the log) in the
    frontend's language, with the field's shown name (names: every setting key -> its shown name, for the rules between
    two settings, CHANGES 474); a problem of another form keeps its English text after the name."""
    import re
    detail = problem.split(":", 1)[1].strip() if ":" in problem else problem
    m = re.fullmatch(r"(\S+) must be below (\S+) \((\S+)\)", detail)
    if m:
        return trf("{name}: {value} must be below {other} ({limit})", name=name, value=m.group(1),
                   other=(names or {}).get(m.group(2), m.group(2)), limit=m.group(3))
    m = re.fullmatch(r"(\S+) outside (.+)", detail)
    if m:
        return trf("{name}: {value} is outside {range}", name=name, value=m.group(1), range=m.group(2))
    m = re.fullmatch(r"(\S+) has more than (\d+) decimal\(s\)", detail)
    if m:
        return trf("{name}: {value} has more than {decimals} decimals", name=name, value=m.group(1), decimals=m.group(2))
    m = re.fullmatch(r"'?(.*?)'? is not one of (.+)", detail)
    if m:
        return trf("{name}: '{text}' is not one of {allowed}", name=name, text=m.group(1), allowed=m.group(2))
    m = re.fullmatch(r"'?(.*?)'? is not a number", detail)
    if m:
        return trf("{name}: '{text}' is not a valid number", name=name, text=m.group(1))
    if detail == "missing":
        return trf("{name}: missing", name=name)
    return f"{name}: {detail}"


def updateMachineSettingsDialog(currentUser: str, currentRole: str, modal: bool = True, cycleIdle=None, splitPinCheck=None):
    """Machine Settings dialog (Administrator and Supervisor only). First line: the model (the models of
    qrcode.partmapping.N); the settings in force for that model are shown, and shown again when another model is
    chosen. Save stores a new row for the chosen model in machine_settings with updated_by = currentUser. Returns True
    if new settings were saved. Reboot Camera (CHANGES 177): see rebootCameraFromMachineSettings; cycleIdle = a
    callable, True when no component is in the cycle (None: the button is shown disabled). splitPinCheck (CHANGES 307) =
    (getter, setter) of the split pin and washer check switch (None: the checkbox is shown disabled)."""
    global aWindowIsInProgress
    if aWindowIsInProgress:
        return False
    if not canChangeMachineSettings(currentRole):
        showErrorMessage("Only an Administrator or a Supervisor can change the machine settings")
        return False
    aWindowIsInProgress = True
    saved = False
    try:
        if not askMachineSettingsOpenPassword():
            return False
        db_name = getDatabaseName()
        models = settingsModelNames()
        if not models:
            showErrorMessage("No models found in qrcode.partmapping.N of the properties file")
            return False
        model = models[0]
        current = getMachineSettings(db_name, model_name=model) or dict(DEFAULT_MACHINE_SETTINGS)
        # width of the label column in characters (50 until CHANGES 486): the longest label in this language, at least 50
        # - "Free Rotation Torque : No. of Rotations in 1st Round (1 - 4)" is 61 and a 50-character column cut it
        LABEL_CHARS = max([50, len(tr("Model"))] + [len(fieldLabel(k, lb)) for k, lb, _ in MACHINE_SETTINGS_FIELDS]
                          + [len(tr(lb)) for _, lb in MACHINE_SETTINGS_CHOICE_FIELDS])

        def shown(key, kind):
            v = float(current.get(key, DEFAULT_MACHINE_SETTINGS[key]))
            return f"{v:.2f}" if kind == "decimal" else str(int(round(v)))

        def shownChoice(key):
            return str(current.get(key) or DEFAULT_MACHINE_SETTINGS[key])

        def infoText():
            changed = current.get("updated_on_date")
            return (trf("In force for {model} since {since} (set by {user})", model=model, since=f"{changed:%d-%m-%Y %H:%M}",
                        user=current.get('updated_by', '-'))
                    if changed else trf("Default settings for {model}", model=model))

        sg.theme('DarkBlue15')
        rows = [[sg.Text(tr("Model"), size=(LABEL_CHARS, 1), font=16),
                 sg.Combo(models, default_value=model, readonly=True, size=(12, 1), font=16, enable_events=True,
                          k="model_name")]]
        for key, label, kind in MACHINE_SETTINGS_FIELDS:
            if kind == "int":                 # whole numbers within the setting's range (rotation RPM 20 - 40)
                lo, hi = (int(v) for v in MACHINE_SETTINGS_LIMITS[key][:2])
                field = sg.Spin([str(i) for i in range(lo, hi + 1)], initial_value=shown(key, kind), size=(8, 1),
                                font=16, k=key)
            elif kind == "count":
                field = sg.Combo([str(i) for i in range(1, 5)], default_value=shown(key, kind), readonly=True,
                                 size=(8, 1), font=16, k=key)
            else:
                field = sg.Input(shown(key, kind), size=(10, 1), font=16, k=key)
            rows.append([sg.Text(fieldLabel(key, label), size=(LABEL_CHARS, 1), font=16), field])
        for key, label in MACHINE_SETTINGS_CHOICE_FIELDS:
            rows.append([sg.Text(tr(label), size=(LABEL_CHARS, 1), font=16),
                         sg.Combo(list(MACHINE_SETTINGS_CHOICES[key]), default_value=shownChoice(key), readonly=True,
                                  size=(8, 1), font=16, k=key)])
        for key, label in MACHINE_SETTINGS_FLAG_FIELDS:
            rows.append([sg.Checkbox(tr(label), default=bool(current.get(key, DEFAULT_MACHINE_SETTINGS_FLAGS[key])),
                                     font=16, k=key)])
        layout = ([[sg.Text(tr("Machine Settings"), font=("Helvetica", 16, "bold"))],
                   [sg.Text(infoText(), font=12, size=(70, 1), k="info")],
                   [sg.HorizontalSeparator()]] + rows +
                  [[sg.Text(tr("New settings apply from the next component of the chosen model."), font=12)],
                   [sg.Button(tr("Save"), key="Save"), sg.Button(tr("Reset"), key="Reset"), sg.Button(tr("Cancel"), key="Cancel")],
                   [sg.HorizontalSeparator()],
                   [sg.Button(tr("Reboot Camera"), key="RebootCamera", disabled=cycleIdle is None),
                    sg.Text(tr("Only between components; the password is asked again as the final confirmation."), font=12)],
                   [sg.HorizontalSeparator()],
                   [sg.Checkbox(tr("Split Pin and Washer Check"), default=bool(splitPinCheck[0]()) if splitPinCheck else True,
                                font=16, k="SplitPinCheck", enable_events=True, disabled=splitPinCheck is None),
                    sg.Text(tr("Applies at once to every model; OFF again at every start. The password is asked again."),
                            font=12)]])
        window = sg.Window(tr("Machine Settings"), layout, modal=modal, keep_on_top=True, finalize=True,
                           disable_minimize=True, grab_anywhere=False)
        while True:
            event, values = window.read()
            if event in (sg.WIN_CLOSED, "Cancel"):
                break
            if event == "RebootCamera":
                rebootCameraFromMachineSettings(cycleIdle, currentUser)
                continue
            if event == "SplitPinCheck":
                wanted = bool(values.get("SplitPinCheck"))
                if splitPinCheck is not None and wanted != bool(splitPinCheck[0]()):
                    switchSplitPinCheckFromMachineSettings(wanted, splitPinCheck[1], currentUser)
                window["SplitPinCheck"].update(bool(splitPinCheck[0]()) if splitPinCheck else True)   # the switch as it is now
                continue
            if event in ("model_name", "Reset"):
                if event == "model_name":
                    model = values["model_name"]
                    current = getMachineSettings(db_name, model_name=model) or dict(DEFAULT_MACHINE_SETTINGS)
                    window["info"].update(infoText())
                for key, _, kind in MACHINE_SETTINGS_FIELDS:
                    window[key].update(shown(key, kind))
                for key, _ in MACHINE_SETTINGS_CHOICE_FIELDS:
                    window[key].update(shownChoice(key))
                for key, _ in MACHINE_SETTINGS_FLAG_FIELDS:
                    window[key].update(bool(current.get(key, DEFAULT_MACHINE_SETTINGS_FLAGS[key])))
                continue
            if event == "Save":
                settings, errors = parseMachineSettingsInputs(values)
                if errors:
                    showErrorMessage("\n".join(errors), auto_close_duration=5)
                    continue
                for key, _ in MACHINE_SETTINGS_FLAG_FIELDS:
                    settings[key] = bool(values.get(key, False))
                if not confirmMachineSettingsChange(model, settings, current):
                    continue                      # cancelled / wrong password: the dialog stays open, nothing saved
                if insertNewMachineSettings(db_name, updated_by=currentUser, model_name=model, **settings):
                    saved = True
                    showMessage(trf("Machine settings for {model} saved.\nThey apply from the next {model} component.", model=model))
                    break
                showErrorMessage("Could not save the machine settings")
        window.close()
    except Exception as e:
        showErrorMessage(trf("Machine settings: {error}", error=e))
    finally:
        aWindowIsInProgress = False
    return saved

# ****************************************** End - Machine Settings *************************************




# submitted, successfullyInserted, nExistingRecordsWithSameUsername, username, firstname, middlename, lastname, password, email, mobile, role = createAccount()
# print(submitted, successfullyInserted, nExistingRecordsWithSameUsername, username, firstname, middlename, lastname, password, email, mobile, role)
# submitted, username, password = login()
# print(submitted, username, password)
# print(getJustPassword("Enter Password 1 "))
# print(getSimpleInput("Enter Batch No : "))
# ch = sg.popup_ok_cancel("Press Ok to proceed", "Press cancel to stop",  title="OkCancel")
# if ch=="OK":
#    print ("You pressed OK")
# if ch=="Cancel":
#    print ("You pressed Cancel")
# showErrorMessage("User already exists")
# print(getConfirmation("User : abcd\nEmail : sdf!ghj.com\nPassword : ghtrew \nRole : Administrator "))
# submitted, username, newpassword = changePassword("UB")
# print(login())
# print(createAccount())
# print(getIdAndUsernamesAndPasswordsAndRolesForActiveUsers())
# print(changePassword('UB'))
# print(getIdAndUsernamesAndPasswordsAndRolesForActiveUsers())
# print(changePassword('superuser', "Administrator"))
# print(getIdAndUsernamesAndPasswordsAndRolesForActiveUsers())
# print(changeRole())
# print(getIdAndUsernamesAndPasswordsAndRolesForActiveUsers())
# print(addBatchNumber())
# print(chooseBatchNumber())
# print(login())
# flashSimpleMessage(f"Sending the following report :\n\nBatch Number : 4365467567576\nStarting Date : 23 April, 2024 17:03:28\nEnding Date : 30 April, 2024 12:04:16\nOK : 2400 bottles\nNotOK : 360 bottles\n\n", auto_close_duration=10)
# print(sendBatchReport('1'))
# sendBatchReportFromDateToDate()
# displayScrollableColumnWithHeader("This is the \n3 line header\n=================",contentToBeDisplayed="ghgg lkjlk jl\ngkjkhlhlkhlkj;lj\ngkkjlikk;m,kk\nbvkgkjhjkh\n", size = (520, 540))
# reassignFoldersAndDatabaseForPersistence(mode="Test")
# sendAuditReportFromDateToDate("superuser", "Administrator", "date")
# sendDetailedReportByBatch("superuser", "Administrator", "239876543")
# showApplicationStartingScreen()
# showMessage(textToShow = "Type Input", auto_close_duration=6)
# flashSimpleMessage("A longish message that needs to wrap around and be seen by the people who are callling this", auto_close_duration=10)
# getJustPassword()