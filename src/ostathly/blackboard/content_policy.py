"""Allow-list content classifier (hard line PRD 4.1.1: no quiz/test/survey content, ever).

Fails closed: anything not positively identified as an allowed type is blocked.
Blackboard Ultra uses `resource/x-bb-asmt-test-link` for BOTH assignments and tests, so those
items are allowed only when their gradebook column's category is a submission category.

Category titles are localized. The first live UOH probe (4 Nov 2026) returned Arabic titles:
  الواجب (Assignment), واجب منزلي (Homework), عرض تقديمي (Presentation), مناقشة (Discussion),
  نشرة دورية متخصصة (Journal), اختبار (Test), اختبار موجز (Quiz), الاستطلاع (Survey).
So titles are normalized (Arabic letter forms, the definite article, case) before matching, and
anything not on the lists below stays blocked.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

ALLOWED_HANDLERS: dict[str, str] = {
    "resource/x-bb-document": "document",
    "resource/x-bb-file": "file",
    "resource/x-bb-folder": "folder",
    "resource/x-bb-lesson": "folder",
    "resource/x-bb-externallink": "link",
    "resource/x-bb-blankpage": "document",
    "resource/x-bb-syllabus": "document",
    "resource/x-bb-assignment": "assignment",  # Original-course assignment
    "resource/x-bb-forumlink": "discussion",
}

AMBIGUOUS_ASSESSMENT = "resource/x-bb-asmt-test-link"
# Submission categories: an x-bb-asmt-test-link in one of these is an assignment the student hands in.
ASSIGNMENT_CATEGORIES = {
    "assignment", "assignments", "homework", "presentation", "presentations",
    "واجب", "واجبات", "واجب منزلي", "واجبات منزليه", "عرض تقديمي", "عروض تقديميه",
}
# Other graded work that has a due date but is never a quiz (shown in deadlines and grades, not submittable here).
OTHER_WORK_CATEGORIES = {
    "discussion", "discussions", "journal", "journals", "blog", "blogs",
    "مناقشه", "مناقشات", "نشره دوريه متخصصه", "يوميات", "مدونه", "مدونات",
}
BLOCKED_WORDS = ("test", "quiz", "survey", "exam", "assessment-survey", "selfpeer")
_BLOCKED_TITLE_EN = re.compile(r"\b(?:quiz(?:zes)?|surveys?|exams?|mid-?terms?|final\s+exam)\b", re.I)
_BLOCKED_TITLE_AR_WORDS = {
    "اختبار", "اختبارات", "امتحان", "امتحانات", "كويز", "كويزات",
    "استبيان", "استبيانات", "استطلاع", "استطلاعات",
}
_NON_WORD = re.compile(r"[^\w\u0600-\u06FF]+")


@dataclass(frozen=True)
class Classification:
    allowed: bool
    kind: str  # document | file | folder | link | assignment | discussion | blocked
    reason: str = ""


_HARAKAT = re.compile("[\u064B-\u065F\u0670\u0640]")  # diacritics and tatweel


def normalize_category(title: str | None) -> str:
    """Lowercase, unify Arabic letter forms and drop the definite article from each word."""
    if not title:
        return ""
    t = unicodedata.normalize("NFKC", title).strip().lower()
    t = _HARAKAT.sub("", t)
    t = t.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه"}))
    words = [w[2:] if w.startswith("ال") and len(w) > 3 else w for w in t.split()]
    return " ".join(words)


def title_looks_blocked(title: str | None) -> bool:
    """Catch quizzes, exams, or surveys mis-filed by an instructor under an Assignment category."""
    if not title:
        return False
    if _BLOCKED_TITLE_EN.search(title):
        return True
    norm = normalize_category(_NON_WORD.sub(" ", title))
    return any(w in _BLOCKED_TITLE_AR_WORDS for w in norm.split())


def is_assignment_category(title: str | None) -> bool:
    return normalize_category(title) in ASSIGNMENT_CATEGORIES


def handler_id(item: dict[str, Any]) -> str:
    h = item.get("contentHandler") or {}
    return str(h.get("id") or "")


def grade_column_id(item: dict[str, Any]) -> str | None:
    h = item.get("contentHandler") or {}
    return h.get("gradeColumnId") or None


def classify(item: dict[str, Any], category_title: str | None = None) -> Classification:
    hid = handler_id(item)
    title = str(item.get("title") or "")
    if hid in ALLOWED_HANDLERS:
        kind = ALLOWED_HANDLERS[hid]
        if kind == "assignment" and title_looks_blocked(title):
            return Classification(False, "blocked", "quiz/exam/survey title")
        return Classification(True, kind)
    if hid == AMBIGUOUS_ASSESSMENT:
        if title_looks_blocked(title):
            return Classification(False, "blocked", "quiz/exam/survey title")
        if is_assignment_category(category_title):
            return Classification(True, "assignment")
        return Classification(False, "blocked", "assessment that is not confirmed as an assignment")
    if any(word in hid.lower() for word in BLOCKED_WORDS):
        return Classification(False, "blocked", "test/quiz/survey content type")
    return Classification(False, "blocked", f"content type not on the allow-list ({hid or 'unknown'})")


def column_is_assignment(column: dict[str, Any], category_title: str | None) -> bool:
    """For gradebook-driven views (deadlines, grades, feedback): assignments and other graded work
    such as discussions and journals count; tests, quizzes, surveys and unknown categories never do."""
    if title_looks_blocked(str(column.get("name") or "")):
        return False
    key = normalize_category(category_title)
    return key in ASSIGNMENT_CATEGORIES or key in OTHER_WORK_CATEGORIES
