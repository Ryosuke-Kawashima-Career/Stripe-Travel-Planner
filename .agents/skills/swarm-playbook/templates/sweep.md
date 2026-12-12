# UX sweep configuration

`ux_sweep.py` reads this file. Copy it to `.agents/swarm/sweep.md` in your
repository and fill in the sections. "How to test" and "Journeys" are required;
"Real-service checks" is for projects that call a model or a live API.

## How to test

<!-- How a tester reaches and drives the project. Keep the kind that fits and delete the rest.

A web app:
- Start the app with `make run` (it listens on http://localhost:8000) or use the deployed URL https://...
- Use Playwright (in the dev dependencies) for the browser; keep throwaway scripts under /tmp.
- Test at a desktop (1280x800) and a phone (390x844) viewport, and judge layout from screenshots.

A command-line tool:
- Install it with `pip install -e .` in the working copy and run it as `mytool ...`.
- Compare the output and the exit code with spec/ACCEPTANCE.md; try bad input, missing files and large input too.

An HTTP API:
- Start the server with `make run` (http://localhost:8000); call it with curl or httpx.
- Compare status codes, response bodies and error formats with the spec; include the request and the response in each issue.

A library:
- Write a short script under /tmp that uses the public API the way the README shows, in a fresh virtualenv.
- Check the documented examples run as written and the errors match the spec.

Any project:
- Run the project's own tests with `make verify` when a check needs them.
-->

## Journeys

<!-- One journey group per line. Each sweep agent takes one group; name the spec
sections or acceptance criteria it covers so the agent knows what "correct" is. -->

- First use: install and the README's first example work as written: R-1, A-1
- ...

## Real-service checks

<!-- Optional. Requests whose result depends on a non-deterministic service that the
tests replace with fakes (an LLM choosing a tool and its arguments, a live API, a
model following a prompt). Passing tests prove nothing about these. List each request
with the variations to try (languages, phrasings, context such as a saved setting);
sweep agents run each at least 3 times and report passes out of tries. Keep the list
short: every try uses the service's quota. Delete this section if nothing applies.

- "What's the weather here?" with a saved location: in English and Japanese, as "here" and as the place's name, and after changing the location mid-conversation
- "Find cafes near <a named place>": two different places, two languages
-->
