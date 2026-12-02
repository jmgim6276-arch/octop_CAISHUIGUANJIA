package main

import (
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
)

func TestCompanyInstallationBlocksStartupUntilItsRequestFinishes(t *testing.T) {
	if runtime.GOOS != "windows" {
		t.Skip("Windows program installation")
	}
	home := t.TempDir()
	root := filepath.Join(home, "program-updates")
	if err := os.MkdirAll(root, 0700); err != nil {
		t.Fatal(err)
	}
	marker := filepath.Join(root, "apply.json")
	if err := os.WriteFile(marker, []byte("{}"), 0600); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Millisecond)
	defer cancel()
	waiting := false
	waited, err := waitForCompanyInstallation(ctx, home, func() { waiting = true })
	if !waiting || !waited || !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("pending update did not block startup: %v %v", waiting, err)
	}
	if err := os.Remove(marker); err != nil {
		t.Fatal(err)
	}
	if waited, err := waitForCompanyInstallation(context.Background(), home, func() { t.Fatal("completed installer blocked startup") }); err != nil || waited {
		t.Fatal(err)
	}
}

func TestCompanyInstallerHasOneOwnerPerProfile(t *testing.T) {
	if runtime.GOOS != "windows" {
		t.Skip("Windows installer lock")
	}
	home := t.TempDir()
	if err := os.MkdirAll(filepath.Join(home, "program-updates"), 0700); err != nil {
		t.Fatal(err)
	}
	release, err := lockCompanyInstaller(home)
	if err != nil {
		t.Fatal(err)
	}
	other, err := lockCompanyInstaller(home)
	if err == nil {
		other()
		release()
		t.Fatal("two installers acquired the same profile")
	}
	release()
	newOwner, err := lockCompanyInstaller(home)
	if err != nil {
		t.Fatalf("closed owner retained lock: %v", err)
	}
	newOwner()
	marker := filepath.Join(home, "program-updates", "apply.json")
	if err := os.WriteFile(marker, []byte("{}"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := applyCompanyUpdate(home, t.TempDir(), os.Getpid()); err == nil {
		t.Fatal("invalid installer request accepted")
	}
	if _, err := os.Stat(marker); !os.IsNotExist(err) {
		t.Fatal("rejected request still blocked startup")
	}
}

func TestHiddenChildOutputCanBeCaptured(t *testing.T) {
	if os.Getenv("KXCZ_TEST_CAPTURE") == "1" {
		fmt.Fprint(os.Stdout, "captured stdout")
		fmt.Fprint(os.Stderr, "captured stderr")
		os.Exit(0)
	}
	cmd := exec.Command(os.Args[0], "-test.run=^TestHiddenChildOutputCanBeCaptured$")
	cmd.Env = append(os.Environ(), "KXCZ_TEST_CAPTURE=1")
	output, err := captureProcessOutput(cmd)
	if err != nil || !strings.Contains(string(output), "captured stdout") || !strings.Contains(string(output), "captured stderr") {
		t.Fatalf("%q: %v", output, err)
	}
}

func TestNativeInstallerKeepsCustomDirectoryWithSpaces(t *testing.T) {
	if runtime.GOOS != "windows" {
		t.Skip("Windows NSIS execution")
	}
	compiler, _ := filepath.Abs("../../.tools/nsis-3.13/makensis.exe")
	if _, err := os.Stat(compiler); err != nil {
		var lookupErr error
		compiler, lookupErr = exec.LookPath("makensis")
		if lookupErr != nil {
			t.Skip("NSIS compiler unavailable")
		}
	}
	root := t.TempDir()
	installer := filepath.Join(root, "installer.exe")
	script := filepath.Join(root, "installer.nsi")
	quote := func(value string) string {
		return strings.ReplaceAll(strings.ReplaceAll(value, "$", "$$"), "\"", "$\\\"")
	}
	text := fmt.Sprintf("Unicode true\nName \"Isolated directory test\"\nOutFile \"%s\"\nInstallDir \"%s\"\nRequestExecutionLevel user\nSilentInstall silent\nSection\nSetOutPath $INSTDIR\nFileOpen $0 \"$INSTDIR\\selected.txt\" w\nFileWrite $0 $INSTDIR\nFileClose $0\nSectionEnd\n", quote(installer), quote(filepath.Join(root, "unexpected-default")))
	if err := os.WriteFile(script, []byte(text), 0o600); err != nil {
		t.Fatal(err)
	}
	if output, err := captureProcessOutput(exec.Command(compiler, "/V2", "/INPUTCHARSET", "UTF8", script)); err != nil {
		t.Fatalf("%s: %v", output, err)
	}
	target := filepath.Join(root, "customer folder with spaces")
	if err := runProgramInstaller(installer, target, false); err != nil {
		t.Fatal(err)
	}
	selected, err := os.ReadFile(filepath.Join(target, "selected.txt"))
	if err != nil || string(selected) != target {
		t.Fatalf("directory changed: %q %v", selected, err)
	}
}

func TestCandidateHealthCannotInheritCustomerDatabaseOverrides(t *testing.T) {
	result := isolatedBackendEnv([]string{"PATH=runtime", "OCTOP_DATABASE_URL=private", "OCTOP_DATABASE_SQLITE_PATH=customer.db", "octop_workspaces_dir=business"})
	if strings.Join(result, "|") != "PATH=runtime" {
		t.Fatal(result)
	}
}

func TestProgramUpdateRequiresPinnedSignatureAndExactInstallerBytes(t *testing.T) {
	home := t.TempDir()
	root := filepath.Join(home, "program-updates")
	if err := os.Mkdir(root, 0o700); err != nil {
		t.Fatal(err)
	}
	public, private, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	keyDigest := sha256.Sum256(public)
	keyID := hex.EncodeToString(keyDigest[:])
	content := []byte("MZ synthetic installer, never executed")
	digest := sha256.Sum256(content)
	build := hex.EncodeToString(digest[:])
	manifest := programManifest{Format: 1, Version: "9.0.0", Platform: "windows-" + runtime.GOARCH, Build: build, SHA256: build, Size: int64(len(content)), Serial: 1}
	payload, _ := json.Marshal(manifest)
	signed := programSignature{KeyID: keyID, Payload: base64.StdEncoding.EncodeToString(payload), Signature: base64.StdEncoding.EncodeToString(ed25519.Sign(private, append([]byte("KXCZ-PROGRAM-RELEASE-v1\x00"), payload...)))}
	write := func(path string, value any) {
		t.Helper()
		data, _ := json.Marshal(value)
		if err := os.WriteFile(path, data, 0o600); err != nil {
			t.Fatal(err)
		}
	}
	write(filepath.Join(home, "config.json"), map[string]string{"company_content_trust_file": "trust.json"})
	write(filepath.Join(home, "trust.json"), map[string]any{"format": 1, "keys": map[string]string{keyID: base64.StdEncoding.EncodeToString(public)}})
	write(filepath.Join(root, "apply.json"), map[string]any{"signature": signed})
	installer := filepath.Join(root, build+".exe")
	if err := os.WriteFile(installer, content, 0o600); err != nil {
		t.Fatal(err)
	}
	if got, path, err := readProgramUpdate(home); err != nil || got.Build != build || path != installer {
		t.Fatal(got, path, err)
	}
	content[4] ^= 1
	if err := os.WriteFile(installer, content, 0o600); err != nil {
		t.Fatal(err)
	}
	if _, _, err := readProgramUpdate(home); err == nil {
		t.Fatal("accepted modified installer")
	}
	signed.Payload = base64.StdEncoding.EncodeToString([]byte("{}"))
	write(filepath.Join(root, "apply.json"), map[string]any{"signature": signed})
	if _, _, err := readProgramUpdate(home); err == nil {
		t.Fatal("accepted modified manifest")
	}
}
