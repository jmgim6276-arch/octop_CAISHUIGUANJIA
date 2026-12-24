package main

import (
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"net"
	"net/url"
	"os"
	"runtime"
	"strconv"
	"strings"
)

type advisorHost struct {
	hwnd   uintptr
	origin string
	key    string
}

// Only the main window of a desktop-owned loopback server may embed Qt.
// boot runs after WindowRuntimeReady. Reused and external dashboards skip it.
func (a *App) advisorFor(base string) advisorHost {
	if runtime.GOOS != "windows" || a.window == nil {
		return advisorHost{}
	}
	return newAdvisorHost(uintptr(a.window.NativeWindow()), base)
}

func newAdvisorHost(hwnd uintptr, base string) advisorHost {
	u, err := url.Parse(base)
	if hwnd == 0 || err != nil || u.Scheme != "http" || u.Port() == "" || u.User != nil ||
		u.Path != "/" || u.RawQuery != "" || u.Fragment != "" ||
		(u.Hostname() != "localhost" && !net.ParseIP(u.Hostname()).IsLoopback()) {
		return advisorHost{}
	}
	var key [32]byte
	rand.Read(key[:])
	return advisorHost{hwnd: hwnd, origin: "http://" + u.Host, key: hex.EncodeToString(key[:])}
}

func (h advisorHost) environment(base []string) []string {
	// Strip inherited values (including other case spellings on Windows)
	// even for update probes and other processes without a host.
	env := make([]string, 0, len(base)+3)
	for _, entry := range base {
		name, _, _ := strings.Cut(entry, "=")
		switch strings.ToUpper(name) {
		case "KXCZ_ADVISOR_HOST_PID", "KXCZ_ADVISOR_HOST_HWND", "KXCZ_ADVISOR_HOST_KEY":
			continue
		}
		env = append(env, entry)
	}
	if h.hwnd != 0 && h.key != "" {
		env = append(env,
			"KXCZ_ADVISOR_HOST_PID="+strconv.Itoa(os.Getpid()),
			"KXCZ_ADVISOR_HOST_HWND="+strconv.FormatUint(uint64(h.hwnd), 10),
			"KXCZ_ADVISOR_HOST_KEY="+h.key)
	}
	return env
}

func (a *App) installAdvisorHost() {
	a.mu.Lock()
	host := a.advisor
	a.mu.Unlock()
	if host.key == "" || a.window == nil || a.isQuitting() {
		return
	}
	// Check origin in the target document itself, even if navigation changed
	// while this callback was queued. No event or persistent browser storage.
	a.window.ExecJS(fmt.Sprintf(`(function(){
		if (window.top !== window || window.location.origin !== %q ||
			window.location.pathname.startsWith('/api/') || !document.getElementById('root')) return;
		if (!Object.prototype.hasOwnProperty.call(window, '__kxczAdvisorHostKey')) {
			Object.defineProperty(window, '__kxczAdvisorHostKey', { value: %q });
		}
	})();`, host.origin, host.key))
}
