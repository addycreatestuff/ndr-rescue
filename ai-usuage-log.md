# AI usage log

**Tool:** Claude (Anthropic), in the chat app.
**Other AI tools:** _[list them, or write "none"]_

## What Claude did

| # | Task | Output | How it was checked |
|---|---|---|---|
| 1 | Read the problem statement and pilot pack; profiled the data and pointed out edge cases | Analysis in chat | _[your check]_ |
| 2 | Drafted the M1 discovery note, including proposals not in the brief: template replies, a control group, reminder and handoff timing | `docs/discovery.md` | Page length checked by rendering. _[your review and edits]_ |
| 3 | Wrote the TMS client: retries, rate limit, pagination, idempotent writes | `ndr_rescue/tms_client.py` | 7 tests against a fake TMS. Not run against the real sandbox |
| 4 | Wrote the failure tests and the fake TMS | `tests/test_tms_client.py` | Run by Claude in a fresh venv; all passed. _[did you run them?]_ |
| 5 | Set up the project layout, README, `.gitignore` and requirements file | Repo root | Test run and `git status` in Claude's environment |
| 6 | Helped with the GitHub push, branching, and converting the problem statement to Markdown | Chat | _[your check]_ |
| 7 | Drafted this log | `docs/ai-usage-log.md` | _[your review]_ |
| 8 | Added the RTO rate definition I supplied to the discovery note, and reworded the open question about the 31% and 18% figures | `docs/discovery.md` | _[your review]_ |
| 9 | Shortened the discovery note to fit two pages at 11 pt | `docs/discovery.md` | Page count checked by rendering. _[your review]_ |
| 10 | Connected the TMS client to the sandbox endpoints from the docs I pasted, and wrote a script to inspect real responses without printing customer details or the key | `ndr_rescue/tms_client.py`, `scripts/explore_sandbox.py` | Tests against a fake TMS. _[sandbox run]_ |
| 11 | Wrote rules that read customer replies and work out the outcome (part of M3), with an evaluation script and tests | `ndr_rescue/understand.py`, `scripts/evaluate.py`, `tests/test_understand.py` | 300/300 on the samples, which the rules were written from, so not evidence of performance on new messages. _[your run]_ |
| 12 | Wrote the conversation agent, the replies in four languages, a terminal chat and tests | `ndr_rescue/agent.py`, `ndr_rescue/messages.py`, `scripts/chat.py`, `tests/test_agent.py` | Tests against a pretend TMS. Hindi and Tamil wording not reviewed by a native speaker. _[your run]_ |
| 13 | Wrote the web server, browser chat page and test-hook endpoints | `ndr_rescue/server.py`, `ndr_rescue/chat.html`, `tests/test_server.py` | Test against a pretend TMS. _[sandbox run]_ |
| 14 | Using sandbox output I pasted (field names and types), added saved conversations, a timeline, a do-not-contact list and a reminder timer | `ndr_rescue/store.py`, `server.py`, `agent.py`, `tests/test_server.py` | Sandbox showed one re-attempt for two sends with the same key. New code tested against a pretend TMS. _[your run]_ |
| 15 | Added automatic outreach to open NDRs, after I asked why customers were not being messaged | `ndr_rescue/server.py`, `store.py`, `tms_client.py`, `tests/test_server.py` | Test against a pretend TMS. _[sandbox run]_ |
| 16 | Made the eval play samples through the whole agent, and added a metrics report | `scripts/evaluate.py`, `scripts/metrics.py`, `ndr_rescue/server.py`, `tests/test_server.py` | 300/300 on samples the rules were written from, with a simulated TMS. _[your run]_ |
| 17 | Built the ops console with human takeover, after I pointed out orders were not being handled end to end | `ndr_rescue/console.html`, `server.py`, `agent.py`, `tests/test_server.py` | Tests against a pretend TMS. Page not yet tried in a browser. _[your run]_ |
| 18 | At my request, added an AI model layer with privacy and reply guardrails and escalation to the desk | `ndr_rescue/smart.py`, `agent.py`, `server.py`, `scripts/evaluate.py`, `tests/test_smart.py`, `docs/discovery.md` | Tests with a pretend model. Not yet run with a real one. _[your run]_ |
| 19 | Set the AI layer up for OpenRouter and INTELLECT-4, as I chose, requiring zero data retention | `ndr_rescue/smart.py`, `README.md` | Model ID and settings checked against OpenRouter pages. _[real model run]_ |

## Corrections and limits

- Claude first suggested the TMS might ignore idempotency keys. The kick-off transcript says it dedupes on them; the client's notes were corrected.
- The client's first version guessed the pagination fields; the sandbox docs showed page numbers, and it was changed. The sandbox output later confirmed them.
- Claude's first reply-reading rules read "Don't cancel" as a return. A test was added. Short forms, clock times and weekday names are still not understood.

## Data shared with the AI tool

The pilot pack was uploaded to Claude, including NDR events with customer fields such as phone numbers. The client's legal rule bars phone numbers and addresses from third-party AI logs. _[State whether the pack is synthetic, if the organisers confirm it.]_ From here on, use masked or made-up records when asking an AI tool for help.

## My own decisions

_[What you chose, changed or rejected, and why.]_