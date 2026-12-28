# Food Distributor Inventory and Recall Tracker (Django version)

Tracks food batches from supplier to customer across several warehouses, blocks unsafe stock from leaving,
and shows who received a batch when it has to be recalled. All data in this copy is fictional.

- [How to use it](docs/user-guide.md)
- [Every requirement and use case, with its test and result](docs/requirements-tested.md)
- [How it works, decisions made, and what was tested](docs/technical-notes.md)

## Start it

You need Docker Desktop running. The first command creates `.env` with random passwords, and is only needed once.

```bash
./setup.sh
```

```bash
docker compose up -d --build
```

Load the fictional demo data. It only loads into an empty database.

```bash
docker compose exec web python manage.py seed_demo
```

Open <http://localhost:8001>. Every demo account uses the password on the `DEMO_PASSWORD` line of `.env`:

| User name | Role |
| --- | --- |
| `warehouse` | Warehouse staff, all locations |
| `linden` | Warehouse staff, Linden only |
| `dispatch` | Order and dispatch staff |
| `recall` | Recall officer |
| `manager` | Operations manager |
| `admin` | System administrator |
| `executive` | Executive, view only |
| `auditor` | Auditor, view only |

To start without demo data, create the first administrator instead:

```bash
docker compose exec web python manage.py createsuperuser
```

## Stop it, or start over

Stop the app and keep its data:

```bash
docker compose down
```

Delete **all** of this app's data. This can't be undone:

```bash
docker compose down -v
```

## Test it

Every requirement, use case, rule and permission, and simultaneous use:

```bash
docker compose run --rm test
```

The same, and it rewrites the [list of requirements with their results](docs/requirements-tested.md):

```bash
docker compose run --rm -e PROOF=/tmp/proof.json test sh -c "pytest -q && python -m tests.matrix"
```

A full recall in a real browser, on a throwaway database. Screenshots go to `test-results/`:

```bash
docker compose --profile scratch run --rm browser
```

Speed with 70 simulated users. Remove the throwaway copy first so it starts with the large data set:

```bash
docker compose --profile scratch rm -sf scratch
```

```bash
LOAD_BATCHES=5000 docker compose --profile scratch run --rm load python tests/e2e/load.py --users 70 --seconds 240
```

Run these one at a time, because they share one throwaway database.

## Back up and restore

Save a copy of all data to `backups/`. It holds customer details, so keep it somewhere private:

```bash
./ops/backup.sh
```

Put a copy back. This replaces everything entered since, and asks before it does:

```bash
./ops/restore.sh backups/NAME-OF-THE-FILE.sql.gz
```

Nothing makes backups on its own. Run the first command from a scheduler if you rely on this copy.

## Use HTTPS

```bash
./ops/make-cert.sh
```

```bash
docker compose -f compose.yaml -f compose.tls.yaml up -d
```

Then open <https://localhost:8001>. The browser warns about the certificate because it is self-signed.
Check that nothing travels unencrypted:

```bash
./ops/check-tls.sh
```
