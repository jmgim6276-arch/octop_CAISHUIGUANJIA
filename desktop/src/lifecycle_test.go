package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/wailsapp/wails/v3/pkg/application"
)

const lifecycleFixture = "KXCZ_DESKTOP_LIFECYCLE_FIXTURE"

// The copied test executable stands in for the bundled Python process. It
// exercises the actual start/stop and framework fatal paths without a GUI or
// access to an installed Octop instance.
func TestMain(m *testing.M) {
	switch os.Getenv(lifecycleFixture) {
	case "backend", "descendant":
		mode := os.Getenv(lifecycleFixture)
		address, pidFile := "127.0.0.1:"+os.Getenv("OCTOP_PORT"), "fixture.pid"
		if mode == "descendant" {
			address, pidFile = "127.0.0.1:0", "fixture-child.pid"
		}
		if mode == "backend" && os.Getenv("KXCZ_TEST_REFUSE_BIND") == os.Getenv("OCTOP_PORT") {
			fmt.Fprintln(os.Stderr, "[WinError 10048] error while attempting to bind on address")
			os.Exit(1)
		}
		listener, err := net.Listen("tcp", address)
		if err != nil {
			panic(err)
		}
		if err := os.WriteFile(filepath.Join(octopHome(), pidFile), []byte(strconv.Itoa(os.Getpid())), 0o600); err != nil {
			panic(err)
		}
		if mode == "descendant" {
			if err := os.WriteFile(filepath.Join(octopHome(), "fixture-child-url"), []byte("http://"+listener.Addr().String()), 0o600); err != nil {
				panic(err)
			}
		} else if os.Getenv("KXCZ_DESKTOP_FIXTURE_CHILD") == "1" {
			executable, err := os.Executable()
			if err != nil {
				panic(err)
			}
			child := exec.Command(executable)
			child.Env = overlayEnv(os.Environ(), map[string]string{lifecycleFixture: "descendant"})
			configureProcGroup(child)
			if err := child.Start(); err != nil {
				panic(err)
			}
			deadline := time.Now().Add(5 * time.Second)
			for {
				if _, err := os.Stat(filepath.Join(octopHome(), "fixture-child-url")); err == nil {
					break
				}
				if time.Now().After(deadline) {
					panic("fixture descendant did not start")
				}
				time.Sleep(10 * time.Millisecond)
			}
		}
		_ = http.Serve(listener, http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			if os.Getenv("KXCZ_DESKTOP_FIXTURE_WAIT") == "1" {
				_ = os.WriteFile(filepath.Join(octopHome(), "fixture.waiting"), nil, 0o600)
				select {}
			}
			_, _ = io.WriteString(w, `{"ok":true,"users_loaded":1,"agents_running":0}`)
		}))
		os.Exit(0)
	case "fatal", "abrupt":
		mode := os.Getenv(lifecycleFixture)
		if mode == "abrupt" {
			_ = os.Setenv("KXCZ_DESKTOP_FIXTURE_CHILD", "1")
		}
		_ = os.Setenv(lifecycleFixture, "backend")
		api := &App{store: &settingsStore{cur: defaultSettings()}, sleep: &sleepGuard{}}
		api.app = application.New(desktopOptions(api))
		api.boot()
		if mode == "abrupt" {
			fmt.Fprintln(os.Stderr, "lifecycle fixture abrupt")
			os.Exit(1)
		}
		application.Fatal("lifecycle fixture fatal")
	}
	os.Exit(m.Run())
}

func lifecycleRuntime(t *testing.T) (string, int) {
	t.Helper()
	home := t.TempDir()
	t.Setenv("OCTOP_HOME", home)
	t.Setenv("OCTOP_DESKTOP_URL", "")
	t.Setenv("OCTOP_DESKTOP_PORTABLE_ZIP", "")
	t.Setenv("OCTOP_BIND_HOST", "127.0.0.1")
	t.Setenv(lifecycleFixture, "backend")
	t.Setenv("KXCZ_DESKTOP_FIXTURE_WAIT", "")
	t.Setenv("KXCZ_DESKTOP_FIXTURE_CHILD", "")
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	port := listener.Addr().(*net.TCPAddr).Port
	_ = listener.Close()
	t.Setenv("OCTOP_PORT", strconv.Itoa(port))
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(executable)
	if err != nil {
		t.Fatal(err)
	}
	root := portableDir()
	python := pythonExe(root)
	if err := os.MkdirAll(filepath.Dir(python), 0o755); err != nil {
		t.Fatal(err)
	}
	for name, contents := range map[string][]byte{
		python: data, filepath.Join(root, "launch.py"): nil,
		filepath.Join(root, "VERSION.txt"): []byte("octop_version=99.0.0\n"),
	} {
		if err := os.WriteFile(name, contents, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	if runtime.GOOS == "windows" && python == filepath.Join(home, "portable", "runtime", "python.exe") {
		// Cleanup is LIFO: release the job and reap both fixtures first.
		t.Cleanup(func() { removeFixtureImage(t, python) })
	}
	t.Cleanup(func() {
		for _, name := range []string{"fixture.pid", "fixture-child.pid"} {
			data, err := os.ReadFile(filepath.Join(home, name))
			if err != nil {
				continue
			}
			pid, err := strconv.Atoi(string(data))
			if err != nil {
				t.Error(err)
				return
			}
			// Only the PID written by this test's private copied executable.
			if process, err := os.FindProcess(pid); err == nil {
				_ = process.Kill()
				_, _ = process.Wait()
			}
		}
	})
	return home, port
}

// A Windows volume can still report a non-empty directory just after
// unlinking the fixture executable. Retry only this private image and its
// immediate directory. TempDir still checks and removes the rest of the tree.
func removeFixtureImage(t *testing.T, python string) {
	t.Helper()
	start := time.Now()
	for _, path := range []string{python, filepath.Dir(python)} {
		for attempt := 0; ; attempt++ {
			err := os.Remove(path)
			if err == nil || os.IsNotExist(err) {
				if attempt > 0 {
					t.Logf("fixture %s released after %d retries in %s", filepath.Base(path), attempt, time.Since(start))
				}
				break
			}
			if attempt == 0 {
				entries, readErr := os.ReadDir(filepath.Dir(python))
				t.Logf("fixture unlink: %v; runtime entries=%d read=%v", err, len(entries), readErr)
			}
			if time.Since(start) >= 5*time.Second {
				t.Errorf("fixture cleanup: %v", err)
				return
			}
			time.Sleep(50 * time.Millisecond)
		}
	}
}

func TestBootAfterShutdownDoesNotStartBackend(t *testing.T) {
	home, _ := lifecycleRuntime(t)
	api := &App{store: &settingsStore{cur: defaultSettings()}, sleep: &sleepGuard{}}
	t.Cleanup(func() { _ = api.ServiceShutdown() })
	_ = api.ServiceShutdown()
	api.boot()
	if _, err := os.Stat(filepath.Join(home, "fixture.pid")); !os.IsNotExist(err) {
		t.Fatal("backend started after desktop shutdown")
	}
}

func TestShutdownInterruptsPendingBackendHealth(t *testing.T) {
	home, _ := lifecycleRuntime(t)
	t.Setenv("KXCZ_DESKTOP_FIXTURE_WAIT", "1")
	api := &App{store: &settingsStore{cur: defaultSettings()}, sleep: &sleepGuard{}}
	t.Cleanup(func() { _ = api.ServiceShutdown() })
	done := make(chan struct{})
	go func() { api.boot(); close(done) }()
	deadline := time.Now().Add(10 * time.Second)
	for {
		if _, err := os.Stat(filepath.Join(home, "fixture.waiting")); err == nil {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("fixture did not reach backend health request")
		}
		time.Sleep(10 * time.Millisecond)
	}
	_ = api.ServiceShutdown()
	select {
	case <-done:
	case <-time.After(time.Second):
		t.Fatal("desktop boot continued polling after shutdown")
	}
	if _, err := os.Stat(desktopPortPath()); !os.IsNotExist(err) {
		t.Fatal("shutdown left a stale ready-port marker")
	}
}

func TestFrameworkFatalStopsOwnedBackend(t *testing.T) {
	assertDesktopExitStopsBackend(t, "fatal")
}

func TestAbruptDesktopExitStopsOwnedBackend(t *testing.T) {
	if runtime.GOOS != "windows" {
		t.Skip("Windows owns the backend job across abrupt process termination")
	}
	assertDesktopExitStopsBackend(t, "abrupt")
}

func assertDesktopExitStopsBackend(t *testing.T, mode string) {
	t.Helper()
	home, port := lifecycleRuntime(t)
	executable, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, executable)
	cmd.Env = overlayEnv(os.Environ(), map[string]string{lifecycleFixture: mode})
	output, err := cmd.CombinedOutput()
	if err == nil || cmd.ProcessState.ExitCode() != 1 {
		t.Fatalf("expected framework fatal exit 1: %v\n%s", err, output)
	}
	if !strings.Contains(string(output), "lifecycle fixture "+mode) {
		t.Fatalf("helper exited before the intended fatal path\n%s", output)
	}
	if _, err := os.Stat(filepath.Join(home, "fixture.pid")); err != nil {
		t.Fatalf("fixture never started its owned backend: %v\n%s", err, output)
	}
	bases := []string{fmt.Sprintf("http://127.0.0.1:%d", port)}
	if mode == "abrupt" {
		childURL, err := os.ReadFile(filepath.Join(home, "fixture-child-url"))
		if err != nil {
			t.Fatalf("fixture never started its descendant: %v\n%s", err, output)
		}
		bases = append(bases, string(childURL))
	}
	for _, base := range bases {
		assertBackendStopped(t, base, output)
	}
}

func assertBackendStopped(t *testing.T, base string, output []byte) {
	t.Helper()
	client := &http.Client{Timeout: 200 * time.Millisecond}
	deadline := time.Now().Add(2 * time.Second)
	for {
		response, err := client.Get(base + "/api/health")
		if err != nil {
			if !os.IsTimeout(err) {
				return
			}
		} else {
			_ = response.Body.Close()
		}
		if time.Now().After(deadline) {
			t.Fatalf("owned backend survived desktop exit (%s)\n%s", base, output)
		}
		time.Sleep(20 * time.Millisecond)
	}
}

func TestRecoverableFrameworkErrorKeepsBackendAndShutdownReapsIt(t *testing.T) {
	_, port := lifecycleRuntime(t)
	api := &App{store: &settingsStore{cur: defaultSettings()}, sleep: &sleepGuard{}}
	t.Cleanup(func() { _ = api.ServiceShutdown() })
	api.boot()
	cmd := api.cmd
	desktopOptions(api).ErrorHandler(errors.New("recoverable fixture error"))
	if !octopAlreadyRunning(fmt.Sprintf("http://127.0.0.1:%d", port)) {
		t.Fatal("recoverable error stopped the owned backend")
	}
	_ = api.ServiceShutdown()
	_ = api.ServiceShutdown()
	if cmd == nil || cmd.ProcessState == nil || !cmd.ProcessState.Exited() {
		t.Fatal("shutdown returned without reaping the owned process")
	}
	if _, err := os.Stat(desktopPortPath()); !os.IsNotExist(err) {
		t.Fatal("shutdown left the owned ready-port marker")
	}
}

func TestShutdownKeepsExternalServerAndItsPortMarker(t *testing.T) {
	t.Setenv("OCTOP_HOME", t.TempDir())
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		_, _ = io.WriteString(w, `{"ok":true,"users_loaded":1,"agents_running":0}`)
	}))
	t.Cleanup(srv.Close)
	t.Setenv("OCTOP_DESKTOP_URL", srv.URL)
	if err := writeDesktopPort(12345); err != nil {
		t.Fatal(err)
	}
	api := &App{store: &settingsStore{cur: defaultSettings()}, sleep: &sleepGuard{}}
	api.boot()
	_ = api.ServiceShutdown()
	if api.cmd != nil || !octopAlreadyRunning(srv.URL) {
		t.Fatal("desktop affected a server it did not start")
	}
	if port, ok := readDesktopPort(); !ok || port != 12345 {
		t.Fatal("desktop cleared a port marker it did not own")
	}
}

func TestWaitHealthCancellationInterruptsStalledResponse(t *testing.T) {
	entered := make(chan struct{})
	srv := httptest.NewServer(http.HandlerFunc(func(_ http.ResponseWriter, r *http.Request) {
		close(entered)
		<-r.Context().Done()
	}))
	t.Cleanup(srv.Close)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan error, 1)
	go func() { done <- waitHealth(ctx, LocaleZH, srv.URL, time.Minute) }()
	select {
	case <-entered:
	case <-time.After(time.Second):
		t.Fatal("health request never reached the fixture")
	}
	cancel()
	select {
	case err := <-done:
		if err == nil {
			t.Fatal("cancelled health wait reported success")
		}
	case <-time.After(time.Second):
		t.Fatal("health wait ignored cancellation until the long request timeout")
	}
}
