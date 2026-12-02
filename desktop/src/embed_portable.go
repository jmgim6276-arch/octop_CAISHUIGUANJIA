//go:build !production || darwin || windows

package main

// Development builds look for Octop-<plat>.zip or KXCZ-portable-<plat>-*.zip
// beside the executable. macOS production copies the zip into Resources as
// Octop-<plat>.zip.
var embeddedPortable []byte
