#!/bin/sh
# Start an update in its own git worktree, with an update note ready to fill in.
#
#   tools/new_feature.sh <name>        e.g.  tools/new_feature.sh topic-search
#
# Creates  ../Classifier-worktrees/<name>  on branch  feature/<name>  (from main), and
# docs/updates/<today>-<name>.md  from the template inside it. See docs/WORKFLOW.md.
set -eu
name="${1:?usage: tools/new_feature.sh <name>   (lowercase words joined with -)}"
case "$name" in *[!a-z0-9-]*) echo "Use lowercase letters, digits and - only: $name" >&2; exit 2;; esac

root="$(git rev-parse --show-toplevel)"
dest="$(dirname "$root")/Classifier-worktrees/$name"
branch="feature/$name"
note="docs/updates/$(date +%Y-%m-%d)-$name.md"

git -C "$root" worktree add -b "$branch" "$dest" main
sed -e "s/YYYY-MM-DD/$(date +%Y-%m-%d)/" -e "s#<name>#$name#g" \
    "$root/docs/updates/_TEMPLATE.md" > "$dest/$note"

echo
echo "Worktree : $dest"
echo "Branch   : $branch"
echo "Note     : $note   (fill it in before you commit)"
echo "Next     : cd \"$dest\""
