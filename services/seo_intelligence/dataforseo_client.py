import time

from shared.secrets import get_dataforseo_creds
from shared.dfs_client.call_log import record_dfs_call_sync, extract_cost
from shared.cost_guard import BudgetExceeded, dfs_call_estimate_usd
from shared import provider_circuit
from shared.llm_client import connections as conn_registry
import httpx
import structlog

from .search_history import MonthlyBuffer, monthly_from_answer, monthly_from_results
from .seed_builder import rank_keyword_ideas

logger = structlog.get_logger()

DATAFORSEO_BASE = "https://api.dataforseo.com/v3"

# AA-197: defaults kept only as fallbacks; callers pass buyer-market resolved values.
DEFAULT_LOCATION_CODE = 2840          # United States
DEFAULT_LOCATION_NAME = "United States"
DEFAULT_LANGUAGE_CODE = "en"

DFS_OK = 20000
# AA-779 (B) — the `shared.dfs_call_log.endpoint` label of the admin SERP top-up's deep-PAA calls, so
# their spend can be summed on its own (the top-up's $3 cap is across every run).
SERP_PAA_DEEP_ENDPOINT = "serp_advanced_paa_deep"
# AA-647 — HTTP statuses / DFS status-code families that mean "every further call will fail too"
# (auth or payment). Anything else is a failure of this one call only.
_FATAL_HTTP = {401, 402, 403}
_FATAL_DFS_PREFIX = "402"


def _fatal_code(code) -> bool:
    """Auth (provider_circuit.DFS_AUTH_CODES) or payment (402xx). The other 401xx fail one task only: 40102 is "no
    search results"."""
    return str(code).startswith(_FATAL_DFS_PREFIX) or code in provider_circuit.DFS_AUTH_CODES


# AA-642 (S263 L2, B1): DataForSEO's row in shared.llm_provider_connection. Its ``enabled`` is the admin switch (read
# before every live call, cached 30 s, connections.provider_enabled); the outcome of a call goes to its access_state.
DFS_CONNECTION_KEY = "dataforseo"
# AA-1055: the shared.dfs_call_log stage of the free balance read, whoever asks (a research job, the daily check): it is
# no stage's purchase, so it never takes the caller's stage nor the bound job's kind.
BALANCE_STAGE = "dfs_balance"


class DFSCallError(Exception):
    """AA-647 — a DataForSEO call that did not return a usable answer (HTTP error, or HTTP 200 with a
    non-20000 status in the body). `fatal=True` means auth/payment trouble: stop the whole run
    instead of retrying the next keyword. Callers must NOT cache anything for a failed call."""

    def __init__(self, message: str, fatal: bool = False, status_code: int | None = None):
        super().__init__(message, fatal, status_code)
        self.message = message
        self.fatal = fatal
        self.status_code = status_code

    def __str__(self) -> str:
        return self.message


def _dfs_status_error(data: dict, task_ok: tuple[int, ...] = (DFS_OK,)) -> DFSCallError | None:
    """Return a DFSCallError when a 200 response carries a failed top-level or task status.

    AA-1055: ``task_ok`` lists the task status codes that are not a failure. A live call answers 20000; a Standard
    queue ``task_post`` answers 20100 ("Task Created") for every task it accepted (services/seo_intelligence/
    dfs_queue.py). Every task of the body is read (a queue post carries up to 100), the top level must be 20000."""
    if not isinstance(data, dict):
        return DFSCallError("DataForSEO returned a non-object body")
    top = data.get("status_code")
    if top is not None and top != DFS_OK:
        return DFSCallError(f"DataForSEO status {top}: {data.get('status_message')}",
                            fatal=_fatal_code(top), status_code=top)
    for task in data.get("tasks") or []:
        if not isinstance(task, dict):
            continue
        code = task.get("status_code")
        if code is not None and code not in task_ok:
            message = task.get("status_message") or data.get("status_message")
            return DFSCallError(f"DataForSEO status {code}: {message}",
                                fatal=_fatal_code(code), status_code=code)
    return None


def access_state_of(err: DFSCallError) -> str | None:
    """The lasting access_state a failed call proves: payment (HTTP 402 / DFS 402xx) = quota_exhausted, auth (401 / 403
    / DFS 40100, 40104) = access_denied; any other failure proves nothing lasting (None)."""
    if not err.fatal or err.status_code is None:
        return None
    return "quota_exhausted" if str(err.status_code).startswith("402") else "access_denied"


def as_dfs_error(exc: Exception) -> DFSCallError:
    """Wrap a transport/HTTP exception, classifying 401/402/403 as fatal."""
    if isinstance(exc, DFSCallError):
        return exc
    status = getattr(getattr(exc, "response", None), "status_code", None)
    return DFSCallError(f"DataForSEO request failed: {exc}", fatal=status in _FATAL_HTTP,
                        status_code=status)


async def _note_circuit(status_err: DFSCallError | None) -> None:
    """AA-1025 B3: the outcome of an answered call on the shared circuit. A 20000 body, or a body code that refuses
    only this request (a bad keyword or field, 40101 search engine error, 40102 no results), is a success; 40100 /
    40104, 402xx and 5xxxx count as failures (provider_circuit.failure_class)."""
    cls = None if status_err is None else provider_circuit.failure_class(status_err.status_code)
    if cls is None:
        await provider_circuit.record_success(DFS_CONNECTION_KEY)
    else:
        await provider_circuit.record_failure(DFS_CONNECTION_KEY, cls, str(status_err))


class DataForSEOClient:
    def __init__(self, login: str = None, password: str = None,
                 tenant_id: str = None, tour_id: str = None, budget=None, stage: str = None):
        if not login or not password:
            login, password = get_dataforseo_creds()
        self.login    = login
        self.password = password
        # AA-649 — optional shared.cost_guard.RunBudget. When set, every paid call is checked
        # BEFORE it is sent (BudgetExceeded) and charged with the real response cost after.
        self.budget = budget
        # AA-618 — optional attribution context for shared.dfs_call_log. Set by the caller that
        # has it in scope (process_seo has tenant_id+tour_id; segment_research/research have
        # neither meaningfully — platform-wide). Every live HTTP method below logs one row with
        # the real DFS `cost` from the response; cache hits are logged by the caller instead.
        self.tenant_id = tenant_id
        self.tour_id   = tour_id
        # AA-804 (ledger v2): the pipeline stage that asked (shared.dfs_call_log.stage), when the caller says.
        self.stage = stage
        # AA-642 (S0): why the last fetch_all stopped before its last sub-call ({"reason": "budget" | "fatal",
        # "error": ..., "at": <step>}), None when it ran every step. A stopped result is partial: never cache it.
        self.last_stop: dict | None = None
        # AA-1055: why the caller buys (e.g. {"job": "segment_research", "tier": "serp"}), written to the meta of
        # every shared.dfs_call_log row this client writes. None = no meta (the old rows).
        self.meta: dict | None = None
        # AA-1122: the 12 monthly volumes (monthly_searches) of every Google Ads answer this client parsed, per
        # (location, keyword), until the caller that stores the volumes writes them to the history
        # (search_history.write; acp_contract.search_volume_monthly, never overwritten).
        self.monthly = MonthlyBuffer()

    def _log_live(self, endpoint: str, response: dict, keyword: str = None,
                  location_code: int = None, keyword_count: int = None, latency_ms: int = None,
                  task_ok: tuple[int, ...] = (DFS_OK,), meta: dict = None, stage: str = None) -> None:
        """AA-618 — record one live DFS call (fetched_live=True) with the real cost from the
        response. Fire-and-forget; never raises into the fetch path. AA-804: with its latency, and a body whose
        status is not 20000 is written as refused (auth / payment) or error, with the DFS message.
        AA-1055: ``task_ok`` = the task codes that are a success (a queue post: 20100); ``meta`` is merged over the
        client's ``meta``; ``stage`` overrides the client's (the balance read)."""
        cost = extract_cost(response)
        if self.budget is not None:
            self.budget.charge(cost if cost is not None else dfs_call_estimate_usd().get(endpoint, 0.0))
        status_err = _dfs_status_error(response, task_ok)
        merged = {**(self.meta or {}), **(meta or {})} or None
        kwargs = {"meta": merged} if merged else {}
        record_dfs_call_sync(
            endpoint=endpoint, fetched_live=True, cost_usd=cost,
            tenant_id=self.tenant_id, tour_id=self.tour_id, keyword=keyword,
            location_code=location_code, keyword_count=keyword_count,
            status="ok" if status_err is None else ("refused" if status_err.fatal else "error"),
            latency_ms=latency_ms, error=str(status_err) if status_err is not None else None,
            stage=stage or self.stage, **kwargs,
        )

    def _log_failed(self, endpoint: str, *, status: str, error: str, keyword: str = None,
                    location_code: int = None, keyword_count: int = None, latency_ms: int = None,
                    meta: dict = None, stage: str = None) -> None:
        """AA-804 (ledger v2): the 0 USD row of a call that was refused before it was sent (the run's budget) or did
        not answer (HTTP / transport error). Nothing is charged to the budget. Never raises."""
        try:
            record_dfs_call_sync(
                endpoint=endpoint, fetched_live=False, cost_usd=0.0,
                tenant_id=self.tenant_id, tour_id=self.tour_id, keyword=keyword,
                location_code=location_code, keyword_count=keyword_count,
                status=status, latency_ms=latency_ms, error=error, stage=stage or self.stage, meta=meta,
            )
        except Exception as e:  # noqa: BLE001 — a log write never breaks the fetch path
            logger.warning("dfs_failed_call_log_failed", endpoint=endpoint, error=str(e)[:200])

    def _precheck(self, endpoint: str, *, keyword: str = None, location_code: int = None,
                  keyword_count: int = None, tasks: int = 1) -> None:
        """AA-649 — raise BudgetExceeded before a paid call that would breach the run's budget. AA-804: the refusal
        writes its 0 USD row (status refused). AA-1055: ``tasks`` = how many paid tasks the request carries (a queue
        post sends up to 100)."""
        if self.budget is not None:
            try:
                self.budget.check(dfs_call_estimate_usd().get(endpoint, 0.1) * max(tasks, 1))
            except BudgetExceeded as e:
                self._log_failed(endpoint, status="refused", error=f"budget: {e}"[:500], keyword=keyword,
                                 location_code=location_code, keyword_count=keyword_count)
                raise

    async def _request(self, endpoint: str, url: str, *, payload=None, timeout: float = 30, keyword: str = None,
                       location_code: int = None, keyword_count: int = None, stage: str = None) -> tuple[dict, int]:
        """AA-804: one live HTTP call (POST with ``payload``, else GET), timed: (JSON body, latency ms). A failure
        (transport, HTTP status, a body that is not JSON) writes its 0 USD row — refused for 401 / 402 / 403, else
        error — and re-raises the exception unchanged, so every caller keeps its own handling.

        AA-642 (S263 L2, B1): switched off in the admin (the dataforseo row's ``enabled``) = nothing is sent: a 0 USD
        refused row (meta.connection_key) and a fatal DFSCallError, so a run stops like on an auth failure. The outcome
        of a sent call goes to the row's access_state (ok, or the class a 401 / 402 / 403 proves). AA-1055: ``stage``
        overrides the client's on the rows a refused / failed call writes (the balance read)."""
        if not await conn_registry.provider_enabled(DFS_CONNECTION_KEY):
            reason = conn_registry.switched_off_reason(DFS_CONNECTION_KEY)
            self._log_failed(endpoint, status="refused", error=reason, keyword=keyword, location_code=location_code,
                             keyword_count=keyword_count, stage=stage,
                             meta={"connection_key": DFS_CONNECTION_KEY, "refused": "switched_off"})
            raise DFSCallError(reason, fatal=True)
        # AA-1025 B3: the shared DataForSEO circuit (every api / worker task). Open = nothing is sent: a 0 USD refused
        # row (meta.refused circuit_open) and a fatal DFSCallError, so the run stops like on an outage it would hit.
        refusal = await provider_circuit.admit(DFS_CONNECTION_KEY)
        if refusal:
            self._log_failed(endpoint, status="refused", error=refusal[:500], keyword=keyword,
                             location_code=location_code, keyword_count=keyword_count, stage=stage,
                             meta={"connection_key": DFS_CONNECTION_KEY, "refused": "circuit_open"})
            raise DFSCallError(refusal, fatal=True)
        started = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                if payload is None:
                    resp = await client.get(url, auth=self._auth())
                else:
                    resp = await client.post(url, auth=self._auth(), json=payload)
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            err = as_dfs_error(e)
            self._log_failed(endpoint, status="refused" if err.fatal else "error", error=str(err)[:500],
                             keyword=keyword, location_code=location_code, keyword_count=keyword_count,
                             latency_ms=int((time.monotonic() - started) * 1000), stage=stage)
            await conn_registry.note_provider_access(DFS_CONNECTION_KEY, access_state_of(err))
            await provider_circuit.record_failure(DFS_CONNECTION_KEY, provider_circuit.failure_class(err.status_code),
                                                  str(err))
            raise
        latency_ms = int((time.monotonic() - started) * 1000)
        status_err = _dfs_status_error(data)
        await conn_registry.note_provider_access(
            DFS_CONNECTION_KEY, "ok" if status_err is None else access_state_of(status_err))
        await _note_circuit(status_err)
        return data, latency_ms

    def _auth(self) -> tuple[str, str]:
        return (self.login, self.password)

    async def fetch_balance(self) -> dict:
        """AA-627 — read the DataForSEO account balance. This is the ONLY GET endpoint here
        (every other method POSTs a task) and it is FREE (DFS returns cost:0). Response shape:
        `{"tasks":[{"result":[{"money":{"balance": <float>, "total": <float>, "currency": ...}}]}]}`.

        Returns the parsed `money` dict (balance/currency/...). Raises on HTTP/parse error — the
        caller (the daily-check endpoint) decides how to handle a failed read; unlike the fetch
        path we do NOT swallow here because a silent failure is exactly the blind spot AA-627 is
        meant to remove. Logs one dfs_call_log row (cost 0) so External Spend still counts it, with stage
        BALANCE_STAGE (AA-1055), also on a failed read."""
        data, ms = await self._request("appendix_user_data", f"{DATAFORSEO_BASE}/appendix/user_data",
                                       keyword_count=0, stage=BALANCE_STAGE)
        # cost:0 — free read; logged so the External Spend call counts stay complete.
        self._log_live("appendix_user_data", data, keyword_count=0, latency_ms=ms, stage=BALANCE_STAGE)
        money = self._parse_money(data)
        logger.info("dfs_balance_fetched", balance=money.get("balance"))
        return money

    def _parse_money(self, data: dict) -> dict:
        """Pull the money{} block out of a user_data response. Returns {} if the shape is
        unexpected (caller treats an empty/absent balance as a failed read, not $0)."""
        try:
            money = data["tasks"][0]["result"][0]["money"]
            return money if isinstance(money, dict) else {}
        except (KeyError, IndexError, TypeError):
            return {}

    async def fetch_keywords(
        self,
        seed: str,
        location_code: int = DEFAULT_LOCATION_CODE,
        location_name: str = DEFAULT_LOCATION_NAME,
        language_code: str = DEFAULT_LANGUAGE_CODE,
    ) -> dict:
        # AA-197: seed is pre-built by seed_builder — DO NOT append "tours" here.
        payload = [{
            "language_code": language_code,
            "location_code": location_code,
            "keywords":      [seed],
        }]
        self._precheck("search_volume", keyword=seed, location_code=location_code, keyword_count=1)
        data, ms = await self._request("search_volume",
                                       f"{DATAFORSEO_BASE}/keywords_data/google_ads/search_volume/live",
                                       payload=payload, keyword=seed, location_code=location_code, keyword_count=1)
        self._log_live("search_volume", data, keyword=seed, location_code=location_code, keyword_count=1,
                       latency_ms=ms)
        logger.info("dfs_keywords_fetched", seed=seed, location=location_name)
        self.monthly.keep(location_code, "search_volume", monthly_from_answer(data))
        return self._parse_keywords(data)

    async def fetch_volumes_bulk(
        self,
        keywords: list[str],
        location_code: int = DEFAULT_LOCATION_CODE,
        language_code: str = DEFAULT_LANGUAGE_CODE,
        raise_on_error: bool = False,
    ) -> dict[str, int | None]:
        """AA-515 — search volume for MANY keywords, ONE market, in ONE request.

        Confirmed via DataForSEO's own docs (AA-515 STEP0c) that the Live search_volume
        endpoint takes exactly one task per call and one location per task, but that one task
        carries up to 1000 keywords at the SAME flat per-request price as one keyword — this is
        the coalescing lever services/acp_contract/segment_research.py's research loop batches
        concurrent asks onto, unlike fetch_keywords() above (single seed, truncates to top 10,
        built for T2's one-seed-per-tour use, not reused here).

        Returns every keyword in `keywords`, even ones DataForSEO didn't return a row for
        (mapped to None, "measured as no data" per this repo's own null-handling convention —
        services/acp_shared/dfs_relevance.py already treats a present-but-null search_volume as
        a real, distinct case from "no row at all"). Never raises — a request failure returns
        every keyword mapped to None, same self-contained-on-error shape fetch_keyword_ideas()
        above already uses, so a network hiccup degrades one place's research to "no measured
        demand this run" rather than aborting the whole loop.

        AA-647 — `raise_on_error=True` raises `DFSCallError` instead (also for an HTTP-200 body
        whose status is not 20000). Research uses it so a failed call is never cached as "no
        volume"; the default keeps the old behaviour for other callers.
        """
        if not keywords:
            return {}
        payload = [{
            "language_code": language_code,
            "location_code": location_code,
            "keywords":      keywords[:1000],
        }]
        # outside the try: BudgetExceeded is never swallowed
        self._precheck("search_volume_bulk", location_code=location_code, keyword_count=len(keywords[:1000]))
        try:
            data, ms = await self._request("search_volume_bulk",
                                           f"{DATAFORSEO_BASE}/keywords_data/google_ads/search_volume/live",
                                           payload=payload, location_code=location_code,
                                           keyword_count=len(keywords[:1000]))
        except Exception as e:
            err = as_dfs_error(e)
            logger.warning("dfs_volumes_bulk_failed", count=len(keywords), error=str(e),
                           status_code=err.status_code, fatal=err.fatal)
            if raise_on_error:
                raise err from e
            return {kw: None for kw in keywords}

        self._log_live("search_volume_bulk", data, location_code=location_code,
                       keyword_count=len(keywords[:1000]), latency_ms=ms)
        status_err = _dfs_status_error(data)
        if status_err is not None:
            logger.warning("dfs_volumes_bulk_status_error", count=len(keywords),
                           status_code=status_err.status_code, fatal=status_err.fatal)
            if raise_on_error:
                raise status_err
            return {kw: None for kw in keywords}
        out: dict[str, int | None] = {kw: None for kw in keywords}
        try:
            results = data["tasks"][0]["result"] or []
        except (KeyError, IndexError, TypeError):
            results = []
        for row in results:
            if isinstance(row, dict) and row.get("keyword") in out:
                out[row["keyword"]] = row.get("search_volume")
        self.monthly.keep(location_code, "search_volume_bulk", monthly_from_results(results, out))
        logger.info("dfs_volumes_bulk_fetched", count=len(keywords), location=location_code)
        return out

    async def _serp_advanced(
        self,
        seed: str,
        location_code: int = DEFAULT_LOCATION_CODE,
        language_code: str = DEFAULT_LANGUAGE_CODE,
        people_also_ask_click_depth: int | None = None,
        log_endpoint: str = "serp_advanced",
    ) -> dict:
        # One SERP call serves both People-Also-Ask and related searches (cost-neutral).
        payload = [{
            "language_code": language_code,
            "location_code": location_code,
            "keyword":       seed,
        }]
        if people_also_ask_click_depth:
            # AA-779 (B) — DFS expands the PAA box this many levels (1-4; billed extra per click).
            # Only the admin SERP top-up passes it; every other payload is unchanged.
            payload[0]["people_also_ask_click_depth"] = int(people_also_ask_click_depth)
        self._precheck(log_endpoint, keyword=seed, location_code=location_code, keyword_count=1)
        data, ms = await self._request(log_endpoint, f"{DATAFORSEO_BASE}/serp/google/organic/live/advanced",
                                       payload=payload, keyword=seed, location_code=location_code, keyword_count=1)
        self._log_live(log_endpoint, data, keyword=seed, location_code=location_code, keyword_count=1,
                       latency_ms=ms)
        # AA-647 — an HTTP-200 body with a failed task status is not a SERP; every caller already
        # wraps this method in try/except, so raising keeps a failure from being parsed as "0 PAA".
        status_err = _dfs_status_error(data)
        if status_err is not None:
            raise status_err
        return data

    async def fetch_people_also_ask(
        self,
        seed: str,
        location_code: int = DEFAULT_LOCATION_CODE,
        language_code: str = DEFAULT_LANGUAGE_CODE,
    ) -> list[str]:
        data = await self._serp_advanced(seed, location_code, language_code)
        return self._parse_paa(data)

    async def fetch_people_also_ask_deep(
        self,
        seed: str,
        click_depth: int = 2,
        location_code: int = DEFAULT_LOCATION_CODE,
        language_code: str = DEFAULT_LANGUAGE_CODE,
    ) -> tuple[list[str], list[str]]:
        """AA-779 (B) — one SERP with the PAA box expanded `click_depth` levels: (questions, organic
        domains). Admin SERP top-up only (services/acp_shared/question_topup.py)."""
        data = await self._serp_advanced(seed, location_code, language_code,
                                         people_also_ask_click_depth=click_depth,
                                         log_endpoint=SERP_PAA_DEEP_ENDPOINT)
        return self._parse_paa_deep(data), self._parse_organic_domains(data)

    def _parse_paa_deep(self, data: dict, cap: int = 20) -> list[str]:
        """Every `people_also_ask_element` title under the SERP's PAA items, at any nesting (an
        expanded element may carry its own follow-up elements), in order, without duplicates."""
        out: list[str] = []

        def walk(node, in_paa: bool) -> None:
            if isinstance(node, dict):
                kind = node.get("type")
                if in_paa and kind == "people_also_ask_element":
                    title = node.get("title")
                    if isinstance(title, str) and title.strip() and title.strip() not in out:
                        out.append(title.strip())
                for value in node.values():
                    if isinstance(value, (dict, list)):
                        walk(value, in_paa or kind == "people_also_ask")
            elif isinstance(node, list):
                for item in node:
                    walk(item, in_paa)

        try:
            walk(data["tasks"][0]["result"][0]["items"], False)
        except (KeyError, IndexError, TypeError):
            return []
        return out[:cap]

    async def fetch_related(
        self,
        seed: str,
        location_code: int = DEFAULT_LOCATION_CODE,
        language_code: str = DEFAULT_LANGUAGE_CODE,
    ) -> list[str]:
        data = await self._serp_advanced(seed, location_code, language_code)
        return self._parse_related(data)

    async def fetch_organic_domains(
        self,
        seed: str,
        location_code: int = DEFAULT_LOCATION_CODE,
        language_code: str = DEFAULT_LANGUAGE_CODE,
    ) -> list[str]:
        """AA-631 (Debate `contested` standard) — ranked organic-result domains, in SERP rank
        order. Same `_serp_advanced()` call `fetch_people_also_ask()`/`fetch_related()` already
        make for this exact (seed, location, language) — zero new DataForSEO cost when called
        alongside either of those for the same keyword (the response is not cached/shared
        across the 3 fetch_* methods here, so a caller wanting all 3 for one keyword without a
        real 3x HTTP cost should call `_serp_advanced()` once itself and pass the result to
        `_parse_organic_domains()`/`_parse_paa()` directly, the same pattern `fetch_all()`
        already uses for PAA+related)."""
        data = await self._serp_advanced(seed, location_code, language_code)
        return self._parse_organic_domains(data)

    async def fetch_keyword_ideas(
        self,
        seed: str,
        location_code: int = DEFAULT_LOCATION_CODE,
        language_code: str = DEFAULT_LANGUAGE_CODE,
        raise_on_error: bool = False,
    ) -> list[dict]:
        # Real keyword ideas (~100s of rows) with volume/competition/cpc. Self-contained: [] on error,
        # unless raise_on_error (AA-647) — then DFSCallError, so research can tell failure from "none".
        payload = [{
            "keywords":      [seed],
            "location_code": location_code,
            "language_code": language_code,
            "limit":         25,
        }]
        # outside the try: BudgetExceeded is never swallowed
        self._precheck("keywords_for_keywords", keyword=seed, location_code=location_code, keyword_count=1)
        try:
            data, ms = await self._request("keywords_for_keywords",
                                           f"{DATAFORSEO_BASE}/keywords_data/google_ads/keywords_for_keywords/live",
                                           payload=payload, keyword=seed, location_code=location_code,
                                           keyword_count=1)
        except Exception as e:
            err = as_dfs_error(e)
            logger.warning("dfs_ideas_failed", error=str(e), status_code=err.status_code, fatal=err.fatal)
            if raise_on_error:
                raise err from e
            return []
        self._log_live("keywords_for_keywords", data, keyword=seed, location_code=location_code, keyword_count=1,
                       latency_ms=ms)
        status_err = _dfs_status_error(data)
        if status_err is not None:
            logger.warning("dfs_ideas_status_error", status_code=status_err.status_code, fatal=status_err.fatal)
            if raise_on_error:
                raise status_err
            return []
        self.monthly.keep(location_code, "keywords_for_keywords", monthly_from_answer(data))
        return self._parse_keyword_ideas(data)

    async def fetch_all(
        self,
        seed: str,
        location_code: int = DEFAULT_LOCATION_CODE,
        location_name: str = DEFAULT_LOCATION_NAME,
        language_code: str = DEFAULT_LANGUAGE_CODE,
        activity: str = None,
        extra_seeds: list[str] | None = None,
        place_terms: list[str] | None = None,
        activity_words: list[str] | None = None,
        country: str = "",
    ) -> dict:
        """The S1 / SEO bundle: search volume (single-seed callers only), one advanced SERP (PAA + related) and the
        keyword ideas. A failed sub-call is skipped and the others still run, EXCEPT (AA-642 S0) after a
        BudgetExceeded (the run's cap is reached) or a fatal DFSCallError (401 / 402 / 403: auth or no money, every
        further call fails too): the remaining sub-calls are not sent, the partial result is returned and
        ``self.last_stop`` says why. The caller must not cache or persist a stopped result."""
        self.last_stop = None

        async def step(name: str, call, default):
            if self.last_stop is not None:
                return default
            try:
                return await call()
            except BudgetExceeded as e:
                self.last_stop = {"reason": "budget", "error": str(e)[:300], "at": name}
                logger.warning("dfs_budget_stop", step=name, tour_id=self.tour_id, error=str(e)[:200])
            except Exception as e:
                err = as_dfs_error(e)
                if err.fatal:
                    self.last_stop = {"reason": "fatal", "error": str(err)[:300], "at": name}
                    logger.warning("dfs_fatal_stop", step=name, tour_id=self.tour_id, status_code=err.status_code,
                                   error=str(err)[:200])
                else:
                    logger.warning(f"dfs_{name}_failed", error=str(e))
            return default

        # AA-653: with extra_seeds the ideas task below returns volume for the seeds too, so the
        # separate search_volume task (a full $0.09 task for ONE keyword) is not bought.
        if extra_seeds is not None:
            keywords = {}
        else:
            keywords = await step(
                "keywords", lambda: self.fetch_keywords(seed, location_code, location_name, language_code), {})

        # Single SERP call → parse PAA + related (no second HTTP request).
        serp = await step("serp", lambda: self._serp_advanced(seed, location_code, language_code), None)
        paa: list[str] = self._parse_paa(serp) if serp else []
        related: list[str] = self._parse_related(serp) if serp else []

        # AA-197: real keyword ideas (full dicts w/ volume/competition/cpc).
        # AA-702: with extra_seeds, all seeds go in ONE keywords_for_keywords task (same price) and
        # the ideas are re-ranked: real volume first, tour-specific before generic.
        if extra_seeds is not None:
            seeds = [seed] + [x for x in extra_seeds if x and x.casefold() != seed.casefold()]
            keyword_ideas = await step(
                "ideas_multi", lambda: self.fetch_keyword_ideas_multi(seeds, location_code, language_code, limit=100),
                [])
            keyword_ideas = rank_keyword_ideas(keyword_ideas, place_terms or [], activity_words=activity_words,
                                               country=country)
        else:
            # raise_on_error: a fatal status stops the run like the others; any other failure is still "no ideas".
            keyword_ideas = await step(
                "ideas", lambda: self.fetch_keyword_ideas(seed, location_code, language_code, raise_on_error=True),
                [])

        keywords = keywords if isinstance(keywords, dict) else {}
        top_keywords = keywords.get("top_keywords", [])
        # AA-197 #4: promote ideas to primary keywords when search_volume returns none,
        # so prompts.py always has a keyword to lead with.
        if not top_keywords and keyword_ideas:
            top_keywords = [i["keyword"] for i in keyword_ideas[:10]]
            keywords = {**keywords, "top_keywords": top_keywords}
        if not top_keywords:
            # AA-702: _parse_keywords no longer returns a volume-less seed; keep the seed as the
            # last-resort lead keyword so the prompt is never keyword-less.
            keywords = {**keywords, "top_keywords": [seed]}

        return {
            "keywords":         keywords,
            "people_also_ask":  paa,
            "related_keywords": related,
            "keyword_ideas":    keyword_ideas,
            "destination":      seed,
            "activity":         activity,
        }

    def _parse_keywords(self, data: dict) -> dict:
        try:
            results = data["tasks"][0]["result"] or []
            # DataForSEO search_volume returns list of keyword objects directly
            # AA-702: a keyword DFS has no volume for is not a "top keyword" — for S1's tour-name
            # seed it was the seed echoed back, which then blocked the ideas promotion below.
            items = [r for r in results if isinstance(r, dict) and "keyword" in r
                     and isinstance(r.get("search_volume"), int) and r["search_volume"] > 0]
            items.sort(key=lambda r: -r["search_volume"])
            if not items:
                return {}
            return {
                "top_keywords":   [i["keyword"] for i in items[:10]],
                "search_volumes": {i["keyword"]: i.get("search_volume", 0) for i in items[:10]},
            }
        except (KeyError, IndexError, TypeError):
            return {}

    def _parse_paa(self, data: dict) -> list[str]:
        questions = []
        try:
            items = data["tasks"][0]["result"][0]["items"]
            for item in items:
                if item.get("type") == "people_also_ask":
                    for q in item.get("items", []):
                        questions.append(q.get("title", ""))
        except (KeyError, IndexError, TypeError):
            pass
        return [q for q in questions if q][:10]

    def _parse_organic_domains(self, data: dict) -> list[str]:
        """AA-631 (Debate `contested`) — ranked `organic`-type items' `domain` field, same
        `tasks[0].result[0].items` walk `_parse_paa()`/`_parse_related()` already do, just
        filtering a DIFFERENT `type` value out of the same list DataForSEO already returns
        (organic/people_also_ask/related_searches/etc all live side by side in one `items`
        array — this codebase read 2 of those types before AA-631, this adds the 3rd). Domains
        kept in rank order, not deduped (repeated domains at different ranks is itself part of
        the `contested` signal, e.g. a site with 2 top-5 results is a stronger claim than 1)."""
        domains = []
        try:
            items = data["tasks"][0]["result"][0]["items"]
            for item in items:
                if item.get("type") == "organic":
                    domain = item.get("domain")
                    if domain:
                        domains.append(domain)
        except (KeyError, IndexError, TypeError):
            pass
        return domains

    async def fetch_keyword_ideas_multi(
        self,
        seeds: list[str],
        location_code: int = DEFAULT_LOCATION_CODE,
        language_code: str = DEFAULT_LANGUAGE_CODE,
        limit: int = 300,
    ) -> list[dict]:
        """AA-648 — keyword ideas for up to 20 seeds in ONE paid task (DFS keywords_for_keywords
        accepts up to 20 keywords per task at the same per-task price). Raises DFSCallError on
        failure — batch research must never read a failed call as "no ideas"."""
        if not seeds:
            return []
        payload = [{
            "keywords":      seeds[:20],
            "location_code": location_code,
            "language_code": language_code,
            "limit":         limit,
        }]
        self._precheck("keywords_for_keywords", location_code=location_code, keyword_count=len(seeds[:20]))
        try:
            data, ms = await self._request("keywords_for_keywords",
                                           f"{DATAFORSEO_BASE}/keywords_data/google_ads/keywords_for_keywords/live",
                                           payload=payload, timeout=60, location_code=location_code,
                                           keyword_count=len(seeds[:20]))
        except Exception as e:
            raise as_dfs_error(e) from e
        self._log_live("keywords_for_keywords", data, location_code=location_code,
                       keyword_count=len(seeds[:20]), latency_ms=ms)
        status_err = _dfs_status_error(data)
        if status_err is not None:
            raise status_err
        self.monthly.keep(location_code, "keywords_for_keywords", monthly_from_answer(data))
        return self._parse_keyword_ideas(data, cap=limit)

    def _parse_keyword_ideas(self, data: dict, cap: int = 25) -> list[dict]:
        # keywords_for_keywords: tasks[0].result[] flat list of idea objects. Dedupe casefold, ≤cap.
        try:
            results = data["tasks"][0]["result"] or []
        except (KeyError, IndexError, TypeError):
            return []
        out: list[dict] = []
        seen: set[str] = set()
        for el in results:
            if not isinstance(el, dict):
                continue
            kw = el.get("keyword")
            if not kw:
                continue
            key = kw.casefold()
            if key in seen:
                continue
            seen.add(key)
            out.append({
                "keyword":           kw,
                "search_volume":     el.get("search_volume"),
                "competition":       el.get("competition"),
                "competition_index": el.get("competition_index"),
                "cpc":               el.get("cpc"),
            })
            if len(out) >= cap:
                break
        return out

    def _parse_related(self, data: dict) -> list[str]:
        related = []
        try:
            items = data["tasks"][0]["result"][0]["items"]
            for item in items:
                if item.get("type") == "related_searches":
                    for r in item.get("items", []):
                        # related_searches items are plain strings or {title}/{keyword} dicts
                        if isinstance(r, str):
                            related.append(r)
                        elif isinstance(r, dict):
                            related.append(r.get("title") or r.get("keyword") or "")
        except (KeyError, IndexError, TypeError):
            pass
        return [r for r in related if r][:10]
