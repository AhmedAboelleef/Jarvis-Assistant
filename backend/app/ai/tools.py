"""Safe runtime tools exposed to JARVIS AI models."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import inspect
import json
import logging
from typing import TYPE_CHECKING, Any, Callable, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import JarvisError
from app.services.system_service import (
    check_database_health,
    list_system_events,
    record_system_event,
)

if TYPE_CHECKING:
    from app.automation.service import AutomationEngineService
    from app.memory.service import MemoryService
    from app.pc_agent.service import PCAgentService
    from app.web_intelligence.service import WebIntelligenceService
    from app.whatsapp.service import WhatsAppService

logger = logging.getLogger("jarvis.ai.tools")


@dataclass
class ToolDefinition:
    """Provider-independent tool schema and execution handler."""

    name: str
    description: str
    parameters_schema: dict[str, Any]
    handler: Callable[[dict[str, Any], Session], dict[str, Any]]

    def to_openai_tool(self) -> dict[str, Any]:
        """Serialize tool into OpenAI / Groq / OpenRouter / Ollama chat tool schema."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters_schema,
            },
        }

    def to_gemini_declaration(self) -> dict[str, Any]:
        """Serialize tool into Google Gemini functionDeclaration schema."""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters_schema,
        }


def _handle_get_current_datetime(_args: dict[str, Any], _db: Session) -> dict[str, Any]:
    now_local = datetime.now().astimezone()
    now_utc = datetime.now(timezone.utc)
    return {
        "local_iso": now_local.isoformat(),
        "utc_iso": now_utc.isoformat(),
        "weekday": now_local.strftime("%A"),
        "date": now_local.strftime("%Y-%m-%d"),
        "time": now_local.strftime("%H:%M:%S"),
    }


def _handle_get_system_health(_args: dict[str, Any], db: Session) -> dict[str, Any]:
    db_health = check_database_health(db)
    return {
        "status": "healthy",
        "database": db_health,
    }


def _handle_list_recent_events(args: dict[str, Any], db: Session) -> dict[str, Any]:
    raw_limit = args.get("limit", 5)
    try:
        limit = max(1, min(20, int(raw_limit)))
    except (TypeError, ValueError):
        limit = 5
    events = list_system_events(db, limit=limit)
    return {
        "count": len(events),
        "events": [
            {
                "id": evt.id,
                "event_type": evt.event_type,
                "source": evt.source,
                "message": evt.message,
                "created_at": evt.created_at.isoformat(),
            }
            for evt in events
        ],
    }


def _handle_record_diagnostic_event(args: dict[str, Any], db: Session) -> dict[str, Any]:
    message = str(args.get("message", "")).strip()
    event_type = str(args.get("event_type", "ai.note")).strip() or "ai.note"
    if not message:
        return {"error": "Parameter 'message' is required"}

    event = record_system_event(
        db=db,
        event_type=event_type[:64],
        source="ai",
        message=message[:1000],
    )
    return {
        "recorded": True,
        "id": event.id,
        "event_type": event.event_type,
        "message": event.message,
    }


class ToolRegistry:
    """Registry of safe built-in JARVIS tools."""

    def __init__(
        self,
        memory_service: Optional["MemoryService"] = None,
        pc_agent_service: Optional["PCAgentService"] = None,
        whatsapp_service: Optional["WhatsAppService"] = None,
        automation_service: Optional["AutomationEngineService"] = None,
        web_service: Optional["WebIntelligenceService"] = None,
    ) -> None:
        definitions = [
            ToolDefinition(
                name="get_current_datetime",
                description="Get the current local and UTC date, time, and day of week on the host system.",
                parameters_schema={
                    "type": "object",
                    "properties": {},
                },
                handler=_handle_get_current_datetime,
            ),
            ToolDefinition(
                name="get_system_health",
                description="Check JARVIS backend SQLite database health and query latency.",
                parameters_schema={
                    "type": "object",
                    "properties": {},
                },
                handler=_handle_get_system_health,
            ),
            ToolDefinition(
                name="list_recent_events",
                description="List recent persisted system events from the JARVIS SQLite audit log.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "limit": {
                            "type": "integer",
                            "description": "Maximum number of events to return (1-20).",
                        }
                    },
                },
                handler=_handle_list_recent_events,
            ),
            ToolDefinition(
                name="record_diagnostic_event",
                description="Record a diagnostic note or reminder event in the JARVIS SQLite system log.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "message": {
                            "type": "string",
                            "description": "Event description to persist.",
                        },
                        "event_type": {
                            "type": "string",
                            "description": "Short category identifier such as 'ai.note'.",
                        },
                    },
                    "required": ["message"],
                },
                handler=_handle_record_diagnostic_event,
            ),
        ]

        if memory_service is not None:
            definitions.extend(self._build_memory_tools(memory_service))
        if pc_agent_service is not None and not pc_agent_service.settings.is_cloud_mode:
            definitions.extend(self._build_pc_agent_tools(pc_agent_service))
        if whatsapp_service is not None:
            definitions.extend(self._build_whatsapp_tools(whatsapp_service))
        if automation_service is not None:
            definitions.extend(self._build_automation_tools(automation_service))
        if web_service is not None:
            definitions.extend(self._build_web_tools(web_service))

        self._tools: dict[str, ToolDefinition] = {tool.name: tool for tool in definitions}

    @staticmethod
    def _build_web_tools(web: "WebIntelligenceService") -> list[ToolDefinition]:
        """Create grounded live web search, webpage summary, and research tools."""

        async def _web_search(args: dict[str, Any], db: Session) -> dict[str, Any]:
            query = str(args.get("query", "")).strip()
            freshness = str(args.get("freshness", "week")).strip()
            max_results = int(args.get("max_results", 5))
            return await web.search(db, query=query, freshness=freshness, max_results=max_results)

        async def _web_summarize(args: dict[str, Any], db: Session) -> dict[str, Any]:
            url = str(args.get("url", "")).strip()
            return await web.summarize_webpage(db, url=url)

        async def _web_research(args: dict[str, Any], db: Session) -> dict[str, Any]:
            question = str(args.get("question", "")).strip()
            freshness = str(args.get("freshness", "week")).strip()
            return await web.research_question(db, question=question, freshness=freshness)

        return [
            ToolDefinition(
                name="web_search",
                description=(
                    "Search the live internet using configured provider for recent facts and source links. "
                    "Never invent results if unavailable."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "freshness": {"type": "string", "enum": ["all", "day", "week", "month", "year"]},
                        "max_results": {"type": "integer"},
                    },
                    "required": ["query"],
                },
                handler=_web_search,
            ),
            ToolDefinition(
                name="web_summarize_url",
                description="Fetch a public webpage URL and extract verified facts, AI reasoning, and unverified caveats.",
                parameters_schema={
                    "type": "object",
                    "properties": {"url": {"type": "string"}},
                    "required": ["url"],
                },
                handler=_web_summarize,
            ),
            ToolDefinition(
                name="web_research_question",
                description=(
                    "Conduct multi-source web research on a question, returning retrieved_facts with source links, "
                    "ai_reasoning, and unverified_information separately."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "question": {"type": "string"},
                        "freshness": {"type": "string", "enum": ["all", "day", "week", "month", "year"]},
                    },
                    "required": ["question"],
                },
                handler=_web_research,
            ),
        ]

    @staticmethod
    def _build_automation_tools(automation: "AutomationEngineService") -> list[ToolDefinition]:
        """Create natural-language automation, reminder, daily summary, and threshold tools for AI."""

        def _create_automation(args: dict[str, Any], db: Session) -> dict[str, Any]:
            from app.automation.parser import parse_deterministic_command

            natural = str(args.get("natural_command", "")).strip()
            tz = str(args.get("timezone") or automation._settings.automation_default_timezone).strip()

            if natural and not args.get("trigger_type"):
                spec = parse_deterministic_command(
                    natural,
                    timezone_name=tz,
                    settings=automation._settings,
                )
            else:
                spec = {
                    "title": str(args.get("title") or natural or "JARVIS Automation"),
                    "kind": str(args.get("kind") or "one_time_reminder"),
                    "trigger_type": str(args.get("trigger_type") or "date"),
                    "timezone": tz,
                    "run_at": args.get("run_at_iso"),
                    "cron_expr": args.get("cron_expr"),
                    "interval_minutes": args.get("interval_minutes"),
                    "condition_metric": args.get("condition_metric"),
                    "condition_threshold": args.get("condition_threshold"),
                    "action_type": str(args.get("action_type") or "notify"),
                    "action_params": args.get("action_params") or {"message": natural or str(args.get("title") or "Reminder")},
                    "delivery_channel": str(args.get("delivery_channel") or "hud"),
                    "requires_confirmation": args.get("requires_confirmation"),
                }

            run_at_dt = None
            if spec.get("run_at"):
                run_at_dt = datetime.fromisoformat(str(spec["run_at"]).replace("Z", "+00:00"))

            return automation.create_task(
                db,
                title=str(spec["title"]),
                kind=str(spec["kind"]),
                trigger_type=str(spec["trigger_type"]),
                action_type=str(spec.get("action_type") or "notify"),
                action_params=spec.get("action_params") or {},
                timezone_name=str(spec.get("timezone") or tz),
                run_at=run_at_dt,
                cron_expr=spec.get("cron_expr"),
                interval_minutes=spec.get("interval_minutes"),
                condition_metric=spec.get("condition_metric"),
                condition_threshold=spec.get("condition_threshold"),
                delivery_channel=str(spec.get("delivery_channel") or "hud"),
                requires_confirmation=spec.get("requires_confirmation"),
                natural_command=natural or None,
            )

        def _list_automations(args: dict[str, Any], db: Session) -> dict[str, Any]:
            status = str(args.get("status", "all")).strip()
            return {"tasks": automation.list_tasks(db, status_filter=status, limit=30)}

        def _cancel_automation(args: dict[str, Any], db: Session) -> dict[str, Any]:
            task_id = str(args.get("task_id", "")).strip()
            return automation.cancel_task(db, task_id)

        return [
            ToolDefinition(
                name="automation_create_task",
                description=(
                    "Create a persistent reminder, recurring reminder, daily summary, Windows startup automation, "
                    "or CPU/RAM/GPU threshold alert in APScheduler with timezone support. Sensitive PC actions automatically require confirmation."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "natural_command": {"type": "string"},
                        "title": {"type": "string"},
                        "kind": {
                            "type": "string",
                            "enum": [
                                "one_time_reminder",
                                "recurring_reminder",
                                "scheduled_task",
                                "daily_summary",
                                "threshold_alert",
                                "pc_automation",
                            ],
                        },
                        "trigger_type": {
                            "type": "string",
                            "enum": ["date", "cron", "interval", "startup", "threshold"],
                        },
                        "timezone": {"type": "string"},
                        "run_at_iso": {"type": "string"},
                        "cron_expr": {"type": "string"},
                        "interval_minutes": {"type": "integer"},
                        "condition_metric": {"type": "string"},
                        "condition_threshold": {"type": "number"},
                        "action_type": {"type": "string"},
                        "action_params": {"type": "object"},
                        "delivery_channel": {"type": "string", "enum": ["hud", "whatsapp", "both"]},
                        "requires_confirmation": {"type": "boolean"},
                    },
                },
                handler=_create_automation,
            ),
            ToolDefinition(
                name="automation_list_tasks",
                description="List scheduled reminders, daily summaries, startup tasks, and threshold alerts.",
                parameters_schema={
                    "type": "object",
                    "properties": {"status": {"type": "string"}},
                },
                handler=_list_automations,
            ),
            ToolDefinition(
                name="automation_cancel_task",
                description="Cancel a persisted automation task or reminder by its task ID.",
                parameters_schema={
                    "type": "object",
                    "properties": {"task_id": {"type": "string"}},
                    "required": ["task_id"],
                },
                handler=_cancel_automation,
            ),
        ]

    @staticmethod
    def _build_whatsapp_tools(whatsapp: "WhatsAppService") -> list[ToolDefinition]:
        """Create official WhatsApp Cloud API reminder/scheduling tools for AI."""

        def _schedule_reminder(args: dict[str, Any], db: Session) -> dict[str, Any]:
            phone_number = str(args.get("phone_number", "")).strip()
            title = str(args.get("title", "JARVIS Reminder")).strip()
            message = str(args.get("message", "")).strip()
            delay_minutes = max(0, int(args.get("delay_minutes", 5)))
            use_template = bool(args.get("use_template", False))
            run_at = datetime.now(timezone.utc) + timedelta(minutes=delay_minutes)
            return whatsapp.create_scheduled_item(
                db,
                phone_number=phone_number,
                kind="reminder",
                title=title,
                message=message,
                next_run_at=run_at,
                use_template=use_template,
            )

        def _list_schedules(_args: dict[str, Any], db: Session) -> dict[str, Any]:
            return {"schedules": whatsapp.list_scheduled_items(db, limit=20)}

        return [
            ToolDefinition(
                name="whatsapp_schedule_reminder",
                description="Schedule a reminder to be delivered to an approved WhatsApp number after delay_minutes.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "phone_number": {"type": "string"},
                        "title": {"type": "string"},
                        "message": {"type": "string"},
                        "delay_minutes": {"type": "integer"},
                        "use_template": {"type": "boolean"},
                    },
                    "required": ["phone_number", "message"],
                },
                handler=_schedule_reminder,
            ),
            ToolDefinition(
                name="whatsapp_list_schedules",
                description="List scheduled WhatsApp reminders and notifications.",
                parameters_schema={"type": "object", "properties": {}},
                handler=_list_schedules,
            ),
        ]

    @staticmethod
    def _build_pc_agent_tools(pc_agent: "PCAgentService") -> list[ToolDefinition]:
        """Create allowlisted Windows PC Agent tools for AI orchestration."""

        def _pc_get_telemetry(_args: dict[str, Any], db: Session) -> dict[str, Any]:
            return pc_agent.get_telemetry(db, include_processes=True, process_limit=8)

        def _pc_open_app(args: dict[str, Any], db: Session) -> dict[str, Any]:
            app_id = str(args.get("app_id", "")).strip()
            return pc_agent.open_app(db, app_id, actor="ai")

        def _pc_open_website(args: dict[str, Any], db: Session) -> dict[str, Any]:
            url = str(args.get("url", "")).strip()
            return pc_agent.open_website(db, url, actor="ai")

        def _pc_switch_window(args: dict[str, Any], db: Session) -> dict[str, Any]:
            target = str(args.get("target", "")).strip()
            return pc_agent.switch_window(db, target, actor="ai")

        def _pc_search_files(args: dict[str, Any], db: Session) -> dict[str, Any]:
            query = str(args.get("query", "")).strip()
            kind = str(args.get("kind", "all")).strip()
            return pc_agent.search_files(db, query, kind=kind, limit=20, actor="ai")

        def _pc_read_document(args: dict[str, Any], db: Session) -> dict[str, Any]:
            path = str(args.get("path", "")).strip()
            return pc_agent.read_document(db, path, actor="ai")

        def _pc_control_volume(args: dict[str, Any], db: Session) -> dict[str, Any]:
            action = str(args.get("action", "mute")).strip()
            steps = int(args.get("steps", 2))
            return pc_agent.control_volume(db, action, steps=steps, actor="ai")

        def _pc_request_sensitive_action(args: dict[str, Any], db: Session) -> dict[str, Any]:
            action = str(args.get("action", "")).strip()
            target = str(args.get("target", "")).strip()
            new_name = str(args.get("new_name", "")).strip()
            category_map = {
                "close_app": "apps",
                "rename_file": "files",
                "delete_file": "files",
                "run_predefined_powershell": "automation",
                "run_approved_script": "automation",
                "take_screenshot": "automation",
            }
            if action not in category_map:
                raise JarvisError(
                    f"Unsupported sensitive action '{action}'.",
                    status_code=400,
                    error_code="PC_UNKNOWN_ACTION",
                )
            params = {"new_name": new_name} if new_name else {}
            summary = f"AI requested {action} on '{target or 'desktop'}'"
            return pc_agent.request_sensitive_action(
                db,
                action=action,
                category=category_map[action],
                target=target or "desktop",
                summary=summary,
                params=params,
                actor="ai",
            )

        return [
            ToolDefinition(
                name="pc_get_telemetry",
                description="Read live Windows PC CPU, RAM, GPU, disk, network, temperature, and top process telemetry.",
                parameters_schema={"type": "object", "properties": {}},
                handler=_pc_get_telemetry,
            ),
            ToolDefinition(
                name="pc_open_app",
                description="Open an allowlisted Windows application (e.g., notepad, calculator, paint, vscode, chrome, edge, explorer).",
                parameters_schema={
                    "type": "object",
                    "properties": {"app_id": {"type": "string"}},
                    "required": ["app_id"],
                },
                handler=_pc_open_app,
            ),
            ToolDefinition(
                name="pc_open_website",
                description="Open an allowlisted HTTPS website domain in the user's browser.",
                parameters_schema={
                    "type": "object",
                    "properties": {"url": {"type": "string"}},
                    "required": ["url"],
                },
                handler=_pc_open_website,
            ),
            ToolDefinition(
                name="pc_switch_window",
                description="Focus an open Windows desktop window matching a title substring.",
                parameters_schema={
                    "type": "object",
                    "properties": {"target": {"type": "string"}},
                    "required": ["target"],
                },
                handler=_pc_switch_window,
            ),
            ToolDefinition(
                name="pc_search_files",
                description="Search files or folders inside sandboxed user directories.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "kind": {"type": "string", "enum": ["all", "file", "folder"]},
                    },
                    "required": ["query"],
                },
                handler=_pc_search_files,
            ),
            ToolDefinition(
                name="pc_read_document",
                description="Read a supported plain-text/code document inside sandboxed user directories.",
                parameters_schema={
                    "type": "object",
                    "properties": {"path": {"type": "string"}},
                    "required": ["path"],
                },
                handler=_pc_read_document,
            ),
            ToolDefinition(
                name="pc_control_volume",
                description="Adjust Windows master audio volume ('up', 'down', or 'mute').",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["up", "down", "mute"]},
                        "steps": {"type": "integer"},
                    },
                    "required": ["action"],
                },
                handler=_pc_control_volume,
            ),
            ToolDefinition(
                name="pc_request_sensitive_action",
                description=(
                    "Queue a sensitive PC action for explicit user approval in the UI "
                    "(close_app, rename_file, delete_file, run_predefined_powershell, run_approved_script, take_screenshot). "
                    "Never executes immediately without user confirmation."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": [
                                "close_app",
                                "rename_file",
                                "delete_file",
                                "run_predefined_powershell",
                                "run_approved_script",
                                "take_screenshot",
                            ],
                        },
                        "target": {"type": "string"},
                        "new_name": {"type": "string"},
                    },
                    "required": ["action", "target"],
                },
                handler=_pc_request_sensitive_action,
            ),
        ]

    @staticmethod
    def _build_memory_tools(memory_service: "MemoryService") -> list[ToolDefinition]:
        def _save_memory(args: dict[str, Any], db: Session) -> dict[str, Any]:
            cfg = memory_service.get_or_init_settings(db)
            if not cfg.memory_enabled:
                return {"saved": False, "reason": "Long-term memory is currently disabled by user settings."}
            try:
                res = memory_service.save_memory(
                    db,
                    category=str(args.get("category", "fact")),
                    content=str(args.get("content", "")),
                    memory_key=args.get("memory_key"),
                    tags=args.get("tags") if isinstance(args.get("tags"), list) else None,
                    source="ai",
                    approved=True,
                    importance=int(args.get("importance", 6)),
                )
                return {"saved": True, "action": res["action"], "memory": res["memory"]}
            except JarvisError as exc:
                return {"saved": False, "error": exc.message}

        def _update_memory(args: dict[str, Any], db: Session) -> dict[str, Any]:
            cfg = memory_service.get_or_init_settings(db)
            if not cfg.memory_enabled:
                return {"updated": False, "reason": "Long-term memory is currently disabled by user settings."}
            try:
                mem_id = int(args["memory_id"])
                updated = memory_service.update_memory(
                    db,
                    mem_id,
                    content=args.get("content"),
                    category=args.get("category"),
                    memory_key=args.get("memory_key"),
                    importance=args.get("importance"),
                )
                return {"updated": True, "memory": updated}
            except (KeyError, ValueError, TypeError, JarvisError) as exc:
                return {"updated": False, "error": str(exc)}

        def _search_memories(args: dict[str, Any], db: Session) -> dict[str, Any]:
            cfg = memory_service.get_or_init_settings(db)
            if not cfg.memory_enabled:
                return {"enabled": False, "results": []}
            results = memory_service.search_memories(
                db,
                query=str(args.get("query", "")),
                category=args.get("category"),
                approved_only=True,
                limit=max(1, min(15, int(args.get("limit", 5)))),
            )
            return {"enabled": True, "count": len(results), "results": results}

        return [
            ToolDefinition(
                name="save_memory",
                description=(
                    "Save a user preference, user-approved fact, or project information into long-term memory. "
                    "Never save API keys, passwords, or authentication secrets."
                ),
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "category": {
                            "type": "string",
                            "enum": ["preference", "fact", "project", "conversation"],
                        },
                        "content": {"type": "string"},
                        "memory_key": {"type": "string"},
                        "importance": {"type": "integer"},
                    },
                    "required": ["category", "content"],
                },
                handler=_save_memory,
            ),
            ToolDefinition(
                name="update_memory",
                description="Update an existing long-term memory entry by its numeric ID.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "memory_id": {"type": "integer"},
                        "content": {"type": "string"},
                        "importance": {"type": "integer"},
                    },
                    "required": ["memory_id", "content"],
                },
                handler=_update_memory,
            ),
            ToolDefinition(
                name="search_memories",
                description="Search JARVIS long-term memory for user preferences, facts, or project details.",
                parameters_schema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "category": {
                            "type": "string",
                            "enum": ["preference", "fact", "project", "conversation"],
                        },
                        "limit": {"type": "integer"},
                    },
                    "required": ["query"],
                },
                handler=_search_memories,
            ),
        ]

    @property
    def names(self) -> list[str]:
        return list(self._tools.keys())

    @property
    def definitions(self) -> list[ToolDefinition]:
        return list(self._tools.values())

    def execute(self, name: str, arguments: dict[str, Any], db: Session) -> str:
        """Execute a registered tool safely and return JSON-serialized output."""
        tool = self._tools.get(name)
        if tool is None:
            return json.dumps({"error": f"Unknown tool '{name}'"})
        try:
            result = tool.handler(arguments or {}, db)
            return json.dumps(result)
        except JarvisError as exc:
            return json.dumps(
                {
                    "error": exc.message,
                    "error_code": exc.error_code,
                    "details": exc.details,
                }
            )
        except Exception as exc:
            logger.exception("Tool execution failed for %s", name)
            return json.dumps({"error": f"Tool '{name}' failed: {exc}"})

    async def execute_async(self, name: str, arguments: dict[str, Any], db: Session) -> str:
        """Execute a sync or async registered tool safely inside FastAPI event loops."""
        tool = self._tools.get(name)
        if tool is None:
            return json.dumps({"error": f"Unknown tool '{name}'"})
        try:
            result = tool.handler(arguments or {}, db)
            if inspect.isawaitable(result):
                result = await result
            return json.dumps(result)
        except JarvisError as exc:
            return json.dumps(
                {
                    "error": exc.message,
                    "error_code": exc.error_code,
                    "details": exc.details,
                }
            )
        except Exception as exc:
            logger.exception("Tool execution failed for %s", name)
            return json.dumps({"error": f"Tool '{name}' failed: {exc}"})
