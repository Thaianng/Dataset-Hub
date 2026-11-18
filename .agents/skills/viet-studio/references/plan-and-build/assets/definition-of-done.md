# Definition of done

The standing bar for every change in this project. Acceptance criteria differ per task
and answer "did we build the right thing". This list is the same every time and answers
"is it finished to our standard". A task is done when both hold.

Adjust this list once for the project, then stop adjusting it. A bar renegotiated under
deadline pressure is not a bar.

## Per task

Correctness
- [ ] Every acceptance criterion for the task is met, with evidence recorded
- [ ] The behavior was exercised at runtime, not only compiled or type checked
- [ ] New behavior has a test that fails without the change and passes with it
- [ ] Existing tests pass
- [ ] Error paths and edge cases are handled, not only the main path

Quality
- [ ] Names and structure make the intent clear
- [ ] No duplicated business logic
- [ ] No dead code, debug output, or commented-out blocks
- [ ] The diff contains only what the task needed
- [ ] Lint and format pass
- [ ] The quality bar was met, not moved: no new suppressions, skips, or stubs

## Per feature

Integration
- [ ] Works with the rest of the system, not only in isolation
- [ ] Migrations, configuration, and feature flags are accounted for
- [ ] Public interfaces remain backward compatible, or the break is agreed

Documentation
- [ ] Public interfaces and user-visible behavior are documented
- [ ] Decisions worth keeping are recorded with their reasons
- [ ] Docs describe the current state, not the history of the change
- [ ] The spec matches what was built

## Before release

- [ ] Security reviewed wherever untrusted input, auth, or personal data is involved
- [ ] New critical paths can be observed (logs or metrics)
- [ ] A rollback path exists for anything risky
- [ ] A person has reviewed and approved

## Not done

- "Done, I just have not run it yet."
- "Tests pass" while docs, regressions, or the runtime check were skipped.
- Acceptance criteria met with no standing bar applied.
- A different bar this week because of the deadline.
