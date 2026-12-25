package main

import (
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestCompanyAccountProfileIsSeparateAndPinsOnlineAuthority(t *testing.T) {
	previous := companyAccountURL
	t.Cleanup(func() { companyAccountURL = previous })
	companyAccountURL = ""
	profile := t.TempDir()
	if got := companyAccountHome(profile); got != filepath.Join(profile, ".kxcz") {
		t.Fatalf("local build home changed: %s", got)
	}
	if got := companyAccountEnv(map[string]string{}); len(got) != 0 {
		t.Fatal("local build enabled licensing")
	}
	companyAccountURL = "https://csgj.uf-tree.com"
	if got := companyAccountHome(profile); got != filepath.Join(profile, ".kxcz", "customer-client") {
		t.Fatalf("customer build reused legacy data: %s", got)
	}
	env := companyAccountEnv(map[string]string{"OCTOP_COMPANY_AUTH_MODE": "local"})
	if env["OCTOP_COMPANY_AUTH_MODE"] != "client" || env["OCTOP_COMPANY_AUTH_URL"] != companyAccountURL || env["OCTOP_BIND_HOST"] != "127.0.0.1" {
		t.Fatalf("customer authorization profile not pinned: %v", env)
	}
}

func TestCustomerDesktopDoesNotReuseInstalledLocalOctop(t *testing.T) {
	previous := companyAccountURL
	t.Cleanup(func() { companyAccountURL = previous })
	companyAccountURL = "https://csgj.uf-tree.com"
	for _, tc := range []struct {
		mode, url string
		want      bool
	}{
		{"", "", false},
		{"client", "https://other.example", false},
		{"authority", companyAccountURL, false},
		{"client", companyAccountURL, true},
	} {
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			fmt.Fprintf(w, `{"ok":true,"users_loaded":1,"agents_running":0,"company_auth_mode":%q,"company_auth_url":%q,"desktop_profile_id":%q}`, tc.mode, tc.url, desktopProfileID(octopHome()))
		}))
		if got := octopAlreadyRunning(srv.URL); got != tc.want {
			t.Errorf("mode %q: got %v want %v", tc.mode, got, tc.want)
		}
		srv.Close()
	}
}

func TestCustomerDesktopRejectsAnotherProfileAtSameAuthority(t *testing.T) {
	previous := companyAccountURL
	t.Cleanup(func() { companyAccountURL = previous })
	companyAccountURL = "https://csgj.uf-tree.com"
	t.Setenv("OCTOP_HOME", t.TempDir())
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		fmt.Fprintf(w, `{"ok":true,"users_loaded":1,"agents_running":0,"company_auth_mode":"client","company_auth_url":%q,"desktop_profile_id":"another-profile"}`, companyAccountURL)
	}))
	defer srv.Close()
	if octopAlreadyRunning(srv.URL) {
		t.Fatal("customer desktop attached to another profile at the same authority")
	}
}

func TestNewAccountGenerationIgnoresLegacyProfile(t *testing.T) {
	prevURL, prevGen := companyAccountURL, companyProfileGeneration
	t.Cleanup(func() { companyAccountURL, companyProfileGeneration = prevURL, prevGen })
	profile := t.TempDir()
	t.Setenv("USERPROFILE", profile)
	t.Setenv("HOME", profile)
	legacy := filepath.Join(profile, ".kxcz", "customer-client")
	t.Setenv("OCTOP_HOME", legacy)
	if err := os.MkdirAll(legacy, 0700); err != nil {
		t.Fatal(err)
	}
	old := filepath.Join(legacy, "kxcz.db")
	if err := os.WriteFile(old, []byte("archive"), 0600); err != nil {
		t.Fatal(err)
	}
	companyAccountURL, companyProfileGeneration = "https://authority.invalid", "v2"
	if got := octopHome(); got != filepath.Join(profile, ".kxcz", "customer-client-v2") {
		t.Fatalf("legacy home selected: %s", got)
	}
	if companyAccountEnv(map[string]string{})["OCTOP_COMPANY_PROFILE"] != "v2" {
		t.Fatal("missing workspace separation")
	}
	if data, err := os.ReadFile(old); err != nil || string(data) != "archive" {
		t.Fatal("legacy database changed")
	}
	companyProfileGeneration = ""
	if octopHome() != legacy {
		t.Fatal("legacy builds still need the existing profile")
	}
	companyAccountURL, companyProfileGeneration = "", "v2"
	if octopHome() != legacy || freshCompanyProfile() {
		t.Fatal("local developer override ignored")
	}
}
