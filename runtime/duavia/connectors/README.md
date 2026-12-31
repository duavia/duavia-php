# Duavia connectors

These Python adapters prepare outbound requests for customer records and extract the identifiers returned by each provider. Both Duavia editions use the same adapters.

| Connector | HTTPS destination | Credential | Record |
|---|---|---|---|
| [Salesforce](https://developer.salesforce.com/docs/platform/api-rest/guide/using-resources-working-with-records.html) | Salesforce instance origin | OAuth access token | Contact |
| [HubSpot](https://developers.hubspot.com/docs/api-reference/latest/crm/objects/contacts/guide) | `https://api.hubapi.com` | Access token with contact write access | Contact |
| [Shopify](https://shopify.dev/docs/api/admin-graphql/latest/mutations/customerCreate) | Store origin at `myshopify.com` | Admin API access token with `write_customers` | Customer |
| [WooCommerce](https://developer.woocommerce.com/docs/apis/rest-api/v3/customers/) | WordPress site URL | REST consumer key and secret | Customer |
| [SAP S/4HANA](https://help.sap.com/docs/SAP_S4HANA_CLOUD/3c916ef10fc240c9afc594b346ffaf77/85043858ea0f9244e10000000a4450e5.html) | SAP service origin | OAuth access token | Organization business partner |

## Set up a connection

1. In Admin Center, create an HTTPS connection and enter the destination. Select the corresponding provider under Credentials and enter the credential for that connection.
2. Grant inbound read and outbound create or update access on the object. Include `id` and every mapped field in both grants.
3. Open REST API on the connection. Add an outbound mapping, choose the object and operation, then select the provider in Integration marketplace.
4. Review the field matches and required fields. Select Transformations for per-field conversion or masking. Save a separate mapping for each operation.

When creation succeeds, Duavia stores the provider’s identifier for subsequent updates on the same connection, object and destination. To update an existing remote record, register its provider identifier as the external ID for that connection. A Shopify customer ID can be numeric or a GraphQL customer ID. Rotate expiring provider tokens through Credentials.

## Use the Python package

`CATALOG` lists the field paths, supported operations and authentication schemes. `validate(mapping)` checks the mapping against the selected adapter. `prepare(key, operation, data, remote)` accepts the projected document and returns the HTTP method, relative path and JSON-compatible body. `credentials` prepares credential material for encrypted storage and `authentication` supplies request headers. SAP also needs `csrf` before each write.

The calling application handles HTTPS, retries, permissions and durable delivery state. Pass a successful response body to `identifier` to validate Shopify business errors and extract the provider ID on creation. Check the provider before manually replaying a creation whose response was lost.
