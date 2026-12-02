package main

import (
	"encoding/base64"
	"encoding/binary"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
	"unicode/utf16"

	"golang.org/x/sys/windows"
)

func lockCompanyInstaller(home string) (func(), error) {
	file, err := os.OpenFile(filepath.Join(home, "program-updates", "installer.lock"), os.O_CREATE|os.O_RDWR, 0600)
	if err != nil {
		return nil, err
	}
	overlap := &windows.Overlapped{}
	if err := windows.LockFileEx(windows.Handle(file.Fd()), windows.LOCKFILE_EXCLUSIVE_LOCK|windows.LOCKFILE_FAIL_IMMEDIATELY, 0, 1, 0, overlap); err != nil {
		file.Close()
		return nil, fmt.Errorf("another installer owns this profile: %w", err)
	}
	return func() {
		_ = windows.UnlockFileEx(windows.Handle(file.Fd()), 0, 1, 0, overlap)
		_ = file.Close()
	}, nil
}

func waitUpdateParent(pid int, timeout time.Duration) error {
	handle, err := windows.OpenProcess(windows.SYNCHRONIZE, false, uint32(pid))
	if err != nil {
		if errors.Is(err, windows.ERROR_INVALID_PARAMETER) {
			return nil // The parent already exited.
		}
		return err
	}
	defer windows.CloseHandle(handle)
	state, err := windows.WaitForSingleObject(handle, uint32(timeout.Milliseconds()))
	if err != nil || state != windows.WAIT_OBJECT_0 {
		return fmt.Errorf("desktop has not exited")
	}
	return nil
}

func runProgramInstaller(installer, target string, rollback bool) error {
	quote := func(value string) string { return "'" + strings.ReplaceAll(value, "'", "''") + "'" }
	args := "/S "
	if rollback {
		args += "/ROLLBACK "
	}
	args += "/D=" + target
	direct := exec.Command(installer)
	configureProcGroup(direct)
	// NSIS requires /D to be last and unquoted, including paths with spaces.
	// exec.Command's normal argv quoting changes that special argument.
	direct.SysProcAttr.CmdLine = windows.EscapeArg(installer) + " " + args
	if err := direct.Run(); !errors.Is(err, windows.ERROR_ELEVATION_REQUIRED) {
		return err
	}
	script := "$p=Start-Process -FilePath " + quote(installer) + " -ArgumentList " + quote(args) + " -Verb RunAs -WindowStyle Hidden -PassThru -Wait; exit $p.ExitCode"
	encoded := utf16.Encode([]rune(script))
	data := make([]byte, len(encoded)*2)
	for i, item := range encoded {
		binary.LittleEndian.PutUint16(data[i*2:], item)
	}
	cmd := exec.Command("powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", base64.StdEncoding.EncodeToString(data))
	configureProcGroup(cmd)
	return cmd.Run()
}
