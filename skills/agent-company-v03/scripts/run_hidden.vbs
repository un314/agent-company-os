Set args = WScript.Arguments
If args.Count = 0 Then WScript.Quit 1
psScript = args(0)
cmd = "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File """ & psScript & """"
CreateObject("WScript.Shell").Run cmd, 0, False