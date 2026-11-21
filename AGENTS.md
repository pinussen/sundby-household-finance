# Repository instructions

## Public-source/private-runtime boundary

Treat every tracked file, commit message, issue, build log and artifact as potentially public. The repository is private today; changing visibility is a separate user decision.

- Keep source code, schemas, migrations, generic documentation and wholly synthetic examples in Git.
- Keep actual account numbers, account mappings, household identities, invoices, OCR references, balances and transactions in the installation's selected private database: local SQLite or a separately hosted PostgreSQL database. Configuration, credentials, local imports, logs and backups stay in private runtime locations outside the checkout. See [docs/PRIVACY.md](docs/PRIVACY.md).
- Do not read real runtime data to manufacture fixtures. Masked/redacted real exports and screenshots are still private and must not be committed or uploaded to issues, CI, code review or external AI tools.
- Use independently invented demo identifiers. A real account's suffix or an unsalted hash of its number is not an acceptable public example. Real alias-to-account mappings remain local.
- Do not include bank cookies, tokens, BankID data, raw bank-page HTML, HAR captures or session URLs in any output or artifact. Import only the approved financial fields into the local app.
- Review the exact staged diff before committing. `.gitignore` does not inspect contents or remove previously tracked data. Never force-add runtime data.
- New commits must use a reviewed public author name and a GitHub `noreply` address for both author and committer. Set identity only for this repository/operation; do not alter global Git or account settings. If the write mechanism cannot set suitable identity, use a supported mechanism that can.
- Before any public release, review reachable history, commit metadata and any repository artifacts as well as current files. Record a finding without reproducing its private value. Do not publish as part of routine development.
- The active history was rewritten to remove private author metadata on 2026-11-21. Use a fresh clone of the current history for new work; do not merge or push old history back. Preserve any local uncommitted work separately and transfer only reviewed file changes.

## Current project scope

The current delivery is a runnable synthetic-data panel: previewed and idempotent JSON import, status/forecast, personal panel login, and shared SQLite/PostgreSQL storage. Follow [docs/DESIGN.md](docs/DESIGN.md) for the fixed delivery criteria and actual verification status. Runtime deployment, real bank observation and bank adapters are separate work. Bank integrations are read-only; payment authorization remains in the bank.

The bundled `src/household_finance/demo/household-demo.json` is the single source of truth for the public demo. All values are independently invented. Keep its documented forecast and end-to-end test aligned when it changes. Do not mix demo data into a real household installation. No default credentials, real user records or runtime sessions belong in source control.

Keep business logic independent of the chosen database. A PostgreSQL connection failure must not silently switch storage to SQLite. Changing the configured database does not migrate existing data. Tests use wholly synthetic data and isolated databases; never run them against an existing household database. Only describe a requirement as verified when the relevant tests have actually run.
