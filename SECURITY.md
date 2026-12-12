# Security policy

## Scope

This project is self-hosted household finance software. It processes sensitive financial data when deployed. Repository examples and automated tests must be wholly synthetic. Do not send real account details, transaction exports, credentials, bank cookies, BankID material, session URLs, raw bank HTML or HAR files in a report.

## Reporting a vulnerability

Please do not report security vulnerabilities in public issues. Contact the repository owner privately through a verified private channel and include a concise description, affected revision, impact and safe reproduction steps. Do not attach real household data. A response-time commitment is not currently established.

## Supported versions and updates

There is no formal supported-version or patch SLA yet. Operators should monitor releases and assess updates in a separate synthetic test installation before applying them to household data. Do not expose the app directly to the public Internet without reviewing `docs/DEPLOYMENT.md` and the authentication, TLS, backups and private database requirements.

## Data handling

Keep database files, PostgreSQL credentials, imports, logs and backups outside the checkout in private runtime locations; see `docs/PRIVACY.md`. Do not use real household data in CI or test fixtures. Bank adapters are read-only and do not authorize payments.
