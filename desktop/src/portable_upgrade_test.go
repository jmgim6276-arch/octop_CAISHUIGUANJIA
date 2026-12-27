package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestPortableVersionPrefersNewestPackageMetadata(t *testing.T) {
	for _, test := range []struct {
		versions       []string
		fromFile, want string
	}{
		{[]string{"0.9.29", "0.9.32"}, "0.9.28", "0.9.32"},
		{[]string{"1.0.2b4", "1.0.2b5"}, "1.0.2b3", "1.0.2b5"},
		{[]string{"1.0.2b9", "1.0.2b10", "1.0.2b4"}, "1.0.2b3", "1.0.2b10"},
	} {
		t.Run(test.want, func(t *testing.T) {
			root := t.TempDir()
			for _, version := range test.versions {
				path := filepath.Join(root, "packages", "octop-"+version+".dist-info", "METADATA")
				if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
					t.Fatal(err)
				}
				if err := os.WriteFile(path, []byte("Version: "+version+"\n"), 0o644); err != nil {
					t.Fatal(err)
				}
			}
			if err := os.WriteFile(filepath.Join(root, "VERSION.txt"), []byte("octop_version="+test.fromFile+"\n"), 0o644); err != nil {
				t.Fatal(err)
			}
			if got := portableVersion(root); got != test.want {
				t.Fatalf("portable version = %q, want %q", got, test.want)
			}
		})
	}
}

func TestDesktopSQLitePathUsesConfiguredRelativePath(t *testing.T) {
	home := t.TempDir()
	config := `{"database":{"driver":"sqlite","sqlite_path":"state/control.db"}}`
	if err := os.WriteFile(filepath.Join(home, "config.json"), []byte(config), 0o600); err != nil {
		t.Fatal(err)
	}

	path, isSQLite, err := desktopSQLitePath(home)
	if err != nil {
		t.Fatal(err)
	}
	if !isSQLite {
		t.Fatal("configured SQLite database was not detected")
	}
	want := filepath.Join(home, "state", "control.db")
	if path != want {
		t.Fatalf("SQLite path = %q, want %q", path, want)
	}
}

func TestDesktopSQLitePathSkipsPostgreSQL(t *testing.T) {
	home := t.TempDir()
	config := `{"database":{"driver":"postgresql"}}`
	if err := os.WriteFile(filepath.Join(home, "config.json"), []byte(config), 0o600); err != nil {
		t.Fatal(err)
	}

	path, isSQLite, err := desktopSQLitePath(home)
	if err != nil {
		t.Fatal(err)
	}
	if isSQLite || path != "" {
		t.Fatalf("PostgreSQL resolved as SQLite: path=%q isSQLite=%v", path, isSQLite)
	}
}

func TestDesktopSQLitePathRespectsCompanyGeneration(t *testing.T) {
	prevURL, prevGen := companyAccountURL, companyProfileGeneration
	t.Cleanup(func() { companyAccountURL, companyProfileGeneration = prevURL, prevGen })
	home := t.TempDir()
	if err := os.WriteFile(filepath.Join(home, "config.json"), []byte(
		`{"database":{"driver":"sqlite","sqlite_path":"state/current.db"}}`), 0o600); err != nil {
		t.Fatal(err)
	}
	legacy := filepath.Join(t.TempDir(), "legacy.db")
	current := filepath.Join(home, "state", "current.db")
	for _, tc := range []struct {
		name, url, driver, path, legacyWant string
	}{
		{"absolute", "", "", legacy, legacy},
		{"postgres-url", "postgresql://db.invalid/unused", "", "", ""},
		{"postgres-driver", "", "postgresql", "", ""},
		{"sqlite-override", "postgresql://db.invalid/unused", "sqlite", legacy, legacy},
	} {
		t.Run(tc.name, func(t *testing.T) {
			t.Setenv("OCTOP_DATABASE_URL", tc.url)
			t.Setenv("OCTOP_DATABASE_DRIVER", tc.driver)
			t.Setenv("OCTOP_DATABASE_SQLITE_PATH", tc.path)
			for _, mode := range []struct{ authority, generation, want string }{
				{"https://authority.invalid", "v2", current},
				{"https://authority.invalid", "", tc.legacyWant},
				{"", "v2", tc.legacyWant},
			} {
				companyAccountURL, companyProfileGeneration = mode.authority, mode.generation
				got, sqlite, err := desktopSQLitePath(home)
				if err != nil || got != mode.want || sqlite != (mode.want != "") {
					t.Errorf("company=%v generation=%q path=%q sqlite=%v err=%v; want %q",
						mode.authority != "", mode.generation, got, sqlite, err, mode.want)
				}
			}
		})
	}
}

func TestFreshCompanyUpgradeBacksUpOnlyCurrentDatabase(t *testing.T) {
	prevURL, prevGen, prevBackup := companyAccountURL, companyProfileGeneration, runSQLiteBackup
	t.Cleanup(func() {
		companyAccountURL, companyProfileGeneration, runSQLiteBackup = prevURL, prevGen, prevBackup
	})
	companyAccountURL, companyProfileGeneration = "https://authority.invalid", "v2"
	profile := t.TempDir()
	t.Setenv("USERPROFILE", profile)
	t.Setenv("HOME", profile)
	oldHome := filepath.Join(profile, ".kxcz", "customer-client")
	newHome := filepath.Join(profile, ".kxcz", "customer-client-v2")
	oldDB, newDB := filepath.Join(oldHome, "kxcz.db"), filepath.Join(newHome, "kxcz.db")
	t.Setenv("OCTOP_HOME", oldHome)
	t.Setenv("OCTOP_DATABASE_URL", "")
	t.Setenv("OCTOP_DATABASE_DRIVER", "sqlite")
	t.Setenv("OCTOP_DATABASE_SQLITE_PATH", oldDB)
	for _, path := range []string{oldHome, newHome} {
		if err := os.MkdirAll(path, 0o700); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.WriteFile(oldDB, []byte("archived"), 0o600); err != nil {
		t.Fatal(err)
	}
	var calls int
	runSQLiteBackup = func(_, source, destination string) error {
		calls++
		if source != newDB || filepath.Dir(destination) != filepath.Join(newHome, "backups") {
			t.Errorf("wrong backup boundary: %s -> %s", source, destination)
		}
		data, err := os.ReadFile(source)
		if err != nil {
			return err
		}
		return os.WriteFile(destination, data, 0o600)
	}
	if path, err := backupSQLiteBeforeUpgrade(profile, "1.0.5", "1.0.6"); err != nil || path != "" || calls != 0 {
		t.Errorf("empty v2 profile must not copy an older profile: %q calls=%d err=%v", path, calls, err)
	}
	if err := os.WriteFile(newDB, []byte("current"), 0o600); err != nil {
		t.Fatal(err)
	}
	backup, err := backupSQLiteBeforeUpgrade(profile, "1.0.6", "1.0.7")
	if err != nil || calls != 1 {
		t.Fatalf("expected one v2 backup: calls=%d err=%v", calls, err)
	}
	for path, want := range map[string]string{oldDB: "archived", newDB: "current", backup: "current"} {
		if data, err := os.ReadFile(path); err != nil || string(data) != want {
			t.Errorf("unexpected backup content at %s: %v", path, err)
		}
	}
}
