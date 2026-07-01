## Design Context

### Users
Primary users are email deliverability and operations team members monitoring DMARC health across many domains.
They use the product during routine monitoring and incident response to quickly identify where attention is needed.
Primary job-to-be-done: spot risky domains fast, then drill into one domain for investigation.

### Brand Personality
Voice and tone: easy-going, informal, and ELI5-plus-technical.
The product should reduce stress during investigation while still supporting technical depth when needed.

### Aesthetic Direction
Visual direction is operational and information-dense rather than decorative.
Workflow emphasis is overview first, then drill-down.
Default presentation should stay clear and practical, with a strong separation between fleet-level monitoring, domain investigation, and ingestion operations.
Light-first interface is preferred for readability in day-to-day operational use.

### Design Principles
1. Start broad, then go deep: always prioritize cross-domain risk visibility before domain-level detail.
2. Keep contexts separate: do not mix fleet, domain, and ingest controls in the same visual zone.
3. Preserve cognitive flow: each section should answer one question clearly (what is risky, why, and what to do next).
4. Explain simply, support experts: plain language first, with technical detail available in context.
5. Keep operations predictable: critical controls (sync, stop, reset, logs) stay grouped in an operations workspace.
