---
name: commit-push-pr
description: >-
  Stage all changes, create a git commit (running the repository's pre-commit
  lint, format, and pytest coverage hook), push the current feature branch to
  origin, and open the GitHub Pull Request page in the browser. Use when the
  user asks to commit, push, and open a PR for this repository.
---

# Commit, Push, and Open PR

Workflow for staging changes, committing with pre-commit verification, pushing
the active feature branch to GitHub, and opening a new Pull Request in the
default browser.

## Steps

1. **Inspect Branch and Working Tree**
   - Run `git branch --show-current` and `git status --short`.
   - If the active branch is `main`, stop and ask the user before committing or
     creating a new feature branch.
   - If the working tree is clean and there are no unpushed commits, inform the
     user and stop.

2. **Stage and Commit**
   - Review `git status --short` (and `git diff --stat` if needed) to write a
     concise, descriptive commit message unless the user already supplied one.
   - Stage all intended changes and commit:
     ```bash
     git add -A
     git commit -m "<commit message>"
     ```
   - The `.githooks/pre-commit` hook runs `ruff check`, `ruff format --check`,
     and `pytest` (>= 80% coverage). Never use `--no-verify`; if the hook fails,
     fix the issue and re-run the commit.

3. **Push Feature Branch to Origin**
   - Push the current branch and set upstream tracking:
     ```bash
     git push -u origin <branch>
     ```

4. **Open Pull Request in Browser**
   - Derive the GitHub PR URL from `git remote get-url origin` (stripping a
     trailing `.git` and converting SSH `git@github.com:` to
     `https://github.com/`):
     ```text
     https://github.com/charles-burrell-3/manage_tracks/pull/new/<branch>
     ```
   - Open it in the default macOS browser:
     ```bash
     open "https://github.com/charles-burrell-3/manage_tracks/pull/new/<branch>"
     ```

5. **Confirm Completion**
   - Report the short commit SHA, commit message, pushed branch name, and the
     GitHub PR URL.
