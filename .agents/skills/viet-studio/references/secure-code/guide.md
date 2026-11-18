# Secure application code

Map the actors, sensitive data and trust boundaries in the requested change. Trace the route through middleware, validation, authorization, storage and output. Cite file and line for missing controls and explain the potential impact.

- For account and session code, use the platform's established primitives. Scope every object access to the authenticated principal. Read [auth and sessions](references/auth-and-sessions.md) for cookie handling, rotation, recovery and CSRF.
- At input and output boundaries, type-check external data, cap sizes, parameterize queries and encode for the destination. Read the relevant sections of [input and output](references/input-output-and-injection.md).
- For keys, logging, configuration or a disclosed credential, read [secrets and configuration](references/secrets-and-config.md). Report the location and kind of credential without its value.
- For source review, run the read-only scanner via `node scripts/trust-scan.mjs <source-directory>` from this guide's folder. Inspect the callers and guards before reporting a match.
- Verify the change through ordinary authorization and validation tests with synthetic accounts and fixtures. For each issue record the source evidence, expected control, fix and test result.
