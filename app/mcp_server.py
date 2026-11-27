"""FastMCP SSE server exposing scheduled task management tools to Dify."""

from __future__ import annotations

import inspect
from typing import Any, Callable, Sequence

from mcp.server.fastmcp import FastMCP

from app.i18n import t
from app.scheduler import TaskScheduler


def _build_fastmcp_kwargs(
    host: str = "0.0.0.0",
    allowed_hosts: Sequence[str] = (),
) -> dict[str, Any]:
    """Build FastMCP kwargs compatible across mcp SDK versions without blocking LAN/Docker hosts."""
    kwargs: dict[str, Any] = {}
    params = inspect.signature(FastMCP.__init__).parameters
    if "host" in params:
        kwargs["host"] = host
    if "transport_security" in params:
        try:
            from mcp.server.transport_security import TransportSecuritySettings
        except ImportError:
            TransportSecuritySettings = None  # type: ignore[assignment]
        if TransportSecuritySettings is not None:
            clean_hosts = [h.strip() for h in allowed_hosts if h and h.strip()]
            if clean_hosts:
                kwargs["transport_security"] = TransportSecuritySettings(
                    enable_dns_rebinding_protection=True,
                    allowed_hosts=clean_hosts,
                )
            else:
                kwargs["transport_security"] = TransportSecuritySettings(
                    enable_dns_rebinding_protection=False,
                )
    return kwargs


def create_mcp_server(
    get_scheduler: Callable[[], TaskScheduler],
    host: str = "0.0.0.0",
    allowed_hosts: Sequence[str] = (),
    timezone: str = "Asia/Shanghai",
) -> FastMCP:
    """Create and configure the FastMCP server with the 3 task management tools."""
    mcp = FastMCP(
        "dify-scheduler",
        **_build_fastmcp_kwargs(host=host, allowed_hosts=allowed_hosts),
    )

    @mcp.tool(description=t("mcp.create_scheduled_task_description", timezone=timezone))
    def create_scheduled_task(
        title: str,
        cron: str,
        content: str,
        is_one_time: bool = False,
        user_id: str = "",
        room_id: str = "",
    ) -> dict:
        scheduler = get_scheduler()
        task = scheduler.create_task(
            title=title,
            cron=cron,
            content=content,
            is_one_time=is_one_time,
            user_id=user_id,
            room_id=room_id,
        )
        return {
            "status": "created",
            "task": task,
        }

    @mcp.tool(description=t("mcp.list_scheduled_tasks_description"))
    def list_scheduled_tasks() -> dict:
        scheduler = get_scheduler()
        tasks = scheduler.list_tasks()
        return {
            "count": len(tasks),
            "tasks": tasks,
        }

    @mcp.tool(description=t("mcp.delete_scheduled_task_description"))
    def delete_scheduled_task(task_uuid: str) -> dict:
        scheduler = get_scheduler()
        deleted = scheduler.delete_task(task_uuid)
        if not deleted:
            return {
                "status": "not_found",
                "uuid": task_uuid,
                "message": t("mcp.task_not_found_message", task_uuid=task_uuid),
            }
        return {
            "status": "deleted",
            "uuid": task_uuid,
            "message": t("mcp.task_deleted_message", task_uuid=task_uuid),
        }

    return mcp
