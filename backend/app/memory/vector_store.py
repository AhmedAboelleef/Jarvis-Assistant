"""Local SQLite-backed vector store for optional semantic memory search."""

import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import MemoryVector

VECTOR_DIMS = 256
ARABIC_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670]")
TOKEN_RE = re.compile(r"[a-zA-Z0-9\u0600-\u06FF_]+")


def normalize_multilingual_text(text: str) -> str:
    """Normalize English and Arabic text for consistent lexical/semantic matching."""
    cleaned = ARABIC_DIACRITICS_RE.sub("", text.lower().strip())
    cleaned = (
        cleaned.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ى", "ي")
        .replace("ة", "ه")
    )
    return " ".join(cleaned.split())


def compute_embedding(text: str, dims: int = VECTOR_DIMS) -> list[float]:
    """Compute a deterministic L2-normalized multilingual feature-hashed vector."""
    norm = normalize_multilingual_text(text)
    if not norm:
        return [0.0] * dims

    vec = [0.0] * dims
    tokens = TOKEN_RE.findall(norm)

    # Word unigrams (higher weight) + bigrams
    features: list[tuple[str, float]] = [(f"w:{tok}", 2.0) for tok in tokens]
    for i in range(len(tokens) - 1):
        features.append((f"b:{tokens[i]}_{tokens[i + 1]}", 1.5))

    # Character 3-grams for morphological & Arabic/Egyptian dialect resilience
    compact = norm.replace(" ", "_")
    for i in range(max(0, len(compact) - 2)):
        features.append((f"c:{compact[i : i + 3]}", 1.0))

    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "little") % dims
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[bucket] += sign * weight

    norm_sq = sum(v * v for v in vec)
    if norm_sq <= 0.0:
        return vec
    inv_norm = 1.0 / math.sqrt(norm_sq)
    return [round(v * inv_norm, 6) for v in vec]


def cosine_similarity(v1: list[float], v2: list[float]) -> float:
    """Compute cosine similarity between two L2-normalized vectors."""
    if not v1 or not v2 or len(v1) != len(v2):
        return 0.0
    score = sum(a * b for a, b in zip(v1, v2))
    return max(0.0, min(1.0, score))


class LocalSQLiteVectorStore:
    """Persisted local vector index stored in an isolated SQLite database file."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self._db_path))
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memory_vectors (
                    memory_id INTEGER PRIMARY KEY,
                    category TEXT NOT NULL,
                    vector_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def upsert(self, memory_id: int, category: str, text: str, *, db: Optional[Session] = None) -> None:
        """Compute and persist vector embedding for a memory item."""
        vec = compute_embedding(text)
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO memory_vectors (memory_id, category, vector_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(memory_id) DO UPDATE SET
                    category = excluded.category,
                    vector_json = excluded.vector_json,
                    updated_at = excluded.updated_at
                """,
                (memory_id, category, json.dumps(vec), now),
            )
            conn.commit()

    def delete(self, memory_id: int, *, db: Optional[Session] = None) -> None:
        """Remove a memory vector by memory ID."""
        with self._connect() as conn:
            conn.execute("DELETE FROM memory_vectors WHERE memory_id = ?", (memory_id,))
            conn.commit()

    def search(
        self,
        query: str,
        top_k: int = 10,
        category: Optional[str] = None,
    ) -> list[tuple[int, float]]:
        """Return [(memory_id, cosine_similarity)] ranked descending."""
        query_vec = compute_embedding(query)
        if not any(query_vec):
            return []

        with self._connect() as conn:
            if category:
                rows = conn.execute(
                    "SELECT memory_id, vector_json FROM memory_vectors WHERE category = ?",
                    (category,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT memory_id, vector_json FROM memory_vectors"
                ).fetchall()

        scored: list[tuple[int, float]] = []
        for mem_id, raw_vec in rows:
            try:
                vec = json.loads(raw_vec)
            except json.JSONDecodeError:
                continue
            sim = cosine_similarity(query_vec, vec)
            if sim > 0.0:
                scored.append((int(mem_id), round(sim, 4)))

        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:top_k]

    def count(self) -> int:
        """Return total indexed vector count."""
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) FROM memory_vectors").fetchone()
            return int(row[0]) if row else 0


class DatabaseVectorStore:
    """Primary-database vector store (Neon PostgreSQL / SQLAlchemy) avoiding ephemeral disk."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def _upsert_in_session(self, db: Session, memory_id: int, category: str, encoded: str) -> None:
        now = datetime.now(timezone.utc)
        row = db.get(MemoryVector, memory_id)
        if row is None:
            row = MemoryVector(
                memory_id=memory_id,
                category=category,
                vector_json=encoded,
                updated_at=now,
            )
            db.add(row)
        else:
            row.category = category
            row.vector_json = encoded
            row.updated_at = now
        db.flush()

    def upsert(self, memory_id: int, category: str, text: str, *, db: Optional[Session] = None) -> None:
        """Compute and persist vector embedding in the primary database (transactional when db is supplied)."""
        vec = compute_embedding(text)
        encoded = json.dumps(vec)
        if db is not None:
            self._upsert_in_session(db, memory_id, category, encoded)
            return

        with self._session_factory() as own_db:
            try:
                self._upsert_in_session(own_db, memory_id, category, encoded)
                own_db.commit()
            except Exception:
                own_db.rollback()
                raise

    def delete(self, memory_id: int, *, db: Optional[Session] = None) -> None:
        """Remove a memory vector by memory ID (transactional when db is supplied)."""
        stmt = delete(MemoryVector).where(MemoryVector.memory_id == memory_id)
        if db is not None:
            db.execute(stmt)
            db.flush()
            return

        with self._session_factory() as own_db:
            try:
                own_db.execute(stmt)
                own_db.commit()
            except Exception:
                own_db.rollback()
                raise

    def search(
        self,
        query: str,
        top_k: int = 10,
        category: Optional[str] = None,
    ) -> list[tuple[int, float]]:
        """Return [(memory_id, cosine_similarity)] ranked descending."""
        query_vec = compute_embedding(query)
        if not any(query_vec):
            return []

        with self._session_factory() as db:
            stmt = select(MemoryVector.memory_id, MemoryVector.vector_json)
            if category:
                stmt = stmt.where(MemoryVector.category == category)
            rows = db.execute(stmt).all()

        scored: list[tuple[int, float]] = []
        for mem_id, raw_vec in rows:
            try:
                vec = json.loads(raw_vec)
            except json.JSONDecodeError:
                continue
            sim = cosine_similarity(query_vec, vec)
            if sim > 0.0:
                scored.append((int(mem_id), round(sim, 4)))

        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:top_k]

    def count(self) -> int:
        """Return total indexed vector count."""
        with self._session_factory() as db:
            val = db.scalar(select(func.count()).select_from(MemoryVector))
            return int(val or 0)
