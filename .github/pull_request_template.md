## Summary

<!-- What does this PR change and why? -->

<!-- One independently reviewable goal per PR. Company workflow: docs/development-delivery.md. -->

## Target branch

- [ ] Base is **`develop`** (feature / fix — default)
- [ ] Base is **`main`** (`release/*` or `hotfix/*` only)
- [ ] Base is an unmerged dependency branch; prerequisite PR: <!-- URL; retarget to develop after it merges -->
- [ ] `git diff --stat <base>...HEAD` contains only this goal, without unrelated prerequisite changes

## Type of change

- [ ] Bug fix
- [ ] New feature
- [ ] Breaking change
- [ ] Documentation
- [ ] Refactor / chore
- [ ] Release / hotfix

## Test plan

<!-- How did you verify this? Include commands run (e.g. `make all`). -->

- [ ] Required platform gate passed (`make all`, or the Windows `dev.cmd check --format` commit hook)
- [ ] Behavior tests or documentation link/fact checks completed, as appropriate
- [ ] CI result and any blocked/skipped checks are reported separately from local checks

## Checklist

- [ ] Updated `CHANGELOG.md` (if user-facing)
- [ ] README / docs updated (if needed)
