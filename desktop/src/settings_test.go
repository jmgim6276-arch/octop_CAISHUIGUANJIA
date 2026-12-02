package main

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

func TestLoadSettingsLocale(t *testing.T) {
	for _, tc := range []struct {
		name   string
		config string
		want   Locale
	}{
		{name: "new installation", want: LocaleZH},
		{name: "legacy settings without language", config: `{"preventSleepMac":true}`, want: LocaleZH},
		{name: "saved Chinese", config: `{"locale":"zh"}`, want: LocaleZH},
		{name: "saved English", config: `{"locale":"en"}`, want: LocaleEN},
		{name: "empty language", config: `{"locale":""}`, want: LocaleZH},
		{name: "unsupported language", config: `{"locale":"unknown"}`, want: LocaleZH},
		{name: "malformed settings", config: `{`, want: LocaleZH},
	} {
		t.Run(tc.name, func(t *testing.T) {
			t.Setenv("OCTOP_HOME", t.TempDir())
			path := settingsPath()
			if tc.config != "" {
				if err := os.WriteFile(path, []byte(tc.config), 0o644); err != nil {
					t.Fatal(err)
				}
			}
			if got := loadSettings().Locale; got != tc.want {
				t.Fatalf("loaded locale %q; want %q", got, tc.want)
			}
			data, err := os.ReadFile(path)
			if tc.config == "" {
				if !os.IsNotExist(err) {
					t.Fatalf("loading defaults should not create a settings file: %v", err)
				}
			} else if err != nil || !bytes.Equal(data, []byte(tc.config)) {
				t.Fatalf("loading settings changed the user's saved file: %v", err)
			}
		})
	}
}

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
