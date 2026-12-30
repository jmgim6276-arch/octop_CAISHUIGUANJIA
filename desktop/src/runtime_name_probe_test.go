package main

import (
	"archive/zip"
	"bytes"
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"syscall"
	"testing"
	"unicode/utf16"
)

func TestRuntimeProbeUsesLongestRiskyComponent(t *testing.T) {
	safe := []installEntry{
		{rel: strings.Repeat("a", 150)},
		{rel: strings.Repeat("资", 20) + ".txt"},
		{rel: strings.Repeat("账", 20) + strings.Repeat("a", 20)},
		{rel: filepath.Join(strings.Repeat("文", 15), strings.Repeat("件", 15))},
	}
	if name := runtimeNameProbe(safe); name != "" {
		t.Fatalf("unexpected name test %q", name)
	}
	if err := checkRuntimeNames(filepath.Join(t.TempDir(), "absent"), safe); err != nil {
		t.Fatal("safe names must cause no filesystem operations", err)
	}
	long := strings.Repeat("资", 20) + ".docx"
	for _, name := range []string{long, strings.Repeat("账", 24) + "ä😀.pdf"} {
		jobs := append(safe, installEntry{rel: long}, installEntry{rel: filepath.Join("folder", name)}, installEntry{rel: long})
		got := runtimeNameProbe(jobs)
		if got == name || strings.ContainsAny(got, "资账/\\") || len(got) != len(name) || len(utf16.Encode([]rune(got))) != len(utf16.Encode([]rune(name))) {
			t.Fatalf("bad synthetic probe %q", got)
		}
	}
}

func TestRuntimeVolumeBeforeFirstWrite(t *testing.T) {
	if runtime.GOOS != "windows" {
		t.Skip("Windows volume preflight")
	}
	name := strings.Repeat("资", 20) + ".docx"
	// Avoid t.TempDir's long test-name component: it changes filename
	// handling on some FAT volumes. Remove only the exact paths we own.
	target, err := os.MkdirTemp("", "rt-")
	if err != nil {
		t.Fatal(err)
	}
	defer os.Remove(target)
	control := filepath.Join(target, name)
	controlErr := os.WriteFile(control, nil, 0600)
	if controlErr == nil {
		if err := os.Remove(control); err != nil {
			t.Fatal(err)
		}
	}
	defer os.Remove(control)
	defer os.Remove(filepath.Join(target, "first"))
	var b bytes.Buffer
	w := zip.NewWriter(&b)
	for _, member := range []string{"payload/first", "payload/" + name} {
		if _, err := w.Create(member); err != nil {
			t.Fatal(err)
		}
	}
	if err := w.Close(); err != nil {
		t.Fatal(err)
	}
	r, err := zip.NewReader(bytes.NewReader(b.Bytes()), int64(b.Len()))
	if err != nil {
		t.Fatal(err)
	}
	inventory := make(map[string]string)
	err = extractInstalledFiles(r.File, target, inventory)
	entries, listErr := os.ReadDir(target)
	if listErr != nil {
		t.Fatal(listErr)
	}
	if errors.Is(controlErr, syscall.Errno(234)) {
		if !errors.Is(err, errRuntimeFilename) || strings.Contains(err.Error(), "改用 NTFS") || len(entries) != 0 || len(inventory) != 0 {
			t.Fatalf("expected early rejection, got %v, %d files, %d entries", err, len(entries), len(inventory))
		}
		t.Log("confirmed error 234 before any payload write")
	} else if controlErr != nil || err != nil || len(entries) != 2 || len(inventory) != 2 || inventory[name] == "" {
		t.Fatalf("supported volume must keep names; control %v install %v entries %d", controlErr, err, len(entries))
	}
}

func TestRuntimeActualCreateErrorKeepsVolumeRecoveryCode(t *testing.T) {
	if runtime.GOOS != "windows" {
		t.Skip("Windows volume diagnostics")
	}
	err := &os.PathError{Op: "open", Path: "资料", Err: syscall.Errno(234)}
	mapped := runtimeCreateError(err)
	if !errors.Is(mapped, errRuntimeFilename) || !errors.Is(mapped, err) {
		t.Fatal("failed to retain installer recovery code and underlying OS error", mapped)
	}
	if runtimeCreateError(os.ErrPermission) != os.ErrPermission {
		t.Fatal("permission errors must not be reported as unsupported filenames")
	}
}
