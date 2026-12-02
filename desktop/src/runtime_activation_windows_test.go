package main

import (
	"os"
	"path/filepath"
	"testing"
	"time"

	"golang.org/x/sys/windows"
)

func TestPortableActivationWaitsForTransientWindowsHandle(t *testing.T) {
	dir := t.TempDir()
	next, root := filepath.Join(dir, "待安装"), filepath.Join(dir, "portable")
	if err := os.Mkdir(next, 0755); err != nil {
		t.Fatal(err)
	}
	path, err := windows.UTF16PtrFromString(next)
	if err != nil {
		t.Fatal(err)
	}
	handle, err := windows.CreateFile(path, windows.GENERIC_READ, windows.FILE_SHARE_READ|windows.FILE_SHARE_WRITE,
		nil, windows.OPEN_EXISTING, windows.FILE_FLAG_BACKUP_SEMANTICS, 0)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.Rename(next, root); err == nil {
		windows.CloseHandle(handle)
		t.Fatal("fixture did not prevent promotion")
	}
	released := make(chan error, 1)
	time.AfterFunc(150*time.Millisecond, func() { released <- windows.CloseHandle(handle) })
	err = activatePreparedRuntime(next, root)
	if closeErr := <-released; closeErr != nil {
		t.Fatal(closeErr)
	}
	if err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(root); err != nil {
		t.Fatal(err)
	}
}
