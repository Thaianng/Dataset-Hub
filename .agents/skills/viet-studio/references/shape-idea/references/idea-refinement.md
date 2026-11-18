# Idea refinement: lenses, rubric, MVP cuts

Read this when the first set of variations looks like small edits of one idea, when the user asks for a stress test, or when choosing between directions is hard.

Use the tools selectively. Running every framework on every idea produces volume, not insight.

## Generating variations

### The seven default lenses

| Lens | Prompt | Tends to produce |
|---|---|---|
| Inversion | What if we did the opposite? | A different owner of the work or a flipped business rule |
| Constraint removal | What if time, budget, or tech were no limit? Then, what part of that is cheap? | The real goal, separated from its assumed cost |
| Audience shift | What if this were only for [narrower or different user]? | A sharper first user |
| Combination | What if this merged with [adjacent thing]? | A feature that removes a step |
| Simplification | What is the version ten times smaller? | The MVP candidate |
| Ten times scale | What would this be at a thousand times the usage? | Structural risks early |
| Expert view | What would a practitioner in this domain find obvious? | The non-obvious constraint (for example: the owner is in the kitchen, not at a screen) |

Label each variation with its lens and state the bet it makes in one sentence. A variation without a stated bet is only a bullet.

### When stuck, switch tool

| Symptom | Tool | How |
|---|---|---|
| Anchored on a solution | How might we | Rewrite as "How might we [outcome] for [user] without [constraint]". Produce three framings; different framings unlock different answers |
| Every idea is a small improvement | First principles | List what is known to be true, list what is assumed, challenge each assumption ("law of nature, or habit?"), rebuild from the truths only |
| Unsure it solves the right problem | Jobs to be done | "When I [situation], I want to [motivation], so I can [outcome]". Cover the functional, emotional, and social job. The competitor may be outside the category |
| Improving something that exists | SCAMPER | Substitute, combine, adapt, modify (magnify or minimize), put to another use, eliminate, reverse |
| Idea keeps growing | Imposed constraints | One day to build; one feature only; cannot use the obvious technology; must be free; the user has never used a computer |
| Options feel alike | Analogy | Which other field solved the same structure? Look for structural likeness ("a two-sided market with a trust problem"), not surface likeness ("X for Y") |

## Evaluating directions

Cluster what resonated into two or three directions that differ in kind. Then score each on three things.

### User value

- Painkiller: an acute, frequent problem. Signs: people describe it with feeling, have built workarounds, would pay or switch.
- Vitamin: a marginal improvement. Signs: polite nods, "that's cool", no change in behavior.

Questions: Can you name three specific people with this problem now? What do they do today? Would they switch, and what would make them? How often does it occur (daily beats monthly)? Are users pulling for it, or are you pushing it?

Warning signs: "everyone could use this"; "like X but better"; real but rare.

### Feasibility

- What is the hardest part, and is it a known-hard problem or a new one?
- Which dependencies are outside your control (third-party APIs, data you do not own)?
- What is the minimum stack? A long answer is a signal.
- Can a version deliver value in days or weeks?

Warning signs: "we just need to solve [research problem] first"; several dependencies that must all work at once; an MVP measured in months.

### Differentiation

Strongest to weakest: a new capability, a tenfold improvement on one dimension, a new audience, a new context where current tools fail, a much simpler experience, lower cost. Lower cost alone is the easiest to compete away.

Questions: How would a user describe it to a friend? What is the one thing it does that nothing else does? Could someone copy that in a week? Do users care about the difference, or only builders?

### Choosing

|  | High feasibility | Low feasibility |
|---|---|---|
| High value | Do first | Worth the risk if the bet is explicit |
| Low value | Only if trivial | Drop |

Break ties with differentiation.

### Pre-mortem

For the leading direction: imagine it shipped and failed a year from now. List every plausible reason (technical, adoption, timing, people). For each, decide whether it is preventable, acceptable, or a sign the direction should change.

## Assumption tiers

List assumptions for the chosen direction in three groups. The tier decides when to test it.

| Tier | Meaning | Example | Test when |
|---|---|---|---|
| Must be true | Wrong means the idea does not work | "Regulars will order through a new channel" | Before building |
| Should be true | Wrong means a different approach, same idea | "Users prefer self-serve to talking to a person" | During the first version |
| Might be true | Concerns secondary features | "Users will share results with teammates" | After the core is proven |

Each must-be-true assumption needs a concrete test in the one-pager ("ask 10 owners whether they would hand over a contact list"), not a note to "validate".

## Cutting the MVP

1. One job done well, not three done partly.
2. Aim the first version at the assumption most likely to be wrong.
3. Scope by time box ("what can be built and tried in two weeks") rather than by feature list.
4. Write the not-doing list with a reason per item. Items on it should be things you would like to do; listing things nobody wanted proves nothing.
5. If the first version does not feel incomplete to you, it is probably overbuilt.

## What a good session looks like

Short illustration of the rhythm, for a non-product idea.

Request: "A better way to run our weekly retrospectives. They have gone stale and people dread them."

Restated: "How might we make retrospectives produce a change people can see, without adding meeting time?"

Sharpening answers: eight people, three or four talk; same format for a year; action items pile up and nothing changes.

Diagnosis before variations: the format may be fine. The output is broken. If nothing changes afterward, disengaging is rational.

Variations:
1. Fix the output (direct). One action item per retro, with an owner and a date; the next retro opens with a five-minute demo of it. If undone, that becomes the topic.
2. Inversion. No meeting: written reflections during the week, a rotating person synthesizes one proposal, fifteen minutes to accept or reject.
3. Audience shift. Design for the quiet five: anonymous topics, dot voting, pairs before plenary.
4. Simplification. One question per retro, different each week.
5. Combination. Each output is a hypothesis run as a two-week experiment, then kept, changed, or dropped.
6. Expert view. Facilitators report that low safety, not format, kills retros; start with an anonymous one-to-five health score.

Opinion offered: 1 and 5 attack the output problem, 2 to 4 attack input, 6 says both are symptoms. Recommend starting with 1 plus the anonymous submission from 3, because it costs nothing and tests the main assumption (follow-through restores engagement) within two weeks.

Not doing: new tools, facilitation training, anything with a budget. Reason: the first test should take no preparation.

What to copy from this: the restatement moved the frame from "stale meeting" to "broken output"; the questions diagnosed before prescribing; every variation named its lens; an opinion was given; the not-doing list contains attractive things.
