"""SEC facts with explicit period alignment, provenance and missing values."""

import asyncio
import hashlib
import time
from datetime import UTC, date, datetime

import httpx

from .config import Settings
from .market import MarketError
from .storage import Store

METRICS = {
    "revenue": ("USD", ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet", "RevenueFromContractWithCustomerIncludingAssessedTax"]),
    "net_income": ("USD", ["NetIncomeLoss", "ProfitLoss"]),
    "operating_income": ("USD", ["OperatingIncomeLoss"]),
    "diluted_eps": ("USD/shares", ["EarningsPerShareDiluted"]),
    "assets": ("USD", ["Assets"]),
    "liabilities": ("USD", ["Liabilities"]),
    "equity": ("USD", ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"]),
    "cash": ("USD", ["CashAndCashEquivalentsAtCarryingValue"]),
    "operating_cash_flow": ("USD", ["NetCashProvidedByUsedInOperatingActivities"]),
    "capex": ("USD", ["PaymentsToAcquirePropertyPlantAndEquipment"]),
    "shares": ("shares", ["CommonStockSharesOutstanding"]),
}
INSTANT = {"assets", "liabilities", "equity", "cash", "shares"}


def source(url: str, label: str, provider: str, as_of: str | None, fetched_at: str, stale=False) -> dict:
    return {"id": "s_" + hashlib.sha256(url.encode()).hexdigest()[:12], "url": url,
            "label": label, "provider": provider, "as_of": as_of,
            "fetched_at": fetched_at, "stale": stale}


def filing_url(cik: int, accession: str, document: str | None = None) -> str:
    root = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/"
    return root + (document or f"{accession}-index.html")


def collect_facts(raw: dict, metric: str, kind: str) -> dict:
    """Use the latest filed comparative for each exact duration/instant; tag priority breaks ties."""
    unit, tags = METRICS[metric]
    found = {}
    for priority, tag in enumerate(tags):
        for fact in raw.get("facts", {}).get("us-gaap", {}).get(tag, {}).get("units", {}).get(unit, []):
            if fact.get("form") not in ("10-K", "10-K/A", "10-Q", "10-Q/A", "20-F", "20-F/A", "40-F"):
                continue
            if not all(fact.get(k) for k in ("end", "filed", "accn")) or not isinstance(fact.get("val"), (int, float)):
                continue
            if fact["filed"] > date.today().isoformat() or fact["end"] > date.today().isoformat():
                continue
            start = fact.get("start")
            if kind == "instant":
                if start:
                    continue
                key = fact["end"]
            else:
                if not start:
                    continue
                days = (date.fromisoformat(fact["end"]) - date.fromisoformat(start)).days + 1
                if not ((kind == "annual" and 300 <= days <= 400) or (kind == "quarter" and 75 <= days <= 105)):
                    continue
                key = (start, fact["end"])
            score = (fact["filed"], -priority, fact["accn"])
            if key not in found or score > found[key][0]:
                found[key] = (score, {"value": fact["val"], "start": start, "end": fact["end"],
                    "filed": fact["filed"], "accession": fact["accn"], "form": fact["form"], "tag": tag, "unit": unit})
    return {key: value[1] for key, value in found.items()}


def anchored_periods(*metrics: dict) -> list[tuple[str, str]]:
    chosen = {}
    for points in metrics:
        for period in sorted(points, key=lambda p: (p[1], points[p]["filed"], -date.fromisoformat(p[0]).toordinal()), reverse=True):
            chosen.setdefault(period[1], period)
    return sorted(chosen.values(), key=lambda p: p[1], reverse=True)


def statements(raw: dict, cik: int, fetched_at: str, stale: bool) -> dict:
    annual = {m: collect_facts(raw, m, "instant" if m in INSTANT else "annual") for m in METRICS}
    quarterly = {m: collect_facts(raw, m, "quarter") for m in ("revenue", "net_income", "diluted_eps")}
    chosen = anchored_periods(annual["revenue"], annual["net_income"])
    sources = {}

    def attach(fact):
        if fact is None:
            return None
        url = filing_url(cik, fact["accession"])
        citation = source(url, f"SEC {fact['form']} · filed {fact['filed']}", "SEC EDGAR", fact["filed"], fetched_at, stale)
        sources[citation["id"]] = citation
        return {**fact, "source_id": citation["id"]}

    rows = []
    for start, end in chosen[:6]:
        values = {metric: attach(points.get(end if metric in INSTANT else (start, end))) for metric, points in annual.items()}
        revenue, income, ocf, capex = [values[m]["value"] if values[m] else None for m in ("revenue", "net_income", "operating_cash_flow", "capex")]
        values["net_margin_percent"] = income / revenue * 100 if income is not None and revenue and revenue > 0 else None
        values["free_cash_flow"] = ocf - capex if ocf is not None and capex is not None else None
        rows.append({"start": start, "end": end, "values": values})
    for row in rows:
        previous = next((r for r in rows if 300 <= (date.fromisoformat(row["end"]) - date.fromisoformat(r["end"])).days <= 430), None)
        current = row["values"]["revenue"]
        prior = previous["values"]["revenue"] if previous else None
        row["values"]["revenue_growth_percent"] = (current["value"] / prior["value"] - 1) * 100 if current and prior and prior["value"] > 0 else None
    quarter_periods = anchored_periods(quarterly["revenue"], quarterly["net_income"], quarterly["diluted_eps"])
    quarters, seen = [], set()
    for start, end in quarter_periods:
        if end in seen:
            continue
        seen.add(end)
        quarters.append({"start": start, "end": end, "values": {m: attach(p.get((start, end))) for m, p in quarterly.items()}})
        if len(quarters) == 8:
            break
    shares = attach(annual["shares"][max(annual["shares"])]) if annual["shares"] else None
    return {"annual": rows, "quarterly": quarters, "latest_shares": shares, "sources": list(sources.values())}


class SEC:
    def __init__(self, settings: Settings, store: Store, client: httpx.AsyncClient):
        self.settings, self.store, self.client = settings, store, client
        self._lock = asyncio.Lock()
        self._last_request = 0.0

    async def _get(self, url: str, ttl: int) -> tuple[dict, bool, str]:
        key = "sec:" + url
        async with self._lock:
            if cached := self.store.get(key, ttl):
                return cached["data"], False, cached["fetched_at"]
            if "@" not in self.settings.sec_user_agent:
                raise MarketError("Set SEC_USER_AGENT in .env to an application name and real contact email.", 503)
            await asyncio.sleep(max(0, .55 - (time.monotonic() - self._last_request)))
            self._last_request = time.monotonic()
            try:
                response = await self.client.get(url, headers={"User-Agent": self.settings.sec_user_agent,
                    "Accept-Encoding": "gzip, deflate"}, timeout=35)
                if response.status_code == 404:
                    raise MarketError("No SEC company facts are available for this issuer.", 404)
                response.raise_for_status()
                data = response.json()
            except (httpx.HTTPError, ValueError):
                if old := self.store.get(key):
                    return old["data"], True, old["fetched_at"]
                raise MarketError("SEC data is unavailable or access was rate-limited. Please retry later.", 503) from None
            stamp = datetime.now(UTC).isoformat()
            self.store.put(key, {"data": data, "fetched_at": stamp})
            return data, False, stamp

    async def financials(self, symbol: str) -> dict:
        directory, stale_index, _ = await self._get("https://www.sec.gov/files/company_tickers_exchange.json", 86400)
        index = [dict(zip(directory["fields"], row)) for row in directory["data"]]
        issuer = next((row for row in index if row["ticker"].upper() == symbol), None)
        if issuer is None:
            return {"symbol": symbol, "available": False, "annual": [], "quarterly": [], "sources": [],
                    "warnings": ["No matching SEC issuer. ETFs and some listings do not have operating-company financial statements."]}
        cik = int(issuer["cik"])
        facts_url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010}.json"
        submissions_url = f"https://data.sec.gov/submissions/CIK{cik:010}.json"
        try:
            raw, stale_facts, fetched = await self._get(facts_url, 21600)
        except MarketError as exc:
            if exc.status != 404:
                raise
            return {"symbol": symbol, "available": False, "annual": [], "quarterly": [], "sources": [], "warnings": [exc.message]}
        stale = stale_index or stale_facts
        result = statements(raw, cik, fetched, stale)
        warnings = []
        if stale:
            warnings.append("SEC data refresh failed; financials use explicitly dated cached filings.")
        if not result["annual"]:
            warnings.append("No supported annual US-GAAP facts found. IFRS/custom taxonomy facts are not normalized in this demo.")
        try:
            filings, stale_filings, filings_at = await self._get(submissions_url, 3600)
            recent = filings.get("filings", {}).get("recent", {})
            latest = []
            for i, form in enumerate(recent.get("form", [])):
                if form not in ("10-K", "10-Q", "8-K", "20-F", "6-K"):
                    continue
                accession = recent["accessionNumber"][i]
                url = filing_url(cik, accession, recent["primaryDocument"][i])
                latest.append({"form": form, "filed": recent["filingDate"][i],
                               "period": recent["reportDate"][i], "url": url})
                if len(latest) == 6:
                    break
            company = {"name": filings.get("name", issuer["name"]), "sic_description": filings.get("sicDescription"),
                       "fiscal_year_end": filings.get("fiscalYearEnd"), "filings": latest}
            result["sources"].append(source(submissions_url, f"{symbol} SEC filing history", "SEC EDGAR", latest[0]["filed"] if latest else None, filings_at, stale_filings))
            if stale_filings:
                warnings.append("Filing history is cached because SEC refresh failed.")
        except MarketError as exc:
            company = {"name": issuer["name"], "filings": []}
            warnings.append(exc.message)
        result["sources"].append(source(facts_url, f"{symbol} SEC company facts", "SEC EDGAR",
                                        result["annual"][0]["end"] if result["annual"] else None, fetched, stale))
        return {"symbol": symbol, "cik": cik, "available": bool(result["annual"]), "company": company,
                **result, "fetched_at": fetched, "stale": stale, "warnings": warnings}
