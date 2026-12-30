# Per-user desktop only. Fast path does no extraction and starts no child.
# Launcher and verification script always run as the installing user.
!macro KxczCheckVcDll dll id
    ClearErrors
    GetDLLVersion "$R2\${dll}.dll" $R0 $R1
    IfErrors customer_vc_missing
    ; 14.52.37029.0, kept in sync with vc-runtime.ps1. Low DWORD is unsigned.
    IntCmpU $R0 0x000E0034 0 customer_vc_missing customer_vc_ok_${id}
    IntCmpU $R1 0x90A50000 0 customer_vc_missing 0
    customer_vc_ok_${id}:
!macroend

; Require pv to contain four decimal fields and at least one nonzero digit.
; VersionCompare alone treats arbitrary text as a newer release than 0.0.0.0.
Function KxczWebViewVersion
    StrCpy $R0 0
    StrCpy $2 0 ; completed fields
    StrCpy $3 0 ; digit count in the current field
    StrCpy $4 0 ; any nonzero digit
    next_char:
    StrCpy $5 $0 1
    StrCmp $5 "" last_field
    StrCpy $0 $0 "" 1
    StrCmp $5 "." delimiter
    ; A decimal digit prefixed with 1 yields 10..19. Other suffixes yield 1.
    IntCmpU "1$5" 10 digit invalid nonzero
    nonzero:
    StrCpy $4 1
    digit:
    IntOp $3 $3 + 1
    IntCmp $3 9 next_char next_char invalid
    delimiter:
    StrCmp $3 0 invalid
    IntOp $2 $2 + 1
    StrCpy $3 0
    Goto next_char
    last_field:
    StrCmp $3 0 invalid
    StrCmp $2 3 0 invalid
    StrCpy $R0 $4
    invalid:
FunctionEnd

!macro KxczWebViewPresent found
    SetRegView 64
    ReadRegStr $0 HKLM "SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" "pv"
    Call KxczWebViewVersion
    StrCmp $R0 1 ${found}
    ReadRegStr $0 HKCU "Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" "pv"
    Call KxczWebViewVersion
    StrCmp $R0 1 ${found}
!macroend

!macro KxczCustomerPrerequisites
    DetailPrint "正在检查财税管家所需的系统组件…"
    ; Use the native system directory from the 32-bit NSIS process.
    StrCpy $R2 "$WINDIR\Sysnative"
    IfFileExists "$R2\kernel32.dll" +2 0
    StrCpy $R2 "$SYSDIR"
    StrCpy $R3 0
    StrCpy $R4 0
    !ifdef ARG_VC_REDIST_X64
        !insertmacro KxczCheckVcDll msvcp140 first
        !insertmacro KxczCheckVcDll vcruntime140 second
        !insertmacro KxczCheckVcDll vcruntime140_1 third
        Goto customer_vc_checked
        customer_vc_missing:
        IfSilent customer_vc_required
        MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "缺少 Microsoft Visual C++ x64 运行库或版本过低。是否使用随包的微软安装程序补装？$\r$\n$\r$\nWindows 可能需要管理员确认。选择“否”将停止本次安装，原有财税管家不会更改。" IDYES customer_vc_yes
        customer_vc_required:
        SetErrorLevel 1603
        Abort "请先安装 Microsoft Visual C++ x64 运行库 14.52.37029.0 或更新版本，再重新安装财税管家。"
        customer_vc_yes:
        StrCpy $R3 1
        customer_vc_checked:
    !endif
    !insertmacro KxczWebViewPresent customer_web_checked
    IfSilent customer_web_required
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "缺少用于显示界面的 Microsoft Edge WebView2 运行时。是否允许微软安装程序联网下载并安装？$\r$\n$\r$\n选择“否”将停止本次安装。离线电脑可请管理员预装该组件。" IDYES customer_web_yes
    customer_web_required:
    SetErrorLevel 1603
    Abort "请先安装 Microsoft Edge WebView2 运行时，再重新安装财税管家。"
    customer_web_yes:
    StrCpy $R4 1
    customer_web_checked:
    StrCmp "$R3$R4" "00" customer_components_ready
    ClearErrors
    InitPluginsDir
    SetOutPath "$PLUGINSDIR"
    File "vc-runtime.ps1"
    IfErrors customer_components_blocked
    StrCpy $1 "$R2\WindowsPowerShell\v1.0\powershell.exe"
    !ifdef ARG_VC_REDIST_X64
        StrCmp $R3 1 0 customer_vc_done
        DetailPrint "正在校验并补装 Microsoft Visual C++ x64 运行库…"
        ClearErrors
        File "/oname=vc_redist.x64.exe" "${ARG_VC_REDIST_X64}"
        IfErrors customer_components_blocked
        ExecWait '"$1" -NoProfile -NonInteractive -WindowStyle Hidden -File "$PLUGINSDIR\vc-runtime.ps1" -Mode CustomerVC' $0
        IfErrors customer_components_blocked
        StrCmp $0 3010 customer_components_reboot
        StrCmp $0 1223 customer_components_cancelled
        StrCmp $0 0 customer_vc_done
        DetailPrint "运行库校验或安装失败，返回码 $0"
        SetErrorLevel 1603
        Abort "无法完成运行库校验或补装。请联系管理员预装 Microsoft Visual C++ x64 运行库后重试。"
        customer_vc_done:
    !endif
    StrCmp $R4 1 0 customer_components_ready
    !insertmacro KxczWebViewPresent customer_components_ready
    DetailPrint "正在校验并联网安装 Microsoft Edge WebView2 运行时…"
    ClearErrors
    SetOutPath "$PLUGINSDIR\webview2bootstrapper"
    File "MicrosoftEdgeWebview2Setup.exe"
    IfErrors customer_components_blocked
    ExecWait '"$1" -NoProfile -NonInteractive -WindowStyle Hidden -File "$PLUGINSDIR\vc-runtime.ps1" -Mode CustomerWebView' $0
    IfErrors customer_components_blocked
    StrCmp $0 3010 customer_components_reboot
    StrCmp $0 1223 customer_components_cancelled
    StrCmp $0 0 0 customer_web_failure
    !insertmacro KxczWebViewPresent customer_components_ready
    customer_web_failure:
    DetailPrint "WebView2 校验、安装或复查失败，返回码 $0"
    SetErrorLevel 1603
    Abort "WebView2 运行时尚未就绪。请检查网络或请管理员离线安装 Microsoft Edge WebView2 运行时后重试。"
    customer_components_reboot:
    SetErrorLevel 3010
    Abort "请重启 Windows 后重新运行财税管家安装程序。"
    customer_components_cancelled:
    SetErrorLevel 1602
    Abort "已取消系统组件补装，原有财税管家未更改。"
    customer_components_blocked:
    SetErrorLevel 1603
    Abort "无法准备或校验系统组件。请检查临时目录空间，或联系管理员预装所需组件。"
    customer_components_ready:
    ClearErrors
!macroend
