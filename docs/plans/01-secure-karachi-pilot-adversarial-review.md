# Plan 01 — Adversarial Review and Secure Karachi Pilot

Date: 2026-11-12
Status: Proposed; design/review only. No application behavior changed in this plan.
Baseline: `main` at `938f0a4d227d11f9988e92849170fc06b87dd9c8`

## Goal

Turn the React Native (Expo) + FastAPI + SQLite cash-ride proof of concept into a **safe, testable closed beta for one constrained Karachi service area**, with reliable dispatch and explicit privacy, abuse, and operational controls. Do **not** treat this as approval for public passenger transport. Legal, insurance, identity-verification, and support readiness must be independently confirmed before actual rides.

## Review scope and method

Static inspection of `mobile/App.tsx`, `mobile/src/api.ts`, `api/ride_hailing/main.py`, `api/tests/test_api.py`, configuration and README. Traced auth, ride creation/acceptance/start/completion/cancel, location writes and reads, driver online state, and polling paths. This is **not** a completed security penetration test or an instrumented Android/iOS field test. Existing tests cover the happy-path lifecycle, basic authorization, and one acceptance race; no fresh build or device run was executed in this review.

## Adversarial findings (ranked)

| Priority | Attack / failure scenario | Evidence | Required mitigation / test |
| --- | --- | --- | --- |
| **P0 / privacy** | Rider with an old completed/cancelled trip can call `GET /rides/{id}` or history and receive the driver's **current** location from a mutable driver profile, potentially long after their trip. | `RIDE_SELECT` joins `drivers.lat/lng`; `ride_by_id`, `ride_history` use same serializer (`api/ride_hailing/main.py:188-198,336-359`). | Separate public/current/historical DTOs. Disclose precise driver position only to assigned rider **while a trip is active**; never attach current position to completed/cancelled trip records. Add regression test moving a driver after trip completion. |
| **P0 / physical safety** | Anyone can self-register as driver, claim any vehicle/plate, go online, and accept a trip. A driver can edit vehicle details mid-trip. | `/auth/register`, `PATCH /drivers/me`, `/rides/{id}/accept` (`main.py:219-235,265-297,361-382`). | Server-side `pending/verified/suspended` approval; no offers/online/accept until verified. Record immutable vehicle snapshot at acceptance; enforce admin-reviewed evidence and document expiry. Pilot admin workflow must be auditable. |
| **P0 / account security** | Unlimited login attempts (and no registration throttling) enable brute force, credential stuffing and resource exhaustion. | `/auth/login` hashes passwords but lacks per-IP/account throttle (`main.py:239-247`). | Shared-store rate limits, exponential backoff, uniform responses, registration abuse controls, security event log and tests; do not use process-only counters for multiple workers. |
| **P1 / privacy** | Any self-declared online driver receives names, exact pickup, exact destination, and price for the first 30 service-wide rides, even if far away. | `RIDE_SELECT` and unfiltered `/rides/available` (`main.py:188-194,344-352`). | Require verified driver; return nearby offers only; hide unnecessary fields before acceptance; audit geographic disclosure and abuse. |
| **P1 / dispatch** | Driver remains online forever after force-close or network loss; location can be absent or stale. | `drivers.online` has no `last_seen`; update location only from foreground watcher (`main.py:32-36,265-297`, `mobile/App.tsx:232-263`). | Track `last_seen` on server; mark stale drivers unavailable; explicit presence/heartbeat TTL, reconnect flows, offer expiry; don't auto-reenable after restart without valid tracking. |
| **P1 / trip integrity** | Driver can start/complete without confirming actual pickup/passenger; no pickup proximity check, OTP or payment/cash acknowledgement. | `transition()` checks only assigned driver and status (`main.py:386-407`). | Start-of-trip passenger OTP plus bounded proximity (override only via audited support), completion confirmation/dispute ledger, status-transition events, idempotency tests. |
| **P1 / availability** | Rider-created requests never expire and the entire app may show only oldest 30; abandoned and out-of-region requests pollute dispatch. | `request_ride`, `available_rides` and no timeout job (`main.py:305-325,344-352`). | Service-area gate; request TTL and retry/re-offer policy; transactional stale-request expiry; show cancellation reason and age. |
| **P1 / price trust** | Straight-line ×1.3 distance can misprice bridges, one-way roads and congestion; any global coordinates are accepted. | `fare()` and `Point` (`main.py:118-127,173-185`). | Road-routing provider, route and quote version/expiry, min/max route length, explicit service polygons, server-authoritative fare and ETA; reject unsupported route. |
| **P1 / safety ops** | No emergency/SOS, incident intake, real-time support, safety contact, or trip sharing controls. | No corresponding routes, models or screens. | Incident intake and triage SLA, SOS interface with escalation and local emergency-service hand-off, audit trails, privacy-aware shared trip, tested support runbook. |
| **P1 / reliability** | Every 4-second polling call can overlap, fails silently, and trips are not pushed to locked/offline phones. | `mobile/App.tsx:198-216`; no push infrastructure. | Single-flight refresh with backoff, lifecycle-aware polling, push notification with collapse keys, reconnect reconciliation, offline/error UI. |
| **P2 / maintainability** | API is one ~422-line module, mobile UI one ~511-line component; no migrations, typed response schemas, telemetry, or automated Android smoke test. | Repository tree, `main.py`, `App.tsx`. | Modular domain boundaries, versioned DB migrations, typed response models, structured logs/metrics, e2e tests and release process. |

**Severity caveat:** P0 denotes a *public-launch blocker*, not a claim that an exploit was exercised. Historical location exposure and unverified driver enrollment are directly supported by code. Runtime issues and provider-specific failures still need dynamic tests.

## Target system constraints

- **Launch geography**: one deliberately configured Karachi polygon; reject rides outside it. No city-wide rollout until supply density and support are proven.
- **Payment**: cash-only pilot; explicit cash-paid/disputed recording; do not start wallet/escrow until reconciliation and regulatory review.
- **Datastore**: migrate to PostgreSQL (add PostGIS only when spatial demand justifies it) before scale; transactional state changes, indexes and migrations. Small pilots can prototype dispatch distance calculations server-side, but never expose all requests globally.
- **Permissions**: rider foreground location optional (manual pin allowed); driver tracking opt-in and operationally required while online; explain background permission and stop collecting when unavailable/offline. Limit precise location retention and audit access.
- **Security baseline**: HTTPS only, strict CORS for web, secure secrets, session revocation, request limits, audit logs, PII minimization and role boundaries. Use an admin approval workflow with strong admin auth; never expose identity documents to mobile clients.

## Ordered implementation phases

### Phase 0 — Block exposure and enforce trust (P0, first)

1. Refactor `RIDE_SELECT` into purpose-specific, explicit response models: rider-active, driver-offer, driver-assigned, history. Remove current driver coordinates from all history and terminal ride responses. Regression tests for history after driver relocates, outsider access, and cancelled trips.
2. Add `driver_verification_status`, `vehicle_verification_status` (with migration), admin review states, suspension. Gate `online` and `accept`; snapshot verified vehicle at accept. Add abuse-focused role tests.
3. Rate-limit auth and unauthenticated entry points using a shared limiter; audit security events without logging passwords/tokens. Add tests for attack bursts, expiry and normal sign-in.
4. Add minimal operational controls: support-access authorization with audited actions, secret rotation guidance, redaction of sensitive logs.
**Exit:** no live coordinates leak to former riders; no unverified driver can receive or accept an offer; repeated login abuse is throttled; security tests pass.

### Phase 1 — Make dispatch reliable and geographically constrained (P1)

1. Add zone polygons, driver `last_seen`, available/paused/busy state. Rider requests and driver offers are bounded by zone, distance, heartbeat freshness and availability.
2. Replace global request list with expiring directed offers (e.g., 20-second offer TTL, adjustable), atomic assignment, deterministic retry, cancellation reasons and request timeout. Ensure concurrent accepts cannot double-assign; add event/idempotency ledger for mutating endpoints.
3. Define state machine invariants for requested -> offered -> accepted -> started -> completed, terminal cancellation/expiry, lost connectivity and support overrides. Enforce rider/driver single-active-trip as database constraints where feasible.
4. Add test clock and concurrency tests for simultaneous accept, stale driver, duplicate submission, expiry, offline/online transitions and idempotent retries.
**Exit:** local eligible driver is chosen deterministically, remote/stale drivers see no private offers, no abandoned request persists, and client retries do not create duplicates.

### Phase 2 — Real routes and honest estimates (P1)

1. Implement geocoding/search and road-route polyline, distance, ETA through a replaceable provider interface. Compare provider cost, quota, Pakistan road accuracy and offline fallback before committing.
2. Server-side quote snapshots with short validity, version, consistent re-quote at booking, fare breakdown and supported service zones. Never silently charge different fare; require acceptance on change.
3. Replace straight map line with route and reroute handling. Validate on Karachi one-way roads, bridges, abnormal routes, GPS drift and no-route conditions.
**Exit:** advertised route and fare match booking; unsupported coordinates are rejected; provider downtime produces actionable errors instead of fake precision.

### Phase 3 — Safety, communications and basic operations (P1)

1. Passenger pickup OTP, ride start proximity, cash handoff/dispute, trip receipts and driver identity/vehicle display.
2. SOS, trusted-contact trip sharing with expiring link, incident report intake and agent action audit. Test unauthorized link access and revocation.
3. Push notifications for offers, acceptance, driver arrival, cancellation and emergency; proper background location consent/compliance and battery/network tests.
4. Admin/support interface for verification, suspensions, complaints, refunds/settlements (if applicable) and incident escalation. No blanket access to all live positions.
**Exit:** a pilot support operator can investigate and resolve an incident with scoped authorization, evidence and timestamps.

### Phase 4 — Release-quality verification (P1/P2)

1. Split API into auth, users/drivers, dispatch, rides, geo, safety and audit modules; introduce migrations, typed DTOs, timestamps and observability.
2. Add deterministic API tests, race tests, abuse tests, mobile integration tests, Android real-device smoke flows. Provide local one-command lint/typecheck/test commands; optional CI must not block low-cost/local workflow.
3. Package EAS Android internal-testing build and a permitted iOS test build; audit dependency SDK compatibility, maps keys, permissions, foreground/background lifecycle, accessibility and locale formatting (PKR, Urdu where appropriate).
4. Load-test 100/1,000 concurrent rider requests with simulated drivers and network-loss scenarios; set SLOs from measurements.
**Exit:** repeatable clean install, end-to-end trip in two devices, safe resume after app kill/network loss, no high/critical security defects, documented disaster recovery.

### Phase 5 — Closed pilot, not public launch

1. Recruit a small vetted local driver cohort; restrict to a defined service area/time with staffed support, valid insurance and required legal approvals.
2. Measure: request-to-offer time, acceptance %, pickup ETA accuracy, cancel %, fraudulent booking %, incident response, successful paid-trip %. Define numerical go/no-go thresholds from actual pilot baseline.
3. Expand geographically only after trust, economics, and emergency support are demonstrated. Defer subscriptions, surge, referral spam, wallets and open self-service driver activation.

## Mandatory adversarial test matrix

- **Privacy**: driver updates position after completing trip; former rider, outsider and unrelated driver query history and ride ID. Must not receive current GPS.
- **Fake driver**: unverified driver creates valid vehicle/plate and calls `online`, available, accept. All blocked; suspended verified driver also blocked.
- **GPS tampering**: client posts implausible jumps/foreign-country GPS; reject or quarantine; no dispatch based on stale coordinate.
- **Race & retry**: two drivers claim one ride; one driver claims two rides; same rider double-taps request; request times out while accept races; network timeout after server commits. No duplicate active trips.
- **State spoofing**: driver starts far from rider, completes without valid start, or changes plate mid-trip. Rejected or audited.
- **Auth abuse**: burst of credential guesses, token replay after logout, invalid/expired sessions, API spam. Throttled or rejected.
- **Mapping**: identical pins, extreme lat/lng, outside-zone, impossible route, provider 429/500 and unavailable road. Deterministic response and no misleading fare.
- **Offline**: app background, power saver, OS process death, airplane mode, reconnect; stale drivers go unavailable and ride state reconciles.
- **SOS/support**: no network, false report, unauthorized support account, stale share link; safe fallback, escalation and audit.

## Immediate backlog order

1. P0 historical-driver-location leak + DTO privacy regression suite.
2. P0 driver verification/approved vehicle gating.
3. P0 authentication throttling and security logging.
4. P1 heartbeat/availability and service-area geographic filtering.
5. P1 timeouts, offers, idempotency and race tests.
6. P1 road routing, geocoding and quote integrity.
7. P1 pickup proof + safety/admin operations.
8. P1 push, reconnection, background GPS and release QA.

## Definition of done for each change

- Small, reviewable task and isolated commit; no unrelated file changes.
- Unit/contract/negative tests covering the abuse case; concurrency test where applicable.
- API contract and privacy classification documented; migrations reversible and data-safe.
- Locally runnable backend test + lint, frontend typecheck and relevant platform smoke build; report any checks not executed.
- No real passenger launch claim until independent legal, driver verification, insurance, monitoring and response operations checks are complete.
