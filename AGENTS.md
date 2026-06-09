# Agent Instructions

## Branching Strategy

Use the `main` -> `dev` -> `feat/...` workflow for all code changes.

- Do not work directly on `main`.
- Do not push directly to `main`.
- Do not push directly to `dev`.
- Start every new feature, fix, or cleanup branch from `dev`.
- Name feature branches with the `feat/...` prefix, for example `feat/add-role-preview`.
- Open pull requests from `feat/...` branches into `dev`.
- Open release pull requests from `dev` into `main`.

## Starting New Work

Before making changes for a new feature or fix:

```bash
git fetch origin
git switch dev
git pull --ff-only origin dev
git switch -c feat/short-description
```

If the current branch is already a matching `feat/...` branch for the task, continue there.

## Finishing Work

Before opening a pull request:

```bash
python -m unittest discover -s tests
python -m compileall discord_builder tests
git push -u origin feat/short-description
```

Then open a pull request with:

- base: `dev`
- compare: the `feat/...` branch

## Release Flow

Only release through a pull request from `dev` into `main`.

- base: `main`
- compare: `dev`

`main` and `dev` are protected branches. Direct pushes, force pushes, and branch deletion are blocked.
