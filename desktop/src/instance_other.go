//go:build !windows

package main

type profileInstance struct{}

func acquireProfileInstance(home string) (*profileInstance, error) { return &profileInstance{}, nil }
func (i *profileInstance) watch(show func())                       {}
