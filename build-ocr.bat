@echo off
cd /d "%~dp0"
setlocal
set "meta=%SystemRoot%\System32\WinMetadata"
"%SystemRoot%\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /r:System.Runtime.dll /r:System.Runtime.WindowsRuntime.dll /target:exe /out:timeline_ocr.exe /r:"%meta%\Windows.Foundation.winmd" /r:"%meta%\Windows.Graphics.winmd" /r:"%meta%\Windows.Globalization.winmd" /r:"%meta%\Windows.Media.winmd" /r:"%meta%\Windows.Storage.winmd" timeline_ocr.cs
exit /b %errorlevel%
