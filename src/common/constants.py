"""Compliance strings later phases are not allowed to weaken."""

DISCLAIMER = "Facts-only. No investment advice."

LAST_UPDATED_FOOTER_TEMPLATE = "Last updated from sources: {date}"

AMFI_EDUCATION_URL = "https://www.amfiindia.com/investor"
SEBI_EDUCATION_URL = "https://investor.sebi.gov.in/"
ELSS_URL = "https://investor.sebi.gov.in/elss.html"

# These ten pages are scraped and cited. Any other groww.in path stays denied.
SCHEME_SOURCE_URLS: tuple[str, ...] = (
    "https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth",
    "https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth",
    "https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth",
    "https://groww.in/mutual-funds/hdfc-silver-etf-fof-direct-growth",
    "https://groww.in/mutual-funds/hdfc-multi-cap-fund-direct-growth",
    "https://groww.in/mutual-funds/icici-prudential-small-cap-fund-direct-growth",
    "https://groww.in/mutual-funds/icici-prudential-large-cap-fund-direct-growth",
    "https://groww.in/mutual-funds/icici-prudential-silver-etf-fof-direct-growth",
    "https://groww.in/mutual-funds/icici-prudential-mid-cap-direct-plan-growth",
    "https://groww.in/mutual-funds/icici-prudential-flexi-cap-fund-direct-growth",
)

HDFC_FACTSHEET_URL = "https://www.hdfcfund.com/mutual-funds/factsheets"

# Link-only. The fetcher must not request these.
SCHEME_FACTSHEET_URLS: dict[str, str] = {
    "hdfc-mid-cap-fund-direct-growth": HDFC_FACTSHEET_URL,
    "hdfc-small-cap-fund-direct-growth": HDFC_FACTSHEET_URL,
    "hdfc-large-cap-fund-direct-growth": HDFC_FACTSHEET_URL,
    "hdfc-silver-etf-fof-direct-growth": HDFC_FACTSHEET_URL,
    "hdfc-multi-cap-fund-direct-growth": HDFC_FACTSHEET_URL,
    "icici-prudential-small-cap-fund-direct-growth": (
        "https://www.icicipruamc.com/blob/knowledgecentre/factsheet-schemes/"
        "Schemes/1.%20Equity%20Schemes/ICICI%20Prudential%20Small%20Cap%20Fund.pdf"
    ),
    "icici-prudential-large-cap-fund-direct-growth": (
        "https://www.icicipruamc.com/blob/knowledgecentre/factsheet-schemes/"
        "Schemes/1.%20Equity%20Schemes/ICICI%20Prudential%20Large%20Cap%20Fund.pdf"
    ),
    "icici-prudential-silver-etf-fof-direct-growth": (
        "https://www.icicipruamc.com/blob/knowledgecentre/factsheet-schemes/"
        "Schemes/3.%20Fund%20Of%20Funds%20Schemes/ICICI%20Prudential%20Silver%20ETF%20FOF.pdf"
    ),
    "icici-prudential-mid-cap-direct-plan-growth": (
        "https://www.icicipruamc.com/blob/knowledgecentre/factsheet-schemes/"
        "Schemes/1.%20Equity%20Schemes/ICICI%20Prudential%20Mid%20Cap%20Fund.pdf"
    ),
    "icici-prudential-flexi-cap-fund-direct-growth": (
        "https://www.icicipruamc.com/blob/knowledgecentre/factsheet-schemes/"
        "Schemes/1.%20Equity%20Schemes/ICICI%20Prudential%20Flexi%20Cap%20Fund.pdf"
    ),
}

FACTSHEET_URLS: tuple[str, ...] = tuple(dict.fromkeys(SCHEME_FACTSHEET_URLS.values()))

# Static refusal / education redirects only. Never fetch or index these as answer corpus.
CAMS_URL = "https://www.camsonline.com/"
REFUSAL_EDUCATION_URLS: tuple[str, ...] = (
    ELSS_URL,
    AMFI_EDUCATION_URL,
    SEBI_EDUCATION_URL,
    CAMS_URL,
)

# Backward-compatible alias for older imports; same as REFUSAL_EDUCATION_URLS without CAMS.
PROCESS_SOURCE_URLS: tuple[str, ...] = (
    ELSS_URL,
    AMFI_EDUCATION_URL,
    SEBI_EDUCATION_URL,
)

# AMC hosts are citable for performance redirects only. The fetcher refuses them before any request.
AMC_NO_FETCH_HOSTS: tuple[str, ...] = ("hdfcfund.com", "icicipruamc.com")

# groww.in is not host-denied. is_citation_allowed limits it to SCHEME_SOURCE_URLS.
DENIED_CITATION_HOSTS: tuple[str, ...] = ()


def last_updated_footer(date: str) -> str:
    """Footer required on every answer. `date` is YYYY-MM-DD."""
    return LAST_UPDATED_FOOTER_TEMPLATE.format(date=date)
