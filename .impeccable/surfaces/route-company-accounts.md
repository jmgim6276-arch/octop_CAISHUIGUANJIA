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

## Company model panels, 2026-11-17

Boundary: `dashboard/src/pages/CompanyModels` inside the existing `/company-accounts` console. Operate mode preserves the incumbent Ant Design world; no new visual identity, comp or imagery. Current product authority is the 2026-11-16 scope in `PRODUCT.md` and `docs/company-models.md`, which supersedes the historical four-seat and customer-supplied-model scope above.

The first viewport presents the Company Models heading and guidance, refresh, then Key pool / model catalog / customer grants tabs. Key records pair description, Key ID, workspace and binding text with enabled-state tags and confirmed enable/stop-signing actions. The add form uses a password input for the secret; successful save clears it. Catalog version/default precede flat model rows and published history. The editor uses vertical labels and numbered fieldsets for ID, name, input capabilities, replacement and enabled status; publication and rollback retain validation wording and rollback confirmation.

Customer grants use a searchable owner-login/account selector, explicit Key binding text, grant phase/expiry, configured total Token allowance and credential-permission switch. Existing grant plus missing Key now exposes “分配 Key（保留已有赠额）” beneath the binding text. Saving edits locks customer selection and relevant tab changes while dirty/busy; stale account responses are ignored. Keep the visible explanation that usage is reconciled manually in Aliyun, paid usage excludes trial consumption, total allowance is not a live balance, and changing it does not reset Aliyun cumulative usage. These behaviors are recorded from source, not inferred as tested from screenshots.

Implemented visual grammar: inherited console colors, system type and Ant Design state treatments; panel title 24px/600, 22px at max-width 640px; section headings 18px; paragraphs 1.7 line-height and 75ch maximum with long-word wrapping. Heading/toolbars/actions wrap with 12px gaps. Lists have 20px vertical padding, 16px gaps and shared primary-border separators. Editors have shared container fill, 1px primary border, 12px radius, 20px padding and 24px bottom margin; padding becomes 16px at 640px. Two equal form columns with 20px gap become one column at that same local breakpoint. Native controls retain their hover/focus/disabled states; no custom animation or row shadow was introduced. Root DESIGN.md and its sidecar record the scoped extension without replacing the console theme.

Evidence: `.dev-state/model-ui/models-{keys,catalog,grants}-{desktop,mobile}.png` are the six first-round light-theme synthetic-data viewports (1280×900 / 390×844). `models-grants-desktop-r2.png` and `models-grants-mobile-r2.png` show the repair. Reports: [round 1](../../.dev-state/model-ui/company-models-review-r1.md), [round 2 verdict](../../.dev-state/model-ui/company-models-verdict-r2.md). Round 1 was `fix`; round 2 resolved the missing-binding action and returned `ship` for that scored repair only. Budget used: 2/2; documentation performed no new captures or detector runs.

This is not whole-surface or whole-product acceptance. Expanded editors, offscreen mobile controls, error states, dark-theme rendering, keyboard behavior and measured contrast were not established by these captures. Client registration, members and chat are outside this visual verdict, as are backend correctness, actual deployment and installation. Separate functional checks remain separate evidence.
