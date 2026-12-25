package main

import (
	"context"
	"embed"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"sync"
	"time"

	"github.com/wailsapp/wails/v3/pkg/application"
	"github.com/wailsapp/wails/v3/pkg/events"
)

//go:embed assets/*
var assets embed.FS

const trayDoubleClick = 400 * time.Millisecond

// App is the Wails service bound to the shell UI.
type App struct {
	app            *application.App
	window         *application.WebviewWindow
	settingsWindow *application.WebviewWindow
	store          *settingsStore
	sleep          *sleepGuard
	cmd            *exec.Cmd
	mu             sync.Mutex
	quitting       bool
	bootCtx        context.Context
	cancelBoot     context.CancelFunc
	shell          *startupWindow
	shutdownOnce   sync.Once

	trayClickMu    sync.Mutex
	lastTrayClick  time.Time
	trayClickTimer *time.Timer
	drops          dropServer
	ownsListenPort bool
	advisor        advisorHost
	advisorReady   chan uintptr
}

func (a *App) ServiceName() string { return "desktop" }

func (a *App) ServiceStartup(context.Context, application.ServiceOptions) error { return nil }

func (a *App) ServiceShutdown() error {
	a.shutdownOnce.Do(func() {
		a.mu.Lock()
		a.quitting = true
		if a.cancelBoot != nil {
			a.cancelBoot()
		}
		cmd := a.cmd
		a.cmd = nil
		a.advisor = advisorHost{}
		ownsPort := a.ownsListenPort
		a.ownsListenPort = false
		a.mu.Unlock()
		if a.sleep != nil {
			a.sleep.stop()
		}
		stopOctop(cmd)
		if ownsPort {
			clearDesktopPort()
		}
	})
	return nil
}

func (a *App) startupContext() context.Context {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.quitting {
		return nil
	}
	if a.bootCtx == nil {
		a.bootCtx, a.cancelBoot = context.WithCancel(context.Background())
	}
	return a.bootCtx
}

func (a *App) isQuitting() bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.quitting
}

func (a *App) handleFrameworkError(err error) {
	var fatal *application.FatalError
	if errors.As(err, &fatal) {
		// Wails calls os.Exit after this handler, bypassing service defers.
		_ = a.ServiceShutdown()
	}
	log.Printf("desktop: %v", err)
}

func (a *App) GetSettings() Settings {
	return a.store.get()
}

func (a *App) GetSettingsStatus() (Settings, error) {
	s := a.store.get()
	if a.app == nil {
		return s, nil
	}
	status, err := a.app.Autostart.Status()
	if err != nil {
		return s, fmt.Errorf("read autostart status: %w", err)
	}
	if s.Autostart != status.Enabled {
		s.Autostart = status.Enabled
		if err := a.store.save(s); err != nil {
			return s, err
		}
	}
	return s, nil
}

func (a *App) SaveSettings(next Settings) (Settings, error) {
	cur, err := a.GetSettingsStatus()
	if err != nil {
		return cur, err
	}
	autostart, err := a.setAutostart(next.Autostart)
	if err != nil {
		return cur, err
	}
	if err := a.sleep.set(next.PreventSleep); err != nil {
		if _, rollbackErr := a.setAutostart(cur.Autostart); rollbackErr != nil {
			log.Printf("rollback autostart after sleep prevention failure: %v", rollbackErr)
		}
		return cur, err
	}
	next.Autostart = autostart
	if err := a.store.save(next); err != nil {
		return cur, err
	}
	saved := a.store.get()
	a.applyDashboardPrefs(saved)
	return saved, nil
}

func (a *App) ShowMain() {
	a.showWindow()
}

func (a *App) HideSettings() {
	if a.settingsWindow == nil {
		return
	}
	a.settingsWindow.Hide()
}

func (a *App) Quit() {
	a.requestQuit()
}

func (a *App) setAutostart(on bool) (bool, error) {
	if a.app == nil {
		return false, fmt.Errorf("autostart is unavailable before the application starts")
	}
	if on {
		if err := a.app.Autostart.Enable(); err != nil {
			return false, fmt.Errorf("enable autostart: %w", err)
		}
	} else if err := a.app.Autostart.Disable(); err != nil {
		return false, fmt.Errorf("disable autostart: %w", err)
	}
	status, err := a.app.Autostart.Status()
	if err != nil {
		return false, fmt.Errorf("read autostart status: %w", err)
	}
	if status.Enabled != on {
		return status.Enabled, fmt.Errorf("autostart state did not update")
	}
	return status.Enabled, nil
}

func (a *App) applyDashboardPrefs(s Settings) {
	// The v2 dashboard owns its fixed language. Keep any old browser preference intact.
	if freshCompanyProfile() || a.window == nil || a.isQuitting() {
		return
	}
	js := fmt.Sprintf(
		`(function(){try{localStorage.setItem('octop:ui-locale',%s);}catch(e){}})();`,
		jsonString(string(s.Locale)),
	)
	a.window.ExecJS(js)
}

func jsonString(s string) string {
	b, _ := json.Marshal(s)
	return string(b)
}

func (a *App) setStatus(msg string) {
	if a.app == nil {
		return
	}
	a.shell.post(func() {
		if !a.isQuitting() {
			a.app.Event.Emit("desktop:status", msg)
		}
	})
}

func desktopShellURL(settings bool) string {
	if settings {
		if freshCompanyProfile() {
			return "/?settings=1&customerZh=1"
		}
		return "/?settings=1"
	}
	if freshCompanyProfile() {
		return "/?customerZh=1"
	}
	return "/"
}

func (a *App) setBootError(err error, hint string) {
	if freshCompanyProfile() {
		log.Printf("desktop startup: %v", err)
		a.setStatus(hint)
		return
	}
	a.setStatus(err.Error())
}

func (a *App) boot() {
	ctx := a.startupContext()
	if ctx == nil {
		return
	}
	locale := LocaleEN
	if a.store != nil {
		locale = a.store.get().Locale
	}
	if url := os.Getenv("OCTOP_DESKTOP_URL"); url != "" {
		a.setStatus(desktopText(locale, copyStatusConnecting))
		if err := waitHealth(ctx, locale, url, 60*time.Second); err != nil {
			if ctx.Err() == nil {
				a.setStatus(err.Error())
			}
			return
		}
		a.showDashboard(url)
		return
	}
	waited, err := waitForCompanyInstallation(ctx, octopHome(), func() {
		a.setStatus(desktopText(locale, copyStatusUpdatingRuntime))
	})
	if err != nil {
		if ctx.Err() == nil {
			a.setBootError(err, "等待更新未能完成。请确认安装已结束，再重新启动财税管家。")
		}
		return
	}
	if waited {
		// The owning helper starts the verified/restored app. This waiting
		// shortcut must not race it by opening another backend on the same DB.
		a.shell.post(a.requestQuit)
		return
	}
	a.setStatus(desktopText(locale, copyStatusCheckingRuntime))
	if err := ensurePortable(locale, a.setStatus); err != nil {
		a.setBootError(err, "运行环境未能准备完成，请重新运行安装程序。")
		return
	}
	root := desktopRuntimeDir()
	a.mu.Lock()
	if a.quitting {
		a.mu.Unlock()
		return
	}
	stopOctop(a.cmd)
	a.cmd = nil
	a.advisor = advisorHost{}
	a.mu.Unlock()
	host, preferred := resolveListen()
	if existing := findRunningDashboard(host, preferred); existing != "" {
		a.setStatus(desktopText(locale, copyStatusUsingExisting))
		if err := waitHealth(ctx, locale, existing, 30*time.Second); err != nil {
			if ctx.Err() == nil {
				a.setStatus(err.Error())
			}
			return
		}
		a.showDashboard(existing)
		return
	}
	// Wait outside a.mu so shutdown can cancel us. Reuse the window across
	// port retries, but issue a fresh capability for each loopback origin.
	hwnd, err := a.awaitAdvisorWindow(ctx)
	if err != nil {
		if ctx.Err() == nil {
			a.setBootError(err, "桌面窗口未能就绪，请从托盘退出财税管家后重新打开。")
		}
		return
	}
	start := preferred
	deadline, cancel := context.WithTimeout(ctx, 2*time.Minute)
	defer cancel()
	var port int
	var base string
	var advisor advisorHost
	for attempt := 1; ; attempt++ {
		port, err = firstFreePort(preferred, func(candidate int) (bool, error) {
			if candidate < start {
				return true, nil
			}
			used, probeErr := listenProbe(host, candidate)
			if probeErr != nil {
				return false, cannotBindError{Host: probeHost(host), Port: candidate, Err: probeErr}
			}
			return used, nil
		})
		if err != nil {
			var busy noFreePortError
			var bind cannotBindError
			switch {
			case errors.As(err, &busy):
				a.setStatus(desktopText(locale, copyErrorNoFreePort, busy.From, busy.To))
			case errors.As(err, &bind):
				if freshCompanyProfile() {
					a.setBootError(err, fmt.Sprintf("无法使用本机端口 %d，请检查端口占用情况后重试。", bind.Port))
				} else {
					a.setStatus(desktopText(locale, copyErrorCannotBind, bind.Host, bind.Port, bind.Err.Error()))
				}
			default:
				a.setBootError(err, "无法分配本机端口，请检查端口占用情况后重试。")
			}
			return
		}
		a.mu.Lock()
		if a.quitting {
			a.mu.Unlock()
			return
		}
		failures := make(chan error, 1)
		base = dashboardURL(host, port)
		advisor = newAdvisorHost(hwnd, base)
		cmd, startErr := startBackend(root, port, octopHome(), failures, advisor)
		a.cmd = cmd
		a.mu.Unlock()
		if startErr != nil {
			a.setBootError(startErr, "服务未能启动，请重新打开财税管家。如仍无法启动，请联系管理员。")
			return
		}
		a.setStatus(desktopText(locale, copyStatusStartingService))
		var bindErr error
		for bindErr == nil && !octopAlreadyRunning(base) {
			select {
			case <-deadline.Done():
				if ctx.Err() == nil {
					a.setStatus(formatHealthWaitError(locale, base, 2*time.Minute, deadline.Err(), 0).Error())
				}
				return
			case bindErr = <-failures:
			case <-time.After(300 * time.Millisecond):
			}
		}
		if bindErr == nil {
			break
		}
		log.Printf("backend port %d attempt %d: %v", port, attempt, bindErr)
		a.mu.Lock()
		if a.cmd == cmd {
			stopOctop(cmd)
			a.cmd = nil
		}
		a.mu.Unlock()
		if attempt >= 3 || deadline.Err() != nil {
			a.setBootError(bindErr, "服务无法连接本机端口，请关闭占用端口的程序后重试。")
			return
		}
		start = port + 1
	}
	a.mu.Lock()
	if a.quitting {
		a.mu.Unlock()
		return
	}
	a.advisor = advisor
	err = writeDesktopPort(port)
	if err == nil {
		a.ownsListenPort = true
	}
	a.mu.Unlock()
	if err != nil {
		log.Printf("desktop port: %v", err)
	}
	a.showDashboard(base)
}

func (a *App) showDashboard(base string) {
	a.shell.post(func() { a.navigateDashboard(base) })
}

func (a *App) navigateDashboard(base string) {
	if a.window == nil || a.isQuitting() {
		return
	}
	a.window.SetURL(base)
	if ctx := a.startupContext(); ctx != nil {
		go a.watchProgramUpdate(ctx)
	}
	a.scheduleDragOverlay()
	s := a.store.get()
	go func() {
		time.Sleep(800 * time.Millisecond)
		a.applyDashboardPrefs(s)
	}()
	a.setStatus(desktopText(s.Locale, copyStatusReady))
}

func (a *App) hideToTray() {
	if a.window == nil {
		return
	}
	a.window.Hide()
}

func (a *App) showWindow() {
	if a.window == nil {
		return
	}
	if a.window.IsMinimised() {
		a.window.UnMinimise()
	}
	a.window.Show()
	a.window.Focus()
}

func (a *App) toggleMainWindow() {
	if a.window == nil {
		return
	}
	if a.window.IsVisible() && !a.window.IsMinimised() {
		a.hideToTray()
		return
	}
	a.showWindow()
}

func (a *App) onTrayLeftClick() {
	a.trayClickMu.Lock()
	defer a.trayClickMu.Unlock()
	if a.trayClickTimer != nil {
		a.trayClickTimer.Stop()
		a.trayClickTimer = nil
	}
	now := time.Now()
	if !a.lastTrayClick.IsZero() && now.Sub(a.lastTrayClick) < trayDoubleClick {
		a.lastTrayClick = time.Time{}
		go a.toggleMainWindow()
		return
	}
	a.lastTrayClick = now
	a.trayClickTimer = time.AfterFunc(trayDoubleClick, func() {
		a.trayClickMu.Lock()
		a.trayClickTimer = nil
		a.trayClickMu.Unlock()
		a.showWindow()
	})
}

func (a *App) installDragOverlay() {
	if a.window == nil || a.isQuitting() {
		return
	}
	a.window.ExecJS(dragOverlayJS())
	a.window.ExecJS(fileDropJS())
}

func (a *App) scheduleDragOverlay() {
	go func() {
		for range 40 {
			time.Sleep(250 * time.Millisecond)
			if a.isQuitting() {
				return
			}
			a.installDragOverlay()
			a.installExternalLinks()
		}
	}()
}

func (a *App) requestQuit() {
	a.mu.Lock()
	a.quitting = true
	if a.cancelBoot != nil {
		a.cancelBoot()
	}
	a.mu.Unlock()
	if a.app != nil {
		a.app.Quit()
	}
}

func desktopOptions(api *App) application.Options {
	return application.Options{
		Name:         "财税管家",
		Description:  "凯旋创智财税管家",
		ErrorHandler: api.handleFrameworkError,
		Services: []application.Service{
			application.NewService(api),
		},
		Assets: application.AssetOptions{
			Handler: application.BundledAssetFileServer(assets),
		},
		Windows: application.WindowsOptions{
			DisableQuitOnLastWindowClosed: true,
		},
		Linux: application.LinuxOptions{
			DisableQuitOnLastWindowClosed: true,
		},
		Mac: application.MacOptions{
			ApplicationShouldTerminateAfterLastWindowClosed: false,
		},
	}
}

func main() {
	if len(os.Args) == 5 && os.Args[1] == "--apply-company-update" {
		parent, err := strconv.Atoi(os.Args[4])
		if err != nil || parent <= 0 {
			os.Exit(1)
		}
		if err := applyCompanyUpdate(os.Args[2], os.Args[3], parent); err != nil {
			os.Exit(1)
		}
		return
	}
	if (len(os.Args) == 2 || len(os.Args) == 3) && os.Args[1] == "--prepare-runtime" {
		if len(os.Args) == 3 {
			_ = os.Setenv("OCTOP_DESKTOP_PORTABLE_ZIP", os.Args[2])
		}
		if err := prepareInstalledRuntime(); err != nil {
			if exe, pathErr := os.Executable(); pathErr == nil {
				_ = os.WriteFile(filepath.Join(filepath.Dir(exe), "runtime-prepare-error.log"), []byte(err.Error()), 0o600)
			}
			fmt.Fprintln(os.Stderr, err)
			if errors.Is(err, errRuntimeFilename) {
				os.Exit(234) // NSIS reports the filesystem error before rollback.
			}
			os.Exit(1)
		}
		if exe, err := os.Executable(); err == nil {
			_ = os.Remove(filepath.Join(filepath.Dir(exe), "runtime-prepare-error.log"))
		}
		return
	}
	if len(os.Args) == 2 && os.Args[1] == "--remove-installed-runtime" {
		exe, err := os.Executable()
		if err != nil || removeInstalledRuntime(filepath.Join(filepath.Dir(exe), "portable")) != nil {
			os.Exit(1)
		}
		return
	}
	instance, instanceErr := acquireProfileInstance(octopHome())
	if instanceErr != nil {
		log.Fatal(instanceErr)
	}
	if instance == nil {
		return
	}
	store := &settingsStore{cur: loadSettings()}
	api := &App{
		store: store,
		sleep: &sleepGuard{},
	}

	app := application.New(desktopOptions(api))
	api.app = app
	attachOpenURLEventListener(app, api.OpenExternal)
	attachFileDropEventListener(app, api)
	app.Event.OnApplicationEvent(events.Common.ApplicationStarted, func(_ *application.ApplicationEvent) {
		applyAppIcon(app)
	})

	win := app.Window.NewWithOptions(application.WebviewWindowOptions{
		Title:                "财税管家",
		Width:                1200,
		Height:               800,
		URL:                  desktopShellURL(false),
		Frameless:            true,
		AllowSimpleEventEmit: true,
		EnableFileDrop:       true,
		BackgroundColour:     application.NewRGB(247, 248, 250),
	})
	api.window = win
	app.Event.On("desktop:toggle-maximise", func(_ *application.CustomEvent) {
		win.ToggleMaximise()
	})
	app.Event.On("desktop:minimise", func(_ *application.CustomEvent) {
		win.Minimise()
	})
	app.Event.On("desktop:close", func(_ *application.CustomEvent) {
		api.hideToTray()
	})
	installDragOverlay := func(_ *application.WindowEvent) { api.scheduleDragOverlay() }
	win.OnWindowEvent(events.Mac.WebViewDidFinishNavigation, installDragOverlay)
	win.OnWindowEvent(events.Windows.WebViewNavigationCompleted, installDragOverlay)
	win.OnWindowEvent(events.Windows.WebViewNavigationCompleted, func(_ *application.WindowEvent) {
		api.installAdvisorHost()
	})
	win.OnWindowEvent(events.Linux.WindowLoadFinished, installDragOverlay)
	settingsWin := app.Window.NewWithOptions(application.WebviewWindowOptions{
		Title:            "财税管家设置",
		Width:            settingsWindowWidth,
		Height:           settingsWindowOuterHeight(),
		URL:              desktopShellURL(true),
		Hidden:           true,
		Frameless:        true,
		AlwaysOnTop:      true,
		DisableResize:    true,
		BackgroundColour: application.NewRGB(255, 255, 255),
		Windows: application.WindowsWindow{
			HiddenOnTaskbar: true,
		},
	})
	api.settingsWindow = settingsWin
	app.Event.RegisterApplicationEventHook(events.Mac.ApplicationShouldHandleReopen, func(event *application.ApplicationEvent) {
		event.Cancel()
		restoreMainAfterDockClick(api.window, api.settingsWindow)
	})

	win.RegisterHook(events.Common.WindowClosing, func(e *application.WindowEvent) {
		api.mu.Lock()
		quit := api.quitting
		api.mu.Unlock()
		if quit {
			return
		}
		e.Cancel()
		api.hideToTray()
	})
	win.OnWindowEvent(events.Common.WindowMinimise, func(_ *application.WindowEvent) {
		if api.store.get().MinimizeToTray {
			api.hideToTray()
		}
	})
	settingsWin.RegisterHook(events.Common.WindowClosing, func(e *application.WindowEvent) {
		e.Cancel()
		settingsWin.Hide()
	})
	settingsWin.OnWindowEvent(events.Common.WindowLostFocus, func(_ *application.WindowEvent) {
		settingsWin.Hide()
	})

	tray := app.SystemTray.New()
	applyTrayIcon(tray)
	tray.SetTooltip("财税管家 · 凯旋创智")
	tray.AttachWindow(settingsWin).WindowOffset(6)
	showSettings := func() { tray.ShowWindow() }
	if trayLeftClickShowsSettings(runtime.GOOS) {
		tray.OnClick(showSettings)
	} else {
		tray.OnClick(func() { api.onTrayLeftClick() })
	}
	tray.OnRightClick(showSettings)

	if _, err := api.setAutostart(store.get().Autostart); err != nil {
		log.Printf("sync autostart: %v", err)
	}
	if err := api.sleep.set(store.get().PreventSleep); err != nil {
		log.Printf("enable sleep prevention: %v", err)
	}

	// Prepare the runtime alongside WebView2. The channel must also accept
	// a late event after timeout or when we reuse an existing dashboard.
	if runtime.GOOS == "windows" {
		api.advisorReady = make(chan uintptr, 1)
	}
	if runtime.GOOS == "windows" && freshCompanyProfile() {
		api.shell = &startupWindow{}
		go api.boot()
	}
	var bootOnce sync.Once
	win.OnWindowEvent(events.Common.WindowRuntimeReady, func(_ *application.WindowEvent) {
		bootOnce.Do(func() {
			if api.advisorReady != nil {
				application.InvokeAsync(func() {
					api.advisorReady <- uintptr(win.NativeWindow())
				})
			}
			go instance.watch(func() {
				if !api.isQuitting() {
					restoreMainAfterDockClick(win, settingsWin)
				}
			})
			if api.shell != nil {
				go api.shell.open()
			} else {
				go api.boot()
			}
		})
	})

	err := app.Run()
	// preRun failures can happen before Wails registers service cleanup.
	_ = api.ServiceShutdown()
	if err != nil {
		log.Fatal(err)
	}
}
