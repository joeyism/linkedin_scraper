"""Tests for CLI batch scraping helpers and parser options."""

import pytest

from linkedin_scraper.cli.batch import (
    load_batch_targets,
    normalize_batch_target,
    run_batch_scrape,
)
from linkedin_scraper.cli.errors import CliUsageError
from linkedin_scraper.cli.parser import build_parser
from linkedin_scraper.core.exceptions import ProfileNotFoundError, RateLimitError


def test_normalize_batch_target():
    assert (
        normalize_batch_target("person", "williamhgates")
        == "https://www.linkedin.com/in/williamhgates/"
    )
    assert (
        normalize_batch_target("company", "microsoft")
        == "https://www.linkedin.com/company/microsoft/"
    )
    assert (
        normalize_batch_target("person", "https://www.linkedin.com/in/foo/")
        == "https://www.linkedin.com/in/foo/"
    )


def test_load_batch_targets_txt(tmp_path):
    txt = tmp_path / "people.txt"
    txt.write_text(
        "# comment\n\nwilliamhgates\nhttps://www.linkedin.com/in/satyanadella/\n",
        encoding="utf-8",
    )
    urls = load_batch_targets("person", str(txt))
    assert urls == [
        "https://www.linkedin.com/in/williamhgates/",
        "https://www.linkedin.com/in/satyanadella/",
    ]


def test_load_batch_targets_csv(tmp_path):
    csv_file = tmp_path / "companies.csv"
    csv_file.write_text(
        "name,url\nMicrosoft,microsoft\nGoogle,https://www.linkedin.com/company/google/\n",
        encoding="utf-8",
    )
    urls = load_batch_targets("company", str(csv_file))
    assert urls == [
        "https://www.linkedin.com/company/microsoft/",
        "https://www.linkedin.com/company/google/",
    ]


def test_load_batch_targets_missing_or_empty(tmp_path):
    with pytest.raises(CliUsageError):
        load_batch_targets("person", str(tmp_path / "missing.txt"))

    empty = tmp_path / "empty.txt"
    empty.write_text("# only comments\n\n", encoding="utf-8")
    with pytest.raises(CliUsageError):
        load_batch_targets("person", str(empty))


@pytest.mark.asyncio
async def test_run_batch_scrape_handles_errors_and_rate_limit():
    class FakeResult:
        def __init__(self, url):
            self.url = url

        def to_dict(self):
            return {"url": self.url}

    class FakeScraper:
        async def scrape(self, url):
            if "missing" in url:
                raise ProfileNotFoundError("not found")
            if "ratelimit" in url:
                raise RateLimitError("too many requests")
            return FakeResult(url)

    urls = [
        "https://www.linkedin.com/in/ok1/",
        "https://www.linkedin.com/in/missing/",
        "https://www.linkedin.com/in/ratelimit/",
        "https://www.linkedin.com/in/never-reached/",
    ]
    results, errors, stop_reason = await run_batch_scrape(
        FakeScraper(), urls, delay=0.0, verbose=False
    )
    assert results == [{"url": "https://www.linkedin.com/in/ok1/"}]
    assert len(errors) == 2
    assert stop_reason == "rate_limited"


def test_parser_batch_flags():
    parser = build_parser()
    args = parser.parse_args(
        ["person", "--input-file", "users.txt", "--delay", "5.0"]
    )
    assert args.command == "person"
    assert args.url is None
    assert args.input_file == "users.txt"
    assert args.delay == 5.0
