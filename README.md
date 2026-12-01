# GIF Finder

Local catalog for GIF and WebP media. Stage 1 implements configuration, logging,
SQLite sessions, the catalog schema, Alembic migrations, and a minimal FastAPI
application. Importing, catalog editing/search endpoints, media processing, and
the frontend are subsequent stages.

## Local setup

Python 3.13+ and uv are required.

```sh
uv sync
cp .env.example .env  # only when you do not already have a .env
uv run alembic upgrade head
uv run gif-finder
```

Open http://localhost:8050/docs for API documentation and
http://localhost:8050/healthz for the application/database connectivity check.
The health check checks connectivity, not whether migrations are current.
Migrations are explicit: application startup never creates or changes tables.

Configuration is read from the project-root `.env` and overridden by environment
variables. Relative paths resolve against the project root, independent of the
working directory. Paths beginning with `~` expand to the current user's home.

| Setting | Default | Meaning |
| --- | --- | --- |
| `MODE` | `test` | Only local test mode is supported in this stage |
| `SQLITE_DB_PATH` | `data/giffinder.db` | Local persistent SQLite database |
| `DATA_PATH` | `~/.t10-media` | External application media root, also in test mode |
| `TEST_DATA_PATH` | `./data` | Reserved fixture/scratch setting; not the application media root |
| `LOG_LEVEL` | `INFO` | Loguru level, case insensitive |
| `POSTGRES_DB_URL` | — | Reserved and ignored; PostgreSQL deployment is deferred |

Stage 1 creates the database's parent directory as necessary. It does not create
or write to the external media directory. Automated tests override application
paths with temporary directories and never use your catalog or media root.
SQLite connections enable foreign keys, WAL, a five-second busy timeout, and
explicit transaction control for Python's sqlite3 driver.

## Schema

- `media`: UUID identity, unique original SHA-256, original filename, technical
  inspection snapshot, optional title/description/source/author, and lifecycle
  timestamps. `original_filename` preserves the supplied name independently of
  any eventual download name or storage key.
- `media_file`: storage backend/key and role, unique per `(media_id, role)`.
  The initial role will be `original`; future thumbnails/previews get other roles.
- `author`: editable Discord username and optional unique Discord user ID.
- `tag`: display name and unique normalized name.
- `media_tag`: composite-key many-to-many association, indexed in both directions.

Foreign keys cascade media deletion to its file locators and tag links. Authors
and tags referenced by media cannot be deleted. File bytes will be managed by a
future storage service: database cascades alone do not remove filesystem files.

Technical fields include dimensions, byte size, frame count, animation status,
nullable cycle duration/FPS/timing summaries, transparency, raw loop count and
loop mode, and extractor/version information. Duration is one animation cycle;
`loop_count_raw` retains format-specific semantics. Timing is nullable where
unknown or inapplicable. Byte size uses a 64-bit database integer for future clips.
Timestamps must be timezone-aware and round-trip as UTC, including on SQLite.
Application defaults generate IDs/timestamps; raw SQL writers must supply them.

The schema includes checks for positive dimensions/size/frame count and valid
nullable timing values, plus uniqueness and referential constraints. The later
catalog service will enforce one to five normalized distinct tags, the presence
of an original file, format validation, safe storage keys, immutable technical
fields, and transactional lifecycle operations. Those cross-row and input rules
are not claimed to be enforced by stage 1's tables. Tag normalization will use
Unicode normalization, trimming, and case folding in that service.

## Logging

Use `get_logger(__name__)` from `gif_finder.logging` throughout the application.
Loguru emits timestamp with timezone, level, component, and message to stderr.
Standard-library/Alembic/Uvicorn logs are bridged into the same format. Startup,
shutdown, migrations, request status/duration, and unexpected request failures
are logged. Responses carry a generated `X-Request-ID` correlated with the log.
Request URLs, query strings, bodies, and configuration dumps are not logged;
Loguru's local-variable diagnostics are disabled. Log retention can be configured
when deployment is decided; this stage does not create persistent log files.

## Development

```sh
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run alembic check
```

The tests apply real Alembic migrations to temporary SQLite files, verify schema
drift, constraints/cascades, original filename search, UTC conversion, connection
PRAGMAs, downgrade/re-upgrade on empty test data, and application health/lifespan.

For a deliberate schema change:

```sh
uv run alembic revision --autogenerate -m "Describe the schema change"
# Review the generated migration, including imports and SQLite batch operations.
uv run alembic upgrade head
```

Review generated migrations before applying them. The initial migration uses
standalone SQLAlchemy types so future model changes cannot rewrite its meaning.
Back up the database before applying later migrations to valuable data. With WAL,
use SQLite's backup API or shut down all writers before copying database files.
Production deployment, authentication, PostgreSQL transfer, and remote storage
remain to be designed.
