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
STORY: Users register their own login and password. Company operators select a registered owner login, set expiry and activate access; the operator manages members and device logins. Customer seats use the desktop client; the company web console is operator-only.
FIRST VIEWPORT: Compact product header and logout. Title and registration-to-approval guidance above search/status filters, selectable customer rows and detail with software status, expiry, members and devices. Mobile shows the list first, then a back action and full-width detail. No large metrics. Signature interaction: selecting a customer exposes its seat roster and revocable sessions without leaving the console.
FORM: Existing admin extension; seed key: incumbent-company-accounts-20261109. Drawer forms, native tab transitions, visible content by default; respect reduced motion. Keyboard focus and status text supplement color.
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, the surface record, and no new shipping raster assets.

Required states: loading/error/retry, empty search, active/expired/disabled account, full seats, disabled member, revoked device, password reset confirmation. Synthetic QA data is labelled fictional. Two automatic visual rounds for this distinct surface; prior Customers rounds do not apply.

Built design record: [CompanyAccounts DESIGN.md](../../dashboard/src/pages/CompanyAccounts/DESIGN.md) and [scoped sidecar](../../dashboard/src/pages/CompanyAccounts/.impeccable/design.json); records the current account UI and fix-list-only verdict without replacing the shared root design system.

## Scoped approval-flow change, 2026-11-12

Latest user scope: leave the current registration page unchanged; modify only the account administration console. The operator identifies users by their existing login and grants a term without collecting contact details or inventing credentials. Remove the manual-create UI, show read-only owner login in the authorization drawer and only ask for expiry. The user subsequently corrected this scope: ordinary customers use the client only; the web console is reserved for the existing company operator. Server login and JWT resolution enforce that boundary. The previous own-account presentation is unreachable for customer seats. Preserve theme, member/password/device support, fixed 24-hour trial, backend permission checks and metadata compatibility.

This request starts its own narrow verification cycle for the changed registration and approval flow; historical registration-placeholder and original ledger reviews remain scoped to their recorded changes, and their exhausted rounds are not reused. The console captures cover desktop/mobile/intermediate layouts and both themes. Functional tests are independent from presentation fixtures. Shared verification rounds used: 2. The seven console captures are from round 1; its console implementation did not change afterward. Round 2 checked only the registration-label change, later withdrawn on the user’s clarification. Withdrawal does not refund or reset the shared budget. Finish reviewer disposition: ship, scoped to the seven unchanged console captures and corrected current-flow documentation. Registration captures are not shipping evidence; no additional capture round is authorized.

## Operator-only access correction, 2026-11-12

The user confirmed that they are the total administrator; there is no additional company-admin tier or customer web portal. This correction changes backend access checks and localized API errors. Operator presentation and the client registration UI stay unchanged. Existing operator captures retain their original narrow verdict; no additional visual capture or visual acceptance is claimed.
