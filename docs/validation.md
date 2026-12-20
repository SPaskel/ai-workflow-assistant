# Validation record

## Public portfolio release (0.1.0)

31 automated tests passed in the development environment (Python 3.12, MCP SDK 1.29.0, ReportLab 4.4.10).

- Workflow: 21 cases adapted from single-order tests, including malformed input, wrong sender, duplicate request, draft reuse, hash mismatch, reply binding, upload recovery, and blocked/uncertain operations.
- Demo/MCP: 10 cases, including all five transitions, restart and no duplicate send, read-only projection, invalid state and permissions, corrupt storage, uncertain delivery, and actual local MCP stdio discovery/calls across worker subprocesses.
- Public runtime contains no live AI, IMAP, SMTP or remote storage adapter. No real credentials or paid requests are needed. The replay adapter does not measure AI quality.
- A Pydantic SDK lifespan warning may appear; it did not prevent successful tests.
- CI workflow is supplied for Python 3.11/3.12; GitHub execution remains unverified.

Reproduce with `python -m unittest discover -s tests -v` after package installation.

## Historical feasibility tests (separate builds)

Separate synthetic feasibility experiments covered:
- IMAP read-only monitoring, MIME attachments, TLS, reconnect after transport failures.
- Cloud storage app-scoped folder creation, upload and size/hash verification.
- SMTP delivery of an unsigned synthetic PDF to a controlled test mailbox; IMAP receipt and attachment hash verified.
- Tracking synthetic confirmations, remarks, additional documents, duplicate events.
- Four synthetic extraction samples; GPT-6.2 Sol produced 126/128 exact fields, three strict passes. Two disagreements were textual normalization differences in one case; the sample was small, not a production accuracy benchmark.
- AI integration with OAuth session renewal after token expiry, refresh rotation and restart probes.
- Secure remote MCP integration, two read-only tools called from ChatGPT.
- Integrated prototype: 40 tests passed across test environments; committed SQLite status changes were observed across live MCP calls. That combined flow used simulated external transports and model replay.

These observations are from synthetic pilots. They do not prove commercial entitlement to use plan-sharing on hosted systems, absence of future fees, production uptime, real-document extraction accuracy, multi-order handling or signing.
