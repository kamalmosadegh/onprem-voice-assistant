# Security & privacy design (checklist §8)

Design target: privacy by design, everything processed and stored on the
customer's machine, restricted outbound traffic, RBAC, secure auth,
encryption in transit and at rest, credential management, audit logs,
configurable retention, controlled remote access, secure backups.
Default: **no permanent full recordings or transcripts** — Spanish
summaries + structured data only; synthetic test data (§8.3).

> Honest current state: this is the design for the production build.
> Implemented today (demo-grade, test-covered): dashboard login with
> PBKDF2 password hashes, 8 h bearer sessions (expiry, logout
> invalidation, and deactivated-user rejection all return 401),
> server-side RBAC per endpoint (401 unauthenticated vs 403 wrong
> role), login rate-limit (10 failures/5 min → 429), audit log, SSRF /
> zip-bomb / XXE guards on document ingestion, and compose publishing
> the dashboard to host loopback only with ollama/db on an internal
> network. **Not** implemented: accounts are seeded demo users held
> in memory (sessions and dashboard data die on restart), no TLS in
> the app, no security-headers/CORS middleware, no MFA/SSO/LDAP, no
> Argon2id, no retention purge job, and `docker-compose.yml` still
> carries placeholder DB passwords that must be replaced before any
> real deployment. It must stay on localhost/VPN and must not be
> exposed to a network as-is. No automated test guards the
> compose/Dockerfile invariants (loopback publish, internal network,
> non-root user). Items below are marked [design] unless already true
> in code/compose.

## Data inventory & minimisation

| Data | Where | Default retention [design] |
|---|---|---|
| Call audio (caller + assistant) | RAM / temp file during the call only | Deleted at call end. Optional debug capture: explicit opt-in, auto-delete ≤24 h, access-logged |
| Full transcript | Memory during call; dashboard live view only | Not persisted by default. Optional short retention (e.g. 7 days) only if client enables it in writing |
| Spanish call summary + structured fields (reason, department, category, priority, outcome, appointment, transfer) | PostgreSQL | Configurable; suggested default 12 months, then anonymise/delete |
| Caller number | PostgreSQL | Same as summary; maskable in UI for lower roles |
| Knowledge-base documents + embeddings | App volume + pgvector | Until client deletes/replaces; versioned (M3) |
| Appointments / tickets | PostgreSQL | Per client's business retention; configurable |
| Audit log | PostgreSQL, append-only | Suggested default 24 months |
| Backups | Encrypted, customer-controlled target | Rotation e.g. 7 daily / 4 weekly; deletion honoured on rotation |
| Logs (operational) | Local, rotated | 30 days; must never contain transcripts, audio, or secrets |

Retention is a dashboard setting (§M5.9) enforced by a scheduled purge
job, not a promise in a document. Purge runs are audit-logged with counts.

## Privacy / legal notes (Spain/EU)

- GDPR + LOPDGDD apply: the client is controller, the system is their
  on-premise processor tool; no sub-processors, no cloud AI, no telemetry
  phone-home by design [design; compose backend network is internal-only,
  which is already true in `docker-compose.yml`].
- Lawful basis, caller notice, and any recording consent prompt are the
  client's legal responsibility; the system provides the configurable
  greeting/notice and the no-recording default so consent scope stays
  minimal. Flag this in the proposal; do not give legal advice.
- Data-subject rights: search/export/delete by caller number and date
  range from the dashboard [design]; deletion covers DB rows, summaries,
  and (on rotation) backups — state the backup lag honestly.
- A DPIA is advisable before go-live given voice data; offer to support
  the client's DPIA with this document and the data inventory above.

## Access control (RBAC, checklist §M5.7)

Roles: **super admin / admin / department manager / operator / read-only**.

| Capability | Super admin | Admin | Dept manager | Operator | Read-only |
|---|---|---|---|---|---|
| System settings, retention, integrations, credentials | ✓ | — | — | — | — |
| User management, role assignment | ✓ | ✓ (not super admin) | — | — | — |
| All departments: calls, tickets, appointments | ✓ | ✓ | own dept | own dept | own dept |
| Caller number unmasked | ✓ | ✓ | ✓ | configurable | masked |
| KB upload / approve / activate | ✓ | ✓ | propose (approve by admin) | — | — |
| Departments, routing, hours | ✓ | ✓ | own dept hours | — | — |
| Reports + Excel/CSV export | ✓ | ✓ | own dept | — | own dept, no export by default |
| Audit log view | ✓ | ✓ | — | — | — |
| Delete personal data (DSAR) | ✓ | ✓ | — | — | — |

Enforcement is server-side on every API route (deny by default);
hiding UI buttons is not access control. Department scoping is a data
filter, not just a menu filter.

## Authentication & sessions [design]

- Local accounts; passwords hashed with Argon2id, minimum-length policy,
  breached-password check against a local list (no external API call).
- MFA (TOTP) required for super admin/admin, optional for others.
- Sessions: HttpOnly + Secure + SameSite cookies, idle + absolute
  timeout, server-side revocation on password/role change.
- Login rate-limiting + lockout with audit events; generic error
  messages (no user enumeration).
- Optional SSO (OIDC) only if the client already runs an IdP on-premise;
  not a cloud dependency by default.

## Audit log design [design]

Append-only table; one row per security-relevant event:

```
id, timestamp_utc, actor_user_id, actor_role, source_ip,
action,            -- login, login_failed, role_change, kb_approve,
                   -- export, dsar_delete, retention_purge, settings_change,
                   -- audio_debug_access, backup_restore, ...
target_type, target_id, department_id,
details_json,      -- before/after for settings; never transcripts/secrets
prev_hash, row_hash  -- hash chain: tamper-evidence
```

- Hash chain (`row_hash = H(prev_hash || row contents)`) makes silent
  edits detectable; verify job runs on schedule and alerts on mismatch.
- Audit rows are never editable through the dashboard; export is
  super-admin/admin only and itself audit-logged.
- Call-level events (answered/transferred/escalated) are operational
  records in the call history, separate from the security audit log.

## Encryption & credentials

- In transit: dashboard only via HTTPS (TLS 1.2+, reverse proxy with
  client-provided or locally-issued certificate); SIP over TLS + SRTP
  where the client's PBX/trunk supports it, otherwise state the gap.
  Internal container traffic stays on the internal Docker network.
- At rest: full-disk encryption (LUKS) on the host [deployment step],
  encrypted backups (age/GPG with client-held key), secrets never in
  images or git.
- Credentials: local `.env` (git-ignored, `chmod 600`) or Docker secrets;
  `SecretStr` in config so secrets do not print (already true in
  `voice_assistant/config.py`); placeholder passwords in compose must be
  replaced before deployment; rotation procedure in the admin guide (M6).
- Least privilege: app container runs non-root, read-only rootfs,
  `cap_drop: ALL`, `no-new-privileges` (already in compose); DB and
  Ollama publish no host ports.

## Network & remote maintenance (§2.12, §8.2)

- Outbound deny-by-default: backend services have no internet route
  (compose `internal: true`); updates/model downloads are deliberate,
  logged maintenance actions, after which the system runs offline.
- Remote maintenance only via VPN (WireGuard) into the customer network,
  per-person keys, time-boxed access approved by the client, all sessions
  audit-logged. No port-forwarded dashboard, no vendor backdoor account.
- Firewall: only SIP/RTP from the client's PBX/trunk and HTTPS/VPN from
  approved sources reach the host.

## Backups & recovery [design]

- Nightly encrypted backup: PostgreSQL dump (incl. pgvector), KB
  documents, configuration (secrets re-entered or separately vaulted).
- 3-2-1 within the client's control (e.g. local NAS + offline disk);
  no cloud backup by default.
- Restore is tested on a schedule (M6 acceptance), not assumed; a backup
  that has never been restored is a hope, not a backup.

## Threats explicitly out of scope / residual risk

- Physical access to the unlocked server, compromised client LAN, or a
  malicious insider with super-admin rights: mitigated (disk encryption,
  RBAC, audit) but not eliminated — state this to the client.
- Model behaviour: the LLM can still err; grounding + "cannot confirm"
  fallback + human escalation are the controls, measured per
  `docs/benchmarking.md`, not guaranteed.
