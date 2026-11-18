# Shape idea

A well-shaped request can be stated in six lines (outcome, user, why now, success, constraint, out of scope), the user has said yes to those lines, and every success line can be checked by running or observing something. It usually goes wrong in one of two ways: the gaps get filled silently with plausible assumptions and the wrong thing gets built well, or the user is buried in a questionnaire and answers with whatever sounds responsible instead of what they want.

Nothing here writes product code. The output is an agreed piece of text.

## Pick the mode

Read the request and the project first (see step 1), then choose. Most requests need only one mode.

| Situation | Mode | Output |
|---|---|---|
| Unambiguous and self-contained: rename, typo, a format change, "how does X work" | None. Do the task | - |
| Missing who, why, success, or constraint; a conventional ask ("build me a dashboard", "make it faster"); two reasonable values in tension and no stated preference | Interview | Statement of intent |
| Intent is clear, the direction is not ("I want X but not sure what shape") | Diverge and converge | One-page direction |
| Direction chosen, work is more than about 30 minutes, touches several files, or involves an architectural choice | Spec | Spec file |
| The deliverable is a document other people will read | Co-author | The document |
| The thing is a UI surface | Design intake | Design brief, then `ui-craft` |

Skip all of it when the user asked for speed over checking, or when you can already predict their answers. A two-line spec is still a spec: small work needs acceptance criteria, not ceremony.

If nobody can answer (a batch run, a scheduled job, a headless session), do not interview. Write the brief with every assumption marked as an assumption, return it, and stop, because guessing silently and building is the failure this skill exists to prevent.

## Workflow

### 1. Read before asking

Never ask what the workspace can tell you. Before the first question, look at the dependency manifest, the rules file, existing specs or plans, the directory layout, and one or two files near the change. In a design task also look for existing tokens, fonts, and a design document. Report what you found in two lines so the user can correct it, then ask only about what is left.

### 2. State a hypothesis with a confidence number

Write your current reading in one sentence and attach an honest percentage. Below roughly 70 percent, name what is missing on the same line, so the user knows what the questions are for.

```
Hypothesis: you want a quick way to answer "how are we doing?" in standup;
"dashboard" was the conventional word for it.
Confidence: about 30%. Missing: who reads it, which metrics, what done looks like.
```

The number is a commitment device. If you wrote 80 but cannot predict the answers to your next three questions, it is not 80.

### 3. Ask one question at a time, with your recommended answer

```
Q: Who is asking "how are we doing?": you alone, the team in standup, or someone above you?
My guess: the team in standup, because "our metrics" usually scopes that way.
If it is for execs, both the metrics and the framing change.
```

- One question per message, then wait. The third question usually depends on the first answer, and a list invites skimming.
- Always attach a guess and the reasoning behind it. People correct a wrong guess faster than they compose an answer from nothing, and the guess exposes your assumptions.
- Ask the question whose answer changes the most downstream. Order of priority: outcome and user, then success, then the binding constraint, then what is out.
- Give every question a default where one exists, so "no idea" still produces a decision ("Default if unsure: measure today's value and hold it").
- Ask in the language the user is writing in.
- Guard against polite agreement: say plainly that the guess may be wrong, and now and then guess in a direction you expect them to reject.

Exception to one-at-a-time: questions that are independent of each other and are requests for material rather than for intent (assets, real numbers, a template to follow, the audience of a document) go in a single message of at most four numbered items, answerable in shorthand ("1: yes, 2: see the pricing page, 3: skip"). Batching is wrong for intent because answers reshape later questions; it is fine for intake because they do not.

Listen for answers that describe what a good answer sounds like: "scalable", "clean", "modern", "the standard way", "I should probably". Those are conventions, not wants. Ask once: "If you did not have to justify this to anyone, what would you actually want?"

For the question bank, a worked exchange, and how to handle each kind of non-answer, read `references/interview.md` when an interview runs past three questions or the user's answers stay generic.

### 4. Know when to stop asking

Stop when you can predict the user's reaction to the next three questions you would ask. That is the test; a feeling of understanding is not.

Two floors:

- Three rounds with no rise in confidence means the questions are wrong. Say so and reframe ("I have asked three things and still cannot predict you; something basic is missing. Step back?").
- Skipped fields are opt-outs, not invitations to follow up. Infer them, state each inference in one line, and move on. Never infer facts: a number, a quote, a customer name, or a logo that was not given stays absent.

### 5. Restate and get an explicit yes

Write back the intent in the user's own words using `assets/intent-statement.md`: outcome, user, why now, success, constraint, out of scope. Six lines, each one confirmable or correctable on its own. The out-of-scope line is not optional, since a large share of misalignment is quiet disagreement about what is not being built.

Only a plain yes passes the gate.

| The user says | What it means | Do |
|---|---|---|
| "Whatever you think is best" | Delegation, not a decision | Offer two concrete options as a choice |
| "Sounds good" / "Sure, let's go" | Often a polite exit | Ask "Anything you would refine?" once |
| Silence, then "ok let's start" | They gave up on the interview | Ask whether something was missed |
| A correction | Progress | Fold it in and restate |

After the yes, deliver the statement, offer the next step (save it, explore directions, write the spec), and end the turn. Starting downstream work in the same turn removes the user's chance to redirect.

### 6. Diverge, then converge (when the direction is open)

1. Restate the idea as "How might we [outcome] for [specific user] without [constraint]?" Reject framings that are too broad ("make users happy"), too narrow ("add a button"), or that smuggle in the solution ("build a chatbot for support").
2. Produce 5 to 8 variations, each generated by a named lens: inversion, constraint removal, audience shift, combination, simplification (the version ten times smaller), ten times scale, expert view. Give each a sentence on the bet it makes. More than eight dilutes attention; twenty shallow options are worse than six considered ones.
3. In a codebase, ground variations in what exists and cite the file ("blocks are independent in `src/models/document.ts`, so block-level locking is cheap").
4. Say which you would pick and why. Neutral menus push the work back onto the user.
5. After the user reacts, cluster into 2 or 3 directions that differ in kind, and test each on user value (painkiller or vitamin), feasibility (what is the hardest part), and differentiation (would someone switch).
6. For each direction, name what must be true, what could kill it, and what you are choosing to ignore for now. Be honest about weak ideas; agreement that is not earned is not help.
7. Write the result into `assets/idea-one-pager.md`. Its "Not doing" list, with a reason per item, carries as much weight as the scope.

Read `references/idea-refinement.md` for the full lens list, the evaluation rubric, the assumption tiers, and the rules for cutting an MVP, whenever the first set of variations feels like small changes to the same idea or the user asks for a stress test.

### 7. Write the spec

Start from `assets/spec-template.md`. Before filling it:

- List your assumptions and ask for corrections ("1. Web only, no native. 2. Session cookies, not JWT. 3. Postgres, from the existing schema. Correct me now or I proceed with these").
- If the request bundles several capabilities that could each ship and be verified alone (identity, billing, notifications), propose a capability map first: a table of module id, responsibility, depends on, plus a build order. Ids are kebab-case and never renamed; dependencies point one way, and two modules that need each other are one module. Get the map approved, then write one spec per module. Deciding boundaries later, during planning, is too late because the oversized spec already exists.

Rules for the content:

- Turn every instruction into a success criterion with an observable and a threshold.

  ```
  Don't: "Make the dashboard faster."
  Do:    "Dashboard LCP under 2.5 s on a throttled 4G profile.
          Initial data request completes in under 500 ms.
          CLS under 0.1 during load."
  Don't: "Handle errors gracefully."
  Do:    "A failed save keeps the form contents, shows the server message inline,
          and re-enables the button within 1 s."
  ```

- Include criteria for what must not change (existing URLs keep working, export format stays byte-identical).
- Write commands in full with flags (`npm test -- --coverage`), not tool names, because the builder will run them verbatim.
- Show code style with one real snippet from the project rather than a paragraph of adjectives.
- Write boundaries in three tiers: always (run tests before commit), ask first (schema changes, new dependencies, CI config), never (commit secrets, delete a failing test).
- Title the spec with its version ("Spec: Invoice pipeline, V1"). Ideas that will not make this version go under "Out of scope (deferred)" with one line of reason each. During the build, anything that arrives late is parked there, and rescoping happens between versions.
- Leave anything unresolved under open questions rather than deciding it quietly.

A change to something already shipped gets its own small delta spec (`assets/spec-delta-template.md`): objective, current behavior, new behavior, success criteria including what must not change, boundary deltas. One change per delta. After it ships, fold the outcome into the original so the original always describes what exists.

If the project already uses a spec format or tool, keep that format; this workflow supplies the content and the approval gate, not the file layout.

### 8. Co-author a document

For a document meant for other readers (proposal, PRD, decision doc, RFC), work in three stages: gather context until you can ask about edge cases and trade-offs without needing the basics explained; build it section by section starting with the section that has the most unknowns and leaving the summary for last; then test it on a reader who has none of your context. Read `references/doc-coauthoring.md` before starting; it has the per-section loop and the reader test.

### 9. Design brief intake

For a UI surface, shaping ends at a brief, not at colors. Do the project read from step 1, then ask in one or two rounds of at most three related questions: what the surface is for and who reaches it in what state of mind; the single action it should drive; what real material exists (screenshots, photos, numbers, quotes with names, logos they may use); and tone as an extreme (editorial, brutalist, soft, utilitarian, luxury, playful, technical, austere), since "clean and modern" selects nothing. Fill `assets/design-brief.md` and hand it to `ui-craft`. Do not ask for CSS values, and do not invent proof the user did not supply.

### 10. Verify the artifact

Run these before presenting anything as final, and show the results.

1. Testability pass. Next to each success criterion, write the command or observation that would prove it. Rewrite any criterion for which you cannot. Evidence: the filled "Verified by" column.
2. Scope pass. Confirm the artifact has an out-of-scope section with at least one item and a reason, and that no open question hides a decision you made alone.
3. Reader test, for specs and documents that others will act on. Give a fresh subagent only the file and 5 to 10 questions a builder or reader would ask ("What happens on a duplicate title?", "Which command proves this is done?"), plus "what is ambiguous, what does this assume I know, what contradicts itself?". Evidence: its answers. Fix what it got wrong and rerun once.
4. Approval. Summarize, list open questions, ask for approval or changes, and stop the turn.

When the spec rests on estimates or choices about the user's situation, close with two or three short questions they could send back, each tied to a specific line ("Is 500 ms the right budget on your slowest customer's network?"). Do this once per conversation, and not at all if they asked for the quick version or said they will check it themselves.

## Named failure modes

- Questionnaire dump: three or more intent questions in one message.
- Survey without commitment: a question with no guess attached.
- Hollow yes: proceeding on "sounds good" after a vague restatement.
- Buzzword acceptance: taking "scalable" or "modern" as a requirement.
- Option flooding: offering a menu to someone who does not yet know what they want. Menus help choose between known trade-offs; questions find the want.
- Yes-machine: praising a weak direction instead of naming the weakness.
- Spec after the fact: writing the spec once the code exists. That is documentation, and it no longer prevents anything.
- Scope creep by edit: writing a new idea straight into the current spec during the build.
- Same-turn build: confirming intent or saving a spec and starting to plan or code before the user replies.
- Invented facts: metrics, quotes, or constraints that nobody stated.

## Handoffs

- Approved spec to tasks and code: `plan-and-build`.
- A brief for an interface: `ui-craft`; its tokens and themes: `design-tokens`.
- Contracts between modules named in a capability map: `api-contracts`.
- Stress-testing a finished plan or spec adversarially: `review-deep`.
- Tightening the prose of a co-authored document: `plain-writing`.

## Done when

- The intent is written in six lines including out of scope, and the user answered with an explicit yes.
- Every success criterion has an observable, a threshold where one applies, and a named way to check it.
- Non-goals and deferred ideas are listed with reasons; open questions are listed, not silently resolved.
- For a spec or document: a context-free reader answered the builder questions correctly, or the gaps it found were fixed.
- The artifact is saved where the user agreed (default `SPEC.md` at the project root, `SPEC-<change>.md` for a delta, `docs/ideas/<name>.md` for a direction), and only after they confirmed.
- No plan, task list, or code was produced in the same turn as the confirmation.
