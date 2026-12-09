Set args = WScript.Arguments
If args.Count = 0 Then WScript.Quit 1

Function QuoteArg(val)
    QuoteArg = """" & Replace(val, """", """""") & """"
End Function

target = args(0)
ext4 = ""
If Len(target) >= 4 Then ext4 = LCase(Right(target, 4))
ext3 = ""
If Len(target) >= 3 Then ext3 = LCase(Right(target, 3))

extra = ""
For i = 1 To args.Count - 1
    extra = extra & " " & QuoteArg(args(i))
Next

If ext4 = ".ps1" Then
    cmd = "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File " & QuoteArg(target) & extra
ElseIf ext3 = ".py" Then
    cmd = "py " & QuoteArg(target) & extra
Else
    cmd = QuoteArg(target) & extra
End If

CreateObject("WScript.Shell").Run cmd, 0, False
