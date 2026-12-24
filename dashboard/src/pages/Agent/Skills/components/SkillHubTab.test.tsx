import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { request } from "../../../../api/request";
import SkillHubTab from "./SkillHubTab";

vi.mock("../../../../api/request", () => ({ request: vi.fn() }));
vi.mock("./skillHubCache", () => ({
  loadRankingsCache: () => null,
  saveRankingsCache: vi.fn(),
}));

const skill = { slug: "sample", name: "Sample", version: "1.0" };
const rankings = { rankings: { recommended: { skills: [skill] } } };

it("refreshes the same search after an error and lets the user clear it", async () => {
  vi.mocked(request)
    .mockReset()
    .mockResolvedValueOnce(rankings)
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce([{ ...skill, name: "Matched" }])
    .mockResolvedValueOnce(rankings);
  render(<SkillHubTab target={{ type: "browse" }} onPick={vi.fn()} />);
  const input = await screen.findByRole("textbox");
  fireEvent.change(input, { target: { value: "term" } });
  fireEvent.click(screen.getByText("common.refresh"));
  expect(await screen.findByRole("alert")).toHaveTextContent("offline");
  fireEvent.click(screen.getByText("common.refresh"));
  expect(await screen.findByText("Matched")).toBeInTheDocument();
  expect(request).toHaveBeenLastCalledWith(
    "/skills/hub/search?q=term&limit=50",
    expect.anything(),
  );
  fireEvent.change(input, { target: { value: "" } });
  expect(await screen.findByText("Sample")).toBeInTheDocument();
});

it("selects a community skill from the detail drawer without installing it", async ({
  onTestFinished,
}) => {
  const compute = window.getComputedStyle;
  const spy = vi
    .spyOn(window, "getComputedStyle")
    .mockImplementation((element) => compute(element));
  onTestFinished(() => {
    spy.mockRestore();
  });
  const pick = vi.fn();
  vi.mocked(request).mockReset().mockResolvedValue(rankings);
  render(<SkillHubTab target={{ type: "browse" }} onPick={pick} />);
  fireEvent.click(await screen.findByText("Sample"));
  const drawer = await screen.findByRole("dialog");
  fireEvent.click(within(drawer).getByText("experts.pickSkill"));
  expect(pick).toHaveBeenCalledWith(
    expect.objectContaining({ slug: "sample" }),
  );
  expect(request).toHaveBeenCalledTimes(1);
});

it.each([
  [
    { type: "agent", agentId: "a" } as const,
    "skills.skillHubCommunityNote",
    "/agents/a/skills/hub/install",
  ],
  [
    { type: "package", packageId: "p" } as const,
    "skills.skillHubPackageNote",
    "/skill-packages/p/skills/hub/install",
  ],
])(
  "installs a community skill at the selected destination %s",
  async (target, hint, path) => {
    vi.mocked(request)
      .mockReset()
      .mockImplementation(async (url) => {
        if (url.includes("/rankings")) return rankings;
        if (url.endsWith("/install")) return { installed: true };
        return [];
      });
    render(<SkillHubTab target={target} />);
    expect(await screen.findByText(hint)).toBeInTheDocument();
    fireEvent.click(screen.getByText("skills.install"));
    expect(await screen.findByText("skills.reinstall")).toBeInTheDocument();
    expect(request).toHaveBeenCalledWith(
      path,
      expect.objectContaining({ method: "POST" }),
    );
  },
);
