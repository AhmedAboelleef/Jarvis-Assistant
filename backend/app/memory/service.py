"""MemoryService: CRUD, deduplication, hybrid search, and AI context retrieval."""

from datetime import datetime, timezone
import hashlib
import json
import logging
from typing import Any, Optional

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.exceptions import JarvisError, NotFoundError
from app.db.models import ChatMessage, MemoryItem, MemorySettings
from app.memory.secret_guard import assert_no_secrets
from app.memory.vector_store import (
    DatabaseVectorStore,
    LocalSQLiteVectorStore,
    TOKEN_RE,
    normalize_multilingual_text,
)

logger = logging.getLogger("jarvis.memory")

MEMORY_CATEGORIES = ("preference", "fact", "project", "conversation")
NEAR_DUPLICATE_SIMILARITY_THRESHOLD = 0.92


def _compute_content_hash(content: str) -> str:
    normalized = normalize_multilingual_text(content)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _parse_tags(raw_json: Optional[str]) -> list[str]:
    if not raw_json:
        return []
    try:
        parsed = json.loads(raw_json)
        return [str(x) for x in parsed] if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


def _serialize_memory(item: MemoryItem, score: Optional[float] = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": item.id,
        "category": item.category,
        "memory_key": item.memory_key,
        "content": item.content,
        "tags": _parse_tags(item.tags_json),
        "source": item.source,
        "approved": item.approved,
        "importance": item.importance,
        "access_count": item.access_count,
        "last_accessed_at": item.last_accessed_at.isoformat() if item.last_accessed_at else None,
        "created_at": item.created_at.isoformat(),
        "updated_at": item.updated_at.isoformat(),
    }
    if score is not None:
        payload["relevance_score"] = round(score, 4)
    return payload


class MemoryService:
    """Manages persistent long-term memories in SQLite/PostgreSQL + vector search."""

    def __init__(
        self,
        settings: Settings,
        session_factory: Optional[sessionmaker[Session]] = None,
    ) -> None:
        self._settings = settings
        if session_factory is not None and (settings.uses_postgres or settings.is_cloud_mode):
            self._vector_store: DatabaseVectorStore | LocalSQLiteVectorStore = DatabaseVectorStore(
                session_factory
            )
        else:
            self._vector_store = LocalSQLiteVectorStore(settings.resolved_vector_db_path)

    @property
    def vector_store(self) -> DatabaseVectorStore | LocalSQLiteVectorStore:
        return self._vector_store

    def _validate_category(self, category: str) -> str:
        clean = category.strip().lower()
        if clean not in MEMORY_CATEGORIES:
            raise JarvisError(
                message=f"Invalid memory category '{category}'. Allowed: {', '.join(MEMORY_CATEGORIES)}",
                status_code=422,
                error_code="INVALID_MEMORY_CATEGORY",
            )
        return clean

    def get_or_init_settings(self, db: Session) -> MemorySettings:
        """Fetch persisted memory settings, seeding from .env defaults if absent."""
        cfg = db.get(MemorySettings, 1)
        if cfg is None:
            cfg = MemorySettings(
                id=1,
                memory_enabled=self._settings.memory_enabled_default,
                semantic_search_enabled=self._settings.memory_semantic_enabled_default,
                max_context_items=max(1, min(20, self._settings.memory_max_context_items)),
            )
            db.add(cfg)
            db.commit()
            db.refresh(cfg)
        return cfg

    def update_settings(
        self,
        db: Session,
        *,
        memory_enabled: Optional[bool] = None,
        semantic_search_enabled: Optional[bool] = None,
        max_context_items: Optional[int] = None,
    ) -> MemorySettings:
        """Persist memory enable/disable and semantic search toggles."""
        cfg = self.get_or_init_settings(db)
        if memory_enabled is not None:
            cfg.memory_enabled = memory_enabled
        if semantic_search_enabled is not None:
            cfg.semantic_search_enabled = semantic_search_enabled
        if max_context_items is not None:
            cfg.max_context_items = max(1, min(20, int(max_context_items)))
        cfg.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(cfg)
        return cfg

    def serialize_settings(self, cfg: MemorySettings) -> dict[str, Any]:
        return {
            "memory_enabled": cfg.memory_enabled,
            "semantic_search_enabled": cfg.semantic_search_enabled,
            "max_context_items": cfg.max_context_items,
            "vector_index_count": self._vector_store.count(),
            "updated_at": cfg.updated_at.isoformat(),
        }

    def save_memory(
        self,
        db: Session,
        *,
        category: str,
        content: str,
        memory_key: Optional[str] = None,
        tags: Optional[list[str]] = None,
        source: str = "user",
        approved: bool = True,
        importance: int = 5,
    ) -> dict[str, Any]:
        """Create a memory or deduplicate/update if an equivalent key or content already exists."""
        clean_category = self._validate_category(category)
        clean_content = content.strip()
        if not clean_content:
            raise JarvisError("Memory content cannot be empty", status_code=422, error_code="EMPTY_MEMORY")

        clean_key = memory_key.strip()[:128] if memory_key and memory_key.strip() else None
        clean_tags = [t.strip() for t in (tags or []) if t.strip()][:16]
        clamped_importance = max(1, min(10, int(importance)))

        # Strictly block API keys, passwords, and secrets before any storage
        assert_no_secrets(clean_content, memory_key=clean_key, tags=clean_tags)

        content_hash = _compute_content_hash(clean_content)
        now = datetime.now(timezone.utc)

        # 1. Deduplicate / Upsert by (category, memory_key)
        if clean_key:
            existing_by_key = db.scalar(
                select(MemoryItem).where(
                    MemoryItem.category == clean_category,
                    MemoryItem.memory_key == clean_key,
                )
            )
            if existing_by_key is not None:
                try:
                    existing_by_key.content = clean_content
                    existing_by_key.content_hash = content_hash
                    existing_by_key.tags_json = json.dumps(clean_tags) if clean_tags else None
                    existing_by_key.approved = approved
                    existing_by_key.importance = max(existing_by_key.importance, clamped_importance)
                    existing_by_key.updated_at = now
                    db.flush()
                    self._vector_store.upsert(existing_by_key.id, clean_category, clean_content, db=db)
                    db.commit()
                    db.refresh(existing_by_key)
                except Exception:
                    db.rollback()
                    raise
                return {
                    "action": "updated",
                    "deduplicated": True,
                    "memory": _serialize_memory(existing_by_key),
                }

        # 2. Deduplicate by exact normalized content hash
        existing_by_hash = db.scalar(
            select(MemoryItem).where(
                MemoryItem.category == clean_category,
                MemoryItem.content_hash == content_hash,
            )
        )
        if existing_by_hash is not None:
            merged_tags = sorted(set(_parse_tags(existing_by_hash.tags_json) + clean_tags))
            existing_by_hash.tags_json = json.dumps(merged_tags) if merged_tags else None
            existing_by_hash.importance = max(existing_by_hash.importance, clamped_importance)
            existing_by_hash.approved = existing_by_hash.approved or approved
            existing_by_hash.updated_at = now
            db.commit()
            db.refresh(existing_by_hash)
            return {
                "action": "deduplicated",
                "deduplicated": True,
                "memory": _serialize_memory(existing_by_hash),
            }

        # 3. Near-duplicate detection via local vector index within same category
        vector_matches = self._vector_store.search(
            clean_content,
            top_k=3,
            category=clean_category,
        )
        for matched_id, sim in vector_matches:
            if sim >= NEAR_DUPLICATE_SIMILARITY_THRESHOLD:
                candidate = db.get(MemoryItem, matched_id)
                if candidate is not None:
                    merged_tags = sorted(set(_parse_tags(candidate.tags_json) + clean_tags))
                    candidate.tags_json = json.dumps(merged_tags) if merged_tags else None
                    candidate.importance = max(candidate.importance, clamped_importance)
                    candidate.updated_at = now
                    db.commit()
                    db.refresh(candidate)
                    return {
                        "action": "deduplicated",
                        "deduplicated": True,
                        "memory": _serialize_memory(candidate, score=sim),
                    }

        # 4. Insert new memory + index vector atomically
        item = MemoryItem(
            category=clean_category,
            memory_key=clean_key,
            content=clean_content,
            content_hash=content_hash,
            tags_json=json.dumps(clean_tags) if clean_tags else None,
            source=source.strip()[:32] or "user",
            approved=approved,
            importance=clamped_importance,
        )
        try:
            db.add(item)
            db.flush()
            self._vector_store.upsert(item.id, clean_category, clean_content, db=db)
            db.commit()
            db.refresh(item)
        except Exception:
            db.rollback()
            raise

        return {
            "action": "created",
            "deduplicated": False,
            "memory": _serialize_memory(item),
        }

    def list_memories(
        self,
        db: Session,
        *,
        category: Optional[str] = None,
        approved_only: bool = False,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """List stored memories ordered by most recently updated."""
        stmt = select(MemoryItem)
        if category:
            stmt = stmt.where(MemoryItem.category == self._validate_category(category))
        if approved_only:
            stmt = stmt.where(MemoryItem.approved.is_(True))
        stmt = stmt.order_by(desc(MemoryItem.updated_at), desc(MemoryItem.id)).limit(limit)
        rows = list(db.scalars(stmt).all())
        return [_serialize_memory(row) for row in rows]

    def get_memory(self, db: Session, memory_id: int) -> MemoryItem:
        item = db.get(MemoryItem, memory_id)
        if item is None:
            raise NotFoundError(f"Memory #{memory_id} not found")
        return item

    def update_memory(
        self,
        db: Session,
        memory_id: int,
        *,
        category: Optional[str] = None,
        memory_key: Optional[str] = None,
        content: Optional[str] = None,
        tags: Optional[list[str]] = None,
        approved: Optional[bool] = None,
        importance: Optional[int] = None,
    ) -> dict[str, Any]:
        """Update an existing memory entry and re-index it."""
        item = self.get_memory(db, memory_id)

        next_category = self._validate_category(category) if category is not None else item.category
        next_key = (
            (memory_key.strip()[:128] or None)
            if memory_key is not None
            else item.memory_key
        )
        next_content = content.strip() if content is not None else item.content
        if not next_content:
            raise JarvisError("Memory content cannot be empty", status_code=422, error_code="EMPTY_MEMORY")
        next_tags = (
            [t.strip() for t in tags if t.strip()][:16]
            if tags is not None
            else _parse_tags(item.tags_json)
        )

        assert_no_secrets(next_content, memory_key=next_key, tags=next_tags)

        try:
            item.category = next_category
            item.memory_key = next_key
            item.content = next_content
            item.content_hash = _compute_content_hash(next_content)
            item.tags_json = json.dumps(next_tags) if next_tags else None
            if approved is not None:
                item.approved = approved
            if importance is not None:
                item.importance = max(1, min(10, int(importance)))
            item.updated_at = datetime.now(timezone.utc)

            db.flush()
            self._vector_store.upsert(item.id, item.category, item.content, db=db)
            db.commit()
            db.refresh(item)
        except Exception:
            db.rollback()
            raise
        return _serialize_memory(item)

    def delete_memory(self, db: Session, memory_id: int) -> None:
        """Delete a memory from primary DB and vector store without leaving orphans."""
        item = self.get_memory(db, memory_id)
        if isinstance(self._vector_store, DatabaseVectorStore):
            try:
                self._vector_store.delete(memory_id, db=db)
                db.delete(item)
                db.commit()
            except Exception:
                db.rollback()
                raise
        else:
            db.delete(item)
            db.commit()
            self._vector_store.delete(memory_id)

    def search_memories(
        self,
        db: Session,
        *,
        query: str,
        category: Optional[str] = None,
        approved_only: bool = False,
        limit: int = 15,
    ) -> list[dict[str, Any]]:
        """Hybrid lexical + optional local vector semantic search over stored memories."""
        clean_query = query.strip()
        if not clean_query:
            return self.list_memories(
                db,
                category=category,
                approved_only=approved_only,
                limit=limit,
            )

        cfg = self.get_or_init_settings(db)
        clean_category = self._validate_category(category) if category else None

        stmt = select(MemoryItem)
        if clean_category:
            stmt = stmt.where(MemoryItem.category == clean_category)
        if approved_only:
            stmt = stmt.where(MemoryItem.approved.is_(True))
        candidates = list(db.scalars(stmt).all())

        semantic_scores: dict[int, float] = {}
        if cfg.semantic_search_enabled:
            for mem_id, sim in self._vector_store.search(
                clean_query,
                top_k=max(20, limit * 3),
                category=clean_category,
            ):
                semantic_scores[mem_id] = sim

        norm_query = normalize_multilingual_text(clean_query)
        query_tokens = set(TOKEN_RE.findall(norm_query))

        ranked: list[tuple[float, MemoryItem]] = []
        for item in candidates:
            norm_text = normalize_multilingual_text(
                f"{item.memory_key or ''} {item.content} {' '.join(_parse_tags(item.tags_json))}"
            )
            item_tokens = set(TOKEN_RE.findall(norm_text))

            lexical_score = 0.0
            if norm_query and norm_query in norm_text:
                lexical_score = 0.85
            elif query_tokens and item_tokens:
                overlap = len(query_tokens & item_tokens)
                if overlap > 0:
                    lexical_score = 0.65 * (overlap / len(query_tokens))

            sem_score = semantic_scores.get(item.id, 0.0)
            importance_boost = (item.importance / 10.0) * 0.1
            combined = max(lexical_score, sem_score) + (0.25 * min(lexical_score, sem_score)) + importance_boost

            if lexical_score > 0.0 or sem_score >= 0.12:
                ranked.append((combined, item))

        ranked.sort(key=lambda pair: pair[0], reverse=True)
        return [_serialize_memory(item, score=score) for score, item in ranked[:limit]]

    def retrieve_relevant_context(
        self,
        db: Session,
        query: str,
        limit: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        """Retrieve relevant approved memories to inject into AI context before generation."""
        cfg = self.get_or_init_settings(db)
        if not cfg.memory_enabled:
            return []

        max_items = limit or cfg.max_context_items
        selected_by_id: dict[int, dict[str, Any]] = {}

        # Always prioritize top user preferences (importance >= 6) + query-relevant memories
        pref_rows = list(
            db.scalars(
                select(MemoryItem)
                .where(
                    MemoryItem.category == "preference",
                    MemoryItem.approved.is_(True),
                )
                .order_by(desc(MemoryItem.importance), desc(MemoryItem.updated_at))
                .limit(min(3, max_items))
            ).all()
        )
        for pref in pref_rows:
            selected_by_id[pref.id] = _serialize_memory(pref, score=1.0)

        matches = self.search_memories(
            db,
            query=query,
            approved_only=True,
            limit=max_items,
        )
        for match in matches:
            if len(selected_by_id) >= max_items:
                break
            selected_by_id.setdefault(match["id"], match)

        # Fallback: include top recent approved project/fact entries if room remains
        if len(selected_by_id) < max_items:
            recent_rows = list(
                db.scalars(
                    select(MemoryItem)
                    .where(MemoryItem.approved.is_(True))
                    .order_by(desc(MemoryItem.importance), desc(MemoryItem.updated_at))
                    .limit(max_items)
                ).all()
            )
            for row in recent_rows:
                if len(selected_by_id) >= max_items:
                    break
                selected_by_id.setdefault(row.id, _serialize_memory(row, score=0.25))

        results = list(selected_by_id.values())[:max_items]
        if results:
            now = datetime.now(timezone.utc)
            for entry in results:
                db_item = db.get(MemoryItem, entry["id"])
                if db_item is not None:
                    db_item.access_count += 1
                    db_item.last_accessed_at = now
            db.commit()

        return results

    def search_conversation_history(
        self,
        db: Session,
        query: str,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Search persisted conversation messages in SQLite for historical recall."""
        clean_q = query.strip()
        stmt = select(ChatMessage).order_by(desc(ChatMessage.id)).limit(100)
        rows = list(db.scalars(stmt).all())
        if not clean_q:
            matches = rows[:limit]
        else:
            norm_q = normalize_multilingual_text(clean_q)
            matches = [
                row
                for row in rows
                if norm_q in normalize_multilingual_text(row.content)
            ][:limit]

        return [
            {
                "id": row.id,
                "conversation_id": row.conversation_id,
                "role": row.role,
                "content": row.content,
                "created_at": row.created_at.isoformat(),
            }
            for row in matches
        ]
