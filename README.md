<p align="center">
  <a href="https://duavia.eu/en/"><img width="100%" src="https://raw.githubusercontent.com/duavia/.github/main/profile/duavia.svg" alt="Duavia · Information Exchange Layer. Define Once. Exchange both ways."></a>
</p>

<p align="center">
  <strong><a href="https://duavia.eu/en/#demo">Try the live demo</a></strong> &nbsp; · &nbsp;
  <a href="https://duavia.eu/en/how-it-works/">How it works</a> &nbsp; · &nbsp;
  <a href="#installation">Install</a> &nbsp; · &nbsp;
  <a href="https://github.com/duavia/duavia-js">JavaScript edition</a> &nbsp; · &nbsp;
  <a href="https://github.com/duavia/duavia-java">Java edition</a> &nbsp; · &nbsp;
  <a href="contracts/README.md">API contracts</a> &nbsp; · &nbsp;
  <a href="https://duavia.eu/en/compatibility/">Compatibility</a>
</p>

**Duavia PHP lets you build a REST API for an existing database.** This open-source Information eXchange Layer (IXL) maps columns from multiple tables to one API object. Choose which fields each partner can read or update. Each connection gets its own OpenAPI contract and external identifiers.

**[Duavia Network](https://github.com/duavia/duavia-network)** connects two installations over WebRTC. Invite a partner from Admin Center, review the field mappings and choose Direct Only, Automatic or Relay Only. The optional [peer installer](https://github.com/duavia/duavia-network/blob/main/installation.md) supports native Linux and Docker.

**Make any legacy application API-ready and AI-ready. Without rewriting it.**

**Admin Center can stay entirely on your intranet.** Partners only need access to the integration endpoints you choose to expose. See the [integration guide](docs/integrations.md) for the partner portal, MCP, business logic, native capture, simulation and data reconciliation.

[Shared core](https://github.com/duavia/duavia-core) · [MCP](https://github.com/duavia/duavia-mcp) · [Docker examples](https://github.com/duavia/duavia-examples) · [Connectors](https://github.com/duavia/duavia-connectors) · [Benchmarks](https://github.com/duavia/duavia-benchmarks) · [SDKs](https://github.com/duavia/duavia-sdk)

[![Duavia Admin Center showing capture lag, inbound and outbound traffic, and individual events with sample data](docs/admin-center.webp)](https://duavia.eu/en/#gallery)

<p align="center">
  <sub>Admin Center with sample data &nbsp; · &nbsp; <a href="https://duavia.eu/en/#gallery-objects">Objects</a> &nbsp; · &nbsp; <a href="https://duavia.eu/en/#gallery-permissions">Permissions</a> &nbsp; · &nbsp; <a href="https://duavia.eu/en/#gallery-deliveries">Deliveries</a> &nbsp; · &nbsp; <a href="https://duavia.eu/en/#gallery-audit">Audit log</a></sub>
</p>

## One city, four identifiers

An ERP calls Cluj-Napoca `1042`. A CRM calls it `Cluj`. A portal uses `Cluj Napoca` and a mobile app uses `ClujNapoca`. [Duavia maps all four](https://duavia.eu/en/#identities) to the same local record. Each system keeps its own identifier.

In **Object Designer**, a customer object can draw from two tables. A partner can move a customer to a different city while the shared city name stays read-only.

| Public field | Source | Partner access |
| :--- | :--- | :--- |
| `id` | `customers.id` | Read the partner’s external identifier |
| `name` | `customers.name` | Read and update |
| `cityId` | `customers.city_id` | Read and change the reference using the partner’s city identifier |
| `cityName` | `cities.name` | Read through the relationship |

The table names are illustrative. Duavia installs without sample records or an industry-specific schema.

[Try the three-field demo](https://duavia.eu/en/#demo) to see a change travel from the monolith to an external app and back. The demo is public. Use fictional data.

## How data moves

**Inbound** · A partner submits a change with an `Idempotency-Key`. Duavia records it in the Inbox and returns `202 Accepted`. A worker resolves external identifiers, checks permissions and prior values, then applies the permitted changes. Follow the `Location` header for the final outcome or configure a callback.

**Outbound** · Duavia records changes in the Outbox, applies the recipient’s field and record permissions, and tracks delivery attempts. Send directly over HTTPS or use Amazon SNS, Amazon SQS, SNS feeding SQS, or Cloudflare Queues. Queues carry Duavia JSON events. When delivery ends at an HTTPS API, Duavia applies the partner’s mapping on the final hop.

**Initial sync** · Only an administrator can start the initial export, once per scope, connection and object. After an interruption, Duavia resumes the same batch from its saved cursor. Partners can [read their own authorized exports](contracts/README.md#read-the-initial-export) over GET. Exports cannot be scheduled.

### Connect a partner

Fetch `GET /api/openapi.json` with the connection’s bearer token to see its authorized operations and fields. In the [visual REST editor](contracts/README.md#visual-rest-mapping), map a field such as `name` to `profile.displayName` for each direction and operation. Duavia handles JSON, XML and MessagePack mappings internally. Access still depends on the connection’s grants.

[Industry formats](contracts/README.md#industry-formats) include selected field profiles and document validators for HL7 FHIR, ISO 20022, GS1 EPCIS, OneRoster and Peppol. Admin also includes 18 Duavia insurance profiles. Licensed ACORD NGDS mappings use a JSON Schema supplied by the operator.

## Choose a capture mode

Duavia stores its own state in **MySQL 4.x, 5.x, 8.x or 9.x with InnoDB**. Setup detects the version and selects a capture mode. The monolith can share this database or use an independent source.

| Mode | How changes are captured |
| :--- | :--- |
| **Shared MySQL 8.x or 9.x** | Approve the generated views and triggers. A trigger records an Outbox event in the same transaction as the source write. The worker follows committed events in the binary log. Enable row logging and full row images (`ROW`, `FULL`). |
| **Shared MySQL 4.x or 5.x** | [Enable the local binary log](docs/operations.md#configure-legacy-mysql) and set `DUAVIA_MYSQL_BINLOG_DIR` during installation. A Linux file notification wakes the selected coordinator to read committed data immediately. Rapid writes can merge before the read completes. |
| **Independent source** | MySQL 4.x and 5.x require a local binlog. MySQL 8.x and 9.x can use local notifications. PostgreSQL, SQL Server and Oracle offer [native capture](docs/integrations.md). Sources without event capture use periodic snapshot comparison. |

For internal MySQL 4.0 through 4.1.2, configure a credential-free unixODBC DSN and run the database in UTC. With Docker, make the driver and DSN available both on the host and in the service container. See [storage, accounts and recovery](docs/operations.md#prepare-duavia-storage) before installation.

Independent sources include MySQL 5.5.3 through 9.x, MariaDB, PostgreSQL 12+, SQLite 3.37+ and Oracle Database 12.2+ over TCPS. SQL Server, MySQL 4.x and early MySQL 5.x use ODBC. The C service also uses the [Oracle ODBC driver](docs/operations.md#choose-the-application-database).

> [!IMPORTANT]
> Before enabling writes, confirm that direct database changes preserve the monolith’s business rules and required side effects. Leave writes disabled where those rules depend on application code.

## Installation

[Duavia PHP](https://github.com/duavia/duavia-php) serves the API with PHP-FPM and requires no Java, Node.js or npm. The [JavaScript](https://github.com/duavia/duavia-js) and [Java with Spring Boot](https://github.com/duavia/duavia-java) editions run independently. All three use native esbuild to compile the React Admin Center in English, Romanian, German, French, Spanish and Italian.

Choose **C** to compile the coordinator, worker, setup and recovery tools in C. This path requires neither Go nor Python at build time or during operation. **Go** builds the corresponding Go programs without Python. Both choices work on Linux with [native dependencies](docs/operations.md#select-a-host) or Docker Compose v2 and Buildx.

```sh
sh duavia doctor --native --connector c
sh duavia install --native --connector c
```

The installer checks dependencies before installation and upgrades. If any are missing, install the suggested packages and repeat the command. For Docker, use `sh duavia install --docker --connector c`. Substitute `--connector go` to choose Go. Python remains available through the [packaged installer](docs/distribution.md).

1. Open `https://localhost:8080/setup` locally. Compare the certificate fingerprint with the terminal and enter the single-use token.
2. Configure the private database, source and HTTPS origins. Review the proposed SQL before applying it.
3. Enroll the first administrator at `/admin`, define an object and grant a connection access. Historical data stays in place until an administrator starts an export.

## Inside the repository

Nginx serves HTTPS. PHP-FPM 7.x or 8.x handles the HTTP API, authentication and Admin requests. PHP compiles object definitions and REST mappings into JSON execution plans. The internal service communicates with PHP through a private Unix socket. It passes execution plans to the chosen worker for capture, processing, retries and delivery. The public website runs independently.

| Path | What you’ll find |
| :--- | :--- |
| [admin/](admin/) · [locales/](locales/) | React and TypeScript Admin Center and six translations |
| [runtime/duavia/web/](runtime/duavia/web/) | PHP API, authentication, server-sent events and mapping editors |
| [connector/c/](connector/c/) · [connector/go/](connector/go/) | C and Go workers |
| [runtime/c/](runtime/c/) · [runtime/native/](runtime/native/) | C and Go coordinators, setup and recovery tools |
| [runtime/duavia/](runtime/duavia/) · [runtime/sql/](runtime/sql/) | Optional Python service and migration SQL |
| [contracts/](contracts/) | OpenAPI components, request examples and message formats |
| [deploy/](deploy/) · [workflows](.github/workflows/) | Linux installer, container packaging and signed distribution |
| [docs/](docs/) | Localized guides, [operations and recovery](docs/operations.md) and [acceptance record](docs/acceptance.md) |

[Contributing](CONTRIBUTING.md) · [Code of conduct](CODE_OF_CONDUCT.md) · [Security reporting](SECURITY.md) · [Apache 2.0](LICENSE) · [Notices](NOTICE)

---

<p align="center">
  <a href="https://duavia.eu/en/">English</a> &nbsp; · &nbsp;
  <a href="https://duavia.eu/ro/">Română</a> &nbsp; · &nbsp;
  <a href="https://duavia.eu/de/">Deutsch</a> &nbsp; · &nbsp;
  <a href="https://duavia.eu/fr/">Français</a> &nbsp; · &nbsp;
  <a href="https://duavia.eu/it/">Italiano</a> &nbsp; · &nbsp;
  <a href="https://duavia.eu/es/">Español</a>
</p>
