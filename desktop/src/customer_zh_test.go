package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestZhCustomerDesktop(t *testing.T) {
	prevURL, prevGeneration := companyAccountURL, companyProfileGeneration
	t.Cleanup(func() { companyAccountURL, companyProfileGeneration = prevURL, prevGeneration })
	for _, tc := range []struct {
		name, authority, generation string
		zh                          bool
	}{
		{"generic", "", "", false},
		{"generation alone", "", "v2", false},
		{"legacy customer", "https://example.invalid", "", false},
		{"other profile", "https://example.invalid", "v3", false},
		{"v2 customer", "https://example.invalid", "v2", true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			companyAccountURL, companyProfileGeneration = tc.authority, tc.generation
			home := t.TempDir()
			t.Setenv("HOME", home)
			t.Setenv("USERPROFILE", home)
			t.Setenv("OCTOP_HOME", filepath.Join(home, "isolated"))
			if !strings.HasPrefix(settingsPath(), home+string(os.PathSeparator)) {
				t.Fatal("settings path left test home")
			}
			if err := os.MkdirAll(octopHome(), 0755); err != nil {
				t.Fatal(err)
			}
			old := `{"locale":"en","autostart":true,"port":9088}`
			if err := os.WriteFile(settingsPath(), []byte(old), 0600); err != nil {
				t.Fatal(err)
			}
			s := loadSettings()
			if contents, err := os.ReadFile(settingsPath()); err != nil || string(contents) != old {
				t.Fatalf("reading old preferences rewrote them: %v", err)
			}
			expected, shell, settings := LocaleEN, "/", "/?settings=1"
			if tc.zh {
				expected, shell, settings = LocaleZH, "/?customerZh=1", "/?settings=1&customerZh=1"
			}
			if s.Locale != expected || !s.Autostart || s.Port != 9088 {
				t.Fatalf("loaded %+v", s)
			}
			if desktopShellURL(false) != shell || desktopShellURL(true) != settings {
				t.Fatal("wrong shell selection")
			}
			store := settingsStore{cur: s}
			s.Locale = LocaleEN
			s.PreventSleep = true
			if err := store.save(s); err != nil {
				t.Fatal(err)
			}
			if store.get().Locale != expected || loadSettings().Locale != expected || !loadSettings().PreventSleep {
				t.Fatal("saving another preference changed the language policy")
			}
			if strings.Contains(desktopText(LocaleEN, copyStatusReady), "已就绪") != tc.zh {
				t.Fatal("wrong status text")
			}
			if strings.Contains(desktopText(Locale(""), copyStatusReady), "已就绪") != tc.zh {
				t.Fatal("wrong fallback")
			}
			if strings.Contains(formatHealthWaitError(LocaleEN, "http://localhost", time.Minute, nil, 503).Error(), "1 分钟") != tc.zh {
				t.Fatal("wrong timeout text")
			}
			if tc.zh {
				for key := range desktopCopy[LocaleEN] {
					if desktopCopy[LocaleZH][key] == "" {
						t.Fatalf("missing Chinese copy: %s", key)
					}
				}
			}
		})
	}
}
