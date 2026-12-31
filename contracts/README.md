# IXL HTTP contracts

The runtime loads [http.json](http.json) as the common OpenAPI components. `runtime/duavia/openapi.py` combines these components with the active definitions and connection permissions. Fetch `GET /api/openapi.json` over HTTPS with the connection bearer credential. Store the result per connection and refresh it when operations, fields or access change.

The generated paths are relative to `/api`. A list response contains `items` and `next_cursor`. Send an opaque cursor back with the original sort and filter parameters. Supply filter and sort values as URL-encoded JSON. Decimal values are strings with a decimal point and the declared scale. Dates use the calendar date format. Date-times include the UTC offset.

## Writes and preconditions

For each new command, allocate a unique `Idempotency-Key`. Reuse it for retries of that command. Changed content under the same key returns HTTP 409. A durable HTTP 202 response carries a status URL in `Location` and a polling delay in `Retry-After`. The final outcome appears on the status resource or the configured callback.

An update supplies only the changed fields under `data`. An explicit null clears a nullable column. Include prior values under `expected` for fields listed in the expected schema's required set. A property listed under `x-required-on-change` needs the previous value whenever it changes. For DELETE, send the UTF-8 encoded precondition object as unpadded Base64url in `IXL-Expected`.

## Visual REST mapping

In the connection’s **REST API** editor, an Admin maps Duavia fields to external paths separately for each direction and operation. Duavia performs these transformations internally. Permissions and record filters still apply. The mapping itself grants no access.

Use one uncompressed document of up to 1 MiB per mapped request. For generic formats, paths such as `profile.displayName` address nested objects with scalar leaves. Each path is unique, has at most 16 segments and 512 characters, and cannot also be a parent of another mapped path. Generic mappings exclude arrays and duplicate keys.

| Content-Type | Document |
| --- | --- |
| `application/json` | UTF-8 object with named fields. |
| `application/xml` | One configured root, excluded from field paths. Use distinct child names up to 96 characters, no mixed content, DTDs or custom entities. The only supported attribute is `xsi:nil="true"` on an empty element. |
| `application/msgpack` | Binary MessagePack map with string keys, up to 4,096 entries per inbound map. Arbitrary binary files and extension types are unsupported. |

### Industry formats

Select the message format independently for each direction. A field profile converts the mapped values to and from the standard structure. It rejects unsupported repetitions. A full document preserves the complete UTF-8 message in one text field, including arrays and repeated elements. Grant access to that field only when the connection can access the entire document. On inbound updates and deletions map `documentId` to `id`. These operations need an individual document with an identifier. A create can omit that mapping.

| Family | Document validation | Field profiles |
| --- | --- | --- |
| [HL7 FHIR R4](https://hl7.org/fhir/R4/downloads.html) | JSON Schema or XML Schema for R4 resources. Use `application/fhir+json` or `application/fhir+xml`. | Patient, Practitioner, Organization in JSON |
| [ISO 20022](https://www.iso20022.org/iso-20022-message-definitions) | XML namespace selects an XSD from the [bundled catalogue](https://github.com/tatenadev/iso20022/tree/840843417e5746c1f5b15f023044870bc3e650a8/xsd). | One EUR transfer in pain.001.001.09 |
| [GS1 EPCIS 2.0](https://ref.gs1.org/standards/epcis/2.0.0/artefacts) | JSON-LD events and documents, XML schemas for EPCISDocument, EPCISQueryDocument and EPCISMasterDataDocument. | ObjectEvent on its own or inside EPCISDocument |
| [OneRoster 1.2](https://www.imsglobal.org/spec/oneroster/v1p2) | JSON payloads in the Rostering, Gradebook and Resource REST bindings. | Org, Course, User |
| [Peppol BIS Billing 3](https://docs.peppol.eu/poacc/billing/3.0/) | UBL 2.1 Invoice and CreditNote XML, CEN and Peppol Schematron rules. Fatal violations block delivery. | One invoice line with standard VAT, EUR or RON |

Admin includes 18 official Duavia JSON profiles for policies, claims, parties and underwriting submissions. Each profile validates messages locally against its bundled schema.

For a licensed [ACORD NGDS](https://www.acord.org/standards-architecture/acord-data-standards/next-generation-digital-standards) mapping, upload the applicable self-contained JSON Schema from your package, up to 512 KiB. Duavia stores it with the mapping. It validates complete JSON messages locally, without fetching external references. Map arrays as JSON text. The package is not distributed with Duavia.

The IXL option uses the Duavia JSON event with the object's public names, a fixed `id`, event identifiers and `expected` inside the envelope. It uses the bearer-authenticated mapped endpoint. External Insurance eXchange Layer specifications are not bundled.

These checks cover message formats. They do not certify a deployment, provide a Peppol access point, check bank-specific rules or implement the full remote service APIs.

### Receive a mapped document

Send `POST /api/mapped/{object_key}/{operation}` over HTTPS with the connection bearer, one `Idempotency-Key` and the configured `Content-Type`. Supported operations are `create`, `update` and `delete`. Send the external document directly. For example, mapping `name` to `profile.displayName` allows this create body.

```json
{"profile":{"displayName":"Atelier"}}
```

Include required fields on create. Except for IXL events, the mapped `id` is optional on create and mandatory on update and delete. Send at least one change on update. Only the identifier is mapped for deletion. Generic mappings reject unknown paths. For all formats except IXL events, send required prior values in `IXL-Expected` as unpadded Base64url of a UTF-8 JSON object keyed by **Duavia field names**. The same Inbox, write grants, preconditions and HTTP 202 status flow apply.

### Deliver to an external API

Choose POST, PUT or PATCH for create, update and export. For deletion choose POST with mapped fields or DELETE with an empty body and a required `{id}` segment. Duavia appends the path to the connection’s public HTTPS base URL on port 443. Start the path with `/` and omit credentials, query strings and fragments. The path template allows one whole `{id}` segment, replaced with the URL-encoded external alias. The path limit is 1,024 characters and the combined template limit is 2,048.

Mapped delivery uses the recipient’s outbound bearer credential, the event ID as `Idempotency-Key` and the selected body format. It requires both read and outbound grants, plus export access for an initial sync. Missing mapped fields block delivery. After the first outbound mapping for an object on this connection, only explicitly mapped operations are delivered. A retry rechecks permissions, destination and the saved mapping. Changes to the destination or mapping block replay.

## Read the initial export

Only an Admin can start the initial export manually in Admin Center, once for each combination of scope, connection and object. Export permissions control the data visible to the connection. External integrations have read-only access to their own authorized exports and cannot start, restart or schedule a batch. There is no export schedule.

| Request | Result |
| --- | --- |
| `GET /api/exports` | List this connection’s authorized batches and find the `batch_id` for the object. |
| `GET /api/exports/{batch_id}` | Read capture status and delivery counts for the batch. |
| `GET /api/exports/{batch_id}/items` | Read a page of captured records subject to the connection’s current permissions. |

Use `limit` and `cursor` on the two collection routes. These cursors page through results independently of the server’s capture cursor. After interruption Duavia continues the same `batch_id` at the last committed capture cursor. A `completed` batch has finished capture. Deliveries may still be pending. CDC carries subsequent changes.

## Signed webhooks and callbacks

Standard webhooks and callbacks retain their JSON envelopes and signatures. Mapped REST requests use bearer authentication without HTTP message signatures.

Use [RFC 9421](https://www.rfc-editor.org/rfc/rfc9421.html) with the configured shared signing key and identifier. The signing material is 32 random bytes, exchanged privately as Base64. Configure the receiving service's bearer separately on the sender. Sign the actual method, absolute target URI, Content-Digest of the exact request bytes, and Idempotency-Key. The library produces the body digest and validates it during signature verification.

Use a unique nonce, creation time, expiry no more than five minutes later and the signing key identifier on every attempt. Keep clocks synchronized. Retries reuse the event identifier as the idempotency key and keep the original delivery identifier. A callback uses its request identifier. Each retry carries a fresh signature and nonce.

## AWS transport

SNS and SQS carry the standard Duavia JSON event. A direct SNS publish ends at the topic. For outbound SQS, including SNS feeding SQS, Duavia applies the REST mapping only when delivering over HTTPS. Inbound SQS uses the standard event contract. The publisher limits SNS messages to 262,144 bytes and respects the configured SQS message size.

In Admin, select the AWS account, region and transport for each connection. Supply existing resource names. Choose the host IAM credential chain explicitly or save a connection-specific access key, secret and optional session token. Duavia encrypts the stored identity. Revoke or rotate it on the connection. A revoked credential blocks transport.

| Transport | Resources and delivery status |
| --- | --- |
| Amazon SNS | A dedicated standard topic with one confirmed subscription. A successful publish is recorded as `published`. This acknowledges transport only. |
| Amazon SQS inbound | A dedicated standard queue with an authorized producer role and its own redrive policy. Receipt is acknowledged after durable Inbox registration. |
| Amazon SQS outbound | A dedicated queue, its dead-letter queue and a destination HTTPS endpoint. The publisher sends directly to SQS. A worker validates the body and delivers it over HTTPS. |
| Amazon SNS → SQS | A topic with one raw SQS subscription and no filter policy. Assign distinct dead-letter queues to the subscription and delivery queue. Restrict permission to send to this queue to the SNS service with the exact topic ARN in `ArnEquals`. A worker delivers the queued message over HTTPS. |

Keep inbound and outbound queues distinct. For each direct SQS producer, grant send access to its specific IAM role. Grant receive, delete and attribute reads to the consumer. SNS needs publish, subscription listing and subscription attribute reads. Grant only attribute reads on the error queues. A delivery routed through SQS remains `queued` until the configured HTTPS endpoint returns a successful response.
