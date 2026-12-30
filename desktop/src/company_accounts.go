package main

import "path/filepath"

// Set only for the company customer build with -ldflags -X.
// Generic/local development builds keep their existing behavior and data home.
var companyAccountURL string

// Set only on the clean-registration distribution and its successors.
// Never derive a directory component from user input or a version number.
var companyProfileGeneration string

func freshCompanyProfile() bool {
	return companyAccountURL != "" && companyProfileGeneration == "v2"
}

func companyAccountHome(profileHome string) string {
	if companyAccountURL == "" {
		return filepath.Join(profileHome, ".kxcz")
	}
	if freshCompanyProfile() {
		return filepath.Join(profileHome, ".kxcz", "customer-client-v2")
	}
	return filepath.Join(profileHome, ".kxcz", "customer-client")
}

func companyAccountEnv(env map[string]string) map[string]string {
	if companyAccountURL != "" {
		env["OCTOP_COMPANY_AUTH_MODE"] = "client"
		env["OCTOP_COMPANY_AUTH_URL"] = companyAccountURL
		env["OCTOP_BIND_HOST"] = "127.0.0.1"
		if freshCompanyProfile() {
			env["OCTOP_COMPANY_PROFILE"] = "v2"
		}
	}
	return env
}
