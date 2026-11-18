# Authentication and sessions

Recipes for signing a user in and keeping them signed in. Examples use web-standard APIs (`crypto`, `Request`) that run in Node and in edge runtimes; `db`, `json` and `session` are placeholders for the project's own helpers.

Numbers that follow current guidance (hashing cost, minimum lengths) are marked as such. Take the value from the library's documentation or the OWASP cheat sheet for that topic on the day you write the code.

## Contents

- Decide whether to store passwords at all
- Password storage
- The sign-in endpoint
- Session tokens and the session table
- Session cookie attributes
- Lifetimes, rotation and revocation
- JWTs and other signed tokens
- OAuth and OIDC sign-in
- CSRF
- Account recovery and changes to the account
- Negative tests for this area

## Decide whether to store passwords at all

| Option | You carry | Choose when |
|---|---|---|
| Sign-in through an identity provider (OIDC) | The callback, the session, account linking | The users already have such accounts. Least code that can go wrong |
| Emailed one-time link or code | Token storage, mail delivery, rate limits | No provider fits and a password adds nothing |
| Passwords | Hashing, reset, throttling, breach response, optional second factor | Users expect it, or the product must work without a third party |

Whatever is chosen, the session part below is the same.

## Password storage

- **Hash with a slow, salted, memory-hard function through a maintained library**: argon2id first, scrypt second, bcrypt where those are unavailable. A fast hash (SHA-256, MD5) lets a leaked table be guessed at billions of tries per second. Encryption is wrong too, because whoever holds the key gets every password back.
- **Take the cost parameters from the library's current defaults or the OWASP Password Storage Cheat Sheet**, then measure one hash on production hardware. The principle: as slow and as memory-hungry as sign-in can afford, and raised over time.
- **Let the library make the salt and encode it with the hash.** The output string then carries algorithm, parameters and salt, and `verify(stored, password)` needs nothing else. Do not write your own salt handling or comparison.
- **Rehash at sign-in when parameters changed.** After a successful verify, if the library reports that the stored hash uses old parameters, hash the password again and store it. This is the only moment the plain password is available.
- **bcrypt reads only the first 72 bytes of its input.** Longer passphrases are silently cut, so prefer argon2id, or state the limit.
- **Length is the policy.** Require a minimum length, allow long passphrases and every character, and reject passwords found in breach lists. Composition rules ("one capital, one symbol") and forced periodic changes push users to weaker patterns. Cap the accepted length at a few hundred characters, so nobody can make the server hash a megabyte.
- **On runtimes with Web Crypto only** (some edge platforms), the built-in option is PBKDF2 through `crypto.subtle.deriveBits`, with the iteration count from current guidance. Check the platform's limits on iterations and CPU time first; if they fall below the guidance, hash in a service that can run argon2id, or delegate sign-in.
- A pepper (a secret mixed in, kept outside the database) is an optional extra layer. It does not replace any rule above.

```ts
import { hash, verify, needsRehash } from 'some-argon2-library';   // names differ per library

const stored = await hash(password);                  // salt and parameters are inside the string
if (!(await verify(user.passwordHash, password))) return invalid();
if (needsRehash(user.passwordHash)) await saveHash(user.id, await hash(password));
```

## The sign-in endpoint

- **One answer for every failure**: "Invalid email or password", same status, same shape. Separate messages for "no such account" and "wrong password" turn the endpoint into a list of who has an account.
- **Do the same work on both paths.** When the account does not exist, verify against a fixed dummy hash anyway, so response time does not reveal which case it was.
- **Throttle per account and per address**, in a shared store, with a delay or lockout that resets after a while. Per address alone is beaten by many addresses; per account alone lets anyone lock a victim out, so prefer increasing delays to hard locks.
- **Create a new session on success** and discard any token the browser held before sign-in. Reusing a pre-login token is session fixation: the attacker plants a token, the victim signs in, and the attacker's copy becomes authenticated.
- Log the event (account id, outcome, time, address). Do not log the submitted password, including on failure, because failed attempts are often the right password for another site.

## Session tokens and the session table

An opaque random token in a cookie, with the state in the database, is the default for a first-party web app: it can be revoked, and nothing in it needs verifying.

```ts
const DAY = 86_400_000;
const b64url = (b: Uint8Array) => btoa(String.fromCharCode(...b)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
const sha256hex = async (s: string) =>
  [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(s)))].map((x) => x.toString(16).padStart(2, '0')).join('');

// Create: the browser gets the token, the database gets only its hash.
const token = b64url(crypto.getRandomValues(new Uint8Array(32)));
await db.run('INSERT INTO sessions (token_hash, user_id, created, expires) VALUES (?, ?, ?, ?)',
  [await sha256hex(token), user.id, Date.now(), Date.now() + 30 * DAY]);

// Read: look up by hash, with expiry in the query.
const row = await db.get('SELECT user_id FROM sessions WHERE token_hash = ? AND expires > ?',
  [await sha256hex(cookieValue), Date.now()]);
```

- **32 bytes from the secure generator.** `Math.random`, a user id, a timestamp or a counter can be predicted or enumerated.
- **Store the hash, not the token.** A leaked database, backup or query log then contains nothing a browser can present. Plain SHA-256 is enough here because the input is 256 random bits; the slow hash is for low-entropy passwords.
- **Look up by the hash.** The database finds the row or does not, so no string comparison of secrets happens in your code.
- Keep `user_id` indexed so "sign out everywhere" is one delete, and delete expired rows on a schedule.

## Session cookie attributes

```
Set-Cookie: __Host-sid=<token>; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=2592000
```

| Attribute | What the browser does | Rule |
|---|---|---|
| `HttpOnly` | Hides the cookie from page script | Always on a session cookie. A script injection then cannot copy the token, though it can still act as the user while the page is open |
| `Secure` | Sends it over HTTPS only | Always |
| `SameSite=Lax` | Sends it on same-site requests and on cross-site top-level navigations that use GET. Not on cross-site POST, fetch, frames or images | The default choice |
| `SameSite=Strict` | Never sends it on a cross-site request, including a link clicked on another site | For high-value apps. A user arriving from a mail link looks signed out on the first load |
| `SameSite=None` | Sends it everywhere. Needs `Secure` | Only for real cross-site embedding, and then a CSRF token is required |
| `Domain` | Omitted: only the exact host receives it. Set: that domain and every subdomain do | Omit it unless sign-in must be shared across subdomains |
| `Path` | Limits which paths receive it | `/`. A path is not a security boundary between apps on one host |
| `Max-Age`, `Expires` | Lifetime in the browser. Neither: gone when the browser session ends | Match the server-side expiry, which is the one that counts |
| `__Host-` name prefix | Accepts the cookie only with `Secure`, `Path=/` and no `Domain` | Use it for a host-only cookie: no other host can set or shadow it |

Points that are easy to get wrong:

- **Set `SameSite` explicitly.** Browsers differ in what they assume when it is absent.
- **"Same site" means same scheme and registrable domain.** `app.example.com` and `blog.example.com` are the same site, so `SameSite` does nothing against a sibling subdomain.
- **A cookie with `Domain=example.com` goes to every subdomain**, present and future, including a forgotten one that points at a third-party host. Each of them receives the token and can also set a cookie of the same name for the parent domain. If sign-in must be shared, keep an inventory of the subdomains, match allowed hosts exactly in every check, and consider a host-only session per site with a one-time hand-off instead.
- **Clear with the same attributes.** A deletion (`Max-Age=0`) only matches when name, `Domain` and `Path` equal those used when setting.
- A token in `localStorage` or `sessionStorage` is readable by any script on the page, so one injection takes the session away with it. Keep session tokens in `HttpOnly` cookies.

## Lifetimes, rotation and revocation

| Token | Lifetime | Ends when |
|---|---|---|
| Session | Idle timeout plus an absolute cap, chosen by what the account protects (hours for money, weeks for a low-risk app) | Sign-out deletes the row. Password change and recovery delete all rows of the user |
| OAuth transaction cookie (state, verifier) | About ten minutes | The callback clears it |
| Reset, magic-link or verification token | Minutes to an hour, single use | Use, expiry, or a newer token |
| API key | Long, shown once, stored hashed | Revoked by its owner; can be rotated with two keys valid during the overlap |
| Access token (JWT) | Minutes | Expiry only, which is why it is short |
| Refresh token | Days to weeks, stored hashed server-side | Each use replaces it. A second use of an old one means theft: revoke the whole chain |

- **Rotate at privilege change**: sign-in, gaining a role, finishing a second factor.
- **Sliding expiry**: extending on activity is fine when the absolute cap still applies, so a stolen token does not live for ever.
- **Revocation needs server state.** If "sign out everywhere" or "disable this account now" is required, the check on each request must read something the server can change.
- Ask for the password or a fresh sign-in again before the most sensitive actions (change email, change password, delete account, create an API key).

## JWTs and other signed tokens

Use them when a service must verify a caller without calling back to the issuer. For a browser session they add verification pitfalls and remove revocation.

- **Verify with a library, with the algorithm list fixed in your code.** A token that names its own algorithm must not be believed: `none` and a switch from an asymmetric to a symmetric algorithm are the classic forgeries.
- **Check `exp`, `iss` and `aud` every time**, and `nbf` if used. A valid signature on a token issued for another audience is still the wrong token.
- **The payload is readable by anyone.** It is encoded, not encrypted, so nothing secret goes in it.
- Decoding the middle part and reading claims is not verification. The one exception is in the OIDC section below.
- Keys rotate: publish or accept more than one key (by `kid`) so a rotation does not sign everyone out.

## OAuth and OIDC sign-in

Use the authorization code flow with PKCE. The implicit flow, and any flow that returns tokens in the URL, leaks them through history, logs and referrers.

Start:

```ts
const rand = (n: number) => b64url(crypto.getRandomValues(new Uint8Array(n)));
const state = rand(16), nonce = rand(16), verifier = rand(32);
const challenge = b64url(new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(verifier))));

const params = new URLSearchParams({
  client_id: env.OIDC_CLIENT_ID, redirect_uri: 'https://app.example.com/auth/callback',
  response_type: 'code', scope: 'openid email', state, nonce,
  code_challenge: challenge, code_challenge_method: 'S256',
});
// Lax, not Strict: the provider's redirect back is a cross-site navigation.
headers.append('Set-Cookie', `oauth_tx=${state}.${nonce}.${verifier}; Path=/auth; HttpOnly; Secure; SameSite=Lax; Max-Age=600`);
```

Callback, in this order:

1. **`state` in the query equals `state` in the cookie**, and both are present. Otherwise stop. Without this an attacker can finish their own sign-in in the victim's browser, and the victim then saves data into the attacker's account.
2. **Exchange the code server-side** with the `code_verifier`, the client secret and the same `redirect_uri`. The secret never reaches the browser.
3. **Validate the ID token**: signature against the provider's published keys through a library, `iss` equals the provider, `aud` equals your client id, `exp` is in the future, `nonce` equals yours. OIDC allows skipping the signature check only when the token came straight from the token endpoint over TLS in this same exchange; every other claim check still applies, and an ID token received any other way (from the browser, from a mobile app) must have its signature verified.
4. **Identify the user by issuer and `sub`.** Email addresses change and can be reassigned. Use the email only when `email_verified` is true, and do not attach a provider login to an existing local account by matching email unless that account's owner confirms it while signed in.
5. **Create a fresh session** and clear the transaction cookie.
6. **Redirect to a validated return address**: parse it, accept only your own origins by exact match, default to `/`.

```ts
const RETURN_ORIGINS = new Set(['https://app.example.com', 'https://calendar.example.com']);
function safeReturn(raw: string | null): string {
  try {
    const u = new URL(raw ?? '/', 'https://app.example.com');
    return RETURN_ORIGINS.has(u.origin) ? u.href : 'https://app.example.com/';
  } catch { return 'https://app.example.com/'; }
}
```

Pitfalls seen in real code:

- A redirect URI registered with a wildcard, or built from the request's `Host` header. Register exact URIs.
- A suffix test such as `host.endsWith('example.com')` on the return address: it accepts `evil-example.com`. With the leading dot it still accepts every subdomain, including an abandoned one.
- `state` that is constant, or generated but never compared, or compared with a value the attacker also supplies.
- An access token posted by the client taken as proof of identity. It may have been issued to a different application; only an ID token whose `aud` is your client id identifies the user to you.
- The provider's error body logged in full, or the authorization code or tokens written to logs.
- The authorization code treated as reusable. It is single use; a second exchange fails, so make the callback idempotent on your side.

## CSRF

It applies whenever the browser attaches the credential by itself, which means cookies and HTTP authentication. An API that takes a bearer token in the `Authorization` header set by script is not exposed to it.

Layers, cheapest first:

1. **No state change on GET or HEAD.** A `Lax` cookie is sent on cross-site GET navigations, and links, images and prefetchers issue GETs.
2. **`SameSite=Lax` or `Strict` on the session cookie.**
3. **An exact-match Origin check on every other method:**

```ts
const WRITE_ORIGINS = new Set(['https://app.example.com', 'https://calendar.example.com']);
function crossSiteSafe(req: Request): boolean {
  if (req.method === 'GET' || req.method === 'HEAD') return true;
  const origin = req.headers.get('Origin');
  return origin !== null && WRITE_ORIGINS.has(origin);      // a set lookup: nothing to parse, 'null' fails
}
```

Browsers send `Origin` on cross-origin requests and on same-origin requests other than GET and HEAD. Where it may be missing, `Sec-Fetch-Site` (`same-origin`, `same-site`, `cross-site`, `none`) is a second signal from current browsers.

4. **A CSRF token** (a per-session random value in a form field or header, compared server-side) when the cookie has to be `SameSite=None`, when old browsers matter, or when the framework provides it anyway. Use the framework's implementation.

What these checks are not: authentication, or a rate limit. They stop a victim's browser from being used by another site. A script outside a browser sends any `Origin` it likes, so an anonymous endpoint behind an Origin check is still open to anyone.

## Account recovery and changes to the account

Recovery is a second way to sign in, and it is usually the weaker one.

- **Reset token**: 32 random bytes, stored hashed, single use, short expiry (current guidance is an hour or less), bound to one account. Build it exactly like a session token.
- **Same response whether or not the address has an account** ("If that address is registered, a link is on its way"), and send the mail off the request path so timing does not differ.
- **The link carries the token and nothing else.** Build it from a configured base address, not from the request's `Host` header, or a forged header puts the attacker's domain in the mail.
- **On use**: set the new password, delete the token, delete every session of that user, and tell the user by mail that the password changed.
- **Throttle requests** per address and per account, since each one sends mail.
- **Changing the email address**: ask for the password again, confirm through a link sent to the new address, and notify the old one. Changing it silently lets a session thief take the account for good.
- Security questions are guessable or public. Do not add them. Recovery codes for a second factor are generated once, shown once and stored hashed.
- Magic links follow the same rules, and are consumed by a POST from the landing page where possible, because mail scanners open links.

## Negative tests for this area

| Case | Expect |
|---|---|
| Protected route with no cookie, an expired session, a token with one character changed | 401 |
| The old token after sign-out, and every old token after a password change | 401 |
| A write with `Origin: https://evil.example`, with `Origin: null`, and with no Origin | 403 |
| A GET to each write route | 404 or 405, and no change |
| Callback with a missing or different `state` | No session; redirect to the default page |
| Callback or sign-in with `return=https://evil.example/` and `return=//evil.example` | Redirect to the default page |
| ID token with the wrong `aud`, an expired `exp`, a wrong `nonce` | Rejected |
| Reset token used twice, or after expiry | Rejected the second time |
| Reset request for an unknown address | Same status, body and timing as a known one |
| Sign-in with an unknown account and with a wrong password | Identical responses |
| One more sign-in attempt than the limit | 429 or a delay |
| `Set-Cookie` on sign-in | Carries `HttpOnly`, `Secure`, `SameSite`, a lifetime, and a token different from any earlier one |
