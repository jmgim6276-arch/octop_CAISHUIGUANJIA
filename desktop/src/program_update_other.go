//go:build !windows

package main

import (
	"fmt"
	"time"
)

func lockCompanyInstaller(home string) (func(), error) {
	return nil, fmt.Errorf("Windows updater required")
}

func waitUpdateParent(pid int, timeout time.Duration) error {
	return fmt.Errorf("Windows updater required")
}
func runProgramInstaller(installer, target string, rollback bool) error {
	return fmt.Errorf("Windows updater required")
}
