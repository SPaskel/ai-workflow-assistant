# AI Workflow Assistant

Autonomous request and document workflow proof of concept: email intake, structured extraction, validation, PDF generation, document storage, correspondence tracking, and read-only Model Context Protocol (MCP) integration.

**Status:** portfolio demonstrator · offline by default · one synthetic workflow

[Русская версия](docs/README.ru.md) · [Architecture](docs/architecture.md) · [Validation](docs/validation.md) · [Security](SECURITY.md)

## Why this project?

Many small businesses receive requests and documents by email, manually register them, create folders, prepare documents and track replies. This project explores how to separate a deterministic, auditable workflow from an AI extraction provider and a conversational interface.

The first validated use case is a freight request (DEMO-001). The architecture is intended to be adapted to other request and document workflows; the public implementation is not yet a general-purpose document automation platform.

## Demonstration

```mermaid
flowchart TD
    A[Synthetic incoming email] --> B[Fixture replay / extraction interface]
    B --> C[Schema and business validation]
    C --> D[(SQLite state and audit)]
    D --> E[Unsigned PDF generation]
    E --> F[Local file verification]
    F --> G[Simulated SMTP and receipt]
    G --> H[Reply and attachment processing]
    H --> D
    D --> I[Read-only MCP over stdio]
    I --> J[Local MCP client]
```

Actual email, remote file storage and AI calls are **simulated in this public release**. SQLite, PDF creation, SHA-256 integrity checks, state transitions and MCP protocol calls run locally. No account, API key, payment, token or public endpoint is required to run the demo after installation.

### Quick start (macOS / Linux, Python 3.11+)

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
python -m unittest discover -s tests -v
```

Open a new demo or inspect an existing one:

```bash
workflow-demo status
workflow-demo step
python -m ai_workflow_assistant.inspect_mcp
```

Run `workflow-demo step` four more times, one at a time, and inspect MCP results between steps. Expected transitions:

| Step | Result | Meaning |
|---|---|---|
| 1 | DRAFT_READY | Validated fixture, unsigned PDF and local copies |
| 2 | SIMULATED_SMTP_ACCEPTED | A local EML file, not a real email |
| 3 | SIMULATED_RECEIPT_VERIFIED | Attachment integrity checked |
| 4 | SIMULATED_CONFIRMED | Synthetic confirmation processed |
| 5 | CORE_FLOW_COMPLETE | Additional document stored |
| 6+ | ALREADY_COMPLETE | No duplicate extraction or sending |

The MCP client prints the current state from SQLite, not a cached report. After step 5 it returns `complete: true`, `delivery: received_verified`, `response: test_confirmed` and three verified local document flags. `mode: demo`, `simulated_transports: true`, `model: fixture-replay` identify simulation results.

State is kept in `~/.ai-workflow-assistant-demo/` with user-only permissions. It includes a SQLite database, an unsigned PDF, local simulated storage and a synthetic EML. Do not delete state to retry an ambiguous operation. The demonstration is intentionally step-driven; it does not install a daemon.

### MCP tools

Start the read-only server over stdio with the active environment:

```bash
python -m ai_workflow_assistant.mcp_server
```

An MCP client can discover and call two zero-argument tools:

- `get_test_shipment` — bounded projection of the current demo request.
- `list_test_documents` — verification flags only, no file content.

For a real ChatGPT private connector, an approved MCP transport such as Secure MCP Tunnel can be configured separately. The public demo does not include credentials, client registration, live OAuth flows, or external connector installation.

## Engineering decisions

- Dependency injection separates workflow from extraction and transport interfaces.
- SQLite transactions and a single-worker lock coordinate persistent state.
- Reserve a model job and outgoing message before side effects; never blindly retry uncertain sends.
- Validate a response and known synthetic content before generating an unsigned PDF.
- Verify attachments and local copies by SHA-256; reject mismatches rather than overwrite.
- Use bounded MIME parsing, exact synthetic allowlisting and isolated test state.
- MCP reads a small fixed projection using a read-only database connection.
- No arbitrary SQL, write tools, mail credentials, OAuth secrets or file blobs are exposed through MCP.

### Evidence

The public release passed **31 automated tests** in the local development environment, including an actual stdio MCP session that observes changing states across worker processes. CI configuration is provided but has not yet been executed on GitHub.

Earlier feasibility prototypes tested email (IMAP/SMTP), cloud document storage (REST API), AI inference with OAuth session renewal, and a secure remote MCP connection using synthetic data. The separate integrated prototype passed 40 tests and was exercised from ChatGPT. These are historical feasibility results, not tests of live external integrations in this public release. See [validation](docs/validation.md).

## Scope and next steps

The current demo is restricted to one exact synthetic fixture, a replayed model response and simulated deliveries. The private prototypes do not establish production reliability, commercial eligibility of plan sharing, or actual per-user billing. Multi-request routing, real formats, document signing, write-capable MCP with authorization, managed secrets, deployment and long-running validation are future work.

## Licensing

No open-source license is granted for the original project code. Third-party fonts retain their bundled license; dependencies have their own licensing terms.
