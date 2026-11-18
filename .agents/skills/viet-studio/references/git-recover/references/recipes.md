# Recipes

Read the recipe the index in guide.md points to, before running anything for that situation. Every recipe assumes steps 1 and 2 of the workflow are done: the state is known, `backup/<stamp>` exists and uncommitted work is saved.

All commands were run with git 2.43.0 in scratch repositories built into the state each recipe describes, in a shell with no terminal and no editor. Two things were not run and are marked where they appear: `git filter-repo` (recipe 28, not installed on the test machine) and anything that depends on a hosting service (recipe 30, step 6).

Conventions:

- "Not pushed" means `git branch -r --contains <sha>` prints nothing after a `git fetch`. Recipes marked **local only** rewrite commits; on pushed commits use recipe 3 instead, unless the user owns the branch and has agreed to recipe 24.
- Quote reflog selectors, as in `"HEAD@{1}"` and `"@{u}"`, because some shells expand braces.
- `ORIG_HEAD` is where the branch was before the last reset, merge, rebase or pull. The next such command overwrites it. When in doubt, take the hash from `git reflog`.
- `git reset --keep <commit>` is the reset used everywhere here. It moves the branch like `--hard` but keeps uncommitted edits, and stops with "Entry 'x' not uptodate. Cannot merge." when an edit touches a file that differs between the two commits. It also refuses in the middle of a merge. A refusal means: save that edit first, do not switch to `--hard`. It keeps the content of staged changes but not their staging: afterwards a staged edit shows as unstaged and a staged new file as untracked (observed), so note what was staged (`git diff --cached --name-only`) before the reset and `git add` those paths again after it.
- No command opens an editor. Where git would open one, the recipe passes `-m`, `--no-edit` or `GIT_EDITOR=true`.

## Contents

Undo and redo
1. Undo the last commit
2. Change the last commit, and undo an amend
3. Undo commits that are pushed (revert)
4. Undo a merge
5. Undo a pull
6. Undo a reset, and what a hard reset really lost
7. Undo a finished rebase
8. Stop an operation in progress, including a conflicted stash pop

Work in the wrong place
9. Commit on the wrong branch
10. Branch cut from the wrong base
11. Uncommitted work on the wrong branch
12. Detached HEAD

Recover what looks lost
13. Lost commits
14. Deleted branch
15. Dropped or cleared stash
16. Deleted or overwritten file, and staged work that was never committed

Rewrite local history without an editor
17. The prepared todo file (base method)
18. Reword a commit
19. Squash commits
20. Fix up an older commit
21. Reorder or drop commits
22. Split a commit

Remotes
23. Push rejected, or branches diverged
24. Push a branch you rewrote
25. Someone else rewrote the branch you have

Remove a file or a secret from history
26. Decide the route and make the special backup
27. The secret is only in recent commits that are not pushed
28. Whole history with git filter-repo (not run here)
29. Whole history with git filter-branch (tested fallback)
30. After the rewrite: rotate, push, purge, collaborators

---

## Undo and redo

### 1. Undo the last commit

State: the last commit is wrong or premature, and it is not pushed. **Local only.**

```bash
git reset --soft HEAD~1     # commit removed, its changes stay staged
git reset HEAD~1            # commit removed, changes unstaged; files the commit added show as untracked
git reset --keep HEAD~1     # commit and its changes removed; unrelated uncommitted edits stay
```

Check: `git status --short` shows the changes (first two forms), `git log --oneline -3` no longer shows the commit.

Way back, immediately after: `git reset --soft ORIG_HEAD` after the soft form, `git reset ORIG_HEAD` after the mixed form, `git reset --keep ORIG_HEAD` after the keep form. Each returns to the same commit hash. Later, use the hash from `git reflog`.

For several commits use `HEAD~N`. If the commit is pushed, use recipe 3.

### 2. Change the last commit, and undo an amend

State: the last commit has the wrong message or is missing a file, and it is not pushed. **Local only**, because an amend replaces the commit with a new one.

```bash
git commit --amend -m "fix: reject expired tokens before hashing"     # message only
git add forgotten.txt && git commit --amend --no-edit                 # add a file, keep the message
```

Undo the amend: `git reset --soft "HEAD@{1}"`. HEAD is back on the commit from before the amend, and whatever the amend added is left staged.

### 3. Undo commits that are pushed (revert)

State: the commit is on a remote branch. A revert adds a new commit that applies the opposite change, so nobody's history is rewritten.

```bash
git revert --no-edit <sha>                      # one commit
git revert --no-edit <older>..<newer>           # every commit after <older> up to <newer>, newest first, one revert commit each
git revert --no-commit <older>..<newer> && git commit -m "Revert the export rework: breaks CSV import"   # one commit for the range
```

Check: `git log --oneline -5` shows `Revert "..."` commits and the files are back to the old content.

Way back: revert the revert, `git revert --no-edit <revert-sha>`. Git 2.43 names it `Reapply "..."`.

A revert can conflict when later commits touched the same lines. Resolve as in `conflicts.md`, then `GIT_EDITOR=true git revert --continue`, or give up with `git revert --abort`.

### 4. Undo a merge

Look first: `git show --no-patch --format='%h parents: %p' HEAD` prints two parent hashes for a merge commit. A fast-forward merge leaves no merge commit; `git reflog -3` shows it as `merge <branch>: Fast-forward`.

Not pushed, merge commit at HEAD (**local only**):

```bash
git reset --keep HEAD~1        # HEAD~1 of a merge commit is the first parent: where the branch was
```

Not pushed, fast-forward: `git reset --keep ORIG_HEAD` immediately after, or the hash from the reflog line below the merge line.

Pushed:

```bash
git revert --no-edit -m 1 <merge-sha>      # -m 1 keeps the first parent's side and undoes what the merge brought in
```

The trap after reverting a merge: git still considers the branch merged. `git merge <branch>` again answers "Already up to date." and brings nothing back. To get the work back later, revert the revert (`git revert --no-edit <revert-sha>`) and then merge any newer commits.

Merge still stopped on conflicts: `git merge --abort`.

### 5. Undo a pull

State: `git pull` just brought in commits you did not want yet. **Local only**: it moves your branch back and leaves the remote alone.

```bash
git reflog show main -3            # top entry starts with "pull"; the entry below is where the branch was
git reset --keep "main@{1}"
```

This one form works for a fast-forward pull, a merge pull and `git pull --rebase`, because the branch's own reflog gets exactly one entry per pull. (HEAD's reflog gets several during a rebase, so `"HEAD@{1}"` is wrong there.) Confirm that the top entry is the pull before using `@{1}`.

Check: `git status -sb` shows `[behind N]` again.

If the pull stopped on conflicts instead, step 1 shows whether a merge or a rebase is in progress: `git merge --abort` or `git rebase --abort`.

### 6. Undo a reset, and what a hard reset really lost

Commits removed by any reset are still in the reflog:

```bash
git reflog -5                    # the line below "reset: moving to ..." is where you were
git reset --keep "HEAD@{1}"      # or the hash from that line
```

Uncommitted work removed by `git reset --hard` (or `git checkout .`, `git restore .`) splits in two:

- Anything that had been staged with `git add` still exists as an object without a name:

```bash
git fsck --lost-found            # prints "dangling blob <sha>" for each such file content
git cat-file -p <sha>            # read one; copies are also written to .git/lost-found/other/<sha>
```

  The blob has the content and no file name. Identify it by reading it, then write it back with `git cat-file -p <sha> > path`.
- Edits that were never staged were never in git. Say so plainly and point the user to the editor's local history or their backups. Do not keep running git commands for them.

### 7. Undo a finished rebase

State: a rebase completed and the result is wrong. **Local only.**

```bash
git reset --keep ORIG_HEAD                  # immediately after the rebase
# or, any time later:
git reflog show feature -3                  # top entry: "rebase (finish): refs/heads/feature onto ..."
git reset --keep "feature@{1}"              # the entry below it is the tip from before the rebase
```

Check: `git log --oneline --graph --all -10` shows the branch on its old base. A rebase that is still stopped is ended with `git rebase --abort`.

### 8. Stop an operation in progress

Each command returns the branch and the files to the state before the operation started. Any conflict resolution done so far is discarded, so snapshot first (step 2) if work went into it.

| In progress | Stop it with |
|---|---|
| Merge, or a pull that merges | `git merge --abort` |
| Rebase, or a pull that rebases | `git rebase --abort` |
| Cherry-pick | `git cherry-pick --abort` |
| Revert | `git revert --abort` |
| Bisect | `git bisect reset` |
| `git am` | `git am --abort` |

Git refuses to start a merge when staged changes or edits to affected files are in the way ("Your local changes to the following files would be overwritten by merge"). Nothing has happened in that case and there is nothing to abort.

A conflicted `git stash pop` has no abort command. The stash entry is kept ("The stash entry is kept in case you need it again"), so the stashed work is safe. Either resolve the conflict (ours is the branch, theirs is the stash) and leave the stash for the user to drop, or back out:

```bash
git reset --merge                              # clears the conflict
git clean -n                                   # lists untracked files the pop left behind
git show --stat --format=%s "stash@{0}^3"      # the untracked files stored in the stash (this parent exists only if there are any)
# delete only the files that appear in both lists, then:
git stash branch stash-work                    # new branch at the commit the stash was made on, stash applied there and dropped
```

`git reset --merge` also discards changes that were staged before the pop (unstaged edits survive). That is one more reason for step 2.

## Work in the wrong place

### 9. Commit on the wrong branch

Not pushed, and the right branch exists (**local only** for the reset):

```bash
git switch right-branch
git cherry-pick <sha>                 # several: git cherry-pick <older>..<newer> copies every commit after <older>
git switch wrong-branch
git reset --keep HEAD~1               # HEAD~N for N commits; on a branch that tracks a remote: git reset --keep "@{u}"
```

Not pushed, and the commits should have been a new branch:

```bash
git branch new-branch                 # name the commits first, so nothing is ever unreachable
git reset --keep HEAD~2               # or "@{u}"
git switch new-branch
```

Uncommitted edits travel along in both forms.

Already pushed on the wrong branch: cherry-pick onto the right branch as above, then on the wrong branch use `git revert --no-edit <sha>` (recipe 3) instead of the reset.

Check: `git log --oneline --graph --all -10`.

### 10. Branch cut from the wrong base

State: `topic` was started from `other` and should have started from `main`. **Local only.**

```bash
git rebase --onto main other topic        # replay the commits in other..topic onto main
git range-diff "topic@{1}...topic"
```

In the range-diff output a line with `=` is a commit that was replayed unchanged, `!` is one whose content changed (expected only where a conflict was resolved), and lines with `<` or `>` are commits that exist on only one of the two bases. Way back: recipe 7.

### 11. Uncommitted work on the wrong branch

```bash
git switch right-branch          # carries the edits along when no file is in the way
```

If git answers "Your local changes to the following files would be overwritten by checkout", nothing was changed. Move the work through a stash:

```bash
git stash push -u -m "move to right-branch" && git switch right-branch && git stash pop
```

If the pop conflicts, see recipe 8.

### 12. Detached HEAD

`scripts/situation.sh` reports how many commits are reachable from HEAD and from no branch or tag. That number is what could be lost.

```bash
git switch -c rescued-work            # still detached, commits made: this keeps them, and you are now on a branch
```

Already switched away: git printed the hash when leaving ("you are leaving 1 commit behind"). If that output is gone:

```bash
git reflog -5                         # the entry below "checkout: moving from <hash> to <branch>"
git branch rescued-work "HEAD@{1}"    # or the hash
```

No commits were made while detached: `git switch <branch>` is all that is needed. Afterwards merge or cherry-pick the rescued commits to where they belong (recipe 9).

## Recover what looks lost

### 13. Lost commits

State: commits vanished after a reset, a rebase, an amend or a branch switch.

```bash
git reflog --date=iso -20             # every position HEAD has had, with times
git reflog show <branch> -10          # the same for one branch
git branch rescue <sha>               # name the commit; nothing else moves
git log --oneline --graph rescue -10  # confirm it is the right one
```

Then choose: `git reset --keep rescue` to put the current branch back on it, `git cherry-pick <sha>` for single commits, or leave `rescue` for the user. Reflog entries last 90 days by default, 30 for commits no branch reaches, and `git reflog expire` or `git gc --prune=now` ends that early. Run neither while something is missing.

### 14. Deleted branch

- The deletion printed the hash: "Deleted branch feature (was b4e9ca1)." Recreate it with `git branch feature b4e9ca1`.
- No output left: `git reflog | grep -n "feature"` finds lines such as `checkout: moving from feature to main`. The next older reflog entry after that line is the branch's last commit. `git branch feature <that hash>`.
- The branch was never checked out here, or the reflog is gone:

```bash
git fsck --no-reflogs 2>/dev/null | awk '/dangling commit/ {print $3}' | xargs -r git show --no-patch --format='%h %ci %s'
```

  This lists each unreachable tip with its date and subject. Pick the right one and `git branch feature <sha>`.
- The branch exists on the remote: `git branch feature origin/feature`.

`git branch -d` (lower case) refuses to delete a branch that is not merged. That refusal is the safe default; `-D` skips it.

### 15. Dropped or cleared stash

A dropped stash is a commit that no ref points to. It survives until git prunes unreachable objects, so act soon and do not run `git gc`.

- The drop printed the hash: "Dropped stash@{1} (51f1128...)".
- Otherwise list the candidates. Stash subjects read `WIP on <branch>: ...` or `On <branch>: <message>`:

```bash
git fsck --no-reflogs 2>/dev/null | awk '/dangling commit/ {print $3}' | xargs -r git show --no-patch --format='%h %ci %s'
```

Inspect and restore:

```bash
git show --stat --format=%s <sha>          # tracked changes in the stash
git show --stat --format=%s <sha>^3        # its untracked files, if it was made with -u
git stash store -m "recovered: important wip" <sha>     # back in the stash list
git stash apply --index                    # or leave it stored for the user
```

`git stash clear` is undone the same way, once per stash.

### 16. Deleted or overwritten file

| What happened | Command |
|---|---|
| Deleted in the working tree, deletion not committed | `git restore path` (this also discards uncommitted edits to that path) |
| Deleted by an earlier commit | `git log --oneline --diff-filter=D -- path` finds the commit, then `git restore --source=<sha>~1 -- path` |
| Need an older version | `git log --oneline --follow -- path`, look with `git show <sha>:path`, replace with `git restore --source=<sha> -- path` |
| Was staged, never committed, then wiped | `git fsck --lost-found` and `git cat-file -p <sha>` (recipe 6) |
| Never added to git | Not recoverable from git. Say so. |

`git restore --source` writes the file into the working tree as an uncommitted change (untracked if the path no longer exists in HEAD), so the user can review it before it is committed.

## Rewrite local history without an editor

All of this section is **local only**. Every recipe ends with the same check against the backup branch from step 2:

```bash
git diff --quiet backup/<stamp> HEAD && echo same-tree     # reword, squash, reorder, split: file content must be identical
git range-diff backup/<stamp>...HEAD                       # old commit beside new commit, with what changed in each
```

### 17. The prepared todo file (base method)

`git rebase -i` normally opens an editor on a list of instructions. Write that list yourself and hand it over with `GIT_SEQUENCE_EDITOR`.

```bash
base=$(git merge-base main HEAD)                  # or <sha>~1, where <sha> is the oldest commit to change
git rev-list --merges --count "$base..HEAD"       # must print 0
todo=$(mktemp)
git log --reverse --no-merges --format='pick %h %s' "$base..HEAD" > "$todo"
# edit the file at $todo with the normal file-editing capability, then:
GIT_SEQUENCE_EDITOR="cp $todo" git rebase -i "$base"
```

If the merge count is not 0, stop and ask: a plain rebase drops merge commits and replays their contents as a flat line, which is rarely what anyone wants.

The file has one line per commit, oldest first. What can be done to it:

| Edit | Effect |
|---|---|
| Move a line | Reorders the commits |
| `drop` instead of `pick`, or delete the line | Removes the commit |
| `fixup` instead of `pick` | Folds the commit into the line above and keeps that line's message |
| `squash` instead of `pick` | Same, but combines both messages. Needs `GIT_EDITOR=true` in front of the command, or it stops with "Terminal is dumb, but EDITOR unset" |
| `edit` instead of `pick` | Applies the commit, then stops so you can change it; go on with `git rebase --continue` |
| A new line `exec <command>` | Runs the command at that point; a non-zero exit stops the rebase there |

If the rebase stops on a conflict, resolve it (`conflicts.md`) and run `GIT_EDITOR=true git rebase --continue`, or return to the start with `git rebase --abort`. The path in `$todo` must not contain spaces.

### 18. Reword a commit

Last commit: `git commit --amend -m "new message"` (recipe 2).

Older commit: use recipe 17 and add one line directly below that commit's `pick` line:

```
pick 1901590 fix typo in parsr
exec git commit --amend -q -m "docs: fix typo in parser docs" -m "Second paragraph with the reason."
```

Several commits can be reworded in one run this way. The check prints `same-tree`, and the range-diff shows only "Commit message" changes.

### 19. Squash commits

```bash
git log --reverse --format='%s%n%b' HEAD~3..HEAD        # read the old messages before they are replaced
git reset --soft HEAD~3 && git commit -m "feat: add docs, cli and config"            # the last three into one
git reset --soft "$(git merge-base main HEAD)" && git commit -m "feat: parser, lexer and cli"   # the whole branch into one
```

To squash commits that are not the last ones, or not adjacent, use recipe 17 with `fixup`. The check prints `same-tree`.

### 20. Fix up an older commit

State: a small correction belongs in an earlier commit of the branch.

```bash
git add path/to/file
git commit --fixup=<sha>                                          # creates "fixup! <subject of sha>"
GIT_SEQUENCE_EDITOR=true git rebase -i --autosquash <sha>~1       # moves it under <sha> and folds it in
```

For the whole branch use `"$(git merge-base main HEAD)"` in place of `<sha>~1`. Keep the `-i`: on git 2.43, `git rebase --autosquash` without it reports success and leaves the fixup commit where it was. If a later commit changed the same lines the rebase stops on a conflict; resolve it or run `git rebase --abort`.

### 21. Reorder or drop commits

Use recipe 17: move lines to reorder, change `pick` to `drop` to remove. To drop exactly one commit there is a shorter form:

```bash
git rebase --onto <sha>~1 <sha>          # replay everything after <sha> onto its parent
```

The check is not `same-tree` after a drop: `git diff --stat backup/<stamp> HEAD` must show only what the dropped commit contained. A pushed commit is not dropped, it is reverted (recipe 3).

### 22. Split a commit

Last commit, split by file:

```bash
git reset HEAD~1                          # changes back in the working tree, nothing staged
git add cli.txt && git commit -m "feat: add cli"
git add config.txt && git commit -m "feat: add config"
```

Last commit, split inside one file. There is no `git add -p` here, so use one of two routes:

```bash
# Route A, intermediate state: usually the simplest
git reset HEAD~1
cp n.txt "$tmp/n.final"                   # $tmp is a directory outside the repository
# edit n.txt so that it contains only the first change
git add n.txt && git commit -m "change A"
cp "$tmp/n.final" n.txt && git add n.txt && git commit -m "change B"

# Route B, prepared patch
git reset HEAD~1
git diff > "$tmp/all.patch"
# copy all.patch to part1.patch and delete the hunks (each starts at a line beginning with @@) that belong to the second commit
git apply --cached --check "$tmp/part1.patch" && git apply --cached "$tmp/part1.patch"
git commit -m "change A"
git add n.txt && git commit -m "change B"
```

An older commit: recipe 17 with `edit` on that commit's line. When the rebase stops, run `git reset HEAD~1`, make the smaller commits as above, then `git rebase --continue` (no editor is needed once everything is committed).

The check prints `same-tree` in every case. Run the tests on each new commit if the split is meant to keep every commit buildable; `git rebase --exec "<test command>" <base>` does that for a whole range.

## Remotes

### 23. Push rejected, or branches diverged

State: `git push` answers `! [rejected] ... (non-fast-forward)` or `(fetch first)`, or `git pull` answers "fatal: Need to specify how to reconcile divergent branches." The remote has commits you do not have. Forcing the push would delete them.

```bash
git fetch
git status -sb                                           # for example: ## main...origin/main [ahead 1, behind 1]
git rev-list --left-right --count "HEAD...@{u}"          # ahead, then behind
git log --oneline --graph --left-right "HEAD...@{u}"     # < yours, > theirs
```

Then integrate, one of:

```bash
git rebase "@{u}"                 # your commits are not pushed and a straight line is wanted
git merge --no-edit "@{u}"        # your commits are shared, or the project merges
```

`git pull --rebase` and `git pull --no-rebase --no-edit` are the same two choices in one step. `git pull --ff-only` refuses when the branches have diverged ("Not possible to fast-forward, aborting"), which makes it a safe default when unsure. After integrating, a plain `git push` succeeds. Way back: recipe 5 or 7.

### 24. Push a branch you rewrote

State: you amended or rebased commits that were already pushed, on a branch only the user works on, and they agreed to replace the remote copy. This is a destructive command: ask with the exact command.

```bash
git push --force-with-lease --force-if-includes
```

- `--force-with-lease` refuses (`stale info`) when the remote branch moved since your last fetch.
- After a `git fetch` the lease alone no longer protects: it compares against the freshly fetched value and overwrites the other person's commit. `--force-if-includes` closes that gap and refuses with "remote ref updated since checkout" until their work is integrated.
- When it refuses, somebody else pushed. Integrate with recipe 23. Do not escalate to `--force`.

One trap when integrating: if your only change to a commit was its message, `git rebase "@{u}"` skips your version as already applied, and the reword is gone. Redo the reword afterwards.

### 25. Someone else rewrote the branch you have

State: `git fetch` shows `+ 13df338...bb3d9f7 topic -> origin/topic (forced update)`.

```bash
git log --oneline "@{u}..HEAD"            # what you have that the new upstream lacks: old upstream commits, plus any of your own
```

No commits of your own:

```bash
git reset --keep "@{u}"
```

Your own commits on top of the old upstream:

```bash
git reflog show origin/topic -2                           # entry 1 is the upstream tip from before the rewrite
git rebase --onto origin/topic "origin/topic@{1}"         # replay only the commits after the old tip
```

`git pull --rebase` reaches the same result by itself, using the remote-tracking reflog. In both forms every commit that was part of the old upstream is left behind, including one you pushed yourself that the rewrite removed. Read the `@{u}..HEAD` list first and cherry-pick anything that must survive.

## Remove a file or a secret from history

### 26. Decide the route and make the special backup

Say this to the user before anything else: a secret that reached a remote is compromised, and removing it from history does not undo that. It has to be revoked and replaced whatever happens here. The wider response belongs to the `secure-code` skill. This skill removes the secret from the repository.

Find where it is:

```bash
git log --all --oneline -S'<secret string>'              # commits that added or removed the string
git log --all --oneline -- path/to/file                  # commits that touched the file
git branch -a --contains <sha>; git tag --contains <sha> # which branches and tags carry it
```

For large files, list the biggest blobs in history:

```bash
git rev-list --objects --all | git cat-file --batch-check='%(objecttype) %(objectsize) %(objectname) %(rest)' | awk '$1 == "blob"' | sort -k2 -n -r | head -10
```

| Where it is | Route |
|---|---|
| Only in commits that are not pushed, on one branch, no tag | Recipe 27 |
| Pushed, or on several branches or tags | Recipe 28 when `git filter-repo --version` works, otherwise recipe 29; then recipe 30 |

A host that rejects a push because of a large file needs the file gone from every commit being pushed. Deleting it in a new commit is not enough.

The backup is different here. A `backup/` branch would keep the secret reachable, and recipe 29 rewrites every branch, backup branches included. Use a mirror clone outside the repository, and copy out the file itself if the application still needs it locally, because the rewrite deletes it from the working tree:

```bash
git clone --mirror . /path/outside/repo-backup.git
cp config.env /path/outside/config.env.keep
```

Delete both when the job is finished. They contain the secret.

### 27. The secret is only in recent commits that are not pushed

In the last commit (**local only**):

```bash
git rm --cached config.env                       # stop tracking; the file stays on disk
printf 'config.env\n' >> .gitignore
git add .gitignore
git commit --amend --no-edit
```

For a secret inside a file that must stay, edit the secret out, `git add` the file and amend the same way.

In an older commit of the same unpushed branch (**local only**): make the same correction, then fold it into the commit that introduced the secret.

```bash
git log --oneline --diff-filter=A -- config.env          # the commit that added the file
cp config.env /path/outside/                             # the rebase below deletes the working copy
git rm --cached config.env
printf 'config.env\n' >> .gitignore
git add .gitignore
git commit --fixup=<sha>
GIT_SEQUENCE_EDITOR=true git rebase -i --autosquash <sha>~1
cp /path/outside/config.env .                            # ignored now, so it stays out of git
```

Check: `git log --oneline -- config.env` and `git log --oneline -S'<secret string>'` both print nothing. The old commits remain in the local reflog (`git log -g --oneline -S'<secret string>'` still finds them) until step 4 of recipe 30. That is harmless as long as they were never pushed.

### 28. Whole history with git filter-repo (not run here)

`git filter-repo` is a separate tool and the one git itself recommends. It was not installed on the machine these recipes were tested on, so the commands below come from its manual and were not executed. Check them against `git filter-repo --help`, and try them on the mirror clone before the real repository.

```bash
git filter-repo --invert-paths --path config.env                       # remove a file from every commit
git filter-repo --replace-text /path/outside/replacements.txt          # each line: <secret string>==>REMOVED
git filter-repo --strip-blobs-bigger-than 10M                          # remove large files
```

According to its documentation it refuses to run on anything but a fresh clone unless given `--force`, it removes the `origin` remote so that nothing is pushed by accident, and it rewrites every branch and tag. Continue with recipe 30; its push step does not depend on remote-tracking refs.

### 29. Whole history with git filter-branch (tested fallback)

`git filter-branch` ships with git. It prints a warning that recommends filter-repo, waits about ten seconds, then runs. It is slow on large repositories and correct for this job when used as below. Start from a clean working tree and make the recipe 26 backup first.

Remove files from every branch and tag:

```bash
git filter-branch --index-filter 'git rm -q --cached --ignore-unmatch config.env big.bin' \
  --prune-empty --tag-name-filter cat -- --branches --tags
```

Replace a string inside a file in every commit:

```bash
git filter-branch --tree-filter 'if [ -f app.js ]; then sed "s/<secret string>/REMOVED_SECRET/g" app.js > app.js.tmp && cat app.js.tmp > app.js && rm app.js.tmp; fi' \
  --tag-name-filter cat -- --branches --tags
```

Both filters can go in one command. What to know:

- Use `-- --branches --tags`, not `-- --all`. With `--all` the remote-tracking refs and the stash are rewritten too, and the lease push in recipe 30 then fails with `stale info`.
- The `cat app.js.tmp > app.js` form keeps the file's mode. Moving the temporary file over it would drop an executable bit.
- A second run needs `--force` ("A previous backup already exists in refs/original/") and overwrites that backup. The mirror clone is the real backup.
- The removed file disappears from the working tree as well.
- Stashes are not rewritten. Each one still hangs off the old history. Apply and recommit them, or plan to drop them in recipe 30.
- Annotated tags stay annotated and now point at the rewritten commits.

Check:

```bash
git log --branches --tags --oneline -- config.env big.bin      # prints nothing
git log --branches --tags --oneline -S'<secret string>'        # prints nothing
git for-each-ref --format='%(refname)' refs/original           # the old history, still kept here
git status -sb                                                 # ahead and behind the remote: expected
```

### 30. After the rewrite: rotate, push, purge, collaborators

1. Rotation. Tell the user again that the secret must be revoked and replaced. The rewrite does not make the leaked value safe.
2. Push each rewritten branch and tag with a lease taken from the remote itself. This is a force push: get the user's yes for it. The lease makes the push fail if anyone pushed in the meantime.

```bash
for b in main other; do
  old=$(git ls-remote origin "refs/heads/$b" | cut -f1)
  git push --force-with-lease="$b:$old" origin "$b"
done
for t in $(git tag); do
  old=$(git ls-remote origin "refs/tags/$t" | cut -f1)
  git push --force-with-lease="refs/tags/$t:$old" origin "refs/tags/$t"
done
```

3. Verify on a fresh clone, not on the repository that was rewritten:

```bash
git clone <url> /path/outside/verify
git -C /path/outside/verify log --all --oneline -S'<secret string>'      # prints nothing
git -C /path/outside/verify log --all --oneline -- config.env big.bin    # prints nothing
```

4. Purge the local leftovers. Until this step the old commits still exist locally in `refs/original`, in stashes and in the reflog. These commands are destructive: they empty the reflog for the whole repository, so recipes 6 and 13 stop working for anything older. Run them last, after the user's yes.

```bash
git stash list                              # every entry made before the rewrite keeps the old history: drop each one
git for-each-ref --format='delete %(refname)' refs/original | git update-ref --stdin
git reflog expire --expire=now --all
git gc --prune=now --quiet
git cat-file -e <old-sha>                   # now fails: the old commit is gone from this clone
```

5. Collaborators. Every other clone still has the old history, and one merge or push from it brings the secret back. The simplest instruction is to clone again. Someone with no local work can run `git fetch` and `git reset --keep "@{u}"` instead; someone with local commits uses recipe 25.
6. The hosting service (not testable here). A force push does not delete the old commits on the server. In the test, the old commit and the secret file were still readable by hash in the bare remote after the push. Hosting services also keep pull-request refs, forks and cached views. Ask the host's support to remove the unreachable commits, and treat that as cleanup, never as a substitute for rotation.
7. Delete the mirror backup, the copied file and any replacements file. They contain the secret.
