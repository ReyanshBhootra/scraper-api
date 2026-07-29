"""
Async website crawler. Fetches pages with httpx, parses them with BeautifulSoup,
respects robots.txt, stays on the same domain, and extracts structured content.
"""

import asyncio
import logging
import re
from dataclasses import dataclass, field
from typing import List, Optional, Set
from urllib.parse import urldefrag, urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

from config import settings

logger = logging.getLogger("scraper")

NON_HTML_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".bmp",
    ".css", ".js", ".pdf", ".zip", ".rar", ".7z", ".tar", ".gz",
    ".mp3", ".mp4", ".avi", ".mov", ".wav", ".woff", ".woff2", ".ttf",
    ".eot", ".exe", ".dmg", ".doc", ".docx", ".xls", ".xlsx", ".ppt",
    ".pptx", ".json", ".xml", ".rss",
)


@dataclass
class PageData:
    url: str
    title: str = ""
    meta_description: str = ""
    headings: list = field(default_factory=list)
    text_content: str = ""
    links: list = field(default_factory=list)
    status: str = "ok"
    error: Optional[str] = None


class WebsiteCrawler:
    def __init__(
        self,
        start_url: str,
        max_pages: int = 100,
        delay: Optional[float] = None,
        max_concurrent: Optional[int] = None,
        include_paths: Optional[List[str]] = None,
        exclude_paths: Optional[List[str]] = None,
        respect_robots_txt: bool = True,
        progress_callback=None,
    ):
        self.start_url = start_url.rstrip("/") or start_url
        parsed = urlparse(self.start_url)
        self.domain = parsed.netloc
        self.scheme = parsed.scheme

        self.max_pages = max_pages
        self.delay = delay if delay is not None else settings.default_delay
        self.max_concurrent = max_concurrent if max_concurrent is not None else settings.max_concurrent_requests
        self.include_patterns = [re.compile(p) for p in include_paths] if include_paths else None
        self.exclude_patterns = [re.compile(p) for p in exclude_paths] if exclude_paths else None
        self.respect_robots_txt = respect_robots_txt
        self.progress_callback = progress_callback

        self.visited: Set[str] = set()
        self.queued: Set[str] = set()
        self.results: List[PageData] = []
        self.robot_parser: Optional[RobotFileParser] = None
        self._semaphore = asyncio.Semaphore(self.max_concurrent)

    async def _load_robots_txt(self, client: httpx.AsyncClient) -> None:
        robots_url = f"{self.scheme}://{self.domain}/robots.txt"
        parser = RobotFileParser()
        try:
            resp = await client.get(robots_url, timeout=settings.request_timeout)
            parser.parse(resp.text.splitlines() if resp.status_code == 200 else [])
        except Exception as exc:
            logger.warning(f"Could not fetch robots.txt for {self.domain}: {exc}")
            parser.parse([])
        self.robot_parser = parser

    def _allowed_by_robots(self, url: str) -> bool:
        if not self.respect_robots_txt or self.robot_parser is None:
            return True
        try:
            return self.robot_parser.can_fetch(settings.user_agent, url)
        except Exception:
            return True

    def _is_same_domain(self, url: str) -> bool:
        return urlparse(url).netloc == self.domain

    def _is_html_candidate(self, url: str) -> bool:
        path = urlparse(url).path.lower()
        return not path.endswith(NON_HTML_EXTENSIONS)

    def _path_allowed(self, url: str) -> bool:
        path = urlparse(url).path or "/"
        if self.exclude_patterns and any(p.search(path) for p in self.exclude_patterns):
            return False
        if self.include_patterns and not any(p.search(path) for p in self.include_patterns):
            return False
        return True

    def _normalize_url(self, base: str, link: str) -> Optional[str]:
        if not link or link.startswith(("mailto:", "tel:", "javascript:", "#")):
            return None
        absolute = urljoin(base, link)
        absolute, _ = urldefrag(absolute)
        stripped = absolute.rstrip("/")
        return stripped or absolute

    async def _fetch_page(self, client: httpx.AsyncClient, url: str) -> PageData:
        async with self._semaphore:
            if self.delay:
                await asyncio.sleep(self.delay)
            try:
                resp = await client.get(url, timeout=settings.request_timeout, follow_redirects=True)
                content_type = resp.headers.get("content-type", "")
                if resp.status_code >= 400:
                    return PageData(url=url, status="failed", error=f"HTTP {resp.status_code}")
                if "text/html" not in content_type:
                    return PageData(url=url, status="skipped", error=f"Non-HTML content-type: {content_type}")
                return self._parse_html(url, resp.text)
            except httpx.TimeoutException:
                return PageData(url=url, status="failed", error="Request timed out")
            except httpx.ConnectError as exc:
                return PageData(url=url, status="failed", error=f"Connection error: {exc}")
            except Exception as exc:
                return PageData(url=url, status="failed", error=str(exc))

    def _parse_html(self, url: str, html: str) -> PageData:
        soup = BeautifulSoup(html, "lxml")

        title_tag = soup.find("title")
        title = title_tag.get_text(strip=True) if title_tag else url

        meta_description = ""
        meta_tag = soup.find("meta", attrs={"name": "description"})
        if meta_tag and meta_tag.get("content"):
            meta_description = meta_tag["content"].strip()

        headings = []
        for level in range(1, 7):
            for tag in soup.find_all(f"h{level}"):
                text = tag.get_text(strip=True)
                if text:
                    headings.append((level, text))

        links = []
        for a in soup.find_all("a", href=True):
            normalized = self._normalize_url(url, a["href"])
            if normalized:
                links.append(normalized)

        for tag in soup(["script", "style", "nav", "footer", "noscript"]):
            tag.decompose()

        main_node = soup.find("main") or soup.find("article") or soup.body or soup
        text_content = " ".join(main_node.get_text(separator=" ", strip=True).split()) if main_node else ""

        return PageData(
            url=url,
            title=title,
            meta_description=meta_description,
            headings=headings,
            text_content=text_content,
            links=links,
            status="ok",
        )

    async def crawl(self) -> List[PageData]:
        async with httpx.AsyncClient(headers={"User-Agent": settings.user_agent}) as client:
            await self._load_robots_txt(client)

            frontier = [self.start_url]
            self.queued.add(self.start_url)

            while frontier and len(self.visited) < self.max_pages:
                batch = frontier[: self.max_concurrent]
                frontier = frontier[self.max_concurrent:]

                fetchable = []
                for url in batch:
                    if url in self.visited:
                        continue
                    if not self._allowed_by_robots(url):
                        logger.warning(f"Blocked by robots.txt, skipping: {url}")
                        self.visited.add(url)
                        self.results.append(PageData(url=url, status="skipped", error="Disallowed by robots.txt"))
                        continue
                    fetchable.append(url)

                if not fetchable:
                    continue

                pages = await asyncio.gather(*[self._fetch_page(client, url) for url in fetchable])

                for page in pages:
                    self.visited.add(page.url)
                    self.results.append(page)

                    if page.status != "ok":
                        logger.warning(f"Skipped {page.url}: {page.error}")
                        continue

                    for link in page.links:
                        room_left = len(self.visited) + len(self.queued) < self.max_pages
                        if (
                            room_left
                            and link not in self.visited
                            and link not in self.queued
                            and self._is_same_domain(link)
                            and self._is_html_candidate(link)
                            and self._path_allowed(link)
                        ):
                            frontier.append(link)
                            self.queued.add(link)

                if self.progress_callback:
                    await self.progress_callback(len(self.visited), len(frontier))

            return self.results
