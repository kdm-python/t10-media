# T10 Media Finder

Local catalog for GIF and WebP media with a web library, SQLite catalog,
CLI, and API.

## Local setup

Python 3.13+ and uv are required.

```sh
uv sync
cp .env.example .env  # only when you do not already have a .env
uv run alembic upgrade head
uv run gif-finder
```

Open [T10 Media Finder](http://localhost:8050/) for the web library,
[Swagger UI](http://localhost:8050/docs) for API documentation, and
http://localhost:8050/health for the application/database connectivity check.
The health check checks connectivity, not whether migrations are current.
Migrations are explicit: application startup never creates or changes tables.

Configuration is read from the project-root `.env` and overridden by environment
variables. Relative paths resolve against the project root, independent of the
working directory. Paths beginning with `~` expand to the current user's home.

| Setting | Default | Meaning |
| --- | --- | --- |
| `MODE` | `test` | Only local test mode is supported in this stage |
| `SQLITE_DB_PATH` | `data/giffinder.db` | Local persistent SQLite database |
| `DATA_PATH` | unset | Override the media root in test mode |
| `TEST_DATA_PATH` | `~/.t10-media` | Media root in test mode when `DATA_PATH` is blank or unset |
| `MEDIA_MAX_BYTES` | `67108864` | Maximum bytes per original (64 MiB) |
| `MEDIA_MAX_DIMENSION` | `4096` | Maximum canvas width or height in pixels |
| `MEDIA_MAX_FRAMES` | `2000` | Maximum frames per original |
| `MEDIA_MAX_DECODED_PIXELS` | `500000000` | Maximum canvas pixels multiplied by frame count |
| `MEDIA_INSPECTION_TIMEOUT_SECONDS` | `30` | Maximum time for the decoder subprocess |
| `IMPORT_MAX_CONCURRENT` | `4` | Simultaneous imports per server process |
| `IMPORT_UPLOAD_TIMEOUT_SECONDS` | `60` | Maximum time to receive an import request body |
| `IMPORT_DOWNLOAD_TIMEOUT_SECONDS` | `30` | Maximum time for URL download, including DNS and connection |
| `LOG_LEVEL` | `INFO` | Loguru level, case insensitive |
| `POSTGRES_DB_URL` | — | Reserved and ignored; PostgreSQL deployment is deferred |

Ingestion creates the media directory on the first import. Automated tests use
temporary directories for the catalog and media files.
SQLite connections enable foreign keys, WAL, a five-second busy timeout, and
explicit transaction control for Python's sqlite3 driver.

## Web library

The same FastAPI process serves the homepage, gallery, forms, and API. Browse
the gallery to search by filename, tags, or author, and sort by date or media
properties. Use **Add media** to upload a file or import a direct HTTPS link.
Open an item to play the original, edit its catalog details, download a copy,
or move it to trash. Restore items from the **Trash** page.

Edit `src/gif_finder/web/content/intro.md` to update the homepage. Its first
level-one heading appears above the featured image. The rest appears below it.
Reload the page to see text changes. Site images live in
`src/gif_finder/web/static/images/`, and `ASSETS` in `web/views.py` lists the
files the site serves. Gallery thumbnails are generated on first view and
cached under `thumbnails/` inside the configured private media directory.

## Inspect a file

Run this from the repository root:

```sh
uv run inspect_media.py --inspect "/path/to/a-file.webp"
```

The CLI prints JSON to stdout, including the original filename, SHA-256, byte
size, dimensions, frame count, raw frame delays, duration for one cycle,
average FPS, loop metadata, and whether a decoded frame contains transparency.
It accepts GIF and WebP by file contents. Static images have no FPS or cycle
duration. Missing timing yields null summary values. Encoded zero delays are
preserved and may play differently in a browser. Invalid or over-limit inputs
produce an error on stderr and a nonzero exit code. Inspection uses an anonymous
temporary snapshot and does not touch the catalog or configured media root.

## Import a file

A running server exposes both import endpoints in `/docs`. Send the file as
multipart form data and repeat the `tags` field for multiple tags.

```sh
curl --fail-with-body -sS http://localhost:8050/api/v1/media \
  -F 'file=@tests/fixtures/webp/jason_get_in.webp' \
  -F 'tags=dance' -F 'tags=reaction'
```

The CLI can upload the same file.

```sh
uv run inspect_media.py --upload tests/fixtures/webp/jason_get_in.webp --upload-tag dance
```

Repeat `--upload-tag` to supply multiple tags. The CLI uses `cli-upload` when
you omit tags and accepts `--api-url` to target a different server. It prints successful
imports as JSON and reports failures to stderr with a nonzero exit code.

For a direct file URL, send JSON to `POST /api/v1/media/import-url`.

```json
{"url": "https://example.com/reaction.webp", "tags": ["reaction"]}
```

The server accepts public HTTPS destinations on port 443 and requires a direct
response, without redirects. It uses the URL path for the original filename
when one is present. The download URL is kept out of the catalog, so signed
links can be used for import. Supply the optional `source_url` field if you
want to record a separate source link. Both endpoints accept optional
`title`, `description`, and `author_id` fields and require one to five distinct tags.

Both routes return HTTP 201 with the media ID and inspected metadata.
An exact duplicate returns HTTP 409 with the existing `media_id`. A request or
original over the size limit returns 413, unsupported media returns 415, and
invalid metadata or malformed GIF/WebP returns 422. Download failures return
502 or 504, and a busy server returns 503 with a retry hint.

## Browse and manage the catalog

```sh
uv run inspect_media.py --tag dance
uv run inspect_media.py --tag dance --limit 25 --offset 25
uv run inspect_media.py --media-id MEDIA_UUID
```

Use the UUID returned from an import in place of `MEDIA_UUID`. Catalog lookup
commands use the API at `http://localhost:8050` by default and accept `--api-url`.

| Endpoint | Use |
| --- | --- |
| `GET /api/v1/media` | Search and paginate the catalog |
| `GET /api/v1/media/{media_id}` | Read a record, including author, tags, and technical metadata |
| `PATCH /api/v1/media/{media_id}` | Edit catalog filename, title, description, source URL, author ID, or tags |
| `GET /api/v1/media/{media_id}/content` | View the original or download it with `download=true` |
| `DELETE /api/v1/media/{media_id}` | Move an item to trash |
| `POST /api/v1/media/{media_id}/restore` | Restore an item from trash |
| `GET, POST /api/v1/tags` and `GET, PATCH, DELETE /api/v1/tags/{tag_id}` | List, create, read, rename, or delete an unused tag |
| `GET, POST /api/v1/authors` and `GET, PATCH, DELETE /api/v1/authors/{author_id}` | List, create, read, edit, or delete an unused author |

Lists return `items`, `total`, `limit`, and `offset`. The default page size is 50
and the maximum is 100. Media sorts by newest first by default. Use `sort` and
`direction` to change the order. For example:

```sh
curl -sS 'http://localhost:8050/api/v1/media?tag=dance&tag=laugh&tag_mode=all&sort=duration_ms&direction=asc'
```

Use `q` to search filenames, titles, descriptions, tags, and author usernames.
Use `filename` for a search limited to the uploaded and editable filenames.
Repeat `tag` for exact tag filters and choose `tag_mode=all` or `any`. Other
filters include `author_id`, `format`, `is_animated`, `has_transparency`, and
minimum/maximum width, height, duration, average FPS, and byte size. Use
`created_from` and `created_to` with timestamps that include a timezone.
All parameter names and sorting options are listed in `/docs`.

Editing `tags` replaces the complete tag set in one transaction. Send one to
five distinct labels. Other editable fields can be cleared with JSON `null`.
Deleting a tag or author still assigned to an item returns 409. Tag and author
renames appear on every record that uses them.

The editable `filename` starts with the uploaded `original_filename`. Set
`filename` in a PATCH to rename the record or set it to `null` to reset it to the
uploaded name. Filenames can repeat across distinct records. Exact duplicate file
bytes are still detected by their SHA-256.

Content supports `HEAD` and byte ranges. Use `download=true` to download a copy
with the editable filename, or `download=true&filename=custom.webp` to pick a
name for that download. Trashed records keep their original
files and tags. Use `state=trashed` (or `state=all`) on the list endpoint, or
`include_trashed=true` on a record lookup.

## Ingestion and storage

`MediaIngestor.ingest()` accepts a binary stream and validated `ImportMetadata`.
It stages and hashes the bytes, checks for an exact duplicate, and decodes all
frames in a separate process before publishing the original. It then commits the
catalog entry, file locator, and tag links in one database transaction.
`DuplicateMediaError` carries the existing media ID, including for trashed items.

Originals use relative keys such as `originals/ab/cd/<sha256>.webp`. The original
filename is recorded separately. The staging and originals directories are
private, and both must be on the same filesystem for atomic publication.
Failed imports remove their staging file. If the database fails after file
publication, the verified original remains available for a retry. This avoids
deleting a file that a concurrent import may have registered.

## Schema

- `media`: UUID identity, unique original SHA-256, original and editable filenames, technical
  inspection snapshot, optional title/description/source/author, and lifecycle
  timestamps. `original_filename` preserves the supplied name independently of
  any eventual download name or storage key.
- `media_file`: storage backend/key and role, unique per `(media_id, role)`.
  The initial role is `original`; future thumbnails/previews get other roles.
- `author`: editable Discord username and optional unique Discord user ID.
- `tag`: display name and unique normalized name.
- `media_tag`: composite-key many-to-many association, indexed in both directions.

Foreign keys cascade media deletion to its file locators and tag links. Authors
and tags referenced by media cannot be deleted. Physical file removal will be
part of the later catalog lifecycle service.

Technical fields include dimensions, byte size, frame count, animation status,
nullable cycle duration/FPS/timing summaries, transparency, raw loop count and
loop mode, and extractor/version information. Duration is one animation cycle;
`loop_count_raw` retains format-specific semantics. Timing is nullable where
unknown or inapplicable. Byte size uses a 64-bit database integer for future clips.
Timestamps must be timezone-aware and round-trip as UTC, including on SQLite.
Application defaults generate IDs/timestamps; raw SQL writers must supply them.

The schema includes checks for positive dimensions/size/frame count and valid
nullable timing values, plus uniqueness and referential constraints. Ingestion
requires one original and one to five distinct tags. It normalizes tags with
Unicode NFKC, trimming, and case folding.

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

### Backend acceptance in Swagger UI

From the repository root, start a separate server with a new database and media
directory. Port 18050 lets you keep your regular catalog server running.

```sh
(
  acceptance_root="$(mktemp -d)"
  export MODE=test
  export SQLITE_DB_PATH="$acceptance_root/catalog.db"
  export DATA_PATH="$acceptance_root/media"
  uv run alembic upgrade head &&
  uv run alembic check &&
  uv run uvicorn gif_finder.app:create_app --factory --host 127.0.0.1 --port 18050 --no-access-log
)
```

Open [Swagger UI](http://127.0.0.1:18050/docs). For each operation, expand the row,
choose **Try it out**, fill in the inputs, and choose **Execute**.

1. **Catalog → Search Media.** Run it with the defaults and confirm `total` is 0.
2. **Import → Upload.** Choose a GIF or WebP, such as
   `tests/fixtures/webp/jason_get_in.webp` if you have the local fixtures. Add
   `dance` and `reaction` as separate entries in `tags`. Leave the optional
   fields blank. Expect 201 with both tags, technical metadata, and a
   `media_id`. Copy that ID for the remaining steps.
3. **Authors → Create Author.** Submit `{"discord_username":"clipmaker"}`.
   Copy the author's `id` from the 201 response.
4. **Catalog → Update Media.** Enter the media ID and submit
   `{"filename":"acceptance-renamed.webp","author_id":"AUTHOR_UUID","tags":["dance","reaction"]}`.
   Substitute the author ID and use the file's format for the extension.
   Expect 200. The response shows both the edited filename and the uploaded one.
5. **Catalog → Search Media.** Set `filename` to `acceptance-renamed`, enter the
   author ID, and add both tags with `tag_mode=all`. Expect one matching item.
6. **Catalog → Original Content.** Enter the media ID, set `download=true`,
   and leave `filename` blank. Check the response's `content-disposition` header
   and use **Download file**. Repeat with `filename=acceptance-copy.webp` to
   verify the one-off download name.
7. **Catalog → Trash Media.** Enter the media ID and expect 204. **Media Detail**
   now returns 404 with its default settings. Search with `state=trashed` to
   find the record.
8. **Catalog → Restore Media.** Enter the same media ID and expect 200 with
   `deleted_at: null`. Check **Media Detail** and **Original Content** again.

To exercise URL import, repeat the workflow starting with **Import → Import Url**
and a direct public HTTPS URL to a different GIF or WebP. The automated URL
tests use a controlled HTTP response so they can run without internet access.
Press Ctrl+C to stop the acceptance server when finished.

### Automated checks

```sh
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run alembic check
```

The tests apply real Alembic migrations to temporary SQLite files, verify schema
drift, constraints/cascades, original filename search, UTC conversion, connection
PRAGMAs, downgrade/re-upgrade on empty test data, and application health/lifespan.
The backend acceptance test starts with an absent database and verifies that
the documented lifecycle persists across an application restart.
Media tests generate their own GIF and WebP samples so they can run without the
local example files under `tests/fixtures`.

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
