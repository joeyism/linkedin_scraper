"""Batch scraping helpers for the linkedin-scraper CLI."""

from __future__ import annotations

import asyncio
import csv
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from ..core.exceptions import RateLimitError
from .errors import CliUsageError
from .session import validate_target_url


def normalize_batch_target(command: str, raw: str) -> str:
    """Normalize a bare username/handle or URL into a full LinkedIn URL."""
    value = raw.strip()
    if value.startswith("http://") or value.startswith("https://"):
        return value
    handle = value.strip("/")
    if command == "person":
        return f"https://www.linkedin.com/in/{handle}/"
    if command == "company":
        return f"https://www.linkedin.com/company/{handle}/"
    return value


def load_batch_targets(command: str, input_file: str) -> List[str]:
    """Load and validate target URLs/usernames from a .txt or .csv file."""
    path = Path(input_file)
    if not path.is_file():
        raise CliUsageError(f"Input file not found: {input_file}")

    raw_items: List[str] = []
    if path.suffix.lower() == ".csv":
        with path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            rows = list(reader)
        if rows:
            header = [col.strip().lower() for col in rows[0]]
            col_idx = 0
            for candidate in ("url", "username", "handle", "company", "profile"):
                if candidate in header:
                    col_idx = header.index(candidate)
                    rows = rows[1:]
                    break
            for row in rows:
                if row and col_idx < len(row):
                    val = row[col_idx].strip()
                    if val and not val.startswith("#"):
                        raw_items.append(val)
    else:
        for line in path.read_text(encoding="utf-8").splitlines():
            val = line.strip()
            if val and not val.startswith("#"):
                raw_items.append(val)

    if not raw_items:
        raise CliUsageError(f"No targets found in input file: {input_file}")

    urls: List[str] = []
    for item in raw_items:
        url = normalize_batch_target(command, item)
        validate_target_url(command, url)
        urls.append(url)
    return urls


async def run_batch_scrape(
    scraper: Any,
    urls: List[str],
    delay: float = 3.0,
    verbose: bool = False,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]], Optional[str]]:
    """Scrape multiple URLs sequentially using a shared scraper instance.

    Stops early if a RateLimitError is encountered so partial results are preserved.
    """
    results: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []
    stop_reason: Optional[str] = None

    total = len(urls)
    for idx, url in enumerate(urls, start=1):
        if verbose:
            sys.stderr.write(f"[{idx}/{total}] Scraping {url}\n")
            sys.stderr.flush()
        try:
            item = await scraper.scrape(url)
            results.append(item.to_dict())
        except RateLimitError as exc:
            errors.append({"url": url, "error": str(exc)})
            stop_reason = "rate_limited"
            if verbose:
                sys.stderr.write(f"[{idx}/{total}] Rate limited; stopping batch.\n")
                sys.stderr.flush()
            break
        except Exception as exc:
            errors.append({"url": url, "error": str(exc)})
            if verbose:
                sys.stderr.write(f"[{idx}/{total}] Error: {exc}\n")
                sys.stderr.flush()

        if idx < total and delay > 0:
            await asyncio.sleep(delay)

    return results, errors, stop_reason


def load_seen_urls(state_file: str) -> Set[str]:
    """Load previously scraped profile URLs from a JSON state file."""
    path = Path(state_file)
    if not path.is_file():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return {str(u) for u in data}
    except Exception:
        pass
    return set()


def save_seen_urls(state_file: str, seen_urls: Set[str]) -> None:
    """Persist scraped profile URLs to a JSON state file."""
    path = Path(state_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(sorted(seen_urls), indent=2) + "\n", encoding="utf-8"
    )


async def discover_network_profiles(
    page: Any,
    limit: int = 50,
    seen_urls: Optional[Set[str]] = None,
    max_scrolls: int = 10,
) -> List[str]:
    """Discover public profile URLs from LinkedIn's My Network page."""
    seen = seen_urls or set()
    discovered: List[str] = []
    discovered_set: Set[str] = set()

    await page.goto(
        "https://www.linkedin.com/mynetwork/grow/",
        wait_until="domcontentloaded",
    )
    await asyncio.sleep(2.0)

    for _ in range(max_scrolls):
        hrefs = await page.evaluate(
            """() => Array.from(document.querySelectorAll('a[href*="/in/"]'))
                .map(a => a.href.split('?')[0])"""
        )
        for href in hrefs or []:
            match = re.match(r"^(https://www\.linkedin\.com/in/[^/]+/?)", href)
            if not match:
                continue
            clean_url = match.group(1).rstrip("/") + "/"
            if clean_url not in seen and clean_url not in discovered_set:
                discovered_set.add(clean_url)
                discovered.append(clean_url)
                if len(discovered) >= limit:
                    return discovered

        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await asyncio.sleep(1.5)

    return discovered
