# Deprecation notice: [name of the interface]

**Status:** Deprecated as of [YYYY-MM-DD]
**Type:** [Advisory: no removal date yet | Compulsory: removed on YYYY-MM-DD]
**Replacement:** [name, with a link to its documentation]
**Owner:** [team or person to contact]

## Why

[One or two sentences. Name the concrete cost of keeping it: the security issue, the missing capability, the maintenance burden.]

## Who is affected

[How to tell whether you use it: the import path, endpoint, field or command to search for. Include current usage numbers if you have them.]

## What changes for you

| Old | New |
|---|---|
| `[old call or field]` | `[new call or field]` |
| `[old call or field]` | `[new call or field]` |

Behavior differences to check, including undocumented ones consumers may rely on:

- [For example: results were sorted by creation time; the replacement sorts by ID unless `sortBy` is given]
- [For example: the old endpoint returned 200 with an empty list for unknown filters; the replacement returns 422]

## How to migrate

1. [Concrete step, with the exact command, codemod or diff]
2. [Concrete step]
3. Verify: [the check that proves the migration worked]

Automated help: [codemod command, adapter package, or "we will open the pull request for you"].

## Timeline

| Date | What happens |
|---|---|
| [YYYY-MM-DD] | Deprecation announced; warnings and response headers enabled |
| [YYYY-MM-DD] | New usage blocked (new consumers cannot adopt the old interface) |
| [YYYY-MM-DD] | Removal, provided measured usage is zero |

## Questions

[Channel or contact]
