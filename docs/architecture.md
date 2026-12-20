# Architecture and interfaces

| Module | Responsibility |
|---|---|
| workflow.py | Dependency-injected workflow, registration, reservations, MIME parsing, delivery reconciliation, audit |
| extract.py | Input/result schema and required-field checks |
| prepare.py | Known-fixture validation, safe text normalization, unsigned PDF rendering |
| demo.py | Step-driven offline worker, replay model, local file storage, EML transport |
| reply.py | Thread binding, plain/HTML text classification and attachment checks |
| view.py | Fixed SQLite read-only projection of an allowlisted synthetic request |
| mcp_server.py | Read-only stdio MCP tools |
| inspect_mcp.py | Local protocol client for reproducible inspection |

## Data model

The demonstration intentionally supports one shipment. The SQLite schema includes settings (synthetic binding and marker), shipment (validated fields, delivery and response status), model_job (reservation and result), files (content, hash and verification), events (UID and result), and audit. Only a fixed subset of synthetic shipment/status data is available to MCP. The DB stores synthetic content blobs; the simulated disk uses local files. The MCP projection never returns blobs, message IDs, token hashes or arbitrary paths.

## Side effects and recovery

1. Validate source identity and bytes, reserve model job in a committed transaction.
2. Execute extraction adapter. Failure/uncertainty blocks automatic re-extraction.
3. Validate against the fixture, commit shipment, result and source file; generate a real PDF.
4. Save files without overwriting conflicting bytes, verify and commit flags.
5. Reserve send in the DB as delivery_unknown before the transport call. An ambiguous send is not blindly repeated; only a matching receipt can reconcile it.
6. Confirm receipt against PDF bytes; bind replies to their parent and deduplicate events.
7. Save additional documents and mark the complete state once verified.

The demo lock serializes worker operations. MCP opens a fresh read-only transaction each time, so readers observe committed updates without restarting. Interrupted writes that leave uncertain state fail safely; intervention may be required. This is not a distributed queue or multi-tenant transactional system.

## Production design (not included)

One background worker would poll via IMAP, classify and validate requests, use a selected AI provider, upload documents via an app-scoped storage adapter, and communicate via SMTP. A separate read-oriented MCP process would expose an authorized view; write tools would require explicit authorization, business rules and confirmation. A private tunnel could connect it to ChatGPT. The intended deployment is a small persistent service; no VPS or systemd setup is included here.
