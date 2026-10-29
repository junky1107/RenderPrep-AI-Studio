' Khởi chạy AI 4K Studio hoàn toàn ẩn (Không hiện bất kỳ cửa sổ đen nào)
Set WshShell = CreateObject("WScript.Shell")
scriptDir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
WshShell.CurrentDirectory = scriptDir & "\Upgrade4K_Portable"
WshShell.Run "cmd /c Chay_AI_4K_Studio.bat", 0, False
