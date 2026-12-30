package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
)

// The installer prepares public runtime files beside the executable. User
// configuration and business files remain in the independent octopHome.
var desktopExecutable = os.Executable
var requiredRuntimeBuild string

func installedRuntimeDir() string {
	exe, err := desktopExecutable()
	if err != nil {
		return ""
	}
	root := filepath.Join(filepath.Dir(exe), "portable")
	if requiredRuntimeBuild != "" {
		data, err := os.ReadFile(filepath.Join(root, "runtime-build.txt"))
		if err != nil || string(data) != requiredRuntimeBuild {
			return ""
		}
		if info, err := os.Stat(filepath.Join(root, runtimeInventory)); err != nil || !info.Mode().IsRegular() {
			return ""
		}
	}
	if !launchReady(root) {
		return ""
	}
	return root
}

func desktopRuntimeDir() string {
	if os.Getenv("OCTOP_DESKTOP_PORTABLE_ZIP") == "" {
		if root := installedRuntimeDir(); root != "" {
			return root
		}
	}
	return portableDir()
}

func prepareInstalledRuntime() error {
	exe, err := desktopExecutable()
	if err != nil {
		return err
	}
	root := filepath.Join(filepath.Dir(exe), "portable")
	var extracted map[string]string
	marker, _ := os.ReadFile(filepath.Join(root, "runtime-build.txt"))
	if requiredRuntimeBuild == "" || string(marker) != requiredRuntimeBuild || !launchReady(root) {
		extracted = make(map[string]string)
		if err := replacePortable(root, extracted); err != nil {
			return fmt.Errorf("prepare installed runtime: %w", err)
		}
		if requiredRuntimeBuild != "" {
			if err := os.WriteFile(filepath.Join(root, "runtime-build.txt"), []byte(requiredRuntimeBuild), 0o644); err != nil {
				return err
			}
		}
	}
	if _, err := os.Stat(filepath.Join(root, "company-content", "client.json")); err == nil {
		cmd := exec.Command(pythonExe(root), filepath.Join(root, "launch.py"), "prepare-company-content")
		previous, err := previousPublicRuntime(filepath.Dir(exe))
		if err != nil {
			return err
		}
		if previous != "" {
			cmd.Args = append(cmd.Args, previous)
		}
		cmd.Dir = root
		mustEnv(cmd, map[string]string{"PYTHONNOUSERSITE": "1", "PYTHONPATH": ""})
		if output, err := captureProcessOutput(cmd); err != nil {
			return fmt.Errorf("prepare public company content: %w: %s", err, output)
		}
	}
	return runtimeCreateError(recordInstalledRuntime(root, extracted))
}

func previousPublicRuntime(programDir string) (string, error) {
	data, err := os.ReadFile(filepath.Join(programDir, ".kxcz-rollback"))
	if os.IsNotExist(err) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	name := strings.TrimSpace(string(data))
	if name == "" {
		return "", nil
	}
	if filepath.Base(name) != name || !strings.HasPrefix(name, ".kxcz-previous-") {
		return "", fmt.Errorf("invalid previous runtime identity")
	}
	previous := filepath.Join(programDir, name, "portable")
	info, err := os.Stat(filepath.Join(previous, "public-content"))
	if os.IsPermission(err) {
		// The retained backup may have an ACL from an older installer account.
		// The preparer can still verify the new bundle independently.
		return previous, nil
	}
	if os.IsNotExist(err) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	if !info.IsDir() {
		return "", fmt.Errorf("previous public content is not a directory")
	}
	return previous, nil
}

const runtimeInventory = "installed-files.json"

func programFileHash(path string) (string, error) {
	stream, err := os.Open(path)
	if err != nil {
		return "", err
	}
	defer stream.Close()
	digest := sha256.New()
	if _, err := io.Copy(digest, stream); err != nil {
		return "", err
	}
	return hex.EncodeToString(digest.Sum(nil)), nil
}

func recordInstalledRuntime(root string, extracted map[string]string) error {
	files := map[string]string{}
	err := filepath.WalkDir(root, func(path string, entry os.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if entry.Type()&os.ModeSymlink != 0 {
			return fmt.Errorf("linked installed runtime file")
		}
		if entry.IsDir() || path == filepath.Join(root, runtimeInventory) {
			return nil
		}
		relative, err := filepath.Rel(root, path)
		if err != nil {
			return err
		}
		// Keep the original digest for archive members, even if they were
		// edited before preparation finished. A repair without extraction
		// and files generated during setup still need a fresh digest.
		if original, ok := extracted[relative]; ok {
			files[relative] = original
			return nil
		}
		digest, err := programFileHash(path)
		if err == nil {
			files[relative] = digest
		}
		return err
	})
	if err != nil {
		return err
	}
	data, err := json.Marshal(files)
	if err != nil {
		return err
	}
	output, err := os.CreateTemp(root, ".installed-files-")
	if err != nil {
		return err
	}
	name := output.Name()
	defer os.Remove(name)
	if _, err := output.Write(data); err != nil {
		output.Close()
		return err
	}
	if err := output.Close(); err != nil {
		return err
	}
	if err := os.Chmod(name, 0o644); err != nil {
		return err
	}
	return os.Rename(name, filepath.Join(root, runtimeInventory))
}

// Remove only inventoried, unchanged files, never private data or user additions.
func removeInstalledRuntime(root string) error {
	data, err := os.ReadFile(filepath.Join(root, runtimeInventory))
	if os.IsNotExist(err) {
		return nil
	}
	if err != nil {
		return err
	}
	files := map[string]string{}
	if err := json.Unmarshal(data, &files); err != nil {
		return err
	}
	var directories []string
	for relative, expected := range files {
		if filepath.IsAbs(relative) || filepath.Clean(relative) != relative || relative == ".." || strings.HasPrefix(relative, ".."+string(os.PathSeparator)) {
			return fmt.Errorf("invalid runtime inventory")
		}
		path := filepath.Join(root, relative)
		// EvalSymlinks prevents following a user-created directory junction.
		resolved, err := filepath.EvalSymlinks(path)
		if err != nil || !pathWithin(root, resolved) {
			continue
		}
		if digest, err := programFileHash(path); err == nil && digest == expected {
			_ = os.Remove(path)
		}
	}
	_ = os.Remove(filepath.Join(root, runtimeInventory))
	_ = filepath.WalkDir(root, func(path string, entry os.DirEntry, err error) error {
		if err == nil && entry.IsDir() {
			directories = append(directories, path)
		}
		return nil
	})
	sort.Sort(sort.Reverse(sort.StringSlice(directories)))
	for _, path := range directories {
		_ = os.Remove(path)
	} // Empty directories only.
	return nil
}

func pathWithin(root, path string) bool {
	relative, err := filepath.Rel(root, path)
	return err == nil && relative != ".." && !filepath.IsAbs(relative) && !strings.HasPrefix(relative, ".."+string(os.PathSeparator))
}
