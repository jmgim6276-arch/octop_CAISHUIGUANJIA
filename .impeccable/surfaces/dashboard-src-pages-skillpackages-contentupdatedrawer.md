---
version: 1
slug: "dashboard-src-pages-skillpackages-contentupdatedrawer"
primary_target: "dashboard/src/pages/SkillPackages/ContentUpdateDrawer.tsx"
related_targets: ["dashboard/src/pages/SkillPackages/index.tsx", "dashboard/src/pages/SkillPackages/ContentRestoreForm.tsx"]
---

# Customer content update

Mode: Operate. Extend the incumbent SkillPackages page with one company-client-only header action and an Ant Design drawer. Preserve existing palette, typography, page layout and globe branding. This is the client half of the approved company-content platform.

The drawer lets a user check the available release, read its notes and size, then explicitly install. Show installed version, pending receipts, preserved personal edits, busy progress, empty and localized retry states. Prevent an offered older version from triggering automatic downgrade. Installation may take minutes with the full resources; keep this limitation visible.

No new visual identity, raster assets or concept selection. Component-level fixture captures must be labelled as simulated data and cannot establish real account installation. Actual application/API evidence is recorded separately in docs/company-content-updates.md.

FINISH: unreviewed and undocumented is unfinished; complete finish review and document only accepted component patterns. Two automatic visual rounds are available for this new client surface; the already accepted CompanyContent operator fixes stay closed.

## Recorded component behavior

Source: `ContentUpdateDrawer.tsx`, its `SkillPackages/index.tsx` entry, and `dashboard/src/locales/{zh,en}.json`.

- The header action appears when `company_auth_mode === "client"`. Opening the drawer checks for updates. The drawer uses the incumbent Ant Design structure with a configured width of 480px and a wrapping footer action group.
- The content presents the preservation and task-completion guidance, installed version, available version, multiline release notes and download size. Release notes preserve line breaks and allow long words to wrap. Empty releases and an installed version equal to or newer than the offer receive explanatory text.
- Checking uses Spin; installation uses an information Alert and the install button's loading state. Check and install errors use translated business codes or an action-specific localized fallback. After an error, the check action remains the recovery entry. A success Alert reports the installed version and count of preserved personal edits; pending receipt synchronization has its own information Alert. These are component presentation behaviors, not proof of backend persistence or synchronization.
- The footer separates checking from explicit installation. The install action is disabled without a newer offer, while checking, or after an error. Busy work disables the entry/check actions and prevents drawer dismissal through its close control, mask or Escape key.

## Accepted visual corrections

The round-two disposition is **ship for the two reviewed corrections only**:

1. Duration disclosure: both the introductory explanation and the installing state say installation may take several minutes and ask the user to keep the app running. The same meaning is present in Chinese and English copy.
2. Readability: download size uses `Typography.Text` with its default foreground. The install/update primary button has a local `ConfigProvider` Button override: default `#b73558`, hover `#a82b4d`, active `#912140`. This is scoped to that control and does not define a new global palette or a new theme variant.

No new type ramp, raster asset, visual identity or page composition was introduced. The root design record carries only the reusable disclosure/readability pattern; these one-control color values remain here rather than becoming system primitives.

## Review evidence and boundary

Review date: 2026-11-09. Round one captures are in `../review/content-client-20261109/round1/`; round two captures are in `../review/content-client-20261109/round2/`. Round one identified the duration disclosure and contrast findings; round two resolved those two findings and returned the limited ship disposition above. The two automatic rounds are exhausted.

The captures used clearly labelled mock fixture data and establish component appearance only. The fixture was removed from the dashboard after capture and browser state was reset. The documenter made no additional capture or runtime change. Actual application/API integration remains separate in `docs/company-content-updates.md`; this visual verdict does not establish real-account installation, backend delivery, deployment, or a platform-wide accessibility audit.

## Explicit restoration extension

`ContentRestoreForm.tsx` adds a subordinate restore section within the existing drawer. Load the available history, select an older version, read its notes and size, then explicitly confirm the source version, target version and whole-device account scope. Long notes wrap. The explanation preserves personal work and tells users to stop tasks and external writes. While loading or restoring, the parent prevents concurrent updates and dismissal. An empty history explains why no target is available; failed restoration clears consent and requires reloading the history before confirmation can be enabled again. The success state reports the restored version, personal copies and pending receipt separately.

The user approved two additional desktop/mobile review rounds for this extension; **2/2 are used**. Evidence is in `../review/content-restore-20261110/round1/` (11 viewport captures) and `../review/content-restore-20261110/round2/` (six correction captures). Coverage includes 1280px desktop, 390px mobile, 768px intermediate dark theme, Chinese/English, long notes, consent, loading, empty, error, restoring and success states. Intentionally scrolled drawer captures do not claim full-page coverage. The fixture copies the real App theme and uses `prefixCls="octop"` with the actual shared styles.

Round one returned `fix`: the restore action's red text lacked contrast and the failure copy directed users to the wrong retry action. Round two returned **`ship` for these two scored fixes only**, with no material regressions observed:

- Chinese and English failures explicitly name “重新加载旧版本 / Reload older versions”, followed by renewed confirmation. Actual fixture interaction confirmed that reload clears the error and restores the unchecked consent control, while restore remains disabled until confirmation.
- Only the restore button receives a local ConfigProvider Button error-color override: light default/hover/active `#b42318` / `#9f2018` / `#861b14`; dark `#ff9c99` / `#ffb3b0` / `#ff7875`. Computed foreground/background values match the default colors. Contrast against the actual light `#ffffff` and dark `#0f1117` button surfaces is respectively 6.57/7.80/9.63 and 9.41/11.08/7.36 for these three states. The existing install action and global palette are unchanged.

The detector ran once before round one with no findings. The six targeted component tests, TypeScript and changed-file ESLint passed. Screenshots and browser interactions use labelled synthetic data, not live customer accounts or content services. The temporary viewport was reset and the isolated preview stopped. Backend restore transactions, real-page integration and release readiness have separate evidence and gates in the content-delivery document; this review does not establish those outcomes.

## Normal update file-writing guidance

The two `contentUpdates.explanation` translations now name the whole-device enrolled-account scope and ask users to save files, finish tasks, close relevant external editors and stop terminal writes before an ordinary update. Preservation and installation-duration guidance remains. Only these two strings changed; the paragraph, theme, layout, buttons and accepted restoration region remain as before.

On 2026-11-10 the user approved at most two additional rounds for this narrow copy check. **1/2 rounds used; no correction round needed.** Six valid viewport captures in `../review/update-write-guidance-20261110/round1/` cover Chinese and English at 1280×900 and 390×844, English at 320×568, and Chinese dark theme at 768×1024. The independent reviewer returned **`ship` for the new guidance only**: full text, wrapping, readability and footer reachability passed. TYPE, MATERIAL and GROUND match the incumbent UI; no new design token or component pattern is introduced.

The smallest English body measured 315px client/scroll width and 455px client / 830px scroll height; scrolling reached 375px while the footer stayed visible. These are viewport images, not full-page evidence. The single manual detector returned no findings; six component tests, 82 translation tests, TypeScript and target-component ESLint passed. The fixture uses actual components, the verbatim App theme, `prefixCls="octop"`, shared styles and labelled synthetic versions. It makes no live account, model or company-service requests. Browser warning/error logs were empty, the temporary viewport was reset, the agent tab was closed and the preview stopped. No real installation or 200% browser zoom was verified; this is not full accessibility or release acceptance. Prior restore-review budgets and verdicts remain closed.
