; Kay's MusicTool – Installationsprogramm (wird mit makensis gebaut, siehe build_installer.sh)
Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"

!ifndef VERSION
  !define VERSION "0.0.0"
!endif
!define APPNAME "Kay's MusicTool"
!define DIRNAME "KaysMusicTool"
!define OLDNAME "iPhone Music Tool"
!define OLDUNINST "Software\Microsoft\Windows\CurrentVersion\Uninstall\iPhoneMusicTool"
!define PUBLISHER "Kay Krause"
!define UNINST "Software\Microsoft\Windows\CurrentVersion\Uninstall\KaysMusicTool"
!define SRC ".."

Name "${APPNAME} ${VERSION}"
Caption "${APPNAME} ${VERSION} – für iPhone"
OutFile "..\dist\KaysMusicTool_Setup_${VERSION}.exe"
InstallDir "$PROGRAMFILES64\${DIRNAME}"
InstallDirRegKey HKLM "${UNINST}" "InstallLocation"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
BrandingText "© Kay Krause"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${APPNAME}"
VIAddVersionKey "CompanyName" "${PUBLISHER}"
VIAddVersionKey "LegalCopyright" "© 2026 Kay Krause – GPL-3.0-or-later"
VIAddVersionKey "FileDescription" "${APPNAME} Installation"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"

!define MUI_ICON "${SRC}\assets\icon.ico"
!define MUI_UNICON "${SRC}\assets\icon.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "${APPNAME} ${VERSION} – für iPhone"
!define MUI_WELCOMEPAGE_TEXT "Deine Musik auf PC und iPhone – sicher, sauber, mit wenigen Klicks.$\r$\n$\r$\nBei der ersten Installation werden bei Bedarf Python 3.12 und ffmpeg aus dem Internet geholt. Das dauert ein paar Minuten.$\r$\n$\r$\nBei einem Update bleiben deine Einstellungen erhalten. Deine Musik wird nicht verändert.$\r$\n$\r$\nBitte das Programm vorher schließen."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "${APPNAME} jetzt starten"
!define MUI_FINISHPAGE_RUN_FUNCTION StartApp
!define MUI_INSTFILESPAGE_FINISHHEADER_TEXT "Installation abgeschlossen"

!insertmacro MUI_PAGE_WELCOME
!define MUI_LICENSEPAGE_TEXT_TOP "Bitte lies die Lizenz und die Hinweise zur Nutzung."
!insertmacro MUI_PAGE_LICENSE "..\build\lizenzen\Lizenz_und_Hinweise.txt"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "German"

ShowInstDetails show
ShowUninstDetails show

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "Das Programm braucht ein 64-Bit-Windows."
    Abort
  ${EndIf}
  SetRegView 64
FunctionEnd

Function StartApp
  ; über den Explorer starten, damit das Programm NICHT mit Administratorrechten läuft (wichtig für iTunes)
  SetShellVarContext all
  Exec `"$WINDIR\explorer.exe" "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk"`
FunctionEnd

Var OLDDIR

Section "Programm" SecMain
  SetShellVarContext all
  ReadRegStr $OLDDIR HKLM "${OLDUNINST}" "InstallLocation"
  ; alte Programmdateien entfernen, Arbeitsumgebung (runtime) behalten
  RMDir /r "$INSTDIR\mp3tool"
  RMDir /r "$INSTDIR\assets"
  RMDir /r "$INSTDIR\install"
  SetOutPath "$INSTDIR"
  File /r /x "__pycache__" /x "*.pyc" "${SRC}\mp3tool"
  File /r "${SRC}\assets"
  File /r "${SRC}\tools"
  File "${SRC}\installer\Handbuch.pdf"
  RMDir /r "$INSTDIR\lizenzen"
  File /r "${SRC}\build\lizenzen"
  SetOutPath "$INSTDIR\install"
  File "${SRC}\installer\setup.ps1"
  File "/oname=requirements.txt" "${SRC}\build\req_win.txt"
  File /r "${SRC}\build\wheels"

  DetailPrint "Einrichtung läuft – bitte warten, das kann einige Minuten dauern ..."
  retry:
  nsExec::ExecToLog 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\install\setup.ps1" -InstDir "$INSTDIR" -OldDir "$OLDDIR"'
  Pop $0
  ${If} $0 == "3"
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Das Programm läuft noch. Bitte schließen und dann „Wiederholen“ klicken." IDRETRY retry
    Abort "Abgebrochen – das Programm lief noch."
  ${ElseIf} $0 == "2"
    MessageBox MB_ICONSTOP "Python 3.12 konnte nicht installiert werden. Bitte Internetverbindung prüfen und die Installation erneut starten.$\r$\n$\r$\nAlternativ Python 3.12 von python.org installieren und danach dieses Setup erneut starten."
    Abort "Abgebrochen – Python fehlt."
  ${ElseIf} $0 != "0"
    MessageBox MB_ICONSTOP "Die Einrichtung ist fehlgeschlagen (Code $0). Bitte ein Foto dieses Fensters mit „Details“ schicken."
    Abort "Abgebrochen."
  ${EndIf}
  RMDir /r "$INSTDIR\install\wheels"

  ; Vorgängerversion „iPhone Music Tool“ (1.13) ablösen – Einstellungen übernimmt das Programm selbst
  ${If} $OLDDIR != ""
    DetailPrint "Vorgängerversion wird entfernt: $OLDDIR"
    Delete "$DESKTOP\${OLDNAME}.lnk"
    RMDir /r "$SMPROGRAMS\${OLDNAME}"
    RMDir /r "$OLDDIR\mp3tool"
    RMDir /r "$OLDDIR\assets"
    RMDir /r "$OLDDIR\tools"
    RMDir /r "$OLDDIR\install"
    RMDir /r "$OLDDIR\runtime"
    Delete "$OLDDIR\uninstall.exe"
    RMDir "$OLDDIR"
    DeleteRegKey HKLM "${OLDUNINST}"
  ${EndIf}

  ; Verknüpfungen
  SetOutPath "$INSTDIR"
  CreateShortcut "$DESKTOP\${APPNAME}.lnk" "$INSTDIR\runtime\Scripts\pythonw.exe" "-m mp3tool" "$INSTDIR\assets\icon.ico" 0
  CreateDirectory "$SMPROGRAMS\${APPNAME}"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk" "$INSTDIR\runtime\Scripts\pythonw.exe" "-m mp3tool" "$INSTDIR\assets\icon.ico" 0
  CreateShortcut "$SMPROGRAMS\${APPNAME}\${APPNAME} deinstallieren.lnk" "$INSTDIR\uninstall.exe"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\Handbuch.lnk" "$INSTDIR\Handbuch.pdf"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\Lizenz und Hinweise.lnk" "$INSTDIR\lizenzen\Lizenz_und_Hinweise.txt"

  ; Programme und Features
  WriteUninstaller "$INSTDIR\uninstall.exe"
  WriteRegStr HKLM "${UNINST}" "DisplayName" "${APPNAME}"
  WriteRegStr HKLM "${UNINST}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKLM "${UNINST}" "Publisher" "${PUBLISHER}"
  WriteRegStr HKLM "${UNINST}" "DisplayIcon" "$INSTDIR\assets\icon.ico"
  WriteRegStr HKLM "${UNINST}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${UNINST}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegDWORD HKLM "${UNINST}" "NoModify" 1
  WriteRegDWORD HKLM "${UNINST}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  SetShellVarContext all
  SetRegView 64
  Delete "$DESKTOP\${APPNAME}.lnk"
  RMDir /r "$SMPROGRAMS\${APPNAME}"
  RMDir /r "$INSTDIR\mp3tool"
  RMDir /r "$INSTDIR\assets"
  RMDir /r "$INSTDIR\tools"
  RMDir /r "$INSTDIR\lizenzen"
  RMDir /r "$INSTDIR\install"
  RMDir /r "$INSTDIR\runtime"
  Delete "$INSTDIR\Handbuch.pdf"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKLM "${UNINST}"
  DetailPrint "Deine Musik, Sicherungen und Einstellungen wurden nicht gelöscht."
SectionEnd
