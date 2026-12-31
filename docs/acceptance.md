# Acceptance record

**Implemented** identifies source artifacts. **Available** requires a confirmed destination and an accessible artifact. **Unverified** identifies observable behavior awaiting evidence. The entries below map source work to the acceptance criteria. All boxes remain open pending independent operational evidence.

The runtime implementation uses Python for CDC and exchange processing, Nginx for local HTTPS, PHP-FPM with PDO and server-sent events for dashboard activity, and React with TypeScript for administration. A native Linux installation is supported alongside Compose. Criteria that originally specified Java and Debezium are tracked against the selected Python implementation. Website source is maintained independently. Public guides are in this repository.

## Installation

- [ ] **A1** `deploy/Dockerfile`, `runtime/duavia/__main__.py`, `runtime/duavia/capture.py`. Observe the packaged service serving Admin and reading committed events from one MySQL 8.4 installation.
- [ ] **A2** `deploy/cli/host.py`, `deploy/cli/service.py`, `deploy/compose.yaml`. Confirm host detection, separate key custody, loopback-only startup and HTTPS setup on each supported deployment path.
- [ ] **A3** `runtime/duavia/install_checks.py`, `runtime/duavia/install_schema.py`, `admin/src/Setup.tsx`. Confirm a preview before any DDL, detection of conflicting objects, preservation of existing application data and triggers, and absence of an automatic historical export.
- [ ] **A4** `runtime/duavia/setup.py`, `runtime/duavia/admin_auth.py`, `runtime/duavia/app.py`. Observe first passkey enrollment, expiry and consumption of the setup authorization, and closure of the initialization route.

## Object design and capture

- [ ] **B1** `admin/src/Designer.tsx`, `admin/src/Mapping.tsx`, `runtime/duavia/admin_objects.py`. Observe an optional city relationship, a saved draft and continued use of the active plan.
- [ ] **B2** `runtime/duavia/shape.py`, `runtime/duavia/shape_checks.py`, `runtime/duavia/mysql_catalog.py`. Confirm diagnostics for an ambiguous relationship, missing reverse index and cross-tenant join.
- [ ] **B3** `runtime/duavia/mysql_capture.py`, `runtime/duavia/mysql_migration.py`. Confirm both object views and their triggers exist, followed by an empty DDL difference on identical input.
- [ ] **B4** `runtime/duavia/mysql_capture.py`, `runtime/sql/schema.sql`. Observe two ordered images in one committed transaction, no image after rollback, and the final pre-delete projection.
- [ ] **B5** `runtime/duavia/mysql_capture.py`. Confirm that a reference rename produces one capture per affected root in the correct tenant and an absent optional reference preserves the root.
- [ ] **B6** `runtime/duavia/jobs.py`, `runtime/duavia/mysql_reads.py`, `runtime/duavia/api.py`, `runtime/sql/schema.sql`. Confirm a single manual Admin launch per scope, connection and object, no scheduled or external launch, GET access restricted to the connection's own authorized exports, recovery of the same batch and cursor, and one trace through CDC and delivery.

## Exchange and recovery

- [ ] **C1** `contracts/http.json`, `runtime/duavia/openapi.py`, `runtime/duavia/access.py`. Inspect an authenticated connection contract for its authorized methods, fields and opaque identifiers.
- [ ] **C2** `runtime/duavia/identities.py`, `runtime/duavia/api.py`. Observe independent mappings for equal external IDs and absence of access to another connection's statuses.
- [ ] **C3** `runtime/duavia/object_writes.py`, `runtime/duavia/mysql_dml.py`, `runtime/duavia/jobs.py`. Confirm atomic source changes, Inbox completion and Outbox writes, followed by conflict handling for stale preconditions.
- [ ] **C4** `runtime/duavia/inbox.py`, `runtime/duavia/object_writes.py`. Observe equivalent duplicate handling, conflicting key reuse and a relayed event returning without a repeated write.
- [ ] **C5** `runtime/duavia/capture.py`, `runtime/duavia/publication.py`, `runtime/sql/cdc.sql`. Confirm that replay after planning but before durable checkpointing preserves exactly one logical delivery per destination.
- [ ] **C6** `runtime/duavia/delivery.py`, `runtime/duavia/aws_channels.py`, `runtime/duavia/delivery_store.py`. Observe separate intermediate and final acknowledgments, ordered retries, stable delivery IDs and authorization revocation.

## Administration

- [ ] **D1** `runtime/duavia/admin.py`, `runtime/duavia/admin_session.py`, `runtime/duavia/admin_audit.py`. Confirm role enforcement on direct links and API requests, immediate session revocation and secret-free audit entries.
- [ ] **D2** `deploy/nginx.conf.template`, `admin/src/Console.tsx`, `runtime/duavia/web/index.php`. Observe the private HTTPS origin on a phone, live activity updates and preserved desktop preferences.
- [ ] **D3** `runtime/duavia/db.py`, `runtime/duavia/workers.py`, `runtime/duavia/capture.py`. Confirm durable pause, exclusive processing and a visible reconciliation requirement for a missing binlog segment.
- [ ] **D4** `runtime/duavia/admin_objects.py`, `runtime/duavia/mysql_migration.py`. Observe an approved remapping after source-column renaming, stable public naming and reconciled resumption.
- [ ] **D5** `docs/operations.md`, `deploy/cli/archive.py`, `runtime/duavia/install_schema.py`. Record a coordinated recovery, key handling, capacity response and removal of managed triggers with messages retained. Storage-key rotation requires an operator-managed re-encryption procedure.

## Distribution

- [ ] **E1** `locales/admin/`, `docs/{en,ro,de,fr,es,it}.json`. Confirm language parity, keyboard navigation, focus and narrow-screen operation in Admin, the website and guides.
- [ ] **E2** `docs/` and the separate website deployment. Confirm the Astro build consumes the public guides, locale routes work, and Cloudflare Workers ASSETS serves the public files independently of local administration.
- [ ] **E3** `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `LICENSE`, `NOTICE`, `contracts/` and `.github/workflows/image.yml`. Confirm anonymous access to the intended source revision and completed license inventories for its dependencies.
- [ ] **E4** `docs/distribution.md`, `deploy/cli/`, `deploy/compose.yaml`, `.github/workflows/image.yml`. Confirm an approved GHCR publication, matching revision and architecture digests, anonymous retrieval, CLI signature verification and installation without a local build.

## Availability and evidence

The intended public endpoints are [the repository](https://github.com/duavia/duavia-php) and [the documentation site](https://duavia.eu/). Publication of the application image and signed installer requires explicit maintainer approval and public registry access. A source change or workflow definition alone does not establish operational acceptance. Record the deployment identifier, observation date, environment and redacted evidence before marking any criterion complete.
