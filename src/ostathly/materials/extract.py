"""Deterministic text extraction (no LLM) from PDF, DOCX, PPTX and plain text, with page/slide refs."""

from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import InvalidInput

DEFAULT_MAX_TEXT_BYTES = 32 * 1024
MAX_TEXT_BYTES = 200 * 1024
_ARABIC = re.compile(r"[؀-ۿ]")
_LATIN = re.compile(r"[A-Za-z]")


@dataclass
class Extracted:
    kind: str
    sections: list[dict[str, Any]] = field(default_factory=list)  # [{"ref": "page 3", "text": "..."}]
    truncated: bool = False
    warnings: list[str] = field(default_factory=list)
    total_pages: int | None = None
    next_page_range: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "kind": self.kind,
            "sections": self.sections,
            "truncated": self.truncated,
            "warnings": self.warnings,
            "language": detect_language(" ".join(s["text"] for s in self.sections[:20])),
        }
        if self.total_pages is not None:
            out["total_pages"] = self.total_pages
        if self.next_page_range:
            out["next_page_range"] = self.next_page_range
        return out


def normalize(text: str) -> str:
    # NFKC folds Arabic presentation forms (common in PDFs) back to normal letters.
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("‏", "").replace("‎", "")
    return re.sub(r"[ \t]+\n", "\n", text).strip()


def detect_language(text: str) -> str:
    ar, la = len(_ARABIC.findall(text)), len(_LATIN.findall(text))
    if ar == 0 and la == 0:
        return "unknown"
    if ar and la and min(ar, la) / max(ar, la) > 0.2:
        return "mixed"
    return "ar" if ar > la else "en"


def _parse_range(page_range: str | None, total: int) -> list[int]:
    if not page_range:
        return list(range(total))
    pages: set[int] = set()
    for part in page_range.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = (x.strip() for x in part.split("-", 1))
            if not (a.isdigit() and b.isdigit()):
                raise InvalidInput(f"Invalid page_range '{page_range}'. Use numbers like '1-5' or '1,3,5'.")
            start, end = int(a), int(b)
            if start < 1 or end < start:
                raise InvalidInput(f"Invalid page_range '{page_range}'.")
            pages.update(range(start - 1, min(end, total)))
        elif part.isdigit():
            pages.add(int(part) - 1)
        else:
            raise InvalidInput(f"Invalid page_range '{page_range}'. Use numbers like '1-5' or '1,3,5'.")
    return sorted(p for p in pages if 0 <= p < total)


def _cap(result: Extracted, max_bytes: int = DEFAULT_MAX_TEXT_BYTES) -> Extracted:
    limit = max(2000, min(int(max_bytes or DEFAULT_MAX_TEXT_BYTES), MAX_TEXT_BYTES))
    total = 0
    kept = []
    last_page_num: int | None = None
    for s in result.sections:
        size = len(s["text"].encode("utf-8"))
        m = re.match(r"(?:page|slide)\s+(\d+)$", str(s.get("ref") or ""))
        page_num = int(m.group(1)) if m else None
        if total + size > limit:
            remaining = limit - total
            if remaining > 200:
                kept.append({**s, "text": s["text"].encode("utf-8")[:remaining].decode("utf-8", "ignore")})
                if page_num is not None:
                    last_page_num = page_num
            result.truncated = True
            if result.total_pages and last_page_num is not None and last_page_num < result.total_pages:
                next_start = last_page_num + 1
                next_end = min(result.total_pages, next_start + 9)
                result.next_page_range = f"{next_start}-{next_end}"
            elif result.total_pages and page_num is not None and page_num <= result.total_pages:
                next_end = min(result.total_pages, page_num + 9)
                result.next_page_range = f"{page_num}-{next_end}"
            break
        kept.append(s)
        total += size
        if page_num is not None:
            last_page_num = page_num
    result.sections = kept
    return result


def extract_pdf(data: bytes, page_range: str | None = None, *, max_bytes: int = DEFAULT_MAX_TEXT_BYTES) -> Extracted:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(data)
    total_pages = len(pdf)
    out = Extracted("pdf", total_pages=total_pages)
    for i in _parse_range(page_range, total_pages):
        page = pdf[i]
        text = normalize(page.get_textpage().get_text_range())
        out.sections.append({"ref": f"page {i + 1}", "text": text})
    if out.sections and not any(s["text"] for s in out.sections):
        out.warnings.append("No text layer found (scanned PDF?). OCR is not available.")
    return _cap(out, max_bytes=max_bytes)


def extract_docx(data: bytes, *, max_bytes: int = DEFAULT_MAX_TEXT_BYTES) -> Extracted:
    import docx

    d = docx.Document(io.BytesIO(data))
    out = Extracted("docx")
    buf: list[str] = []
    heading = "start"
    for p in d.paragraphs:
        style = (p.style.name or "") if p.style is not None else ""
        if style.lower().startswith("heading") and p.text.strip():
            if buf:
                out.sections.append({"ref": f"section: {heading}", "text": normalize("\n".join(buf))})
                buf = []
            heading = p.text.strip()[:80]
        buf.append(p.text)
    if buf:
        out.sections.append({"ref": f"section: {heading}", "text": normalize("\n".join(buf))})
    for t_i, table in enumerate(d.tables, 1):
        rows = [" | ".join(c.text.strip() for c in row.cells) for row in table.rows]
        out.sections.append({"ref": f"table {t_i}", "text": normalize("\n".join(rows))})
    return _cap(out, max_bytes=max_bytes)


def extract_pptx(data: bytes, page_range: str | None = None, *, max_bytes: int = DEFAULT_MAX_TEXT_BYTES) -> Extracted:
    from pptx import Presentation

    prs = Presentation(io.BytesIO(data))
    slides = list(prs.slides)
    out = Extracted("pptx", total_pages=len(slides))
    for i in _parse_range(page_range, len(slides)):
        s = slides[i]
        parts = []
        for shape in s.shapes:
            if shape.has_text_frame:
                parts.append(shape.text_frame.text)
        notes = ""
        if s.has_notes_slide and s.notes_slide.notes_text_frame is not None:
            notes = s.notes_slide.notes_text_frame.text
        text = normalize("\n".join(parts))
        if notes.strip():
            text += "\n[notes] " + normalize(notes)
        out.sections.append({"ref": f"slide {i + 1}", "text": text})
    return _cap(out, max_bytes=max_bytes)


def extract_any(
    data: bytes, filename: str, mime: str, page_range: str | None = None, *, max_bytes: int = DEFAULT_MAX_TEXT_BYTES
) -> Extracted:
    name = (filename or "").lower()
    if name.endswith(".pdf") or "pdf" in mime:
        return extract_pdf(data, page_range, max_bytes=max_bytes)
    if name.endswith(".docx") or "wordprocessingml" in mime:
        return extract_docx(data, max_bytes=max_bytes)
    if name.endswith(".pptx") or "presentationml" in mime:
        return extract_pptx(data, page_range, max_bytes=max_bytes)
    if mime.startswith("text/") or name.endswith((".txt", ".md", ".csv", ".py", ".java", ".c", ".cpp", ".js", ".html")):
        return _cap(Extracted("text", [{"ref": "file", "text": normalize(data.decode("utf-8", "replace"))}]), max_bytes=max_bytes)
    return Extracted("unsupported", warnings=[f"Cannot extract text from {mime or name}."])


def html_to_text(html: str | None) -> str:
    if not html:
        return ""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for block in soup.find_all(["p", "div", "li", "h1", "h2", "h3", "h4", "tr"]):
        block.append("\n")
    return normalize(re.sub(r"\n{3,}", "\n\n", soup.get_text()))


# ----------------------------------------------------------------- deterministic brief & docx scanners
_RULES = [
    ("font", re.compile(r"(?:font|خط)\s*[:：]?\s*([A-Za-z][A-Za-z ]{2,30}|[؀-ۿ ]{2,30})", re.I)),
    ("font_size", re.compile(r"(\d{1,2})\s*(?:pt|point|نقطة)", re.I)),
    ("page_limit", re.compile(r"(?:max(?:imum)?|no more than|لا يزيد عن|بحد أقصى)\s*(\d{1,3})\s*(?:pages?|صفح)", re.I)),
    ("word_limit", re.compile(r"(\d{2,5})\s*(?:words?|كلمة)", re.I)),
    ("citation_style", re.compile(r"\b(APA(?:\s*7)?|MLA|IEEE|Harvard|Chicago)\b", re.I)),
    ("spacing", re.compile(r"(single|double|1\.5)[\s-]*(?:spac|line)", re.I)),
    ("cover_page", re.compile(r"cover\s*page|صفحة\s*(?:الغلاف|العنوان)", re.I)),
    ("template_mention", re.compile(r"template|قالب|نموذج", re.I)),
]


def rules_from_text(text: str) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for key, rx in _RULES:
        for m in rx.finditer(text or ""):
            val = (m.group(1) if m.groups() else m.group(0)).strip()
            found.setdefault(key, [])
            if val not in found[key]:
                found[key].append(val)
    return found


def detect_output_format(text: str, attachment_names: list[str]) -> str:
    t = (text or "").lower()
    for fmt, words in (
        ("pptx", ("powerpoint", "pptx", "presentation", "slides", "عرض تقديمي", "بوربوينت", "شرائح")),
        ("docx", ("word document", ".docx", "docx", "word file", "ملف وورد", "وورد")),
        ("pdf", (".pdf", " pdf", "بي دي اف")),
        ("zip", ("zip", "source code", "github", "مشروع برمجي", "الكود")),
    ):
        if any(w in t for w in words):
            return fmt
    for n in attachment_names:
        n = n.lower()
        if n.endswith((".pptx", ".potx")):
            return "pptx"
        if n.endswith((".docx", ".dotx")):
            return "docx"
    return "unknown"


def summarize_docx_placeholders(path: Path) -> dict[str, Any]:
    """Quick read-only scan of blank/placeholder tokens and signature/stamp labels in a downloaded .docx."""
    if path.suffix.lower() != ".docx" or not path.is_file():
        return {}
    try:
        from docx import Document

        doc = Document(str(path))
    except Exception:
        return {}

    blank_re = re.compile(r"(?:\{\{[^}]+\}\}|\[[A-Z0-9 _/\-]{2,30}\]|_{3,}(?:\s*/\s*_{2,}\s*/\s*(?:20)?_{2,})?)")
    anchor_words = ("stamp", "seal", "signature", "supervisor", "advisor", "date", "ختم", "توقيع", "المشرف", "التاريخ")
    placeholders: list[str] = []
    anchors: list[str] = []
    seen_p: set[str] = set()
    seen_a: set[str] = set()

    texts: list[str] = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    seen_cells: set[Any] = set()
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                if cell._tc in seen_cells:
                    continue
                seen_cells.add(cell._tc)
                for p in cell.paragraphs:
                    if p.text.strip():
                        texts.append(p.text.strip())

    for txt in texts:
        for m in blank_re.findall(txt):
            clean = m.strip()
            if clean not in seen_p and len(placeholders) < 12:
                seen_p.add(clean)
                placeholders.append(clean)
        low = txt.lower()
        if any(w in low for w in anchor_words) and len(txt) <= 120:
            if txt not in seen_a and len(anchors) < 12:
                seen_a.add(txt)
                anchors.append(txt)

    out: dict[str, Any] = {}
    if placeholders:
        out["placeholders_found"] = placeholders
    if anchors:
        out["signature_and_stamp_anchors"] = anchors
    return out
