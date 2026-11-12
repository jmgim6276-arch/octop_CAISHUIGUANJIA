import { request, requestUpload } from "../request";

export interface ProgramRelease {
  build: string;
  version: string;
  platform: string;
  notes: string;
  status: "test" | "stable" | "withdrawn";
  test_accounts: string[];
}
export interface ProgramStatus {
  phase: "idle" | "downloading" | "verifying" | "ready" | "applying" | "failed";
  current_version: string;
  desktop: boolean;
  downloaded: number;
  size: number;
  release: { build: string; version: string; notes: string } | null;
}
export const programUpdatesApi = {
  status: () => request<ProgramStatus>("/program-updates/status"),
  check: () =>
    request<ProgramStatus>("/program-updates/check", { method: "POST" }),
  apply: () => request<void>("/program-updates/apply", { method: "POST" }),
  overview: () =>
    request<{ releases: ProgramRelease[] }>("/company-program/admin"),
  upload: (
    file: File,
    version: string,
    platform: string,
    notes: string,
    signal?: AbortSignal,
    progress?: (percent: number) => void,
  ) => {
    const form = new FormData();
    form.append("file", file);
    form.append("version", version);
    form.append("platform", platform);
    form.append("notes", notes);
    return requestUpload<ProgramRelease>(
      "/company-program/admin",
      form,
      { signal },
      progress,
    );
  },
  transition: (
    build: string,
    action: "test" | "promote" | "withdraw",
    test_accounts: string[] = [],
  ) =>
    request<void>(
      `/company-program/admin/${encodeURIComponent(build)}/${action}`,
      {
        method: "POST",
        body: JSON.stringify({ test_accounts }),
      },
    ),
};
