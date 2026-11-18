# Interviewing for intent

Read this when an interview runs past three questions, when answers stay generic, or when you are unsure which question to ask next.

## What the interview is for

The request names a solution the user reached for ("a dashboard", "a redesign", "caching"). The interview finds the problem behind it. It ends with six lines the user has agreed to, not with a list of answers.

The cheapest moment to find a mismatch is before any artifact exists. Once code is on screen, people tend to talk themselves into accepting something near what they wanted, and the mismatch becomes permanent.

## Question bank

Pick the one question whose answer would change the most. Do not walk the list in order.

Outcome and user
- When this exists, what can someone do that they cannot do today?
- Who is that someone? Name a real person or role, and the situation they are in when they reach for it.
- What do they do today instead? The current workaround is the real competitor.

Why now
- What changed that makes this worth doing this week?
- What happens if it is not built?

Success
- How will we know it worked? What would you look at?
- Is there a number, or should we measure today's value and beat it?
- What would make the result feel wrong even if it technically works?

Constraint
- What is the binding limit: time, a platform, a dependency you cannot change, compatibility with something that exists?
- Between [value A] and [value B], which wins when they conflict? (Simplicity or flexibility, cost or speed, consistency with the codebase or current best practice.)

Scope
- What is the smallest version you would still use?
- What should I leave untouched?
- What is tempting to include that we should say no to for now?

Material and states (for anything with a UI or data)
- What real content will it carry? What are the smallest, typical, and largest realistic amounts?
- Which states matter: first run, empty, loading, error, success, no permission, overflow?

## Attaching a guess

Bad: "Who is the audience?"

Good: "Who reads this: you, the team, or leadership? My guess is the team, because you said 'our metrics'. If it is leadership, we would show trends instead of live numbers."

The guess must carry its reasoning and the consequence of being wrong. That tells the user why the question matters and lets them answer with one word.

A default is different from a guess. A guess is your prediction of their answer. A default is what you will do if they have no answer. Offer both when both exist:

```
Q: Do you have a target for page load, or should I measure today and hold that line?
My guess: no target yet.
Default if unsure: measure and hold, with the Core Web Vitals "good" thresholds as the ceiling.
```

## Worked exchange

```
User: build me a dashboard for our metrics

Agent: Hypothesis: you want a quick way to answer "how are we doing?" and
       "dashboard" is the usual word for that.
       Confidence: about 30%. Missing: who reads it, which metrics, what done means.

       Q: Who is asking the question: you, the team in standup, or someone above you?
       My guess: the team in standup. If it is for execs the framing changes a lot.

User:  It's for me. I keep losing track of which experiments are running
       and what the early signal looks like.

Agent: Updated: a personal experiment tracker, not a team dashboard.
       Confidence: about 60%. Missing: what "early signal" means, what done means.

       Q: Is the gap that you do not know which experiments exist, or that their
       results live in different places?
       My guess: the second. You have a list somewhere but results are scattered.

User:  The first. I don't have a list at all. They're in different docs.
```

Two questions in, the deliverable has changed from a dashboard to a list. Different artifact, different size of work. Note that the second guess was wrong and the interview still moved faster because of it.

The restatement that follows:

```
Here is what I think you want:

- Outcome:      one place that lists every running experiment and its owner
- User:         you, checking a few times a week
- Why now:      four experiments overlap this month and one was forgotten
- Success:      you can name every live experiment in under a minute
- Constraint:   no new service to run; a file in the repo is fine
- Out of scope: charts, result analysis, team access

Yes, no, or refine?
```

## Non-answers and what to do

| Signal | Reading | Response |
|---|---|---|
| "Whatever you think" | They are delegating because they are not sure either | Two concrete options with the trade-off of each; ask them to pick |
| "Sounds good" after your restatement | Ambiguous | "Anything you would change?" If nothing, treat as yes |
| "Best practice says", "I should probably" | Describing what is expected, not what is wanted | "If you did not have to justify it to anyone, what would you want?" |
| "Scalable", "robust", "modern", "clean" as the goal | A label where an outcome should be | Ask for the specific event they are worried about ("What load, by when?") |
| A long answer covering five topics | They have context you lack | Summarize it back in three lines and ask which matters most |
| Irritation, "just build it" | The interview cost more than it is worth to them | Stop. State your assumptions in one block, proceed, and make the first increment small so correction is cheap |
| Confidence flat for three rounds | Wrong questions, or the idea itself is unformed | Say so and offer to step back, or switch to diverge and converge |

## When the user asked to be grilled

If the user explicitly asks to be interviewed or to have their thinking stress-tested, the same loop applies with two changes: do not stop at the first plausible reading even if confidence is high, and include at least one question aimed at the weakest part of their plan ("What is the assumption that, if wrong, makes this pointless?").

## Checklist before leaving the interview

- A hypothesis with a confidence number appeared in your first reply.
- Each number below about 70 percent came with what was missing.
- Each question was alone in its message and carried a guess.
- A generic or convention-shaped answer was probed at least once.
- The restatement had all six lines, including out of scope.
- The user said yes in so many words.
- You ended the turn after the yes.
