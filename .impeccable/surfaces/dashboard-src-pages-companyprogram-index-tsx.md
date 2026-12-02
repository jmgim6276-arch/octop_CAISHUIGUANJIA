---
version: 1
slug: "dashboard-src-pages-companyprogram-index-tsx"
primary_target: "dashboard/src/pages/CompanyProgram/index.tsx"
related_targets: ["dashboard/src/components/CompanyProgramUpdate/index.tsx","dashboard/src/pages/Settings/AdvancedSettings/UpdateConfig.tsx"]
---

Mode: Operate. Extend the established company administration and update settings.
THESIS: Operators distribute a tested installer; customers keep working until a verified update is ready.
OWN-WORLD: Inherit DESIGN.md, Ant Design controls, existing content-history rows, rose actions, blue globe branding and light/dark tokens.
STORY: Upload a candidate, assign pilot customers, publish or withdraw it; clients download quietly and restart only after tasks finish.
FIRST VIEWPORT: One upload form followed by version history. Client settings show current version, actual download progress and a restart action. The workbench reminder remains subordinate.
FORM: Existing ledger extension; no new visual identity or concept seed. Model settings and provider behavior remain unchanged.
FINISH: Documented after the independent round-two verdict. The three scored material fixes have disposition `ship`; this is a scoped correction verdict, not a new whole-surface audit. Shared visual rounds used: 2/2; remaining: 0.

## Implemented extension

The administrator panel inherits the CompanyAccounts scoped theme and CompanyContent form/history styles. The upload form records a version, Windows target, required release notes and an `.exe` installer before the flat release ledger. Each row keeps the version, readable status Tag, platform and multiline notes together. Only test candidates expose pilot selection and sending to test customers. Publishing and withdrawal use Popconfirm; stable rows expose confirmed withdrawal alone. History rows and action groups wrap on mobile rather than clipping.

Company client mode selects `CompanyProgramUpdatePanel` in Settings UpdateConfig. The panel keeps the current version visible, reports background download and verification using API status, and shows the prepared version, notes and work-saving instruction before the manual restart action. Running tasks or terminals block installation and return a readable error while retaining the action for retry after the work ends. A subordinate ready-state information Alert links to `/admin/advanced?tab=updates`; it does not trigger installation. Models, provider settings, API addresses and keys remain unchanged.

The client panel uses a maximum width of 760px, 16px vertical gaps and 1.7 paragraph line height; update notes preserve line breaks and allow long strings to wrap. Ant Design Space wraps the actions. The restart button alone has scoped foreground/background pairs in `dashboard/src/components/CompanyProgramUpdate/index.module.less`: light `#b83a50` with white (5.59:1), dark `#f08b9a` with `#15151d` (7.66:1). Hover backgrounds are `#a52e45` and `#f8a2af` respectively, retaining each foreground. Existing Ant Design focus, loading and disabled behavior remains the authority; no global palette or typography changes were introduced.

## Evidence and disposition — 2026-11-12

The [round-one finish review](../../.dev-state/client-performance-20261112/finish-review.md) returned `fix`. The [round-two verdict](../../.dev-state/client-performance-20261112/finish-verdict.md) returned **`ship` for all three scored fixes**: stable-release state safety, restart-button contrast, and fixture theme context. The final fixtures inherit the production App brand/link tokens and CompanyAccounts scoped provider. The reviewer reopened the same six overwritten capture paths and found no material regression within those fixes. The supplied detector result was `[]`.

| Capture | State | Evidence |
| --- | --- | --- |
| Desktop, light | Upload form, test candidate and stable row with withdrawal alone | [desktop.png](../review/client-performance-20261112/desktop.png) |
| Mobile, light | Stacked upload fields and wrapping ledger actions | [mobile.png](../review/client-performance-20261112/mobile.png) |
| Mobile, dark | Inherited control theme and wrapping ledger actions | [admin-mobile-dark.png](../review/client-performance-20261112/admin-mobile-dark.png) |
| Client mobile, light | Current version and 49% download progress | [client-mobile-download.png](../review/client-performance-20261112/client-mobile-download.png) |
| Client desktop, light | Ready version, notes and deep rose restart action | [client-desktop-ready.png](../review/client-performance-20261112/client-desktop-ready.png) |
| Client desktop, dark | Task-running error and pale rose retry action | [client-desktop-error-dark.png](../review/client-performance-20261112/client-desktop-error-dark.png) |

All captures visibly identify synthetic QA data and do not connect to real accounts or installation services. No shipping raster asset was introduced. This verdict does not cover performance, real-account behavior, actual installer execution, production deployment, the entire application or a fresh whole-surface audit. Earlier surfaces retain their own review boundaries. The documenter read the saved captures and current source without creating screenshots, running a detector or reopening visual iteration; the shared allowance is complete at round 2 of 2.
