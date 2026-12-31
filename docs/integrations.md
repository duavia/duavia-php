# Partner integrations

## Upgrade an installation

Install the matching edition and shared core together. Pause processing and review the migration plan before applying it with the installer credentials. Existing installations need ALTER on ixl_permissions for the nullable masks column. The plan also creates the business routes, approval queue, connector identifiers, reconciliation state and native capture checkpoint tables. Use an installer with CREATE and REFERENCES on the database. The runtime account needs read and write access to the new tables, and the DML account needs SELECT on ixl_business_routes and SELECT and INSERT on ixl_business_reviews. Apply the migration and resume processing. Keep the installation key unchanged during the upgrade.

## Connect two Duavia instances

**[Duavia Network](https://github.com/duavia/duavia-network)** connects two installations over WebRTC. Invite a partner from Admin Center, review the field mappings and choose Direct Only, Automatic or Relay Only. The optional [peer installer](https://github.com/duavia/duavia-network/blob/main/installation.md) supports native Linux and Docker.

Use the default scope and a separate Network connection for each partner. Grant read and outbound access including the public identifier on the sender. Grant the corresponding create, update or delete operation on the receiver. Apply record filters as usual. Each administrator reviews the inbound mapping for their own installation. The Network simulator previews field selection before approval. The engines perform record checks and process the resulting Inbox entries.

Both peers need the same [WSS coordinator](https://github.com/duavia/duavia-network/blob/main/servers.md) for signaling. Established direct channels continue during a coordinator outage. The connection status updates through SSE. Inspect the existing Inbox, Outbox and Deliveries screens for processing outcomes.

## Configure an exchange

1. Open Objects and map a public object. Use Schema impact to check dependencies before changing a column or table.
2. Select the connection and grant only the fields and operations the partner needs. Apply a record filter to limit the rows. A read grant can redact a field entirely or retain its last characters. Masked fields cannot be used for sorting.
3. In the REST mapping, select a [connector](../runtime/duavia/connectors/README.md) or configure the partner path and method. Configure formulas, concatenation, conditional values, currency conversion with an explicit rate, date formatting or list conversion in the field editor.
4. Use Integration simulator to review a read or a write. Supply the external identifier and expected values when required. The simulation checks the policy and conflict conditions without submitting a command. An external business handler can impose further conditions at execution.
5. Under Data reconciliation, choose the object, connection and partner path. The authenticated endpoint must return a JSON object with an items array, each item identified by id, and next_cursor for pagination. The comparison runs in the background. Review the proposed corrections before changing either system. Live pages can change during a scan.

## Route writes through application logic

Select a method for each object and operation under Business logic. Existing operations use SQL by default. Manual approval holds an Inbox command until a scoped administrator approves or rejects it. A stored procedure receives the document as IN text and returns a local key as OUT text. Grant EXECUTE only for the selected procedure. A Python entry point in the duavia.business group receives the connection and document and returns the local identifier on creation. Let Duavia commit the transaction.

An internal REST handler receives an HTTPS POST with a bearer credential, Idempotency-Key and IXL-Correlation-Id. It must enforce the record filter and expected values in the same transaction as the change and retain the result by request_id across retries. The request contains scope_id, connection_id, object_key, operation, external_id, local_key, data, expected, record_filter, request_id, correlation_id and root_event_id. Return JSON with local_id on creation and HTTP 200 or 204 on update or delete. For a separate local MySQL session, set ixl_write_context for its connection ID with the supplied scope, origin connection, correlation and root event identifiers and delete that context before committing.

## Partner access

Open `/api/portal/` on the API origin and supply the partner bearer token. The portal uses the connection's live OpenAPI document, delivery history, sandbox and scenario checks. Generate a [client](https://github.com/duavia/duavia-sdk) for PHP, Python, JavaScript, Java or C# from the same contract. Regenerate after permissions change.

Connect an MCP host to `/api/mcp` with that bearer token or install the [stdio bridge](https://github.com/duavia/duavia-mcp). To allow an agent to look up unpaid invoices without changing them, grant read access only and limit the permitted rows and fields. Each call is authorized again by the server.

For an AI-assisted plan, open Objects, create an object and choose the partner API option in the assistant. Select the provider and model, supply the partner documentation and describe the synchronization you want. Review the proposed objects, mappings, transformations, permissions, operations and simulation results before approval. Documentation is sent to the configured provider. Remove credentials before upload. Ollama and vLLM can use a private model endpoint reachable from the worker.

## Independent change sources

Use Native CDC in the default scope after preparing the database. PostgreSQL needs a dedicated pgoutput logical replication slot and a publication covering the mapped tables. SQL Server needs CDC enabled on each tracked table. Oracle needs Flashback Versions Query privileges, access to DBMS_FLASHBACK and sufficient undo retention.

The worker updates the projection and checkpoint together. Multiple changes to a key in one batch can produce a single net event. Disabling capture leaves the PostgreSQL slot in place. Monitor retained WAL, SQL Server history and Oracle undo independently. If history expires, reconcile the current state before resuming. Intermediate states may no longer be recoverable.
