#!/bin/sh
# Read-only situation report for a git repository. POSIX sh and git only.
#
#   sh situation.sh [repo-dir]
#
# Prints: HEAD and branch, any operation in progress (merge, rebase, cherry-pick,
# revert, bisect, am), upstream and ahead/behind as of the last fetch, what is
# uncommitted, stashes, existing backup refs, the recent graph and the reflog.
#
# It changes nothing: no fetch, no checkout, and GIT_OPTIONAL_LOCKS=0 stops
# "git status" from rewriting the index. Ahead/behind numbers are therefore only
# as fresh as the last fetch.
#
# Exit 0: report printed. Exit 2: not a git repository.

export GIT_OPTIONAL_LOCKS=0
dir=${1:-.}
cd "$dir" 2>/dev/null || { echo "situation: cannot enter $dir" >&2; exit 2; }
top=$(git rev-parse --show-toplevel 2>/dev/null) || { echo "situation: $dir is not inside a git work tree" >&2; exit 2; }
cd "$top" || exit 2
gp() { git rev-parse --git-path "$1"; }
sha() { git rev-parse --short "$1" 2>/dev/null; }

echo "== Repository"
echo "root:    $top"
echo "git:     $(git --version | sed 's/git version //')"

echo
echo "== HEAD"
branch=$(git symbolic-ref --quiet --short HEAD 2>/dev/null)
if ! git rev-parse --verify --quiet HEAD >/dev/null; then
  echo "branch:  ${branch:-?} (no commits yet)"
elif [ -n "$branch" ]; then
  echo "branch:  $branch"
  echo "commit:  $(git log -1 --format='%h %s (%cr)')"
elif [ -d "$(gp rebase-merge)" ] || [ -d "$(gp rebase-apply)" ]; then
  echo "branch:  none while the rebase or am below is stopped (HEAD is detached until it finishes)"
  echo "commit:  $(git log -1 --format='%h %s (%cr)')"
else
  echo "branch:  none, HEAD is detached"
  echo "commit:  $(git log -1 --format='%h %s (%cr)')"
  n=$(git rev-list --count HEAD --not --branches --remotes --tags 2>/dev/null)
  echo "note:    $n commit(s) reachable from HEAD are on no branch, remote branch or tag"
fi

echo
echo "== Operation in progress"
op=0
if [ -f "$(gp MERGE_HEAD)" ]; then
  op=1; echo "merge:        merging $(sha MERGE_HEAD) into ${branch:-HEAD}    (stop it: git merge --abort)"
fi
for d in rebase-merge rebase-apply; do
  p=$(gp "$d")
  [ -d "$p" ] || continue
  op=1
  if [ -f "$p/applying" ]; then
    echo "am:           applying patches    (stop it: git am --abort)"
    continue
  fi
  name=$(sed 's|^refs/heads/||' "$p/head-name" 2>/dev/null)
  onto=$(cut -c1-7 "$p/onto" 2>/dev/null)
  orig=$(cut -c1-7 "$p/orig-head" 2>/dev/null)
  step=$(cat "$p/msgnum" 2>/dev/null || cat "$p/next" 2>/dev/null)
  last=$(cat "$p/end" 2>/dev/null || cat "$p/last" 2>/dev/null)
  echo "rebase:       ${name:-?} onto ${onto:-?}, step ${step:-?} of ${last:-?}, original tip ${orig:-?}    (stop it: git rebase --abort)"
  if git rev-parse --verify --quiet REBASE_HEAD >/dev/null; then
    echo "              stopped at: $(git log -1 --format='%h %s' REBASE_HEAD)"
  fi
done
if [ -f "$(gp CHERRY_PICK_HEAD)" ]; then
  op=1; echo "cherry-pick:  picking $(git log -1 --format='%h %s' CHERRY_PICK_HEAD)    (stop it: git cherry-pick --abort)"
fi
if [ -f "$(gp REVERT_HEAD)" ]; then
  op=1; echo "revert:       reverting $(git log -1 --format='%h %s' REVERT_HEAD)    (stop it: git revert --abort)"
fi
if [ -f "$(gp BISECT_LOG)" ]; then
  op=1; echo "bisect:       started from $(cat "$(gp BISECT_START)" 2>/dev/null)    (stop it: git bisect reset)"
fi
[ "$op" = 0 ] && echo "none"

echo
echo "== Upstream (as of the last fetch)"
if [ -z "$branch" ]; then
  echo "no branch, so no upstream"
elif up=$(git rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null); then
  set -- $(git rev-list --left-right --count "HEAD...$up")
  echo "upstream: $up    ahead $1, behind $2"
  if [ "$1" -gt 0 ]; then
    echo "not pushed (newest first, at most 10):"
    git log --oneline -n 10 "$up..HEAD" | sed 's/^/  /'
  fi
else
  echo "upstream: none set for $branch"
  if git rev-parse --verify --quiet HEAD >/dev/null; then
    r=$(git branch -r --contains HEAD 2>/dev/null | sed 's/^ *//' | tr '\n' ' ')
    echo "remote branches containing HEAD: ${r:-none}"
  fi
fi

echo
echo "== Uncommitted"
st=$(git status --porcelain 2>/dev/null)
if [ -z "$st" ]; then
  echo "clean"
else
  printf '%s\n' "$st" | awk '
    { x = substr($0, 1, 1); y = substr($0, 2, 1); xy = x y }
    xy == "??" { untracked++; next }
    xy == "DD" || xy == "AA" || x == "U" || y == "U" { unmerged++; next }
    { if (x != " ") staged++; if (y != " ") unstaged++ }
    END { printf "staged %d, unstaged %d, untracked %d, unmerged (conflicted) %d\n", staged, unstaged, untracked, unmerged }'
  printf '%s\n' "$st" | sed -n '1,25p' | sed 's/^/  /'
  total=$(printf '%s\n' "$st" | wc -l | tr -d ' ')
  [ "$total" -gt 25 ] && echo "  ... $((total - 25)) more"
fi

echo
echo "== Stashes"
if git rev-parse --verify --quiet refs/stash >/dev/null; then
  git stash list | sed -n '1,5p' | sed 's/^/  /'
  total=$(git stash list | wc -l | tr -d ' ')
  [ "$total" -gt 5 ] && echo "  ... $((total - 5)) more"
else
  echo "none"
fi

echo
echo "== Backup refs"
b=$(git for-each-ref --format='  %(refname:short) %(objectname:short) %(creatordate:relative)' 'refs/heads/backup' 'refs/tags/backup' 2>/dev/null)
if [ -n "$b" ]; then printf '%s\n' "$b"; else echo "none"; fi

if git rev-parse --verify --quiet HEAD >/dev/null; then
  echo
  echo "== Graph (last 12 from HEAD${up:+ and $up})"
  git log --oneline --graph --decorate -n 12 HEAD ${up:+"$up"} | sed 's/^/  /'

  echo
  echo "== Reflog (last 12 moves of HEAD)"
  git reflog -n 12 2>/dev/null | sed 's/^/  /'
fi
exit 0
