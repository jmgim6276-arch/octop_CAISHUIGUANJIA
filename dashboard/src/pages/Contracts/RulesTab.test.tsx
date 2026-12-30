import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { request } from "../../api/request";
import { copyText } from "../../utils/copyText";
import { saveBlobAsFile } from "../../utils/saveBlobAsFile";
import RulesTab from "./RulesTab";

vi.mock("../../api/request", () => ({ request: vi.fn() }));
vi.mock("../../utils/copyText", () => ({ copyText: vi.fn() }));
vi.mock("../../utils/saveBlobAsFile", () => ({ saveBlobAsFile: vi.fn() }));

const builtin = {
  id: "reply",
  code: "",
  version: "",
  group: "notice",
  source: "general",
  title: "明确答复期限",
  triggers: ["及时答复"],
  reason: "核对时间",
  enabled: true,
  builtin: true,
  level: "C",
  level_b: null,
  clause: "",
  reference: "",
  scope: "",
  suggestion: "",
};
const template = {
  ...builtin,
  id: "one",
  code: "DEMO-01",
  title: "送达条款",
  version: "v1",
  clause: "**正文**：以签收回执为准。",
  builtin: false,
  reason: "",
  triggers: [],
};
const personal = { ...template, triggers: ["回执"], reason: "核对送达地址" };
const api = "/contracts/rules";
const call = vi.mocked(request);

describe("private contract clause library", () => {
  beforeEach(() => {
    vi.resetAllMocks();
    const style = window.getComputedStyle;
    vi.stubGlobal("getComputedStyle", (el: Element) => style(el));
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("searches the body, filters private templates, copies the complete text and exports the full library", async () => {
    call.mockResolvedValueOnce([template, builtin]);
    vi.mocked(copyText).mockResolvedValue(true);
    render(<RulesTab />);
    const search = await screen.findByLabelText("rlFind");
    fireEvent.change(search, { target: { value: "签收回执" } });
    expect(screen.queryByText(builtin.title)).not.toBeInTheDocument();
    fireEvent.change(search, { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: /^rlPersonal/ }));
    expect(screen.queryByText(builtin.title)).not.toBeInTheDocument();
    fireEvent.click(screen.getByText("rlExport"));
    expect(saveBlobAsFile).toHaveBeenCalledWith(expect.any(Blob), "rlFile");
    await waitFor(() => expect(screen.getByText(template.title)).toBeEnabled());
    fireEvent.click(screen.getByText(template.title));
    fireEvent.click(await screen.findByText("rlCopy"));
    expect(copyText).toHaveBeenCalledWith(template.clause);
    expect(await screen.findByText("rlCopied")).toBeInTheDocument();
    expect(call).toHaveBeenCalledTimes(1);
  });

  it("keeps built-ins read-only and tests the selected check using Unicode offsets", async () => {
    call.mockResolvedValueOnce([builtin]).mockResolvedValueOnce([
      {
        id: "reply-0-1",
        title: builtin.title,
        paragraph: 0,
        start: 1,
        end: 5,
        level: "C",
      },
    ]);
    render(<RulesTab />);
    fireEvent.click(await screen.findByText(builtin.title));
    const panel = within(await screen.findByRole("dialog"));
    expect(panel.queryByText("rlEdit")).not.toBeInTheDocument();
    expect(panel.queryByText("rlDelete")).not.toBeInTheDocument();
    fireEvent.click(panel.getByText("rlPreview"));
    const text = "📋及时答复。";
    fireEvent.change(panel.getByLabelText("rlInput"), {
      target: { value: text },
    });
    fireEvent.click(panel.getByText("rlTest"));
    const hits = within(await panel.findByRole("status"));
    expect(hits.getByText("及时答复").tagName).toBe("MARK");
    expect(call).toHaveBeenLastCalledWith(api + "/test", {
      method: "POST",
      body: JSON.stringify({ text, key: "reply" }),
    });
  });

  it("creates a text-only template without sharing IDs, ownership or trigger rules", async () => {
    call
      .mockResolvedValueOnce([builtin])
      .mockResolvedValueOnce([template, builtin]);
    render(<RulesTab />);
    fireEvent.click(await screen.findByText("rlNew"));
    const panel = within(await screen.findByRole("dialog"));
    expect(panel.getByRole("button", { name: "rlDone" })).toBeDisabled();
    fireEvent.change(panel.getByLabelText("rlTitle"), {
      target: { value: template.title },
    });
    fireEvent.change(panel.getByLabelText("rlClause"), {
      target: { value: template.clause },
    });
    fireEvent.click(panel.getByText("rlDone"));
    expect(await screen.findByText(template.title)).toBeInTheDocument();
    const [url, body] = call.mock.calls[1];
    expect(url).toBe(api);
    expect(body?.method).toBe("POST");
    const payload = JSON.parse(String(body?.body));
    expect(payload).toMatchObject({
      title: template.title,
      clause: template.clause,
      triggers: [],
    });
    expect(payload).not.toHaveProperty("id");
    expect(payload).not.toHaveProperty("builtin");
  });

  it("toggles and edits only the selected account entry with the latest version", async () => {
    const paused = { ...personal, enabled: false, version: "v2" };
    call
      .mockResolvedValueOnce([personal, builtin])
      .mockResolvedValueOnce([paused, builtin])
      .mockResolvedValueOnce([{ ...paused, title: "送达地址" }, builtin]);
    render(<RulesTab />);
    fireEvent.click(await screen.findByRole("switch"));
    await waitFor(() => expect(screen.getByRole("switch")).not.toBeChecked());
    expect(call.mock.calls[1][0]).toBe(api + "/one?version=v1");
    fireEvent.click(screen.getByText(personal.title));
    fireEvent.click(await screen.findByText("rlEdit"));
    fireEvent.change(screen.getByLabelText("rlTitle"), {
      target: { value: "送达地址" },
    });
    fireEvent.click(screen.getByText("rlDone"));
    expect(await screen.findByText("送达地址")).toBeInTheDocument();
    expect(call.mock.calls[2][0]).toBe(api + "/one?version=v2");
    expect(JSON.parse(String(call.mock.calls[2][1]?.body))).toMatchObject({
      title: "送达地址",
      enabled: false,
    });
  });

  it("asks before deletion and shows a failed save without discarding the library", async () => {
    call
      .mockResolvedValueOnce([personal, builtin])
      .mockRejectedValueOnce(new Error("offline"));
    render(<RulesTab />);
    fireEvent.click(await screen.findByText(personal.title));
    fireEvent.click(await screen.findByText("rlDelete"));
    expect(call).toHaveBeenCalledTimes(1);
    fireEvent.click(await screen.findByText("remove"));
    expect(await screen.findByRole("alert")).toHaveTextContent("rlError");
    expect(call).toHaveBeenLastCalledWith(
      api + "/one?version=v1",
      expect.objectContaining({ method: "DELETE" }),
    );
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
});
