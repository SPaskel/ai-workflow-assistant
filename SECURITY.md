# Security boundary

This repository is a **synthetic offline demonstration**, not production-ready software.

- It contains no production email/storage adapters, API keys, OAuth login or refresh code, live databases, personal account identifiers or actual customer documents.
- The worker uses one explicit known test fixture, fictitious message addresses ending in example.invalid and simulated delivery/storage. It does not initiate network connections to mail or AI services.
- The test document is unsigned and marked not for transactions.
- Runtime state uses user-only file/directory permissions. Unexpected symlinks, file types and inconsistent content are rejected. The checks are not a system-level sandbox; same-user processes and administrators remain within the local trust boundary.
- MCP accepts no request parameters, exposes no raw file content or writes, and listens on stdio rather than a public HTTP port.
- The local MCP annotations describe read-only behavior; tool annotations alone are not authorization controls.
- Model/send reservations deliberately block blind retries after ambiguous effects. Verified receipt is necessary to reconcile a send. No automatic deletion or overwrite of conflicting documents.
- The public demonstration has not received a formal external penetration test or dependency audit. Transitive dependencies are not fully locked.

Do not insert real documents or credentials into the demo or commit .env files, state databases or logs. For production, introduce separately authenticated and authorized tools, user consent, scoped secret storage, input sanitization, audit, retention controls, backups and recovery, deployment isolation and dependency review.

If you discover a security issue, use private reporting to the repository owner when available rather than publishing credentials or exploit details in a public issue.
