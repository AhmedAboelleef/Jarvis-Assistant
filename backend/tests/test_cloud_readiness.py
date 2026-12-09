"""Cloud deployment readiness tests: PostgreSQL config, DB vectors, worker leases, voice defaults, CORS, and PC guards."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import threading

from fastapi.testclient import TestClient
import pytest

from app.automation.service import AutomationEngineService
from app.core.config import PROJECT_ROOT, Settings
from app.db.models import (
    AutomationExecutionHistory,
    AutomationTask,
    MemoryItem,
    MemoryVector,
    SchedulerLease,
    SystemEvent,
    WhatsAppContact,
    WhatsAppScheduledItem,
)
from app.db.session import create_db_engine, create_session_factory, init_db
from app.main import create_app
from app.memory.service import MemoryService
from app.memory.vector_store import (
    DatabaseVectorStore,
    compute_embedding,
    cosine_similarity,
    normalize_multilingual_text,
)
from app.services.leader_lock import release_lease, try_acquire_or_renew_lease
from app.whatsapp.service import WhatsAppService


def _make_cloud_settings(tmp_path: Path, **overrides) -> Settings:
    db_file = tmp_path / "cloud_test.db"
    vec_file = tmp_path / "unused_local_vectors.db"
    params = dict(
        APP_NAME="JARVIS-Cloud-Test",
        APP_ENV="production",
        DEPLOYMENT_MODE="cloud",
        DEBUG=True,  # must resolve to False in cloud mode
        PORT=9123,
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        MEMORY_VECTOR_DB_PATH=str(vec_file),
        CORS_ORIGINS="https://jarvis-ui.pages.dev/,https://jarvis.example.com",
        GROQ_API_KEY="test-groq-key",
        KOKORO_MODEL_PATH=str(tmp_path / "missing_kokoro.onnx"),
        KOKORO_VOICES_PATH=str(tmp_path / "missing_voices.bin"),
    )
    params.update(overrides)
    return Settings(**params)


def test_postgres_url_normalization_and_cloud_binding() -> None:
    s1 = Settings(
        APP_ENV="production",
        DEPLOYMENT_MODE="cloud",
        PORT=10000,
        DATABASE_URL="postgres://user:pass@ep-demo.neon.tech/jarvis?sslmode=require",
        CORS_ORIGINS="https://jarvis.pages.dev",
    )
    assert s1.resolved_database_url == "postgresql+psycopg://user:pass@ep-demo.neon.tech/jarvis?sslmode=require"
    assert s1.uses_postgres is True
    assert s1.is_cloud_mode is True
    assert s1.resolved_host == "0.0.0.0"
    assert s1.resolved_port == 10000
    assert s1.resolved_debug is False
    assert s1.resolved_log_file is None

    s2 = Settings(
        APP_ENV="production",
        DEPLOYMENT_MODE="cloud",
        DATABASE_URL="postgresql://user:pass@ep-demo.neon.tech/jarvis",
        CORS_ORIGINS="https://jarvis.pages.dev/",
    )
    assert s2.resolved_database_url == "postgresql+psycopg://user:pass@ep-demo.neon.tech/jarvis"
    assert s2.validated_cors_origins == ["https://jarvis.pages.dev"]


def test_production_cors_rejects_wildcard() -> None:
    bad = Settings(
        APP_ENV="production",
        DEPLOYMENT_MODE="cloud",
        CORS_ORIGINS="https://jarvis.pages.dev,*",
    )
    with pytest.raises(ValueError, match="Wildcard CORS origin"):
        _ = bad.validated_cors_origins


def test_cloud_startup_vectors_in_primary_db_voice_defaults_and_pc_guards(tmp_path: Path) -> None:
    settings = _make_cloud_settings(tmp_path)
    app = create_app(settings_override=settings)

    with TestClient(app) as client:
        # Health reports cloud mode cleanly
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["deployment_mode"] == "cloud"
        assert health.json()["status"] == "healthy"

        # Voice settings seeded for cloud (no Kokoro dependency)
        voice_cfg = client.get("/api/v1/voice/settings")
        assert voice_cfg.status_code == 200
        vdata = voice_cfg.json()
        assert vdata["stt_engine"] == "groq_whisper"
        assert vdata["tts_engine"] == "edge_tts"

        # Memory uses DatabaseVectorStore inside primary DB, NOT local disk vector sqlite file
        assert isinstance(app.state.memory_service.vector_store, DatabaseVectorStore)
        assert not (tmp_path / "unused_local_vectors.db").exists()

        mem_res = client.post(
            "/api/v1/memory",
            json={
                "category": "fact",
                "memory_key": "cloud_db",
                "content": "JARVIS uses Neon PostgreSQL in cloud mode.",
                "importance": 8,
            },
        )
        assert mem_res.status_code == 201
        with app.state.session_factory() as db:
            assert db.query(MemoryVector).count() == 1

        # PC control endpoints are blocked in cloud mode (public internet safety)
        pc_open = client.post("/api/v1/pc/apps/open", json={"app_id": "notepad"})
        assert pc_open.status_code == 503
        assert pc_open.json()["error"]["code"] == "PC_AGENT_LOCAL_ONLY"

        # PC status still reports read-only metadata cleanly with cloud flags
        # Direct service check confirms cloud_mode=True & pc_control_available=False
        with app.state.session_factory() as db:
            pc_status = app.state.pc_agent_service.get_status(db)
            assert pc_status["cloud_mode"] is True
            assert pc_status["pc_control_available"] is False

        # PC automation creation is rejected in cloud mode, while standard reminders succeed
        bad_auto = client.post(
            "/api/v1/automation/tasks",
            json={
                "title": "Open Notepad on cloud",
                "kind": "pc_automation",
                "trigger_type": "startup",
                "action_type": "pc_open_app",
                "action_params": {"app_id": "notepad"},
            },
        )
        assert bad_auto.status_code == 503
        assert bad_auto.json()["error"]["code"] == "PC_AGENT_LOCAL_ONLY"

        good_auto = client.post(
            "/api/v1/automation/tasks",
            json={
                "title": "Cloud daily summary",
                "kind": "daily_summary",
                "trigger_type": "cron",
                "cron_expr": "0 22 * * *",
                "action_type": "daily_summary",
                "delivery_channel": "hud",
            },
        )
        assert good_auto.status_code == 200


def test_scheduler_leader_lease_prevents_duplicate_workers(tmp_path: Path) -> None:
    db_file = tmp_path / "lease_test.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    session_factory = create_session_factory(engine)

    try:
        with session_factory() as db:
            assert try_acquire_or_renew_lease(db, "automation_scheduler", "worker-a", ttl_seconds=60) is True
            assert try_acquire_or_renew_lease(db, "automation_scheduler", "worker-b", ttl_seconds=60) is False
            # Owner can renew cleanly
            assert try_acquire_or_renew_lease(db, "automation_scheduler", "worker-a", ttl_seconds=60) is True

            # Release lets worker-b take over
            release_lease(db, "automation_scheduler", "worker-a")
            assert try_acquire_or_renew_lease(db, "automation_scheduler", "worker-b", ttl_seconds=60) is True
    finally:
        engine.dispose()


def test_cloud_requirements_exclude_windows_only_packages() -> None:
    cloud_req = (PROJECT_ROOT / "requirements-cloud.txt").read_text(encoding="utf-8")
    cloud_packages = [
        line.strip().lower()
        for line in cloud_req.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert not any("pywin32" in pkg for pkg in cloud_packages)
    assert not any("pyautogui" in pkg for pkg in cloud_packages)
    assert any("psycopg[binary]" in pkg for pkg in cloud_packages)

    base_req = (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert 'pywin32>=308; sys_platform == "win32"' in base_req
    assert 'pyautogui>=0.9.54; sys_platform == "win32"' in base_req


def test_atomic_lease_concurrency_expired_takeover_and_conditional_release(tmp_path: Path) -> None:
    db_file = tmp_path / "lease_race.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    session_factory = create_session_factory(engine)

    try:
        # 1. 8 competing threads race at a barrier for initial acquisition -> strictly 1 winner
        worker_count = 8
        barrier = threading.Barrier(worker_count)

        def _try_acquire(worker_idx: int) -> bool:
            barrier.wait(timeout=5)
            with session_factory() as db:
                return try_acquire_or_renew_lease(
                    db,
                    "automation_scheduler",
                    f"worker-{worker_idx}",
                    ttl_seconds=60,
                )

        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            results = list(pool.map(_try_acquire, range(worker_count)))
        assert sum(1 for ok in results if ok) == 1

        winner = f"worker-{results.index(True)}"
        non_owner = f"worker-{(results.index(True) + 1) % worker_count}"

        # 2. Non-owner release must NOT delete winner's lease
        with session_factory() as db:
            assert release_lease(db, "automation_scheduler", non_owner) is False
            row = db.get(SchedulerLease, "automation_scheduler")
            assert row is not None
            assert row.holder_id == winner

        # 3. Expire the lease and verify 8 concurrent challengers yield strictly 1 takeover winner
        past = datetime.now(timezone.utc) - timedelta(seconds=120)
        with session_factory() as db:
            row = db.get(SchedulerLease, "automation_scheduler")
            assert row is not None
            row.expires_at = past
            db.commit()

        takeover_barrier = threading.Barrier(worker_count)

        def _try_takeover(idx: int) -> bool:
            takeover_barrier.wait(timeout=5)
            with session_factory() as db:
                return try_acquire_or_renew_lease(
                    db,
                    "automation_scheduler",
                    f"challenger-{idx}",
                    ttl_seconds=60,
                )

        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            takeover_results = list(pool.map(_try_takeover, range(worker_count)))
        assert sum(1 for ok in takeover_results if ok) == 1

        new_owner = f"challenger-{takeover_results.index(True)}"
        # Previous winner trying conditional release cannot delete new_owner's lease
        with session_factory() as db:
            assert release_lease(db, "automation_scheduler", winner) is False
            assert release_lease(db, "automation_scheduler", new_owner) is True
            assert db.get(SchedulerLease, "automation_scheduler") is None
    finally:
        engine.dispose()


def test_automation_and_whatsapp_lease_renewal_and_relinquish(tmp_path: Path) -> None:
    db_file = tmp_path / "worker_renew.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    session_factory = create_session_factory(engine)

    async def _run() -> None:
        s_a = _make_cloud_settings(tmp_path, SCHEDULER_LEADER_ID="node-a")
        s_b = _make_cloud_settings(tmp_path, SCHEDULER_LEADER_ID="node-b")
        auto_a = AutomationEngineService(s_a)
        auto_b = AutomationEngineService(s_b)

        await auto_a.start(session_factory, lease_ttl_seconds=20)
        assert auto_a.scheduler_running is True
        # Heartbeat renewal job must be registered with interval < lease TTL
        hb_job = auto_a._scheduler.get_job("__jarvis_lease_heartbeat__")  # type: ignore[union-attr]
        assert hb_job is not None
        assert hb_job.trigger.interval.total_seconds() < 20

        # Second worker cannot start duplicate APScheduler while node-a holds lease
        await auto_b.start(session_factory, lease_ttl_seconds=20)
        assert auto_b.scheduler_running is False

        # Simulate another worker stealing expired lease -> auto_a stops itself on renewal failure
        with session_factory() as db:
            row = db.get(SchedulerLease, "automation_scheduler")
            assert row is not None
            row.holder_id = "node-c:automation:999"
            row.expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
            db.commit()

        await auto_a._lease_heartbeat_job()
        assert auto_a.scheduler_running is False

        # Graceful stop on auto_a and auto_b must NOT delete node-c's lease
        await auto_a.stop()
        await auto_b.stop()
        with session_factory() as db:
            row = db.get(SchedulerLease, "automation_scheduler")
            assert row is not None
            assert row.holder_id == "node-c:automation:999"

        # WhatsApp loop: acquires lease, processes, relinquishes and stops when renewal fails
        wa = WhatsAppService(s_a)
        # Pre-seed another active owner after 1st poll via process_due_scheduled_items hook
        calls = 0

        async def _steal_after_first_dispatch(db_sess, **_kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                row_wa = db_sess.get(SchedulerLease, "whatsapp_scheduler")
                assert row_wa is not None
                row_wa.holder_id = "other-wa-leader"
                row_wa.expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
                db_sess.commit()
            return {"checked_at": "", "dispatched": 0, "failed": 0, "results": []}

        wa.process_due_scheduled_items = _steal_after_first_dispatch  # type: ignore[method-assign]
        await asyncio.wait_for(
            wa.run_scheduler_loop(
                session_factory,
                poll_seconds=0.05,
                lease_ttl_seconds=30,
                stop_on_lease_loss=True,
            ),
            timeout=3.0,
        )
        assert calls == 1
        assert wa.is_leader is False
        # Must not delete other-wa-leader's lease during finally cleanup
        with session_factory() as db:
            row_wa = db.get(SchedulerLease, "whatsapp_scheduler")
            assert row_wa is not None
            assert row_wa.holder_id == "other-wa-leader"

    try:
        asyncio.run(_run())
    finally:
        engine.dispose()


def test_arabic_egyptian_diacritics_and_english_normalization() -> None:
    # Verify actual Arabic Unicode characters and zero mojibake
    raw_arabic = "\u0623\u062d\u0645\u062f \u0625\u0628\u0631\u0627\u0647\u064a\u0645 \u0622\u0645\u0646\u0629 \u0633\u0644\u0645\u0649 \u0645\u062f\u0631\u0633\u0629"
    assert normalize_multilingual_text(raw_arabic) == "احمد ابراهيم امنه سلمي مدرسه"

    # Diacritics stripped cleanly (e.g., tashkeel on Egyptian & MSA Arabic)
    with_tashkeel = "الْجَارْفِيسُ الذَّكِيُّ بِفَهْمِ اللُّغَةِ الْعَرَبِيَّةِ"
    without_tashkeel = "الجارفيس الذكي بفهم اللغه العربيه"
    assert normalize_multilingual_text(with_tashkeel) == normalize_multilingual_text(without_tashkeel)

    # Egyptian Arabic colloquial phrase similarity across diacritics and hamza forms
    egyptian_a = "إزيك يا أحمد عامل إيه النهاردة؟ عايز أفتح النوتباد"
    egyptian_b = "ازيك يا احمد عامل ايه النهاردة عايز افتح النوتباد"
    egyptian_diacritics = "إِزَّيَّكْ يَا أَحْمَدْ عَامِلْ إِيهْ النَّهَارْدَة؟ عَايِزْ أَفْتَحْ النُّوتْبَادْ"
    assert normalize_multilingual_text(egyptian_a).replace("؟", "") == normalize_multilingual_text(egyptian_b)
    assert cosine_similarity(compute_embedding(egyptian_a), compute_embedding(egyptian_diacritics)) == pytest.approx(1.0, abs=1e-4)
    sim = cosine_similarity(compute_embedding(egyptian_a), compute_embedding(egyptian_b))
    assert sim > 0.85

    # English + mixed normalization
    assert normalize_multilingual_text("  Hello   JARVIS   World! ") == "hello jarvis world!"
    mixed_sim = cosine_similarity(
        compute_embedding("JARVIS افتح البرنامج على Windows"),
        compute_embedding("jarvis أفتح البرنامج علي windows"),
    )
    assert mixed_sim > 0.85


def test_database_vector_store_transaction_atomicity_and_sync(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _make_cloud_settings(tmp_path)
    engine = create_db_engine(settings.resolved_database_url)
    init_db(engine)
    session_factory = create_session_factory(engine)
    mem_service = MemoryService(settings, session_factory=session_factory)

    try:
        with session_factory() as db:
            # 1. Atomic create
            created = mem_service.save_memory(
                db,
                category="preference",
                memory_key="lang_pref",
                content="User prefers Egyptian Arabic and concise English answers.",
                importance=8,
            )
            mem_id = created["memory"]["id"]
            vec_row = db.get(MemoryVector, mem_id)
            assert vec_row is not None
            initial_vec = vec_row.vector_json

            # 2. Atomic key-upsert refreshes vector
            mem_service.save_memory(
                db,
                category="preference",
                memory_key="lang_pref",
                content="User speaks Cairene Egyptian dialect and loves FastAPI.",
                importance=9,
            )
            db.expire_all()
            updated_vec_row = db.get(MemoryVector, mem_id)
            assert updated_vec_row is not None
            assert updated_vec_row.vector_json != initial_vec

            # 3. Direct update_memory updates both category & vector
            mem_service.update_memory(
                db,
                mem_id,
                category="project",
                content="Building JARVIS Neon Postgres cloud architecture.",
            )
            db.expire_all()
            vec_after_update = db.get(MemoryVector, mem_id)
            assert vec_after_update is not None
            assert vec_after_update.category == "project"
            snapshot_vec = vec_after_update.vector_json

            # 4. Rollback safety on update failure: neither MemoryItem nor MemoryVector becomes stale
            def _boom(*_args, **_kwargs):
                raise RuntimeError("Simulated DB vector failure")

            monkeypatch.setattr(DatabaseVectorStore, "_upsert_in_session", _boom)
            with pytest.raises(RuntimeError, match="Simulated DB vector failure"):
                mem_service.update_memory(db, mem_id, content="Should roll back completely")

            db.expire_all()
            item_after_fail = db.get(MemoryItem, mem_id)
            vec_after_fail = db.get(MemoryVector, mem_id)
            assert item_after_fail is not None
            assert item_after_fail.content == "Building JARVIS Neon Postgres cloud architecture."
            assert vec_after_fail is not None
            assert vec_after_fail.vector_json == snapshot_vec

            # 5. Rollback safety on create failure: zero orphaned MemoryItem or MemoryVector
            with pytest.raises(RuntimeError, match="Simulated DB vector failure"):
                mem_service.save_memory(
                    db,
                    category="fact",
                    content="Transient fact that must roll back",
                )
            assert db.query(MemoryItem).count() == 1
            assert db.query(MemoryVector).count() == 1

            # 6. Delete removes both MemoryItem and MemoryVector atomically (no orphans)
            monkeypatch.undo()
            mem_service.delete_memory(db, mem_id)
            assert db.query(MemoryItem).count() == 0
            assert db.query(MemoryVector).count() == 0
    finally:
        engine.dispose()


def test_whatsapp_long_dispatch_keeps_lease_renewed_and_blocks_second_worker(tmp_path: Path) -> None:
    db_file = tmp_path / "wa_long_dispatch.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as db:
        db.add(
            WhatsAppContact(
                wa_id="201001234567",
                display_name="Sir",
                approved=True,
                opted_in=True,
                last_inbound_at=datetime.now(timezone.utc),
            )
        )
        db.add(
            WhatsAppScheduledItem(
                wa_id="201001234567",
                kind="reminder",
                title="Long Dispatch Test",
                message="Confirm single execution",
                next_run_at=datetime.now(timezone.utc) - timedelta(seconds=5),
                status="pending",
                use_template=False,
            )
        )
        db.commit()

    async def _run() -> None:
        wa_a = WhatsAppService(_make_cloud_settings(tmp_path, SCHEDULER_LEADER_ID="wa-node-a"))
        wa_b = WhatsAppService(_make_cloud_settings(tmp_path, SCHEDULER_LEADER_ID="wa-node-b"))
        sent_by: list[str] = []
        send_started = asyncio.Event()
        send_finished = asyncio.Event()

        async def _slow_send_a(_db, *, to_phone: str, body: str, message_type: str = "text", **_kw):
            sent_by.append("a")
            send_started.set()
            # Exceed both poll_seconds (0.1s) and lease_ttl_seconds (2s) cleanly
            await asyncio.sleep(2.4)
            send_finished.set()
            return {"status": "sent", "to": to_phone, "body": body}

        async def _send_b(_db, *, to_phone: str, body: str, message_type: str = "text", **_kw):
            sent_by.append("b")
            return {"status": "sent", "to": to_phone, "body": body}

        wa_a.send_text = _slow_send_a  # type: ignore[method-assign]
        wa_b.send_text = _send_b  # type: ignore[method-assign]

        task_a = asyncio.create_task(
            wa_a.run_scheduler_loop(
                session_factory,
                poll_seconds=0.05,
                lease_ttl_seconds=2,
                heartbeat_interval_seconds=0.35,
            )
        )
        await asyncio.wait_for(send_started.wait(), timeout=2.0)

        # Launch second worker while first worker is still awaiting slow dispatch past TTL
        task_b = asyncio.create_task(
            wa_b.run_scheduler_loop(
                session_factory,
                poll_seconds=0.05,
                lease_ttl_seconds=2,
                heartbeat_interval_seconds=0.35,
            )
        )
        await asyncio.wait_for(send_finished.wait(), timeout=4.0)
        await asyncio.sleep(0.15)

        assert sent_by == ["a"]
        assert wa_b.is_leader is False

        for t in (task_a, task_b):
            t.cancel()
        await asyncio.gather(task_a, task_b, return_exceptions=True)

        with session_factory() as db:
            assert db.get(SchedulerLease, "whatsapp_scheduler") is None

    try:
        asyncio.run(_run())
    finally:
        engine.dispose()


def test_whatsapp_lease_loss_mid_inflight_dispatch_halts_remaining_items(tmp_path: Path) -> None:
    db_file = tmp_path / "wa_lease_loss.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as db:
        db.add(
            WhatsAppContact(
                wa_id="201001234567",
                display_name="Sir",
                approved=True,
                opted_in=True,
                last_inbound_at=datetime.now(timezone.utc),
            )
        )
        for idx in range(2):
            db.add(
                WhatsAppScheduledItem(
                    wa_id="201001234567",
                    kind="reminder",
                    title=f"Item {idx}",
                    message=f"Body {idx}",
                    next_run_at=datetime.now(timezone.utc) - timedelta(seconds=10 - idx),
                    status="pending",
                    use_template=False,
                )
            )
        db.commit()

    async def _run() -> None:
        wa_a = WhatsAppService(_make_cloud_settings(tmp_path, SCHEDULER_LEADER_ID="wa-node-a"))
        sends: list[str] = []

        async def _slow_send_stolen(_db, *, to_phone: str, body: str, message_type: str = "text", **_kw):
            sends.append(body)
            # First send runs while an external worker steals leadership before Item 2
            with session_factory() as steal_db:
                row = steal_db.get(SchedulerLease, "whatsapp_scheduler")
                assert row is not None
                row.holder_id = "wa-external-leader"
                row.expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
                steal_db.commit()
            await asyncio.sleep(0.5)
            return {"status": "sent", "to": to_phone}

        wa_a.send_text = _slow_send_stolen  # type: ignore[method-assign]

        await asyncio.wait_for(
            wa_a.run_scheduler_loop(
                session_factory,
                poll_seconds=0.05,
                lease_ttl_seconds=2,
                heartbeat_interval_seconds=0.1,
                stop_on_lease_loss=True,
            ),
            timeout=3.0,
        )

        # Only Item 0 could start before heartbeat + fencing cancelled/halted Item 1
        assert len(sends) == 1
        assert wa_a.is_leader is False
        with session_factory() as db:
            row = db.get(SchedulerLease, "whatsapp_scheduler")
            assert row is not None
            assert row.holder_id == "wa-external-leader"
            pending = db.query(WhatsAppScheduledItem).filter(WhatsAppScheduledItem.status == "pending").count()
            assert pending >= 1

    try:
        asyncio.run(_run())
    finally:
        engine.dispose()


def test_automation_shutdown_awaits_inflight_job_and_handles_timeout_safely(tmp_path: Path) -> None:
    db_file = tmp_path / "auto_shutdown.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as db:
        t = AutomationTask(
            id="task-inflight-1",
            title="Slow Automation",
            kind="one_time_reminder",
            trigger_type="interval",
            interval_minutes=5,
            timezone="UTC",
            action_type="notify",
            action_params_json='{"message":"done"}',
            delivery_channel="hud",
            status="active",
        )
        db.add(t)
        db.commit()

    async def _run() -> None:
        # Part A: Graceful cancellation completes before timeout -> side effect skipped & lease released
        auto_a = AutomationEngineService(_make_cloud_settings(tmp_path, SCHEDULER_LEADER_ID="auto-a"))
        await auto_a.start(session_factory, lease_ttl_seconds=15)

        started = asyncio.Event()
        side_effect_ran = False

        async def _slow_cancellable_execute(db, task, *, trigger_source="manual", bypass_confirmation=False):
            nonlocal side_effect_ran
            started.set()
            await asyncio.sleep(5.0)
            side_effect_ran = True
            return {}

        auto_a.execute_task = _slow_cancellable_execute  # type: ignore[method-assign]
        inflight = asyncio.create_task(auto_a._scheduled_job_runner("task-inflight-1"))
        await asyncio.wait_for(started.wait(), timeout=2.0)

        await auto_a.stop(shutdown_timeout_seconds=1.0)
        assert side_effect_ran is False
        assert inflight.done()
        with session_factory() as db:
            assert db.get(SchedulerLease, "automation_scheduler") is None

        # Part B: Uncooperative in-flight task times out on stop -> lease MUST NOT be released
        auto_b = AutomationEngineService(_make_cloud_settings(tmp_path, SCHEDULER_LEADER_ID="auto-b"))
        await auto_b.start(session_factory, lease_ttl_seconds=15)

        b_started = asyncio.Event()
        release_stuck = asyncio.Event()

        async def _unstoppable_job(db, task, *, trigger_source="manual", bypass_confirmation=False):
            b_started.set()
            while not release_stuck.is_set():
                try:
                    await asyncio.sleep(0.05)
                except asyncio.CancelledError:
                    # Simulate a non-cooperative blocking job holding external handle
                    await asyncio.sleep(0.05)
            return {}

        auto_b.execute_task = _unstoppable_job  # type: ignore[method-assign]
        stuck_task = asyncio.create_task(auto_b._scheduled_job_runner("task-inflight-1"))
        try:
            await asyncio.wait_for(b_started.wait(), timeout=2.0)

            await auto_b.stop(shutdown_timeout_seconds=0.25)
            with session_factory() as db:
                # Ownership remains locked to auto-b so auto-c cannot start concurrently
                row = db.get(SchedulerLease, "automation_scheduler")
                assert row is not None
                assert row.holder_id.startswith("auto-b:")
                assert try_acquire_or_renew_lease(db, "automation_scheduler", "auto-c", ttl_seconds=15) is False
        finally:
            # Always allow background task to exit cleanly before asyncio.run tears down
            release_stuck.set()
            await asyncio.wait_for(stuck_task, timeout=2.0)

    try:
        asyncio.run(_run())
    finally:
        engine.dispose()


def test_automation_fencing_blocks_side_effects_after_lease_loss(tmp_path: Path) -> None:
    db_file = tmp_path / "auto_fence.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as db:
        t = AutomationTask(
            id="task-fenced-1",
            title="Fenced Reminder",
            kind="one_time_reminder",
            trigger_type="interval",
            interval_minutes=5,
            timezone="UTC",
            action_type="notify",
            action_params_json='{"message":"Must not send"}',
            delivery_channel="whatsapp",
            whatsapp_number="201001234567",
            status="active",
        )
        db.add(t)
        db.commit()

    async def _run() -> None:
        settings = _make_cloud_settings(tmp_path, SCHEDULER_LEADER_ID="fence-a")
        wa = WhatsAppService(settings)
        sent_messages: list[str] = []

        async def _spy_send(*_args, **_kwargs):
            sent_messages.append("sent")
            return {"status": "sent"}

        wa.send_text = _spy_send  # type: ignore[method-assign]
        wa.send_template = _spy_send  # type: ignore[method-assign]

        auto = AutomationEngineService(settings)
        auto.bind_dependencies(session_factory=session_factory, whatsapp_service=wa)
        await auto.start(session_factory, lease_ttl_seconds=30)

        # Another worker steals ownership before execute_task runs side effects
        with session_factory() as steal_db:
            row = steal_db.get(SchedulerLease, "automation_scheduler")
            assert row is not None
            row.holder_id = "fence-b:automation:999"
            row.expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
            steal_db.commit()

        with session_factory() as db:
            task = db.get(AutomationTask, "task-fenced-1")
            assert task is not None
            outcome = await auto.execute_task(db, task, trigger_source="scheduler")
            assert outcome["status"] == "aborted_lease_loss"
            assert sent_messages == []
            assert db.query(SystemEvent).count() == 0
            assert db.query(AutomationExecutionHistory).count() == 0

        await auto.stop()
        with session_factory() as db:
            row = db.get(SchedulerLease, "automation_scheduler")
            assert row is not None
            assert row.holder_id == "fence-b:automation:999"

    try:
        asyncio.run(_run())
    finally:
        engine.dispose()


def test_whatsapp_shutdown_timeout_keeps_lease_unreleased(tmp_path: Path) -> None:
    db_file = tmp_path / "wa_shutdown_timeout.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as db:
        db.add(
            WhatsAppContact(
                wa_id="201001234567",
                display_name="Sir",
                approved=True,
                opted_in=True,
                last_inbound_at=datetime.now(timezone.utc),
            )
        )
        db.add(
            WhatsAppScheduledItem(
                wa_id="201001234567",
                kind="reminder",
                title="Stubborn Dispatch",
                message="Does not exit before shutdown timeout",
                next_run_at=datetime.now(timezone.utc) - timedelta(seconds=5),
                status="pending",
                use_template=False,
            )
        )
        db.commit()

    async def _run() -> None:
        wa_a = WhatsAppService(_make_cloud_settings(tmp_path, SCHEDULER_LEADER_ID="wa-timeout-a"))
        send_started = asyncio.Event()
        release_stuck = asyncio.Event()

        async def _stuck_send(_db, *, to_phone: str, body: str, message_type: str = "text", **_kw):
            send_started.set()
            while not release_stuck.is_set():
                try:
                    await asyncio.sleep(0.05)
                except asyncio.CancelledError:
                    # Simulate a non-cooperative dispatch refusing immediate cancellation
                    await asyncio.sleep(0.05)
            return {"status": "sent", "to": to_phone}

        wa_a.send_text = _stuck_send  # type: ignore[method-assign]

        loop_task = asyncio.create_task(
            wa_a.run_scheduler_loop(
                session_factory,
                poll_seconds=0.05,
                lease_ttl_seconds=15,
                heartbeat_interval_seconds=0.2,
                shutdown_timeout_seconds=0.25,
            )
        )

        try:
            await asyncio.wait_for(send_started.wait(), timeout=2.0)

            # External shutdown cancellation occurs while dispatch is still running past timeout
            loop_task.cancel()
            await asyncio.wait_for(loop_task, timeout=1.5)
            assert wa_a.is_leader is False

            # Critical check: lease MUST remain unreleased while stubborn dispatch is still active
            with session_factory() as db:
                row = db.get(SchedulerLease, "whatsapp_scheduler")
                assert row is not None
                assert row.holder_id == wa_a._holder_id
                assert try_acquire_or_renew_lease(db, "whatsapp_scheduler", "wa-timeout-b", ttl_seconds=15) is False
        finally:
            release_stuck.set()
            if wa_a._inflight_dispatch_tasks:
                await asyncio.wait_for(
                    asyncio.gather(*list(wa_a._inflight_dispatch_tasks), return_exceptions=True),
                    timeout=2.0,
                )

    try:
        asyncio.run(_run())
    finally:
        engine.dispose()


def test_evaluate_thresholds_handles_lease_loss_and_missing_history(tmp_path: Path) -> None:
    db_file = tmp_path / "threshold_lease_loss.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as db:
        db.add(
            AutomationTask(
                id="thresh-lease-loss-1",
                title="CPU Alert",
                kind="threshold_alert",
                trigger_type="threshold",
                timezone="UTC",
                condition_metric="cpu_percent",
                condition_operator="gt",
                condition_threshold=80.0,
                cooldown_minutes=5,
                action_type="notify",
                action_params_json="{}",
                delivery_channel="hud",
                status="active",
            )
        )
        db.commit()

    async def _run() -> None:
        auto = AutomationEngineService(_make_cloud_settings(tmp_path, SCHEDULER_LEADER_ID="thresh-a"))
        await auto.start(session_factory, lease_ttl_seconds=30)

        # Simulate leadership loss right as execute_task runs during threshold evaluation
        orig_execute = auto.execute_task

        async def _steal_then_execute(db_sess, task_obj, **kw):
            with session_factory() as steal_db:
                row = steal_db.get(SchedulerLease, "automation_scheduler")
                assert row is not None
                row.holder_id = "thresh-b:automation:999"
                row.expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
                steal_db.commit()
            return await orig_execute(db_sess, task_obj, **kw)

        auto.execute_task = _steal_then_execute  # type: ignore[method-assign]

        with session_factory() as db:
            eval_result = await auto.evaluate_thresholds(
                db,
                telemetry_override={"cpu": {"percent": 95.0}},
            )
            assert eval_result["evaluated"] == 1
            assert eval_result["triggered"] == 0
            assert eval_result["results"] == [
                {"task_id": "thresh-lease-loss-1", "status": "aborted_lease_loss", "value": 95.0}
            ]
            assert db.query(SystemEvent).count() == 0
            assert db.query(AutomationExecutionHistory).count() == 0

        # Ensure _threshold_poll_job also runs safely without raising on lease loss
        await auto._threshold_poll_job()
        await auto.stop()

    try:
        asyncio.run(_run())
    finally:
        engine.dispose()


def test_whatsapp_external_cancellation_after_lease_loss_and_outbound_send_fencing(tmp_path: Path) -> None:
    db_file = tmp_path / "wa_ext_cancel_after_loss.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as db:
        db.add(
            WhatsAppContact(
                wa_id="201001234567",
                display_name="Sir",
                approved=True,
                opted_in=True,
                last_inbound_at=datetime.now(timezone.utc),
            )
        )
        for idx in range(2):
            db.add(
                WhatsAppScheduledItem(
                    wa_id="201001234567",
                    kind="reminder",
                    title=f"Item {idx}",
                    message=f"Body {idx}",
                    next_run_at=datetime.now(timezone.utc) - timedelta(seconds=10 - idx),
                    status="pending",
                    use_template=False,
                )
            )
        db.commit()

    async def _run() -> None:
        settings = _make_cloud_settings(
            tmp_path,
            SCHEDULER_LEADER_ID="wa-ext-a",
            WHATSAPP_ACCESS_TOKEN="fake-token",
            WHATSAPP_PHONE_NUMBER_ID="123456",
        )
        wa_a = WhatsAppService(settings)
        outbound_calls: list[str] = []
        second_item_gate = asyncio.Event()
        release_block = asyncio.Event()

        async def _spy_send_text_message(*, to_wa_id: str, body: str):
            outbound_calls.append(body)
            return {"wa_message_id": f"wamid-{len(outbound_calls)}"}

        wa_a.client.send_text_message = _spy_send_text_message  # type: ignore[method-assign]

        # Test Part 1: Direct fencing inside real send_text() when lease is stolen mid-dispatch
        orig_get_or_create = wa_a._get_or_create_contact
        call_num = 0

        def _steal_on_second_send(db_sess, wa_id):
            nonlocal call_num
            call_num += 1
            if call_num == 2:
                with session_factory() as steal_db:
                    row = steal_db.get(SchedulerLease, "whatsapp_scheduler")
                    assert row is not None
                    row.holder_id = "wa-ext-b"
                    row.expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
                    steal_db.commit()
            return orig_get_or_create(db_sess, wa_id)

        wa_a._get_or_create_contact = _steal_on_second_send  # type: ignore[method-assign]

        await asyncio.wait_for(
            wa_a.run_scheduler_loop(
                session_factory,
                poll_seconds=0.05,
                lease_ttl_seconds=15,
                heartbeat_interval_seconds=0.5,
                stop_on_lease_loss=True,
                shutdown_timeout_seconds=0.25,
            ),
            timeout=2.5,
        )
        # First outbound call happened while owning lease; second send blocked by ContextVar fence!
        assert len(outbound_calls) == 1
        with session_factory() as db:
            # Second item stays 'pending' (never falsified as failed_delivery)
            remaining = db.query(WhatsAppScheduledItem).filter(WhatsAppScheduledItem.status == "pending").all()
            assert len(remaining) == 1
            row = db.get(SchedulerLease, "whatsapp_scheduler")
            assert row is not None and row.holder_id == "wa-ext-b"

        # Test Part 2: External loop_task.cancel() AFTER lease loss still propagates CancelledError
        # cleanly and cleans up heartbeat without releasing the other worker's lease
        wa_c = WhatsAppService(_make_cloud_settings(tmp_path, SCHEDULER_LEADER_ID="wa-ext-c"))
        with session_factory() as steal_db:
            steal_db.query(SchedulerLease).delete()
            steal_db.commit()

        async def _steal_then_wait(_db, *, to_phone: str, body: str, **kw):
            with session_factory() as steal_db:
                row = steal_db.get(SchedulerLease, "whatsapp_scheduler")
                assert row is not None
                row.holder_id = "wa-ext-other"
                row.expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
                steal_db.commit()
            second_item_gate.set()
            while not release_block.is_set():
                try:
                    await asyncio.sleep(0.05)
                except asyncio.CancelledError:
                    await asyncio.sleep(0.05)
            return {"status": "sent"}

        wa_c.send_text = _steal_then_wait  # type: ignore[method-assign]
        loop_task = asyncio.create_task(
            wa_c.run_scheduler_loop(
                session_factory,
                poll_seconds=0.05,
                lease_ttl_seconds=15,
                heartbeat_interval_seconds=0.1,
                shutdown_timeout_seconds=0.4,
            )
        )
        try:
            await asyncio.wait_for(second_item_gate.wait(), timeout=2.0)
            # Let heartbeat detect lease loss first, then issue external shutdown cancellation
            await asyncio.sleep(0.15)
            loop_task.cancel()
            await asyncio.wait_for(loop_task, timeout=1.5)
            assert wa_c.is_leader is False
            with session_factory() as db:
                row = db.get(SchedulerLease, "whatsapp_scheduler")
                assert row is not None
                assert row.holder_id == "wa-ext-other"
        finally:
            release_block.set()
            if wa_c._inflight_dispatch_tasks:
                await asyncio.wait_for(
                    asyncio.gather(*list(wa_c._inflight_dispatch_tasks), return_exceptions=True),
                    timeout=2.0,
                )

    try:
        asyncio.run(_run())
    finally:
        engine.dispose()


def test_whatsapp_lease_loss_cancellation_bounded_never_hangs_indefinitely(tmp_path: Path) -> None:
    db_file = tmp_path / "wa_lease_loss_bounded.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as db:
        db.add(
            WhatsAppContact(
                wa_id="201001234567",
                display_name="Sir",
                approved=True,
                opted_in=True,
                last_inbound_at=datetime.now(timezone.utc),
            )
        )
        db.add(
            WhatsAppScheduledItem(
                wa_id="201001234567",
                kind="reminder",
                title="Bounded Loss",
                message="Must not hang forever on lease loss",
                next_run_at=datetime.now(timezone.utc) - timedelta(seconds=5),
                status="pending",
                use_template=False,
            )
        )
        db.commit()

    async def _run() -> None:
        wa = WhatsAppService(_make_cloud_settings(tmp_path, SCHEDULER_LEADER_ID="wa-bounded-a"))
        started = asyncio.Event()
        release = asyncio.Event()

        async def _stubborn_send(_db, *, to_phone: str, body: str, **kw):
            with session_factory() as steal_db:
                row = steal_db.get(SchedulerLease, "whatsapp_scheduler")
                assert row is not None
                row.holder_id = "wa-bounded-b"
                row.expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
                steal_db.commit()
            started.set()
            while not release.is_set():
                try:
                    await asyncio.sleep(0.05)
                except asyncio.CancelledError:
                    await asyncio.sleep(0.05)
            return {"status": "sent"}

        wa.send_text = _stubborn_send  # type: ignore[method-assign]
        try:
            # Even when dispatch ignores CancelledError, lease-loss exit completes within ~0.35s
            await asyncio.wait_for(
                wa.run_scheduler_loop(
                    session_factory,
                    poll_seconds=0.05,
                    lease_ttl_seconds=15,
                    heartbeat_interval_seconds=0.1,
                    shutdown_timeout_seconds=0.2,
                    stop_on_lease_loss=True,
                ),
                timeout=1.5,
            )
            assert wa.is_leader is False
            with session_factory() as db:
                row = db.get(SchedulerLease, "whatsapp_scheduler")
                assert row is not None and row.holder_id == "wa-bounded-b"
        finally:
            release.set()
            if wa._inflight_dispatch_tasks:
                await asyncio.wait_for(
                    asyncio.gather(*list(wa._inflight_dispatch_tasks), return_exceptions=True),
                    timeout=2.0,
                )

    try:
        asyncio.run(_run())
    finally:
        engine.dispose()


def test_automation_threshold_mutations_blocked_before_db_commit_on_lease_loss(tmp_path: Path) -> None:
    db_file = tmp_path / "thresh_no_mutate.db"
    engine = create_db_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    session_factory = create_session_factory(engine)

    with session_factory() as db:
        db.add(
            AutomationTask(
                id="thresh-sensor-missing",
                title="GPU Temp",
                kind="threshold_alert",
                trigger_type="threshold",
                timezone="UTC",
                condition_metric="gpu_temperature_c",
                condition_operator="gt",
                condition_threshold=75.0,
                cooldown_minutes=5,
                action_type="notify",
                action_params_json='{"original": true}',
                delivery_channel="hud",
                status="active",
            )
        )
        db.add(
            AutomationTask(
                id="thresh-cpu-breach",
                title="CPU Load",
                kind="threshold_alert",
                trigger_type="threshold",
                timezone="UTC",
                condition_metric="cpu_percent",
                condition_operator="gt",
                condition_threshold=50.0,
                cooldown_minutes=5,
                action_type="notify",
                action_params_json='{"original": true}',
                delivery_channel="hud",
                status="active",
            )
        )
        db.commit()

    async def _run() -> None:
        auto = AutomationEngineService(_make_cloud_settings(tmp_path, SCHEDULER_LEADER_ID="thresh-safe"))
        await auto.start(session_factory, lease_ttl_seconds=30)

        # Steal ownership before evaluate_thresholds runs
        with session_factory() as steal_db:
            row = steal_db.get(SchedulerLease, "automation_scheduler")
            assert row is not None
            row.holder_id = "other-node"
            row.expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
            steal_db.commit()

        with session_factory() as db:
            # 1) Sensor unavailable row must NOT have last_status mutated/committed
            # 2) Breached row must NOT have action_params_json mutated/committed
            res = await auto.evaluate_thresholds(
                db,
                telemetry_override={"cpu": {"percent": 90.0}, "gpu": {}},
            )
            assert res["triggered"] == 0
            assert len(res["results"]) == 1
            assert res["results"][0]["status"] == "aborted_lease_loss"

            t1 = db.get(AutomationTask, "thresh-sensor-missing")
            t2 = db.get(AutomationTask, "thresh-cpu-breach")
            assert t1 is not None and t1.last_status is None
            assert t2 is not None and t2.action_params_json == '{"original": true}'

        await auto.stop()

    try:
        asyncio.run(_run())
    finally:
        engine.dispose()


def test_cloud_security_cors_https_and_all_pc_paths_blocked(tmp_path: Path) -> None:
    # 1. Production CORS checks
    for bad_origin in (
        "http://insecure-frontend.example.com",
        "https://*.pages.dev",
        "https://jarvis.pages.dev/subpath",
        "https://user:pass@jarvis.pages.dev",
    ):
        bad_cfg = Settings(
            APP_ENV="production",
            DEPLOYMENT_MODE="cloud",
            CORS_ORIGINS=bad_origin,
        )
        with pytest.raises(ValueError):
            _ = bad_cfg.validated_cors_origins

    good_cfg = Settings(
        APP_ENV="production",
        DEPLOYMENT_MODE="cloud",
        CORS_ORIGINS="https://jarvis-app.pages.dev/,http://localhost:5173",
    )
    assert good_cfg.validated_cors_origins == ["https://jarvis-app.pages.dev", "http://localhost:5173"]

    # 2. All PC HTTP endpoints, direct service methods, and AI tool registry exclude PC control in cloud
    settings = _make_cloud_settings(tmp_path)
    app = create_app(settings_override=settings)
    with TestClient(app) as client:
        for method, path, kwargs in [
            ("get", "/api/v1/pc/session", {}),
            ("get", "/api/v1/pc/status", {}),
            ("get", "/api/v1/pc/telemetry", {}),
            ("get", "/api/v1/pc/processes", {}),
            ("get", "/api/v1/pc/windows", {}),
            ("get", "/api/v1/pc/confirmations", {}),
            ("get", "/api/v1/pc/logs", {}),
            ("post", "/api/v1/pc/apps/open", {"json": {"app_id": "notepad"}}),
            ("post", "/api/v1/pc/emergency-stop", {"json": {"reason": "test"}}),
        ]:
            resp = getattr(client, method)(path, **kwargs)
            assert resp.status_code == 503
            assert resp.json()["error"]["code"] == "PC_AGENT_LOCAL_ONLY"

        # AI tools registry omits pc_* tools completely in cloud mode
        pc_tools = [name for name in app.state.ai_service._tools._tools if name.startswith("pc_")]
        assert pc_tools == []

        with app.state.session_factory() as db:
            from app.core.exceptions import JarvisError

            for fn in (
                lambda: app.state.pc_agent_service.get_telemetry(db),
                lambda: app.state.pc_agent_service.list_processes(),
                lambda: app.state.pc_agent_service.emergency_stop(db),
                lambda: app.state.pc_agent_service.emergency_resume(db),
            ):
                with pytest.raises(JarvisError) as exc_info:
                    fn()
                assert exc_info.value.error_code == "PC_AGENT_LOCAL_ONLY"


def test_leader_lock_postgresql_server_clock_compilation() -> None:
    from sqlalchemy import create_mock_engine
    from sqlalchemy.dialects import postgresql

    from app.services.leader_lock import _lease_time_expressions

    mock_pg_engine = create_mock_engine("postgresql+psycopg://user:pass@host/db", executor=lambda *a, **kw: None)
    with pytest.MonkeyPatch.context() as mp:
        from sqlalchemy.orm import Session

        pg_sess = Session(bind=mock_pg_engine)
        now_expr, expires_expr = _lease_time_expressions(pg_sess, ttl_seconds=45, now_override=None)
        compiled_now = str(now_expr.compile(dialect=postgresql.dialect()))
        compiled_exp = str(expires_expr.compile(dialect=postgresql.dialect()))
        assert "now()" in compiled_now.lower()
        assert "now()" in compiled_exp.lower()
        pg_sess.close()
