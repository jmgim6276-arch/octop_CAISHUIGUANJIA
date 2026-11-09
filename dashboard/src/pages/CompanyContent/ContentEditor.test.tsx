import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { vi, expect, it, beforeEach } from "vitest";
import ContentEditor from "./ContentEditor";
import {
  companyContentApi as api,
  type ContentDetail,
} from "../../api/modules/companyContent";

vi.mock("../../api/modules/companyContent", () => ({
  companyContentApi: {
    file: vi.fn(),
    save: vi.fn(),
    saveFile: vi.fn(),
    saveExpert: vi.fn(),
  },
}));
vi.mock("./contentError", () => ({
  contentError: () => "Save rejected; reload the draft",
}));
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t }) };
});
const draft: ContentDetail = {
  id: "draft",
  revision: "original",
  version: "1.0.0",
  updated_at: 1,
  catalog: {
    format: 1,
    version: "1.0.0",
    min_app_version: "1.0.2",
    skills: [
      {
        id: "tax",
        name: "Tax",
        description: "Original",
        runtime_slug: "tax",
        resource_mounts: [],
      },
    ],
    packages: [],
    experts: [],
    files: { "skills/tax/SKILL.md": { sha256: "abc", size: 20 } },
  },
};
beforeEach(() => vi.clearAllMocks());
it("keeps unsaved edits when a revision conflict rejects saving", async () => {
  vi.mocked(api.save).mockRejectedValue(new Error("revision conflict"));
  const saved = vi.fn();
  const dirty = vi.fn();
  render(
    <ContentEditor
      draft={draft}
      selection={{ kind: "skills", id: "tax" }}
      onSaved={saved}
      onDirty={dirty}
    />,
  );
  fireEvent.change(screen.getByLabelText("companyContent.name"), {
    target: { value: "Edited Tax" },
  });
  await waitFor(() => expect(dirty).toHaveBeenLastCalledWith(true));
  fireEvent.click(screen.getByRole("button", { name: "companyContent.save" }));
  expect(
    await screen.findByText("Save rejected; reload the draft"),
  ).toBeInTheDocument();
  expect(screen.getByLabelText("companyContent.name")).toHaveValue(
    "Edited Tax",
  );
  expect(saved).not.toHaveBeenCalled();
  expect(api.save).toHaveBeenCalledWith(
    draft,
    expect.objectContaining({
      skills: [expect.objectContaining({ name: "Edited Tax" })],
    }),
  );
});
it("saves source against the revision that was actually loaded", async () => {
  vi.mocked(api.file).mockResolvedValue({
    path: "skills/tax/SKILL.md",
    revision: "loaded-revision",
    text: "Original source",
  });
  vi.mocked(api.saveFile).mockResolvedValue({
    id: "draft",
    revision: "saved-revision",
    version: "1.0.0",
    updated_at: 2,
  });
  const saved = vi.fn().mockResolvedValue(undefined);
  render(
    <ContentEditor
      draft={draft}
      selection={{ kind: "skills", id: "tax" }}
      onSaved={saved}
      onDirty={vi.fn()}
    />,
  );
  fireEvent.click(screen.getByRole("tab", { name: "companyContent.source" }));
  const source = await screen.findByLabelText("companyContent.sourceText");
  fireEvent.change(source, { target: { value: "Edited source" } });
  fireEvent.click(screen.getByRole("button", { name: "companyContent.save" }));
  await waitFor(() => expect(saved).toHaveBeenCalledOnce());
  expect(api.saveFile).toHaveBeenCalledWith("draft", {
    path: "skills/tax/SKILL.md",
    revision: "loaded-revision",
    text: "Edited source",
  });
});
