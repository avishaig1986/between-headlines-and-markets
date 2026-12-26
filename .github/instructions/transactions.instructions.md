---
description: Guidance for performing and maintaining virtual portfolio transactions
applyTo: "**"
---

For transaction requests, first read the "עסקאות נוספות" section of `README.md`. The local GUI (`scripts/transaction_gui.py`) and CLI (`scripts/transaction.py`, interactive or parameterized) share the validation and preview logic in `scripts/transaction.py`; neither places broker orders. Obtain the transaction details from the user and review the preview before saving; do not invent prices, fees, dates, securities or quantities. The parameterized CLI supports `--dry-run`; use `--yes` only for an explicitly approved trade.

Preserve the append-only trade history: correct a trade with a cancellation and replacement, not by silently changing locked prices or executed units. Scheduled trades use the latest available price on or before their date and may be rejected for insufficient cash or units; missing prices leave trades pending. Follow the README for price refresh, local rebuild and the required Git push, and do not assume that locally saved changes are already published.
