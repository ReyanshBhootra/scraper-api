"""
FastAPI entry point. Exposes:
  POST /scrape                    - crawl a site and produce a Markdown file
  GET  /scrape/status/{job_id}    - check on a job's progress
  GET  /health                    - health check
Swagger UI is auto-generated at /docs, ReDoc at /redoc.
"""

import logging
import os
import time
import uuid
from datetime import datetime
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.requests import Request

from config import settings
from markdown_writer import generate_markdown, sanitize_filename
from models import JobStatus, JobStatusResponse, PageResult, ScrapeRequest, ScrapeResponse
from scraper import WebsiteCrawler

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("main")

app = FastAPI(
    title="Website to Markdown Scraper API",
    description=(
        "Recursively crawls a website, staying on the same domain, and exports "
        "the extracted content (titles, meta descriptions, headings, body text) "
        "into a single consolidated Markdown file with a table of contents."
    ),
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory job store. Fine for a single-process demo service.
# Swap for Redis or a database if you need this to survive restarts or scale out.
jobs: dict = {}

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
async def homepage():
    index_path = os.path.join(STATIC_DIR, "index.html")
    if os.path.isfile(index_path):
        return FileResponse(index_path)
    raise HTTPException(status_code=404, detail="Frontend not found. Add static/index.html")


@app.get(
    "/files/{filename}",
    tags=["Files"],
    summary="Download a generated Markdown file",
)
async def download_file(filename: str):
    safe_name = sanitize_filename(filename)
    file_path = os.path.join(settings.output_dir, safe_name)
    if not os.path.isfile(file_path):
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(file_path, media_type="text/markdown", filename=safe_name)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.time()
    response = await call_next(request)
    duration = time.time() - start
    logger.info(f"{request.method} {request.url.path} status={response.status_code} duration={duration:.3f}s")
    return response


def default_filename_from_url(url: str) -> str:
    domain = urlparse(url).netloc.replace(":", "_")
    return sanitize_filename(f"{domain}.md")


@app.get("/health", tags=["Monitoring"], summary="Health check")
async def health_check():
    return {"status": "ok", "timestamp": datetime.utcnow().isoformat()}


@app.post(
    "/scrape",
    response_model=ScrapeResponse,
    tags=["Scraping"],
    summary="Crawl a website and generate a consolidated Markdown file",
    description=(
        "Crawls the given URL and every same-domain link reachable from it, up to max_pages. "
        "Respects robots.txt by default. Returns once the crawl finishes and the Markdown "
        "file has been written. Poll GET /scrape/status/{job_id} from another request while "
        "this is running to watch progress."
    ),
)
async def scrape_website(request: ScrapeRequest):
    job_id = str(uuid.uuid4())
    start_url = str(request.url)
    started_at = datetime.utcnow()
    output_filename = request.output_filename or default_filename_from_url(start_url)

    job_record = {
        "job_id": job_id,
        "status": JobStatus.RUNNING,
        "pages_scraped": 0,
        "pages_failed": 0,
        "pages_queued": 1,
        "max_pages": request.max_pages,
        "start_url": start_url,
        "output_file_path": None,
        "started_at": started_at,
        "updated_at": started_at,
        "duration_seconds": None,
        "error": None,
    }
    jobs[job_id] = job_record

    async def progress_callback(visited_count: int, queued_count: int):
        job_record["pages_scraped"] = visited_count
        job_record["pages_queued"] = queued_count
        job_record["updated_at"] = datetime.utcnow()

    start_time = time.time()
    try:
        crawler = WebsiteCrawler(
            start_url=start_url,
            max_pages=request.max_pages,
            delay=request.delay,
            max_concurrent=request.max_concurrent,
            include_paths=request.include_paths,
            exclude_paths=request.exclude_paths,
            respect_robots_txt=request.respect_robots_txt,
            progress_callback=progress_callback,
        )
        pages = await crawler.crawl()
    except Exception as exc:
        logger.exception("Crawl failed")
        job_record["status"] = JobStatus.FAILED
        job_record["error"] = str(exc)
        job_record["duration_seconds"] = time.time() - start_time
        job_record["updated_at"] = datetime.utcnow()
        raise HTTPException(status_code=500, detail=f"Crawl failed: {exc}")

    successful = [p for p in pages if p.status == "ok"]
    failed = [p for p in pages if p.status != "ok"]

    if not successful:
        duration = time.time() - start_time
        job_record["status"] = JobStatus.FAILED
        job_record["error"] = "No pages were successfully scraped"
        job_record["duration_seconds"] = duration
        job_record["updated_at"] = datetime.utcnow()
        raise HTTPException(
            status_code=502,
            detail="No pages could be scraped. Check that the URL is reachable and not fully blocked by robots.txt.",
        )

    output_path = generate_markdown(start_url, pages, output_filename)
    duration = time.time() - start_time
    final_status = JobStatus.COMPLETED if not failed else JobStatus.PARTIAL

    job_record.update(
        {
            "status": final_status,
            "pages_scraped": len(successful),
            "pages_failed": len(failed),
            "pages_queued": 0,
            "output_file_path": output_path,
            "duration_seconds": duration,
            "updated_at": datetime.utcnow(),
        }
    )

    return ScrapeResponse(
        job_id=job_id,
        pages_scraped=len(successful),
        pages_failed=len(failed),
        output_file_path=output_path,
        status=final_status,
        duration_seconds=round(duration, 2),
        start_url=start_url,
        failed_pages=[PageResult(url=p.url, title=p.title, status=p.status, error=p.error) for p in failed],
    )


@app.get(
    "/scrape/status/{job_id}",
    response_model=JobStatusResponse,
    tags=["Scraping"],
    summary="Check the status of a scrape job",
    description="Returns the current progress of a job. Useful for polling while a large crawl is still running.",
)
async def get_job_status(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return JobStatusResponse(**job)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)