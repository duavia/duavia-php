# Reporting a vulnerability

Use the repository's [private vulnerability reporting form](https://github.com/duavia/duavia-php/security/advisories/new) when available. If GitHub does not offer private reporting, use a public issue solely to request that maintainers enable it. Keep all vulnerability details private.

Include the affected Git revision or image digest, deployment mode, impacted component, prerequisites, observed impact and a minimal reproduction using synthetic identifiers. Remove secrets, database contents, private addresses and authentication material. Coordinate disclosure with maintainers before publishing details.

For an incident on an installation, isolate the affected destination, pause processing when appropriate and preserve the original journal, offsets and delivery history. Revoke exposed credentials independently of delivery replay. Use the [recovery guide](docs/operations.md) before resuming.
