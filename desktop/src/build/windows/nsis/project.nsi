Unicode true

# Octop desktop NSIS installer.
# Built by `wails3 task package` on a Windows runner:
#   makensis -DARG_WAILS_AMD64_BINARY=..\..\..\bin\KXCZ.exe project.nsi
#   makensis -DARG_WAILS_ARM64_BINARY=..\..\..\bin\KXCZ.exe project.nsi

# Written by stamp_version.py nsis-defines (pep440 display + X.X.X.X file version).
!include /nonfatal "version_defines.nsh"
!include "wails_tools.nsh"

SetCompressor /SOLID lzma

# VI*Version must be numeric X.X.X.X. Display strings may be pep440 (e.g. 1.0.2b1).
!ifndef INFO_FILEVERSION
    !define INFO_FILEVERSION "${INFO_PRODUCTVERSION}.0"
!endif
VIProductVersion "${INFO_FILEVERSION}"
VIFileVersion    "${INFO_FILEVERSION}"

VIAddVersionKey "CompanyName"     "${INFO_COMPANYNAME}"
VIAddVersionKey "FileDescription" "${INFO_PRODUCTNAME} Installer"
VIAddVersionKey "ProductVersion"  "${INFO_PRODUCTVERSION}"
VIAddVersionKey "FileVersion"     "${INFO_PRODUCTVERSION}"
VIAddVersionKey "LegalCopyright"  "${INFO_COPYRIGHT}"
VIAddVersionKey "ProductName"     "${INFO_PRODUCTNAME}"

ManifestDPIAware true

!include "MUI.nsh"

!define MUI_ICON "..\icon.ico"
!define MUI_UNICON "..\icon.ico"
!define MUI_FINISHPAGE_NOAUTOCLOSE
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\${PRODUCT_EXECUTABLE}"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "SimpChinese"
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_RESERVEFILE_LANGDLL

Name "${INFO_PRODUCTNAME}"
!ifndef INSTALLER_OUTFILE
    !define INSTALLER_OUTFILE "..\..\..\bin\${INFO_PROJECTNAME}-desktop-windows-${ARCH}-${INFO_PRODUCTVERSION}.exe"
!endif
OutFile "${INSTALLER_OUTFILE}"
!if "${WAILS_INSTALL_SCOPE}" == "user"
    InstallDir "$LOCALAPPDATA\Programs\${INFO_PRODUCTNAME}"
!else
    InstallDir "$PROGRAMFILES64\${INFO_PRODUCTNAME}"
!endif
ShowInstDetails show
Var UpdateBackup

Function RestoreProgram
    IfFileExists "$INSTDIR\.kxcz-rollback" 0 restore_done
    FileOpen $0 "$INSTDIR\.kxcz-rollback" r
    FileRead $0 $UpdateBackup
    FileClose $0
    ${GetFileName} $UpdateBackup $1
    StrCmp $UpdateBackup $1 0 restore_invalid
    StrCpy $2 $UpdateBackup 15
    StrCmp $2 ".kxcz-previous-" 0 restore_invalid
    IfFileExists "$INSTDIR\$UpdateBackup\${PRODUCT_EXECUTABLE}" 0 restore_done
    SetOutPath "$TEMP"
    IfFileExists "$INSTDIR\${PRODUCT_EXECUTABLE}" 0 +2
    Rename "$INSTDIR\${PRODUCT_EXECUTABLE}" "$INSTDIR\$UpdateBackup\failed-${PRODUCT_EXECUTABLE}"
    IfFileExists "$INSTDIR\$UpdateBackup\portable\*" 0 restore_exe
    IfFileExists "$INSTDIR\portable\*" 0 +2
    Rename "$INSTDIR\portable" "$INSTDIR\$UpdateBackup\failed-portable"
    Rename "$INSTDIR\$UpdateBackup\portable" "$INSTDIR\portable"
    restore_exe:
    ClearErrors
    Rename "$INSTDIR\$UpdateBackup\${PRODUCT_EXECUTABLE}" "$INSTDIR\${PRODUCT_EXECUTABLE}"
    IfErrors restore_invalid
    restore_done:
    Return
    restore_invalid:
    SetErrorLevel 1
    Abort "旧版本恢复失败，请保留安装目录并联系公司管理员。"
FunctionEnd

Function BackupProgram
    IfFileExists "$INSTDIR\${PRODUCT_EXECUTABLE}" 0 backup_done
    StrCpy $R2 0
    backup_name:
    IntOp $R2 $R2 + 1
    StrCpy $UpdateBackup ".kxcz-previous-$R2"
    IfFileExists "$INSTDIR\$UpdateBackup\*" backup_name
    CreateDirectory "$INSTDIR\$UpdateBackup"
    FileOpen $0 "$INSTDIR\.kxcz-rollback" w
    FileWrite $0 $UpdateBackup
    FileClose $0
    SetOutPath "$TEMP"
    IfFileExists "$INSTDIR\portable\*" 0 backup_exe
    ClearErrors
    Rename "$INSTDIR\portable" "$INSTDIR\$UpdateBackup\portable"
    IfErrors backup_busy
    backup_exe:
    ClearErrors
    Rename "$INSTDIR\${PRODUCT_EXECUTABLE}" "$INSTDIR\$UpdateBackup\${PRODUCT_EXECUTABLE}"
    IfErrors backup_restore
    backup_done:
    Return
    backup_restore:
    IfFileExists "$INSTDIR\$UpdateBackup\portable\*" 0 backup_busy
    Rename "$INSTDIR\$UpdateBackup\portable" "$INSTDIR\portable"
    backup_busy:
    SetErrorLevel 1
    Abort "请先完全退出财税管家，再重新安装更新。"
FunctionEnd

Function .onInit
    IfSilent skipLang
    !insertmacro MUI_LANGDLL_DISPLAY
    skipLang:
    !insertmacro wails.checkArchitecture
FunctionEnd

Section
    !insertmacro wails.setShellContext

    ${GetParameters} $R0
    ClearErrors
    ${GetOptions} $R0 "/ROLLBACK" $R1
    IfErrors normal_install
    Call RestoreProgram
    SetErrorLevel 0
    Quit
    normal_install:

    !insertmacro wails.webview2runtime

    !ifdef ARG_PORTABLE_ZIP
    Call BackupProgram
    !endif

    SetOutPath $INSTDIR

    !insertmacro wails.files

    !ifdef ARG_PORTABLE_ZIP
    File /oname=KXCZ-runtime.zip "${ARG_PORTABLE_ZIP}"
    DetailPrint "正在准备财税管家运行环境，请稍候…"
    ExecWait '"$INSTDIR\${PRODUCT_EXECUTABLE}" --prepare-runtime "$INSTDIR\KXCZ-runtime.zip"' $0
    ${If} $0 != 0
        IfSilent restore_after_probe
        StrCpy $3 "$INSTDIR\portable\public-content\install-diagnostics.json"
        StrCpy $4 "$DOCUMENTS\财税管家安装诊断.json"
        StrCpy $5 "JSON|*.json"
        IfFileExists "$3" ask_export 0
        StrCpy $3 "$INSTDIR\runtime-prepare-error.log"
        StrCpy $4 "$DOCUMENTS\财税管家安装诊断.txt"
        StrCpy $5 "Text|*.txt"
        IfFileExists "$3" 0 restore_after_probe
        ask_export:
        MessageBox MB_YESNO|MB_ICONEXCLAMATION "运行环境准备失败。是否导出本次安装诊断？" IDNO restore_after_probe
        nsDialogs::SelectFileDialog save "$4" "$5"
        Pop $1
        StrCmp $1 "" restore_after_probe
        System::Call 'kernel32::CopyFileW(w r3, w r1, i 0) i .r2'
        StrCmp $2 0 0 restore_after_probe
        MessageBox MB_ICONEXCLAMATION "诊断报告保存失败，请检查目标目录是否可写。"
        restore_after_probe:
        Call RestoreProgram
        SetErrorLevel 1
        Abort "运行环境准备失败，请重试安装。"
    ${EndIf}
    Delete "$INSTDIR\KXCZ-runtime.zip"
    !endif

    CreateShortcut "$SMPROGRAMS\${INFO_PRODUCTNAME}.lnk" "$INSTDIR\${PRODUCT_EXECUTABLE}"
    CreateShortcut "$DESKTOP\${INFO_PRODUCTNAME}.lnk" "$INSTDIR\${PRODUCT_EXECUTABLE}"

    !insertmacro wails.associateFiles
    !insertmacro wails.associateCustomProtocols

    !insertmacro wails.writeUninstaller
SectionEnd

Section "uninstall"
    !insertmacro wails.setShellContext

    # Remove only installer-owned files. Keep personal files and application data.
    SetOutPath "$TEMP"
    ExecWait '"$INSTDIR\${PRODUCT_EXECUTABLE}" --remove-installed-runtime' $0
    Delete "$INSTDIR\${PRODUCT_EXECUTABLE}"

    Delete "$SMPROGRAMS\${INFO_PRODUCTNAME}.lnk"
    Delete "$DESKTOP\${INFO_PRODUCTNAME}.lnk"

    !insertmacro wails.unassociateFiles
    !insertmacro wails.unassociateCustomProtocols

    !insertmacro wails.deleteUninstaller
    RMDir "$INSTDIR"
SectionEnd
