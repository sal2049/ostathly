"""Reviewed submission (Milestone 7 / Phase B).

Flow:
  1. `submit_attempt` (model-visible) -> `prepare()`: checks, NO Blackboard write, returns a review
     payload plus a one-time nonce that is delivered ONLY to the review UI (MCP Apps `_meta`, or a
     local review page that this process opens itself). The model never receives the nonce.
  2. The student ticks "I reviewed this file" and presses Submit in that UI -> `approve()`:
     validates nonce (single use, 5 minutes, bound to user + item + file sha256), mints a
     `WriteGrant`, and performs the upload + attempt calls through the GuardedClient.

The Blackboard write endpoints used here are UNVERIFIED until `ostathly probe` confirms them on a
university; submit stays off for universities whose registry entry is not verified, unless the
owner sets OSTATHLY_SUBMIT_UNVERIFIED=1 for a supervised test.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..config import Settings
from ..errors import BlockedContentType, NotFound, OstathlyError, SubmitNotAllowed
from ..hub import Connection, Hub
from ..state import State
from ..timeutil import riyadh_display
from .content_policy import AMBIGUOUS_ASSESSMENT, classify, grade_column_id, handler_id
from .http import WriteGrant

REVIEW_TTL = 300  # seconds
GRANT_TTL = 120


@dataclass
class Review:
    nonce: str
    university_id: str
    course_id: str
    content_id: str
    column_id: str
    file_id: str
    file_path: str
    filename: str
    mime: str
    size: int
    sha256: str
    title: str
    course_name: str
    due_at: str | None
    attempts_left: int | None
    expires: float
    identity_hash: str
    original_path: str | None = None
    previous_attempts_count: int = 0
    last_submitted_at: str | None = None
    university_short: str = ""
    university_name_ar: str = ""
    university_name_en: str = ""
    is_ultra: bool = True
    content_handler: str = ""
    score_provider_handle: str = ""
    changes_applied: tuple[str, ...] = ()
    used: bool = False

    def public(self) -> dict[str, Any]:
        """What the model may see (no nonce)."""
        display_path = self.original_path or self.file_path
        try:
            file_uri = Path(display_path).resolve().as_uri()
        except OSError:
            file_uri = ""
        return {
            "review_id": self.nonce[:8],
            "university": self.university_id,
            "university_short": self.university_short or self.university_id.upper(),
            "university_name_ar": self.university_name_ar,
            "university_name_en": self.university_name_en,
            "course_id": self.course_id,
            "course_name": self.course_name,
            "item_id": self.content_id,
            "assignment_title": self.title,
            "due_at": self.due_at,
            "due_riyadh": riyadh_display(_parse(self.due_at)),
            "attempts_left": self.attempts_left,
            "previous_attempts_count": self.previous_attempts_count,
            "next_attempt_number": self.previous_attempts_count + 1,
            "last_submitted_riyadh": riyadh_display(_parse(self.last_submitted_at)),
            "file": {"file_id": self.file_id, "name": self.filename, "size": self.size, "sha256": self.sha256},
            "file_path": display_path,
            "file_uri": file_uri,
            "changes_applied": list(self.changes_applied),
            "expires_in_seconds": max(0, int(self.expires - time.monotonic())),
        }


def _parse(v):
    from ..timeutil import parse_iso

    return parse_iso(v)


def _explain_write_error(exc: OstathlyError) -> OstathlyError:
    """Turn Blackboard's refusal into a clear answer. Never retried."""
    msg = str(exc.extra.get("blackboard_message", "")).lower()
    status = exc.extra.get("status")
    if status == 400 and "non-presentation-only" in msg:
        return BlockedContentType("Blackboard says this is a quiz or test, not an assignment. Ostathly never submits those.")
    if status == 403 and "past-due" in msg:
        return SubmitNotAllowed("This assignment is past due and late attempts are not allowed. Nothing was submitted.")
    if exc.code in {"session_expired", "rate_limited", "university_unavailable"}:
        return exc
    return SubmitNotAllowed(
        "Blackboard refused the submission; nothing was confirmed. Check the assignment on Blackboard.",
        status=status,
        blackboard_message=exc.extra.get("blackboard_message", ""),
    )


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class SubmissionManager:
    def __init__(self, settings: Settings, state: State, hub: Hub) -> None:
        self.settings = settings
        self.state = state
        self.hub = hub
        self._reviews: dict[str, Review] = {}

    # ------------------------------------------------------------------ step 1
    async def prepare_path(
        self,
        university: str | None,
        course_id: str,
        item_id: str,
        file_path: str,
        *,
        changes_summary: list[str] | None = None,
    ) -> Review:
        """Validate & stage a local file path and prepare the one-time review card in one step."""
        from ..files import stage_local_file

        staged = stage_local_file(self.settings, self.state, file_path)
        return await self.prepare(
            university,
            course_id,
            item_id,
            staged["file_id"],
            changes_summary=changes_summary,
        )

    async def prepare(
        self,
        university: str | None,
        course_id: str,
        item_id: str,
        file_id: str,
        *,
        changes_summary: list[str] | None = None,
    ) -> Review:
        if not self.settings.enable_submit:
            raise SubmitNotAllowed("Submit is turned off in this build.")
        uni = self.hub.pick_university(university)
        if not uni.verified and os.environ.get("OSTATHLY_SUBMIT_UNVERIFIED") != "1":
            raise SubmitNotAllowed(
                f"Submit is not enabled for {uni.short} yet (its Blackboard submission calls are not verified). "
                "Upload the file on Blackboard yourself.",
            )
        if self.state.submit_disabled(uni.id, course_id):
            raise SubmitNotAllowed("You turned submit off for this course.")
        info = self.state.get_file(file_id)
        if not info or not Path(info["path"]).exists():
            raise NotFound("File not found. Pass a valid local file_path inside ~/Ostathly, ~/Documents, ~/Desktop, or ~/Downloads.")
        if _sha256(info["path"]) != info["sha256"]:
            raise SubmitNotAllowed("The file changed after it was staged; call submit_attempt again with the updated file_path.")

        async def go(conn: Connection) -> Review:
            item = await conn.api.content(course_id, item_id)
            column_id = grade_column_id(item)
            column = None
            columns = None
            if not column_id:
                columns = await conn.api.columns(course_id)
                column = next((c for c in columns if c.get("contentId") == item_id), None)
                column_id = column.get("id") if column else None
            if not column_id:
                raise BlockedContentType("This item has no gradebook column; it cannot be submitted here.")
            column = column or await conn.api.column(course_id, column_id)
            category = await conn.api.column_category_title(course_id, column)
            cls = classify(item, category)
            if not cls.allowed or cls.kind != "assignment":
                raise BlockedContentType("Only assignments can be submitted. Tests, quizzes and surveys are never supported.")
            grading = column.get("grading") or {}
            allowed = grading.get("attemptsAllowed")
            attempts = await conn.api.my_attempts(course_id, column_id)
            submitted = [
                a
                for a in attempts
                if a.get("status") not in (None, "InProgress", "IN_PROGRESS", "NotAttempted", "NOT_ATTEMPTED")
            ]
            submitted_sorted = sorted(submitted, key=lambda a: str(a.get("created") or ""), reverse=True)
            last_sub_at = submitted_sorted[0].get("created") if submitted_sorted else None
            left = None if not allowed else max(0, int(allowed) - len(submitted))
            if left == 0:
                raise SubmitNotAllowed("No attempts left for this assignment.")
            course = await conn.api.course(course_id)
            ultra_status = str(course.get("ultraStatus") or "").strip().lower()
            item_handler = handler_id(item)
            if ultra_status == "ultra":
                is_ultra = True
            elif ultra_status in ("classic", "undecided"):
                is_ultra = False
            else:
                is_ultra = item_handler == AMBIGUOUS_ASSESSMENT
            provider_handle = str(column.get("scoreProviderHandle") or "")
            if is_ultra and not provider_handle:
                try:
                    v1_col = await conn.api._get(f"/learn/api/v1/courses/{course_id}/gradebook/columns/{column_id}")
                    if isinstance(v1_col, dict):
                        provider_handle = str(v1_col.get("scoreProviderHandle") or "")
                except OstathlyError as exc:
                    if exc.code == "session_expired":
                        raise
            due = grading.get("due")
            nonce = secrets.token_urlsafe(24)
            review = Review(
                nonce=nonce,
                university_id=uni.id,
                course_id=course_id,
                content_id=item_id,
                column_id=column_id,
                file_id=file_id,
                file_path=info["path"],
                original_path=info.get("original_path"),
                filename=info["filename"],
                mime=info["mime"],
                size=info["size"],
                sha256=info["sha256"],
                title=item.get("title", ""),
                course_name=course.get("name", ""),
                due_at=due,
                attempts_left=left,
                expires=time.monotonic() + REVIEW_TTL,
                identity_hash=conn.record.identity_hash,
                previous_attempts_count=len(submitted),
                last_submitted_at=last_sub_at,
                university_short=uni.short,
                university_name_ar=uni.name_ar,
                university_name_en=uni.name_en,
                is_ultra=is_ultra,
                content_handler=item_handler,
                score_provider_handle=provider_handle,
                changes_applied=tuple(
                    str(c).strip()
                    for c in (changes_summary if changes_summary is not None else (info.get("changes_applied") or []))
                    if str(c).strip()
                )[:12],
            )
            self._expire()
            self._reviews[nonce] = review
            return review

        return await self.hub.run(uni.id, go)

    def get(self, nonce: str) -> Review:
        self._expire()
        review = self._reviews.get(nonce)
        if review is None or review.used:
            raise SubmitNotAllowed("This review is not valid any more. Ask for a new submit review.")
        return review

    # ------------------------------------------------------------------ step 2 (human only)
    async def approve(self, nonce: str, *, reviewed_confirmed: bool) -> dict[str, Any]:
        if not reviewed_confirmed:
            raise SubmitNotAllowed("Tick 'I opened and reviewed this file' first.")
        review = self.get(nonce)
        review.used = True  # single use, even if the submission below fails
        if _sha256(review.file_path) != review.sha256:
            raise SubmitNotAllowed("The file changed after review; review it again.")

        async def go(conn: Connection) -> dict[str, Any]:
            if conn.record.identity_hash != review.identity_hash:
                raise SubmitNotAllowed("Connected Blackboard account changed since the review.")
            grant = WriteGrant(
                course_id=review.course_id,
                column_id=review.column_id,
                expires_monotonic=time.monotonic() + GRANT_TTL,
                _minted_by_review=True,
            )
            data = Path(review.file_path).read_bytes()
            try:
                if review.is_ultra:
                    try:
                        out = await self._submit_ultra(conn, grant, review, data)
                    except OstathlyError as exc:
                        # Only fall back to Classic public REST if Ultra's file-upload endpoint
                        # itself is absent (404/405) BEFORE any attempt was created/bound.
                        if grant.attempt_id is None and exc.extra.get("status") in (404, 405):
                            out = await self._submit_public(conn, grant, review, data)
                        else:
                            raise
                else:
                    out = await self._submit_public(conn, grant, review, data)
            except OstathlyError as exc:
                grant.revoked = True
                raise _explain_write_error(exc) from exc
            grant.revoked = True
            conn.api._cache.clear()
            return out

        # No hub.run here: a write must never be retried after a refresh (it could submit twice).
        conn = await self.hub.connection(review.university_id)
        result = await go(conn)
        self.hub.store.log_event(review.university_id, "submitted", course=hashlib.sha256(review.course_id.encode()).hexdigest()[:12])
        return result

    async def _submit_ultra(self, conn: Connection, grant: WriteGrant, review: Review, data: bytes) -> dict[str, Any]:
        """Blackboard Learn Ultra submission flow (verified live against Ultra SaaS)."""
        # 1. Upload file to Ultra's temporary session store.
        up = await conn.client.write(
            grant,
            "POST",
            "/learn/api/v1/files",
            params={"expand": "mimeType,isMedia"},
            files={"file": (review.filename, data, review.mime)},
        )
        uploaded = up.json() if up.content else {}
        if not isinstance(uploaded, dict) or not uploaded.get("fileLocation"):
            raise OstathlyError("Blackboard did not accept the file upload.")

        # 2. Create or idempotently resume an IN_PROGRESS draft attempt.
        provider = review.score_provider_handle or (
            "resource/x-bb-assessment" if review.content_handler == AMBIGUOUS_ASSESSMENT else ""
        )
        create_body: dict[str, Any] = {
            "stagedAttemptGrades": [],
            "status": "IN_PROGRESS",
        }
        if provider == "resource/x-bb-assessment":
            create_body["scoreProviderHandle"] = {
                "name": "resource/x-bb-assessment",
                "iconClass": "test",
                "contentHandlers": [review.content_handler or AMBIGUOUS_ASSESSMENT],
                "needsGradingIcon": "grades",
                "needsReconcilingIcon": "grades",
            }
            create_body["toolAttemptDetail"] = {"resource/x-bb-assessment": {"type": "Test"}}

        att = await conn.client.write(
            grant,
            "POST",
            f"/learn/api/v1/courses/{review.course_id}/gradebook/columns/{review.column_id}/attempts",
            json=create_body,
        )
        att_json = att.json() if att.content else {}
        attempt_id = att_json.get("id") if isinstance(att_json, dict) else None
        if not attempt_id:
            raise OstathlyError("Blackboard did not create the attempt.")
        grant.bind_attempt(attempt_id)

        # 3. Attach the uploaded file to the IN_PROGRESS draft and verify persistence.
        attempt_path = f"/learn/api/v1/courses/{review.course_id}/gradebook/attempts/{attempt_id}"
        file_entry = {
            "file": {
                "webLocation": uploaded.get("webLocation", ""),
                "fileLocation": uploaded["fileLocation"],
                "fileName": uploaded.get("fileName") or review.filename,
                "mimeType": uploaded.get("mimeType") or review.mime,
                "isMedia": bool(uploaded.get("isMedia", False)),
            }
        }
        attached = await conn.client.write(
            grant,
            "PATCH",
            attempt_path,
            params={"expand": "toolAttemptDetail,attemptReceipt.lateSubmission"},
            json={"studentSubmissionFiles": [file_entry]},
        )
        attached_json = attached.json() if attached.content else {}
        persisted_files = attached_json.get("studentSubmissionFiles") if isinstance(attached_json, dict) else None
        if not isinstance(persisted_files, list) or not persisted_files or any(
            isinstance(f, dict) and f.get("hasErrors") for f in persisted_files
        ):
            raise OstathlyError(
                "Blackboard did not attach the file to the draft attempt; nothing was submitted.",
                blackboard_message="studentSubmissionFiles missing or had upload errors",
            )

        # 4. Finalize the attempt (IN_PROGRESS -> NEEDS_GRADING) with the persisted file metadata.
        submit_body: dict[str, Any] = {
            "status": "NEEDS_GRADING",
            "studentSubmission": {"rawText": ""},
            "studentSubmissionFiles": persisted_files,
        }
        if provider == "resource/x-bb-assessment":
            submit_body["toolAttemptDetail"] = {
                "resource/x-bb-assessment": {
                    "type": "Test",
                    "scoreProviderHandle": "resource/x-bb-assessment",
                }
            }
        final = await conn.client.write(
            grant,
            "PATCH",
            attempt_path,
            params={"saveBeforeSubmitAndPost": "true", "expand": "toolAttemptDetail,attemptReceipt.lateSubmission"},
            json=submit_body,
        )
        receipt = final.json() if final.content else {}
        if not isinstance(receipt, dict) or not receipt.get("status"):
            receipt = await conn.api._get(attempt_path, cache=False)
        status = str(receipt.get("status") or "")
        final_files = receipt.get("studentSubmissionFiles") if isinstance(receipt, dict) else None
        if status not in {"NEEDS_GRADING", "NeedsGrading", "COMPLETED", "Completed"} or not final_files:
            raise OstathlyError(
                "Blackboard did not confirm the submitted attempt.",
                blackboard_message=f"unexpected final status={status!r} files={len(final_files or [])}",
            )
        attempt_receipt = receipt.get("attemptReceipt") if isinstance(receipt.get("attemptReceipt"), dict) else {}
        return {
            "submitted": True,
            "assignment_title": review.title,
            "course_name": review.course_name,
            "attempt_id": attempt_id,
            "status": status,
            "created": attempt_receipt.get("submissionDate") or receipt.get("attemptDate") or receipt.get("creationDate"),
            "receipt_id": attempt_receipt.get("receiptId"),
            "file": review.filename,
            "sha256": review.sha256,
        }

    async def _submit_public(self, conn: Connection, grant: WriteGrant, review: Review, data: bytes) -> dict[str, Any]:
        """Blackboard Learn Public REST API fallback for Original / Classic courses."""
        base = f"/learn/api/public/v2/courses/{review.course_id}/gradebook/columns/{review.column_id}/attempts"
        up = await conn.client.write(
            grant,
            "POST",
            "/learn/api/public/v1/uploads",
            files={"file": (review.filename, data, review.mime)},
        )
        upload_id = (up.json() if up.content else {}).get("id")
        if not upload_id:
            raise OstathlyError("Blackboard did not accept the file upload.")
        att = await conn.client.write(grant, "POST", base, json={"status": "InProgress", "studentComments": ""})
        attempt_id = (att.json() if att.content else {}).get("id")
        if not attempt_id:
            raise OstathlyError("Blackboard did not create the attempt.")
        grant.bind_attempt(attempt_id)
        await conn.client.write(
            grant,
            "POST",
            f"/learn/api/public/v1/courses/{review.course_id}/gradebook/attempts/{attempt_id}/files",
            json={"uploadId": upload_id},
        )
        await conn.client.write(grant, "PATCH", f"{base}/{attempt_id}", json={"status": "NeedsGrading"})
        receipt = await conn.api._get(f"{base}/{attempt_id}", cache=False)
        status = str(receipt.get("status") or "")
        if status not in {"NeedsGrading", "NEEDS_GRADING", "Completed", "COMPLETED"}:
            raise OstathlyError(
                "Blackboard did not confirm the submitted attempt.",
                blackboard_message=f"unexpected final status={status!r}",
            )
        return {
            "submitted": True,
            "assignment_title": review.title,
            "course_name": review.course_name,
            "attempt_id": attempt_id,
            "status": status,
            "created": receipt.get("created"),
            "receipt_id": (receipt.get("attemptReceipt") or {}).get("receiptId") if isinstance(receipt.get("attemptReceipt"), dict) else None,
            "file": review.filename,
            "sha256": review.sha256,
        }

    def _expire(self) -> None:
        now = time.monotonic()
        for k in [k for k, r in self._reviews.items() if r.expires < now or r.used]:
            self._reviews.pop(k, None)
