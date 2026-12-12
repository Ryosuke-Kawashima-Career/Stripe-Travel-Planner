# <Project name>

Build what `spec/REQUIREMENTS.md` describes. `spec/ACCEPTANCE.md` says when it is done.

## Commands

- `make verify`: the full check (lint, unit tests, browser or integration tests). A change is done when it passes. It must pass without network access or credentials.
- `make verify-fast`: the quick check that runs inside the merge lock: lint, unit tests with a time limit, and one smoke test that covers what broke `main` before. Keep it under a minute.
- `make verify-live` (only if the project calls a model or a live API): a few short requests against the real service, each run several times, reporting passes out of tries. It needs credentials and uses quota, so it is not part of `make verify`; run it when a change touches what the model decides.

## Rules

- The work is the open GitHub issues. Each issue names its dependencies in a "Blocked by:" line. Commit with `Fixes #N`.
- Never show users made-up data as if it were real: when a service fails or leaves a field out, show an error or an empty state, not a default, a fallback or an invented value.
- Tests make no network calls and need no credentials: inject fakes for external services. Production code never detects tests or mocks.
- Keep files small and one feature per module, registered in one place, so parallel workers rarely edit the same file.
- <Add a rule here each time the same failure happens twice, with the reason.>
