# NDR Rescue

Agent that rescues failed cash-on-delivery shipments over chat and writes the result back to the TMS.

## Status

- M1 discovery note: [docs/discovery.md](docs/discovery.md)
- M2 TMS client: endpoints, retries, rate limit, pagination and idempotent writes, tested against a fake TMS; response fields and duplicate protection checked against the sandbox.
- M3 conversation agent: replies in four languages, confirmation, TMS write-back and reminder logic, tested against a pretend TMS. Browser chat, test hooks, reminder timer and automatic outreach.
- M4 timeline: saved conversations, per-shipment timeline, do-not-contact list.
- M5 ops console: live list, filters, conversation view, takeover, metrics.
- M6 safety: not yet audited.

## Setup

Python 3.8 or later.

    python3 -m venv .venv
    source .venv/bin/activate        # Windows: .venv\Scripts\activate
    pip install -r requirements.txt

## Test

    python -m unittest -v

## AI model (optional)

We use OpenRouter with Prime Intellect's INTELLECT-4. Add to `.env`:

    LLM_BASE_URL=https://openrouter.ai/api/v1
    LLM_API_KEY=...
    LLM_MODEL=prime-intellect/intellect-4

Requests ask for zero data retention. Do not use the `:free` variant, which keeps data. Without these settings, rules and fixed replies are used.

Guardrails: messages that look like addresses or numbers never reach the model, the customer’s name is masked, generated replies are checked, and only code writes to the TMS after a yes. The agent passes the chat to the desk when a person is needed.

Score with the model: `python -m scripts.evaluate --model` (paid API calls).

## Try the agent

    python -m scripts.chat ADDRESS_ISSUE hi

Writes are only printed. Type `quit` to leave.

## Web chat

Needs `TMS_API_KEY` in `.env` (the sandbox check below creates it).

    python -m ndr_rescue.server

Open http://127.0.0.1:8000, or http://127.0.0.1:8000/console for the ops console. Set `EVAL_HOOKS=1` to enable `/api/eval/conversations`.

Set `OUTREACH=1` in `.env` to message open NDRs automatically, 10 every 5 minutes (`OUTREACH_LIMIT`, `OUTREACH_EVERY_MIN`). Messages are stored in the app; no phone receives them.

## Evaluate

Put `sample_conversations.jsonl` in `data/` (not committed), then:

    python -m scripts.evaluate

This plays each sample through the agent and checks the TMS writes. The rules were written from these samples, so the score does not show how they handle new messages.

Pilot metrics from the saved timeline: `python -m scripts.metrics`. Data lives in `app.db` (chats, timeline) and `outbox.db` (TMS writes); neither is committed.

## Check the sandbox

    python -m scripts.explore_sandbox

Creates an API key in `.env` (not committed) and prints response shapes.