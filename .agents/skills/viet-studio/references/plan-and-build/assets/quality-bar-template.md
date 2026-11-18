# Quality bar

Last reviewed: [date] by [who]

Read this before writing code. Do not weaken it to make a change pass. If a rule cannot
be met, say so and propose an exception; do not suppress, skip, or stub.

## Floor (always applies, needs no tooling)

- No new suppression comments: `@ts-ignore`, `eslint-disable`, `# noqa`, `# type: ignore`, coverage or scanner ignore markers
- No unimplemented stubs: thrown "not implemented" errors, empty `catch` blocks, TODO in place of logic
- No skipped, deleted, or weakened tests without a reason stated in the commit message
- No secrets in source
- This file is not edited in the same change as the code that was failing it

## Enforced with numbers

Every row names the command that produces the verdict. A row without a command is not enforced.

| Dimension | Rule | Reason for this number | Checked by | Runs at |
|---|---|---|---|---|
| Types | zero errors | | `[command]` | after edit |
| Lint | zero errors from the project config | | `[command]` | after edit |
| Tests | all pass | | `[command]` | task end, CI |
| Coverage | changed lines at least 80% | forces a test, allows a config line | `[command]` | task end, CI |
| Dependencies | none at high or above | lower is mostly noise | `[command]` | CI |
| Accessibility | zero critical or serious | lower levels are debatable | `[command]` | preview |
| Performance | LCP at most 2500 ms, CLS at most 0.1 | Core Web Vitals "good" | `[command]` | preview |

Delete rows that do not apply. For each row kept, record that it was proven:

| Dimension | Fails on a planted violation | Passes on a clean control | Date |
|---|---|---|---|
| | yes / no | yes / no | |

## Measured, not yet enforced (ratchets)

Compare against the recorded value. Update it when it improves. A drop beyond the
tolerance is a finding.

| Metric | Today | Direction | Tolerance | Recorded on |
|---|---|---|---|---|
| Project coverage | [value]% | must not fall | 0.5% | [date] |
| Main bundle size | [value] kB | must not grow | 0.5% | [date] |

## Stages

| Stage | Command | Budget |
|---|---|---|
| After an edit | `[fast check command]` | about 5 s |
| Task end | `[task check command]` | about 90 s |
| Review and CI | `[full check command]` | unlimited |

On failure: [block | warn until (date), then block]

## Exceptions

Each needs an owner and an expiry (default 90 days). New rows are agreed with the owner
of this file before they are added.

| ID | Rule | Path | Reason | Owner | Expires |
|---|---|---|---|---|---|
| X1 | | | | | |
