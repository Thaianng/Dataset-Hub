# Co-authoring a document

Read this before co-writing a proposal, PRD, decision document, RFC, or any spec that people outside the conversation will read.

The aim is a document that works for someone who was not in the room. The usual failure is a draft that reads well to its authors because they fill the gaps from memory.

Offer the staged approach in one or two sentences and let the user choose it or work freeform. If they decline, write freeform and still run the reader test at the end.

## Stage 1: gather context

Goal: close the gap between what the user knows and what you know.

1. Ask the intake questions in a single message, answerable in shorthand:
   1. What kind of document is this?
   2. Who is the primary reader, and what do they already know?
   3. What should be different after they read it (a decision made, a budget approved, a team unblocked)?
   4. Is there a template or an example to follow?
   5. Any constraints: length, deadline, things that must not be said?
2. Ask for a dump. Tell the user not to organize it: background, earlier discussion, why alternatives were rejected, deadlines, dependencies, who is worried about what. Paths to files, pasted threads, and links to things you can read all count. Read what they point to; do not ask them to summarize a file you can open.
3. If they mention a project, person, or system you do not know, ask about it at once. Gaps that pile up turn into wrong paragraphs later.
4. After the dump, ask 5 to 10 numbered clarifying questions about the gaps. Numbered and batched is right here because these are independent requests for facts, and the user can reply "1: yes, 2: see the thread, 3: no, backward compatibility".

Exit when your questions are about edge cases and trade-offs and no longer about basics. Ask whether there is more context, then move on.

If the user is editing an existing document that contains images without descriptions, say that a reader using an assistant will not see them, and offer to write alt text.

## Stage 2: structure and draft, section by section

1. Agree the sections. If the user has no structure, propose three to five that suit the document type.
2. Create the file with every heading and a placeholder under each, so both of you see the whole shape from the start.
3. Start with the section that has the most unknowns (the proposal in a decision document, the approach in a technical spec). Leave the summary for last, because it summarizes decisions not yet made.

For each section:

1. Ask what belongs in it (a few questions, shorthand answers).
2. Brainstorm candidate points as a numbered list in the conversation, not in the file. Five for a simple section, up to twenty for a complex one. Include context the user gave earlier that they may have forgotten, and angles nobody raised.
3. Ask what to keep, drop, or merge, with a word on why ("keep 1, 4, 7; drop 3, same as 1; drop 6, the reader knows this; merge 11 and 12"). The reasons teach you their priorities for later sections. Accept freeform replies too and extract the same decisions.
4. Ask whether anything important is missing.
5. Draft the section into the file, replacing its placeholder.
6. Ask the user to say what to change rather than editing the file themselves, at least for the first sections, because their instructions ("cut the second bullet, section 2 covers it") reveal their style. If they do edit directly, read the file again and carry their changes forward as preferences.
7. Apply feedback as targeted edits. Do not reprint the whole document after each change.

After three rounds on a section with no substantial change, ask one question: "Can anything here be removed without losing information?" Then move on.

When about 80 percent of sections are done, reread the whole document for contradictions between sections, repeated content, generic filler, and sentences that carry no information. Report what you find before fixing it.

## Stage 3: test on a reader with no context

1. Write 5 to 10 questions a real reader would bring to the document ("What are we deciding?", "What does this cost?", "What happens to existing users?", "What do I need to do by when?").
2. Start a fresh subagent. Give it only the document text and the questions. Do not give it the conversation or a summary of intent, because the test is whether the page alone is enough.
3. Ask it also:
   - What is ambiguous or unclear?
   - What does the document assume the reader already knows?
   - Does anything contradict anything else?
4. Compare its answers with what the user means. Each wrong or hesitant answer points to a paragraph to fix.
5. Fix, then rerun on the changed sections. Stop when the reader answers correctly and raises no new gaps.

If no subagent is available, give the user the questions and ask them to run the same test in a fresh conversation, or with a colleague, and bring back what went wrong.

## Finishing

- Ask the user to read it once from top to bottom themselves. It is their document and their name is on it.
- Ask them to check facts, links, names, and numbers. Do not vouch for a figure you did not verify.
- Check the result against the answer to intake question 3: does it produce the change they wanted?
- Put depth in appendices so the main text stays short.

## Conduct

- Be procedural and brief. Explain a step only when the explanation changes what the user does.
- If they want to skip a stage, let them, and say what is lost in one sentence.
- If the process is taking longer than they expected, say so and offer a faster path (fewer brainstorm options, draft first and react).
- Keep brainstorm lists in the conversation and prose in the file. Mixing them makes the file unreadable mid-process.
- For sentence-level polish and removing machine-sounding phrasing, use `plain-writing`.
