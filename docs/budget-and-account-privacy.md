# Monthly budgets, savings goals and private accounts

Current application is one shared household. All existing personal logins have household-wide read access; bank administrators can manage connections. Do not label accounts "private" until server-side authorization is complete.

## Budget and savings
The Budget tab stores recurring SEK category targets from the selected month (migration 0014). Actuals use the classified spending ledger and include refunds. A missing target is shown separately from a zero target. Savings goals remain planned.
- Separate monthly household category targets from payment plans and cash forecasts.
- Compare actual classified consumption to budget using the existing canonical spending transactions; distinguish unknown amounts, repayments, paired transfers, partial coverage and unfinished current months. Never count a card bill in addition to the card purchases.
- Allow user-defined recurring monthly category budgets, changes by effective month, and category totals/remaining amount. Do not modify previous targets silently.
- Savings goals belong to a physical bank account, not to a bill plan: name, target amount, optional date, chosen account and starting balance/allocated amount. Do not count the same account balance towards several goals without an explicit allocation model. Display observed progress and missing/stale balance.
- Budget and savings settings require authenticated, reviewed changes and tests for both database backends.

## Account privacy (before additional users are invited)
- Explicit shared vs owner/allow-list access for physical financial accounts and associated bill plans, including invoice inboxes, bank sessions and import capabilities. Existing accounts remain shared until explicitly migrated.
- Enforce one server-side authorization boundary on all list/detail/history/forecast/spending APIs, rollups, status strip, draft/import/receipt/attachment routes, capability issuance/reveal and account mapping changes. Reject direct IDs and cross-scope settlement links; do not reveal private account existence through counts, names, balances or errors.
- Define bank consent ownership, delegated management and a recovery policy explicitly. Administrative ability to manage the application is not automatically permission to read private finances.
- Test two users with disjoint accounts, private bank credentials, aggregates, import and cross-plan operations. No cosmetic privacy toggle before these tests pass.
