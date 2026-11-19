# Company membership API

Implementation reference for `codex/customer-membership-key-lifecycle`.
This describes the candidate code, not production availability. Verification
status is recorded in `customer-membership-implementation.json`; product rules
remain in [the approved design](customer-membership-key-design.html).

All paths below include `/api`. The company authority validates membership and
entitlement. An installed client forwards its locally authenticated user's
bound device session; callers cannot supply another acting user or customer.
The `user_id` fields below identify the target of a management action only.

## Membership actions

`POST /api/company-auth/membership` uses a company device-session Bearer token.
`POST /api/company-members/membership` uses the installed client's JWT and
forwards to the authority. Both accept a discriminated JSON object with
`action`, reject extra fields, and return `Cache-Control: no-store`.

| Action | Additional fields | Purpose |
| --- | --- | --- |
| `state` | None | Own membership, provenance and pending changes |
| `members`, `invitations` | None | Role-scoped team management lists |
| `invite` | `phone` | Invite an existing or independently created identity |
| `create-member` | `phone`, `username` | Invite a new company-created identity; recipient sets password |
| `revoke-invitation` | `invite_id` | Manager revokes an outstanding invitation |
| `accept` | `token` | Reserve an invitation for its verified recipient |
| `transfer` | `token`, `archive_confirmed`, `offline_confirmed` | Complete a personal member's transfer |
| `resume-invitation` | `invite_id`, same confirmation flags | Resume the caller's accepted invitation without the original token |
| `cancel-invitation` | `invite_id` | Cancel the caller's pending accepted invitation |
| `exit` | `change_id`, `expected_version`, `offline_confirmed` | Leave a team without granting a new entitlement or Key |
| `role` | `user_id`, `role` (`member` or `admin`) | Owner appoints or demotes a member administrator |
| `enable` | `user_id`, `enabled` | Enable/disable a member within the actor's role boundary |
| `ownership-request` | `user_id` | Owner requests a recipient-consented handoff |
| `ownership-accept` | `transfer_id` | Recipient accepts the handoff |
| `password-notice` | `user_id` | Ask the member to reset their own password |
| `phone` | `phone`, `challenge_id`, `sms_code` | Bind a verified phone to the current identity |
| `request-activation` | None | Request operator activation; does not grant access |

Confirmation flags default to false. An active task returns a waiting state;
unknown/offline device activity requires explicit separate confirmation.
Neither is a successful transfer. Keep the same `change_id` across manual exit
retries. Successful membership changes revoke old sessions and require a fresh
login. The client must not automatically replay business tasks.

Restricted enabled identities may use only the self-service action allowlist;
they do not gain team-management or expert/model access. Disabled identities
remain blocked. Membership protocol 1 is required after an identity changes;
unchanged legacy identities retain the documented compatibility path.

## Invitation handoff and installer

The installed-client public bridges are
`POST /api/auth/company-invitation/preview` and
`POST /api/auth/company-invitation/register`. Their authority counterparts use
`/api/company-auth/invitation/preview` and `/register`. Preview does not consume
an invitation. Registration verifies the phone and creates membership directly
in the target customer without allocating another customer, trial or Key.

`POST /api/company-auth/invitation/installer` is a public, token-authorized
form submission with `token` and `platform` (`windows-amd64` or `windows-arm64`).
It rechecks the invitation and target customer and serves an eligible published
universal installer. It neither accepts the invitation nor embeds the invitation
or a model Key into the binary. Tokens stay in the POST body; share links use a
fragment. Responses prohibit caching/referrer disclosure. Browser HTML errors
retain the HTTP error status and instruct the recipient to go back and retry.

## Password recovery and provenance

`POST /api/company-auth/password-reset` and the public client bridge
`POST /api/auth/company-password-reset` accept `username`, `phone`,
`challenge_id`, `sms_code`, `new_password`. A verified bound phone is required;
success returns 204 and invalidates company sessions. A manager's reset notice
does not authorize that manager to choose another member's password.

`POST /api/company-accounts/{account_id}/members/{member_id}/origin` requires
an operator and JSON `origin` (`personal` or `company_created`) plus 20–2000
characters of verification `evidence`. It resolves unknown legacy provenance
once; subsequent changes cannot silently overwrite confirmed provenance.

## Own-data export

`GET /api/company-members/personal-export` downloads a ZIP.
`POST /api/company-members/personal-export/local` saves it to this computer's
Downloads folder and returns `filename` and `path`; it requires a local request.
Both require the installed client's authenticated identity and a fresh authority
check before and after preparation. Restricted enabled users may export;
disabled users may not. Company roles never broaden data ownership.

The archive contains explicit credential-free profile/expert metadata, owned
conversation history and attachment references, personal business records and
their archived attachment bytes, and eligible private local/cloud workspace files.
Business records are in `business-records.json`; `business_files` in the manifest
maps archive item IDs to copied files. Copies recheck ownership and SHA-256;
missing or modified snapshot bytes fail the export instead of claiming success.
Its manifest lists copied bytes and unavailable workspaces;
an attachment reference is not proof that its file was copied. Private cloud
workspaces using the harness `CloudStorageBackend` interface are read through
explicit workspace-scoped cloud paths, without local fallback. Cross-owner
virtual-root overlaps, escaped listings and changed ownership are rejected.
Unsupported backend kinds remain listed as unavailable. Shared files without
personal archive provenance are not automatically included. Internal credential
and state directories, linked paths and overlapping other-owner workspaces are
excluded. Failed/cancelled operations clean temporary output after active file
workers finish. This limitation remains an implementation follow-up, not a
claim of complete personal-file export.
