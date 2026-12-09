"""Web Intelligence orchestrator: configurable search, webpage summaries, grounded research & audit logs."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import time
from typing import TYPE_CHECKING, Any, Optional

import httpx
from sqlalchemy.orm import Session

from app.ai.types import AIMessage
from app.core.config import Settings
from app.core.exceptions import JarvisError
from app.db.models import WebResearchRecord, WebSearchConfig
from app.services.system_service import record_system_event
from app.web_intelligence.extractor import fetch_and_extract_webpage
from app.web_intelligence.providers import (
    BaseSearchProvider,
    BraveSearchProvider,
    SUPPORTED_SEARCH_PROVIDERS,
    SearXNGSearchProvider,
    SearchSource,
    SerperSearchProvider,
    TavilySearchProvider,
)

if TYPE_CHECKING:
    from app.ai.service import AIService


class WebIntelligenceService:
    """Performs live web searches, webpage extraction, and grounded research separating facts from reasoning."""

    def __init__(
        self,
        settings: Settings,
        *,
        ai_service: Optional["AIService"] = None,
        fetch_transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self._settings = settings
        self._ai_service = ai_service
        self._fetch_transport = fetch_transport
        self.providers: dict[str, BaseSearchProvider] = {
            "tavily": TavilySearchProvider(settings),
            "brave": BraveSearchProvider(settings),
            "serper": SerperSearchProvider(settings),
            "searxng": SearXNGSearchProvider(settings),
        }

    def bind_ai_service(self, ai_service: "AIService") -> None:
        self._ai_service = ai_service

    def get_or_init_config(self, db: Session) -> WebSearchConfig:
        row = db.query(WebSearchConfig).filter(WebSearchConfig.id == 1).first()
        if row is None:
            row = WebSearchConfig(
                id=1,
                active_provider=self._settings.web_search_provider.strip().lower() or "tavily",
                fallback_enabled=True,
                fallback_providers=self._settings.web_search_fallback_providers.strip(),
                max_results=max(1, min(self._settings.web_search_max_results, 10)),
            )
            db.add(row)
            db.commit()
            db.refresh(row)
        return row

    def update_config(
        self,
        db: Session,
        *,
        active_provider: Optional[str] = None,
        fallback_enabled: Optional[bool] = None,
        fallback_providers: Optional[list[str]] = None,
        max_results: Optional[int] = None,
    ) -> WebSearchConfig:
        row = self.get_or_init_config(db)
        if active_provider is not None:
            cleaned = active_provider.strip().lower()
            if cleaned not in (*SUPPORTED_SEARCH_PROVIDERS, "none"):
                raise JarvisError(
                    f"Unsupported search provider '{active_provider}'. Supported: {', '.join(SUPPORTED_SEARCH_PROVIDERS)} or none.",
                    status_code=400,
                    error_code="WEB_INVALID_SEARCH_PROVIDER",
                )
            row.active_provider = cleaned
        if fallback_enabled is not None:
            row.fallback_enabled = bool(fallback_enabled)
        if fallback_providers is not None:
            valid = [p.strip().lower() for p in fallback_providers if p.strip().lower() in SUPPORTED_SEARCH_PROVIDERS]
            row.fallback_providers = ",".join(valid)
        if max_results is not None:
            row.max_results = max(1, min(int(max_results), 10))
        row.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(row)
        return row

    def get_status(self, db: Session) -> dict[str, Any]:
        cfg = self.get_or_init_config(db)
        provider_statuses = [
            {
                "id": pid,
                "display_name": p.display_name,
                "configured": p.is_configured(),
                "requires_api_key": p.requires_api_key,
                "required_env_vars": p.required_env_vars(),
                "status": "configured" if p.is_configured() else "missing_credentials",
            }
            for pid, p in self.providers.items()
        ]
        chain = self._resolve_provider_chain(cfg, provider_override=None)
        any_configured = any(p.is_configured() for p in chain)
        return {
            "operational": any_configured,
            "active_provider": cfg.active_provider,
            "fallback_enabled": bool(cfg.fallback_enabled),
            "fallback_providers": [p for p in cfg.fallback_providers.split(",") if p],
            "max_results": cfg.max_results,
            "providers": provider_statuses,
            "message": (
                "Web search provider ready."
                if any_configured
                else "Web search is unavailable: no active or fallback search provider is configured in .env."
            ),
        }

    def _resolve_provider_chain(
        self,
        cfg: WebSearchConfig,
        provider_override: Optional[str],
    ) -> list[BaseSearchProvider]:
        primary_id = (provider_override or cfg.active_provider or "").strip().lower()
        if primary_id == "none" and not provider_override:
            return []
        chain: list[BaseSearchProvider] = []
        if primary_id in self.providers:
            chain.append(self.providers[primary_id])
        if cfg.fallback_enabled and not provider_override:
            for item in cfg.fallback_providers.split(","):
                pid = item.strip().lower()
                if pid in self.providers and all(p.provider_id != pid for p in chain):
                    chain.append(self.providers[pid])
        return chain

    async def search(
        self,
        db: Session,
        *,
        query: str,
        freshness: str = "all",
        max_results: Optional[int] = None,
        provider_override: Optional[str] = None,
    ) -> dict[str, Any]:
        """Run a real web search query; refuses to invent results if no provider is configured."""
        clean_query = (query or "").strip()
        if not clean_query:
            raise JarvisError("Search query cannot be empty.", status_code=400, error_code="WEB_EMPTY_QUERY")

        started = time.perf_counter()
        cfg = self.get_or_init_config(db)
        capped = max(1, min(max_results or cfg.max_results, 10))
        chain = self._resolve_provider_chain(cfg, provider_override)
        configured_chain = [p for p in chain if p.is_configured()]

        if not configured_chain:
            needed = sorted({var for p in chain for var in p.required_env_vars()} or ["TAVILY_API_KEY", "BRAVE_SEARCH_API_KEY", "SERPER_API_KEY", "SEARXNG_BASE_URL"])
            msg = (
                "Web search is unavailable because no configured search provider is ready. "
                f"Configure one of {', '.join(needed)} in .env."
            )
            self._record_research(
                db,
                query=clean_query,
                mode="search",
                provider=None,
                freshness=freshness,
                status="unavailable",
                error_message=msg,
                latency_ms=(time.perf_counter() - started) * 1000,
            )
            raise JarvisError(
                msg,
                status_code=503,
                error_code="WEB_SEARCH_UNAVAILABLE",
                details={"required_env_vars": needed},
            )

        last_err: Optional[str] = None
        sources: list[SearchSource] = []
        used_provider: Optional[str] = None

        for provider in configured_chain:
            try:
                sources = await provider.search(
                    clean_query,
                    max_results=capped,
                    freshness=freshness,
                    timeout_seconds=self._settings.web_search_timeout_seconds,
                )
                used_provider = provider.provider_id
                break
            except JarvisError as exc:
                last_err = exc.message
            except Exception as exc:
                last_err = str(exc)

        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        if used_provider is None:
            msg = f"All configured search providers failed: {last_err or 'Unknown upstream error'}"
            self._record_research(
                db,
                query=clean_query,
                mode="search",
                provider=None,
                freshness=freshness,
                status="failed",
                error_message=msg,
                latency_ms=latency_ms,
            )
            raise JarvisError(msg, status_code=502, error_code="WEB_SEARCH_FAILED")

        retrieved_facts = [
            {
                "fact": s.snippet,
                "source_title": s.title,
                "source_url": s.url,
                "published_at": s.published_at,
            }
            for s in sources
            if s.snippet
        ]
        source_dicts = [s.to_dict() for s in sources]
        unverified = (
            ["Search snippets are brief index excerpts; open or summarize full pages before treating nuanced claims as verified."]
            if sources
            else ["No search results were returned by the provider for this query."]
        )

        record = self._record_research(
            db,
            query=clean_query,
            mode="search",
            provider=used_provider,
            freshness=freshness,
            retrieved_facts=retrieved_facts,
            ai_reasoning=None,
            unverified_items=unverified,
            sources=source_dicts,
            status="success",
            latency_ms=latency_ms,
        )
        record_system_event(
            db,
            event_type="web.search",
            source="web_intelligence",
            message=f"Web search ({used_provider}) returned {len(sources)} source(s) for '{clean_query[:60]}'",
        )
        return self.serialize_record(record)

    async def summarize_webpage(self, db: Session, *, url: str) -> dict[str, Any]:
        """Fetch a webpage safely, extract verifiable facts, and synthesize an explicitly grounded summary."""
        started = time.perf_counter()
        page = await fetch_and_extract_webpage(
            url,
            timeout_seconds=self._settings.web_search_timeout_seconds,
            transport=self._fetch_transport,
        )
        retrieved_facts = [
            {
                "fact": f,
                "source_title": page["title"],
                "source_url": page["url"],
                "published_at": None,
            }
            for f in page["extracted_facts"]
        ]
        sources = [
            {
                "title": page["title"],
                "url": page["url"],
                "domain": page["domain"],
                "snippet": page["description"] or page["content_excerpt"][:300],
                "published_at": None,
            }
        ]

        ai_reasoning, unverified = await self._synthesize_epistemic_analysis(
            db,
            question=f"Summarize the webpage at {page['url']}",
            retrieved_facts=retrieved_facts,
            raw_context=page["content_excerpt"],
        )

        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        record = self._record_research(
            db,
            query=page["url"],
            mode="summarize",
            provider="direct_fetch",
            freshness="live",
            retrieved_facts=retrieved_facts,
            ai_reasoning=ai_reasoning,
            unverified_items=unverified,
            sources=sources,
            status="success",
            latency_ms=latency_ms,
        )
        return self.serialize_record(record)

    async def research_question(
        self,
        db: Session,
        *,
        question: str,
        freshness: str = "week",
        max_results: int = 5,
        fetch_top_pages: int = 1,
    ) -> dict[str, Any]:
        """Conduct multi-source research separating retrieved facts, AI reasoning, and unverified gaps."""
        started = time.perf_counter()
        search_res = await self.search(
            db,
            query=question,
            freshness=freshness,
            max_results=max_results,
        )
        sources = list(search_res["sources"])
        retrieved_facts = list(search_res["retrieved_facts"])

        # Enrich with extracted facts from top readable page(s) when available
        fetched_count = 0
        extra_excerpts: list[str] = []
        for src in sources:
            if fetched_count >= max(0, min(fetch_top_pages, 3)):
                break
            try:
                page = await fetch_and_extract_webpage(
                    src["url"],
                    timeout_seconds=min(self._settings.web_search_timeout_seconds, 8.0),
                    transport=self._fetch_transport,
                )
                fetched_count += 1
                extra_excerpts.append(f"[{page['title']}]({page['url']}): {page['content_excerpt'][:1500]}")
                for fact in page["extracted_facts"][:4]:
                    if not any(rf["fact"] == fact for rf in retrieved_facts):
                        retrieved_facts.append(
                            {
                                "fact": fact,
                                "source_title": page["title"],
                                "source_url": page["url"],
                                "published_at": src.get("published_at"),
                            }
                        )
            except JarvisError:
                continue

        raw_ctx = "\n\n".join(
            [f"- {f['fact']} (Source: {f['source_url']})" for f in retrieved_facts[:12]]
            + extra_excerpts
        )
        ai_reasoning, unverified = await self._synthesize_epistemic_analysis(
            db,
            question=question,
            retrieved_facts=retrieved_facts,
            raw_context=raw_ctx,
        )

        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        record = self._record_research(
            db,
            query=question,
            mode="research",
            provider=search_res.get("provider"),
            freshness=freshness,
            retrieved_facts=retrieved_facts,
            ai_reasoning=ai_reasoning,
            unverified_items=unverified,
            sources=sources,
            status="success",
            latency_ms=latency_ms,
        )
        return self.serialize_record(record)

    async def _synthesize_epistemic_analysis(
        self,
        db: Session,
        *,
        question: str,
        retrieved_facts: list[dict[str, Any]],
        raw_context: str,
    ) -> tuple[str, list[str]]:
        """Generate clearly labeled AI reasoning + unverified gaps without inventing URLs."""
        default_unverified = [
            "Statements reflect only the retrieved sources listed above; independent primary verification was not performed beyond those URLs."
        ]
        if not retrieved_facts:
            return (
                "No direct factual statements could be extracted from the retrieved source text.",
                ["Insufficient retrieved evidence to verify claims."],
            )

        if self._ai_service is not None:
            cfg = self._ai_service.get_or_init_config(db)
            chain = self._ai_service._resolve_provider_chain(cfg)
            ready = [(p, m) for (p, m) in chain if p.is_configured()]
            if ready:
                provider, model = ready[0]
                prompt = (
                    "Synthesize an answer ONLY from the retrieved facts/excerpts below. "
                    "Return STRICT JSON with keys: "
                    '{"ai_reasoning": "concise synthesis clearly marked as reasoning", '
                    '"unverified_information": ["list of claims/gaps that remain unverified or single-source"]}. '
                    "NEVER invent URLs, statistics, or external sources.\n\n"
                    f"Question: {question}\n\nRetrieved Evidence:\n{raw_context[:5000]}"
                )
                try:
                    resp = await provider.chat(
                        messages=[AIMessage(role="user", content=prompt)],
                        model=model,
                        temperature=0.2,
                        max_tokens=500,
                        timeout_seconds=min(cfg.timeout_seconds, 12.0),
                        max_retries=0,
                    )
                    cleaned = resp.content.strip().strip("`")
                    if cleaned.startswith("json"):
                        cleaned = cleaned[4:].strip()
                    parsed = json.loads(cleaned)
                    if isinstance(parsed, dict) and parsed.get("ai_reasoning"):
                        unverified = parsed.get("unverified_information") or default_unverified
                        if not isinstance(unverified, list):
                            unverified = [str(unverified)]
                        return (
                            f"[AI Reasoning via {provider.provider_id}] {parsed['ai_reasoning']}",
                            [str(u) for u in unverified[:6]],
                        )
                except Exception:
                    pass

        joined = " ".join(item["fact"] for item in retrieved_facts[:3])
        return (
            f"[Extractive Synthesis — No Active LLM Reasoning Used] Based on {len(retrieved_facts)} retrieved factual statements: {joined[:700]}",
            default_unverified,
        )

    def list_history(self, db: Session, limit: int = 30) -> list[dict[str, Any]]:
        rows = (
            db.query(WebResearchRecord)
            .order_by(WebResearchRecord.id.desc())
            .limit(max(1, min(limit, 100)))
            .all()
        )
        return [self.serialize_record(row) for row in rows]

    def _record_research(
        self,
        db: Session,
        *,
        query: str,
        mode: str,
        provider: Optional[str],
        freshness: str,
        retrieved_facts: Optional[list[dict[str, Any]]] = None,
        ai_reasoning: Optional[str] = None,
        unverified_items: Optional[list[str]] = None,
        sources: Optional[list[dict[str, Any]]] = None,
        status: str = "success",
        error_message: Optional[str] = None,
        latency_ms: float = 0.0,
    ) -> WebResearchRecord:
        row = WebResearchRecord(
            query=query[:2000],
            mode=mode,
            provider=provider,
            freshness=freshness,
            retrieved_facts_json=json.dumps(retrieved_facts or [], ensure_ascii=False),
            ai_reasoning=ai_reasoning,
            unverified_json=json.dumps(unverified_items or [], ensure_ascii=False),
            sources_json=json.dumps(sources or [], ensure_ascii=False),
            status=status,
            error_message=error_message[:1000] if error_message else None,
            latency_ms=round(latency_ms, 2),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row

    @staticmethod
    def serialize_record(row: WebResearchRecord) -> dict[str, Any]:
        return {
            "id": row.id,
            "query": row.query,
            "mode": row.mode,
            "provider": row.provider,
            "freshness": row.freshness,
            "retrieved_facts": json.loads(row.retrieved_facts_json or "[]"),
            "ai_reasoning": row.ai_reasoning,
            "unverified_information": json.loads(row.unverified_json or "[]"),
            "sources": json.loads(row.sources_json or "[]"),
            "status": row.status,
            "error_message": row.error_message,
            "latency_ms": row.latency_ms,
            "created_at": row.created_at.isoformat(),
        }
