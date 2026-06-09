# Contributing

## Branch Strategy

This repository uses a `main` -> `dev` -> `feat/...` workflow.

- `main` is the protected release branch.
- `dev` is the protected integration branch.
- Feature work starts from `dev` and uses a `feat/...` branch name.
- Feature branches open pull requests into `dev`.
- Releases open pull requests from `dev` into `main`.
- Direct pushes to `main` and `dev` are not part of the workflow and should be blocked by GitHub branch protection.

## Daily Workflow

Create a feature branch from the latest `dev`:

```bash
git fetch origin
git switch dev
git pull --ff-only origin dev
git switch -c feat/short-description
```

After the work is ready:

```bash
python -m unittest discover -s tests
python -m compileall discord_builder tests
git push -u origin feat/short-description
```

Then open a pull request:

- Base branch: `dev`
- Compare branch: `feat/short-description`

For a release, open a pull request:

- Base branch: `main`
- Compare branch: `dev`

## GitHub Protection Setup

Run this once with a GitHub account that has admin permissions on the repository:

```powershell
pwsh ./scripts/configure-branch-protection.ps1 -Repository PhastixTV/discord-server-builder-mcp
```

The script protects `main` and `dev`, requires pull requests before merging, blocks force pushes and deletions, and requires the branch policy workflow check. It is configured for solo maintainers: reviews are optional, but direct pushes to protected branches are still blocked.

If the workflow file is not merged to `dev` and `main` yet, run the setup first without required status checks:

```powershell
pwsh ./scripts/configure-branch-protection.ps1 -Repository PhastixTV/discord-server-builder-mcp -RequireBranchPolicyCheck:$false
```

After `.github/workflows/branch-policy.yml` has been merged, run the default command again to require the branch policy check.
