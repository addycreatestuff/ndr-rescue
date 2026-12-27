# NDR Rescue

Agent that rescues failed cash-on-delivery shipments over chat and writes the result back to the TMS.

## Status

- M1 discovery note: [docs/discovery.md](docs/discovery.md)
- M2 TMS client: endpoints, retries, rate limit, pagination and idempotent writes, tested against a fake TMS. Not yet run against the sandbox.
- M3 conversation agent: replies in four languages, confirmation, TMS write-back and reminder logic, tested against a pretend TMS. No web API or web chat yet, and nothing triggers the reminder.
- M4 to M6: not started.

## Setup

Python 3.8 or later.

    python3 -m venv .venv
    source .venv/bin/activate        # Windows: .venv\Scripts\activate
    pip install -r requirements.txt

## Test

    python -m unittest -v

## Try the agent

    python -m scripts.chat ADDRESS_ISSUE hi

Writes are only printed. Type `quit` to leave.

## Evaluate

Put `sample_conversations.jsonl` in `data/` (not committed), then:

    python -m scripts.evaluate

The rules were written from these samples, so the score does not show how they handle new messages.

## Check the sandbox

    python -m scripts.explore_sandbox

Creates an API key in `.env` (not committed) and prints response shapes.