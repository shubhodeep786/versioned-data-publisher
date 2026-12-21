# versioned-data-publisher

Publishes datasets as effective-dated versions through a two-person workflow, with an append-only audit
trail. All data here is invented.

## How it works
- A version moves `draft -> submitted -> approved` or `rejected`. A rejected one can be edited again.
- Analysts edit and submit, approvers decide, admins create datasets. Nobody decides their own change.
- Each change locks the row and requires the revision the caller last read.
- An approved version is Future, Live or Historical according to its dates (both inclusive), worked out
  when read. A version replaced completely is Inactive.
- Approving a newer version closes the older one the day before. An approval that would cut off part of
  an older period beyond the new end date is refused.
- The audit event is written in the same transaction as the change.

## In the database
- `decide_version` approves or rejects: it locks, checks, closes or retires older versions and writes the audit
  events. The application calls it, so the rules also hold for other callers.
- `published_as_of(dataset, day)` returns what was in force on a day (`GET /datasets/{id}/published?as_of=`).
- The application role can still update tables directly; the function is not yet the only way to write.

## Run
```bash
make setup lint test
```
Database tests are skipped unless `TEST_DATABASE_URL` points to a throwaway PostgreSQL:
```bash
docker run --rm -d --name publisher-db -p 127.0.0.1:55432:5432 -e POSTGRES_HOST_AUTH_METHOD=trust postgres:16
TEST_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:55432/postgres make test
docker stop publisher-db
```
`trust` allows connections without a password. Use it for this local test container only.

To start the API, set the variables in `.env.example` in your shell, then:
```bash
make migrate                              # Flyway, needs Docker
psql ... -f sql/governance/app_role.sql   # as an administrator
uvicorn --factory versioned_publisher.main:app
```

## Limits
- Entra ID token checking is tested with locally signed tokens, not a real tenant.
- The audit trigger stops ordinary updates; a table owner can still remove it. Run the application as a
  member of `publisher_app`.
- No web interface, paging or rate limiting.

## Database migrations
Flyway (run through Docker) applies `sql/migrations/`. Set `DATABASE_URL`, then `make migrate`. Tests apply the
migrations themselves. Add a change as a new `V2__what_changed.sql`; never edit one that has been applied.
