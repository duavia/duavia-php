# Installing and operating Duavia

## Select a host

Choose one independent API edition. [Duavia PHP](https://github.com/duavia/duavia-php) uses PHP-FPM, [Duavia Java](https://github.com/duavia/duavia-java) uses Spring Boot and [Duavia JS](https://github.com/duavia/duavia-js) uses Node.js. Only Duavia JS requires Node.js and npm. All three editions build the React Admin Center with the native esbuild executable.

Choose `--connector c`, `--connector go` or `--connector python` at installation. The worker follows the Outbox in Duavia’s own MySQL database even when the source database is separate. It processes committed transactions, selects destinations and fields, drives Inbox operations, handles retries and sends HTTPS requests, including SNS, SQS and Cloudflare Queues. The coordinator handles database access, permissions, projections, credentials and signing.

The C option compiles its own coordinator, worker, setup, standards and recovery tools. It requires neither Go nor Python for native or Docker builds, setup, operation or recovery. The Go option compiles the corresponding Go programs without Python. Both engines use native SaxonC-HE for Peppol validation. Both are available from the source checkout on Linux distributions that provide the required toolchain and libraries.

For a native C installation, run these commands from the edition checkout.

```sh
sh duavia doctor --native --connector c
sh duavia install --native --connector c
```

Use `--docker` for Docker or `--connector go` for Go. Before the first installation, `doctor` reads the Linux distribution information and checks the selected host dependencies. Both `install` and `upgrade` repeat the checks before changing the service. When a package is missing or outdated, the launcher lists the requirement and suggests a command for apt-get, DNF, YUM, apk, pacman or Zypper when available. Run the package command as an administrator, then repeat the original command. Other distributions can supply equivalent packages directly.

| Native build | Required tools and libraries |
| --- | --- |
| Common | Linux x86_64 or ARM64 with glibc, libstdc++ and zlib. Install Nginx, xmllint, curl, trusted CA certificates, tar, gzip, unzip, coreutils and a C compiler. The installer caches the browser packages, native esbuild and SaxonC-HE under the user’s cache directory. |
| PHP API | PHP-FPM 7.x or 8.x, PHP CLI and Composer. |
| Java API | JDK 17+ and Maven 3.6.3+ for Spring Boot. |
| JavaScript API | Node.js 22.13+, npm, a C++20 compiler and Node headers matching the runtime. |
| C | A compiler supporting GNU C11, Make, pkg-config and development packages for MariaDB Connector/C 3.3+, json-c 0.15+, zlib, Zstandard, libcurl, OpenSSL libcrypto, libarchive, libxml2, PCRE2 (8-bit), libpq, unixODBC, SQLite and GMP. Keep the matching shared libraries installed. |
| Go | Go 1.26 or newer and unixODBC development headers for the database drivers. |

Start with the [signed distribution](distribution.md). Publication of a ready-to-install package is a separate maintainer operation. Use the same verified CLI file and installation identity throughout the life of an installation.

On an existing installation, `sh duavia doctor` requests diagnostics from the local service. Keep the same installation directory and service account for maintenance.

| Mode | Host requirements |
| --- | --- |
| Both | Linux, a POSIX shell, curl, flock, OpenSSL with certificate SAN support, an interactive terminal, a private installation directory, port 8080 free on loopback and at least 1 GiB free before installation. Plan separate capacity for queues, backups and binlogs. |
| Docker | A reachable Docker engine with Compose v2 and Buildx, access to the build inputs and a private route to MySQL. The image build supplies its own compilers and development libraries. The service runs with an unprivileged UID. |
| Native | Install the common tools and the dependencies for your API and processing engine listed above. Only the Python option needs Python 3.11+, `venv` and `ensurepip`. |
| Native PHP | Enable JSON, OpenSSL and PDO MySQL. Use libmysqlclient 8.x from 8.0.4, or mysqlnd with PHP 7.4.4 and newer. Enable PDO ODBC for internal MySQL connections through a DSN. |
| Backup | For internal MySQL 8.x and 9.x, Docker uses an ephemeral MySQL 8.4 client. Native hosts need compatible `mysqldump` and `mysql` executables. For 4.x and 5.x the recovery program uses the configured database driver directly. Supply dedicated backup or restoration credentials. |

`duavia install` prefers a usable Docker deployment and otherwise selects native mode. Use `duavia install --native` on hosts with rootless Docker. An explicit `--docker` or `--native` selection fixes the mode for the installation. Use `sh duavia upgrade --connector go` or `sh duavia upgrade --connector c` to switch an existing installation to the compiled service. Keep the same installation directory, service identity and mode. Back up the database, state and master key before switching.

Root installations default to `/opt/duavia`. User installations default to `$XDG_DATA_HOME/duavia` or `~/.local/share/duavia`. `DUAVIA_DIR` selects a dedicated absolute path. Keep it short enough for local Unix sockets. Use a dedicated non-root service UID and GID through `DUAVIA_UID` and `DUAVIA_GID` on root-managed installations. Keep these environment variables consistent on subsequent commands. Protect the file `master` separately from the `state` directory. Losing that 32-byte key makes the saved configuration unreadable.

Native mode installs the selected binaries in the installation directory and uses a system or user systemd unit when the appropriate service manager is available. Otherwise it launches a detached process. For that mode, arrange startup through the host's supervisor and use `duavia resume` only when processing should resume. A user systemd service needs an active user manager after logout.

## Choose the application database

The entire graphical Admin Center can stay on the intranet. Use an internal DNS name with HTTPS, route the Admin host only inside the private network and configure the Admin CIDR. Give partners access only to the API host where needed. Nginx sends dynamic requests to PHP-FPM. PHP authenticates users and integrations and compiles object and REST mappings into JSON. Internal workers receive execution commands over a private Unix socket.

Each installation serves one application database. The shared option uses the Duavia MySQL database directly. To connect an independent source, select the driver on the source step and provide a dedicated account. Independent MySQL 4.x and 5.x sources and MySQL ODBC sources require a local binary log. For independent MySQL 8.x and 9.x over a direct connection, set `DUAVIA_MYSQL_BINLOG_DIR` to use local notifications.

| Independent source | Connection |
| --- | --- |
| MySQL 4.x and early 5.x | A unixODBC DSN with a driver matching the server protocol, character set and authentication. Run Duavia on the MySQL host and supply the local binary log directory. |
| MySQL 5.5.3 through 9.x, MariaDB | Host, port, database, user and password over verified TLS. |
| PostgreSQL 12+ | Verified TLS and the account's current schema. |
| SQLite 3.37+ | Absolute path to an existing file in the service filesystem. Grant access to its directory for journaling when enabling writes. |
| Oracle Database 12.2+ | TCPS listener, host, port, service name and user schema. With C, install the Oracle ODBC driver and register it in unixODBC under the exact name `Oracle`. |
| Microsoft SQL Server | A unixODBC DSN with a SQL Server driver and the account's default schema. |

For an independent SQL Server or legacy MySQL source, configure its source DSN for the service user. Keep this separate from the [internal storage DSN](#configure-legacy-mysql). For Oracle with C, the coordinator builds a TCPS connection descriptor using the host, port and service name. Configure Oracle client trust for the server certificate and enable access to the wallet or trust store for the service user. In Docker, supply the vendor driver and its configuration inside the service container. Mount any SQLite database directory at the configured path.

Independent sources use direct reads. On approval, Duavia records an initial projection in `ixl_source_rows` without publishing historical data. For PostgreSQL, SQL Server and Oracle, administrators can enable [native change capture](integrations.md). For independent sources without an event reader, the worker compares snapshots of mapped records five seconds after each pass. Changes between snapshots can merge or go unobserved. Size the database for the scan cost and stored projections.

Writes require a transactional source. Enable them during setup to include the `ixl_receipts` table in the source plan. The source transaction saves a receipt so a retry can finish an interrupted Inbox operation. Include receipts in coordinated backups. Grant the source account SELECT on mapped tables, the DML required by the approved operations and access to receipts. Nontransactional tables are read-only. Source and Duavia transactions commit separately. Confirm direct DML is appropriate before approving each writable object.

## Prepare Duavia storage

Use **MySQL 4.x, 5.x, 8.x or 9.x with InnoDB** for Duavia’s managed tables. Setup detects the internal server version, records `mysqlVersion` as an integer (for example, `50744` for 5.7.44) and saves the selected `legacyMysql` mode. Review the installation plan before applying it. MariaDB is available as an independent application source.

| Internal MySQL | Shared application tables | How Duavia processes its Outbox |
| --- | --- | --- |
| 4.x and 5.x | Local binlog notifications and a read of committed InnoDB rows | Reads committed, unplanned rows in `outbox_order`. Delivery planning and the `planned_at` marker commit together. |
| 8.x and 9.x | Generated views and transactional triggers | Reads committed events from the binary log. Setup reads `SHOW MASTER STATUS` on 8.0 and 8.1 and `SHOW BINARY LOG STATUS` from 8.2 onward. |

Keep the database port private. For direct connections, use TLS with a CA that validates the configured MySQL hostname. In Docker, `DUAVIA_NETWORK` selects an existing network. `host.docker.internal` resolves to the configured host gateway.

### Configure legacy MySQL

For **4.0 through 4.1.2**, install a unixODBC driver compatible with the server protocol and authentication. Set the MySQL server and its host to UTC because Duavia cannot set the session time zone on those versions. From 4.1.3, Duavia sets the session to UTC. Use ODBC on later 4.x or 5.x servers when their protocol, authentication or TLS requires a matching driver.

1. Register the driver in `odbcinst.ini` and a system DSN in `odbc.ini` with the host, port, database, character set and transport settings. **Leave credentials out of the DSN.** Each account supplies its own username and password. Use a private tunnel when the server cannot provide verified TLS.
2. Make the DSN available to PHP-FPM, the coordinator and the recovery account. With Docker, install the driver and register the same DSN name on the host and inside the service container. The compiled recovery helper runs on the host. Both registrations must reach the same database. Keep the driver, configuration and trust files available after upgrades.
3. Enter only the DSN name in **MySQL ODBC DSN** on the Duavia database step. Use 1 to 64 letters, digits, periods, underscores or hyphens. Enter the matching host, port and database separately. Leave the DSN blank for direct connections.

Shared legacy installations use [the legacy schema](../runtime/sql/legacy.sql). Enable binary logging on the application server. Point MySQL at a dedicated binlog directory. Give the Duavia service user read and directory traversal access, including for newly rotated files. Only mount that directory. Keep other database files outside it.

```sh
export DUAVIA_MYSQL_BINLOG_DIR=/var/log/mysql/binlog
sh duavia install --native --connector c
```

The same variable applies to Go and Python. With `--docker`, the installer mounts the directory read-only at `/run/duavia-binlog`. On native Linux the service reads the original directory. Use a local filesystem that delivers inotify events. Grant the CDC account access to `SHOW MASTER STATUS` for shared legacy tables. For a separate MySQL source with local capture, grant that permission to the source account instead.

Object approval saves the initial projection without publishing it. The coordinator watches binlog changes and rotation through Linux inotify. Each notification starts a read of the committed state without waiting for a scheduled scan. A burst of writes or changes during downtime can collapse into the latest visible state. For a separate event for each source change, use shared MySQL 8.x or 9.x with transactional triggers and row-based binlogging.

Duavia applies direct Inbox writes to shared InnoDB tables in the same transaction as the projection, identity and Outbox changes. Allow space for the projected data and scan workload. Keep local identifiers distinct within their first 480 encoded bytes because legacy indexes use that prefix. Legacy timestamps have second precision. Check that the selected character set can represent the data.

### Configure MySQL 8.x and 9.x

Enable row-based binary logging with full row images and a unique replication server ID. Use `ROW` and `FULL` where the server exposes the corresponding variables. Keep logs for longer than the longest expected outage plus recovery time. This also applies when the application source is independent.

Separate the MySQL identities and scope grants to the installation. The compiler checks the privileges required by each plan. An account used as a trigger definer must remain valid while the triggers run.

On servers exposing `log_bin_trust_function_creators`, enable it for trigger creation if the installation account lacks `SUPER`. The database administrator controls this setting.

### Assign database privileges

| Identity | Responsibilities |
| --- | --- |
| Install | Create technical tables, inspect definitions and source metadata, initialize projections and write migration journals. On 8.x and 9.x also grant `CREATE VIEW`, `SHOW VIEW`, `TRIGGER` and `DROP`. Supply credentials at setup and again for migrations. |
| Runtime | Read authorized source projections and their underlying tables, manage technical tables and queues, save offsets, and hold the installation lock. |
| DML | Execute only approved source writes, lock relevant rows, resolve identities, maintain context and causality, update Inbox and queue callbacks in the same transaction. |
| CDC | On 8.x and 9.x grant `REPLICATION CLIENT` and `REPLICATION SLAVE`. Reserve a replication ID distinct from the source and other consumers. For shared MySQL 4.x and 5.x, allow the CDC account to run `SHOW MASTER STATUS`. |

**Legacy setup checks** cover the following technical tables. The table names omit the `ixl_` prefix. Grant the installation account `CREATE` on the database and `SELECT`, `INSERT`, `DELETE` on `ixl_source_rows` for projection initialization, alongside its migration rights.

| Account | Privileges | Tables |
| --- | --- | --- |
| Runtime | `SELECT` | `scopes` |
| Runtime | `SELECT, INSERT, DELETE` | `connection_networks` |
| Runtime | `SELECT, INSERT` | `initial_exports` |
| Runtime | `SELECT, INSERT, UPDATE` | `cdc_offsets`, `inbox`, `outbox`, `business_routes`, `business_reviews` |
| Runtime | `SELECT, INSERT, UPDATE, DELETE` | `ip_limits`, `rest_mappings`, `connector_ids`, `reconciliations`, `reconciliation_rows`, `source_cdc` |
| Runtime | `UPDATE` | `identity_map` |
| Runtime and DML | `SELECT, INSERT, UPDATE` | `causality` |
| Runtime and DML | `SELECT, INSERT, UPDATE, DELETE` | `source_rows` |
| DML | `SELECT` | `business_routes` |
| DML | `SELECT, INSERT` | `business_reviews` |
| DML | `SELECT, UPDATE` | `inbox` |
| DML | `SELECT, INSERT, UPDATE` | `identity_map` |
| DML | `INSERT` | `outbox`, `deliveries` |

These are installation checks. Also grant Runtime the reads, writes and retention deletes needed by enabled features, including access to objects, identities, connections, sessions, exports, deliveries and audit records. For shared legacy data, Runtime reads the mapped tables. DML needs `SELECT` and the specific `INSERT`, `UPDATE` or `DELETE` rights for approved operations. Legacy mode requires no writes to `ixl_write_context`. Older servers can limit grant inspection. Confirm the grants with the database administrator.

Where table-level grants depend on creation of technical objects, the administrator can supply those grants after the initial DDL and resume installation. Duavia never grants privileges automatically. Coordinate direct source writes and application rules with the monolith owner before approving changes.

## Complete setup

1. Run `duavia install`. Compare the TLS fingerprint with the local terminal and open `https://localhost:8080/setup`. Enter the one-time token within 15 minutes. An incomplete installation can issue a replacement by running the same command again.
2. Enter distinct HTTPS origins for administration and integration traffic. Supply the certificate chain and matching private key for the administration host. Specify the database, connection settings, four distinct MySQL identities and a CDC server ID. Setup requests all four identities and the ID even when legacy capture leaves CDC credentials unused.
3. Review the proposed DDL and resolve every conflict. Apply it in the browser or use `duavia plan` and `duavia apply` while the initial setup session remains available. The process retains migration credentials only during that session. After a restart, submit them again.
4. Configure the external TLS reverse proxy using [the routing template](../deploy/nginx.conf.template). Supply the two DNS hosts, API certificate and key, installation directory and permitted administration CIDR. Substitute only the template variables prefixed `DUAVIA_` so Nginx variables remain intact. Allow only `/api/` at the integration host and `/admin` and its resources at the private administration host. Keep `/setup` and CLI requests local. Disable buffering for the event stream.
5. Open `/admin` at the configured origin. Enter the enrollment authorization there and register a passkey. If it expires before the first account is registered, repeat `duavia install` in the same private directory to replace it. Store the recovery key offline and enroll a second administrator. Finish with `duavia status`. Check exclusivity, CDC state and the reported database.

## Define the first exchange

The **Admin** governs scopes, connections, permissions, credentials and DDL approval. A **Designer** maps objects, relationships and identifiers. An **Operator** handles processing, deliveries, pause and recovery. An **Auditor** has read access to authorized history. Check the active scope before every change.

In Object Designer, pick a root with a stable unique key. For tenant data, include the tenant column in every relevant relationship. Define referenced objects before exposing their mapped identifiers. A collection with an independent identity needs its own object. Owned extension tables need a unique one-to-one foreign key back to the root. Automatic cascading changes cannot be captured reliably by MySQL row triggers.

Save the draft, inspect its public fields, SQL and propagation cost, then have the Admin approve the plan while source writes are quiescent. Configure each destination separately. Choose direct HTTPS, Amazon SNS, Amazon SQS or SNS feeding SQS. Both SQS routes forward messages to an HTTPS endpoint. A successful SNS-only publish confirms transport to the topic. Reading, exporting, writing and automatic publication each need explicit grants.

Only an Admin can start the initial export manually in Admin Center. Select the data scope, connection and object. Check the authorized fields and destination before starting. Each combination allows one initial export. Duavia never schedules exports, and an external integration can only [read its own authorized batches](../contracts/README.md#read-the-initial-export) using GET.

Duavia captures up to 500 records per transaction and saves the cursor with the records. After an interruption, resolve the cause and resume processing. Capture continues under the original `batch_id` at the last committed cursor. Check delivery counts separately after capture completes. The selected capture mode supplies subsequent changes.

### Use Cloudflare Queues

Select **Cloudflare Queues** on a connection. Enter the account ID and a token with Queues Edit. For inbound events, configure the input queue ID and enable an [HTTP pull consumer](https://developers.cloudflare.com/queues/configuration/pull-consumers/). Duavia acknowledges a JSON event after durable Inbox acceptance. Use a separate output queue ID for [direct publication](https://developers.cloudflare.com/queues/examples/publish-to-a-queue-via-http/). To forward output to an HTTPS destination, enable HTTP pull on that queue as well and enter the destination. REST mappings apply at the final HTTPS step. Configure retry and dead-letter policies on Cloudflare. Deduplicate messages by event ID.

### Map an external REST API

1. As an Admin, open the connection in the correct scope and select **REST API**. Add one mapping per active object, direction and operation. Grant the relevant operations, fields and record filters separately.
2. Select a format for each direction. For a generic mapping, paste JSON or XML to extract names in the browser, or enter paths directly. MessagePack uses explicit paths. Generic XML needs a root name. For a standard, choose a [document or field profile](../contracts/README.md#industry-formats) and drag the fields into place. A full document needs a text column large enough for the entire message.
3. Give the sender its connection bearer credential and the displayed inbound POST route. For outbound delivery, save the recipient’s bearer credential, HTTPS base URL, method and relative path. Include `{id}` as a whole segment when the recipient expects the connection’s external identifier.
4. Configure every outbound operation the recipient needs, including `export` before an initial sync. Once an object has an outbound mapping on this connection, Duavia skips unmapped operations for that object. Resolve pending deliveries before editing a route or mapping. A changed destination or mapping blocks replay of the saved delivery.

Duavia handles [supported document shapes and methods](../contracts/README.md#visual-rest-mapping) internally. SNS and SQS keep the standard JSON event. On routes through SQS the worker maps the final HTTPS request. An SNS-only route publishes the original event.

## Recover operations

- **Partial DDL**. Keep the affected object and external source writes suspended. Inspect the last step in `ixl_ddl_steps`. Preserve both the last applied definition and the requested definition. Restore the original schema from the coordinated backup if the desired change cannot be completed. For a compatible retry, regenerate the plan and apply only pending steps. Never mark a failed step as complete manually.
- **Source migration**. Stop affected writers, save the last processed position and pause the object. Refresh schema metadata, update the mapping while retaining public names, and approve the revised plan. Reconcile all writes during the interruption before allowing delivery.
- **Delivery failure**. Trace the correlation ID across Inbox, Outbox and delivery attempts. Check the destination, current permissions and last HTTP outcome. Replay the original delivery or record a reason for abandonment. A destination must tolerate retries of an already accepted message.
- **Binlog interruption**. Retain the current offsets and schema history together. If the required binlog is missing, restore the necessary logs and reconcile source effects and outstanding captures. Verify the source UUID and recorded position before using the Operator reconciliation action and `duavia resume`. The current source view cannot reconstruct past deletions.
- **Legacy interruption**. Compare the restored application data with `ixl_source_rows`, pending Outbox events and acknowledged deliveries. The `outbox` checkpoint marks direct planning. Duavia resumes from rows with `planned_at IS NULL`. Reconcile missed changes with the source owner before resuming.
- **Capacity**. Investigate the 80% warning. At 90% stop new exports, clear authorized backlogs, increase capacity or coordinate a halt to source writes. Preserve unconfirmed messages and installed triggers.

## Backup, restore and rotation

From the source checkout, use `sh duavia backup`, `sh duavia restore <backup-directory>` and `sh duavia rotate-key`. The launcher selects the installed connector’s recovery program. Docker recovery reads the helper and SQL definitions from the installed image. Keep the image available locally and allow space for a private copy of the SQL dump during restore. The archive covers Duavia’s managed tables and protected files. Preserve the master key and any independent source receipts separately.

On MySQL 4.x and 5.x, the recovery program reads an InnoDB snapshot through the configured driver and writes one SQL insert per row to `tables.sql`. Restore creates missing managed tables from the matching legacy schema, clears managed rows in reverse dependency order and reloads the snapshot in a transaction. The restore account needs `CREATE`, `DELETE` and `INSERT` on the managed tables. Keep the original DSN and driver available for recovery. On MySQL 8.x and 9.x, recovery uses `mysqldump` and `mysql`.

Coordinate a consistent backup of the application database before using `duavia backup`. Quiesce source writers and administrative changes. Supply the matching database target, backup credentials and CA when prompted. The CLI pauses processing, captures the managed tables in one MySQL snapshot, copies the protected configuration and certificates, and records the installation schema and file authentication values. Treat the entire backup directory as confidential. Put it in encrypted offline storage with separate key custody. Save the original CLI and exact runtime distribution alongside the recovery record.

Restore the coordinated application snapshot and the original master key first. With the installation running locally and all source writers stopped, execute `duavia restore <backup-directory>`. The CLI checks the backup, key, schema, host and database before replacing the managed tables. Restore stays paused. Review the saved source definitions, restored sessions, external aliases, deduplication, checkpoint and deliveries already accepted by recipients. Revoke stale sessions. Reconcile before resuming.

Rotate integration credentials by issuing the replacement for the same connection, switching the peer and revoking the old credential. Preserve the connection identity and mappings.

### Rotate the storage key

Use the matching CLI and installed runtime on the original host. Both native and Docker installations use the same commands. Schedule downtime for the whole installation. Keep MySQL available and on the same primary, with durable commits and space for binary logs. Block external API requests, administrator changes and source writes. Stop other instances and suspend any external supervisor that could restart Duavia. Drain work in progress.

1. Run `duavia pause` and `duavia status`. Confirm that processing is paused, the database is reachable and the instance holds exclusive access. Leave processing paused.
2. Coordinate the monolith snapshot and run `duavia backup`. Store the backup and a matching copy of the private state files offline. Keep the current 32-byte `master` under separate protected custody. Record which key belongs to each backup. Never paste key bytes into a terminal or a ticket.
3. Run `duavia rotate-key` and type `rotate-key` to confirm. The CLI stops the service and disables its managed restart during the change. The offline worker takes the same MySQL lock as the service and checks the source UUID. It authenticates existing values, revokes all administrator sessions, re-encrypts credentials in batches of 100 and verifies saved values. It also re-encrypts the configuration, metadata, installation records, pending enrollment, plans and reviews. AES-256-GCM authenticates the key identifier on new values. The previous unlabelled format remains readable with its original key.
4. The CLI switches `master` only after successful readback and restarts the service paused. Docker recreates the container to mount the new key. Check `duavia status`, sign in again and check the `rotate-key` audit entry in the default scope. Restart paginated requests that held encrypted cursors. The operation preserves API credentials, passkeys, recovery verifiers, TLS files, queue state and mappings.
5. Protect a copy of the new key separately and take a fresh backup. Retain each earlier key until every dependent backup has expired or been replaced. Reconcile outstanding work, then run `duavia resume` and restore traffic and supervision.

If interrupted with `rotation` present in the installation directory, protect it like `master`. It holds the pending key. Keep both files in place and the deployment isolated. Repair storage, connectivity or lock ownership and repeat `duavia rotate-key`. The worker authenticates both already converted and outstanding values. The CLI blocks other operations until the switch completes. Never start a second worker manually or exchange just one key file. If either key or the encrypted data is lost, recover the coordinated pre-rotation snapshot, original private state and corresponding key together on an isolated installation, then reconcile before resuming.

### Upgrade or remove an installation

For an upgrade, verify the new installer first. Keep the old distribution and recovery material. For a native C installation run `sh duavia upgrade --native --connector c`. This checks dependencies before stopping the service. Review migration SQL with `sh duavia plan` and confirm it with `sh duavia apply`. Moving between legacy storage and the trigger-based schema requires a separate migration. A routine upgrade preserves the storage mode. On failure keep processing paused and restore the matching package, source schema, configuration and queues as a unit.

For removal, stop source writes and capture a final backup. `duavia uninstall` asks for confirmation and migration credentials. The process removes verified Duavia triggers and stops the service. Source tables, queues, local state and the independent master key remain. Resolve any partial removal before resuming source writes.
