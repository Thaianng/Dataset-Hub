# Security checklist for review

A reviewer's pass over a change that handles input, identity, data or outbound calls. Start from where untrusted data enters, not from a list of vulnerability names; then use the area checks. Hardening a whole application before launch is `ship-safely` work; this file is for judging a diff.

## Contents

- Start from trust boundaries
- Input and injection
- Authentication and sessions
- Authorization
- Responses, headers and CORS
- Server-side fetches
- File uploads
- Destructive operations on paths
- Secrets
- Dependencies and supply chain
- Personal data
- LLM features
- Rate limiting
- Severity and what a security finding must contain
- Category reference

## Start from trust boundaries

Spend five minutes as the attacker before checking any control.

1. **Find where untrusted data crosses in.** HTTP requests, form fields, uploads, webhooks, third-party API responses, queue messages, model output. Also values that look internal because the operating system delivered them: another process's arguments or environment, filenames on a shared volume, a path inside a job payload. Trust follows who wrote the value, not which channel carried it.
2. **Name what is worth taking or breaking**: credentials, personal data, payment data, admin actions, money movement.
3. **Ask six questions at each boundary:**

| Threat | Question | Usual control |
|---|---|---|
| Spoofing | Can someone pose as a user or service? | Authentication, signature verification |
| Tampering | Can data be altered in transit or at rest? | Integrity checks, parameterized queries, TLS |
| Repudiation | Can an action be denied afterwards? | Audit log of security events |
| Information disclosure | Can data leak? | Field allowlists, encryption, generic errors |
| Denial of service | Can it be overwhelmed? | Rate limits, size caps, timeouts |
| Elevation of privilege | Can a user gain rights they should not have? | Per-resource authorization, least privilege |

4. **Write the abuse case** for the feature under review: "how would I misuse this?" If the change has no test for it, that is a finding.

Changes that warrant asking the user before approving, whatever the code quality: a new or altered authentication flow, a new category of sensitive data stored, a new external integration, a CORS change, a new upload handler, a change to rate limiting, a grant of elevated permissions.

## Input and injection

- [ ] Every external input is validated at the boundary against a schema: allowed shape, lengths, ranges, enums, formats. Allowlist, not denylist.
- [ ] Invalid input is rejected (422 with structured details), and code past the boundary uses only the parsed, typed value.
- [ ] Client-side validation is never the only validation.
- [ ] Queries are parameterized. No SQL, NoSQL filter or shell command is built by string concatenation or interpolation.
- [ ] Output is encoded by the framework's auto-escaping. Raw HTML insertion (`innerHTML`, `dangerouslySetInnerHTML`, `v-html`) takes only sanitized content from an allowlist sanitizer.
- [ ] No `eval`, `new Function` or dynamic `require` on anything a user influences.
- [ ] Redirect targets are checked against an allowlist (open redirect).
- [ ] Deserialization of untrusted data does not instantiate arbitrary types.

```ts
// Finding
const rows = await db.query(`SELECT * FROM users WHERE id = '${userId}'`);
// Fix
const rows = await db.query('SELECT * FROM users WHERE id = $1', [userId]);
```

## Authentication and sessions

- [ ] Passwords hashed with bcrypt (12 rounds or more), scrypt or argon2. Never reversible encryption, never a plain hash.
- [ ] Session cookies are `httpOnly`, `secure`, and `sameSite` `lax` or `strict`, with a bounded lifetime. `sameSite: none` sends the cookie on cross-site requests and removes the built-in CSRF defense.
- [ ] Auth tokens are not kept in `localStorage` or other script-readable storage.
- [ ] The session secret and signing keys come from the environment, and startup fails if they are missing.
- [ ] Login is rate limited: about 10 attempts per 15 minutes per account or address.
- [ ] Password reset tokens are single use and expire within an hour.
- [ ] Tokens are fully validated: signature, expiry, issuer, audience.
- [ ] OAuth flows use PKCE and a `state` parameter.

## Authorization

- [ ] Every protected endpoint checks authentication.
- [ ] Every access to a specific resource checks that this user may act on this resource (owner or role). Being logged in is not enough. This is the most common serious miss: change the ID in the URL and read someone else's record.
- [ ] Admin routes verify the admin role server-side.
- [ ] API keys and service accounts carry the minimum scope.
- [ ] Webhook payloads are verified by signature before use.

```ts
const task = await tasks.findById(req.params.id);
if (!task) return res.status(404).json({ error: { code: 'NOT_FOUND' } });
if (task.ownerId !== req.user.id) return res.status(403).json({ error: { code: 'FORBIDDEN' } });
```

## Responses, headers and CORS

- [ ] Sensitive fields (`passwordHash`, reset tokens, internal flags) are stripped before a record is returned. Prefer building the response from an explicit field list.
- [ ] Error bodies are generic. No stack trace, SQL text or internal path reaches the client; details go to the server log.
- [ ] Failures fail closed: an error in an authorization or validation step denies the request.
- [ ] Security headers are present and were not loosened for convenience:

```
Content-Security-Policy: default-src 'self'; script-src 'self'
Strict-Transport-Security: max-age=31536000; includeSubDomains
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
Referrer-Policy: strict-origin-when-cross-origin
Permissions-Policy: camera=(), microphone=(), geolocation=()
```

- [ ] A content security policy starts from `default-src 'self'` and is tightened, not opened up with `unsafe-inline` or wildcards to make an error go away.
- [ ] CORS lists explicit origins from configuration. A wildcard origin together with credentials is always a finding.
- [ ] Third-party scripts come from trusted origins with integrity hashes.

## Server-side fetches

Any URL a user influences (webhooks, import from URL, image proxy, link preview) can be aimed at internal services.

- [ ] Scheme and host are allowlisted.
- [ ] All DNS records for the host are resolved, and the request is refused if any is loopback, link-local (including the cloud metadata address `169.254.169.254`), private or unique-local, for IPv4 and IPv6.
- [ ] Redirects are not followed.
- [ ] Known gap: checking the address and then fetching by name resolves DNS twice, so a short-lived record can point somewhere else in between. For high-risk surfaces, connect to the address that was checked, or route through a filtering proxy.

## File uploads

- [ ] MIME type allowlisted, size capped.
- [ ] Content verified by signature bytes when it matters. The extension and the declared type prove nothing.
- [ ] Stored under a generated name outside any executable or web-served directory; the user-supplied filename is never used as a path.

## Destructive operations on paths

A delete, move or overwrite is only as safe as the value naming its target. A shape check ("absolute, at least one directory deep") proves the path is well formed, not that it is yours; that is how a cleanup job removes the root instead of the leaf. Require all three before the call:

1. The target, with symlinks resolved, sits under an allowlisted root. Compare resolved paths, never raw strings.
2. It is at least one level below that root, so the root itself can never be the target.
3. There is evidence of ownership read before the operation, coming from authenticated state rather than from the same payload that named the path.

On refusal, log the rejected target and stop. Falling back to a broader default path is the exact failure this guards against.

```js
import { realpath } from 'node:fs/promises';
import { relative, isAbsolute, sep } from 'node:path';

const ALLOWED_ROOTS = ['/var/lib/myapp/sessions']; // a list, not a pattern

export async function resolveDeletable(candidate) {
  const target = await realpath(candidate); // resolves symlinks; throws if it does not exist
  for (const root of ALLOWED_ROOTS) {
    const rel = relative(await realpath(root), target);
    // '' is the root itself; '..' or '../x' is outside. A child named '..cache' is fine,
    // which is why this is not a plain startsWith('..').
    const outside = rel === '' || rel === '..' || rel.startsWith('..' + sep) || isAbsolute(rel);
    if (!outside) return target;
  }
  throw new Error(`refusing: ${target} is not below an allowed root`);
}
```

Two limits a reviewer should state when they see this pattern. A marker file inside the tree is self-attestation, since anything that can write there can write the marker. And resolving a path and then operating on the name leaves a window in which another process can swap a parent directory; on a shared volume the operation must hold the target by descriptor without following links, or the hierarchy must be immutable for the duration.

## Secrets

- [ ] No keys, passwords or tokens in source, fixtures, comments or commit history.
- [ ] `.env.example` holds placeholders; real `.env*` files, `*.pem` and `*.key` are ignored by git.
- [ ] Secrets are not logged, not placed in URLs, not echoed in error messages.
- [ ] Check staged work without printing values:

```bash
git diff --cached -i -G'password|secret|api_key|token' --name-only
```

A secret that has reached a remote is compromised from that moment. The order is: revoke and reissue first, then clean history. Removing the line is not a fix.

## Dependencies and supply chain

- [ ] A new dependency is justified, maintained, license-compatible, and was looked at: owner, release age, install scripts, transitive additions, and the name itself (typosquats differ by a character).
- [ ] Exactly one lockfile at the project or workspace root, committed, and its diff reviewed. CI installs from it without rewriting it (`npm ci`, `pnpm install --frozen-lockfile`, `yarn install --immutable`).
- [ ] The package manager's audit was run against the committed lockfile.
- [ ] Critical and high advisories are triaged by reachability, not by count:

| Severity | Reachable in runtime, build, test or deploy paths? | Action |
|---|---|---|
| Critical or high | Yes | Fix now: update, patch or replace |
| Critical or high | Confirmed no | Fix soon; not a blocker |
| Moderate | Yes, in production | Next release |
| Moderate | Development only | Backlog |
| Low | Either | With routine updates |

- [ ] No forced remediation (`npm audit fix --force` and equivalents) applied blindly; it can cross major versions.
- [ ] Every deferral records a reason and a review date.
- [ ] Dependency install scripts are not run unreviewed. Install with scripts disabled first, read the scripts that want to run, and allow only the ones needed through the package manager's own allowlist.

An audit only matches known advisories. It says nothing about a package that turned malicious last week, which is why the lockfile diff and new-package review matter more than a clean audit.

## Personal data

- [ ] New fields are classified: non-personal; personal (name, email, IP address, device and user identifiers); sensitive (health, finance, location, biometrics, government identifiers, anything about minors).
- [ ] Each personal field is collected for a stated purpose. "Might be useful later" is not one.
- [ ] Personal data stays out of logs, analytics events and error reports.
- [ ] Each store has a retention limit and a deletion path that reaches backups, caches, search indexes and analytics copies. Deletion that only flips a flag is a finding.
- [ ] Export and deletion requests can be served: a user's data is findable across the schema.
- [ ] Sending personal data to an analytics, advertising or LLM vendor is sharing, and needs consent and an agreement with the vendor.

## LLM features

- [ ] Model output is treated as untrusted input. It never goes into `eval`, a query, a shell, `innerHTML` or a file path without parsing, schema validation and encoding.
- [ ] Permissions are enforced in code. The system prompt is not a security boundary; text in a user message, a fetched page or a document can carry instructions.
- [ ] Secrets, other tenants' data and anything that must not leak are kept out of the context window. Assume the system prompt can be extracted.
- [ ] Tools exposed to the model have scoped permissions and validated arguments; destructive or irreversible actions require confirmation.
- [ ] Tokens, request rate and loop or recursion depth are capped.
- [ ] Retrieval data is partitioned per tenant, and documents are validated before indexing.

```js
// Finding: model output executed and rendered as markup
await db.query(await llm.generate(`Write SQL for: ${question}`));
container.innerHTML = await llm.reply(message);

// Fix: parse, validate against a schema, run only allowlisted actions, render as text
const intent = CommandSchema.parse(JSON.parse(await llm.replyJson(message)));
await runAllowlistedAction(intent.action, intent.params);
container.textContent = await llm.reply(message);
```

## Rate limiting

- [ ] A general limit on the API and a strict one on authentication endpoints.
- [ ] With more than one process serving traffic, counters live in a shared store. An in-memory limiter behind a load balancer allows the limit multiplied by the number of instances; on serverless it may never trigger, because each invocation starts from zero.

## Severity and what a security finding must contain

Report exploitable problems, not theoretical ones. For the review labels: remotely exploitable issues leading to data exposure or compromise are Critical; issues exploitable under some conditions are Required; limited impact or defense in depth is Optional.

A Critical or Required security finding states:

- **Location**: file and line.
- **What**: the weakness, in one sentence.
- **Evidence**: identify the unchecked trust boundary and trace its effect in the source.
- **Impact**: what data or capability is lost.
- **Fix**: the specific change, with code where short.

Never recommend disabling a control (turning off a header, widening CORS, skipping verification) as the fix for an error.

## Category reference

Use these names when a finding benefits from a standard label. Numbering follows the OWASP Top 10 of 2025; cite with the year, because earlier editions number the same categories differently.

| ID | Category | First thing to check |
|---|---|---|
| A01 | Broken access control (includes server-side request forgery) | Per-resource ownership checks; allowlisted outbound URLs |
| A02 | Security misconfiguration | Headers, defaults, permissions |
| A03 | Software supply chain failures | Lockfile diff, audits, install scripts, new packages |
| A04 | Cryptographic failures | TLS, password hashing, no secrets in code |
| A05 | Injection | Parameterized queries, encoded output |
| A06 | Insecure design | Whether a threat model exists for the feature |
| A07 | Authentication failures | Rate limits, session handling, token validation |
| A08 | Software or data integrity failures | Signed artifacts, no untrusted deserialization |
| A09 | Security logging and alerting failures | Security events logged, no secrets in logs |
| A10 | Mishandling of exceptional conditions | Fail closed, every error path handled, generic error bodies |

For LLM applications (OWASP Top 10 for LLM Applications, 2025): LLM01 prompt injection, LLM02 sensitive information disclosure, LLM03 supply chain, LLM04 data and model poisoning, LLM05 improper output handling, LLM06 excessive agency, LLM07 system prompt leakage, LLM08 vector and embedding weaknesses, LLM09 misinformation, LLM10 unbounded consumption.
