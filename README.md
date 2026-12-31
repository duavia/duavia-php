# Duavia

**Define Once. Exchange both ways.**

Duavia is an open source Information eXchange Layer (IXL) for monolithic applications. Define a public object in a visual editor, map its fields to an existing MySQL schema, and decide which operations each external connection can perform.

A customer record can expose the name of its city. An integration can change the customer's city reference while the shared city name stays read-only. This is a contract illustration. Duavia installs without industry-specific tables or sample data.

[Website](https://duavia.eu/) · [Installation](docs/operations.md) · [API](contracts/README.md) · [Distribution](docs/distribution.md) · [Acceptance record](docs/acceptance.md)

## Architecture

An installation serves one monolith and its existing MySQL 8.4 InnoDB database. The Object Designer produces a reviewable plan for source views, event views and triggers. An Admin approves it. Object changes take effect through the installed plan. Each connection has its own field grants and external identifiers.

- **Visual REST mapping**. An Admin links public fields to paths in a partner’s JSON, XML or MessagePack document for each direction and operation. Duavia handles [supported requests and deliveries](contracts/README.md#visual-rest-mapping) internally, without a separate adapter. The connection’s permissions still apply.
- **Initial synchronization**. Only an Admin can manually start the initial export, once per scope, connection and object. An interruption resumes the same batch from its saved cursor. External integrations can read only their own exports over GET. Exports cannot be scheduled.
- **Outbound**. A trigger records an immutable event projection with the source write. The Python CDC reader follows committed row events in the binary log. Choose direct HTTPS, Amazon SNS, Amazon SQS or SNS feeding SQS. AWS carries JSON events. Both outbound SQS routes apply the configured mapping at final HTTPS delivery.
- **Inbound**. An authenticated request enters the durable Inbox. HTTP 202 acknowledges receipt. A worker resolves external identifiers, checks preconditions and commits the permitted source changes, triggered events and final request state together. Poll the returned status location or use a callback.
- **Administration**. Nginx serves the local HTTPS entry point. React and TypeScript provide the editor and operational views. PHP-FPM uses PDO and server-sent events for dashboard updates. The internal Python service runs behind a Unix socket.

The public documentation site is independent of every installation. It has no role in authentication, data exchange or processing.

## Installation

The CLI targets Linux. It detects the host, uses Docker Compose v2 on supported hosts or installs a native Python environment. MySQL must have row-based binary logging with full row images. Reserve a unique replication identifier and separate MySQL identities for installation, runtime, writes and CDC.

The public image and signed installer require an approved publication. See [distribution and signature verification](docs/distribution.md) for the workflow, package contents and publication status. After retrieving and verifying the CLI, run these commands on the installation host.

```sh
duavia doctor
duavia install
```

Open `https://localhost:8080/setup` locally. Compare the certificate fingerprint, enter the short-lived token, configure the private database and HTTPS origins, and inspect the proposed SQL. Apply the plan once and enroll the first administrator at the configured `/admin` origin. No historical export runs automatically.

Before opening a write operation, confirm that direct DML preserves the monolith's business rules and required side effects. Keep incompatible operations disabled. See [operations and recovery](docs/operations.md) before applying changes to a live schema.

## Source layout

| Path | Contents |
| --- | --- |
| [runtime](runtime/) | Python exchange service, MySQL compiler, CDC, HTTP interfaces, PHP dashboard and migration SQL |
| [admin](admin/) | Local React and TypeScript application |
| [deploy](deploy/) | Installer, Compose, container build and HTTPS routing template |
| [contracts](contracts/) | Shared contract components and protocol guide |
| [docs](docs/) | Localized guides, deployment, distribution and acceptance record |
| [locales](locales/) | Admin translations for English, Romanian, German, French, Spanish and Italian |
| [.github/workflows](.github/workflows/) | Packaging, licensing inventory and authorized publication |

The website is maintained separately. It consumes the localized guides in this repository. See [contributing](CONTRIBUTING.md) and [security reporting](SECURITY.md). Duavia source is distributed under [Apache-2.0](LICENSE).
