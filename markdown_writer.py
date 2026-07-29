"""
Turns a list of scraped PageData objects into a single consolidated
Markdown file, complete with a table of contents.
"""

import os
import re
from datetime import datetime

from config import settings


def sanitize_filename(name: str) -> str:
    """Strip anything unsafe for the filesystem, keep letters, numbers, dots, dashes, underscores, spaces."""
    name = re.sub(r"[^\w\-. ]", "_", name)
    name = name.strip()
    return name or "output.md"


def slugify(text: str) -> str:
    slug = re.sub(r"[^\w\s-]", "", text.lower())
    slug = re.sub(r"[\s_-]+", "-", slug).strip("-")
    return slug or "section"


def generate_markdown(start_url: str, pages, output_filename: str) -> str:
    os.makedirs(settings.output_dir, exist_ok=True)
    safe_name = sanitize_filename(output_filename)
    filepath = os.path.join(settings.output_dir, safe_name)

    successful = [p for p in pages if p.status == "ok"]
    failed = [p for p in pages if p.status != "ok"]

    used_slugs = set()
    slug_by_url = {}
    for page in successful:
        base_slug = slugify(page.title or page.url)
        slug = base_slug
        counter = 2
        while slug in used_slugs:
            slug = f"{base_slug}-{counter}"
            counter += 1
        used_slugs.add(slug)
        slug_by_url[page.url] = slug

    lines = []
    lines.append(f"# Scrape Report: {start_url}")
    lines.append("")
    lines.append(f"Generated: {datetime.utcnow().isoformat()}Z")
    lines.append("")
    lines.append(f"Pages scraped successfully: {len(successful)}")
    lines.append(f"Pages failed or skipped: {len(failed)}")
    lines.append("")
    lines.append("## Table of Contents")
    lines.append("")
    for page in successful:
        title = page.title or page.url
        lines.append(f"- [{title}](#{slug_by_url[page.url]})")
    lines.append("")
    lines.append("---")
    lines.append("")

    for page in successful:
        lines.append(f"## {page.title or page.url}")
        lines.append(f'<a id="{slug_by_url[page.url]}"></a>')
        lines.append("")
        lines.append(f"**URL:** {page.url}")
        if page.meta_description:
            lines.append(f"**Meta Description:** {page.meta_description}")
        lines.append("")

        if page.headings:
            lines.append("**Headings:**")
            lines.append("")
            for level, text in page.headings:
                indent = "  " * (level - 1)
                lines.append(f"{indent}- H{level}: {text}")
            lines.append("")

        lines.append("**Content:**")
        lines.append("")
        lines.append(page.text_content or "_No text content extracted._")
        lines.append("")
        lines.append("---")
        lines.append("")

    if failed:
        lines.append("## Failed or Skipped Pages")
        lines.append("")
        for page in failed:
            lines.append(f"- {page.url} [{page.status}]: {page.error}")
        lines.append("")

    with open(filepath, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    return filepath
