# Technical notes

## How it is put together

Django 5.2 (long-term support) on Python 3.13, MariaDB 11.8, server-rendered pages with a little HTMX, and WeasyPrint for PDFs.
Everything runs in Docker under the project name `fdirt-django`, on ports 8001 (web) and 3311 (database), reachable only from this computer.

| Folder | Holds |
| --- | --- |
| `accounts` | Users, roles, the permission table, account lockout |
| `catalog` | Suppliers, products, locations, customers |
| `stock` | Batches, receipts, transfers, adjustments, withheld stock, balances |
| `orders` | Orders, reservations, dispatches, returns |
| `recalls` | Flags, recall decisions, tracing, notes, reports |
| `reports` | Dashboard, list reports, CSV and Excel exports |
| `core` | History, database triggers, shared form handling, demo and load data |

Each app keeps its rules in `services.py`. The pages only collect input and call those functions.

## The rules that keep stock right

- **Movements are the record.** Every change adds a line to `StockMovement`. `StockBalance` is a running total that only
  `stock.services.post()` changes, in the same database transaction. The Reconciliation page adds the movements up again to check it.
- **One at a time per batch.** Every action locks the order, then its batches in id order, before it checks anything. Dispatch checks
  the hold after taking the lock, so a batch can't leave after it has been flagged.
- **A hold covers the whole batch.** Flagging changes the batch's own status, so every location is blocked even if recording one
  location's hold fails. That failure shows as *Pending attention* and can be tried again.
- **Repeat submissions count once.** Each form carries a request number that the database accepts only once.
- **History can't be edited.** Database triggers refuse updates and deletes on the history, movements, decisions, dispatches and
  allocations. Someone with the database administrator password could still remove the triggers.

## Decisions where the documents were open

Change any of these if the client meant something else.

| Topic | What this version does |
| --- | --- |
| Recalled and held stock | Recalled batches can't be transferred. Held batches can, but only by a manager with a reason. |
| Damage and quarantine | Apply to a quantity at one location, not the whole batch. |
| Missing expiry date | The delivery is saved and the batch held. Only a manager can add the date and release it. |
| Batch codes | Kept exactly as typed, but capital and small letters count as the same code. |
| Conflicting dates | A repeat delivery with a different expiry date from the batch is refused. |
| Same delivery entered twice | Refused when reference, date, quantity and location all match. |
| Date limits | Stock can still be sent on its expiry or best before date, and is blocked from the next day. |
| Short stock | What is available is reserved and the rest shows as unallocated. A line with no stock at all can't be confirmed. |
| Adjustments | Always need a manager's approval, including a manager's own request. |
| Manager decisions | Only operations managers approve adjustments, settle transfers, release stock, and confirm or reverse recalls. Nobody can grant these one by one. |
| System administrators | Everything else in the app, plus accounts and the archive. |
| New recall issues | People who must decide see a count in the menu on every page. No email is sent. |
| Deleting orders | Drafts only. Confirmed orders are cancelled instead, and dispatched ones stay. |
| Saved reports | Keep the filters, not the rows, so they always show current records. |
| Partly sent orders | Can't be cancelled. Reduce the quantity to what was sent to close them. |
| Confirming a report | Refused if the records changed after the report was generated. |
| Deleting reports and notes | Moves them to the archive, which administrators and auditors can open. |
| Executives | View only, without customer contact details. |

## What was tested

Run on 23 December 2026 on this Mac, with two other builds sharing its Docker.

| Check | Target | Result |
| --- | --- | --- |
| Full automated suite | Every requirement, use case and error flow has a test | 300 of 300 tests pass, covering 205 of 205 entries |
| Held and recalled batches (20 batches, 80 attempts) | All refused, naming the batch and its status | Pass |
| Recall journey in a real browser at 10 Mbps | Each step under 10 s | Pass |
| 10 users for 30 minutes, 5,000 batches | 95% under 2 s, none over 5 s | 12,071 requests, none failed, 95% under 0.04 s, slowest 0.30 s |
| 100 traces forward and 100 back from an order | 95% under 5 s, none over 10 s | All under 0.02 s |
| PDF listing 100, 250 and 500 dispatches, 5 of each | 95% under 10 s | About 0.7 s, 1.7 s and 3.4 s |
| 70 users for 4 minutes (earlier build) | Under 1% failed | 0 of 11,455 failed, slowest 0.26 s |
| 70 users for 6 hours | Under 1% failed, 95% under 2 s, none over 5 s | **Not met yet: cut short.** Steady use for 4 h 39 min, then the Mac went to sleep. Over the whole run, 371 of 794,279 requests failed (0.05%), 95% were under 0.15 s and the slowest took 16.4 s. Stock balances still reconciled |
| HTTPS (`ops/check-tls.sh`) | TLS on all traffic | TLS 1.2 and 1.3 work, 1.1 and plain HTTP are refused |
| Backup and restore | The restored copy matches and its history is still protected | Pass, on a separate copy |

### Not covered

- The 6-hour run needs repeating on a computer that stays awake. All 371 failures were redirects, which fits the 20-minute sign-out
  taking effect while the Mac slept, and 39 of the 70 simulated users stopped after one. The load script doesn't record when each
  request ran, so the slow and failed requests can't be tied to the sleep for certain.
- The tests ran on one computer with simulated users, not on the client's hardware or network.
- HTTPS uses a self-signed certificate, and is off unless you start it as the README describes. A real deployment needs a proper
  certificate and HSTS.
- Backups run only when someone runs the script.

## Requirements and where they are tested

[requirements-tested.md](requirements-tested.md) lists all 96 functional requirements, every main and alternative flow of the nine use
cases, the design document's error flows, and the safety and security targets, each with its tests and result. `tests/catalogue.py`
holds the list, and `tests/test_catalogue.py` fails if any entry has no test.

| File in `tests/` | Holds |
| --- | --- |
| `test_requirements.py` | One test or more for each functional requirement, against its acceptance criterion |
| `test_use_cases.py` | Main, alternative and failure flows |
| `test_quality.py` | Safety, security and correctness targets, saved reports, alerts |
| `test_coursework.py` | The five coursework test cases |
| `test_rules.py`, `test_pages.py`, `test_concurrency.py`, `test_demo.py` | Business rules, every page for every role, simultaneous use, demo data |
| `e2e/journey.py`, `e2e/load.py` | A real browser, and speed under load |
