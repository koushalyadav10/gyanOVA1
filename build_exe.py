"""
PyInstaller Build Script to create a single standalone Windows .EXE application.
Run:
    python build_exe.py
"""

import sys
import subprocess
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

cmd = [
    sys.executable,
    "-m",
    "PyInstaller",
    "--noconfirm",
    "--onedir",
    "--windowed",
    "--name", "CourseStream_LMS",
    "--add-data", f"{BASE_DIR / 'web'};web",
    "--add-data", f"{BASE_DIR / 'data'};data",
    "--hidden-import", "telethon",
    "--hidden-import", "fastapi",
    "--hidden-import", "uvicorn",
    "--hidden-import", "pycloudflared",
    "--hidden-import", "pydantic",
    str(BASE_DIR / "app.py"),
]

print("=" * 60)
print("Building CourseStream_LMS.exe via PyInstaller...")
print("=" * 60)
subprocess.run(cmd, check=True)
print("\n" + "=" * 60)
print("Build Complete! Standalone executable is in: dist/CourseStream_LMS/")
print("=" * 60)
