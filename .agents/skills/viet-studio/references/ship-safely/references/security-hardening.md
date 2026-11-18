# Security hardening before launch

## Contents
- Threat model first
- Three tiers: always, ask first, never
- Injection and output encoding
- Access control
- Authentication and sessions
- Headers and CORS
- Input validation and uploads
- Server-side fetches (SSRF)
- Destructive operations on derived paths
- Rate limiting
- Secrets
- Dependencies and supply chain
- Personal data
- Features that call a language model
- Pre-launch checklist
- Red flags

## Threat model first

Controls added without a threat model are guesses. Five minutes:

1. **Map the trust boundaries.** Where does untrusted data enter? HTTP requests, form fields, uploads, webhooks, third-party API responses, queue messages, model output. Include values that look internal because the operating system handed them over: another process's command line or environment, file names on a shared volume, a path in a job payload. Trust follows who wrote a value, not which channel delivered it.
2. **Name the assets.** Credentials, personal data, payment data, admin actions, anything that moves money.
3. **Run STRIDE over each boundary.**

| Threat | Ask | Usual mitigation |
|---|---|---|
| Spoofing | Can someone impersonate a user or service? | Authentication, signature verification |
| Tampering | Can data be altered in transit or at rest? | Integrity checks, parameterized queries, TLS |
| Repudiation | Can an action be denied later? | Audit log of security events |
| Information disclosure | Can data leak? | Encryption, field allowlists, generic errors |
| Denial of service | Can it be overwhelmed? | Rate limits, size caps, timeouts |
| Elevation of privilege | Can a user gain rights they should not have? | Per-resource authorization, least privilege |

4. **Write abuse cases beside use cases.** For each feature: how would I misuse this? Make that the first test.

If you cannot name the trust boundaries of a feature, you are not ready to secure it.

## Three tiers

**Always:**

- Validate external input at the boundary
- Parameterize every query
- Encode output through the framework's escaping
- TLS for all external communication
- Hash passwords with bcrypt (12 rounds or more), scrypt or argon2
- Set security headers
- Session cookies `httpOnly`, `secure`, `sameSite`
- Run the package manager's audit against the committed lockfile before each release

**Ask a person first:**

- New or changed authentication flows
- Storing a new category of sensitive data
- A new external integration
- CORS changes
- A file upload handler
- Changes to rate limits
- Granting elevated roles or permissions

**Never:**

- Commit secrets
- Log passwords, tokens or full card numbers
- Treat client-side validation as a security boundary
- Disable security headers for convenience
- Pass user data to `eval` or `innerHTML`
- Keep auth tokens in `localStorage` or other script-readable storage
- Show stack traces or internal error detail to users

## Injection and output encoding

```typescript
// Wrong
const rows = await db.query(`SELECT * FROM users WHERE id = '${userId}'`);

// Right
const rows = await db.query('SELECT * FROM users WHERE id = $1', [userId]);
```

The same rule covers NoSQL filters and shell commands: never build them from input strings. Pass arguments as an array to process-spawning APIs instead of composing a command line.

```tsx
// Wrong
element.innerHTML = userInput;

// Right: framework escaping
return <div>{userInput}</div>;
```

If raw HTML is unavoidable, run it through an allowlist sanitizer first.

## Access control

Authentication says who the caller is. Authorization says whether this caller may touch this specific resource. Check both, on every request.

```typescript
app.patch('/api/tasks/:id', authenticate, async (req, res) => {
  const task = await tasks.findById(req.params.id);
  if (!task) return res.status(404).json({ error: { code: 'NOT_FOUND', message: 'Task not found' } });
  if (task.ownerId !== req.user.id) {
    return res.status(403).json({ error: { code: 'FORBIDDEN', message: 'Not allowed' } });
  }
  return res.json(await tasks.update(task.id, req.body));
});
```

Missing ownership checks (changing an ID in the URL to read someone else's record) are the most common serious flaw. Server actions, RPC handlers and background-job endpoints are public endpoints too; a page-level or middleware guard does not protect them.

- Admin endpoints verify the admin role inside the handler.
- API keys are scoped to the minimum.
- Tokens are validated for signature, expiry and issuer.

## Authentication and sessions

```typescript
const SESSION_SECRET = process.env.SESSION_SECRET;
if (!SESSION_SECRET) throw new Error('SESSION_SECRET not configured');

app.use(session({
  secret: SESSION_SECRET,
  resave: false,
  saveUninitialized: false,
  cookie: { httpOnly: true, secure: true, sameSite: 'lax', maxAge: 24 * 60 * 60 * 1000 },
}));
```

- `sameSite` of `lax` or `strict` is the defense against cross-site request forgery. `none` sends the cookie on cross-site requests.
- Sessions expire. Password reset tokens last an hour at most and work once.
- Limit login attempts (about 10 per 15 minutes).
- Offer a second factor for sensitive operations.

## Headers and CORS

```
Content-Security-Policy: default-src 'self'; script-src 'self'
Strict-Transport-Security: max-age=31536000; includeSubDomains
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
Referrer-Policy: strict-origin-when-cross-origin
Permissions-Policy: camera=(), microphone=(), geolocation=()
```

Start the content security policy at `default-src 'self'` and add only what breaks; do not start open and plan to tighten. Leave the legacy XSS-filter header off and rely on the policy.

```typescript
cors({
  origin: process.env.ALLOWED_ORIGINS.split(','),
  credentials: true,
  methods: ['GET', 'POST', 'PATCH', 'DELETE'],
  allowedHeaders: ['Content-Type', 'Authorization'],
});
```

An explicit origin list from configuration. Never a wildcard with credentials.

Strip sensitive fields before any response:

```typescript
function toPublicUser({ passwordHash, resetToken, ...rest }: UserRecord): PublicUser {
  return rest;
}
```

Error bodies are generic; detail goes to server logs only.

## Input validation and uploads

Validate with a schema at the boundary: allowlisted shape, string lengths, numeric ranges, enums, formats. Allowlists, not denylists. Reject with 422 and field-level detail; downstream code uses only the parsed value. Also validate redirect targets, or the endpoint is an open redirect.

```typescript
const ALLOWED_TYPES = ['image/jpeg', 'image/png', 'image/webp'];
const MAX_SIZE = 5 * 1024 * 1024;

function validateUpload(file: UploadedFile) {
  if (!ALLOWED_TYPES.includes(file.mimetype)) throw new ValidationError('File type not allowed');
  if (file.size > MAX_SIZE) throw new ValidationError('File too large (max 5 MB)');
}
```

The declared type and the extension prove nothing. Where it matters, check the file's leading bytes, store uploads outside the web root under generated names, and serve them from a separate origin.

## Server-side fetches (SSRF)

Any URL a user influences (webhooks, import from URL, image proxies, link previews) can be aimed at internal services, including the cloud metadata address `169.254.169.254`.

```typescript
import { lookup } from 'node:dns/promises';
import ipaddr from 'ipaddr.js';

const ALLOWED_HOSTS = new Set(['hooks.example.com']);

async function assertSafeUrl(raw: string): Promise<URL> {
  const url = new URL(raw);
  if (url.protocol !== 'https:') throw new Error('https only');
  if (!ALLOWED_HOSTS.has(url.hostname)) throw new Error('host not allowed');
  const addrs = await lookup(url.hostname, { all: true });
  if (addrs.some((a) => ipaddr.parse(a.address).range() !== 'unicast')) {
    throw new Error('private or reserved address');
  }
  return url;
}

await fetch(await assertSafeUrl(req.body.webhookUrl), { redirect: 'error' });
```

Allowlist scheme and host, resolve all DNS records and reject if any is loopback, link-local, private or unique-local (IPv4 and IPv6), and forbid redirects. This still leaves a gap: the fetch resolves DNS again, so a short-lived record can point somewhere else between check and connect. For high-risk surfaces, connect to the address you validated, or route outbound requests through a filtering proxy.

## Destructive operations on derived paths

A delete, move or overwrite is only as safe as the value naming its target. A check that the path is well formed proves shape, not permission. Before the call, require all three:

1. The resolved target, after following symlinks, is under an allowlisted root.
2. It is at least one level below that root, so the root itself is never the target.
3. It carries evidence of ownership, read before the operation.

```typescript
import { realpath, readFile } from 'node:fs/promises';
import { resolve, relative, isAbsolute, join, sep } from 'node:path';

const ALLOWED_ROOTS = ['/var/lib/myapp/sessions'];

async function resolveDeletable(candidate: string, expectedOwner: string) {
  const target = await realpath(resolve(candidate));
  const inRoot = ALLOWED_ROOTS.some((root) => {
    const rel = relative(root, target);
    return rel !== '' && rel !== '..' && !rel.startsWith(`..${sep}`) && !isAbsolute(rel);
  });
  if (!inRoot) throw new Error(`refusing: outside allowed roots (${target})`);

  const owner = await readFile(join(target, '.owner'), 'utf8').catch(() => null);
  if (owner?.trim() !== expectedOwner) throw new Error(`refusing: unproven owner (${target})`);
  return target;
}
```

On refusal, log the rejected target and stop. Never fall back to a broader default path.

Two limits. A marker file inside the tree is self-attestation, since anything that can write there can write the marker, so `expectedOwner` must come from authenticated state. And returning a path leaves a window between check and use; where an untrusted process could swap a parent directory, operate on a file descriptor with no-follow semantics or make the tree immutable for the duration.

## Rate limiting

```typescript
app.use('/api/', rateLimit({ windowMs: 15 * 60 * 1000, max: 100, standardHeaders: true }));
app.use('/api/auth/', rateLimit({ windowMs: 15 * 60 * 1000, max: 10 }));
```

In-memory counters are per process. Behind a load balancer the effective limit is the configured maximum times the number of instances, and on serverless or edge runtimes each cold invocation starts from zero, so the limit may never trigger. Once more than one process serves traffic, back the limiter with a shared store.

## Secrets

- Secrets come from the environment or a secret manager, checked at startup with a clear failure.
- `.env.example` is committed with placeholders; `.env`, `.env.local`, `.env.*.local`, `*.pem` and `*.key` are ignored.
- Check staged changes without printing values:

```bash
git diff --cached -i -G'password|secret|api_key|token' --name-only
```

- A secret that reached a remote is compromised from that moment. Revoke and reissue first; cleaning history comes second and does not replace rotation.
- Variables exposed to a client bundle (framework-specific public prefixes) are public. Never put a secret behind one.

## Dependencies and supply chain

1. **Find the installation boundary.** The workspace root that owns the lockfile, or a nested project only if it sits outside that workspace. The declared package manager, the lockfile and the CI commands must agree; stop if they do not or if two managers' lockfiles sit side by side.
2. **Install reproducibly.** One committed lockfile; CI uses the frozen install and never rewrites it.

| Manager | Frozen install | Audit |
|---|---|---|
| npm | `npm ci` | `npm audit` |
| pnpm | `pnpm install --frozen-lockfile` | `pnpm audit` |
| Yarn 2 and later | `yarn install --immutable` | `yarn npm audit -A -R` |
| Yarn 1 | `yarn install --frozen-lockfile` | `yarn audit` |

3. **Block install scripts until reviewed.** Dependency lifecycle scripts run arbitrary code at install time. Bootstrap with scripts disabled (`--ignore-scripts`, or the manager's default-deny build policy), read the script and version of each package that needs one, approve the minimum through the manager's own allow policy, commit that policy, then confirm with a clean frozen install. Never blanket-approve. Defaults differ between managers and versions and change often; check the pinned version's documentation before relying on a default.
4. **Triage audit findings by reachability.**

```
critical or high
  reachable in runtime, build, test or deploy paths?  yes: fix now    no: fix soon, not a blocker
  fix available?  yes: upgrade    no: workaround, replace, or defer with a review date
moderate
  reachable in production?  yes: next release    dev-only: backlog
low
  fix during regular updates
```

Never apply forced remediation automatically (`npm audit fix --force` and equivalents can cross declared version ranges). Preview, read the changelog, test each upgrade. Record every deferral with a reason and a review date.

5. **Audits match known advisories only.** They do not catch a newly malicious or look-alike package. Review each new dependency: who maintains it, how old the release is, what it pulls in, whether the name is one character off a popular one. Verify registry signatures where the manager supports it.

## Personal data

Hardening asks whether an attacker can read the data. Privacy asks whether you should hold it at all. Data you never collected cannot be breached.

| Class | Examples | Handling |
|---|---|---|
| Non-personal | Aggregates, anonymized counts | Normal |
| Personal | Name, email, IP address, device and user IDs | Minimize, control access, include in export and delete |
| Sensitive | Health, finance, location, biometrics, government IDs, anything about minors | Needs a stronger basis to collect; stricter access; usually encryption and audit logging |

- Classify fields as you add them. You cannot protect or delete what you cannot find.
- Collect only for a stated purpose. "Might be useful later" is future breach scope.
- Set retention at design time and delete for real, including backups, caches, search indexes and analytics copies. A "delete account" that flips a flag is not deletion.
- Support export, correction and deletion where the law requires them; design the schema so one person's data is findable.
- Sending personal data to an analytics, advertising or model vendor is sharing. It needs consent where required and a data-processing agreement.

## Features that call a language model

- **Model output is untrusted input.** Never pass it to `eval`, SQL, a shell, `innerHTML` or a file path. Parse, validate against a schema, then act on an allowlisted set of actions.

```typescript
let intent;
try {
  intent = CommandSchema.parse(JSON.parse(await llm.replyJson(userMessage)));
} catch {
  throw new ValidationError('unexpected model output');
}
await runAllowlistedAction(intent.action, intent.params);
container.textContent = await llm.reply(userMessage);
```

- **Prompts can be hijacked.** Any untrusted text in the context (a user message, a fetched page, a document) can carry instructions. The system prompt is not a security boundary; enforce permissions in code.
- Keep secrets, other tenants' data and anything you would not show the user out of the context window; assume the system prompt can leak.
- Scope tool permissions, validate every tool argument, and require confirmation for destructive or irreversible actions.
- Cap tokens, request rate and loop depth.
- Partition retrieval indexes per tenant and validate documents before indexing.

## Pre-launch checklist

Access:

- [ ] Every protected endpoint, server action and job handler checks authentication
- [ ] Every resource access checks ownership or role
- [ ] Sessions use `httpOnly`, `secure`, `sameSite` cookies with expiry
- [ ] Passwords hashed with a slow algorithm; reset tokens short-lived and single-use
- [ ] Login rate-limited, with a shared store if more than one instance

Input and output:

- [ ] All external input validated with allowlist schemas at the boundary
- [ ] All queries parameterized; no input in shell commands
- [ ] No raw HTML from user or model content without sanitizing
- [ ] Uploads restricted by type and size
- [ ] Redirect targets and server-side fetch URLs allowlisted
- [ ] Destructive path operations resolve, contain and prove ownership first

Configuration:

- [ ] Security headers present (check a real response)
- [ ] CORS limited to named origins
- [ ] Error responses generic
- [ ] No secrets in code, history or client-exposed variables

Supply chain:

- [ ] One lockfile, frozen install in CI
- [ ] Audit run; critical and high findings fixed or deferred with reason and date
- [ ] Install scripts reviewed and allowlisted
- [ ] New dependencies reviewed

Data:

- [ ] Personal data classified, minimized, with retention and a working delete path
- [ ] Sensitive fields excluded from responses and logs

Model features, if any:

- [ ] Output validated before use; permissions enforced in code
- [ ] No secrets or cross-tenant data in context
- [ ] Token, rate and loop limits set

## Red flags

- Input passed straight to a query, a shell or HTML
- A delete or overwrite whose target comes from a payload or another process, guarded only by a path-shape check
- An endpoint with authentication but no ownership check
- Wildcard CORS, or missing headers
- An in-memory rate limiter in front of several instances
- Competing lockfiles, or install scripts approved wholesale
- "The audit passed" used to mean the dependencies are safe
- Personal data with no purpose, retention or delete path
- Model output flowing into a query, the DOM, a shell or `eval`
