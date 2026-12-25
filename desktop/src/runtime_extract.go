package main

import (
	"archive/zip"
	"bufio"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"sync"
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

func extractInstalledFiles(files []*zip.File, dest string, inventory map[string]string) error {
	jobs, err := planRuntime(files, dest)
	if err != nil {
		return err
	}
	// Keep one writer. Parallel creation of thousands of small files can
	// saturate the Windows scanner and serializes on the same archive handle.
	dirs := make(map[string]bool)
	staged := make(map[string]string, len(jobs))
	writer := bufio.NewWriterSize(io.Discard, runtimeBlock)
	for _, job := range jobs {
		dir := filepath.Dir(job.target)
		isDir := job.file.FileInfo().IsDir()
		if isDir {
			dir = job.target
		}
		if !dirs[dir] {
			if err := os.MkdirAll(dir, 0o755); err != nil {
				return err
			}
			dirs[dir] = true
		}
		if isDir {
			continue
		}
		if err := job.write(writer, staged); err != nil {
			return fmt.Errorf("extract %s: %w", job.rel, err)
		}
	}
	for rel, digest := range staged {
		inventory[rel] = digest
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
		return err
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
