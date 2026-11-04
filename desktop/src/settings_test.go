package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestFreshSettingsUseCompanyHome(t *testing.T) {
	t.Setenv("OCTOP_HOME", "")
	home, err := os.UserHomeDir()
	if err != nil {
		t.Fatal(err)
	}
	if got := octopHome(); got != filepath.Join(home, ".kxcz") {
		t.Fatalf("unexpected home %s", got)
	}
}

func TestLoadSettingsMigratesLegacyPreventSleepMac(t *testing.T) {
	temp := t.TempDir()
	t.Setenv("OCTOP_HOME", temp)
	if err := os.WriteFile(
		filepath.Join(temp, "desktop-settings.json"),
		[]byte(`{"preventSleepMac":true}`),
		0o644,
	); err != nil {
		t.Fatal(err)
	}

	if !loadSettings().PreventSleep {
		t.Fatal("legacy preventSleepMac should migrate to preventSleep")
	}
}
