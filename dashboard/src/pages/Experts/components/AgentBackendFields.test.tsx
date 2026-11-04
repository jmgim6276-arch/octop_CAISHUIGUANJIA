import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { Form } from "antd";
import { buildBackendSpec, fetchFilesystemDefaults } from "./agentBackendForm";
import AgentBackendFields from "./AgentBackendFields";

vi.mock("react-i18next", () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));
vi.mock("./agentBackendForm", async (importOriginal) => ({
  ...(await importOriginal<typeof import("./agentBackendForm")>()),
  fetchFilesystemDefaults: vi.fn(),
}));

describe("automatic expert workspace", () => {
  it("shows its destination without a folder picker or host directory request", () => {
    render(
      <Form>
        <AgentBackendFields
          rootDirMode="auto"
          backendChoice="local_shell"
          backends={[]}
          backendsLoading={false}
          pathMappings={[]}
          onAddPathMapping={vi.fn()}
          onRemovePathMapping={vi.fn()}
          onUpdatePathMapping={vi.fn()}
        />
      </Form>,
    );
    expect(
      screen.getByText("experts.automaticWorkspacePath"),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("combobox")).toHaveLength(1);
    expect(fetchFilesystemDefaults).not.toHaveBeenCalled();
  });

  it.each(["local_shell", "filesystem"])(
    "lets the server allocate %s independently",
    (kind) => {
      const created = buildBackendSpec(kind, "local_shell", [], null);
      expect(created).toEqual({ type: kind, virtual_mode: true });
      const existing = buildBackendSpec(
        kind,
        "local_shell",
        [],
        "C:/existing-project",
      );
      expect(existing.root_dir).toBe("C:/existing-project");
    },
  );
});
