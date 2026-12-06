' Start-OtherServices.vbs (CHANGES 402) - starts OtherServices.exe (web service :8000, MI dashboard :8050,
' show screen :8100 / :8099) in the background, with no window, and checks that its ports answer.
'
' 1. Does nothing if OtherServices.exe is already running (e.g. started by the logon launcher).
' 2. Waits up to WAIT_SECONDS for PostgreSQL (port 5432): the web service and the MI dashboard read the database.
' 3. Starts OtherServices.exe hidden, its output (print lines, errors) into OtherServices.log in its folder.
' 4. Waits up to CHECK_SECONDS for the three HTTP ports and writes the result to OtherServicesLauncher.log.
'    A port in use makes that service take another port (printed in OtherServices.log), so a port not
'    answering here can also mean that.
' Double-click it, or put a shortcut to it in shell:startup. Stop the services: taskkill /F /IM OtherServices.exe
Option Explicit

Const APP_DIR       = "D:\AshokLeyland"
Const OTHER_DIR     = "OtherServices.dist"
Const OTHER_EXE     = "OtherServices.exe"
Const POSTGRES_PORT = 5432
Const WAIT_SECONDS  = 240
Const CHECK_SECONDS = 60
Const POLL_MS       = 2000
Const TITLE         = "Hub and Disc services"

Dim shell, fso, wmi, logPath, otherDir, otherPath, outPath, ports, names, i, allUp
Set shell = CreateObject("WScript.Shell")
Set fso   = CreateObject("Scripting.FileSystemObject")
Set wmi   = GetObject("winmgmts:{impersonationLevel=impersonate}!\\.\root\cimv2")
logPath   = fso.BuildPath(APP_DIR, "OtherServicesLauncher.log")
otherDir  = fso.BuildPath(APP_DIR, OTHER_DIR)
otherPath = fso.BuildPath(otherDir, OTHER_EXE)
outPath   = fso.BuildPath(otherDir, "OtherServices.log")
ports     = Array(8000, 8050, 8100)
names     = Array("Web service", "MI dashboard", "Show screen")

Function Two(n)
    Two = Right("0" & n, 2)
End Function

Sub WriteLog(msg)
    On Error Resume Next
    Dim f, t
    t = Now
    Set f = fso.OpenTextFile(logPath, 8, True)
    f.WriteLine Year(t) & "-" & Two(Month(t)) & "-" & Two(Day(t)) & " " & _
                Two(Hour(t)) & ":" & Two(Minute(t)) & ":" & Two(Second(t)) & "  " & msg
    f.Close
End Sub

Function ProcessCount(imageName)
    ProcessCount = wmi.ExecQuery("SELECT ProcessId FROM Win32_Process WHERE Name = '" & imageName & "'").Count
End Function

' True if something accepts TCP connections on 127.0.0.1:port (hidden PowerShell, exit code 0/1)
Function PortOpen(port)
    Dim cmd
    cmd = "powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -Command " & _
          """$c = New-Object Net.Sockets.TcpClient; try { $c.Connect('127.0.0.1', " & port & "); exit 0 } " & _
          "catch { exit 1 } finally { $c.Close() }"""
    PortOpen = (shell.Run(cmd, 0, True) = 0)
End Function

Function WaitForPort(name, port, seconds)
    Dim start
    start = Now
    Do
        If PortOpen(port) Then
            WriteLog name & " answers on port " & port & " (after " & DateDiff("s", start, Now) & " s)."
            WaitForPort = True
            Exit Function
        End If
        If DateDiff("s", start, Now) >= seconds Then Exit Do
        WScript.Sleep POLL_MS
    Loop
    WriteLog "ERROR: " & name & " does not answer on port " & port & " after " & seconds & " s."
    WaitForPort = False
End Function

WriteLog "Launcher started."

If ProcessCount(OTHER_EXE) > 0 Then
    WriteLog OTHER_EXE & " is already running (" & ProcessCount(OTHER_EXE) & " processes); not started again."
    WScript.Quit 0
End If
If Not fso.FileExists(otherPath) Then
    WriteLog "ERROR: not found: " & otherPath
    shell.Popup OTHER_EXE & " was not found:" & vbCrLf & otherPath, 0, TITLE, 16
    WScript.Quit 1
End If
If Not WaitForPort("PostgreSQL", POSTGRES_PORT, WAIT_SECONDS) Then
    shell.Popup OTHER_EXE & " was NOT started: PostgreSQL is not running (port " & POSTGRES_PORT & ")." & _
                vbCrLf & "See " & logPath, 0, TITLE, 16
    WScript.Quit 1
End If

' Hidden (window style 0), not waited for; output appended to OtherServices.log
shell.CurrentDirectory = otherDir
shell.Run "cmd.exe /c """"" & otherPath & """ >> """ & outPath & """ 2>&1""", 0, False
WriteLog OTHER_EXE & " started: " & otherPath & " (output: " & outPath & ")"

allUp = True
For i = 0 To UBound(ports)
    If Not WaitForPort(names(i), ports(i), CHECK_SECONDS) Then allUp = False
Next
WriteLog OTHER_EXE & " processes running: " & ProcessCount(OTHER_EXE) & " (expected 4: the main one + 3 services)."
If allUp Then
    WriteLog "All services up."
Else
    WriteLog "NOT all services up - see " & outPath
End If
