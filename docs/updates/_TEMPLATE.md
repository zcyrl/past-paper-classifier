# <Title of the update>

- **Date:** YYYY-MM-DD
- **Branch / worktree:** `feature/<name>` → `../Classifier-worktrees/<name>`
- **Feature in FEATURES.md:** <section name>

## Linked to
Files and functions this update touches (path:function), and anything that depends on them.

-

## What changed
One paragraph someone can read cold in six months.

## Works
What you saw working, and where (screen, subject, light/dark, window or browser).

-

## Tested
- Automated: `python -m unittest discover -s tests -v`: <result>
- Manual: <exact steps you clicked through>

## Not tested
The list you will want when this breaks.

-

## Rollback
`git revert <sha>`. Mention any data or database change that a revert would not undo.
