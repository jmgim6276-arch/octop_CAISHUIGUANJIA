package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"maps"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func installerArchive(t *testing.T) []byte {
	t.Helper()
	var b bytes.Buffer
	w := zip.NewWriter(&b)
	for i := range 96 {
		name := fmt.Sprintf("KXCZ/文件%d/记录%03d.txt", i%4, i)
		switch i {
		case 0:
			name = "KXCZ/launch.py"
		case 1:
			name = "KXCZ/runtime/python.exe"
		case 2:
			name = "KXCZ/文件2/__pycache__/code.pyc"
		case 3:
			name = "KXCZ/空目录/"
		}
		f, err := w.CreateHeader(&zip.FileHeader{Name: name, Method: zip.Store})
		if err != nil {
			t.Fatal(err)
		}
		if !strings.HasSuffix(name, "/") {
			if _, err := io.WriteString(f, strings.Repeat(name, 100)); err != nil {
				t.Fatal(err)
			}
		}
	}
	if err := w.Close(); err != nil {
		t.Fatal(err)
	}
	return b.Bytes()
}

func testInstallMembers(t *testing.T, archive []byte) []*zip.File {
	t.Helper()
	z, err := zip.NewReader(bytes.NewReader(archive), int64(len(archive)))
	if err != nil {
		t.Fatal(err)
	}
	return z.File
}

func TestInstallKeepsContentsAndInventory(t *testing.T) {
	members := testInstallMembers(t, installerArchive(t))
	root := t.TempDir()
	inventory := map[string]string{}
	if err := extractInstalledFiles(members, root, inventory); err != nil {
		t.Fatal(err)
	}
	expected := map[string]string{}
	for _, member := range members {
		rel := filepath.FromSlash(strings.TrimPrefix(member.Name, "KXCZ/"))
		path := filepath.Join(root, rel)
		if member.FileInfo().IsDir() {
			if fi, err := os.Stat(path); err != nil || !fi.IsDir() {
				t.Fatalf("directory missing: %v", err)
			}
			continue
		}
		text := strings.Repeat(member.Name, 100)
		data, err := os.ReadFile(path)
		if err != nil || string(data) != text {
			t.Fatalf("bad %s: %v", rel, err)
		}
		if !strings.HasSuffix(rel, ".pyc") {
			sum := sha256.Sum256([]byte(text))
			expected[rel] = hex.EncodeToString(sum[:])
		}
	}
	if !maps.Equal(expected, inventory) {
		t.Fatal("archive inventory mismatch")
	}
	pyc := filepath.FromSlash("文件2/__pycache__/code.pyc")
	if err := os.WriteFile(filepath.Join(root, pyc), []byte("new"), 0600); err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256([]byte("new"))
	expected[pyc] = hex.EncodeToString(sum[:])
	if err := recordInstalledRuntime(root, inventory); err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(filepath.Join(root, runtimeInventory))
	if err != nil {
		t.Fatal(err)
	}
	final := map[string]string{}
	if err := json.Unmarshal(data, &final); err != nil || !maps.Equal(expected, final) {
		t.Fatal("final inventory mismatch", err)
	}
}

func TestInstallPlanRejectsAliasesAndLinks(t *testing.T) {
	for _, name := range []string{"KXCZ/../other", "KXCZ//absolute", "KXCZ/a/../other", "KXCZ/LAUNCH.PY", "KXCZ/a\\b", "KXCZ/C:other", "KXCZ/link"} {
		files := testInstallMembers(t, installerArchive(t))
		files[1].Name = name
		if name == "KXCZ/link" {
			files[1].SetMode(os.ModeSymlink | 0777)
		}
		root := t.TempDir()
		if err := extractInstalledFiles(files, root, map[string]string{}); err == nil {
			t.Errorf("accepted %s", name)
		}
		if entries, err := os.ReadDir(root); err != nil || len(entries) > 0 {
			t.Fatal("wrote rejected plan", err)
		}
	}
}

func TestInstallMixedSizesAndEmptyFiles(t *testing.T) {
	var archive bytes.Buffer
	w := zip.NewWriter(&archive)
	sizes := []int{0, 1, runtimeBlock, runtimeBlock + 1, 10, 2 * runtimeBlock, 0}
	for i, size := range sizes {
		entry, err := w.Create(fmt.Sprintf("KXCZ/items/%d", i))
		if err != nil {
			t.Fatal(err)
		}
		if _, err := entry.Write(bytes.Repeat([]byte{byte(i)}, size)); err != nil {
			t.Fatal(err)
		}
	}
	if err := w.Close(); err != nil {
		t.Fatal(err)
	}
	root := t.TempDir()
	inventory := map[string]string{}
	if err := extractInstalledFiles(testInstallMembers(t, archive.Bytes()), root, inventory); err != nil {
		t.Fatal(err)
	}
	for i, size := range sizes {
		rel := filepath.FromSlash(fmt.Sprintf("items/%d", i))
		want := bytes.Repeat([]byte{byte(i)}, size)
		sum := sha256.Sum256(want)
		data, err := os.ReadFile(filepath.Join(root, rel))
		if err != nil || !bytes.Equal(data, want) || inventory[rel] != hex.EncodeToString(sum[:]) {
			t.Fatalf("bad installed file or digest %s: %v", rel, err)
		}
	}
}

func TestInstallQueuedWriterFailureJoinsBeforeRollback(t *testing.T) {
	// Fail both the first and final writes, including the case where the
	// producer already finished before the failure reaches the caller.
	for _, i := range []int{0, 95} {
		root := t.TempDir()
		files := testInstallMembers(t, installerArchive(t))
		existing := filepath.Join(root, filepath.FromSlash(strings.TrimPrefix(files[i].Name, "KXCZ/")))
		if err := os.MkdirAll(filepath.Dir(existing), 0755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(existing, []byte("keep"), 0600); err != nil {
			t.Fatal(err)
		}
		inventory := map[string]string{"prior": "ok"}
		if err := extractInstalledFiles(files, root, inventory); err == nil {
			t.Fatal("writer error lost")
		}
		if len(inventory) != 1 || inventory["prior"] != "ok" {
			t.Fatal("partial inventory published")
		}
		if data, err := os.ReadFile(existing); err != nil || string(data) != "keep" {
			t.Fatal("overwrote existing content", err)
		}
		if err := os.Rename(root, root+".closed"); err != nil {
			t.Fatal("writer still active during rollback", err)
		}
		if err := os.Rename(root+".closed", root); err != nil {
			t.Fatal(err)
		}
	}
}

func TestInstallFailureLeavesPriorRuntimeIntact(t *testing.T) {
	archive := installerArchive(t)
	files := testInstallMembers(t, archive)
	offset, err := files[45].DataOffset()
	if err != nil {
		t.Fatal(err)
	}
	archive[offset] ^= 1
	files = testInstallMembers(t, archive)
	inventory := map[string]string{"old": "keep"}
	staging := t.TempDir()
	if err := extractInstalledFiles(files, staging, inventory); err == nil {
		t.Fatal("accepted damaged file")
	}
	if len(inventory) != 1 || inventory["old"] != "keep" {
		t.Fatal("partial inventory published")
	}
	if err := os.Rename(staging, staging+".closed"); err != nil {
		t.Fatal(err)
	}
	if err := os.Rename(staging+".closed", staging); err != nil {
		t.Fatal(err)
	}
	if runtime.GOOS != "windows" {
		return
	}
	program := t.TempDir()
	root := filepath.Join(program, "portable")
	if err := os.Mkdir(root, 0700); err != nil {
		t.Fatal(err)
	}
	prior := filepath.Join(root, "launch.py")
	if err := os.WriteFile(prior, []byte("prior"), 0600); err != nil {
		t.Fatal(err)
	}
	zipPath := filepath.Join(program, "runtime.zip")
	if err := os.WriteFile(zipPath, archive, 0600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("OCTOP_DESKTOP_PORTABLE_ZIP", zipPath)
	if err := replacePortable(root, map[string]string{}); err == nil {
		t.Fatal("bad archive promoted")
	}
	if data, err := os.ReadFile(prior); err != nil || string(data) != "prior" {
		t.Fatalf("prior version changed: %v", err)
	}
	if _, err := os.Lstat(root + ".new"); !os.IsNotExist(err) {
		t.Fatal("staging cleanup failed", err)
	}
}

type countedRuntimeReads struct {
	io.ReaderAt
	count int
}

func (r *countedRuntimeReads) ReadAt(dst []byte, offset int64) (int, error) {
	r.count++
	return r.ReaderAt.ReadAt(dst, offset)
}

func TestRuntimeZipSourceReadsAcrossBoundariesAndSeeks(t *testing.T) {
	input := bytes.Repeat([]byte("财税管家 test\n"), 64000)
	disk := &countedRuntimeReads{ReaderAt: bytes.NewReader(input)}
	src := &runtimeZipSource{src: disk}
	for _, off := range []int{0, 30, 1024, 2304, 12288, runtimeBlock - 5, runtimeBlock * 2, 16, len(input) - 4, len(input)} {
		var buf [32]byte
		n, err := src.ReadAt(buf[:], int64(off))
		want := input[off:min(off+len(buf), len(input))]
		if !bytes.Equal(buf[:n], want) || n != len(want) || (n < len(buf) && err != io.EOF) || (n == len(buf) && err != nil) {
			t.Fatalf("read at %d got n=%d err=%v", off, n, err)
		}
	}
	if disk.count >= 10 {
		t.Fatal("adjacent reads were not coalesced")
	}
}

func TestRuntimeZipSourceReadsAllMembersWithFewerDiskRequests(t *testing.T) {
	archive := installerArchive(t)
	disk := &countedRuntimeReads{ReaderAt: bytes.NewReader(archive)}
	z, err := zip.NewReader(&runtimeZipSource{src: disk}, int64(len(archive)))
	if err != nil {
		t.Fatal(err)
	}
	for _, f := range z.File {
		rc, err := f.Open()
		if err != nil {
			t.Fatal(err)
		}
		if _, err := io.Copy(io.Discard, rc); err != nil {
			t.Fatal(err)
		}
		if err := rc.Close(); err != nil {
			t.Fatal(err)
		}
	}
	if disk.count > 5 {
		t.Fatalf("%d reads for %d files", disk.count, len(z.File))
	}
}
