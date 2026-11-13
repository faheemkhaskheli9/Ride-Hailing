# Plan 02 — Secure Pilot Implementation Checkpoint and Adversarial Recheck

Date: 2026-11-13
Baseline: `main` at `37b0d8439c530bbcd60a2da2e784cde709132f5d`
Working branch: `implementation/secure-karachi-pilot-20261113`
Status: **Partial implementation, NOT approved for public or real-passenger release.**

This document **continues** [Plan 01](01-secure-karachi-pilot-adversarial-review.md) and its issue backlog; it does not replace, duplicate, or close unimplemented milestones. Scope is a one-area Karachi cash-trip *software prototype*. Driver verification, transport regulations, insurance, safety operations and local emergency assistance require independent human operations.

## Changes made (one task per commit)

1. `35b1337` — Protect live driver GPS in active-only rider views; scrub completed/cancelled history; redact pre-accept offers to approximate route/price; regression tests and mobile type adjustment.
2. `0d58d9b` — Add backward-compatible driver and ride columns, default new/migrated drivers to pending, enforce verification at online/offers/accept, freeze assigned vehicle/plate and add host-only audited review CLI; tests and mobile approval status.
3. `4dceadf` — SQLite cross-worker login/registration limits, 429 Retry-After, uniform bad-credential messages, limited sessions and hashed auth audit; tests.
4. `7bf22ac` — Configurable service bounds, driver last-seen TTL, nearby-only offers/accept checks, simple implausible jump rejection, foreground GPS refresh; tests.
5. `1ef5033` — Request TTL reconciliation, explicit cancellation reason, per-rider idempotency key and payload fingerprint, retry-safe mobile booking; tests.
6. `1f26960` — Dedupe auth audit bursts and purge old auth audit records.
7. `19ffbd6` — Hide stale driver GPS even for assigned active rider; test.

## Current API contracts and invariants

| Contract | Behavior |
| --- | --- |
| Login | Auth limits by socket peer / account; hashed audit subject; bad passwords return uniform 401; throttled requests 429 with Retry-After. |
| Driver onboarding | Driver and vehicle default pending; cannot self-approve; local operator CLI records approval/suspension and reason. |
| Online/dispatch | Requires verified identity+vehicle and a recent location in configured bounds; 75-second freshness, <=8 km pickup proximity for offers and acceptance. |
| Vehicle | Change during an active trip rejected; change outside trip revokes approval and takes driver offline; accepted ride has immutable vehicle/plate snapshot. |
| Pre-accept offer | Approximate coordinates (two decimals), generic pickup/destination labels, fare; no rider name or rider ID. |
| Live GPS | Precise assigned-driver coordinates accessible only to current assigned rider for accepted/started trip *with fresh location*. |
| Terminal trip | No live driver location in completed/cancelled history or detail. |
| Booking | Identical rider + request key + payload returns original ride, different payload same key => 409. |
| Unaccepted requests | Reconciled as cancelled with request_expired reason after 600 seconds on the next relevant API call. |
| Geography | Temporary rectangular fence from RIDE_SERVICE_BOUNDS; not routed/geocoded and not a validated service polygon. |

## Second-pass adversarial findings (remaining failures)

### Blocker A — Verification is a *gate*, not a verification operation
The local CLI requires DB/server privileges, but `--operator` is only an audit label, not proof of staff identity. No evidence upload, license expiry verification, background checks, vehicle ownership verification or dual-control exists. A compromised host can grant fake approvals. **Before closed pilot**: establish written document review, trusted operator identities, audit export, re-verification expiry and incident suspension. Never expose the CLI as a public endpoint.

### Blocker B — GPS is untrusted client input
Fresh location is not attested; spoofed coordinates, emulator location injection, GPS drift and moving devices can bypass or falsely trigger heuristics. This implementation rejects obvious out-of-zone/impossible jumps and expires absence but cannot prove physical presence. **Before closed pilot**: additional location verification, accuracy metadata, device integrity checks where practical, manual abuse flags and real-device adversarial tests.

### Blocker C — Price is still a placeholder
`fare()` remains Haversine distance ×1.3 and the map still displays a straight line. Service bounds reduce blast radius but do not make prices or roads correct. **Before real fares**: provider abstraction, route metadata, signed/expiring server quote ID, one-way roads/bridge tests, failure-mode fallbacks and explicit reprice consent. Issue #6 remains open.

### Blocker D — Ride lifecycle and passenger safety
Lazy expiry is not a scheduler; there are no directed offers/offer TTL, pickup OTP, emergency escalation, cash acknowledgement, independent trip telemetry, incident support or validated final-trip proof. Driver may still start/complete an assigned ride without physical pickup. **Before passengers**: directed offers with transactional expiry, passenger start OTP and proximity check, event/audit ledger, SOS and staffed response. Issues #5 and #7 are still incomplete.

### Blocker E — Shared DB and distributed abuse
SQLite supports the single-host prototype but is not fleet-safe. SQL-based auth limits work across workers sharing one DB *only*. Account-wide limits can be weaponized to deny login; shared NAT IPs can be throttled; a misconfigured reverse proxy may obscure/spoof the peer. Migrations are additive startup DDL, not production versioned migrations; snapshot backfill for legacy trips reflects vehicle details at upgrade time, not historic truth. **Before scale**: PostgreSQL, vetted proxy allowlist, managed distributed limiter, progressive abuse controls, Alembic migrations, backup/restore drills and lock/load tests.

### Blocker F — Lifecycle, privacy and notifications
Background-only device operation is not supported. Foreground polling may overlap and silently swallow errors; push notifications, privacy consent/retention policy, deletion, restricted incident support, analytics, SLOs and releases are incomplete. **Before beta**: single-flight reconnect logic, push, encrypted storage/privacy policy, consented background tracking or explicit online-offline limitation and physical-device testing. Issue #8 remains open.

## Remaining ordered implementation tasks

Maintain the existing issues rather than replacing the backlog:

1. **P0 release infrastructure** — execute new and existing tests against the branch, lint the API, typecheck mobile and inspect generated Android build. Fix regressions and independently review the privacy and review CLI threat boundary. Do **not** merge a failing change.
2. **P1 issue #4/#5 completion** — driver offering state and directed offers with per-offer expiry, cancellation reasons and transactional per-driver/rider constraints; robust clock-injected concurrency tests (accept vs cancel vs expire, two drivers, duplicate retries); geospatial index when moving to Postgres.
3. **P1 issue #6** — road-routing provider abstraction, bounded route/ETA, quote ID + 2–5-minute expiry, provider error behavior and map polyline. Charge only from server-authoritative quote (or prompt for repricing).
4. **P1 issue #7** — pickup OTP hashed on server, attempt limits and proximity verification; append-only trip event log; explicit cash receipt/dispute; scoped SOS, incident intake, staff escalation with audited access.
5. **P1 issue #8** — idempotent notifications, lifecycle-aware retry/backoff, background consent/location permissions, state reconciliation after process death and network outages. Validate on two physical Android devices and a weak network.
6. **P2 hardening** — modularize monolithic API/UI; PostgreSQL migrations and data-retention jobs, metrics, structured logs excluding PII, backup/restore, queue, load and abuse tests, accessibility and localization.
7. **Pilot go/no-go** — audited driver/license/vehicle checks and expiry, legal/insurance review, documented cash policy, staffed safety support and emergency escalation, route accuracy, service-area validation, privacy/legal review, approved deployment configuration, and measured operational metrics. The pilot may not be declared safe simply because software tests pass.

## Verification requirements and status

**Not executed in this session:** a complete backend pytest run, Ruff, npm TypeScript typecheck, Android/iOS build, concurrency load test, security penetration test, physical-device E2E. GitHub connector file operations allowed source review and commits but there was no authenticated local checkout; do not infer a green build from committed tests.

Suggested commands from a local checkout:

```bash
cd api
python -m pip install -r requirements-dev.txt
PYTHONPATH=. pytest -q
ruff check ride_hailing tests
cd ../mobile
npm install
npm run typecheck
npx expo-doctor
```

Regression criteria: old rider cannot access live coordinates after termination; no pending/suspended driver dispatch; verified plate snapshot remains fixed; stale/far/out-of-zone GPS rejects offers and acceptance; rate-limits persist across requests and recover; repeated booking key does not double-book; expired request releases active slot. At least one actual rider + driver end-to-end trip and network-loss recovery must pass before merging and before deployment. **This branch is not a launch approval.**
