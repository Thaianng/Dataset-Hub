# Git recover

A good repair ends with the history and files the user wanted, nothing lost on the way, and a named backup they can delete once they have looked. It goes wrong when the fix comes before the diagnosis: `git reset --hard`, `git clean -fd`, `git checkout .`, `git stash drop` or a force push removes work that git cannot bring back, and a conflict "resolved" by taking one whole side silently deletes the other person's change.

Nearly everything that was ever committed stays recoverable for weeks. Uncommitted work, and other people's commits on a remote, do not. The workflow is built around that difference.

The shell here has no editor and no prompts. Every command in this skill runs without one. Do not run a bare `git rebase -i`, `git add -p`, or `git commit` without `-m`: they wait for input that never comes.

## Workflow

### 1. Stop and look

Change nothing yet. Run the bundled report from the skill directory:

```bash
sh scripts/situation.sh /path/to/repo
```

It is read-only (no fetch, no index refresh) and prints the branch or detached HEAD, any operation in progress with the command that stops it, upstream with ahead and behind counts, what is uncommitted, stashes, existing backup refs, the recent graph and the reflog. The same by hand:

```bash
git status                                  # branch, operation in progress, conflicted paths
git log --oneline --graph --decorate -15    # the shape
git reflog -15                              # where HEAD was before each move
git stash list
git log --oneline "@{u}..HEAD"              # commits the upstream lacks, as of the last fetch
git branch -r --contains <sha>              # prints nothing: that commit is on no remote branch
```

An operation is in progress when its marker exists in the git directory: `MERGE_HEAD` (merge), `rebase-merge/` or `rebase-apply/` (rebase or am), `CHERRY_PICK_HEAD`, `REVERT_HEAD`, `BISECT_LOG`. During a rebase HEAD is detached on purpose, so do not treat that as a detached-HEAD problem.

Find out whether the commits involved are pushed, because that decides the whole approach: a commit on a remote branch has been seen by others and is undone with a new commit (`git revert`), never by rewriting. `git fetch` first if the answer matters and the network is available; it only updates remote-tracking refs.

Then state the situation in two lines before acting, so the user can correct a wrong reading while it is still free:

```
State: on feature/login, rebase onto main stopped at commit 2 of 5, conflict in auth.ts.
       2 modified files uncommitted. None of the 5 commits is pushed.
Plan:  back up, resolve auth.ts by hand, continue the rebase. Rewriting is allowed here.
```

### 2. Make a safety copy, every time

```bash
stamp=$(date +%Y%m%d-%H%M%S)
git branch "backup/$stamp"          # current commit; works on a branch, detached, or mid-operation
[ -n "$(git status --porcelain)" ] && git stash push -u -m "backup/$stamp" && git stash apply --index
```

- These two refs make every later step reversible: `git reset --keep "backup/$stamp"` puts the commits back and `git stash apply --index` puts the files back. That is what lets you try a fix at all.
- Keep the guard. With nothing to save, `git stash push` still exits 0, and the `apply` would unpack some older, unrelated stash.
- `-u` includes untracked files. Ignored files (`.env`, build output) are not saved; copy by hand any that a later command could touch.
- During a stopped rebase the branch name still points at its original tip. Back that up too: `git branch "backup/$stamp-orig" <branch>`.
- With conflicted paths the stash refuses ("needs merge"). Snapshot the working tree as a commit through a temporary index instead; this leaves the conflict state untouched:

```bash
tmp=$(mktemp -u)
tree=$(GIT_INDEX_FILE="$tmp" sh -c 'git read-tree HEAD && git add -A && git write-tree'); rm -f "$tmp"
git branch "backup/$stamp-worktree" "$(git commit-tree "$tree" -p HEAD -m "worktree snapshot $stamp")"
# later, one file back: git restore --source="backup/$stamp-worktree" --worktree -- path
```

- A patch outside the repository also works for tracked changes: `git diff HEAD --binary > "$bak/wip.patch"`, restored with `git apply "$bak/wip.patch"`. It does not contain untracked files.
- Removing a secret is the one exception: a backup branch would keep the secret reachable. Recipe 26 uses a mirror clone outside the repository.

### 3. Sort the command before running it

| Class | Commands | What can be lost |
|---|---|---|
| Safe | `status`, `log`, `diff`, `show`, `reflog`, `blame`, `fetch`, `branch <new>`, `tag <new>`, `stash push`, `commit`, `revert`, `cherry-pick`, `restore --staged`, `clean -n`, `switch` (refuses to overwrite edits) | Nothing |
| Reversible with the reflog | `commit --amend`, `reset --soft`, `reset` (mixed), `reset --keep`, `merge`, `rebase`, `pull`, `branch -f`, `branch -D` | Nothing for about 30 days, if the commits are local. Old commits stay in `git reflog` |
| Destructive | The rows below | Uncommitted work, or history other people have |

| Destructive command | What it destroys | Use instead |
|---|---|---|
| `git reset --hard` | Uncommitted changes to tracked files; no reflog for those | `git reset --keep <commit>`: moves the branch, keeps local edits, and refuses when an edit would be overwritten |
| `git checkout .`, `git checkout -- <path>`, `git restore <path>`, `git switch -f` | Unstaged edits | Step 2 first, then restore single named paths |
| `git clean -fd`, `git clean -fdx` | Untracked files, with `-x` also ignored ones, for good | `git clean -nd` and show the list; or `git stash push -u` |
| `git stash drop`, `git stash clear` | The stash (recipe 15 works only until git prunes) | Leave it and name it in the report |
| `git push --force`, `git push -f` | Commits on the remote that you never fetched | `git push --force-with-lease --force-if-includes`, on a branch only the user owns (recipe 24) |
| Amending, rebasing or resetting commits that are pushed | Every collaborator's base | `git revert` (recipe 3) |
| `git filter-branch`, `git filter-repo`, `git reflog expire`, `git gc --prune=now` | Old history and the reflog safety net itself | Only inside recipes 28 to 30, after the mirror backup |

Run a destructive command only after the user says yes to that exact command, shown with what it will remove: "May I run `git clean -fd`? It deletes these 4 untracked files: ...". "Fix it" or "clean this up" is not that yes, because nobody can agree to a loss they have not been shown. `git reset --merge` and the abort commands also drop work in some states; the recipes say when.

### 4. Pick the recipe

Read `references/recipes.md` and follow the numbered recipe; each gives the starting state, the commands, a check and the way back.

| Situation | Recipe |
|---|---|
| Undo the last commit, keep or discard its changes | 1 (inline below) |
| Wrong message or a forgotten file in the last commit; undo an amend | 2 |
| Undo a commit that is already pushed | 3 |
| Undo a merge, a pull, a reset, a finished rebase | 4, 5, 6, 7 |
| Get out of a stopped merge, rebase, cherry-pick, revert, bisect or stash pop | 8 (inline below) |
| Commit on the wrong branch; branch cut from the wrong base; edits on the wrong branch | 9, 10, 11 |
| Detached HEAD, with or without commits made there | 12 |
| Commits gone after a reset, rebase or amend; deleted branch; dropped stash | 13 (inline below), 14, 15 |
| Deleted or overwritten file; work that was staged and never committed | 16 |
| Reword, squash, fix up, reorder, drop or split local commits | 17 to 22 |
| Push rejected, branches diverged, `git pull` asks how to reconcile | 23 |
| Pushing a branch you rewrote; someone else rewrote yours | 24, 25 |
| Secret or large file committed | 26 to 30 |
| Conflicts in any of the above | step 5 and `references/conflicts.md` |
| "When did this change, and in which commit?" | `references/finding-changes.md` |

The three most common, in full:

```bash
# Undo the last commit, not pushed. Its changes stay.
git reset --soft HEAD~1            # changes left staged     (redo: git reset --soft ORIG_HEAD)
git reset HEAD~1                   # changes left unstaged   (redo: git reset ORIG_HEAD)

# Stop an operation and return to the state before it started.
git merge --abort                  # likewise: git rebase --abort, git cherry-pick --abort,
                                   #           git revert --abort, git bisect reset

# Bring back commits that "disappeared".
git reflog --date=iso -20          # find the line from just before the bad move
git branch rescue <sha>            # name it first; nothing else moves
git reset --keep <sha>             # then, if the current branch should point there again
```

Aborting discards any conflict resolution done so far, so take the step 2 snapshot first if work has gone into it. `ORIG_HEAD` is only valid until the next reset, merge or rebase; after that use the hash from the reflog.

For history edits, prefer the forms that need no editor: `git commit --amend -m`, `git reset --soft` then a new commit, `git commit --fixup` with `GIT_SEQUENCE_EDITOR=true git rebase -i --autosquash`, `git rebase --onto`, `git cherry-pick`, and a prepared rebase instruction file (recipe 17). Rewrite only commits that are not pushed, unless the user owns the branch and has said yes to the force push that follows.

### 5. Resolve conflicts as real work

A conflict means two people changed the same lines for two reasons. The resolution has to keep both reasons. Read `references/conflicts.md` before the first conflict of a session and whenever the case is not plain text in one file (rebase, renames, deletes, binary or generated files, submodules).

1. List what is conflicted: `git diff --name-only --diff-filter=U`.
2. Learn each side's intent before touching a marker. In a merge, `git log --merge --left-right --oneline -- <path>` lists the commits from each side that touched the file. Then compare each side with the common ancestor: `git diff :1:<path> :2:<path>` is what ours changed, `git diff :1:<path> :3:<path>` is what theirs changed, `git show :1:<path>` is the base itself.
3. Know which side is which. In a merge and a cherry-pick, ours is the current branch. In a rebase it is reversed: ours is the branch you are rebasing onto and theirs is your own commit being replayed.
4. Resolve hunk by hunk by editing the file so that both changes survive. `git checkout --conflict=zdiff3 -- <path>` rewrites the markers with the base version in the middle, which shows what each side did.
5. Take a whole side (`git checkout --ours -- <path>`, `--theirs`, `-X ours`) only when the other side's change is truly unwanted, and say so in the report. It is the usual way a teammate's fix vanishes with no trace in the diff.
6. Do not hand-merge lockfiles or other generated files. Resolve the source (the manifest) by hand, take either side of the generated file, and regenerate it with the tool that writes it.
7. Before continuing: `git diff --check` reports leftover markers, then `git add` the paths, then build and run the tests. A resolution that only removes markers is not verified.
8. Continue without an editor: `git commit --no-edit` for a merge, `GIT_EDITOR=true git rebase --continue`, `GIT_EDITOR=true git cherry-pick --continue`.

Two settings help. `git config rerere.enabled true` records each resolution and replays it when the same conflict returns (an aborted and retried rebase, a branch merged repeatedly); review what it replays, since it replays mistakes too. `git config merge.conflictStyle zdiff3` (git 2.35 or newer) makes every conflict show the base. Both change the repository's config, so mention them to the user and do not set them silently.

### 6. Verify and hand over

1. `git status` is clean or holds exactly the user's uncommitted work, with no operation in progress. Rerun `scripts/situation.sh`.
2. The graph is what was intended: `git log --oneline --graph --decorate -15`.
3. Prove nothing was lost, against the backup:
   - history rewritten but content meant to be equal (reword, squash, reorder, split): `git diff --quiet "backup/$stamp" HEAD && echo same-tree`
   - rebased or commits moved: `git range-diff <base> "backup/$stamp" HEAD` shows each old commit beside its new form
   - recovery: `git log --oneline --left-right "backup/$stamp...HEAD"` lists what each side has that the other lacks
   - uncommitted work: `git stash show --include-untracked --stat "stash@{0}"` against `git status --short`
4. Build and run the tests. A history that reads well and does not compile is not a repair.
5. Do not push, and never force-push, unless the user asked for that push. Say what would need pushing and with which command.
6. Report in this shape:

```
Was:      feature/login mid-rebase onto main, conflict in auth.ts, 2 files uncommitted.
Did:      resolved auth.ts keeping both the token refresh (main) and the new scope check (ours);
          continued the rebase; 5 commits replayed.
Checked:  range-diff main backup/20260412-101502-orig HEAD shows 5 commits, only auth.ts differs;
          npm test 212 passed.
Backups:  branch backup/20260412-101502, branch backup/20260412-101502-orig,
          stash@{0} "backup/20260412-101502". Delete when satisfied:
          git branch -D backup/20260412-101502 backup/20260412-101502-orig; git stash drop "stash@{0}"
Not done: nothing pushed. The branch was rewritten locally only.
```

Leave the backups in place. Deleting them is the user's call, which is why the report hands over the commands instead of running them.

## Reference files

- `references/recipes.md`: thirty numbered recipes, each with the starting state, commands, a check and the way back. Read the one the table in step 4 points to before running anything for that situation.
- `references/conflicts.md`: the resolution method in detail, ours and theirs for every operation, deletes, renames, binary and generated files, submodules, continuing and aborting, rerere. Read it at step 5.
- `references/finding-changes.md`: `git bisect` (manual and `run`), `git log -S`, `-G` and `-L`, blame, and which one answers which question. Read it when the task is to find when or where something changed. Deciding why it broke belongs to `root-cause`.
- `scripts/situation.sh`: the read-only report of step 1. POSIX sh and git only. Run it at step 1 and again at step 6.

## Done when

- The situation was stated in two lines before the first change, including whether the commits are pushed.
- A backup branch exists at the starting commit, uncommitted work was saved, and both are named in the report with the commands that delete them.
- No destructive command ran without the user's yes to that exact command.
- Every conflict was resolved from both sides' intent, no marker is left (`git diff --check`), and the build and tests ran after the resolution.
- The result was compared with the backup and the comparison is in the report.
- Nothing was pushed or force-pushed unless asked, and anything pushed was pushed with a lease.
- For a removed secret: the report says rotation is still required.
