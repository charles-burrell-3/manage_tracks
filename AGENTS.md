# Project Agent Rules

## Releases
- When preparing or creating a new release (or pre-release):
  1. Read the next release nickname from the first non-empty line of `release_order.md`.
  2. Delete that line from `release_order.md` so the following nickname is queued for the next release.
  3. Use that nickname in `CHANGELOG.md`, the release commit message, and the annotated git tag (e.g., `Release vX.Y.Z "<Nickname>" (Pre-Release)`).
