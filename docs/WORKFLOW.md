# How to add a feature (or fix something)

Every update gets three things:

1. **Its own git worktree and branch**: a separate folder, so half-done work never breaks the app you use every day.
2. **An update note** in `docs/updates/`: what it is linked to, what works, what is tested, what isn't.
3. **A row update in [`FEATURES.md`](FEATURES.md)**: so the status page always matches the code.

When something breaks later, `git log` → the commit → its update note tells you which files to open and what
was never checked.

## Step by step

```sh
# 1. start: creates ../Classifier-worktrees/<name> on branch feature/<name>, plus the update note
tools/new_feature.sh topic-search

# 2. work in that folder
cd ../Classifier-worktrees/topic-search
python launch.py --browser        # runs this copy of the app (stop your main one first: same port 8500)

# 3. before each commit
~/.cache/past-paper-classifier/venv/bin/python -m unittest discover -s tests -v
#    then fill in docs/updates/<date>-topic-search.md and the feature's row in docs/FEATURES.md

git add -A && git commit -m "Topic search: filter the topic list as you type"
git push -u origin feature/topic-search
gh pr create --fill               # the PR template asks the same four questions

# 4. after merging, remove the worktree
cd -  &&  git worktree remove ../Classifier-worktrees/topic-search
```

The worktree shares the repo's history but not your data: `subjects/*/data/` is not in git, so a fresh worktree
has no papers. To test with real data, symlink one subject's data folder:
`ln -s "$MAIN/subjects/chem_o/data" subjects/chem_o/data` (careful: changes then hit the real database).

## The update note (copy of `docs/updates/_TEMPLATE.md`)

| Section | Answer |
|---|---|
| **Linked to** | Files and functions changed. The feature in `FEATURES.md`. Branch/worktree name. |
| **What changed** | One paragraph a future you can read cold. |
| **Works** | What you saw working, and where (screen, subject, browser/window). |
| **Tested** | Automated tests that cover it, plus manual checks with the exact steps. |
| **Not tested** | Be honest: this is the list you will need when it breaks. |
| **Rollback** | How to undo: usually `git revert <sha>`. Mention any data migration. |

## Commit messages

Start with the area: `Studio:`, `Build:`, `Extract:`, `Topics:`, `Tests:`, `Docs:`, `Tools:`. Then say what
changed for the user in plain words.
