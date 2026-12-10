Set WshShell = CreateObject("WScript.Shell")
WshShell.CurrentDirectory = "C:\Users\hp\.gemini\antigravity\scratch\telegram_course_downloader"
WshShell.Run """C:\Users\hp\AppData\Local\Programs\Python\Python312\pythonw.exe"" run_web.py", 0, False
WScript.Sleep 3500
WshShell.Run "http://localhost:8080"
