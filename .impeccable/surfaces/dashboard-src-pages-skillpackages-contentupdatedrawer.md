---
version: 1
slug: "dashboard-src-pages-skillpackages-contentupdatedrawer"
primary_target: "dashboard/src/pages/SkillPackages/ContentUpdateDrawer.tsx"
related_targets: ["dashboard/src/pages/SkillPackages/index.tsx"]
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
