# Discovery note: Dellivery NDR Rescue

## Problem

About 18% of cash-on-delivery (COD) shipments fail on the first attempt. Each return-to-origin (RTO) costs the brand ₹150–200 in freight, and brands are leaving over RTO rates. The desk reaches about 35% of failed customers, usually after the courier has marked the shipment for return. **The core problem is slow, incomplete contact.**

## Users

- **COD customers** need a quick fix in their own language, without being pestered.
- **NDR desk** (40 people, Gurugram; lead Fatima) needs to see every conversation, take over, and handle what the agent cannot.
- **Ritu, Head of Last-Mile Ops,** needs rescue numbers, cost per rescue and no brand complaints.
- **Brands** want fewer returns and no unauthorised promises. **Couriers** need correct run sheets with no duplicates.

## Today's process

Delivery fails → an NDR is raised → the desk calls from a spreadsheet → if reached, the problem is sorted by phone; otherwise the shipment tends to go to RTO.

The 2,000 sample events show what needs fixing:

| Reason | Share | Agent's job |
|---|---|---|
| Customer not reachable | 37.9% | New date and slot |
| Address issue (pincode, house number, landmark) | 23.1% | Corrected address, pincode validated |
| Future delivery requested | 13.5% | Confirm date and slot |
| Refused or "not ordered" | 13.3% | Re-attempt or confirm RTO, without arguing |
| COD not ready | 12.3% | Switch to prepaid or reschedule |

About half (1,015) are already on attempt 2. Preferred language is Hindi for 675, English 452, Tamil 260, and missing for 613.

## Success metrics

| Metric | Definition | Target (4 weeks) |
|---|---|---|
| RTO rate, pilot brands | RTOs ÷ shipments (denominator to be confirmed) | 31% → below 24% |
| Re-attempt success | Delivered ÷ agent-scheduled re-attempts executed | Above 70% |
| Time to resolve | Median, failed attempt to confirmed TMS write; report unresolved share alongside | Under 2 hours |
| Time to contact | NDRs messaged within 30 minutes | 100% of eligible |
| Reply rate | Contacted customers who reply | Set in week 1 |
| Cost per rescue | AI and messaging cost ÷ delivered rescues | ₹10 or less |

**Guardrails, all zero:** duplicate re-attempts, messages after opt-out, promises of refunds, discounts or free delivery, and phone numbers or addresses in third-party AI logs.

A rescheduled or prepaid order is not yet "rescued". The console will show *fix captured* separately from *delivered*. Keep 10–20% of NDRs on the current process as a control, so any RTO change can be attributed.

## Scope for the 5-day build

- **Intake:** poll the TMS (the source of truth, as the webhook drops events), with pagination, retries, backoff and a shared 30 requests/minute limit.
- **Conversation:** a web chat in English, Hindi, Hinglish and Tamil, covering all five reasons. The customer confirms before anything is written.
- **Replies:** reviewed templates per language. The AI model interprets messages but does not compose free text, so it cannot invent an offer.
- **Privacy:** phone numbers and addresses are extracted or masked locally before any model call or log.
- **Write-back:** re-attempt, address update or RTO, each with a stored idempotency key, plus a per-shipment timeline.
- **Ops console:** filtered live list, conversation view, takeover, metrics.
- **Quality:** evaluation on the 300 samples, the required test hooks, failure tests.

**Business rules**

- Re-attempts run from today to 3 days ahead, never Sunday; morning, afternoon or evening.
- No reply: one reminder, then hand to the desk. Silence never triggers RTO.
- RTO only when the customer insists and confirms.
- Abuse: close politely, offer an ops contact, write nothing to the TMS.
- STOP or a clear request to stop messaging: call the opt-out endpoint, confirm once, send nothing more. A complaint containing "stop" ("stop wasting my time") is not by itself an opt-out.

## Not in scope

- Production WhatsApp onboarding (the web chat stands in for it).
- Outbound voice calls, and languages beyond the four above.
- Discounts, refunds or free delivery, in any form.
- Processing payments (the TMS sends the link) or changing the courier app.
- Per-brand configuration, unless the core is finished early.

**The pilot build proves the workflow; it cannot move the RTO rate on its own.** The 4-week targets need a live customer channel, so WhatsApp onboarding must start in parallel.

## Risks

| Risk | Mitigation |
|---|---|
| A write succeeds but the response is lost | Save the key before sending; reuse it on retries and restarts; check TMS state where possible |
| TMS errors and rate limit delay outreach | Durable queue; customer-driven writes go ahead of polling |
| Misread message causes a wrong reschedule | Read back date, slot and address; unclear cases go to the desk |
| Hidden test or real messages differ from the tidy samples | Add messy, mixed-script and contradictory cases to evaluation |
| Masking misses an address written in free form | Fail closed: if unsure, do not send the text to the model |
| Template wording is wrong or rude in Hindi or Tamil | Native speaker review before launch |

## Open questions

1. **What is the 31% measured against?** If it is all COD shipments, it sits oddly with an 18% first-attempt failure rate. Pilot brands may be far worse than average, or the denominator may differ. *(Ritu)*
2. Does the TMS report whether a re-attempt was delivered and a payment link was paid? Without this, two metrics cannot be measured. *(Karan)*
3. Are there quiet hours? They would conflict with the 30-minute target overnight. *(Ritu, Legal)*
4. How long before the reminder, and before handoff? *(Fatima)* Proposed: 30 minutes, then 60 more.
5. If a prepaid link is not paid, does the order stay COD or go to the desk? *(Ritu)*
