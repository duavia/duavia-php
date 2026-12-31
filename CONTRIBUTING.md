# Contributing to Duavia

Use [GitHub Issues](https://github.com/duavia/duavia-php/issues) for reproducible defects and concrete proposals. Use the [private reporting process](SECURITY.md) for security concerns. The [code of conduct](CODE_OF_CONDUCT.md) applies to all project discussions.

1. Fork [duavia/duavia-php](https://github.com/duavia/duavia-php) and start from the current `main`.
2. Keep the change focused. Extend the existing exchange path and keep object definitions industry-neutral. Treat the compiled definition, connection permissions and authenticated scope as one boundary.
3. Keep SQL identifiers validated and bind values. Discover schema metadata only during setup or an approved migration. Make each DDL step resumable and keep source-owned objects intact.
4. Update contract components, the corresponding guide and all six language catalogs when behavior changes. Preserve field names, protocol constants and command spelling across translations.
5. Open a pull request targeting `main`. Describe the affected workflow, observable outcome, operational impact, any data migration, recovery procedure and remaining uncertainty. Link the relevant acceptance IDs.

Never include credentials, tenant data, private schemas, local installation files, keys, logs or generated distribution artifacts. Use original contributions that can be distributed under Apache-2.0. Identify new dependencies and required notices. Publication is a separate maintainer action.
