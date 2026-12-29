package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestPreviousPublicRuntimeFollowsOnlyInstallerBackupIdentity(t *testing.T) {
	program := t.TempDir()
	if got, err := previousPublicRuntime(program); err != nil || got != "" {
		t.Fatalf("fresh install: %q %v", got, err)
	}
	previous := filepath.Join(program, ".kxcz-previous-1", "portable")
	if err := os.MkdirAll(filepath.Join(previous, "public-content"), 0755); err != nil {
		t.Fatal(err)
	}
	pointer := filepath.Join(program, ".kxcz-rollback")
	if err := os.WriteFile(pointer, []byte(".kxcz-previous-1"), 0600); err != nil {
		t.Fatal(err)
	}
	if got, err := previousPublicRuntime(program); err != nil || got != previous {
		t.Fatalf("retained public versions: %q %v", got, err)
	}
	if err := os.WriteFile(pointer, []byte("../.kxcz-previous-1"), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := previousPublicRuntime(program); err == nil {
		t.Fatal("escaped installer backup accepted")
	}
}

func TestInstallerPreparesRuntimeWithoutCreatingCustomerProfile(t *testing.T) {
	install := t.TempDir()
	home := t.TempDir()
	t.Setenv("OCTOP_HOME", home)
	t.Setenv("OCTOP_DESKTOP_PORTABLE_ZIP", "")
	previous := desktopExecutable
	desktopExecutable = func() (string, error) { return filepath.Join(install, "KXCZ.exe"), nil }
	t.Cleanup(func() { desktopExecutable = previous })
	archive := filepath.Join(t.TempDir(), "runtime.zip")
	writeTestGreenZip(t, archive, "1.0.3")
	data, err := os.ReadFile(archive)
	if err != nil {
		t.Fatal(err)
	}
	previousArchive := embeddedPortable
	embeddedPortable = data
	t.Cleanup(func() { embeddedPortable = previousArchive })
	if err := prepareInstalledRuntime(); err != nil {
		t.Fatal(err)
	}
	prepared := filepath.Join(install, "portable")
	if !launchReady(prepared) {
		t.Fatal("installer did not prepare a usable runtime")
	}
	// A new Windows user reuses the installed files without any extraction.
	embeddedPortable = nil
	if err := ensurePortable(LocaleZH, func(string) {}); err != nil {
		t.Fatal(err)
	}
	if desktopRuntimeDir() != prepared {
		t.Fatal("shortcut did not reuse the installed runtime")
	}
	entries, err := os.ReadDir(home)
	if err != nil || len(entries) != 0 {
		t.Fatalf("installer wrote customer data: %v %v", entries, err)
	}
}

func TestIncompleteInstalledRuntimeFallsBackToPrivateRuntime(t *testing.T) {
	install := t.TempDir()
	t.Setenv("OCTOP_HOME", t.TempDir())
	t.Setenv("OCTOP_DESKTOP_PORTABLE_ZIP", "")
	previous := desktopExecutable
	desktopExecutable = func() (string, error) { return filepath.Join(install, "KXCZ.exe"), nil }
	t.Cleanup(func() { desktopExecutable = previous })
	if err := os.Mkdir(filepath.Join(install, "portable"), 0o755); err != nil {
		t.Fatal(err)
	}
	if desktopRuntimeDir() != portableDir() {
		t.Fatal("incomplete runtime selected")
	}
}

func TestUninstallInventoryPreservesModifiedAndAddedFiles(t *testing.T) {
	root := filepath.Join(t.TempDir(), "portable")
	if err := os.MkdirAll(root, 0o755); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"owned.py", "changed.py"} {
		if err := os.WriteFile(filepath.Join(root, name), []byte("original"), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	if err := recordInstalledRuntime(root, nil); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"changed.py", "personal.txt"} {
		if err := os.WriteFile(filepath.Join(root, name), []byte("keep"), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	if err := removeInstalledRuntime(root); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(root, "owned.py")); !os.IsNotExist(err) {
		t.Fatal("owned file left behind")
	}
	for _, name := range []string{"changed.py", "personal.txt"} {
		data, err := os.ReadFile(filepath.Join(root, name))
		if err != nil || string(data) != "keep" {
			t.Fatal("personal file changed", name, err)
		}
	}
}

func TestInterruptedInstallerReusesOnlyItsMatchingExtractedBuild(t *testing.T) {
	install := t.TempDir()
	previousExe, previousBuild, previousArchive := desktopExecutable, requiredRuntimeBuild, embeddedPortable
	desktopExecutable = func() (string, error) { return filepath.Join(install, "KXCZ.exe"), nil }
	requiredRuntimeBuild = "synthetic-verified-runtime"
	t.Cleanup(func() {
		desktopExecutable = previousExe
		requiredRuntimeBuild = previousBuild
		embeddedPortable = previousArchive
	})
	t.Setenv("OCTOP_DESKTOP_PORTABLE_ZIP", "")
	archive := filepath.Join(t.TempDir(), "runtime.zip")
	writeTestGreenZip(t, archive, "1.0.3")
	embeddedPortable, _ = os.ReadFile(archive)
	if err := prepareInstalledRuntime(); err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(filepath.Join(install, "portable", runtimeInventory)); err != nil {
		t.Fatal(err)
	}
	if installedRuntimeDir() != "" {
		t.Fatal("unfinished installation selected")
	}
	embeddedPortable = nil
	if err := prepareInstalledRuntime(); err != nil {
		t.Fatal("matching extracted files were not reused", err)
	}
	if installedRuntimeDir() == "" {
		t.Fatal("repair did not complete")
	}
}

func TestInstallInventoryPreservesFilesEditedDuringPreparation(t *testing.T) {
	root := filepath.Join(t.TempDir(), "portable")
	archive := filepath.Join(t.TempDir(), "runtime.zip")
	writeTestGreenZip(t, archive, "1.0.6")
	t.Setenv("OCTOP_DESKTOP_PORTABLE_ZIP", archive)
	inventory := make(map[string]string)
	if err := replacePortable(root, inventory); err != nil {
		t.Fatal(err)
	}
	// User edits must not become installer-owned just because the preparation
	// step runs before the final inventory is published.
	edited := filepath.Join(root, "VERSION.txt")
	if err := os.WriteFile(edited, []byte("keep my edit"), 0644); err != nil {
		t.Fatal(err)
	}
	generated := filepath.Join(root, "runtime-build.txt")
	if err := os.WriteFile(generated, []byte("build"), 0644); err != nil {
		t.Fatal(err)
	}
	if err := recordInstalledRuntime(root, inventory); err != nil {
		t.Fatal(err)
	}
	if err := removeInstalledRuntime(root); err != nil {
		t.Fatal(err)
	}
	if data, err := os.ReadFile(edited); err != nil || string(data) != "keep my edit" {
		t.Fatalf("install-time edit was claimed by uninstaller: %q, %v", data, err)
	}
	for _, entry := range []string{generated, filepath.Join(root, "launch.py")} {
		if _, err := os.Stat(entry); !os.IsNotExist(err) {
			t.Fatalf("expected removal of %q, got %v", entry, err)
		}
	}
}
