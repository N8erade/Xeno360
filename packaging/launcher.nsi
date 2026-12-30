; One portable file that holds the launcher, its own Python, the SDK, Clang, CMake and Ninja.
; The first start unpacks them into "Xeno360 Data" beside this file. Later starts open the launcher at once.
; It writes nothing anywhere else: no registry, no shortcuts, no uninstaller.
Unicode true
ManifestDPIAware true
RequestExecutionLevel user
SetCompressor /SOLID lzma
SetCompressorDictSize 64
!include LogicLib.nsh
!include FileFunc.nsh
!include WinMessages.nsh

!define NAME "Xeno360"
Name "${NAME}"
Caption "${NAME}"
BrandingText " "
OutFile "${OUT}"
Icon "xeno360.ico"
AutoCloseWindow true
ShowInstDetails nevershow
SubCaption 3 " "
MiscButtonText " " " " "Cancel" "Close"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${NAME}"
VIAddVersionKey "FileDescription" "${NAME}"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "See the licenses folder"

Page instfiles "" CompactWindow

Var Home
Var App

; Only the text and the bar. An empty details box and dead buttons would make it look stuck.
Function CompactWindow
  FindWindow $0 "#32770" "" $HWNDPARENT
  GetDlgItem $1 $0 1016
  ShowWindow $1 ${SW_HIDE}
  GetDlgItem $1 $0 1027
  ShowWindow $1 ${SW_HIDE}
  ${ForEach} $2 1 3 + 1
    GetDlgItem $1 $HWNDPARENT $2
    ShowWindow $1 ${SW_HIDE}
  ${Next}
  ${ForEach} $2 1035 1036 + 1                    ; the line above the buttons
    GetDlgItem $1 $HWNDPARENT $2
    ShowWindow $1 ${SW_HIDE}
  ${Next}
  GetDlgItem $1 $HWNDPARENT 1028
  ShowWindow $1 ${SW_HIDE}
  GetDlgItem $1 $HWNDPARENT 1256
  ShowWindow $1 ${SW_HIDE}
  ; NSIS writes the name of each file into its own text line, so a second line replaces that one.
  GetDlgItem $1 $0 1006
  ShowWindow $1 ${SW_HIDE}
  SendMessage $1 ${WM_GETFONT} 0 0 $2
  System::Call "*(i, i, i, i) p .r3"
  System::Call "user32::GetWindowRect(p r1, p r3)"
  System::Call "user32::MapWindowPoints(p 0, p r0, p r3, i 2)"
  System::Call "*$3(i .r4, i .r5, i .r6, i .r7)"
  IntOp $6 $6 - $4
  IntOp $7 $7 - $5
  System::Call "user32::CreateWindowEx(i 0, t 'STATIC', t 'Getting Xeno360 ready. This happens only once.', i 0x50000000, i r4, i r5, i r6, i r7, p r0, p 0, p 0, p 0) p .r1"
  SendMessage $1 ${WM_SETFONT} $2 1
  System::Free $3
  System::Call "*(i, i, i, i) p .r3"
  System::Call "user32::GetWindowRect(p $HWNDPARENT, p r3)"
  System::Call "*$3(i .r4, i .r5, i .r6, i .r7)"
  System::Free $3
  IntOp $6 $6 - $4
  IntOp $7 $7 - $5
  IntOp $8 $7 * 40
  IntOp $8 $8 / 100
  IntOp $9 $7 - $8
  IntOp $9 $9 / 2
  IntOp $5 $5 + $9
  System::Call "user32::SetWindowPos(p $HWNDPARENT, p 0, i r4, i r5, i r6, i r8, i 0x14)"
FunctionEnd

Function Open
  SetOutPath "$App"
  System::Call 'kernel32::SetEnvironmentVariable(t "XENO360_EXE", t "$EXEPATH")'       ; where an update goes
  Exec '"$App\python\pythonw.exe" -E -s "$App\run.py"'
FunctionEnd

Function .onInit
  StrCpy $Home "$EXEDIR\Xeno360 Data"
  StrCpy $App "$Home\app\${BUILD}"
  ; The marker is written last, so an unpacking that was cut off starts over.
  ${If} ${FileExists} "$App\ready"
  ${AndIf} ${FileExists} "$App\python\pythonw.exe"
    Call Open
    Quit
  ${EndIf}
  ${If} ${FileExists} "$Home\app\*.*"
    ; A newer version in a place that was chosen before. The old one must be closed before its files go.
    again:
    ${ForEach} $2 1 60 + 1
      System::Call 'kernel32::OpenMutex(i 0x100000, i 0, t "Local\Xeno360") p .r0'
      ${If} $0 = 0
        Return
      ${EndIf}
      System::Call 'kernel32::CloseHandle(p r0)'
      Sleep 250
    ${Next}
    MessageBox MB_RETRYCANCEL|MB_ICONINFORMATION "${NAME} is still open. Close it, then choose Retry to finish the update." IDRETRY again
    Quit
  ${EndIf}

  ; Building a game makes long file names, and Windows tools stop at 260 characters.
  StrLen $0 "$Home"
  ${If} $0 > 90
    MessageBox MB_OK|MB_ICONEXCLAMATION "The path of this folder is too long:$\r$\n$EXEDIR$\r$\n$\r$\nMove this file to a shorter one, such as C:\Xeno360, and open it again."
    SetErrorLevel 2
    Quit
  ${EndIf}
  ReadEnvStr $1 "OneDrive"
  ${If} $1 != ""
    StrLen $2 "$1\"
    StrCpy $3 "$EXEDIR\" $2
    ${If} $3 == "$1\"
      MessageBox MB_YESNO|MB_ICONEXCLAMATION|MB_DEFBUTTON2 "This file is in a OneDrive folder:$\r$\n$EXEDIR$\r$\n$\r$\nOneDrive would upload many gigabytes and slow your games down. It is better to choose No, move this file to a folder such as C:\Xeno360, and open it there.$\r$\n$\r$\nUse this folder anyway?" IDYES accepted
      Quit
    ${EndIf}
  ${EndIf}
  MessageBox MB_YESNO|MB_ICONQUESTION "${NAME} keeps everything in one folder beside this file:$\r$\n$\r$\n$Home$\r$\n$\r$\nUse this place? If you choose No, move this file to where you want it and open it again." IDYES accepted
  Quit
  accepted:
FunctionEnd

Section
  SetDetailsPrint listonly
  ClearErrors
  CreateDirectory "$App"
  FileOpen $4 "$App\test" w
  FileWrite $4 "x"
  FileClose $4
  ${If} ${Errors}
    MessageBox MB_OK|MB_ICONSTOP "Nothing can be written to this folder:$\r$\n$EXEDIR$\r$\n$\r$\nMove this file to a folder of your own, such as C:\Xeno360, and open it again."
    SetErrorLevel 2
    Quit
  ${EndIf}
  Delete "$App\test"
  ${GetRoot} "$Home" $0
  ${DriveSpace} "$0\" "/D=F /S=M" $1
  ${If} $1 != ""
  ${AndIf} $1 < 2000
    MessageBox MB_OK|MB_ICONSTOP "Drive $0 is almost full. ${NAME} needs about 2 GB to start, and more for each game."
    RMDir /r "$App"
    RMDir "$Home\app"
    RMDir "$Home"
    SetErrorLevel 2
    Quit
  ${EndIf}

  ClearErrors
  SetOverwrite on
  SetOutPath "$App"
  File /r "${STAGE}\app\*.*"
  ${IfNot} ${FileExists} "$Home\sdk\${SDK}\win-amd64\bin\rexglue.exe"
    RMDir /r "$Home\sdk\${SDK}.tmp"
    SetOutPath "$Home\sdk\${SDK}.tmp"
    File /r "${STAGE}\sdk\*.*"
    SetOutPath "$App"
    RMDir "$Home\sdk\${SDK}"
    Rename "$Home\sdk\${SDK}.tmp" "$Home\sdk\${SDK}"
  ${EndIf}
  ${IfNot} ${FileExists} "$Home\tools\cmake\bin\cmake.exe"
    SetOutPath "$Home\tools\cmake"
    File /r "${STAGE}\cmake\*.*"
  ${EndIf}
  ${IfNot} ${FileExists} "$Home\tools\ninja\ninja.exe"
    SetOutPath "$Home\tools\ninja"
    File /r "${STAGE}\ninja\*.*"
  ${EndIf}
  ; The compiler is one program with several names. The last copy marks it as complete.
  ${IfNot} ${FileExists} "$Home\tools\llvm\bin\clang++.exe"
    SetOutPath "$Home\tools\llvm"
    File /r "${STAGE}\llvm\*.*"
    CopyFiles /SILENT "$Home\tools\llvm\bin\llvm-ar.exe" "$Home\tools\llvm\bin\llvm-ranlib.exe"
    CopyFiles /SILENT "$Home\tools\llvm\bin\llvm-ar.exe" "$Home\tools\llvm\bin\llvm-dlltool.exe"
    CopyFiles /SILENT "$Home\tools\llvm\bin\llvm-ar.exe" "$Home\tools\llvm\bin\llvm-lib.exe"
    CopyFiles /SILENT "$Home\tools\llvm\bin\llvm-objcopy.exe" "$Home\tools\llvm\bin\llvm-strip.exe"
    CopyFiles /SILENT "$Home\tools\llvm\bin\clang.exe" "$Home\tools\llvm\bin\clang++.exe"
  ${EndIf}
  SetOutPath "$App"
  ${If} ${Errors}
    MessageBox MB_OK|MB_ICONSTOP "Some files could not be written to $Home. Check the free space and your antivirus program, then open this file again."
    SetErrorLevel 2
    Quit
  ${EndIf}

  ; Older versions of the launcher itself. Games, saves and shaders are elsewhere. One that is still open stays.
  FindFirst $2 $3 "$Home\app\*"
  ${DoWhile} $3 != ""
    ${If} $3 != "."
    ${AndIf} $3 != ".."
    ${AndIf} $3 != "${BUILD}"
    ${AndIf} ${FileExists} "$Home\app\$3\run.py"
      RMDir /r "$Home\app\$3"
    ${EndIf}
    FindNext $2 $3
  ${Loop}
  FindClose $2

  FileOpen $4 "$App\ready" w
  FileWrite $4 "${VERSION}"
  FileClose $4
  Call Open
SectionEnd
