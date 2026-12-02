import { expect, it } from "vitest";
import { invitationToken } from "./token";

const token = "a".repeat(43);
it("reads an opaque invitation or HTTPS fragment without following its URL", () => {
  expect(invitationToken(token)).toBe(token);
  expect(
    invitationToken(`https://company.example/company-invite#token=${token}`),
  ).toBe(token);
});
it("rejects query credentials, unrelated routes and executable or local URLs", () => {
  for (const input of [
    `https://company.example/company-invite?token=${token}`,
    `https://company.example/login#token=${token}`,
    `http://127.0.0.1/company-invite#token=${token}`,
    "javascript:alert(1)",
    "short",
    "a".repeat(129),
  ])
    expect(invitationToken(input)).toBeNull();
});
