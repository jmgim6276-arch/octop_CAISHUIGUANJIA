package main

import (
	"encoding/hex"
	"os"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"testing"
)

func TestAdvisorHostEnvNeverTrustsInheritedWindow(t *testing.T) {
	base := []string{
		"PATH=fixture",
		"KXCZ_ADVISOR_HOST_PID=999",
		"kxcz_advisor_host_pid=998",
		"Kxcz_Advisor_Host_Hwnd=321",
		"KXCZ_ADVISOR_HOST_HWND=123",
		"kxcz_advisor_host_Key=stale",
		"KXCZ_ADVISOR_HOST_HWND_OTHER=keep",
	}
	want := []string{base[0], base[6]}
	empty := (&App{}).advisorFor("http://127.0.0.1:8080/")
	if got := empty.environment(base); !slices.Equal(got, want) {
		t.Fatalf("headless environment = %q", got)
	}
	host := newAdvisorHost(0xabcd, "http://127.0.0.1:8080/")
	want = append(want, "KXCZ_ADVISOR_HOST_PID="+strconv.Itoa(os.Getpid()),
		"KXCZ_ADVISOR_HOST_HWND=43981", "KXCZ_ADVISOR_HOST_KEY="+host.key)
	if got := host.environment(base); !slices.Equal(got, want) {
		t.Fatal("launch did not replace inherited host metadata")
	}
}

func TestAdvisorHostRequiresOwnedWindowAndLoopbackOrigin(t *testing.T) {
	for _, base := range []string{"https://example.org:8088/", "http://localhost.example.org:8088/",
		"http://localhost/", "http://127.0.0.1:8088/api/", "http://example.org@localhost:8088/"} {
		if newAdvisorHost(123, base) != (advisorHost{}) {
			t.Errorf("host created for %q", base)
		}
	}
	for _, base := range []string{"http://127.0.0.1:8088/", "http://localhost:8088/", "http://[::1]:8088/"} {
		host := newAdvisorHost(123, base)
		buf, err := hex.DecodeString(host.key)
		if err != nil || len(buf) != 32 || host.origin != strings.TrimSuffix(base, "/") ||
			host.key == newAdvisorHost(123, base).key || newAdvisorHost(0, base) != (advisorHost{}) {
			t.Errorf("invalid window capability for %q", base)
		}
	}
}

func TestAdvisorHostOnlyForOwnedDesktopBackend(t *testing.T) {
	if runtime.GOOS != "windows" {
		t.Skip("Windows desktop")
	}
	home, port := lifecycleRuntime(t)
	t.Setenv("kxcz_advisor_host_pid", "1")
	t.Setenv("KXCZ_ADVISOR_HOST_HWND", "2")
	t.Setenv("kxcz_advisor_host_key", "old")
	host := newAdvisorHost(0xabcd, dashboardURL("127.0.0.1", port))
	backend, err := startBackend(portableDir(), port, home, nil, host)
	if err != nil {
		t.Fatal(err)
	}
	stopOctop(backend)
	if !slices.Contains(backend.Env, "KXCZ_ADVISOR_HOST_PID="+strconv.Itoa(os.Getpid())) ||
		!slices.Contains(backend.Env, "KXCZ_ADVISOR_HOST_KEY="+host.key) ||
		!slices.Contains(backend.Env, "KXCZ_ADVISOR_HOST_HWND=43981") {
		t.Fatal("owned backend is missing its desktop host")
	}

	probe, err := startOctopWithHome(portableDir(), port, t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	stopOctop(probe)
	for _, variable := range probe.Env {
		if strings.HasPrefix(strings.ToUpper(variable), "KXCZ_ADVISOR_HOST_") {
			t.Fatal("candidate health probe inherited a desktop host")
		}
	}
}
