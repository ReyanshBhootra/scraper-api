# Website to Markdown Scraper API

A FastAPI service that recursively crawls a website, staying on the same domain, and
exports everything it finds into a single consolidated Markdown file with a table of
contents. Swagger UI is generated automatically at `/docs`.

## Project Structure

```
scraper_api/
├── main.py              # FastAPI app, routes, middleware, job tracking
├── config.py             # Settings loaded from env vars / .env
├── models.py              # Pydantic request/response models
├── scraper.py              # Async crawling engine (httpx + BeautifulSoup4)
├── markdown_writer.py       # Turns scraped pages into one .md file
├── requirements.txt
├── README.md
├── static/
│   └── index.html          # Simple web UI, served at http://127.0.0.1:8000/
└── output/                # Generated Markdown files land here (created at runtime)
```

## Setup

1. Create a virtual environment and install dependencies:

```bash
python3 -m venv venv
source venv/bin/activate   # on Windows: venv\Scripts\activate
pip install -r requirements.txt
```

2. (Optional) Configure via environment variables or a `.env` file. All settings are
   prefixed with `SCRAPER_`:

```
SCRAPER_REQUEST_TIMEOUT=20
SCRAPER_DEFAULT_DELAY=1.5
SCRAPER_OUTPUT_DIR=output
SCRAPER_USER_AGENT=MyCompanyBot/1.0 (+https://mycompany.com/bot)
SCRAPER_MAX_CONCURRENT_REQUESTS=5
```

3. Run the server:

```bash
uvicorn main:app --reload
```

4. Open the app in your browser:

```
http://127.0.0.1:8000/
```

This is a simple web page, just type in a URL and click "Scrape website". No JSON, no Swagger required.

Swagger UI is still there too, if you'd rather work with the raw API:

```
http://127.0.0.1:8000/docs
```

ReDoc is also available at `http://127.0.0.1:8000/redoc`.

## Endpoints

### `GET /health`
Simple health check, returns `{"status": "ok", "timestamp": ...}`.

### `POST /scrape`
Crawls a site and writes a Markdown file. Request body:

```json
{
  "url": "https://example.com",
  "max_pages": 100,
  "output_filename": "example_com.md",
  "delay": 1.0,
  "max_concurrent": 5,
  "include_paths": ["^/blog/"],
  "exclude_paths": ["^/admin/"],
  "respect_robots_txt": true
}
```

Only `url` is required. Everything else has a sensible default. Response:

```json
{
  "job_id": "3f2a1e0c-...",
  "pages_scraped": 42,
  "pages_failed": 3,
  "output_file_path": "output/example_com.md",
  "status": "partial_success",
  "duration_seconds": 38.42,
  "start_url": "https://example.com",
  "failed_pages": [
    {"url": "https://example.com/broken", "title": null, "status": "failed", "error": "HTTP 404"}
  ]
}
```

`status` will be one of `completed`, `partial_success`, or `failed`.

Note on design: this endpoint runs the full crawl before responding, since the spec
calls for the final page count and file path in the response itself. Because it is
async, you can still hit `GET /scrape/status/{job_id}` from a second request while a
large crawl is in flight, to see how far it has gotten.

### `GET /scrape/status/{job_id}`
Poll this while a scrape is running (or after it finishes) to see progress:

```json
{
  "job_id": "3f2a1e0c-...",
  "status": "running",
  "pages_scraped": 17,
  "pages_failed": 1,
  "pages_queued": 8,
  "max_pages": 100,
  "start_url": "https://example.com",
  "output_file_path": null,
  "started_at": "2026-07-29T12:00:00Z",
  "updated_at": "2026-07-29T12:00:14Z",
  "duration_seconds": null,
  "error": null
}
```

## Example: curl

```bash
curl -X POST http://127.0.0.1:8000/scrape \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com", "max_pages": 50}'
```

## How the crawler works

- Fetches pages concurrently with `httpx.AsyncClient`, limited by a semaphore
  (`max_concurrent`, default 5).
- Applies a small delay before each fetch inside the semaphore (`delay`, default 1s),
  so total throughput stays polite even under concurrency.
- Reads and honors `robots.txt` through `urllib.robotparser`, unless
  `respect_robots_txt` is set to `false`.
- Only follows links on the same domain as the starting URL. External links are
  recorded nowhere, they are simply not followed.
- Skips non-HTML assets by file extension (images, CSS, JS, PDFs, archives, fonts,
  and so on) and by checking the response `Content-Type` header.
- Deduplicates URLs with a visited set and a queued set, so the same page is never
  fetched twice.
- Optional `include_paths` / `exclude_paths` regex lists let you scope a crawl to a
  section of a site (e.g. only `/blog/`) or keep it away from parts you don't want
  (e.g. `/admin/`).
- On any HTTP error, timeout, or connection failure, the page is recorded as failed
  with a reason and the crawl continues with the rest of the queue.

## Markdown output

Each generated file starts with a summary and a table of contents linking to every
successfully scraped page, followed by one section per page containing its title,
URL, meta description, heading outline, and extracted body text. Failed or skipped
pages are listed at the end with their reason.

## Notes and limitations

- Job state is kept in memory. Restarting the server clears job history (the
  Markdown files on disk are unaffected).
- This build uses `httpx` + `BeautifulSoup4` for speed and simplicity, since most
  sites are static HTML. If you need to crawl JavaScript-rendered single-page apps,
  add `playwright` to `requirements.txt`, install its browser binaries
  (`playwright install chromium`), and swap `_fetch_page` in `scraper.py` for a
  version that renders the page in a headless browser before parsing. That's a
  natural extension point but is not wired in by default, to keep the base service
  lightweight.
- CORS is currently wide open (`allow_origins=["*"]`) for ease of testing. Lock this
  down before deploying anywhere public.