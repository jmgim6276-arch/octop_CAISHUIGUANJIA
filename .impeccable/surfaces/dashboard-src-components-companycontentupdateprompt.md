---
version: 1
slug: "dashboard-src-components-companycontentupdateprompt"
primary_target: "dashboard/src/components/CompanyContentUpdatePrompt/index.tsx"
related_targets: ["dashboard/src/pages/Login/index.tsx", "dashboard/src/layouts/MainLayout/index.tsx"]
---

# Customer startup feedback

Mode: Operate. Extend the approved content distribution work with a startup update reminder and truthful first-login waiting feedback. Preserve the incumbent rose/neutral theme, globe brand and Login layout. No new visual identity, imagery or concept selection.

The reminder checks only for company clients, once per user at shell mount. A newer published version gets an inline, dismissible notice; the action goes to the existing skill-package update entry. No automatic installation. Dismissal is version-specific, user-specific and session-scoped. A failed background check remains quiet; manual retry is available in the existing drawer. Installation completion removes a stale reminder.

Login keeps the existing form and adds a live waiting paragraph during a company-client login. First preparation can take minutes. No invented progress percentage. Disable editable credentials and prevent duplicate submissions while pending; retain entries and permit retry on failure.

Review is scoped to the two new feedback states, not a redesign or renewed audit of the closed CompanyContent operator or ContentUpdateDrawer surfaces. The shared budget is two automatic rounds for this addition; one round is used and one remains. Required captures: desktop 1440px, mobile 390px and the observed browser width of 1280px. Fixtures must say simulated data; they do not establish real-account delivery or performance.

## Implemented patterns

- `dashboard/src/components/CompanyContentUpdatePrompt/{index.tsx,index.module.less}` supplies an inline status message with the published version, a link to `/skill-packages`, and a labelled dismiss button. It uses the shared elevated background, primary text and border variables; the underlined link and dismiss button have 44px minimum height, a secondary-background hover and a visible text-colour focus outline. The dismiss button is 44px wide. Message text and the action group wrap naturally without a new breakpoint.
- `dashboard/src/layouts/MainLayout/index.tsx` includes the reminder before workspace/route content. Only company clients check at shell mount or user identity change. Dismissal is keyed by user and version in session storage; following the link also dismisses it. A completed installation clears the reminder, including a still-pending check. Check failure leaves the work area usable and the existing drawer owns manual retry. The reminder never starts installation.
- `dashboard/src/pages/Login/index.tsx` adds a polite live status paragraph below the existing loading button for pending company-client login. It keeps the incumbent card and brand, uses secondary text at 14px/1.6, disables username/password and related form controls while pending, and guards repeat submissions. On failure, entries remain, the captcha resets, and retry becomes available. The wording describes account verification and workspace preparation with a possible first-use wait of minutes; it makes no percentage or completion-time promise.
- Copy is owned by `contentUpdates.reminder`, `contentUpdates.goToPackages`, `contentUpdates.dismissReminder` and `companyAccounts.preparingWorkspace` in `dashboard/src/locales/{zh,en}.json`. Preview credentials, version samples, captcha substitutes and fixture layout are evidence scaffolding, not production design rules.

## Evidence and disposition — 2026-11-09

The finish reviewer returned **`ship`** in round 1 with no material findings for these two feedback states. All six captures were accepted as valid. The reviewer found readable wrapping, 44px reminder actions, visible keyboard focus, a voluntary update path, preserved Login appearance and truthful waiting copy without a percentage. No correction or second capture round was required. **Rounds used: 1/2; remaining: 1.**

Viewport labels below describe the capture settings. Saved-file dimensions are listed separately; the packet's `.png` filenames are preserved, although their image payloads are JPEG.

| Capture viewport | Login pending | Startup reminder |
| --- | --- | --- |
| Desktop, 1440px | [desktop-login.png](../review/client-prompts-20261109/round1/desktop-login.png), 1425 × 936 | [desktop-reminder.png](../review/client-prompts-20261109/round1/desktop-reminder.png), 1440 × 900 |
| Mobile, 390px | [mobile-login.png](../review/client-prompts-20261109/round1/mobile-login.png), 375 × 880 | [mobile-reminder.png](../review/client-prompts-20261109/round1/mobile-reminder.png), 390 × 844 |
| Observed browser, 1280px | [user-1280-login.png](../review/client-prompts-20261109/round1/user-1280-login.png), 1265 × 761 | [user-1280-reminder.png](../review/client-prompts-20261109/round1/user-1280-reminder.png), 1280 × 720 |

Evidence scope is **Chinese, light-mode component fixtures**. It does not validate the real MainLayout integration, real account login, captcha, content installation, dark or English appearance, delivery performance, or the whole platform. The earlier CompanyContent and ContentUpdateDrawer verdicts retain their own limits.

Builder verification reported 10 focused React tests, TypeScript checking, targeted ESLint and 82 i18n tests passing. These code checks complement the component captures; they do not turn fixture review into real-account or installation acceptance. Reusable component patterns are recorded in root `DESIGN.md` and `.impeccable/design.json`; no new global palette, font, breakpoint or production image asset was introduced.
