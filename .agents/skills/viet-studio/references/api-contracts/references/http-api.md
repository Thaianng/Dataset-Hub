# HTTP API design: REST and GraphQL

Conventions to fix once per API and then apply without exception. Consistency matters more than which convention you pick, because consumers generalize from the first endpoint they use.

## Resources and methods

```
GET    /api/tasks                list (filter, sort and page with query parameters)
POST   /api/tasks                create, returns 201 and the created resource
GET    /api/tasks/:id            read one
PATCH  /api/tasks/:id            partial update, only provided fields change
DELETE /api/tasks/:id            delete, returns 204, succeeds if already gone
GET    /api/tasks/:id/comments   sub-resource list
POST   /api/tasks/:id/comments   create under the parent
```

- Plural nouns for collections, no verbs in paths. An action that is not CRUD becomes a sub-resource (`POST /api/tasks/:id/archive`) or a state field updated with PATCH.
- Nest one level at most. `/tasks/:id/comments` is fine; `/teams/:t/projects/:p/tasks/:id/comments/:c` forces every client to carry four identifiers it already has in the comment ID.
- Prefer PATCH to PUT for updates. PUT requires the full object, so a client built against an older schema silently erases fields it does not know about.
- GET never changes state. Caches, prefetchers and crawlers will call it.
- Return the resource after a write so the client does not need a second request to learn server-generated fields.

## Naming

| Thing | Convention | Example |
|---|---|---|
| Paths | lowercase, plural, kebab-case for multiword | `/api/task-templates` |
| Query parameters and JSON fields | camelCase (or snake_case; choose one for the whole API) | `sortBy`, `createdAt` |
| Booleans | `is`, `has`, `can` prefix | `isComplete`, `hasAttachments` |
| Enum values | UPPER_SNAKE strings, never integers | `"IN_PROGRESS"` |
| Timestamps | ISO 8601 UTC strings, suffix `At` | `"2026-03-01T09:30:00Z"` |
| Identifiers | opaque strings, even if numeric today | `"task_8f3k2"` |
| Money | integer minor units plus currency code | `{ "amount": 1999, "currency": "USD" }` |

Opaque string IDs keep you free to change the storage key later; a numeric ID invites clients to sort by it, increment it or infer creation order, and then that behavior is part of the contract.

## Status codes for success

| Status | Use |
|---|---|
| 200 | Read or update, with a body |
| 201 | Created; include the resource and a `Location` header |
| 202 | Accepted for asynchronous processing; include a status URL |
| 204 | Success with no body (delete) |

Error statuses and the error envelope are in the main skill file. Two additions:

- Use 404, not 403, for resources the caller is not allowed to know exist, otherwise the status code leaks existence.
- Validation errors list every failing field in `details`, not only the first, so a form can show them all in one round trip.

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Invalid task data",
    "details": { "fieldErrors": { "title": ["Required"], "dueDate": ["Must be in the future"] } }
  }
}
```

## Pagination

Cursor pagination (default):

```
GET /api/tasks?limit=20&cursor=eyJpZCI6MTQyfQ
```

```json
{ "data": [], "page": { "limit": 20, "nextCursor": "eyJpZCI6MTYyfQ", "hasMore": true } }
```

- The cursor is opaque to the client. Encode the sort key and a tiebreaker (usually the primary key) so the order is total and stable.
- Omit `nextCursor` when there are no more results; do not return an empty string a client might send back.
- Do not return a total count by default. Counting a large filtered set is often the slowest part of the query. Offer it behind an explicit parameter if a consumer needs it.

Offset pagination (small, stable sets where the UI jumps to a page number):

```
GET /api/tasks?page=3&pageSize=20
```

```json
{ "data": [], "page": { "page": 3, "pageSize": 20, "totalItems": 142, "totalPages": 8 } }
```

Rules for both:

- A default limit (20) and a hard maximum (100). A request above the maximum is clamped or rejected with 422; pick one and document it.
- A stable default sort. An unspecified order becomes a dependency the first time the database happens to return rows in insertion order.
- Never load the whole set into memory to slice it.

## Filtering and sorting

```
GET /api/tasks?status=IN_PROGRESS&assignee=user_123&createdAfter=2026-01-01&sortBy=createdAt&sortOrder=desc
```

- One query parameter per filterable field, exact match by default. Range filters use suffixes (`createdAfter`, `createdBefore`).
- Reject unknown filter and sort fields with 422. Silently ignoring them makes a typo look like "no filter", and returns everything.
- Only allow sorting on indexed fields. An allowlist also prevents sort parameters from reaching the query builder unchecked.

## Partial updates

```
PATCH /api/tasks/123
{ "title": "Updated title" }
```

- An absent field means "leave it alone". An explicit `null` means "clear it". Make the difference part of the contract and test both.
- For concurrent edits, return a version (`ETag` header or a `version` field) and accept it back (`If-Match` or in the body); answer a stale version with 409 so one editor does not silently overwrite another.

## Versioning

- The default is no new version: add optional fields and new endpoints.
- When a break is unavoidable, version the whole API surface in one visible place. A path prefix (`/v1/`) is the easiest to route, log and see in a bug report. Do not version individual endpoints independently; clients end up on a mix nobody tested.
- A new version is a migration project, not a parallel product. Follow `evolving.md`: usage telemetry on the old version, a migration guide, a removal date.
- For libraries and packages, the version number is the contract: breaking means a major bump, additive a minor, fix a patch. A behavior change consumers could observe is breaking even if the diff is one line.

## Rate limits and long-running work

- Return 429 with `Retry-After`. Document the limits; undocumented limits get discovered in production.
- Work longer than a request should take: return 202 with a status URL, make the status resource pollable, and include the final result or a link to it when done. Do not hold a connection open and hope.

## GraphQL

The same laws apply; the mechanics differ.

- **Evolve, do not version.** Add fields and types; mark old ones with `@deprecated(reason: "Use fullName. Removal after 2026-09-01.")` and remove them only when field-level usage reads zero.
- **Nullability is a contract.** A non-null field that fails nulls out its parent, and the failure propagates upward to the nearest nullable ancestor. Make a field non-null only when it truly cannot fail independently. Making a nullable field non-null is safe for clients; the reverse is breaking.
- **Lists use connections.** Cursor-based `first`/`after` with `edges`, `node` and `pageInfo { hasNextPage endCursor }`. Enforce a maximum `first`.
- **Mutations take one input object and return a payload type**, not a bare entity, so fields can be added to both sides later.

```graphql
type Mutation {
  createTask(input: CreateTaskInput!): CreateTaskPayload!
}
input CreateTaskInput { title: String!, description: String, clientMutationId: ID }
type CreateTaskPayload { task: Task, userErrors: [UserError!]! }
type UserError { code: String!, message: String!, field: [String!] }
```

- **Expected failures are data, unexpected ones are errors.** Validation and business-rule failures go in the payload (`userErrors`, or a result union) where they are typed and discoverable. The top-level `errors` array is for faults the client cannot handle.
- **Bound the cost.** Limit query depth and complexity, and batch per-request lookups (the dataloader pattern), otherwise one nested query becomes hundreds of database calls.
- **Enum additions are breaking for clients that switch exhaustively.** Tell clients to handle unknown values from the start.

## Review checklist

- [ ] Paths are plural nouns; no verbs; at most one level of nesting
- [ ] One naming convention for fields and parameters across the API
- [ ] IDs are opaque strings; timestamps are ISO 8601 UTC; money is integer minor units
- [ ] Every list has a default limit, a maximum, a stable sort and a next-page pointer
- [ ] Unknown filters and sort fields are rejected, not ignored
- [ ] PATCH distinguishes absent from null
- [ ] Writes return the resulting resource
- [ ] One error envelope; validation errors list all failing fields
- [ ] 404 used where 403 would leak existence
- [ ] Rate limits documented and answered with 429 and `Retry-After`
- [ ] The schema or types ship in the same change as the implementation
