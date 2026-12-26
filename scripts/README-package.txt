LeetPDF {version} for Windows
=============================

A free PDF viewer, editor and toolbox. It works entirely on your computer:
no account, no cloud, no telemetry, no ads.

HOW TO START
Double-click LeetPDF.exe. The first time it needs a few seconds to get ready and puts a shortcut
on the desktop and in the Start menu. No administrator rights are needed.

If Windows shows "Windows protected your PC", it is because the program is new and
not digitally signed. If you downloaded it from a source you trust, choose
"More info", then "Run anyway".

OPEN PDF FILES WITH LEETPDF
Right-click a PDF, choose "Open with" and pick LeetPDF. To make it the default app,
use the "Set as Default" button on the home screen and confirm in Windows.

REQUIREMENTS
64-bit Windows 10 or 11. Converting Word, Excel and PowerPoint files to PDF also needs
Microsoft Office or LibreOffice on the same computer.

COMMAND LINE
leetpdf-cli.exe --help

REMOVE
On the home screen choose "About", then "Uninstall...". LeetPDF closes, removes its shortcuts, leaves the "Open with"
list and deletes its settings, stamps and history from %LOCALAPPDATA%\LeetPDF. Then its folder
opens, so you can delete it. Your PDF files are not touched.
The same from the command line: leetpdf-cli.exe unregister --delete-data

PRIVACY
Nothing is sent anywhere. "Clear history" on the home screen clears the recent list and
deletes the saved page images. Your PDF files, stamps and settings are kept.

LICENSE
{copyright}
{homepage}LeetPDF is free software under the GNU Affero General Public License v3 or later
(see LICENSE.txt) and comes with no warranty. You may use, copy and share it.
The complete source code is in {source}, in this folder.
The "licenses" folder has the full license text of every component, including the Tesseract
language data (Apache 2.0) and Real-ESRGAN (BSD 3-Clause). licenses\SOURCES.txt lists the exact
versions and where their source code is.
