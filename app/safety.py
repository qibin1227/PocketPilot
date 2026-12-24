from __future__ import annotations

import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Callable

APPROVAL_TTL_SECONDS = 300  # 5 minutes


@dataclass
class PendingAction:
    id: str
    tool_name: str
    title: str
    description: str
    args: dict[str, Any]
    source: str = "web"  # "web" or "telegram"
    created_at: float = field(default_factory=time.time)
    status: str = "pending"  # "pending" | "approved" | "denied" | "expired"
    result: Any = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "tool_name": self.tool_name,
            "title": self.title,
            "description": self.description,
            "args": self.args,
            "source": self.source,
            "created_at": self.created_at,
            "expires_in": max(0, int(APPROVAL_TTL_SECONDS - (time.time() - self.created_at))),
            "status": self.status,
            "result": self.result,
        }


class ApprovalGate:
    """Holds risky PC actions until the user taps Approve or Cancel on phone/Telegram."""

    def __init__(self) -> None:
        self._actions: dict[str, PendingAction] = {}
        self._executors: dict[str, Callable[[dict[str, Any]], Any]] = {}

    def register_executor(self, tool_name: str, fn: Callable[[dict[str, Any]], Any]) -> None:
        self._executors[tool_name] = fn

    def _prune_expired(self) -> None:
        now = time.time()
        for act in self._actions.values():
            if act.status == "pending" and (now - act.created_at) > APPROVAL_TTL_SECONDS:
                act.status = "expired"

    def request_approval(
        self, tool_name: str, title: str, description: str, args: dict[str, Any], source: str = "web"
    ) -> PendingAction:
        self._prune_expired()
        aid = secrets.token_hex(4)
        act = PendingAction(
            id=aid,
            tool_name=tool_name,
            title=title,
            description=description,
            args=args,
            source=source,
        )
        self._actions[aid] = act
        return act

    def list_pending(self) -> list[dict[str, Any]]:
        self._prune_expired()
        return [a.to_dict() for a in self._actions.values() if a.status == "pending"]

    def get(self, action_id: str) -> PendingAction | None:
        self._prune_expired()
        return self._actions.get(action_id)

    def approve(self, action_id: str) -> dict[str, Any]:
        self._prune_expired()
        act = self._actions.get(action_id)
        if not act:
            return {"ok": False, "error": "Approval request not found."}
        if act.status != "pending":
            return {"ok": False, "error": f"Request already {act.status}."}
        executor = self._executors.get(act.tool_name)
        if not executor:
            act.status = "denied"
            return {"ok": False, "error": f"No executor registered for {act.tool_name}."}
        try:
            res = executor(act.args)
            act.status = "approved"
            act.result = res
            return {"ok": True, "action": act.to_dict(), "result": res}
        except Exception as exc:
            act.status = "denied"
            act.result = {"error": str(exc)}
            return {"ok": False, "error": str(exc)}

    def deny(self, action_id: str) -> dict[str, Any]:
        self._prune_expired()
        act = self._actions.get(action_id)
        if not act:
            return {"ok": False, "error": "Approval request not found."}
        if act.status != "pending":
            return {"ok": False, "error": f"Request already {act.status}."}
        act.status = "denied"
        return {"ok": True, "action": act.to_dict(), "message": "Action cancelled."}


approval_gate = ApprovalGate()
