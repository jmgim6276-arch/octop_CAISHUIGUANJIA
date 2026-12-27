package main

import (
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"syscall"
	"testing"
	"unicode/utf16"
)

func TestRuntimeContentProbeSelection(t *testing.T) {
	outer := []installEntry{{rel: strings.Repeat("甲", 30) + ".docx"}}
	inner := append(outer, installEntry{rel: filepath.FromSlash("company-content/content.zip")})
	large := strings.Repeat("3", 43) + strings.Repeat("1", 10)
	for _, tc := range []struct {
		jobs   []installEntry
		widths string
		size   int
	}{
		{outer, large, 95},
		{inner, "", 95},
		{inner, strings.Repeat("3", 22), 95},
		{inner, large, 139},
		{inner, strings.Repeat("3", 43) + "24", 135},
	} {
		name, err := runtimeInstallProbe(tc.jobs, tc.widths)
		if err != nil || len(name) != tc.size || strings.ContainsAny(name, "甲/\\") {
			t.Fatalf("invalid candidate %q err %v", name, err)
		}
		if tc.widths == large && tc.size == 139 && len(utf16.Encode([]rune(name))) != 53 {
			t.Fatal("UTF-16 length mismatch")
		}
	}
	for _, bad := range []string{"1", "99", large + "/", strings.Repeat("4", 129), strings.Repeat("3", 256), strings.Repeat("2", 100)} {
		if _, err := runtimeInstallProbe(inner, bad); err == nil {
			t.Fatal("malformed probe accepted")
		}
	}
}

func TestRuntimeContentProbeLeavesEmptyStage(t *testing.T) {
	if runtime.GOOS != "windows" {
		t.Skip("Windows volume preflight")
	}
	target, err := os.MkdirTemp("", "in-")
	if err != nil {
		t.Fatal(err)
	}
	defer os.Remove(target)
	control := filepath.Join(target, strings.Repeat("档", 43)+"abcde.docx")
	controlErr := os.WriteFile(control, nil, 0600)
	if controlErr == nil {
		if err := os.Remove(control); err != nil {
			t.Fatal(err)
		}
	} else if !errors.Is(controlErr, syscall.Errno(234)) {
		t.Fatal(controlErr)
	}
	prev := requiredContentProbe
	defer func() { requiredContentProbe = prev }()
	requiredContentProbe = strings.Repeat("3", 43) + strings.Repeat("1", 10)
	jobs := []installEntry{{rel: strings.Repeat("甲", 30) + ".docx"}, {rel: filepath.FromSlash("company-content/content.zip")}}
	err = checkRuntimeNames(target, jobs)
	if controlErr == nil && err != nil || controlErr != nil && !errors.Is(err, errRuntimeFilename) {
		t.Fatalf("control %v; preflight %v", controlErr, err)
	}
	if contents, e := os.ReadDir(target); e != nil || len(contents) != 0 {
		t.Fatalf("stage not empty %v %v", contents, e)
	}
}
