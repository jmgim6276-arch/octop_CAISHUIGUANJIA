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
)

// A short parent reproduces Win32 234 on affected FAT32 volumes. Do not
// use t.TempDir here: its long test-name component can mask this failure.
func TestSignedContentOnShortWindowsPath(t *testing.T) {
	if runtime.GOOS != "windows" {
		t.Skip("Windows")
	}
	parent := os.Getenv("KXCZ_TEST_VOLUME")
	dir, err := os.MkdirTemp(parent, "r-")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(dir)
	const widths = "11113333133333333333333333333333333333333333333311111"
	name := "(H1)函询底稿-" + strings.Repeat("测", 39) + ".xlsx"
	if len(name) != 139 {
		t.Fatal(len(name))
	}
	control := filepath.Join(dir, name)
	ctrl := os.WriteFile(control, nil, 0600)
	if ctrl == nil {
		if err := os.Remove(control); err != nil {
			t.Fatal(err)
		}
	} else if !errors.Is(ctrl, syscall.Errno(234)) {
		t.Fatal(ctrl)
	}
	t.Logf("control Win32 234 = %t", ctrl != nil)
	prev := requiredContentProbe
	requiredContentProbe = widths
	defer func() { requiredContentProbe = prev }()
	var b bytes.Buffer
	w := zip.NewWriter(&b)
	f, err := w.Create("payload/company-content/content.zip")
	if err != nil {
		t.Fatal(err)
	}
	if _, err = f.Write([]byte("pinned")); err != nil {
		t.Fatal(err)
	}
	if err = w.Close(); err != nil {
		t.Fatal(err)
	}
	z, err := zip.NewReader(bytes.NewReader(b.Bytes()), int64(b.Len()))
	if err != nil {
		t.Fatal(err)
	}
	stage := filepath.Join(dir, "portable.new")
	if err = os.Mkdir(stage, 0700); err != nil {
		t.Fatal(err)
	}
	if err = extractInstalledFiles(z.File, stage, map[string]string{}); err != nil {
		t.Fatal(err)
	}
	root := filepath.Join(dir, "portable")
	if err = os.Rename(stage, root); err != nil {
		t.Fatal(err)
	}
	public := filepath.Join(root, "public-content")
	if ctrl != nil {
		entries, err := os.ReadDir(public)
		if err != nil || len(entries) != 1 || !entries[0].IsDir() || strings.ContainsAny(entries[0].Name(), "\\/:") {
			t.Fatalf("missing compatible content location: %v", err)
		}
		public = filepath.Join(public, entries[0].Name())
	} else if _, err := os.Stat(public); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("changing supported layout")
	}
	if err = os.MkdirAll(public, 0700); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(public, name)
	if err = os.WriteFile(path, []byte("content"), 0600); err != nil {
		t.Fatal(err)
	}
	if data, err := os.ReadFile(path); err != nil || string(data) != "content" {
		t.Fatalf("reopen: %v", err)
	}
	if err = recordInstalledRuntime(root, nil); err != nil {
		t.Fatal(err)
	}
	if err = removeInstalledRuntime(root); err != nil {
		t.Fatal(err)
	}
	if _, err = os.Stat(path); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("inventory cleanup failed")
	}
}
