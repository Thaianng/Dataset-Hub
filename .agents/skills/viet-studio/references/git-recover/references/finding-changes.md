# Finding when something changed

Read this when the task is to find the commit where a behaviour, a line, a string or a file changed. It covers the mechanics. Working out why that commit broke something, and proving it, belongs to the `root-cause` skill. Commands were run with git 2.43.0 on a scratch repository with a planted regression, an untestable commit, a renamed file, a reindented function and a function moved between files.

## Contents

1. Which tool answers which question
2. Bisect
3. Search history for a string or pattern
4. History of a function or a range of lines
5. Blame
6. Files: added, deleted, renamed, old versions
7. Where a commit ended up

## 1. Which tool answers which question

| Question | Tool | Needs |
|---|---|---|
| Which commit turned a passing check into a failing one? | `git bisect` | A check you can run, one good commit, one bad commit |
| Which commit added or removed this exact string? | `git log -S` | The string |
| Which commits changed any line that matches this pattern? | `git log -G` | A regular expression |
| How did this function or these lines get to their current form? | `git log -L` | A file and a function name or line range |
| Which commit last touched each line? | `git blame` | A file |
| When was this file added, deleted or renamed? | `git log --diff-filter`, `--follow` | The path |
| Which commits talk about X in their message? | `git log --grep` | A word |
| Is this commit in that branch or release? | `git branch --contains`, `git tag --contains` | The hash |

Start with the cheapest tool that can answer. A string search takes seconds; a bisect that builds the project takes minutes per step.

## 2. Bisect

Bisect checks out commits halfway between a good and a bad one until one commit is left. It needs a clean working tree, because it checks out many commits (do step 2 of the workflow first), and it leaves the repository in a bisect state until `git bisect reset`.

Automatic, with a check command:

```bash
git bisect start HEAD v1.4.0                 # bad commit first, then the last known good one
git bisect run sh /path/outside/check.sh
git bisect log                               # the decisions taken, for the report
git bisect reset                             # back to the branch you started on
```

The run ends with a line like `9f318ab... is the first bad commit`. The check's exit code is the verdict:

| Exit code | Meaning |
|---|---|
| 0 | Good |
| 1 to 124, 126, 127 | Bad |
| 125 | Cannot be tested here; skip this commit |
| 128 and above | Abort the bisect |

```sh
#!/bin/sh
# check.sh: keep it outside the repository, because bisect changes the files inside it
npm run build >/dev/null 2>&1 || exit 125    # a commit that does not build is skipped, not blamed
npx vitest run src/search.test.ts
```

Without the 125 guard, a commit that fails for an unrelated reason is reported as the culprit. In the test repository the planted bug sat two commits after one that could not run at all; with the guard, bisect skipped that commit and named the right one.

Manual, when the check cannot be scripted:

```bash
git bisect start
git bisect bad                    # the current commit shows the problem
git bisect good v1.4.0
# git checks out a commit: test it, then answer with one of
git bisect good
git bisect bad
git bisect skip                   # cannot tell at this commit
git bisect reset
```

To find where something stopped being true in the other direction (when was this fixed, when did this file go away), name the two states yourself. The check exits 0 for the old state:

```bash
git bisect start --term-old=broken --term-new=fixed
git bisect fixed HEAD
git bisect broken <sha>
git bisect run test -f BROKEN            # prints "<sha> is the first fixed commit"
git bisect reset
```

Notes:

- Bisect assumes the state changes once between the two ends. A check that flips back and forth (a flaky test) gives a wrong answer with full confidence. Make the check deterministic first.
- When skipped commits sit next to the boundary, git reports a set of candidate commits instead of one (documented behaviour, not reproduced in the test). Report the set.
- If the session is interrupted, `scripts/situation.sh` shows "bisect: started from <branch>", and `git bisect reset` cleans up.

## 3. Search history for a string or pattern

```bash
git log --oneline -S'timeout'                 # commits where the number of occurrences of the string changed
git log --oneline -G'timeout'                 # commits whose diff has an added or removed line matching the regex
```

The difference matters. In the test repository `timeout=30` was added in one commit, changed to `timeout=60` in a second and removed in a third. `-S'timeout'` listed the first and third only, because in the second the string occurs once before and once after. `-G'timeout'` listed all three. Use `-S` for "where did this appear or disappear" and `-G` for "every time a line like this was touched".

Useful additions:

```bash
git log --oneline -S'timeout=30' -p                       # show the matching diffs
git log --oneline --all --reverse -S'x + 2' | head -1     # the first commit, on any branch, that introduced the string
git log --oneline -S'timeout' -- src/config/              # limit to a path
git log --oneline -i --grep='timeout'                     # search commit messages instead of content
```

`-S` takes a literal string, so quote it and do not escape regex characters. Searching for a secret this way puts the secret in the shell history; prefer a short unique fragment of it.

## 4. History of a function or a range of lines

```bash
git log --oneline -L 40,80:src/search.ts              # every commit that changed lines 40 to 80, with the diff of just that range
git log --oneline -L :computeTotal:src/billing.ts     # the same for one function, found by name
git log --oneline -s -L 1,1:config.ini                # -s hides the diffs and leaves the list of commits
```

`-L` follows the lines back through renames of the file: in the test, the history of line 1 of `config.ini` continued into the commits made when the file was still called `settings.ini`. It does not follow code that moved to a different file; the history stops at the commit that created it there. Use `git blame -C` (next section) to cross that gap.

The `:name:` form depends on git recognising function headers in that language. If it says the function cannot be found, use line numbers.

## 5. Blame

```bash
git blame -s path                         # commit per line; -s leaves out author and date
git blame -L 40,60 path                   # only these lines
git blame -w path                         # ignore whitespace-only changes
git blame -w -C path                      # also look through moves and copies from other files
```

What the options did in the test:

- A commit that only reindented a function took over every reindented line in plain blame. With `-w` those lines went back to the commit that wrote them.
- After a function was moved to a new file, plain blame gave every line to the move commit. With `-C` each line showed its original commit and the file it came from. `-C` needs a block of some size to recognise a move: three short lines were not detected, a five-line function was.

Stepping past a commit that is not the real origin:

```bash
git blame <sha>^ -- path                  # blame the file as it was just before <sha>
git blame --ignore-rev <sha> path         # blame as if <sha> (a formatter run, for example) never happened
```

A hash printed with a leading `^` is the oldest commit in the range: the line has been that way since the start.

Blame names the last commit to touch a line, which is often not the commit that introduced the behaviour. Follow up with `git show <sha>` and, if that commit only moved or reformatted the line, step past it as above.

## 6. Files: added, deleted, renamed, old versions

```bash
git log --oneline --diff-filter=A -- path        # the commit that added the file
git log --oneline --diff-filter=D -- path        # the commit that deleted it
git log --oneline --follow -- path               # full history, continuing across renames
git show <sha>:path                              # the file's content at that commit
```

Without `--follow`, `git log -- path` stops at the commit that gave the file its current name. In the test it listed 2 commits for a renamed file where `--follow` listed 6.

## 7. Where a commit ended up

```bash
git branch -a --contains <sha>        # local and remote branches that include the commit
git tag --contains <sha>              # tags (releases) that include it
```

An empty answer from `git branch -r --contains <sha>` means the commit has not been pushed anywhere this clone knows about, which is the test the main workflow uses before rewriting.

## Handing over

Report the commit with its evidence, not just the hash:

```
Found:   9f318ab "refactor calc" is the first bad commit.
How:     git bisect run with check.sh (exit 125 on commits that do not build); 4 steps;
         1 commit skipped. Log saved from git bisect log.
Shows:   git show --stat 9f318ab changes calc.sh only.
State:   git bisect reset done; back on main with a clean tree.
```

If the next question is why that commit breaks things or how to fix it, continue with `root-cause`: it takes the commit as the starting point for a reproduction and a proven cause.
