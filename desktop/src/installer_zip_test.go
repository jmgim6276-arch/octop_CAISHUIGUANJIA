package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/binary"
	"fmt"
	"io"
	"testing"
)

func TestInstallerSectionSkipsNestedHeaders(t *testing.T) {
	// Stored data and compressed bytes before a subsequent ZIP member can
	// both look like a second NSIS length and local file header.
	nested := make([]byte, 120)
	binary.LittleEndian.PutUint32(nested, 95)
	copy(nested[4:], "PK\x03\x04")
	copy(nested[34:], "KXCZ-windows-amd64/bin/inner")
	var z bytes.Buffer
	w := zip.NewWriter(&z)
	f, err := w.CreateHeader(&zip.FileHeader{Name: "KXCZ-windows-amd64/bin/archive", Method: zip.Store})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = f.Write(nested); err != nil {
		t.Fatal(err)
	}
	if err = w.Close(); err != nil {
		t.Fatal(err)
	}
	pin := fmt.Sprintf("%x", sha256.Sum256(z.Bytes()))
	for _, at := range []int{32, runtimeBlock - 65, runtimeBlock - 2} {
		image := make([]byte, at+4)
		copy(image, "MZ")
		binary.LittleEndian.PutUint32(image[at:], uint32(z.Len()))
		image = append(image, z.Bytes()...)
		payload, err := verifiedInstallerRuntime(bytes.NewReader(image), int64(len(image)), pin)
		if err != nil || payload.Size() != int64(z.Len()) {
			t.Fatalf("nested header at %d: %v", at, err)
		}
		duplicate := append(append([]byte(nil), image...), make([]byte, runtimeBlock)...)
		duplicate = append(duplicate, image[at:]...)
		if _, err := verifiedInstallerRuntime(bytes.NewReader(duplicate), int64(len(duplicate)), pin); err == nil || err.Error() != "ambiguous installer runtime" {
			t.Fatalf("duplicate after boundary: %v", err)
		}
	}
}

func TestInstallerSection(t *testing.T) {
	var z bytes.Buffer
	writer := zip.NewWriter(&z)
	w, err := writer.Create("KXCZ-windows-amd64/launch.py")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := w.Write([]byte("payload")); err != nil {
		t.Fatal(err)
	}
	if err := writer.Close(); err != nil {
		t.Fatal(err)
	}
	pin := fmt.Sprintf("%x", sha256.Sum256(z.Bytes()))
	fixture := func(at int) []byte {
		b := make([]byte, at+4)
		copy(b, "MZ")
		binary.LittleEndian.PutUint32(b[at:], uint32(z.Len()))
		b = append(b, z.Bytes()...)
		return append(b, []byte("uninstaller and signature")...)
	}
	for _, at := range []int{2, 128, runtimeBlock - 40, runtimeBlock - 1, runtimeBlock, runtimeBlock + 1} {
		b := fixture(at)
		section, err := verifiedInstallerRuntime(bytes.NewReader(b), int64(len(b)), pin)
		if err != nil {
			t.Fatalf("offset %d: %v", at, err)
		}
		got, err := io.ReadAll(section)
		if err != nil || !bytes.Equal(got, z.Bytes()) {
			t.Fatal("out-of-bounds read")
		}
		r, err := zip.NewReader(section, section.Size())
		if err != nil || len(r.File) != 1 {
			t.Fatal("invalid recovered ZIP")
		}
	}
	corrupt := fixture(32)
	corrupt[100] ^= 1
	clipped := fixture(32)[:90]
	size := fixture(32)
	binary.LittleEndian.PutUint32(size[32:], 0xffffffff)
	for _, tc := range []struct {
		raw []byte
		pin string
	}{
		{corrupt, pin}, {clipped, pin}, {size, pin}, {z.Bytes(), pin}, {fixture(32), ""},
		{fixture(32), "invalid"}, {fixture(32), fmt.Sprintf("%x", sha256.Sum256(nil))},
		{append(fixture(32), fixture(50)...), pin},
	} {
		if _, err := verifiedInstallerRuntime(bytes.NewReader(tc.raw), int64(len(tc.raw)), tc.pin); err == nil {
			t.Fatal("accepted a bad installer")
		}
	}
}
