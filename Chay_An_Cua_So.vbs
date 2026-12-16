' Khởi chạy ULTRA4K PRO Studio (Portable) dưới dạng cửa sổ ứng dụng độc lập
Set WshShell = CreateObject("WScript.Shell")
scriptDir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
portableDir = scriptDir & "\Upgrade4K_Portable"
WshShell.CurrentDirectory = portableDir
WshShell.Run """" & portableDir & "\python_embeded\pythonw.exe"" -m app.desktop_launcher", 0, False
