# Designing tools and MCP servers for agents

A tool's consumer is a model with no memory of your codebase, a limited context window and only the text you give it. Everything it knows about the tool is the name, the description, the parameter schema and whatever came back last time. Judge the design by one question: can a model that has only these tools complete a realistic, multi-step task?

## Choosing the tool set

- **Coverage or workflows.** Thin tools that mirror the underlying API let the agent compose anything; workflow tools that bundle several calls (`schedule_meeting` instead of list-free-slots plus create-event) save round trips and context for common tasks. Some clients run code that combines basic tools well; others do better with higher-level tools. When unsure, cover the API's common operations first, then add workflow tools for the tasks you see agents fumble.
- **Keep each tool focused.** One operation, one clear result. A tool with a `mode` argument that changes what it does is two tools sharing a name.
- **Start with the most common operations**, not the full endpoint list. Every tool definition is paid for in context on every request.

## Names

- snake_case, verb first after the service prefix: `slack_send_message`, `github_list_repos`, `asana_search_tasks`.
- Always include the service prefix. Tools from several servers share one namespace, and a bare `search` or `send_message` collides or gets picked by mistake.
- Server names: `{service}-mcp-server` for Node packages, `{service}_mcp` for Python. No version numbers in the name.

## Descriptions

The description decides whether and how the tool gets called. Code comments are not extracted; only the registered description and the per-parameter descriptions reach the model.

A good description states, in this order:

1. what the tool does, in one sentence
2. what it returns
3. when to use a sibling tool instead
4. one or two example requests

```
Search users by name or email. Returns up to `limit` matches with id, display name and email.
Use example_get_user when you already have a user ID.
Examples: "find Minh in the design team", "who has the address an@example.com".
```

It must match actual behavior exactly. A description that promises more than the tool does produces confident wrong calls.

## Input schema

```typescript
const SearchInput = z.strictObject({
  query: z.string().min(2).max(200).describe('Text to match against user names and emails'),
  limit: z.number().int().min(1).max(100).default(20).describe('Maximum number of users to return'),
  offset: z.number().int().min(0).default(0).describe('Number of matches to skip, for pagination'),
  response_format: z.enum(['markdown', 'json']).default('markdown')
    .describe("'markdown' for readable text, 'json' for structured data"),
});
```

- Describe every parameter; include an example value where the format is not obvious (`"User ID, e.g. 'U123456789'"`).
- Constrain with ranges, lengths and enums so bad calls fail at validation with a message the model can act on.
- Give defaults so the common call needs few arguments.
- Reject unknown arguments (a strict object). Silently dropping a misspelled argument makes the model think it filtered when it did not.
- Sanitize what the schema cannot express: file paths against traversal, URLs and identifiers against injection, sizes and ranges.

## Responses

Offer two formats and let the caller choose:

| Format | For | Shape |
|---|---|---|
| Markdown (default) | The model reading and reasoning | Headings and lists, human-readable dates, display names with IDs in parentheses, no verbose metadata |
| JSON | Programmatic processing or chaining | Complete fields, consistent names and types |

When the protocol supports structured output, return the data both as structured content and as the same JSON serialized in a text block. Declare an output schema only on tools whose output is always JSON, and build the structured result by parsing upstream data through that schema, which also validates the upstream response.

### Pagination

List and search tools take `limit` and `offset` (or a cursor) and say where the next page starts:

```json
{ "total": 150, "count": 20, "offset": 0, "items": [], "has_more": true, "next_offset": 20 }
```

In Markdown mode, end the text with the instruction itself: `More results: call again with offset=20.`

### Response size

Cap every response at a fixed character budget; 25,000 characters is a sound default. Stay under it by returning fewer items, never by cutting text mid-item, so that `next_offset` points at the first item left out and structured data still matches the text. Measure the text actually sent, including pretty-printing and the page fields.

```typescript
let items = all;
let out = render(items);
while (items.length > 1 && out.text.length > CHARACTER_LIMIT) {
  items = items.slice(0, Math.ceil(items.length / 2));
  out = render(items);
}
```

A response that floods the context is worse than an error: the model loses earlier instructions and cannot recover.

## Errors

There are two channels, and the model sees only one.

- **Tool errors** are ordinary results flagged as errors. The model reads them, so write them as instructions for recovery.
- **Protocol errors** (malformed request, unknown method) go to the client application. The model never sees them.

```typescript
return {
  isError: true,
  content: [{
    type: 'text',
    text: "No channel named 'general-eng'. Call slack_list_channels to see valid names, or pass a channel ID.",
  }],
};
```

| Weak | Actionable |
|---|---|
| `Error: 404` | `No task with ID 'T-99'. Use asana_search_tasks to find the task ID.` |
| `Too many results` | `Query matched 4,812 items. Add a date range or set status='open' to narrow it.` |
| `Unauthorized` | `The API token lacks the 'files:read' scope. Ask the user to reconnect with that scope.` |

Do not include stack traces, SQL, internal hostnames or raw upstream error bodies. Log those server-side.

## Annotations

| Annotation | True when the tool | Default if omitted |
|---|---|---|
| `readOnlyHint` | does not modify anything | false |
| `destructiveHint` | may delete or overwrite data | true |
| `idempotentHint` | can be repeated with the same arguments with no extra effect | false |
| `openWorldHint` | talks to an external system | true |

Clients use them to auto-approve read-only tools or confirm destructive ones. They are hints: enforce permissions in the server, and never let a client's decision rest on an annotation alone.

## Transport and runtime

| | stdio | Streamable HTTP |
|---|---|---|
| Use for | Local tools, one user, launched by the client | Remote services, many clients |
| Setup | None | A web service |
| Notes | Nothing may write to stdout except protocol messages; log to stderr | Prefer stateless JSON responses; they scale and debug more simply than sessions and streams |

- Server-sent events as a standalone transport is superseded by streamable HTTP; do not build new servers on it.
- An HTTP server running locally binds to `127.0.0.1`, not `0.0.0.0`, and validates the `Origin` header, otherwise any web page can reach it through DNS rebinding.
- A server exposed beyond localhost needs authentication. Validate tokens on every request and accept only tokens issued for this server.
- Secrets come from environment variables, are checked at startup, and fail with a message that names the missing variable.
- Pass the request's cancellation signal to upstream calls and set a timeout. An agent that gives up should not leave work running.
- Create shared clients (HTTP, database) once at module scope; create per-connection server state per connection.

## Security

- Treat tool arguments as untrusted input, the same as an HTTP request body. The model may be relaying text from a web page or document.
- Treat tool output as untrusted too when it contains third-party content; do not let fetched text become instructions.
- Scope the server's own credentials to the minimum, and require confirmation for destructive or irreversible actions.
- Bound consumption: page sizes, result caps, rate limits, recursion depth.

## Evaluating the tool set

Compiling and passing unit tests proves the handlers run. It does not prove a model can use them. Write an evaluation set and run it with a model that has only the tools.

Write 10 questions. Each must be:

- **Read-only and independent.** No question depends on another or needs a write.
- **Multi-step.** Several tool calls, often paging or joining results from two tools. If one keyword search answers it, it tests nothing.
- **Phrased like a person, not like the data.** Use paraphrase and context ("the initiative about customer onboarding finished late last year") rather than exact titles.
- **Stable.** Based on closed, historical data. Not "how many open issues are there", which changes daily.
- **Verifiable by string comparison.** One short answer: a name, an ID, a date, a number, true or false. If several formats are possible, state the format in the question ("answer as YYYY-MM-DD").

Process:

1. Read the tool list and schemas without calling anything, and without reading the server's source.
2. Explore real content with read-only calls, small limits (under 10) and pagination, so exploration does not flood your own context.
3. Draft questions from what you found, then solve each yourself with the tools to confirm the answer.
4. Run the set. For every miss, read the transcript and find the cause: an unclear description, a missing filter, an oversized response, an error that gave no next step. Fix the tool, not the question.

Example:

```
Q: Among bugs reported in January 2024 and marked critical, which assignee resolved the highest
   share of their bugs within 48 hours? Answer with the username.
A: alex_eng
```

It needs filtering by date and priority, grouping, timestamp arithmetic and probably paging, and the answer is one stable string.

## Checklist

- [ ] Tool names are snake_case with a service prefix and start with a verb
- [ ] Every description says what the tool does, what it returns and when to use a sibling instead
- [ ] Every parameter has a description, constraints and, where sensible, a default; unknown arguments are rejected
- [ ] List and search tools paginate and report how to fetch the next page
- [ ] Responses stay under the character budget by returning fewer items
- [ ] Tool errors say what went wrong and what to try next, and leak no internals
- [ ] Annotations are set and correct
- [ ] A stdio server writes nothing but protocol messages to stdout
- [ ] A local HTTP server binds to loopback and checks `Origin`; a remote one authenticates
- [ ] Upstream calls have timeouts and honor cancellation
- [ ] Ten evaluation questions exist, have verified answers, and were run against the tools
