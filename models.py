"""
Pydantic models used for request validation and response serialization.
"""

import re
from datetime import datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field, HttpUrl, field_validator


class JobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIAL = "partial_success"
    FAILED = "failed"


class ScrapeRequest(BaseModel):
    url: HttpUrl = Field(..., description="Root URL of the website to crawl, including scheme (http/https)")
    max_pages: int = Field(100, ge=1, le=2000, description="Maximum number of pages to crawl before stopping")
    output_filename: Optional[str] = Field(
        None, description="Optional output markdown filename ending in .md. Auto-generated from the domain if not given"
    )
    delay: Optional[float] = Field(None, ge=0, description="Delay in seconds between requests. Defaults to server config if not given")
    max_concurrent: Optional[int] = Field(
        None, ge=1, le=20, description="Maximum number of concurrent page fetches. Defaults to server config if not given"
    )
    include_paths: Optional[List[str]] = Field(
        None, description="Regex patterns. If given, only URL paths matching at least one pattern are crawled"
    )
    exclude_paths: Optional[List[str]] = Field(
        None, description="Regex patterns. URL paths matching any of these are skipped"
    )
    respect_robots_txt: bool = Field(True, description="Whether to honor the site's robots.txt rules")

    @field_validator("output_filename")
    @classmethod
    def validate_filename(cls, v):
        if v is None:
            return v
        if not re.match(r"^[\w\-. ]+\.md$", v):
            raise ValueError("output_filename must end with .md and contain only letters, numbers, spaces, dots, dashes or underscores")
        return v

    model_config = {
        "json_schema_extra": {
            "example": {
                "url": "https://example.com",
                "max_pages": 100,
                "output_filename": "example_com.md",
            }
        }
    }


class PageResult(BaseModel):
    url: str
    title: Optional[str] = None
    status: str
    error: Optional[str] = None


class ScrapeResponse(BaseModel):
    job_id: str = Field(..., description="Unique identifier for this scrape job")
    pages_scraped: int = Field(..., description="Number of pages successfully scraped")
    pages_failed: int = Field(..., description="Number of pages that failed or were skipped")
    output_file_path: str = Field(..., description="Path to the generated Markdown file")
    status: JobStatus = Field(..., description="Final status of the job")
    duration_seconds: float = Field(..., description="Total time taken to complete the crawl")
    start_url: str = Field(..., description="The URL the crawl started from")
    failed_pages: List[PageResult] = Field(default_factory=list, description="Details of pages that failed or were skipped")


class JobStatusResponse(BaseModel):
    job_id: str
    status: JobStatus
    pages_scraped: int
    pages_failed: int
    pages_queued: int
    max_pages: int
    start_url: str
    output_file_path: Optional[str] = None
    started_at: datetime
    updated_at: datetime
    duration_seconds: Optional[float] = None
    error: Optional[str] = None
