package main

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestStartupWindowKeepsLatestMessageAndDoesNotLoseUpdatesWhileOpening(t *testing.T) {
	window := &startupWindow{}
	var seen string
	window.post(func() { seen += "checking " })
	window.post(func() {
		seen += "starting "
		window.post(func() { seen += "ready " })
	})
	if seen != "" {
		t.Fatalf("premature WebView access: %s", seen)
	}
	window.open()
	window.post(func() { seen += "connected" })
	window.open()
	if seen != "starting ready connected" {
		t.Fatalf("incorrect WebView dispatch: %s", seen)
	}
}

func TestBackendCanStartAndStopBeforeWebViewIsReady(t *testing.T) {
	home, _ := lifecycleRuntime(t)
	api := &App{
		store: &settingsStore{cur: defaultSettings()},
		shell: &startupWindow{},
	}
	t.Cleanup(func() { _ = api.ServiceShutdown() })
	booted := make(chan struct{})
	go func() { api.boot(); close(booted) }()
	select {
	case <-booted:
	case <-time.After(10 * time.Second):
		t.Fatal("backend waited for WebView")
	}
	if _, err := os.Stat(filepath.Join(home, "fixture.pid")); err != nil {
		t.Fatalf("test backend did not run: %v", err)
	}
	port, ok := readDesktopPort()
	if !ok || !octopAlreadyRunning(dashboardURL("127.0.0.1", port)) {
		t.Fatal("backend did not become ready")
	}
	_ = api.ServiceShutdown()
	api.shell.open()
	if _, ok := readDesktopPort(); ok || octopAlreadyRunning(dashboardURL("127.0.0.1", port)) {
		t.Fatal("WebView shutdown left a running backend or stale port")
	}
}
