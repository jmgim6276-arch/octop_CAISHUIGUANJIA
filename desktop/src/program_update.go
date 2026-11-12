package main

import (
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"time"
)

type programSignature struct {
	KeyID     string `json:"key_id"`
	Payload   string `json:"payload"`
	Signature string `json:"signature"`
}

type programManifest struct {
	Format   int    `json:"format"`
	Version  string `json:"version"`
	Platform string `json:"platform"`
	Build    string `json:"build"`
	SHA256   string `json:"sha256"`
	Size     int64  `json:"size"`
	Serial   int64  `json:"serial"`
	Notes    string `json:"notes"`
}

func readProgramUpdate(home string) (programManifest, string, error) {
	var result programManifest
	root := filepath.Join(home, "program-updates")
	data, err := os.ReadFile(filepath.Join(root, "apply.json"))
	if err != nil || len(data) > 65536 {
		return result, "", fmt.Errorf("update request unavailable")
	}
	var request struct {
		Signature programSignature `json:"signature"`
	}
	if err := json.Unmarshal(data, &request); err != nil {
		return result, "", err
	}
	var config struct {
		TrustFile string `json:"company_content_trust_file"`
	}
	data, err = os.ReadFile(filepath.Join(home, "config.json"))
	if err != nil {
		return result, "", err
	}
	if err := json.Unmarshal(data, &config); err != nil {
		return result, "", err
	}
	trust := config.TrustFile
	if !filepath.IsAbs(trust) {
		trust = filepath.Join(home, trust)
	}
	data, err = os.ReadFile(trust)
	if err != nil || len(data) > 65536 {
		return result, "", fmt.Errorf("pinned update trust unavailable")
	}
	var keys struct {
		Keys map[string]string `json:"keys"`
	}
	if err := json.Unmarshal(data, &keys); err != nil {
		return result, "", err
	}
	key, err := base64.StdEncoding.DecodeString(keys.Keys[request.Signature.KeyID])
	if err != nil || len(key) != ed25519.PublicKeySize {
		return result, "", fmt.Errorf("untrusted installer key")
	}
	keyHash := sha256.Sum256(key)
	if hex.EncodeToString(keyHash[:]) != request.Signature.KeyID {
		return result, "", fmt.Errorf("installer key identity mismatch")
	}
	payload, err := base64.StdEncoding.DecodeString(request.Signature.Payload)
	if err != nil || len(payload) > 32000 {
		return result, "", fmt.Errorf("invalid installer metadata")
	}
	signature, err := base64.StdEncoding.DecodeString(request.Signature.Signature)
	message := append([]byte("KXCZ-PROGRAM-RELEASE-v1\x00"), payload...)
	if err != nil || !ed25519.Verify(ed25519.PublicKey(key), message, signature) {
		return result, "", fmt.Errorf("installer signature rejected")
	}
	decoder := json.NewDecoder(strings.NewReader(string(payload)))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&result); err != nil {
		return result, "", err
	}
	if result.Format != 1 || result.Platform != "windows-"+runtime.GOARCH || result.Size < 2 || result.Size > 2*1024*1024*1024 || result.Serial <= 0 {
		return result, "", fmt.Errorf("incompatible installer metadata")
	}
	digest, err := hex.DecodeString(result.Build)
	if err != nil || len(digest) != 32 || result.SHA256 != result.Build {
		return result, "", fmt.Errorf("invalid installer identity")
	}
	installer := filepath.Join(root, result.Build+".exe")
	file, err := os.Open(installer)
	if err != nil {
		return result, "", err
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil || info.Size() != result.Size {
		return result, "", fmt.Errorf("installer size mismatch")
	}
	hash := sha256.New()
	if _, err := io.Copy(hash, file); err != nil {
		return result, "", err
	}
	if hex.EncodeToString(hash.Sum(nil)) != result.SHA256 {
		return result, "", fmt.Errorf("installer hash mismatch")
	}
	return result, installer, nil
}

func (a *App) watchProgramUpdate(ctx context.Context) {
	if runtime.GOOS != "windows" {
		return
	}
	ticker := time.NewTicker(time.Second)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			if _, err := os.Stat(filepath.Join(octopHome(), "program-updates", "apply.json")); err != nil {
				continue
			}
			if _, _, err := readProgramUpdate(octopHome()); err != nil {
				_ = os.Remove(filepath.Join(octopHome(), "program-updates", "apply.json"))
				continue
			}
			if err := a.launchProgramUpdater(); err != nil {
				_ = os.Remove(filepath.Join(octopHome(), "program-updates", "apply.json"))
				continue
			}
			a.requestQuit()
			return
		}
	}
}

func (a *App) launchProgramUpdater() error {
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	folder, err := os.MkdirTemp("", "kxcz-updater-")
	if err != nil {
		return err
	}
	helper := filepath.Join(folder, "KXCZ-updater.exe")
	if err := copyProgramFile(exe, helper); err != nil {
		return err
	}
	cmd := exec.Command(helper, "--apply-company-update", octopHome(), filepath.Dir(exe), strconv.Itoa(os.Getpid()))
	configureProcGroup(cmd)
	if err := cmd.Start(); err != nil {
		return err
	}
	return nil
}

func copyProgramFile(source, destination string) error {
	in, err := os.Open(source)
	if err != nil {
		return err
	}
	defer in.Close()
	out, err := os.Create(destination)
	if err != nil {
		return err
	}
	_, copyErr := io.Copy(out, in)
	closeErr := out.Close()
	if copyErr != nil {
		return copyErr
	}
	return closeErr
}

func applyCompanyUpdate(home, target string, parent int) error {
	if runtime.GOOS != "windows" {
		return fmt.Errorf("Windows updater required")
	}
	release, err := lockCompanyInstaller(home)
	if err != nil {
		return err // Another helper owns the request; leave its marker intact.
	}
	defer release()
	manifest, installer, err := readProgramUpdate(home)
	if err != nil {
		_ = os.Remove(filepath.Join(home, "program-updates", "apply.json"))
		return err
	}
	if err := waitUpdateParent(parent, 45*time.Second); err != nil {
		_ = os.Remove(filepath.Join(home, "program-updates", "apply.json"))
		return err
	}
	_ = os.Setenv("OCTOP_HOME", home)
	status := "failed"
	restart := true
	defer func() {
		data, _ := json.Marshal(map[string]string{"status": status, "build": manifest.Build, "version": manifest.Version})
		_ = os.WriteFile(filepath.Join(home, "program-updates", "result.json"), data, 0o600)
		// Restart a usable installed version on both success and rollback.
		if restart {
			_ = os.Remove(filepath.Join(home, "program-updates", "apply.json"))
			cmd := exec.Command(filepath.Join(target, "KXCZ.exe"))
			configureProcGroup(cmd)
			_ = cmd.Start()
		}
	}()
	oldRoot := filepath.Join(target, "portable")
	previousVersion := portableVersion(oldRoot)
	backup, err := backupSQLiteBeforeUpgrade(oldRoot, previousVersion, manifest.Version)
	if err != nil {
		return err
	}
	if err := runProgramInstaller(installer, target, false); err != nil {
		if !launchReady(oldRoot) || compareVersions(portableVersion(oldRoot), previousVersion) != 0 {
			restart = false
		}
		return err
	}
	validate := func() error {
		root := filepath.Join(target, "portable")
		if compareVersions(portableVersion(root), manifest.Version) != 0 {
			return fmt.Errorf("installed program version mismatch")
		}
		// Validate migrations on a disposable backup copy, never the live DB.
		validation := exec.Command(pythonExe(root), filepath.Join(root, "launch.py"), "validate-installation", backup)
		validation.Dir = root
		configureProcGroup(validation)
		if err := validation.Run(); err != nil {
			return err
		}
		profile, err := os.MkdirTemp("", "kxcz-update-health-")
		if err != nil {
			return err
		}
		defer os.RemoveAll(profile)
		port, err := chooseFreePort("127.0.0.1", 18088)
		if err != nil {
			return err
		}
		cmd, err := startOctopWithHome(root, port, profile)
		if err != nil {
			return err
		}
		defer stopOctop(cmd)
		ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
		defer cancel()
		return waitHealth(ctx, LocaleZH, dashboardURL("127.0.0.1", port), 90*time.Second)
	}
	if err := validate(); err != nil {
		if rollbackErr := runProgramInstaller(installer, target, true); rollbackErr != nil {
			restart = false
			return fmt.Errorf("update validation and rollback failed: %w", rollbackErr)
		}
		return err
	}
	status = "installed"
	_ = os.Remove(filepath.Join(home, "program-updates", "ready.json"))
	return nil
}

func waitForCompanyInstallation(ctx context.Context, home string, waiting func()) (bool, error) {
	if runtime.GOOS != "windows" {
		return false, nil
	}
	deadline, cancel := context.WithTimeout(ctx, 20*time.Minute)
	defer cancel()
	announced := false
	for {
		_, err := os.Stat(filepath.Join(home, "program-updates", "apply.json"))
		if os.IsNotExist(err) {
			return announced, nil
		}
		if err != nil {
			return announced, err
		}
		if !announced {
			waiting()
			announced = true
		}
		select {
		case <-deadline.Done():
			return announced, fmt.Errorf("program update has not finished; complete installation before opening: %w", deadline.Err())
		case <-time.After(200 * time.Millisecond):
		}
	}
}
