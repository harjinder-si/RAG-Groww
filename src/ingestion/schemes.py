"""The 10 Groww scheme pages that are scraped and cited.

Factsheet / portal URLs are stored for performance answers and are not fetch targets.
AMFI / SEBI / CAMS education links stay in constants for refusals and are not registered here.
"""

from __future__ import annotations

from src.common.config import is_citation_allowed, is_fetch_target
from src.common.constants import SCHEME_FACTSHEET_URLS, SCHEME_SOURCE_URLS
from src.common.schemas import PerformancePolicy, SchemeSource, SourceRegistry

_SCHEME_ROWS: tuple[dict[str, str], ...] = (
    {
        "scheme_id": "hdfc-mid-cap-fund-direct-growth",
        "scheme_name": "HDFC Mid Cap Fund Direct Growth",
        "amc": "HDFC",
        "category": "Mid Cap",
        "source_url": "https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth",
    },
    {
        "scheme_id": "hdfc-small-cap-fund-direct-growth",
        "scheme_name": "HDFC Small Cap Fund Direct Growth",
        "amc": "HDFC",
        "category": "Small Cap",
        "source_url": "https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth",
    },
    {
        "scheme_id": "hdfc-large-cap-fund-direct-growth",
        "scheme_name": "HDFC Large Cap Fund Direct Growth",
        "amc": "HDFC",
        "category": "Large Cap",
        "source_url": "https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth",
    },
    {
        "scheme_id": "hdfc-silver-etf-fof-direct-growth",
        "scheme_name": "HDFC Silver ETF FOF Direct Growth",
        "amc": "HDFC",
        "category": "Silver ETF FOF",
        "source_url": "https://groww.in/mutual-funds/hdfc-silver-etf-fof-direct-growth",
    },
    {
        "scheme_id": "hdfc-multi-cap-fund-direct-growth",
        "scheme_name": "HDFC Multi Cap Fund Direct Growth",
        "amc": "HDFC",
        "category": "Multi Cap",
        "source_url": "https://groww.in/mutual-funds/hdfc-multi-cap-fund-direct-growth",
    },
    {
        "scheme_id": "icici-prudential-small-cap-fund-direct-growth",
        "scheme_name": "ICICI Prudential Small Cap Fund Direct Growth",
        "amc": "ICICI Prudential",
        "category": "Small Cap",
        "source_url": "https://groww.in/mutual-funds/icici-prudential-small-cap-fund-direct-growth",
    },
    {
        "scheme_id": "icici-prudential-large-cap-fund-direct-growth",
        "scheme_name": "ICICI Prudential Large Cap Fund Direct Growth",
        "amc": "ICICI Prudential",
        "category": "Large Cap",
        "source_url": "https://groww.in/mutual-funds/icici-prudential-large-cap-fund-direct-growth",
    },
    {
        "scheme_id": "icici-prudential-silver-etf-fof-direct-growth",
        "scheme_name": "ICICI Prudential Silver ETF FOF Direct Growth",
        "amc": "ICICI Prudential",
        "category": "Silver ETF FOF",
        "source_url": "https://groww.in/mutual-funds/icici-prudential-silver-etf-fof-direct-growth",
    },
    {
        "scheme_id": "icici-prudential-mid-cap-direct-plan-growth",
        "scheme_name": "ICICI Prudential Mid Cap Direct Plan Growth",
        "amc": "ICICI Prudential",
        "category": "Mid Cap",
        "source_url": "https://groww.in/mutual-funds/icici-prudential-mid-cap-direct-plan-growth",
    },
    {
        "scheme_id": "icici-prudential-flexi-cap-fund-direct-growth",
        "scheme_name": "ICICI Prudential Flexi Cap Fund Direct Growth",
        "amc": "ICICI Prudential",
        "category": "Flexi Cap",
        "source_url": "https://groww.in/mutual-funds/icici-prudential-flexi-cap-fund-direct-growth",
    },
)


def build_source_registry() -> SourceRegistry:
    schemes = []
    for row in _SCHEME_ROWS:
        source_url = row["source_url"]
        factsheet_url = SCHEME_FACTSHEET_URLS[row["scheme_id"]]
        if source_url not in SCHEME_SOURCE_URLS:
            raise ValueError(f"{row['scheme_id']} is not one of the ten Groww scheme URLs")
        if not is_fetch_target(source_url):
            raise ValueError(f"{row['scheme_id']} is not a fetch target")
        if is_fetch_target(factsheet_url):
            raise ValueError(f"{row['scheme_id']} factsheet must not be fetched")
        schemes.append(
            SchemeSource(
                scheme_id=row["scheme_id"],
                scheme_name=row["scheme_name"],
                amc=row["amc"],
                category=row["category"],
                reference_url=source_url,
                source_url=source_url,
                source_type="groww_page",
                allowed=is_citation_allowed(source_url),
                gap=None,
                performance=PerformancePolicy(factsheet_url=factsheet_url),
            )
        )
    return SourceRegistry(schemes=schemes, shared_documents=[])
