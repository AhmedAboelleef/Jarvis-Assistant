"""Configurable web search provider adapters (Tavily, Brave, Serper, SearXNG)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

from app.core.config import Settings
from app.core.exceptions import JarvisError

SUPPORTED_SEARCH_PROVIDERS = ("tavily", "brave", "serper", "searxng")


@dataclass
class SearchSource:
    """Verified search result item returned by an upstream search index."""

    title: str
    url: str
    domain: str
    snippet: str
    published_at: Optional[str] = None
    score: Optional[float] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "url": self.url,
            "domain": self.domain,
            "snippet": self.snippet,
            "published_at": self.published_at,
            "score": self.score,
        }


class BaseSearchProvider(ABC):
    """Abstract contract for configurable live web search providers."""

    provider_id: str
    display_name: str
    requires_api_key: bool = True

    def __init__(
        self,
        settings: Settings,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self._settings = settings
        self._transport = transport

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if credentials or base URL are supplied."""

    @abstractmethod
    def required_env_vars(self) -> list[str]:
        """Return .env variables required to enable this search provider."""

    @abstractmethod
    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        freshness: str = "all",
        timeout_seconds: float = 15.0,
    ) -> list[SearchSource]:
        """Execute a live search query and return normalized SearchSource items."""

    def _build_client(self, timeout_seconds: float, headers: Optional[dict[str, str]] = None) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {
            "timeout": timeout_seconds,
            "headers": headers or {},
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.AsyncClient(**kwargs)


class TavilySearchProvider(BaseSearchProvider):
    provider_id = "tavily"
    display_name = "Tavily Search API"
    requires_api_key = True

    def is_configured(self) -> bool:
        return bool(self._settings.tavily_api_key.strip())

    def required_env_vars(self) -> list[str]:
        return ["TAVILY_API_KEY"]

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        freshness: str = "all",
        timeout_seconds: float = 15.0,
    ) -> list[SearchSource]:
        api_key = self._settings.tavily_api_key.strip()
        if not api_key:
            raise JarvisError("TAVILY_API_KEY is not configured.", status_code=503, error_code="WEB_SEARCH_UNAVAILABLE")

        payload: dict[str, Any] = {
            "api_key": api_key,
            "query": query,
            "search_depth": "advanced",
            "max_results": max(1, min(max_results, 10)),
            "include_answer": False,
            "include_raw_content": False,
        }
        days_map = {"day": 1, "week": 7, "month": 30, "year": 365}
        if freshness in days_map:
            payload["days"] = days_map[freshness]

        async with self._build_client(timeout_seconds) as client:
            resp = await client.post("https://api.tavily.com/search", json=payload)

        if resp.status_code >= 400:
            raise JarvisError(
                f"Tavily Search API error ({resp.status_code}): {resp.text[:250]}",
                status_code=502,
                error_code="WEB_SEARCH_PROVIDER_ERROR",
            )

        data = resp.json()
        sources: list[SearchSource] = []
        for item in data.get("results") or []:
            url = str(item.get("url") or "").strip()
            if not url.startswith(("http://", "https://")):
                continue
            sources.append(
                SearchSource(
                    title=str(item.get("title") or url).strip()[:200],
                    url=url,
                    domain=_extract_domain(url),
                    snippet=str(item.get("content") or "").strip()[:1200],
                    published_at=item.get("published_date"),
                    score=item.get("score"),
                )
            )
        return sources


class BraveSearchProvider(BaseSearchProvider):
    provider_id = "brave"
    display_name = "Brave Search API"
    requires_api_key = True

    def is_configured(self) -> bool:
        return bool(self._settings.brave_search_api_key.strip())

    def required_env_vars(self) -> list[str]:
        return ["BRAVE_SEARCH_API_KEY"]

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        freshness: str = "all",
        timeout_seconds: float = 15.0,
    ) -> list[SearchSource]:
        api_key = self._settings.brave_search_api_key.strip()
        if not api_key:
            raise JarvisError("BRAVE_SEARCH_API_KEY is not configured.", status_code=503, error_code="WEB_SEARCH_UNAVAILABLE")

        params: dict[str, Any] = {"q": query, "count": max(1, min(max_results, 10))}
        freshness_map = {"day": "pd", "week": "pw", "month": "pm", "year": "py"}
        if freshness in freshness_map:
            params["freshness"] = freshness_map[freshness]

        async with self._build_client(
            timeout_seconds,
            headers={"Accept": "application/json", "X-Subscription-Token": api_key},
        ) as client:
            resp = await client.get("https://api.search.brave.com/res/v1/web/search", params=params)

        if resp.status_code >= 400:
            raise JarvisError(
                f"Brave Search API error ({resp.status_code}): {resp.text[:250]}",
                status_code=502,
                error_code="WEB_SEARCH_PROVIDER_ERROR",
            )

        results = ((resp.json().get("web") or {}).get("results")) or []
        sources: list[SearchSource] = []
        for item in results:
            url = str(item.get("url") or "").strip()
            if not url.startswith(("http://", "https://")):
                continue
            sources.append(
                SearchSource(
                    title=str(item.get("title") or url).strip()[:200],
                    url=url,
                    domain=_extract_domain(url),
                    snippet=str(item.get("description") or "").strip()[:1200],
                    published_at=item.get("page_age"),
                )
            )
        return sources


class SerperSearchProvider(BaseSearchProvider):
    provider_id = "serper"
    display_name = "Serper (Google Search API)"
    requires_api_key = True

    def is_configured(self) -> bool:
        return bool(self._settings.serper_api_key.strip())

    def required_env_vars(self) -> list[str]:
        return ["SERPER_API_KEY"]

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        freshness: str = "all",
        timeout_seconds: float = 15.0,
    ) -> list[SearchSource]:
        api_key = self._settings.serper_api_key.strip()
        if not api_key:
            raise JarvisError("SERPER_API_KEY is not configured.", status_code=503, error_code="WEB_SEARCH_UNAVAILABLE")

        payload: dict[str, Any] = {"q": query, "num": max(1, min(max_results, 10))}
        tbs_map = {"day": "qdr:d", "week": "qdr:w", "month": "qdr:m", "year": "qdr:y"}
        if freshness in tbs_map:
            payload["tbs"] = tbs_map[freshness]

        async with self._build_client(
            timeout_seconds,
            headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        ) as client:
            resp = await client.post("https://google.serper.dev/search", json=payload)

        if resp.status_code >= 400:
            raise JarvisError(
                f"Serper API error ({resp.status_code}): {resp.text[:250]}",
                status_code=502,
                error_code="WEB_SEARCH_PROVIDER_ERROR",
            )

        results = resp.json().get("organic") or []
        sources: list[SearchSource] = []
        for item in results:
            url = str(item.get("link") or "").strip()
            if not url.startswith(("http://", "https://")):
                continue
            sources.append(
                SearchSource(
                    title=str(item.get("title") or url).strip()[:200],
                    url=url,
                    domain=_extract_domain(url),
                    snippet=str(item.get("snippet") or "").strip()[:1200],
                    published_at=item.get("date"),
                )
            )
        return sources


class SearXNGSearchProvider(BaseSearchProvider):
    provider_id = "searxng"
    display_name = "SearXNG (Self-Hosted)"
    requires_api_key = False

    def is_configured(self) -> bool:
        return bool(self._settings.searxng_base_url.strip())

    def required_env_vars(self) -> list[str]:
        return ["SEARXNG_BASE_URL"]

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        freshness: str = "all",
        timeout_seconds: float = 15.0,
    ) -> list[SearchSource]:
        base = self._settings.searxng_base_url.strip().rstrip("/")
        if not base:
            raise JarvisError("SEARXNG_BASE_URL is not configured.", status_code=503, error_code="WEB_SEARCH_UNAVAILABLE")

        params: dict[str, Any] = {"q": query, "format": "json"}
        if freshness in {"day", "week", "month", "year"}:
            params["time_range"] = freshness

        async with self._build_client(timeout_seconds) as client:
            resp = await client.get(f"{base}/search", params=params)

        if resp.status_code >= 400:
            raise JarvisError(
                f"SearXNG error ({resp.status_code}): {resp.text[:250]}",
                status_code=502,
                error_code="WEB_SEARCH_PROVIDER_ERROR",
            )

        results = (resp.json().get("results") or [])[: max(1, min(max_results, 10))]
        sources: list[SearchSource] = []
        for item in results:
            url = str(item.get("url") or "").strip()
            if not url.startswith(("http://", "https://")):
                continue
            sources.append(
                SearchSource(
                    title=str(item.get("title") or url).strip()[:200],
                    url=url,
                    domain=_extract_domain(url),
                    snippet=str(item.get("content") or "").strip()[:1200],
                    published_at=item.get("publishedDate"),
                    score=item.get("score"),
                )
            )
        return sources


def _extract_domain(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except Exception:
        return ""
