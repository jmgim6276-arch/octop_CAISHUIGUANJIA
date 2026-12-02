package main

import (
	"errors"
	"golang.org/x/sys/windows"
	"net"
	"os"
	"strconv"
	"strings"
	"testing"
)

func TestEarlySecondClickAndIndependentProfiles(t *testing.T) {
	home := t.TempDir()
	primary, err := acquireProfileInstance(home)
	if err != nil || primary == nil {
		t.Fatalf("first acquisition: %v", err)
	}
	defer windows.CloseHandle(primary.event)
	next, err := acquireProfileInstance(strings.ToUpper(home))
	if err != nil || next != nil {
		t.Fatalf("second acquisition: %v", err)
	}
	other, err := acquireProfileInstance(t.TempDir())
	if err != nil || other == nil {
		t.Fatalf("independent profile: %v", err)
	}
	defer windows.CloseHandle(other.event)
	status, err := windows.WaitForSingleObject(primary.event, 0)
	if err != nil || status != windows.WAIT_OBJECT_0 {
		t.Fatalf("early wake lost: %v %d", err, status)
	}
	status, err = windows.WaitForSingleObject(primary.event, 0)
	if err != nil || status != uint32(windows.WAIT_TIMEOUT) {
		t.Fatalf("wake persisted: %v %d", err, status)
	}
}

func TestReservedPortAndBindFailureDiagnostics(t *testing.T) {
	denied := &net.OpError{Op: "listen", Err: &os.SyscallError{Syscall: "bind", Err: windows.WSAEACCES}}
	if !skippablePortError("127.0.0.1", denied) || !skippablePortError("[::1]", denied) || skippablePortError("0.0.0.0", denied) || skippablePortError("127.0.0.1", errors.New("invalid host")) {
		t.Fatal("incorrect reserved port classification")
	}
	failures := make(chan error, 1)
	writer := bindDiagnostic{notify: failures}
	writer.Write([]byte("unrelated error 10013\n"))
	select {
	case <-failures:
		t.Fatal("unexpected retry")
	default:
	}
	writer.Write([]byte("[WinError 100"))
	writer.Write([]byte("48] error while attempting to bind on address\n"))
	select {
	case <-failures:
	default:
		t.Fatal("missed split bind diagnostic")
	}
}

func TestBootRetriesWhenChildReportsBindFailure(t *testing.T) {
	_, port := lifecycleRuntime(t)
	t.Setenv("KXCZ_TEST_REFUSE_BIND", strconv.Itoa(port))
	app := &App{store: &settingsStore{cur: defaultSettings()}, sleep: &sleepGuard{}}
	t.Cleanup(func() { _ = app.ServiceShutdown() })
	app.boot()
	bound, ok := readDesktopPort()
	if !ok || bound <= port || bound >= port+freePortScanLimit || !octopAlreadyRunning(dashboardURL("127.0.0.1", bound)) {
		t.Fatalf("backend not recovered: %d -> %d", port, bound)
	}
}
