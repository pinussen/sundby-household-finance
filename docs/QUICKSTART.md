# Synthetic demo quickstart

This quickstart uses only the bundled, wholly synthetic household demo. Do not
use it to initialize or mix data into a real household installation.

## Requirements

Python 3.12+, a terminal, and a fresh checkout. For a local-only demo:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
export HOUSEHOLD_FINANCE_DATA_DIR="$HOME/.local/share/household-finance-quickstart"
unset HOUSEHOLD_FINANCE_DATABASE_URL HOUSEHOLD_FINANCE_DATABASE_URL_FILE
household-finance demo-init --without-balance
household-finance user-set demo-user
household-finance serve --host 127.0.0.1 --port 8000
```

Choose a password when prompted; there are no bundled credentials. Open
`http://127.0.0.1:8000/?as_of=2030-11-21` and sign in as `demo-user`.
The demo date is fixed so the synthetic fixture has a reproducible forecast.
The app listens on loopback only; do not expose this development server to a
network. Consult [RUNNING.md](RUNNING.md) before any installation work.

## Expected result

The dashboard loads the demo account and synthetic invoices, shows the
forecast for 2030-11-21, and supports reviewing the same fixture again without
duplicating imported records. See [DEMO.md](DEMO.md) for the documented
synthetic expected values. No bank connection or payment operation occurs.

## Data boundary

The quickstart data directory is outside the checkout. Never put real imports,
account mappings, screenshots, credentials, database files or logs in Git.
This is a demo workflow, not deployment guidance.
