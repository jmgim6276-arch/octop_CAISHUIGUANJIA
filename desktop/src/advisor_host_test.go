package main

import (
	"context"
	"encoding/hex"
	"errors"
	"os"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"testing"
	"time"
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
	hwnd, err := (&App{}).awaitAdvisorWindow(context.Background())
	if err != nil || hwnd != 0 {
		t.Fatalf("headless window: %d %v", hwnd, err)
	}
	empty := newAdvisorHost(hwnd, "http://127.0.0.1:8080/")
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

func TestAdvisorWindowStopsWaiting(t *testing.T) {
	for _, tc := range []struct {
		name string
		want error
	}{
		{"shutdown", context.Canceled},
		{"timeout", context.DeadlineExceeded},
	} {
		t.Run(tc.name, func(t *testing.T) {
			api := &App{advisorReady: make(chan uintptr, 1)}
			ctx := api.startupContext()
			if tc.want == context.DeadlineExceeded {
				var cancel context.CancelFunc
				ctx, cancel = context.WithTimeout(ctx, 10*time.Millisecond)
				defer cancel()
			}
			done := make(chan error, 1)
			go func() {
				_, err := api.awaitAdvisorWindow(ctx)
				done <- err
			}()
			if tc.want == context.Canceled {
				_ = api.ServiceShutdown()
			}
			select {
			case err := <-done:
				if !errors.Is(err, tc.want) {
					t.Fatalf("window wait: %v", err)
				}
			case <-time.After(time.Second):
				t.Fatal("window wait did not stop")
			}
			select {
			case api.advisorReady <- 123:
			default:
				t.Fatal("late runtime-ready signal blocked the UI")
			}
		})
	}
	api := &App{advisorReady: make(chan uintptr, 1)}
	api.advisorReady <- 0
	if _, err := api.awaitAdvisorWindow(context.Background()); err == nil {
		t.Fatal("runtime-ready without a main window must not start a hostless backend")
	}
}

func TestAdvisorWindowReadyBeforeOwnedBackendLaunch(t *testing.T) {
	if runtime.GOOS != "windows" {
		t.Skip("Windows desktop")
	}
	_, port := lifecycleRuntime(t)
	t.Setenv("KXCZ_TEST_REFUSE_BIND", strconv.Itoa(port))
	api := &App{
		store: &settingsStore{cur: defaultSettings()},
		shell: &startupWindow{}, advisorReady: make(chan uintptr, 1),
	}
	t.Cleanup(func() { _ = api.ServiceShutdown() })
	booted := make(chan struct{})
	go func() { api.boot(); close(booted) }()
	select {
	case <-booted:
		t.Fatal("owned backend launched without runtime-ready")
	case <-time.After(100 * time.Millisecond):
	}
	api.mu.Lock()
	started := api.cmd != nil
	api.mu.Unlock()
	if started {
		t.Fatal("backend environment fixed before main window was ready")
	}
	api.advisorReady <- 0xabcd
	select {
	case <-booted:
	case <-time.After(10 * time.Second):
		t.Fatal("backend did not start after a single runtime-ready signal")
	}
	actual, ok := readDesktopPort()
	host := api.advisor
	if !ok || actual == port || host.hwnd != 0xabcd || host.key == "" ||
		host.origin != strings.TrimSuffix(dashboardURL("127.0.0.1", actual), "/") || api.cmd == nil ||
		!slices.Contains(api.cmd.Env, "KXCZ_ADVISOR_HOST_HWND=43981") ||
		!slices.Contains(api.cmd.Env, "KXCZ_ADVISOR_HOST_KEY="+host.key) {
		t.Fatal("owned backend missing matching host after port retry")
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
