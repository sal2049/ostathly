"""Structured error codes with actionable next-step hints for AI agents."""

from __future__ import annotations

from typing import Any


class OstathlyError(Exception):
    code = "error"
    default_next_action: str | None = None

    def __init__(self, message: str, *, next_action: str | None = None, **extra: Any) -> None:
        super().__init__(message)
        self.message = message
        self.next_action = next_action if next_action is not None else self.default_next_action
        self.extra = extra

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"error": self.code, "message": self.message}
        if self.next_action:
            payload["next_action"] = self.next_action
        payload.update(self.extra)
        return payload


class SessionMissing(OstathlyError):
    code = "session_missing"
    default_next_action = "Call manage_university(action='connect', university='<id>') to sign in locally, then retry."


class SessionExpired(OstathlyError):
    code = "session_expired"
    default_next_action = "Call manage_university(action='connect', university='<id>') to refresh the local login, then retry."


class BlockedContentType(OstathlyError):
    code = "blocked_content_type"
    default_next_action = "Tests, quizzes, and surveys are excluded by policy. Inform the student directly without retrying."


class NotFound(OstathlyError):
    code = "not_found"
    default_next_action = "Check available IDs with list_courses, browse_course, or get_submissions."


class RateLimited(OstathlyError):
    code = "rate_limited"
    default_next_action = "Wait briefly and retry with fewer concurrent requests."


class UniversityUnavailable(OstathlyError):
    code = "university_unavailable"
    default_next_action = "The university Blackboard server is temporarily unreachable; inform the student and retry later."


class ForbiddenRequest(OstathlyError):
    """Raised by the HTTP guard when a method or path is not allow-listed."""

    code = "forbidden_request"


class IdentityMismatch(OstathlyError):
    code = "identity_mismatch"
    default_next_action = "Re-check whoami and reconnect if the student switched accounts."


class SubmitNotAllowed(OstathlyError):
    code = "submit_not_allowed"


class InvalidInput(OstathlyError):
    code = "invalid_input"
