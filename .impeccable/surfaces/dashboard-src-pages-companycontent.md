---
version: 1
slug: "dashboard-src-pages-companycontent"
primary_target: "dashboard/src/pages/CompanyContent"
related_targets: ["dashboard/src/pages/CompanyAccounts/index.tsx"]
---

# Company content administration

Scope: extend the existing company authority console with a Content tab. Mode: Operate. The existing neutral surfaces, rose accent, globe brand and Ant Design controls remain the visual authority. This is a specified functional extension; no new visual identity or concept selection.

## Direction contract
THESIS: One content workspace takes an operator from an editable draft to a tested release and customer update receipts.
OWN-WORLD: Existing company console tokens, system type, flat divided lists and familiar forms.
STORY: Select a draft, choose a skill or expert, edit, review changes, publish a test version, then promote it.
FIRST VIEWPORT: Existing company header and navigation; content title and import action; draft selector above a searchable content list and editor. Release history and device receipts are adjacent tabs. Mobile shows one column, with a back action from the editor. Signature interaction: content selection exposes its editable source and dependent packages in place.
FORM: Existing console extension; seed key: incumbent-company-content-20261109. Standard focus, restrained native state transitions and reduced-motion support.
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance

Required evidence: desktop, mobile and user viewport; loading, empty, error/retry, editor, release confirmation and receipts. Two visual rounds shared by builder and reviewer. No new raster assets.

## Built surface record — 2026-11-09

The Content tab is an administrator entry inside the existing CompanyAccounts console and inherits its theme provider, header, scroll container and responsive controls. Content drafts use a flat divided list beside an editor on desktop; at 767px and below, selection opens a single-column editor with an explicit back action. Primary content tabs are drafts, releases and customer update receipts. Unsaved or busy edits lock context-switching controls, including the parent console tabs.

Source editing uses a labelled resource selector and an accessible 16-row textarea, with the scoped editor rule enforcing a 340px minimum height and vertical resizing. These are editor-specific dimensions, not a new shared field-height token. The source uses the system monospace stack; the rest of the surface retains incumbent system type. Source loading failures expose a retry action. Known API error codes resolve to translated messages; otherwise action-specific localized fallback copy is used. Refresh/retry uses the load failure fallback.

Release preview shows added/changed/removed files in collapsible groups. Release notes have a visible required label, a reason for filling them in, `aria-required` and a linked hint. The test-release action is disabled until notes contain non-whitespace text. Modal depth and semantic control states remain Ant Design conventions. No new visual world, font, or shipping raster was introduced.

### Evidence and review boundary

Current source and preview evidence: `../review/content-platform-20261109/round3/mobile-source.png`, `../review/content-platform-20261109/round3/desktop-source.png`, `../review/content-platform-20261109/round3/user-1280-source.png`, and `../review/content-platform-20261109/round3/desktop-preview.png`. Final error-copy and mobile preview evidence: `../review/content-platform-20261109/round4/desktop-error.png`, `../review/content-platform-20261109/round4/mobile-error.png`, and `../review/content-platform-20261109/round4/mobile-preview.png`. The intermediate `round3/mobile-preview.png` capture is excluded because its resize state was invalid.

Round 2 identified three findings. Round 3 resolved the source editor height and required release-notes explanation; round 4 records the remaining localized error-copy correction. The finish reviewer's round 4 disposition is `ship`, limited to the corrected refresh-failure copy and the valid mobile release-preview capture. The earlier source-height correction remains accepted. This is a disposition of those reviewed fixes only: the evidence covers this company content admin extension and does not establish client installation, live deployment or whole-platform release readiness.

Shared documentation: [project DESIGN.md](../../DESIGN.md) and [project design sidecar](../design.json). Account management retains its existing [local design boundary](../../dashboard/src/pages/CompanyAccounts/DESIGN.md).
