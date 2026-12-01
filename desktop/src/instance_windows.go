//go:build windows

package main

import (
	"errors"
	"log"

	"golang.org/x/sys/windows"
)

// The auto-reset event retains a second click until the first window is ready.
// The handle lives for the process lifetime, including service shutdown.
type profileInstance struct{ event windows.Handle }

func acquireProfileInstance(home string) (*profileInstance, error) {
	user, err := windows.GetCurrentProcessToken().GetTokenUser()
	if err != nil {
		return nil, err
	}
	name, err := windows.UTF16PtrFromString(`Local\KXCZ-open-` + user.User.Sid.String() + "-" + desktopProfileID(home))
	if err != nil {
		return nil, err
	}
	h, err := windows.CreateEvent(nil, 0, 0, name)
	if errors.Is(err, windows.ERROR_ALREADY_EXISTS) {
		defer windows.CloseHandle(h)
		return nil, windows.SetEvent(h)
	}
	if err != nil {
		return nil, err
	}
	return &profileInstance{event: h}, nil
}

func (i *profileInstance) watch(show func()) {
	for {
		status, err := windows.WaitForSingleObject(i.event, windows.INFINITE)
		if err != nil || status != windows.WAIT_OBJECT_0 {
			log.Printf("desktop activation event: %v (%d)", err, status)
			return
		}
		show()
	}
}
