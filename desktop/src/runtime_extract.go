package main

import (
	"archive/zip"
	"bufio"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"syscall"
	"unicode/utf16"
	"unicode/utf8"
)

// archive/zip issues separate reads for local headers, compressed data
// and descriptors. The installer traverses members in archive order.
// Read ahead across adjacent members, keeping memory independent of ZIP size.
type runtimeZipSource struct {
	src   io.ReaderAt
	mu    sync.Mutex
	start int64
	data  []byte
}

const runtimeBlock = 256 << 10

func (r *runtimeZipSource) ReadAt(dst []byte, offset int64) (int, error) {
	if offset < 0 || len(dst) >= runtimeBlock {
		return r.src.ReadAt(dst, offset)
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	n := 0
	for n < len(dst) {
		if offset < r.start || offset-r.start >= int64(len(r.data)) {
			if r.data == nil {
				r.data = make([]byte, runtimeBlock)
			}
			got, err := r.src.ReadAt(r.data[:runtimeBlock], offset)
			r.start = offset
			r.data = r.data[:got]
			if err != nil && err != io.EOF {
				r.data = nil
				return n, err
			}
			if got == 0 {
				return n, io.EOF
			}
		}
		copied := copy(dst[n:], r.data[offset-r.start:])
		n += copied
		offset += int64(copied)
	}
	return n, nil
}

type installEntry struct {
	file   *zip.File
	rel    string
	target string
}

// Validate the Windows installer's regular-file layout before writing.
func planRuntime(files []*zip.File, dest string) ([]installEntry, error) {
	jobs := make([]installEntry, 0, len(files))
	seen := make(map[string]bool, len(files))
	for _, f := range files {
		_, rel, ok := strings.Cut(f.Name, "/")
		if !ok || rel == "" {
			continue
		}
		isDir := f.FileInfo().IsDir()
		if isDir {
			rel = strings.TrimSuffix(rel, "/")
		}
		local, err := filepath.Localize(rel)
		if err != nil || local == "." || strings.ContainsAny(rel, "\\:") || (!isDir && !f.Mode().IsRegular()) || f.Mode()&os.ModeSymlink != 0 {
			return nil, fmt.Errorf("invalid installed runtime member %q", f.Name)
		}
		key := strings.ToLower(local)
		if seen[key] {
			return nil, fmt.Errorf("duplicate installed runtime member %q", f.Name)
		}
		seen[key] = true
		jobs = append(jobs, installEntry{f, local, filepath.Join(dest, local)})
	}
	return jobs, nil
}

var errRuntimeFilename = errors.New("安装程序无法在此位置保存内置资料。请保留原有文件并联系技术支持（错误 234）。")

// The synthetic check cannot cover every component and parent path. Preserve
// the original OS error in diagnostics and still give NSIS its recovery code.
func runtimeCreateError(err error) error {
	if runtime.GOOS == "windows" && errors.Is(err, syscall.Errno(234)) {
		return errors.Join(errRuntimeFilename, err)
	}
	return err
}

// Probe at most one synthetic name on the staging volume. With a UTF-8
// system code page some Windows volumes fail a single component with
// ERROR_MORE_DATA. Length selects a test, never the installation outcome.
func runtimeNameProbe(jobs []installEntry) string {
	var longest string
	for _, job := range jobs {
		if len(job.rel) <= 64 {
			continue
		}
		for part := range strings.SplitSeq(job.rel, string(filepath.Separator)) {
			if len(part) <= 64 || len(part) <= len(longest) {
				continue
			}
			size := 0
			for _, r := range part {
				size += 2 * utf16.RuneLen(r)
			}
			if len(part) > size {
				longest = part
			}
		}
	}
	// The threshold can vary by path. A smaller candidate can succeed
	// even if the largest fails. Preserve both encodings' lengths.
	return strings.Map(func(r rune) rune {
		return [...]rune{0, 'x', 'é', '测', '𠀀'}[utf8.RuneLen(r)]
	}, longest)
}

// Set by the Windows packager from the verified inner company-content ZIP.
// Only per-rune UTF-8 widths are linked. Never inflate the nested ZIP here.
var requiredContentProbe string

func runtimeInstallProbe(jobs []installEntry, widths string) (string, error) {
	name := runtimeNameProbe(jobs)
	if widths == "" {
		return name, nil
	}
	content := filepath.FromSlash("company-content/content.zip")
	for _, job := range jobs {
		if job.rel != content {
			continue
		}
		const invalid = "invalid packaged filename probe"
		if len(widths) > 255 {
			return "", errors.New(invalid)
		}
		var candidate strings.Builder
		units := 0
		for _, digit := range widths {
			if digit < '1' || digit > '4' {
				return "", errors.New(invalid)
			}
			r := [...]rune{0, 'x', 'é', '测', '𠀀'}[digit-'0']
			units += utf16.RuneLen(r)
			candidate.WriteRune(r)
		}
		if units > 255 || candidate.Len() <= 64 || candidate.Len() <= 2*units {
			return "", errors.New(invalid)
		}
		if candidate.Len() > len(name) {
			name = candidate.String()
		}
		break
	}
	return name, nil
}

// On affected Windows FAT volumes the longest single ancestor component can
// determine whether the very same Unicode name opens. Keep this ASCII component
// in the installed tree, including after moving portable.new to portable.
// This is an on-disk contract with content.storage.public_content_root.
const compatibleContentDir = "windows-utf8-compatible-storage-v1-for-signed-company-expert-instructions-skill-packages-document-templates-and-reference-materials"

func checkRuntimeNames(dest string, jobs []installEntry) error {
	if runtime.GOOS != "windows" {
		return nil
	}
	name, err := runtimeInstallProbe(jobs, requiredContentProbe)
	if err != nil {
		return err
	}
	err = probeRuntimeName(dest, name)
	if !errors.Is(err, errRuntimeFilename) {
		return err
	}
	// Only signed company data can use the alternate layout. Runtime members
	// (executables, imports, etc.) must still work at their original paths.
	outer := runtimeNameProbe(jobs)
	if len(outer) >= len(name) {
		return err
	}
	if err := probeRuntimeName(dest, outer); err != nil {
		return err
	}
	public := filepath.Join(dest, "public-content")
	if err := os.Mkdir(public, 0755); err != nil {
		return err
	}
	compat := filepath.Join(public, compatibleContentDir)
	if err := os.Mkdir(compat, 0755); err != nil {
		return errors.Join(err, os.Remove(public))
	}
	if err := probeRuntimeName(compat, name); err != nil {
		return errors.Join(err, os.Remove(compat), os.Remove(public))
	}
	return nil
}

func probeRuntimeName(dest, name string) error {
	if name == "" {
		return nil
	}
	dir, err := os.MkdirTemp(dest, ".kxcz-")
	if err != nil {
		return err
	}
	path := filepath.Join(dir, name)
	f, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if err != nil {
		if cleanupErr := os.Remove(dir); cleanupErr != nil {
			return errors.Join(err, cleanupErr)
		}
		return runtimeCreateError(err)
	}
	return errors.Join(f.Close(), os.Remove(path), os.Remove(dir))
}

func extractInstalledFiles(files []*zip.File, dest string, inventory map[string]string) error {
	jobs, err := planRuntime(files, dest)
	if err != nil {
		return err
	}
	if err := checkRuntimeNames(dest, jobs); err != nil {
		return err
	}
	// One reader preserves sequential ZIP read-ahead. A small bounded queue
	// overlaps decompression with Windows file creation, without opening
	// thousands of handles or queueing the entire payload in memory.
	ctx, stop := context.WithCancelCause(context.Background())
	defer stop(nil)
	pending := make(chan smallRuntimeFile, 4)
	var writers sync.WaitGroup
	for range 2 {
		writers.Go(func() {
			for file := range pending {
				if ctx.Err() != nil {
					return
				}
				if err := file.save(); err != nil {
					stop(fmt.Errorf("extract %s: %w", file.rel, err))
					return
				}
			}
		})
	}
	staged := make(map[string]string, len(jobs))
	if err := unpackRuntime(ctx, jobs, staged, pending); err != nil {
		stop(err)
	}
	close(pending)
	writers.Wait() // Rollback must never race a writer holding a staged file.
	if err := context.Cause(ctx); err != nil {
		return err
	}
	for rel, digest := range staged {
		inventory[rel] = digest
	}
	return nil
}

type smallRuntimeFile struct {
	installEntry
	data []byte
}

func (item smallRuntimeFile) save() error {
	out, err := os.OpenFile(item.target, os.O_WRONLY|os.O_CREATE|os.O_EXCL, item.file.Mode())
	if err != nil {
		return runtimeCreateError(err)
	}
	_, err = out.Write(item.data)
	return errors.Join(err, out.Close())
}

func unpackRuntime(ctx context.Context, jobs []installEntry, staged map[string]string, pending chan<- smallRuntimeFile) error {
	dirs := make(map[string]bool)
	writer := bufio.NewWriterSize(io.Discard, runtimeBlock)
	for _, job := range jobs {
		if err := context.Cause(ctx); err != nil {
			return err
		}
		dir := filepath.Dir(job.target)
		isDir := job.file.FileInfo().IsDir()
		if isDir {
			dir = job.target
		}
		if !dirs[dir] {
			if err := os.MkdirAll(dir, 0o755); err != nil {
				return runtimeCreateError(err)
			}
			dirs[dir] = true
		}
		if isDir {
			continue
		}
		if job.file.UncompressedSize64 > runtimeBlock {
			if err := job.write(writer, staged); err != nil {
				return fmt.Errorf("extract %s: %w", job.rel, err)
			}
			continue
		}
		rc, err := job.file.Open()
		if err != nil {
			return fmt.Errorf("extract %s: %w", job.rel, err)
		}
		// zip.File.Open bounds reads to UncompressedSize64 and verifies CRC at EOF.
		data, err := io.ReadAll(rc)
		if err := errors.Join(err, rc.Close()); err != nil {
			return fmt.Errorf("extract %s: %w", job.rel, err)
		}
		if !strings.HasSuffix(job.rel, ".pyc") {
			digest := sha256.Sum256(data)
			staged[job.rel] = hex.EncodeToString(digest[:])
		}
		select {
		case pending <- smallRuntimeFile{job, data}:
		case <-ctx.Done():
			return context.Cause(ctx)
		}
	}
	return nil
}

func (job installEntry) write(writer *bufio.Writer, staged map[string]string) error {
	rc, err := job.file.Open()
	if err != nil {
		return err
	}
	out, err := os.OpenFile(job.target, os.O_WRONLY|os.O_CREATE|os.O_EXCL, job.file.Mode())
	if err != nil {
		rc.Close()
		return runtimeCreateError(err)
	}
	sum := sha256.New()
	writer.Reset(io.MultiWriter(out, sum))
	_, err = io.Copy(writer, rc)
	if err := errors.Join(err, writer.Flush(), out.Close(), rc.Close()); err != nil {
		return err
	}
	// Preparation regenerates bytecode. Inventory its final contents on disk.
	if !strings.HasSuffix(job.rel, ".pyc") {
		staged[job.rel] = hex.EncodeToString(sum.Sum(nil))
	}
	return nil
}
