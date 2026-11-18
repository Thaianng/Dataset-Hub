# Map templates

Read this before writing the first result of a session, and whenever the result is a repository map or a module explanation.

Each shape below has a blank form and one filled example. The examples describe "Parcel Desk", an invented pickup-point application. Its paths, line numbers, commands and commit hashes are made up to show the shape, so copy the form and never the content.

## Contents

1. Rules for every shape
2. Flow trace
3. Behaviour location
4. Module explanation
5. Repository map
6. Evidence ledger
7. Text diagrams

## 1. Rules for every shape

- Answer first, in one or two sentences a person could act on without reading further.
- Every statement about behaviour carries `path:line`, or the command that showed it. Paths are relative to the repository root so they can be pasted into a search.
- One clause per reference saying what happens at that line. A bare list of files is a reading list, not an explanation.
- Keep the labels in the same order every time. A reader who has seen one result can find "Uncertain" in the next without looking.
- "Uncertain" is never left out. Write "none" when every hop was read or run.
- Write in the user's language. Keep identifiers, paths and commands exactly as they are in the code.
- Length: a flow trace or behaviour answer fits in one screen (about 30 lines). A repository map fits in one page (about 60 lines). Past that, the result has become a second codebase to read.

## 2. Flow trace

For "what happens when", "luồng xử lý đi như thế nào", and any question with a trigger and an effect.

```
Answer:    <what happens, trigger to effect, in one or two sentences>
Triggers:  <every way the flow starts, each with path:line>
Path:      1. <path:line>   <what happens here>
           2. ...
Diagram:   <when more than four hops or any process boundary; see section 7>
Evidence:  <which hops were run, with the command and result; which were read only>
Uncertain: <inferred claims the answer leans on; hops not run; things outside the repository>
Read next: <the two or three files to open before changing this, and why>
As of:     <commit, date>
```

Filled example. The question was: what happens when staff press "Mark as arrived", up to the customer's text message? It was asked before adding a second notification channel.

```
Answer:    The button posts to the API, which sets the parcel to "arrived" and records an event in
           one transaction, then queues a job. A separate worker process sends the text message.
           The API replies before the message is sent.
Triggers:  web/src/parcels/ArrivedButton.tsx:31   click on "Mark as arrived"
           web/src/scanner/useScan.ts:58          a successful barcode scan calls the same function
Path:      1. web/src/parcels/api.ts:44           markArrived(id) posts to parcels/<id>/arrive
           2. web/src/lib/http.ts:9               adds the /api/v1/ prefix and the bearer token
           3. api/src/app.ts:37                   requireStaff hook, registered before the routes (:52)
           4. api/src/routes/parcels.ts:74        POST /parcels/:id/arrive; params checked against
                                                  ArriveParams (packages/contracts/src/parcel.ts:18)
           5. api/src/parcels/service.ts:112      markArrived(): one transaction
              :118                                UPDATE parcels SET status, arrived_at
                                                  WHERE id = $1 AND status = 'in_transit'
              :126                                INSERT INTO parcel_events
              :139                                after commit, queue.add('sms.notify', { parcelId })
           6. worker/src/index.ts:21              Worker registered for 'sms.notify', 3 attempts (:23)
           7. worker/src/jobs/notify.ts:15        loads parcel and customer, renders the template
           8. worker/src/sms/client.ts:33         POST to SMS_API_URL + /send
           9. db/migrations/0003_parcels.sql:1    parcels; 0011 adds parcel_events; 0014 adds arrived_at
Diagram:   ArrivedButton.tsx:31 / useScan.ts:58
             -> api.ts:44 -> http.ts:9                                   [browser]
             == HTTP POST /api/v1/parcels/:id/arrive ==>
             -> app.ts:37 guard -> parcels.ts:74 -> service.ts:112       [api process]
             == SQL ==> parcels, parcel_events                           [Postgres]
             == queue 'sms.notify' ==>
             -> index.ts:21 -> notify.ts:15 -> client.ts:33              [worker process]
             == HTTPS ==> SMS provider                                   [outside the repository]
Evidence:  Hops 3 to 5 run: pnpm --filter api test -- parcels.arrive -> 6 passed, including
           "enqueues sms.notify once" and "409 when already arrived". Hops 1, 2 and 6 to 9 read only.
Uncertain: - What the provider does with a duplicate send. The worker retries 3 times
             (worker/src/index.ts:23) and nothing in notify.ts checks for an earlier success.
           - The production value of SMS_API_URL. It is read at worker/src/config.ts:8 and set
             outside the repository.
           - Inferred that no other code queues 'sms.notify': git grep -n "sms.notify" finds
             service.ts:139, index.ts:21 and packages/contracts/src/queues.ts:4 only.
Read next: worker/src/jobs/notify.ts (where a second channel would branch),
           packages/contracts/src/queues.ts (job names shared by api and worker),
           api/test/parcels.arrive.test.ts (the queue assertion to extend).
As of:     commit 8c41d07, 2026-05-12
```

## 3. Behaviour location

For "where is X decided", "tính năng này nằm ở đâu", "which code sets this value".

```
Answer:    <the one place, path:line, and what it decides>
Decided:   <path:line>   <the rule as the code states it>
Used by:   <each place that reads the decision, path:line>
Not here:  <places that look as if they decide it and do not, with the reason>
Evidence:  <the second piece of evidence that agrees: a caller, a test, a run>
Uncertain: <...>
As of:     <commit, date>
```

Filled example. The question was: where is it decided that a parcel is overdue?

```
Answer:    One constant, OVERDUE_DAYS = 7 at api/src/parcels/overdue.ts:8, applied in SQL.
           The browser does not compute it; it shows a field the API returns.
Decided:   api/src/parcels/overdue.ts:8     export const OVERDUE_DAYS = 7
           api/src/parcels/overdue.ts:21    arrived_at < now() - make_interval(days => $1)
Used by:   api/src/routes/parcels.ts:31     list endpoint adds overdue: boolean to each row
           worker/src/jobs/return-overdue.ts:12   the nightly job imports the same constant
           web/src/parcels/Row.tsx:40       shows a badge when row.overdue is true
Not here:  web/src/parcels/dates.ts:14      daysSince() is display text only ("3 days ago")
           README.md:88                     says "5 days"; the code says 7 (stale doc, reported)
Evidence:  pnpm --filter api test -- overdue -> 4 passed; "day 7 is not overdue, day 8 is" pins
           the boundary. git grep -n -w OVERDUE_DAYS finds the three files above and the test.
Uncertain: Whether the nightly job runs in production. Its schedule (0 2 * * *) is in
           deploy/worker.cron:3, and nothing in the repository shows that file being deployed.
As of:     commit 8c41d07, 2026-05-12
```

## 4. Module explanation

For "giải thích code này", "what does this file do", and before changing a module you did not write.

```
Job:          <one sentence: what this module is responsible for>
Surface:      <each export a caller uses, path:line, with a clause>
Depends on:   <what it imports that matters: the store, other modules, outside services>
Side effects: <writes, network calls, jobs queued, events emitted, global state>
Callers:      <who uses it, path:line; how many in total>
Rules:        <the invariants it enforces, each with the line that enforces it>
Tests:        <where, the command, what they cover and what they do not>
Odd parts:    <code whose shape needs explaining, with the reason from history if it exists>
Uncertain:    <...>
As of:        <commit, date>
```

Filled example for `api/src/parcels/service.ts` (240 lines):

```
Job:          Every state change of a parcel goes through this file; routes and jobs do not
              write to the parcels table themselves.
Surface:      register(input)        :34    creates a parcel in state in_transit
              markArrived(id)        :112   in_transit -> arrived, queues the customer message
              handOver(id, code)     :151   arrived -> collected, checks the pickup code
              returnToSender(id)     :198   arrived -> returned, used by the nightly job
Depends on:   db (api/src/db.ts:5, one pg pool), queue (api/src/queue.ts:9),
              the status type in packages/contracts/src/parcel.ts:6
Side effects: Writes parcels and parcel_events inside one transaction per call (:115, :154, :201).
              Queues 'sms.notify' after commit in markArrived only (:139).
Callers:      4 in total. api/src/routes/parcels.ts:52, :74, :96; worker/src/jobs/return-overdue.ts:27
Rules:        A transition is allowed only from the expected state. The UPDATE carries
              "AND status = ..." and a count of 0 rows becomes a 409 (:121 to :124).
              The pickup code is compared in constant time (:160).
Tests:        api/test/parcels.*.test.ts, run with pnpm --filter api test -- parcels (19 passed).
              They cover every transition and the 409 cases. Nothing tests two requests racing.
Odd parts:    The job is queued after the transaction, not inside it (:139). Commit 51ab3c9
              ("fix: worker read a parcel that was not committed yet") moved it there.
Uncertain:    Whether returnToSender should notify the customer. Nothing queues a message there,
              and neither the tests nor the history say if that is intended.
As of:        commit 8c41d07, 2026-05-12
```

## 5. Repository map

For a whole-repository orientation. One page. A later task loads this instead of repeating the orientation, so each line has to be true and checkable.

```
# <name>: map as of <commit>, <date>

Purpose:      <what it is for and who uses it, one or two sentences>
Run and test: <command>   <what it does>   <ran it: result | read only>
Parts:        <part>   <its job>   <entry file>   <how it talks to the others>
Data:         <store, where the schema lives, who reads and writes, what is kept outside it>
Conventions that differ from the default:
              <only what a newcomer would get wrong, each with one example path:line>
Traps:        <things that look one way and are another, each with evidence>
Where work is happening: <the most-changed paths in the chosen window>
Not verified: <everything above that was inferred>
```

Filled example:

```
# Parcel Desk: map as of 8c41d07, 2026-05-12

Purpose:      Staff at pickup points register arriving parcels and hand them to customers, who
              get a text message with a pickup code. Used by about 40 points (README.md:3).

Run and test: pnpm dev                    web on :5173 and api on :4000   read only
              pnpm --filter api test      vitest against a throwaway database   ran: 84 passed
              pnpm --filter web test      vitest and testing-library      ran: 51 passed
              pnpm build                  builds all four packages        read only
              Deploy runs from CI on a tag (.github/workflows/release.yml:12). Not run.

Parts:        web/       React staff app. Entry web/src/main.tsx:1. Talks to api over HTTP
                         through one helper (web/src/lib/http.ts:9).
              api/       Fastify server. Entry api/src/server.ts:1, routes registered in
                         api/src/app.ts:52. Owns every database write.
              worker/    Job consumer, its own process. Entry worker/src/index.ts:1. Reads the
                         database and calls the SMS provider.
              packages/contracts/   Schemas and queue names imported by the other three.
              Direction of imports: web, api and worker import contracts; none imports another.
              (git grep for cross-package imports: 61 into contracts, 0 between the rest.)

Data:         Postgres. Schema is db/migrations/*.sql, 16 files, applied in file-name order
              (api/src/migrate.ts:14). Tables parcels, parcel_events, customers, staff, points.
              Redis holds the job queue only (api/src/queue.ts:9).
              Label images go to object storage, bucket name from LABEL_BUCKET (api/src/config.ts:21).

Conventions that differ from the default:
              - No ORM. SQL is written in the service files (api/src/parcels/service.ts:118).
              - Routes never query. They call a service function (api/src/routes/parcels.ts:74).
              - Request and response shapes come from packages/contracts, never from local types.
              - Tests sit in api/test and web/test, not next to the source.

Traps:        - web/src/admin/ is a second application with its own entry (web/admin.html:9) and
                build config (web/vite.admin.config.ts:4). The root "build" script builds both.
              - Money is stored as integer dong (db/migrations/0003_parcels.sql:9). No decimals.
              - api/src/legacy/ still serves /v0 for old scanners (api/src/app.ts:61). It has no
                tests and was last changed 14 months ago.
              - README.md:88 gives the overdue limit as 5 days. The code says 7
                (api/src/parcels/overdue.ts:8).

Where work is happening (last 6 months): api/src/parcels/ 41 commits, web/src/scanner/ 33,
              worker/src/jobs/ 12. Nothing under api/src/legacy/.

Not verified: - What production runs. Read from the workflow file, not observed.
              - "About 40 points" is the README's figure.
              - Whether the /v0 routes still receive traffic.
```

## 6. Evidence ledger

Working notes, kept while reading. The result is written from them, and they are shown only when the user asks how something was established.

```
[read]     <claim>   <path:line>
[run]      <command>  ->  <the line of output that matters>
[inferred] <claim>   (<why it is believed, and what would check it>)
```

Filled example, from the flow trace above while it was in progress:

```
[read]     markArrived posts to parcels/<id>/arrive               web/src/parcels/api.ts:44
[read]     http() adds /api/v1/ and the token                    web/src/lib/http.ts:9
[inferred] the token is a staff token (name suggests it; check requireStaff)
[read]     requireStaff rejects a customer token with 403        api/src/auth/guards.ts:22
           -> the inferred line above is now read
[read]     the hook is registered before the routes              api/src/app.ts:37, :52
[read]     UPDATE ... WHERE status = 'in_transit'                api/src/parcels/service.ts:118
[run]      pnpm --filter api test -- parcels.arrive  ->  6 passed ("409 when already arrived")
[inferred] the worker is deployed as a separate process (it has its own entry and Dockerfile;
           nothing in the repository shows the running system)
[read]     no other producer of 'sms.notify': git grep -n "sms.notify" -> 3 hits, listed
```

Promote a line from `inferred` to `read` or `run` in place, as above, so the ledger shows how the claim was settled. Lines still marked `inferred` when the reading stops go into "Uncertain" or "Not verified".

## 7. Text diagrams

Add a diagram when a flow has more than four hops or crosses a process boundary. It shows at a glance which process each hop runs in, which a numbered list cannot.

Conventions:

- One hop per `->`, written as `file:line` with a short name. Leave out the directory when the path list beside it has the full path.
- A boundary is its own line with a labelled double arrow: `== HTTP POST /path ==>`, `== SQL ==>`, `== queue 'name' ==>`, `== cron 0 2 * * * ==>`.
- The process or machine goes in square brackets at the right edge: `[browser]`, `[api process]`, `[Postgres]`, `[outside the repository]`.
- Several triggers are listed on the first line, separated by `/`.
- Plain characters only, at most about 100 columns, so it survives a terminal, a commit message and a chat window.

For a repository map, a parts diagram uses the same marks with imports as arrows:

```
web/ ---- HTTP ----> api/ ---- SQL ----> Postgres
  \                  |  \--- queue ---> worker/ ---- HTTPS ---> SMS provider
   \                 |                    |
    +----------------+--------------------+----> packages/contracts (imported by all three)
```

Draw only what the ledger supports. An arrow is a claim like any other, and a box that came from a folder name alone belongs under "Not verified".
