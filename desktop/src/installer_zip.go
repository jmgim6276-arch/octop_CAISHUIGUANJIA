package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"io"
)

// NSIS stores a SetCompress off File as a four-byte little-endian length
// followed by its unchanged bytes. Locate the ZIP within a bounded prefix.
// The installer header, redistributables and Authenticode tail may change.
// The build digest pinned in the launcher, not these markers, authenticates
// the chosen bytes before zip.NewReader sees them.
func verifiedInstallerRuntime(src io.ReaderAt, size int64, buildID string) (*io.SectionReader, error) {
	const maxPrefix = 128 << 20
	const maxSuffix = 64 << 20
	const root = "KXCZ-windows-"
	const lookahead = 4 + 30 + len(root)
	want, err := hex.DecodeString(buildID)
	if err != nil || len(want) != sha256.Size || size < int64(lookahead)+2 {
		return nil, errors.New("missing installer runtime identity")
	}
	buf := make([]byte, runtimeBlock+lookahead-1)
	var start, length int64
	for pos := int64(0); pos < size && (pos < maxPrefix || length != 0); {
		next := pos + runtimeBlock
		b := buf[:min(int64(len(buf)), size-pos)]
		if len(b) < lookahead {
			break
		}
		if _, err := src.ReadAt(b, pos); err != nil {
			return nil, err
		}
		if pos == 0 && string(b[:2]) != "MZ" {
			return nil, errors.New("unexpected installer format")
		}
		for i := 0; i+lookahead <= len(b); i++ {
			if b[i+4] != 'P' || string(b[i+4:i+8]) != "PK\x03\x04" || string(b[i+34:i+lookahead]) != root {
				continue
			}
			n := int64(binary.LittleEndian.Uint32(b[i : i+4]))
			off := pos + int64(i) + 4
			if n < int64(lookahead) || n > 0x7fffffff || n > size-off || size-off-n > maxSuffix {
				continue
			}
			if length != 0 {
				return nil, errors.New("ambiguous installer runtime")
			}
			start, length = off, n
			// Bytes inside this NSIS record are ZIP members, not sibling
			// records. Skip them even when another header fits in b.
			// Still scan the bounded suffix for a real second payload.
			next = start + length
			break
		}
		pos = next
	}
	if length == 0 {
		return nil, errors.New("installer runtime missing")
	}
	h := sha256.New()
	written, err := io.CopyBuffer(h, io.NewSectionReader(src, start, length), buf)
	if err != nil {
		return nil, err
	}
	if written != length || !bytes.Equal(h.Sum(nil), want) {
		return nil, errors.New("installer runtime digest mismatch")
	}
	return io.NewSectionReader(src, start, length), nil
}
