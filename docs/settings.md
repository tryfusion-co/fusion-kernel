# The repo's settings on GitHub

A box trusts what `approve.yml` signed on a tag `k<KREL>-<ARCH>`, whatever that file says at that tag. So **who can
make a `k` tag decides what boxes run.** No check in this repo can replace the settings below. Do them in this
order, before the first tag; read them again when somebody gets access.

**The maintainers** are Fusion's developers, the three with the Admin role here. Any one of them may make a tag and
approve a kernel, alone. When somebody joins or leaves, change the access (1) and the reviewers (5).

**Why a maintainer makes the tag by hand.** A tag rule lets roles, teams, apps or deploy keys pass, never one
workflow or one job. To let a job of ours make the tag, the rule would have to let the GitHub Actions app
pass, and that is every workflow in the repo. So no workflow makes a tag.

## 1. Access

- **Organization > Settings > Member privileges > Base permissions:** `Read` or `No permission`. With `Write`
  every member could write here, whatever this repo says.
- **Settings > Collaborators and teams:** nobody and no team with Write, Maintain or Admin but the
  maintainers, by name, with Admin. Organization owners always have Admin: each must be a maintainer.
- **Settings > Deploy keys:** none with write access. **Settings > GitHub Apps:** none that may write contents,
  workflows or Actions.
- Everybody else works by fork and pull request.

## 2. Settings > Actions > General

- **Actions permissions:** "Allow OWNER, and select non-OWNER, actions and reusable workflows"; under it tick only
  "Allow actions created by GitHub"; tick "Require actions to be pinned to a full-length commit SHA".
- **Approval for running fork pull request workflows:** "Require approval for all external contributors".
- **Workflow permissions:** "Read repository contents and packages permissions"; "Allow GitHub Actions to create
  and approve pull requests" off.
- **Artifact and log retention:** 90 days. With less, a candidate goes before its test is done. The
  organization's limit must allow it too.
- **Runners:** no self-hosted runner, here or shared by the organization with this repo.

## 3. Settings > Rules > Rulesets > New tag ruleset

- Name `kernel tags`; Enforcement status **Active**.
- **Bypass list:** "Repository admin", mode "Always allow", and nothing else. Not Write, not Maintain, no team, no
  app, no deploy key.
- **Target tags:** Add target > Include by pattern > `k*`.
- Tick **Restrict creations**, **Restrict updates**, **Restrict deletions** and **Block force pushes**.

The bypass covers all four, so a maintainer could also move or delete a tag. Never do that: use the next number.

## 4. Settings > Rules > Rulesets > New branch ruleset

- Name `main`; Enforcement status **Active**; bypass list empty.
- **Target branches:** Include default branch.
- Tick **Restrict deletions**, **Block force pushes**, **Require a pull request before merging** (0 approvals: a
  maintainer may work alone), and **Require status checks to pass** with `pr-check`. GitHub looks at the
  name of the job only; no other workflow here has a job of that name.

## 5. Settings > Environments > New environment: `approve`

- **Required reviewers:** the three maintainers; one yes is enough. Leave "Prevent self-review" off: the one who
  started the workflow may also say yes. The stop is there so that somebody reads the evidence.
- Untick "Allow administrators to bypass configured protection rules".
- **Deployment branches and tags:** "Selected branches and tags" > Add rule > Ref type **Tag** > `k*`. No branch.
- No secret, no variable.

The environment is no lock by itself: a changed `approve.yml` could leave it out. The tag rule is the lock.

## 6. Settings > Secrets and variables

- No secret for Actions, Codespaces or Dependabot. An organization's secret must not be shared with this repo.

## 7. Settings > General

- **Releases:** tick **"Enable release immutability"**, before the first release: it does not reach back. It fits, as
  each release is made once, as a draft, and becomes public when it is whole. What it adds to the tag rule: from then
  on nobody, the maintainers and our own workflow included, can change or remove a file of a public release or move its
  tag. Whoever may write here could still delete the whole release, but its tag name can never be used again. GitHub also
  signs a record of the tag, the commit and the files. Title and notes stay open to change.

## Check it

Somebody who is not a maintainer, with a test account that may write, tries
`git push origin HEAD:refs/tags/k0`. GitHub must refuse it. For a maintainer:

```
gh api --paginate repos/OWNER/NAME/rulesets --jq '.[] | [.id, .name, .target, .enforcement] | @tsv'
gh api repos/OWNER/NAME/rulesets/ID --jq '.bypass_actors, .conditions, [.rules[].type]'
gh api --paginate repos/OWNER/NAME/collaborators --jq '.[] | select(.permissions.push) | .login'
gh api repos/OWNER/NAME/environments/approve --jq '.can_admins_bypass, .protection_rules'
gh api --paginate repos/OWNER/NAME/environments/approve/deployment-branch-policies --jq '.branch_policies[] | [.type, .name] | @tsv'
gh api repos/OWNER/NAME/immutable-releases --jq .enabled
gh api repos/OWNER/NAME/actions/permissions/workflow
```
The rules must read `creation`, `update`, `deletion`, `non_fast_forward` for tags `refs/tags/k*`; the one who
may pass, one `RepositoryRole`, which the web page must show as "Repository admin"; the only logins, the maintainers'. The
environment must show one policy, `tag` and `k*`; immutable releases, `true`.
