# Model Switch

Route model requests by capability, cost, latency, context window and quality floor, then keep the reason for every choice as reviewable evidence.

- Local-first multi-page workbench; SQLite schema 4.
- Rules only create a hard-constraint draft. A BYOK model must choose the primary, fallback and escalation models within eligible candidates before the policy can be approved; the choice is written back with its run in one transaction.
- Route decision plus an explicitly confirmed execution request to the selected or fallback model; failures are recorded and never auto-switch models.
- Four model capabilities: model route decision, explain, generate and a bounded observe tool loop.
- Optional BYOK OpenAI-compatible endpoint: preview, per-request confirmation, configuration/record/context binding, UTC daily budget and encrypted key storage. Local mode cannot complete the route decision or fake a model result.
- Playwright evidence, same-SHA CI on Python 3.10/3.12, wheel and JUnit.

See `README.md` for commands, route rules and boundaries.

Author: shiyi · GitHub @wushiyi105-jpg · 18384198104
