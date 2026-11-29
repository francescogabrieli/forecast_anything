#!/usr/bin/env sh
# Create a branch holding the current tree as a single commit, for the first
# push of a new public repository. Nothing is pushed and no existing branch
# changes. Usage:
#   scripts/export_public_history.sh "Your Name" "id+login@users.noreply.github.com" [branch]
set -eu
name=${1:?author name}
email=${2:?author email, ideally the GitHub noreply address}
branch=${3:-public-main}
cd "$(dirname "$0")/.."
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Commit or discard tracked changes first." >&2
  exit 1
fi
if git show-ref --verify --quiet "refs/heads/$branch"; then
  echo "Branch $branch already exists." >&2
  exit 1
fi
tree=$(git rev-parse "HEAD^{tree}")
source=$(git rev-parse --short HEAD)
commit=$(
  GIT_AUTHOR_NAME="$name" GIT_AUTHOR_EMAIL="$email" \
  GIT_COMMITTER_NAME="$name" GIT_COMMITTER_EMAIL="$email" \
  git commit-tree "$tree" -m "Forecast Anything: initial public release

Exported from $source as a single commit."
)
git branch "$branch" "$commit"
echo "Created $branch at $commit from $source. Review it, then push it as main"
echo "of the new repository: git push <new-remote> $branch:main"
