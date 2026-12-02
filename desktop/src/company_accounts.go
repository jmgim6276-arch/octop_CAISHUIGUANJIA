package main

import "path/filepath"

// Set only for the company customer build with -ldflags -X.
// Generic/local development builds keep their existing behavior and data home.
var companyAccountURL string

func companyAccountHome(profileHome string) string {
	if companyAccountURL == "" {
		return filepath.Join(profileHome, ".kxcz")
	}
	return filepath.Join(profileHome, ".kxcz", "customer-client")
}

func companyAccountEnv(env map[string]string) map[string]string {
	if companyAccountURL != "" {
		env["OCTOP_COMPANY_AUTH_MODE"] = "client"
		env["OCTOP_COMPANY_AUTH_URL"] = companyAccountURL
		env["OCTOP_BIND_HOST"] = "127.0.0.1"
	}
	return env
}
