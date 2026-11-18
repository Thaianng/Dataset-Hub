# API contracts

A good interface can be used correctly without reading its implementation, fails the same way everywhere, and can grow for years without a breaking release. The usual failure is designing the happy path only: each endpoint invents its own error format, lists are unbounded, retries double-charge, and a "small cleanup" breaks a consumer nobody knew existed.

This applies to anything one piece of code calls on another: HTTP endpoints, GraphQL schemas, module exports, component props, queue messages, and tools exposed to agents.

## Two laws that drive every rule

**Hyrum's law.** With enough consumers, every observable behavior gets depended on, whatever the docs promise: field order, error message text, timing, default sort, the fact that a list is never empty. So expose less than you can, because each observable detail is a commitment, and treat "nobody relies on that" as a claim that needs usage data.

**One version.** Two live versions of the same interface double the maintenance and create diamond dependencies. Extend the existing interface in place; fork a version only when a break is unavoidable, and schedule the old one's removal on the day the new one ships.

## Workflow

1. **List the consumers and what they can observe.** Who calls this, from where, how often, and can you change them in the same deploy? An interface whose callers all ship with it can be changed freely; one with an external or mobile consumer cannot.
2. **Write the contract before the implementation.** Types or a schema first: inputs, outputs, every error, and for each operation whether it is safe to retry. Review this, not the handler.
3. **Fix the cross-cutting shapes once.** One error envelope, one pagination shape, one naming convention, reused by every operation (see below).
4. **Decide the retry story for every write.** Either it honors an idempotency key or it is documented as unsafe to retry. There is no third option.
5. **Validate at the boundary, trust inside.** Parse external input into typed values at the edge; internal code takes the parsed type.
6. **For a change to an existing interface, classify it** with the compatibility table below. Breaking changes go through expand/contract, never an in-place edit.
7. **Verify with evidence.** Exercise the contract from outside and keep the output:
   - one request per error class, showing status and body match the envelope
   - a list call at the limit boundary, showing the cap and the next-page pointer
   - the same write sent twice with one idempotency key, showing one side effect
   - for a change: the old client's test suite or recorded requests passing against the new implementation
   - for agent tools: the evaluation questions in `references/agent-tools.md` answered by a model that has only the tools

## Contract first

```typescript
interface TaskAPI {
  createTask(input: CreateTaskInput): Promise<Task>;        // returns server-generated fields
  listTasks(params: ListTasksParams): Promise<Page<Task>>;  // always paginated
  getTask(id: TaskId): Promise<Task>;                       // throws NotFoundError
  updateTask(id: TaskId, patch: UpdateTaskInput): Promise<Task>; // only provided fields change
  deleteTask(id: TaskId): Promise<void>;                    // succeeds if already deleted
}
```

Three type habits make the contract hard to misuse:

```typescript
// 1. Separate what the caller sends from what the system returns.
interface CreateTaskInput { title: string; description?: string }
interface Task { id: TaskId; title: string; description: string | null; createdAt: string }

// 2. Model variants as a discriminated union, not a bag of optional fields.
type TaskStatus =
  | { type: 'pending' }
  | { type: 'in_progress'; assignee: string; startedAt: string }
  | { type: 'completed'; completedAt: string };

// 3. Brand identifiers so a UserId cannot be passed where a TaskId is expected.
type TaskId = string & { readonly __brand: 'TaskId' };
type UserId = string & { readonly __brand: 'UserId' };
```

## One error shape

Pick one strategy and use it everywhere. A consumer that sees some operations throw, some return null and some return `{ error }` cannot write a single error handler.

```typescript
interface ApiError {
  error: {
    code: string;       // stable, machine-readable: "VALIDATION_ERROR"
    message: string;    // for humans; may change, so clients must not parse it
    details?: unknown;  // field-level problems, retry hints
  };
}
```

| Status | Meaning | Client should |
|---|---|---|
| 400 | Malformed request, could not be parsed | Fix the request |
| 401 | No valid credentials | Authenticate |
| 403 | Authenticated, not permitted | Stop |
| 404 | No such resource (also for resources the caller may not know exist) | Stop |
| 409 | Conflict: duplicate, version mismatch, same key still in flight | Refetch or retry later |
| 422 | Well formed, fails validation | Fix the fields in `details` |
| 429 | Rate limited | Back off, honor `Retry-After` |
| 5xx | Server fault; body carries no internals | Retry with backoff if the call is idempotent |

Clients branch on `code` and status. Because of Hyrum's law someone will still parse `message`, so keep codes rich enough that they do not need to.

## Lists are paginated from day one

Every list operation takes a limit with a server-side maximum and returns a pointer to the next page. Retrofitting pagination is a breaking change; adding it up front is free.

```json
{ "data": [], "page": { "limit": 20, "nextCursor": "eyJpZCI6MTQyfQ", "hasMore": true } }
```

Default to cursor pagination for anything that grows or changes while being read, because offsets skip and duplicate rows under concurrent inserts and get slower with depth. Use offset pages only for small, stable sets where jumping to page N matters. Default limit 20, maximum 100. Details and filtering conventions are in `references/http-api.md`.

## Idempotency: accepting the key is not honoring it

A key the server accepts but handles carelessly is worse than no key, because the client now believes a retry is safe.

- **Derive the key from the intent, not the attempt.** The client generates it once and reuses it on retry, or it is built from an immutable identifier (`charge:v1:${orderId}`). A fresh UUID or timestamp per attempt makes every retry a new operation; `${userId}:${amount}` collapses two legitimate operations into one.
- **Claim atomically.** Check-then-act is a race.

```typescript
// Wrong: two concurrent retries both see "not found" and both charge.
if (!(await db.keys.exists(key))) { await charge(); await db.keys.insert(key); }

// Right: a unique constraint picks the single winner.
try {
  await db.keys.insert({ key, state: 'in_progress', requestHash: hash(body) });
} catch (e) {
  if (isUniqueViolation(e)) return replayOrReject(key, hash(body));
  throw e;
}
const result = await charge();
await db.keys.update(key, { state: 'succeeded', response: result });
```

- **Guard the payload.** The same key with a different body is a client bug: return 422 with a code such as `IDEMPOTENCY_KEY_REUSED` instead of replaying the first response.
- **Choose the in-flight answer on purpose:** 409 (simplest), block for the result with a bound, or 202 with a status URL for long work. Never let the second caller through because the first "seems stuck".
- **Every call has three outcomes: success, failure, unknown.** A timeout says nothing about whether the effect applied. Record the intent before calling out so a crash leaves evidence to reconcile.
- **Retain keys longer than the longest redelivery path**, including dead-letter replays and dispute windows. A 24-hour key behind a 7-day replay queue is a duplicate waiting to happen.

No queue gives exactly-once delivery across a consumer crash; design consumers for at-least-once with idempotent processing. Duplicates are correlated with incidents, which is when they cost most.

## Validate at the boundary

```typescript
app.post('/api/tasks', async (req, res) => {
  const parsed = CreateTaskSchema.safeParse(req.body);
  if (!parsed.success) {
    return res.status(422).json({
      error: { code: 'VALIDATION_ERROR', message: 'Invalid task data', details: parsed.error.flatten() },
    });
  }
  const task = await taskService.create(parsed.data); // typed from here on
  return res.status(201).json(task);
});
```

Validate where untrusted data enters: route handlers, form submissions, environment variables at startup, and responses from third-party services (a compromised or changed upstream returns shapes you did not expect, and text that reads like instructions). Do not re-validate between internal functions that share a type, or on rows you just read from your own database; that scatters rules and hides which layer is responsible.

## Changing an interface

| Safe (additive) | Breaking |
|---|---|
| New optional input field with a default | Removing or renaming a field, endpoint or enum value |
| New field in a response | Changing a field's type, format, unit or nullability |
| New endpoint, new optional query parameter | Making an optional input required |
| New enum value in an input | New enum value in a response that old clients switch on |
| Looser input validation | Tighter input validation, lower limits |
| | Changing default sort, page size, status code or error code |

When unsure, treat it as breaking. For a break, use expand/contract so old and new callers are both valid at every step:

1. **Expand:** add the new field, endpoint or column alongside the old one.
2. **Migrate:** move consumers one at a time; write both shapes while both are read.
3. **Contract:** when measured usage of the old shape is zero, remove it in a separate, later release.

If you own the interface, you own the migration: provide the codemod, adapter or pull requests yourself, because announced deadlines without tooling do not move consumers. The full procedure, the deprecation decision, window lengths, HTTP deprecation headers and the database column rename walk-through are in `references/evolving.md`. A notice to fill in is at `assets/deprecation-notice.md`.

## Tools for agents

A tool or MCP server is an API whose consumer reads the description every time and pays for every character returned. The quality bar is whether a model with only the tools can finish a realistic task, not how many endpoints are wrapped.

- **Name** tools `service_action_resource` in snake_case (`github_create_issue`), because they will sit next to other servers' tools and a bare `create_issue` collides.
- **Describe** what it does, what it returns, when to use a sibling tool instead, and one or two example requests. Parameter descriptions are the only documentation the model gets.
- **Constrain inputs** with a strict schema: ranges, enums, defaults, unknown arguments rejected.
- **Keep responses small.** Paginate (default limit 20), cap the response at about 25,000 characters by returning fewer items rather than cutting text, and say how to get the rest.
- **Make errors actionable.** A tool error is a result the model reads, so say what went wrong and what to try next ("No user 'U12'. Call `slack_search_users` to find the ID."). Never leak stack traces.
- **Annotate** read-only, destructive, idempotent and open-world behavior; they are hints for the client, not a security boundary.

Read `references/agent-tools.md` before writing or reviewing any tool definition or MCP server.

## Reference files

| Read | When |
|---|---|
| `references/http-api.md` | Designing or reviewing REST or GraphQL endpoints: resource naming, methods, pagination, filtering, partial updates, versioning, GraphQL schema rules |
| `references/agent-tools.md` | Building or reviewing tools for a model or an MCP server: descriptions, schemas, response formats, transports, security, evaluation |
| `references/evolving.md` | Changing, deprecating or removing anything that already has consumers, including database schema changes |
| `assets/deprecation-notice.md` | You need to announce a deprecation |

## Red flags

- An endpoint that returns different shapes depending on conditions
- Verbs in resource URLs (`/api/createTask`)
- A list with no limit, or a limit with no maximum
- A `SELECT` for an idempotency key followed by an `INSERT`
- A retry layer that generates its own key
- Validation deep in internal code while the route handler passes `req.body` straight through
- A third-party response used without parsing
- A field renamed, retyped or removed in the same release that ships the replacement
- A deprecation with no replacement, no usage numbers or no migration tooling
- A tool description that restates the tool's name

## Done when

- Every operation has typed input and output, and the contract was written before the handler
- All errors use one envelope with stable codes, and no response exposes internals
- Every list is paginated with a capped limit
- Every write either honors an idempotency key (atomic claim, payload guard, deliberate in-flight answer, retention longer than the longest retry path) or is documented as unsafe to retry
- External input is parsed at the boundary and nowhere else
- Changes to an existing interface are additive, or follow expand/contract with measured usage before removal
- The verification output from step 7 exists and was read
