# Secrets and configuration

A secret is any value that lets its holder act as you or as a user: API keys, client secrets, signing and encryption keys, database passwords, webhook secrets, session tokens, private keys. This file covers where they live, how to look for them without exposing them, what to do when one escapes, and how to keep them out of logs.

One rule runs through all of it: while working, never print a secret value, paste it into a report or a chat, or open a secret file to "check" it. A name, a file, a line number and a length are enough for every task here.

## Contents

- Where each kind of value lives
- Client bundles and public prefixes
- Loading secrets and failing at start-up
- Least privilege for keys
- Finding secrets without printing them
- When a secret has leaked
- Git history
- Safe logging
- Configuration defaults
- What belongs to other skills

## Where each kind of value lives

| Value | Lives in | Not in |
|---|---|---|
| Production secret | The platform's secret store or a secret manager, injected at run time | The repository, the image, the client bundle, a wiki, a chat |
| Local development secret | An untracked file (`.env`, `.dev.vars`) holding development-only credentials | Git. The production value on a laptop |
| Example of the expected variables | `.env.example`, committed, with placeholders | Real values, even old ones |
| Public identifier (OAuth client id, a publishable key, a database id, a push public key) | Source or plain config | The secret store, where it hides which values matter |
| Per-user secret (session token, reset token, API key issued to a user) | The database, hashed | Logs, URLs, analytics |
| Signing or encryption key | A key manager or the secret store, with a key id so it can rotate | Derived from another secret, or shared between purposes |

- **Separate values per environment.** A development key that also opens production turns every laptop into production access.
- **One key per consumer.** When each service has its own key, a leak names its source and rotation breaks one thing.
- **Secrets do not go in URLs.** Query strings end up in server logs, browser history, referrer headers and monitoring. Send them in a header or the body.
- **Ignoring a file does not untrack it.** A file that was committed before the ignore rule existed stays in the repository and keeps being updated. `git ls-files` is the check, not the contents of `.gitignore`.

## Client bundles and public prefixes

Everything shipped to a browser or a mobile app is public: the bundle, the source maps, inlined configuration, and anything a build tool substitutes into it.

- Build tools publish variables with a marked prefix into the client bundle, for example `VITE_`, `NEXT_PUBLIC_`, `PUBLIC_`, `REACT_APP_`, `EXPO_PUBLIC_`, `NUXT_PUBLIC_`. A secret behind such a name is published. Check the tool's documentation for its exact rule.
- A committed `.env.production` or similar is normal in some setups for public build-time values. It is then a public file: confirm with its owner that every line could be printed on the home page, and keep real secrets in the platform's store.
- A key that must be used from the browser (maps, analytics, a publishable payment key) is public by design. Restrict it at the provider (allowed sites, allowed APIs, quotas) because the name of the key is all that protects it.
- A call that needs a real secret goes through your server, which adds the secret, checks the caller and applies a limit. Then the browser never holds it.

## Loading secrets and failing at start-up

```ts
function required(env: Record<string, string | undefined>, name: string): string {
  const value = env[name];
  if (!value) throw new Error(`configuration: ${name} is not set`);     // names the variable, never a value
  return value;
}

const config = {
  oidcClientSecret: required(process.env, 'OIDC_CLIENT_SECRET'),
  webhookSecret: required(process.env, 'MAIL_WEBHOOK_SECRET'),
};
```

- **No fallback values for secrets.** `process.env.SESSION_SECRET ?? 'dev-secret'` signs production sessions with a string from the repository on the day the variable is missing.
- **A feature whose secret is absent is off, and says so**: the endpoint answers 503 and the start-up log names the missing variable. It does not run in a degraded mode that skips verification.
- Read secrets in one module and pass them down. Scattered `process.env` reads are how one of them gets logged.
- On platforms with per-request bindings, the same rule holds at the first use: check and fail closed.

## Least privilege for keys

- Ask the provider for the narrowest key that does the job: read-only where nothing is written, one bucket, one project, one API, a spending cap.
- Database users for the application do not own the schema and cannot drop tables; migrations use a different credential.
- Give CI and preview environments their own keys with less reach than production's, and do not expose secrets to builds of untrusted pull requests.
- Prefer short-lived credentials (workload identity, signed short-term tokens) to long-lived keys where the platform offers them.
- Record for each secret: what it opens, who can read it, where it is used and how to rotate it. A secret nobody can rotate in an hour is a risk already.

## Finding secrets without printing them

These print file names, line numbers or commit ids. None prints a value.

```bash
# Files with secret names that git tracks now (.env.example is expected here)
git ls-files | grep -E '(^|/)(\.env(\..*)?|\.dev\.vars|\.npmrc|id_rsa)$|\.(pem|key|p12|pfx)$'

# Files with secret names that were ever added, on any branch
git log --all --diff-filter=A --name-only --format= -- '.env*' '.dev.vars*' '*.pem' '*.key' | sort -u

# Is a local secret file ignored, and by which rule (a tracked file prints nothing: it is not ignored)
git check-ignore -v .env .dev.vars

# Files in the working tree that contain a known key format (names only)
git grep -l -I -E 'AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{36}|sk_live_[A-Za-z0-9]{16}'

# Commits whose diff added or removed such a string (ids and subjects only; do not add -p)
git log --all --oneline -G'AKIA[0-9A-Z]{16}|BEGIN [A-Z ]*PRIVATE KEY'

# Staged changes that mention secret-like names
git diff --cached --name-only -i -G'secret|token|passw|api[_-]?key'
```

The skill's scan script does the pattern search over a folder and reports file, line, rule and length. A dedicated scanner (gitleaks, trufflehog, or the host's secret scanning) knows far more formats and walks the whole history; use one when the repository is shared or public. Wiring it into commits and CI is `ship-safely` work.

Reading the results:

- A `.env.example` or a test fixture with an obviously fake value is fine. A fixture that holds a real key "because the test needs it" is a leak.
- A match in a lockfile, a minified bundle or a data file is usually a hash or an id. Open the file at that line in an editor, not through a command that echoes it into the transcript.
- No match does not mean no secret. Patterns miss unprefixed keys, and a password in a config file looks like any other string.
- If you do see a live secret, stop. Report the file, the line and the kind of credential, and let the owner rotate it. Do not test whether it works.

## When a secret has leaked

A secret is leaked once it has been pushed to any remote, written to a log or an error tracker, pasted into a ticket or a chat, sent to a model, or shipped in a client bundle. Removing the line afterwards changes nothing about who may already hold it. The order:

1. **Revoke or rotate at the provider.** Issue a new secret, deploy it, then disable the old one. This is the only step that ends the exposure, so it comes before any cleanup.
2. **Look for use.** Read the provider's access log or billing for the exposure window, and the application's logs for actions by that credential.
3. **Remove it from the code** and load it from the environment as above. Add the ignore rule, and untrack the file if it was tracked (`git rm --cached <file>` keeps the local copy).
4. **Decide about history** (next section).
5. **Find how it got there** and close that path: an ignore rule that came too late, a debug log, a copied config. Add scanning so the next one is caught before the push.
6. **Tell who needs to know.** If the secret gave access to users' data, the owner decides on notification; say so plainly in the report.

Rotation without downtime: where the provider or your own code can accept two values at once (current and previous, selected by a key id), deploy the new one, switch signing to it, wait out the lifetime of anything signed with the old one, then remove the old one. Rotating a session-signing or token-encryption key signs everyone out unless both are accepted for a while.

## Git history

- Rewriting history removes the secret from the branches you rewrite. It does not remove it from clones, forks, caches, pull-request refs on the host or anyone's backups, which is why rotation is the fix and rewriting is tidying.
- It is still worth doing for a repository that is or will be public, or when the leaked value cannot be rotated (personal data, a private key embedded in shipped devices).
- The rewrite changes every later commit id, needs a forced push of all branches and tags, and every collaborator has to clone again. Agree it with the team first.
- The procedure, with its backup and verification steps, is in the `git-recover` skill. Use it instead of running a filter command from memory.
- After a rewrite, run the history search from the previous section again, and ask the host to drop cached references if it offers that.

## Safe logging

Decide what a log line contains by listing its fields. Dumping objects is how credentials and personal content get in.

```ts
// Flaw: whatever is in these objects goes to the log
console.log('request', req.headers, body);
console.error('upstream failed', await res.text());

// Fix: named fields, sizes instead of contents
log.info('invoice.update', { requestId, userId: session.userId, invoiceId, outcome: 'ok' });
log.warn('model.call_failed', { requestId, status: res.status, bytes: (await res.text()).length });
```

Never in a log, a trace attribute, an analytics event or an error report:

- passwords and password attempts, session and reset tokens, API keys, authorization and cookie headers, `Set-Cookie`
- authorization codes, ID tokens, access and refresh tokens, webhook signatures and secrets
- full request bodies and upstream response bodies. They carry whatever the user typed and whatever the other service returned, including model prompts and completions
- connection strings, and URLs that carry credentials or signed parameters
- personal data beyond a stable internal id

Places where they arrive indirectly:

- **Error objects.** An error message built as `` `failed: ${responseBody}` `` carries the body wherever the error is printed. Some HTTP client errors include the request configuration with its headers. Log `error.name`, a fixed message and a status, and keep bodies out of messages.
- **Catch-all handlers** that log the whole request on failure.
- **Debug logging left on**, and frameworks that log queries with bound values.
- **Third-party SDKs** that capture breadcrumbs or request data by default. Configure their scrubbing.

A redaction layer is a backstop under the field list, since a list of key names always misses one:

```ts
const SENSITIVE_KEY = /^(authorization|cookie|set-cookie|password|passwd|secret|token|id_token|access_token|refresh_token|api[-_]?key|code|signature)$/i;

function redact(value: unknown, depth = 0): unknown {
  if (value === null || typeof value !== 'object') return value;
  if (depth > 4) return '[truncated]';
  if (Array.isArray(value)) return value.map((v) => redact(v, depth + 1));
  return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, SENSITIVE_KEY.test(k) ? '[redacted]' : redact(v, depth + 1)]));
}
```

What should be logged, so that an incident can be reconstructed: sign-in success and failure, sign-out, password and email changes, permission denials, changes of role, creation and revocation of keys, and administrative actions, each with time, actor id, object id, outcome and request id. Limit who can read logs, and set a retention period, because logs are a copy of user activity.

## Configuration defaults

- **Deny by default.** A new route requires sign-in unless it is put on an explicit public list. A missing configuration value closes the feature.
- **Debug off in production**: no stack traces or query text in responses, no development endpoints, no verbose errors from the framework. Check the real production response, not the setting.
- **Errors return a code and a request id.** The detail stays server-side under that id.
- **TLS verification stays on.** `rejectUnauthorized: false` or its environment-variable equivalent, added to make a certificate error go away, removes the protection for every request of the process. Fix the certificate chain.
- **Default accounts and sample credentials are removed**, and admin interfaces are not reachable from the internet without their own authentication.
- **Outbound calls have timeouts**, and anything that retries has a cap.

## What belongs to other skills

- Response headers (content security policy, transport security, content type options, framing, referrer policy), CORS configuration, the dependency audit with its triage by reachability, install-script review, and the pre-launch checklist: the `ship-safely` skill, in its security hardening reference.
- Reviewing a diff for secrets or loosened configuration: the `review-deep` skill's security checklist.
- Removing a committed secret from history and recovering from the rewrite: the `git-recover` skill.
- What may be logged for diagnosis and how to structure it: the `ship-safely` skill's observability reference.
