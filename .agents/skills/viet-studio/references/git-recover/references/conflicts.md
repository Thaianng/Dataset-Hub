# Resolving conflicts

Read this at step 5 of the workflow, before the first conflict of a session and whenever the case is more than plain text in one file. Commands were run with git 2.43.0 in scratch repositories stopped in each state described, in a shell with no editor. The package-manager commands in section 8 other than npm were not run and are marked.

## Contents

1. See what is conflicted
2. Which side is ours and which is theirs
3. Understand both sides before editing
4. Resolve a content conflict
5. Taking a whole side, and why it is rarely right
6. Deleted on one side, renamed on one side
7. Binary files
8. Lockfiles and other generated files
9. Submodules
10. Continue without an editor
11. Rebase specifics
12. Abort, redo one file, retry
13. rerere and zdiff3
14. Verify

## 1. See what is conflicted

```bash
git status                                  # names each case in words: both modified, deleted by us, ...
git diff --name-only --diff-filter=U        # only the conflicted paths
git ls-files -u                             # the three versions git holds for each: stage 1 base, 2 ours, 3 theirs
```

Files that merged cleanly are already staged. Only the paths in the second command need work. In `git status --short` a conflicted path has `U` in its code (`UU` both modified, `DU` deleted by us).

## 2. Which side is ours and which is theirs

"Ours" is always what HEAD was when the operation stopped. What HEAD is differs per operation, and rebase is the one that surprises.

| Operation | Ours: `:2:path`, `--ours`, the `<<<<<<<` half | Theirs: `:3:path`, `--theirs`, the `>>>>>>>` half | Base: `:1:path` |
|---|---|---|---|
| `git merge X`, pull that merges | The branch you are on | X, the branch coming in | Common ancestor |
| `git rebase X`, pull that rebases | X plus your commits replayed so far | Your own commit being replayed (`REBASE_HEAD`) | That commit's parent |
| `git cherry-pick C` | The branch you are on | C (`CHERRY_PICK_HEAD`) | C's parent |
| `git revert C` | The branch you are on | C's parent, the state without the change | C itself |
| `git stash pop` or `apply` | The branch you are on | The stashed work | The commit the stash was made on |

So "keep my changes" means ours in a merge and theirs in a rebase. Check the table every time instead of trusting the word.

## 3. Understand both sides before editing

The goal is one sentence per side: what was this change for?

```bash
# during a merge: the commits from each side that touched the file (< ours, > theirs)
git log --merge --left-right --oneline -- app.js

# during a rebase: the commit being replayed, and what the new base did to the file meanwhile
git show --stat --format='%h %s' REBASE_HEAD
git log --oneline "$(git merge-base REBASE_HEAD HEAD)..HEAD" -- app.js

# during a cherry-pick: the commit being applied
git show --stat --format='%h %s' CHERRY_PICK_HEAD

# in every case: each side against the common ancestor
git diff :1:app.js :2:app.js        # what ours changed
git diff :1:app.js :3:app.js        # what theirs changed
git show :1:app.js                  # the base version itself
```

On git 2.43 `git log --merge` works only during a merge; in a rebase it fails with "fatal: --merge without MERGE_HEAD?", which is why the rebase form above exists. Read the commit messages and, when they are thin, the full commits with `git show <sha>`.

## 4. Resolve a content conflict

Rewrite the markers so that the base is visible. It turns "two different lines" into "two edits of one line":

```bash
git checkout --conflict=zdiff3 -- app.js
```

      for (const i of items) {
    <<<<<<< ours
        sum += i.price - i.discount;
    ||||||| base
        sum += i.price;
    =======
        sum += i.price * i.qty;
    >>>>>>> theirs
      }

Ours added a discount. Theirs added a quantity. Neither is wrong and the result has to do both, which neither half of the conflict contains:

```
    sum += (i.price - i.discount) * i.qty;
```

That is what resolving hunk by hunk means: for each hunk, decide what the code should do given both intents, write that, and delete all the marker lines. If the two intents contradict each other (one side removed the feature the other side extended), stop and ask the user. That is a product decision and not a git one.

Then:

```bash
git diff --check          # prints "app.js:4: leftover conflict marker" and exits 2 while any marker remains
git add app.js            # marks the path resolved
```

## 5. Taking a whole side, and why it is rarely right

```bash
git checkout --ours -- path        # the whole file as ours had it
git checkout --theirs -- path      # the whole file as theirs had it
```

This is correct when the other side's change to that file is truly unwanted, or for files that cannot be combined (sections 7 and 8). Otherwise it deletes someone's work, and the final diff shows nothing odd, so no reviewer catches it. Say in the report which files were taken whole and why.

Two merge options do the same for a whole merge, and they are different from each other:

| Option | What it does | Result in the test |
|---|---|---|
| `git merge -X ours X` (or `-X theirs`) | Merges normally, but every conflicting hunk silently goes to one side | X's new file arrived; the conflicting line kept only our version; no conflict was reported |
| `git merge -s ours X` | Ignores X's content completely and still records X as merged | None of X's changes arrived, and `git log main..X` is empty, so git will never offer them again |

Use neither to make a conflict go away. `-s ours` in particular throws away a branch while marking it as done.

## 6. Deleted on one side, renamed on one side

Modify/delete: git reports `CONFLICT (modify/delete): util.txt deleted in HEAD and modified in feature. Version feature of util.txt left in tree.` and `git status` says "deleted by us".

```bash
git diff :1:util.txt :3:util.txt     # what the other side changed in the file we deleted
git add util.txt                     # keep the file, with their change
git rm util.txt                      # or: confirm the deletion
```

Before choosing `git rm`, find out why it was deleted. If the code moved into another file, their change has to be ported there by hand, or it is lost.

Rename on one side, edit on the other: git follows the rename and applies the edit to the new name without a conflict. In the test, a file renamed on main received the line that the feature branch had changed under the old name. Check that this happened (`git status` lists the new name as modified) instead of assuming it. When the renamed file was also heavily rewritten, git may not recognise the rename; it then looks like a modify/delete on the old name, and the edit has to be ported to the new file by hand.

## 7. Binary files

Git prints "warning: Cannot merge binary files" and writes no markers. Put both versions side by side, decide which one is wanted, and take it whole:

```bash
git show :2:logo.bin > logo.ours.bin
git show :3:logo.bin > logo.theirs.bin
git checkout --theirs -- logo.bin && git add logo.bin     # or --ours
rm logo.ours.bin logo.theirs.bin
```

If it is not obvious which is newer or intended (two people edited the same image or document), ask the user. A binary cannot be merged, only chosen.

## 8. Lockfiles and other generated files

Never edit conflict markers out of a lockfile by hand. The result parses and can still describe a dependency tree that no install would produce. Resolve the file a human owns, then let the tool rewrite the generated one.

```bash
# 1. resolve the manifest by hand like any other source file
git add package.json
# 2. take either side of the lockfile, just to have a valid file
git checkout --ours -- package-lock.json
# 3. regenerate it from the resolved manifest, then stage it
npm install --package-lock-only
git add package-lock.json
```

Tested with npm 11.19.0: after step 3 the lockfile contained the dependencies added by both branches. Take the side of the branch being integrated into (ours in a merge into main, ours in a rebase onto main, theirs when merging main into a feature branch), so versions the team already settled on stay as they are.

The same three steps apply to other package managers. These regeneration commands were not run here; check them against the installed tool: `pnpm install --lockfile-only`, `yarn install`, `cargo generate-lockfile`, `poetry lock`, `uv lock`, `go mod tidy`.

Treat every other generated file the same way: snapshots, compiled CSS, generated API clients, bundled output. Take one side, rerun the generator, stage the result. If the file should not be in the repository at all, mention it in the report; removing it is a separate change.

## 9. Submodules

A submodule conflict means the two sides point the submodule at different commits, neither of which contains the other. Git reports `CONFLICT (submodule): Merge conflict in lib`, and `git ls-files -u` shows three entries with mode 160000.

```bash
git -C lib checkout <sha>        # the commit the superproject should use
git add lib
```

Which commit is a question for whoever owns the submodule. Usually it is one that contains both sides' work, which may first have to be made by merging inside the submodule.

## 10. Continue without an editor

| Operation | Command |
|---|---|
| Merge | `git commit --no-edit` |
| Rebase | `GIT_EDITOR=true git rebase --continue` |
| Cherry-pick | `GIT_EDITOR=true git cherry-pick --continue` |
| Revert | `GIT_EDITOR=true git revert --continue` |
| Stash pop | Nothing to continue. `git add` the resolved paths; the stash entry is still there and stays for the user to drop |

Without the prefix, `git merge --continue` and `git rebase --continue` stop with "error: Terminal is dumb, but EDITOR unset". `GIT_EDITOR=true` accepts the prepared commit message unchanged.

## 11. Rebase specifics

- A rebase replays commits one at a time and can stop once per commit. `git status` shows "Last command done" and "Next command to do"; `scripts/situation.sh` shows "step 2 of 5".
- `git rebase --skip` drops the commit being replayed. That is right only when its change is already on the new base.
- If your resolution leaves the files identical to the new base, `--continue` drops that commit without a message and moves on. Count the commits afterwards.
- After the rebase, compare every commit with its old form:

```bash
git range-diff main backup/<stamp> HEAD
```

  `=` means replayed unchanged, `!` means the content differs. Expect `!` exactly on the commits where you resolved a conflict, and read those diffs.
- To prove each replayed commit still passes, run the project's test command at every step:

```bash
git rebase --exec "npm test" main
```

  The rebase stops at the first failure ("warning: execution failed"). Fix the commit, amend it, rerun the check yourself, then `git rebase --continue`. Continuing does not rerun the failed command, so an unfixed commit passes through if you skip the rerun.

- The same conflict returning commit after commit is a sign to change approach: turn on rerere (section 13), squash the branch first (recipe 19 in `recipes.md`) and rebase one commit, or merge instead of rebasing.

## 12. Abort, redo one file, retry

```bash
git checkout -m -- app.js                    # throw away my resolution of this file and bring the markers back (works even after git add)
git checkout --conflict=zdiff3 -- app.js     # the same, with the base shown
```

Abort the whole operation with `git merge --abort`, `git rebase --abort`, `git cherry-pick --abort` or `git revert --abort`. Each returns to the state before the operation and discards all resolution work, so snapshot first (step 2 of the workflow) if any of it is worth keeping.

A merge that was already committed with a bad resolution and is not pushed: `git reset --keep ORIG_HEAD` immediately after, or `git reset --keep HEAD~1`, then merge again. If it is pushed, see recipe 4.

## 13. rerere and zdiff3

`git config rerere.enabled true` makes git remember how each conflict was resolved and apply the same resolution when the identical conflict comes back.

- At the conflict: "Recorded preimage for 'app.js'". At the commit: "Recorded resolution for 'app.js'."
- Next time: "Resolved 'app.js' using previous resolution." The file content is resolved, but the path is still listed as unmerged. Review it and `git add` it yourself.
- `git rerere status` lists the files it is tracking, and `git rerere diff` shows the resolution so far.
- A remembered resolution that was wrong is replayed just as faithfully. Remove it and start over on that file:

```bash
git rerere forget app.js && git checkout -m -- app.js
```

zdiff3 can be set for one command without touching the config:

```bash
git -c merge.conflictStyle=zdiff3 merge feature
```

The markers then carry the base between `|||||||` and `=======`, as in section 4. `git config merge.conflictStyle zdiff3` makes it permanent for the repository and needs git 2.35 or newer.

## 14. Verify

1. `git diff --check` prints nothing and `git diff --name-only --diff-filter=U` prints nothing.
2. The project builds and its tests pass. Run them before the `--continue` or the merge commit, while the conflict is still easy to reopen with `git checkout -m`.
3. Read the staged result once as a reviewer would: `git diff --staged` during a merge shows everything the merge brings in, including your resolutions.
4. After the operation finishes, compare with the backup as in step 6 of the workflow.
5. In the report, list each conflicted file with one line on how it was resolved: both changes kept, one side taken and why, or regenerated.
