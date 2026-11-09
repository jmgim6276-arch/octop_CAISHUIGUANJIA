---
version: 1
slug: "route-company-accounts"
primary_target: "route:/company-accounts"
related_targets: ["dashboard/src/pages/CompanyAccounts", "dashboard/src/pages/Login"]
---

# Company account administration

Scope: the requested account controls extend the incumbent administration UI in a dedicated authority console. Mode: Operate. Preserve existing brand, rose theme and Ant Design conventions. Code-led, precisely specified account administration; no new visual world or concept choice.

## Direction contract
THESIS: A searchable customer ledger makes the four seats and shared software expiry explicit.
OWN-WORLD: Incumbent fn tokens, blue globe brand, neutral content surface, existing system UI type.
STORY: Company operator opens a customer, assigns its owner and expiry; owner adds three members; authorized users revoke device logins.
FIRST VIEWPORT: Compact product header and logout. Title and create action above search/status filters, selectable customer rows and detail with software status, expiry, members and devices. Mobile shows the list first, then a back action and full-width detail. No large metrics. Signature interaction: selecting a customer exposes its seat roster and revocable sessions without leaving the console.
FORM: Existing admin extension; seed key: incumbent-company-accounts-20261109. Drawer forms, native tab transitions, visible content by default; respect reduced motion. Keyboard focus and status text supplement color.
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, the surface record, and no new shipping raster assets.

Required states: loading/error/retry, empty search, active/expired/disabled account, full seats, disabled member, revoked device, password reset confirmation. Synthetic QA data is labelled fictional. Two automatic visual rounds for this distinct surface; prior Customers rounds do not apply.

Built design record: [CompanyAccounts DESIGN.md](../../dashboard/src/pages/CompanyAccounts/DESIGN.md) and [scoped sidecar](../../dashboard/src/pages/CompanyAccounts/.impeccable/design.json); records the current account UI and fix-list-only verdict without replacing the shared root design system.
