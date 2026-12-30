Unicode true

# Octop desktop NSIS installer.
# Built by `wails3 task package` on a Windows runner:
#   makensis -DARG_WAILS_AMD64_BINARY=..\..\..\bin\KXCZ.exe project.nsi
#   makensis -DARG_WAILS_ARM64_BINARY=..\..\..\bin\KXCZ.exe project.nsi

# Written by stamp_version.py nsis-defines (pep440 display + X.X.X.X file version).
!include /nonfatal "version_defines.nsh"
# A fresh registration uses a separate per-user location even on a PC with the old client.
!ifdef KXCZ_CUSTOMER_V2
    !ifndef WAILS_INSTALL_SCOPE
        !define WAILS_INSTALL_SCOPE "user"
    !endif
    !ifndef INFO_PRODUCTNAME
        !define INFO_PRODUCTNAME "财税管家（新版）"
    !endif
    !ifndef UNINST_KEY_NAME
        !define UNINST_KEY_NAME "KXCZCustomerV2"
    !endif
!endif
!include "wails_tools.nsh"
!ifdef KXCZ_CUSTOMER_V2
    !include "customer-prerequisites.nsh"
    !if "${WAILS_INSTALL_SCOPE}" != "user"
        !error "Fresh customer installations require per-user scope."
    !endif
    !if "${REQUEST_EXECUTION_LEVEL}" != "user"
        !error "Fresh customer installations require a non-elevating launcher."
    !endif
!endif

SetCompressor lzma

# VI*Version must be numeric X.X.X.X. Display strings may be pep440 (e.g. 1.0.2b1).
!ifndef INFO_FILEVERSION
    !define INFO_FILEVERSION "${INFO_PRODUCTVERSION}.0"
!endif
VIProductVersion "${INFO_FILEVERSION}"
VIFileVersion    "${INFO_FILEVERSION}"

VIAddVersionKey "CompanyName"     "${INFO_COMPANYNAME}"
!ifdef KXCZ_CUSTOMER_V2
    VIAddVersionKey "FileDescription" "${INFO_PRODUCTNAME}安装程序"
    !define WAILS_WIN10_REQUIRED "本程序需要 Windows 10、Windows Server 2016 或更高版本。"
    !define WAILS_ARCHITECTURE_NOT_SUPPORTED "此安装包不适用于当前系统架构，请使用适合本机的安装包。"
    !define WAILS_INSTALL_WEBVIEW_DETAILPRINT "正在安装 WebView2 运行环境…"
!else
    VIAddVersionKey "FileDescription" "${INFO_PRODUCTNAME} Installer"
!endif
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
!ifdef KXCZ_PACKAGE_KIB
    !define MUI_DIRECTORYPAGE_TEXT_TOP "建议安装盘至少留出 4 GB 供解压和准备内容使用。系统临时目录所在的磁盘也需要可用空间。"
!endif
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "SimpChinese"
!ifndef KXCZ_CUSTOMER_V2
    !insertmacro MUI_LANGUAGE "English"
    !insertmacro MUI_RESERVEFILE_LANGDLL
!endif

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
Var PayloadStage
Var PayloadFailure

; Only paths created by this installer, never an existing runtime or user tree.
Function CleanupPayloadStage
    StrCmp $PayloadStage "" stage_cleanup_done
    SetOutPath "$TEMP"
    Delete "$PayloadStage\${PRODUCT_EXECUTABLE}"
    !ifndef KXCZ_DIRECT_RUNTIME
    Delete "$PayloadStage\KXCZ-runtime.zip"
    !endif
    RMDir "$PayloadStage"
    StrCpy $PayloadStage ""
    stage_cleanup_done:
FunctionEnd

!macro MoveUpdateFile id source destination failure
    ; A scanner or the just-exited interpreter may still hold the directory.
    StrCpy $R6 9
    retry_${id}:
    ClearErrors
    Rename "${source}" "${destination}"
    IfErrors 0 moved_${id}
    IntOp $R6 $R6 - 1
    StrCmp $R6 0 ${failure}
    Sleep 250
    Goto retry_${id}
    moved_${id}:
!macroend

Function RestoreProgram
    IfFileExists "$INSTDIR\.kxcz-rollback" 0 restore_done
    FileOpen $0 "$INSTDIR\.kxcz-rollback" r
    FileRead $0 $UpdateBackup
    FileClose $0
    ${GetFileName} $UpdateBackup $1
    StrCmp $UpdateBackup $1 0 restore_invalid
    StrCpy $2 $UpdateBackup 15
    StrCmp $2 ".kxcz-previous-" 0 restore_invalid
    IfFileExists "$INSTDIR\$UpdateBackup\${PRODUCT_EXECUTABLE}" 0 restore_invalid
    SetOutPath "$TEMP"
    ; A locked file must not leave an old executable beside the new runtime.
    StrCpy $R3 0
    StrCpy $R4 0
    StrCpy $R5 0
    IfFileExists "$INSTDIR\${PRODUCT_EXECUTABLE}" 0 restore_runtime
    !insertmacro MoveUpdateFile save_new_exe "$INSTDIR\${PRODUCT_EXECUTABLE}" "$INSTDIR\$UpdateBackup\failed-${PRODUCT_EXECUTABLE}" restore_invalid
    StrCpy $R3 1
    restore_runtime:
    IfFileExists "$INSTDIR\$UpdateBackup\portable\*" 0 restore_exe
    IfFileExists "$INSTDIR\portable\*" 0 restore_prior_runtime
    !insertmacro MoveUpdateFile save_new_runtime "$INSTDIR\portable" "$INSTDIR\$UpdateBackup\failed-portable" restore_current_exe
    StrCpy $R4 1
    restore_prior_runtime:
    !insertmacro MoveUpdateFile restore_old_runtime "$INSTDIR\$UpdateBackup\portable" "$INSTDIR\portable" restore_current_runtime
    StrCpy $R5 1
    restore_exe:
    !insertmacro MoveUpdateFile restore_old_exe "$INSTDIR\$UpdateBackup\${PRODUCT_EXECUTABLE}" "$INSTDIR\${PRODUCT_EXECUTABLE}" restore_previous_runtime
    restore_done:
    Return
    restore_previous_runtime:
    StrCmp $R5 1 0 restore_current_runtime
    Rename "$INSTDIR\portable" "$INSTDIR\$UpdateBackup\portable"
    restore_current_runtime:
    StrCmp $R4 1 0 restore_current_exe
    Rename "$INSTDIR\$UpdateBackup\failed-portable" "$INSTDIR\portable"
    restore_current_exe:
    StrCmp $R3 1 0 restore_invalid
    Rename "$INSTDIR\$UpdateBackup\failed-${PRODUCT_EXECUTABLE}" "$INSTDIR\${PRODUCT_EXECUTABLE}"
    restore_invalid:
    SetErrorLevel 1
    Abort "旧版本恢复失败，请保留安装目录并联系公司管理员。"
FunctionEnd

Function BackupProgram
    StrCpy $UpdateBackup ""
    IfFileExists "$INSTDIR\${PRODUCT_EXECUTABLE}" 0 backup_done
    StrCpy $R2 0
    backup_name:
    IntOp $R2 $R2 + 1
    StrCpy $UpdateBackup ".kxcz-previous-$R2"
    IfFileExists "$INSTDIR\$UpdateBackup\*" backup_name
    ClearErrors
    CreateDirectory "$INSTDIR\$UpdateBackup"
    IfErrors backup_failed
    ; Keep the previous rollback pointer intact until both moves succeed.
    FileOpen $0 "$INSTDIR\$UpdateBackup\rollback.tmp" w
    IfErrors backup_cleanup
    FileWrite $0 $UpdateBackup
    FileClose $0
    IfErrors backup_cleanup
    SetOutPath "$TEMP"
    IfFileExists "$INSTDIR\portable\*" 0 backup_exe
    !insertmacro MoveUpdateFile save_previous_runtime "$INSTDIR\portable" "$INSTDIR\$UpdateBackup\portable" backup_cleanup
    backup_exe:
    !insertmacro MoveUpdateFile save_previous_exe "$INSTDIR\${PRODUCT_EXECUTABLE}" "$INSTDIR\$UpdateBackup\${PRODUCT_EXECUTABLE}" backup_restore
    ; Same-volume replace with MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH.
    System::Call 'kernel32::MoveFileExW(w "$INSTDIR\$UpdateBackup\rollback.tmp", w "$INSTDIR\.kxcz-rollback", i 0x9) i .r2'
    StrCmp $2 0 backup_restore_exe
    backup_done:
    Return
    backup_restore_exe:
    !insertmacro MoveUpdateFile restore_exe_backup "$INSTDIR\$UpdateBackup\${PRODUCT_EXECUTABLE}" "$INSTDIR\${PRODUCT_EXECUTABLE}" backup_restore_failed
    backup_restore:
    IfFileExists "$INSTDIR\$UpdateBackup\portable\*" 0 backup_cleanup
    !insertmacro MoveUpdateFile restore_runtime_backup "$INSTDIR\$UpdateBackup\portable" "$INSTDIR\portable" backup_restore_failed
    backup_cleanup:
    Delete "$INSTDIR\$UpdateBackup\rollback.tmp"
    RMDir "$INSTDIR\$UpdateBackup"
    backup_failed:
    Call CleanupPayloadStage
    SetErrorLevel 1
    Abort "请先完全退出财税管家，检查安装目录的写入权限后重试。"
    backup_restore_failed:
    Call CleanupPayloadStage
    SetErrorLevel 1
    Abort "旧版本恢复失败，请保留安装目录并联系公司管理员。"
FunctionEnd

Function .onInstFailed
    Call CleanupPayloadStage
FunctionEnd

!ifdef KXCZ_DIRECT_RUNTIME
    !ifndef KXCZ_PACKAGE_KIB
        !error "Direct runtime requires the measured Windows customer payload size."
    !endif
    ; The archive stays inside the installer. Allow 1024 MiB for signed content
    ; staging and filesystem overhead in addition to the expanded runtime.
    !define /math KXCZ_DIRECT_KIB ${KXCZ_PACKAGE_KIB} + 1048576
!endif

Function .onInit
    !ifdef KXCZ_DIRECT_RUNTIME
        ; NSIS counts even unreachable File commands in the directory page.
        SectionSetSize 0 ${KXCZ_DIRECT_KIB}
    !endif
    !ifndef KXCZ_CUSTOMER_V2
        IfSilent skipLang
        !insertmacro MUI_LANGDLL_DISPLAY
        skipLang:
    !endif
    !insertmacro wails.checkArchitecture
FunctionEnd

Section
    !insertmacro wails.setShellContext
    !ifdef KXCZ_PACKAGE_KIB
        ; The archive and expanded runtime coexist on the target drive during setup.
        AddSize ${KXCZ_PACKAGE_KIB}
    !endif

    ${GetParameters} $R0
    ClearErrors
    ${GetOptions} $R0 "/ROLLBACK" $R1
    IfErrors normal_install
    Call RestoreProgram
    SetErrorLevel 0
    Quit
    normal_install:

    ; The release builder supplies the reviewed offline redistributable by absolute path.
    !ifdef ARG_VC_REDIST_X64
    !if "${ARCH}" != "amd64"
        !error "The Visual C++ x64 package is only supported by amd64 installers."
    !endif
    !system 'powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "vc-runtime.ps1" -Mode Verify -PackagePath "${ARG_VC_REDIST_X64}"' = 0
    !endif

    !ifdef KXCZ_CUSTOMER_V2
    !insertmacro KxczCustomerPrerequisites
    !else
    !ifdef ARG_VC_REDIST_X64
    InitPluginsDir
    SetOutPath "$PLUGINSDIR"
    File "vc-runtime.ps1"
    File "/oname=vc_redist.x64.exe" "${ARG_VC_REDIST_X64}"
    DetailPrint "正在检查 Microsoft Visual C++ x64 运行库…"
    StrCpy $1 "$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
    IfFileExists "$1" +2 0
    StrCpy $1 "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe"
    ClearErrors
    !if "${WAILS_INSTALL_SCOPE}" == "machine"
        ExecWait '"$1" -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "$PLUGINSDIR\vc-runtime.ps1" -Mode Ensure' $0
    !else
        ExecWait '"$1" -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File "$PLUGINSDIR\vc-runtime.ps1" -Mode Check' $0
    !endif
    IfErrors vc_failed
    StrCmp $0 0 vc_ready
    StrCmp $0 3010 0 vc_failed
    SetErrorLevel 3010
    Abort "请重启 Windows 后重新运行财税管家安装程序。"
    vc_failed:
    DetailPrint "运行库检查未通过，返回码 $0"
    SetErrorLevel 1
    Abort "Microsoft Visual C++ x64 运行库准备失败，请联系管理员。"
    vc_ready:
    !endif

    !insertmacro wails.webview2runtime
    !endif

    !ifdef ARG_PORTABLE_ZIP
    ; Stage the new executable and, unless reading directly, the runtime ZIP.
    StrCpy $PayloadFailure 1
    StrCpy $PayloadStage ""
    ClearErrors
    SetOutPath "$INSTDIR"
    IfErrors stage_failed
    !ifdef KXCZ_PACKAGE_KIB
        !ifdef KXCZ_DIRECT_RUNTIME
        StrCpy $2 ${KXCZ_DIRECT_KIB}
        !else
        ; Include the archive before staging. It is embedded uncompressed, so
        ; the size of this installer bounds its length without a directory scan.
        FileOpen $0 "$EXEPATH" r
        IfErrors stage_failed
        FileSeek $0 0 END $1
        FileClose $0
        IfErrors stage_failed
        IntOp $1 $1 / 1024
        IntOp $2 $1 + ${KXCZ_PACKAGE_KIB}
        IntOp $2 $2 + 1 ; round up the partial archive KiB
        !endif
        System::Call 'kernel32::GetDiskFreeSpaceExW(w "$INSTDIR", *l .r0, p 0, p 0) i .r1'
        StrCmp $1 0 stage_failed
        System::Int64Op $0 / 1024
        Pop $0
        System::Int64Op $0 < $2
        Pop $0
        StrCmp $0 1 0 space_ready
        SetErrorLevel 112
        Abort "安装盘空间不足，请释放空间或选择其他安装位置。"
        space_ready:
    !endif

    ; Claim a new directory atomically. Never reuse a stale or foreign stage.
    System::Call 'kernel32::GetCurrentProcessId() i .r0'
    StrCpy $1 0
    claim_stage:
    IntOp $1 $1 + 1
    StrCpy $2 "$INSTDIR\.kxcz-stage-$0-$1"
    System::Call 'kernel32::CreateDirectoryW(w r2, p 0) i .r3'
    StrCmp $3 0 0 stage_claimed
    StrCmp $1 10 stage_failed claim_stage
    stage_claimed:
    StrCpy $PayloadStage $2
    ClearErrors
    ; Keep the original top-level NSIS member names for release verification.
    Push $INSTDIR
    StrCpy $INSTDIR $PayloadStage
    SetOutPath "$INSTDIR"
    Pop $INSTDIR
    IfErrors stage_failed
    SetOverwrite try
    !insertmacro wails.files
    IfErrors stage_failed
    IfFileExists "$PayloadStage\${PRODUCT_EXECUTABLE}" 0 stage_failed
    !ifdef KXCZ_DIRECT_RUNTIME
    ; Keep the same uncompressed resource for verification, never extract it.
    Goto runtime_in_installer
    !endif
    SetCompress off
    File /oname=KXCZ-runtime.zip "${ARG_PORTABLE_ZIP}"
    SetCompress auto
    SetOverwrite on
    IfErrors stage_failed
    IfFileExists "$PayloadStage\KXCZ-runtime.zip" 0 stage_failed
    !ifdef KXCZ_DIRECT_RUNTIME
    runtime_in_installer:
    !endif

    SetOutPath "$INSTDIR"
    IfErrors stage_failed
    Call BackupProgram
    ; BackupProgram changes the working directory while moving the old files.
    ClearErrors
    SetOutPath "$INSTDIR"
    IfErrors activate_failed
    !insertmacro MoveUpdateFile activate_exe "$PayloadStage\${PRODUCT_EXECUTABLE}" "$INSTDIR\${PRODUCT_EXECUTABLE}" activate_failed
    DetailPrint "正在准备财税管家运行环境，请稍候…"
    ClearErrors
    !ifdef KXCZ_DIRECT_RUNTIME
    ExecWait '"$INSTDIR\${PRODUCT_EXECUTABLE}" --prepare-runtime "$EXEPATH"' $0
    !else
    ExecWait '"$INSTDIR\${PRODUCT_EXECUTABLE}" --prepare-runtime "$PayloadStage\KXCZ-runtime.zip"' $0
    !endif
    IfErrors restore_after_probe
    ${If} $0 != 0
        ${If} $0 == 234
            StrCpy $PayloadFailure 234
            IfSilent restore_after_probe
            MessageBox MB_OK|MB_ICONEXCLAMATION "安装程序无法在此位置保存内置资料。请保留原有文件并联系技术支持（错误 234）。"
            Goto restore_after_probe
        ${EndIf}
        IfSilent restore_after_probe
        StrCpy $3 "$INSTDIR\portable\public-content\install-diagnostics.json"
        StrCpy $4 "$DOCUMENTS\财税管家安装诊断.json"
        !ifdef KXCZ_CUSTOMER_V2
            StrCpy $5 "诊断数据|*.json"
        !else
            StrCpy $5 "JSON|*.json"
        !endif
        IfFileExists "$3" ask_export 0
        StrCpy $3 "$INSTDIR\runtime-prepare-error.log"
        StrCpy $4 "$DOCUMENTS\财税管家安装诊断.txt"
        !ifdef KXCZ_CUSTOMER_V2
            StrCpy $5 "诊断文本|*.txt"
        !else
            StrCpy $5 "Text|*.txt"
        !endif
        IfFileExists "$3" 0 restore_after_probe
        ask_export:
        MessageBox MB_YESNO|MB_ICONEXCLAMATION "运行环境准备失败。是否导出本次安装诊断？" IDNO restore_after_probe
        nsDialogs::SelectFileDialog save "$4" "$5"
        Pop $1
        StrCmp $1 "" restore_after_probe
        System::Call 'kernel32::CopyFileW(w r3, w r1, i 0) i .r2'
        StrCmp $2 0 0 restore_after_probe
        MessageBox MB_ICONEXCLAMATION "诊断报告保存失败，请检查目标目录是否可写。"
        Goto restore_after_probe
    ${EndIf}
    Call CleanupPayloadStage
    SetOutPath "$INSTDIR"
    Goto payload_ready

    restore_after_probe:
    ; A first install can have a stale pointer but no backup from this run.
    StrCmp $UpdateBackup "" 0 activate_failed
    !insertmacro MoveUpdateFile withdraw_exe "$INSTDIR\${PRODUCT_EXECUTABLE}" "$PayloadStage\${PRODUCT_EXECUTABLE}" withdraw_failed
    activate_failed:
    Call CleanupPayloadStage
    StrCmp $UpdateBackup "" no_previous_program
    Call RestoreProgram
    no_previous_program:
    SetErrorLevel $PayloadFailure
    StrCmp $PayloadFailure 234 0 +2
    Abort "安装程序无法在此位置保存内置资料。请保留原有文件并联系技术支持（错误 234）。"
    Abort "运行环境准备失败，请重试安装。"
    withdraw_failed:
    Call CleanupPayloadStage
    SetErrorLevel 1
    Abort "新程序被占用，无法完成清理。请退出财税管家后重试。"
    stage_failed:
    Call CleanupPayloadStage
    SetErrorLevel 1
    Abort "安装文件写入失败，请检查可用空间及安装目录的写入权限。"
    payload_ready:
    !else
    SetOutPath "$INSTDIR"
    !insertmacro wails.files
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
