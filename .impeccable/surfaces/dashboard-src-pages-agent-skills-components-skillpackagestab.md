---
version: 1
slug: "dashboard-src-pages-agent-skills-components-skillpackagestab"
primary_target: "dashboard/src/pages/Agent/Skills/components/SkillPackagesTab.tsx"
related_targets: ["dashboard/src/locales/zh.json", "dashboard/src/locales/en.json"]
---

# Company skill copy guidance

Mode: Operate. Clarify the existing skill-copy modal within the incumbent rose/neutral theme and Ant Design UI. The change is limited to source-specific copy; modal styling, skill selection, overwrite control and actions retain their existing implementation. No new tokens, assets or visual direction.

## Implemented pattern

The modal keeps an information Alert with its icon above the skill selection list. When `copyPackage.created_by === "company-content"`, it displays `skills.copyCompanyUpdateHint` from the Chinese or English locale. The message says copied skills can be used in the workspace and explains the explicit installation condition: installing a company content update also updates unchanged copies, while edited skills keep the user's personal version. It makes no claim of background or immediate synchronization.

All other package sources retain `skills.copySnapshotWarning`, which explains independent workspace copies without automatic synchronization. This branch is source-confirmed only; it has no accepted screenshot in this review packet.

## Evidence and disposition — 2026-11-09

The finish reviewer returned **`ship`** for this copy change, finding truthful, readable guidance and no findings within scope. The reported detector result was `[]`. **Rounds used: 2/2; remaining: 0.** No further automatic capture or correction round is authorized.

The four accepted captures use explicitly labelled mock fixtures:

| Capture | Dimensions | Evidence |
| --- | --- | --- |
| Chinese desktop, round 2 | 1440 × 900 | [desktop.jpg](../review/company-skill-copy-20261109/round2/desktop.jpg) |
| Chinese mobile, round 2 | 390 × 844 | [mobile.jpg](../review/company-skill-copy-20261109/round2/mobile.jpg) |
| English mobile, round 2 | 390 × 844 | [mobile-en.jpg](../review/company-skill-copy-20261109/round2/mobile-en.jpg) |
| Chinese observed browser width, round 1 | 1280 × 720 | [user-1280.jpg](../review/company-skill-copy-20261109/round1/user-1280.jpg) |

Round-one `desktop.jpg` and `mobile.jpg` had invalid viewport captures and are excluded from accepted evidence. Their replacement consumed the remaining round; the valid round-one 1280px capture remains part of the accepted packet.

This verdict covers the company-package copy in the listed light-mode fixtures. It does not establish real-account behavior, installation, dark-mode appearance or 200% zoom. The CompanyContent, ContentUpdateDrawer and startup-feedback surfaces retain their earlier review boundaries and budgets. This documentation pass adds no screenshots or runtime checks; the root design record and sidecar retain their existing schema and tokens.
