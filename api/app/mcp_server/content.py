"""What the MCP serves from a course: its plan, files and lecture notes, as text.

Only what the course's teachers saved on the platform is served: the syllabus and reading files
in the uploads directory, the excerpts they approved, and the lecture notes they published. It
never reaches Moodle. Item ids are the files' upload paths (`<course>/reading/<name>`) or
`notes/<session>`; an id is served only if it is in the course's outline for this caller, so a
crafted path can never reach another file.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.course import load_info
from app.mcp_server.access import CourseAccess, NotFound
from app.plan import aligned, excerpt_proposal

# Readable as text. Other files are listed, but their text is not served.
TEXT_SUFFIXES = {".md", ".txt", ".csv", ".tex"}
READABLE = {".pdf", ".docx", *TEXT_SUFFIXES}
# Text returned by one read; `offset` continues.
READ_CHARS = 40_000
SNIPPET_CHARS = 400
WORD = re.compile(r"\w{3,}", re.UNICODE)


@dataclass
class Item:
    id: str
    title: str
    kind: str  # syllabus | reading | excerpt | notes
    session: str | None = None
    excluded: bool = False
    # Excerpts: the book they are cut from and its 1-based pages.
    book: str | None = None
    pages: tuple[int, int] | None = None
    # Notes: the run and its S3 prefix.
    run: dict[str, Any] | None = None

    def public(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.id, "title": self.title, "kind": self.kind}
        if self.excluded:
            out["hidden_from_students"] = True
        return out


@dataclass
class Lecture:
    id: str
    label: str
    topic: str
    date: str | None
    subtopics: list[str]
    readings: list[str]
    items: list[Item] = field(default_factory=list)


@dataclass
class Outline:
    course: str
    title: str
    lectures: list[Lecture]
    other: list[Item]

    def items(self) -> dict[str, Item]:
        found = {item.id: item for item in self.other}
        for lecture in self.lectures:
            found.update({item.id: item for item in lecture.items})
        return found


def _title(path: str) -> str:
    return Path(path).name


def outline(uploads: Path, access: CourseAccess, notes: dict[str, dict[str, Any]]) -> Outline:
    """The course as this caller may see it. Students never get excluded items."""
    course = access.course
    info = load_info(uploads / course)
    if info is None:
        raise NotFound("Course not found")
    plan, transcript, _ = aligned(uploads, course)
    sessions = {s.label: s for s in transcript.sessions} if transcript else {}

    def visible(item: Item) -> Item | None:
        item.excluded = item.id in access.excluded or (
            item.session is not None and f"lecture:{item.session}" in access.excluded
        )
        if item.excluded and not access.teacher:
            return None
        return item

    def file_item(path: str, session: str | None) -> Item | None:
        if "/excerpts/" in path:
            proposal = excerpt_proposal(plan, path)
            if proposal is None or proposal.pdf_start is None or proposal.pdf_end is None:
                return None
            return visible(
                Item(
                    path,
                    f"{_title(proposal.book)} — {proposal.label}",
                    "excerpt",
                    session,
                    book=proposal.book,
                    pages=(proposal.pdf_start, proposal.pdf_end),
                )
            )
        if not (uploads / path).is_file():
            return None
        return visible(Item(path, _title(path), "reading", session))

    lectures: list[Lecture] = []
    placed: set[str] = set()
    for session in plan.sessions:
        meta = sessions.get(session.label)
        lecture = Lecture(
            id=session.id,
            label=session.label,
            topic=meta.topic if meta else "",
            date=meta.date if meta else None,
            subtopics=list(meta.subtopics) if meta else [],
            readings=[r.raw for r in meta.required_readings] if meta else [],
        )
        for path in session.files:
            item = file_item(path, session.id)
            if item:
                lecture.items.append(item)
                placed.add(path)
        run = notes.get(session.id)
        if run:
            item = visible(
                Item(
                    f"notes/{session.id}",
                    f"Lecture notes: {session.label}",
                    "notes",
                    session.id,
                    run=run,
                )
            )
            if item:
                lecture.items.append(item)
        lectures.append(lecture)

    other: list[Item] = []
    for category in ("syllabus", "reading"):
        directory = uploads / course / category
        if not directory.is_dir():
            continue
        for file in sorted(directory.iterdir()):
            path = file.relative_to(uploads).as_posix()
            if not file.is_file() or file.name.endswith(".json") or path in placed:
                continue
            item = visible(Item(path, file.name, category))
            if item:
                other.append(item)
    return Outline(course, info.name, lectures, other)


@lru_cache(maxsize=256)
def _pdf_pages(path: str, mtime: float, size: int) -> tuple[str, ...]:
    from pypdf import PdfReader

    reader = PdfReader(path)
    return tuple((page.extract_text() or "").strip() for page in reader.pages)


@lru_cache(maxsize=256)
def _document_text(path: str, mtime: float, size: int) -> str:
    file = Path(path)
    if file.suffix.lower() == ".docx":
        import mammoth
        from markdownify import markdownify

        with file.open("rb") as f:
            result = mammoth.convert_to_html(f)
        return markdownify(result.value).strip()
    return file.read_text(encoding="utf-8", errors="replace")


def _stat(file: Path) -> tuple[str, float, int]:
    stat = file.stat()
    return str(file), stat.st_mtime, stat.st_size


def pages(uploads: Path, item: Item) -> list[tuple[int | None, str]]:
    """The item's text, as (page number or None, text) parts."""
    if item.kind == "notes":
        return [(None, notes_text(item))]
    path = uploads / (item.book or item.id)
    suffix = path.suffix.lower()
    if suffix not in READABLE or not path.is_file():
        return []
    if suffix == ".pdf":
        all_pages = _pdf_pages(*_stat(path))
        first, last = item.pages or (1, len(all_pages))
        return [(n, all_pages[n - 1]) for n in range(first, min(last, len(all_pages)) + 1)]
    return [(None, _document_text(*_stat(path)))]


@lru_cache(maxsize=128)
def _notes_body(s3_prefix: str) -> str:
    from app import storage
    from app.note_taker.lecture_notes.rerender import split_front_matter

    raw = storage.get_object(s3_prefix + "index.qmd")["Body"].read().decode("utf-8")
    _, body = split_front_matter(raw)
    return body.strip()


def notes_text(item: Item) -> str:
    assert item.run is not None
    return _notes_body(item.run["s3_prefix"])


def read(uploads: Path, item: Item, offset: int = 0) -> dict[str, Any]:
    parts = pages(uploads, item)
    if not parts:
        return {
            "id": item.id,
            "title": item.title,
            "text": "",
            "note": "This file's text cannot be read here (not a PDF, Word or text file).",
        }
    text = "\n\n".join(f"[page {n}]\n{t}" if n else t for n, t in parts)
    offset = max(0, offset)
    chunk = text[offset : offset + READ_CHARS]
    end = offset + len(chunk)
    return {
        "id": item.id,
        "title": item.title,
        "text": chunk,
        "total_chars": len(text),
        "next_offset": end if end < len(text) else None,
    }


def _terms(text: str) -> list[str]:
    return [w.lower() for w in WORD.findall(text)]


def search(uploads: Path, items: list[Item], query: str, limit: int = 8) -> list[dict[str, Any]]:
    """Passages that best match the query's words: term counts per page (or ~2,000-char block)."""
    wanted = set(_terms(query))
    if not wanted:
        return []
    hits: list[tuple[float, dict[str, Any]]] = []
    for item in items:
        try:
            parts = pages(uploads, item)
        except Exception:  # an unreadable file, or notes S3 cannot give
            continue
        for number, text in parts:
            blocks = [text] if number else [text[i : i + 2000] for i in range(0, len(text), 2000)]
            for block in blocks:
                counts = Counter(_terms(block))
                found = wanted & counts.keys()
                if not found:
                    continue
                score = len(found) * 10 + sum(counts[w] for w in found)
                lower = block.lower()
                at = min(lower.find(w) for w in found if lower.find(w) >= 0)
                start = max(0, at - SNIPPET_CHARS // 2)
                hit = {
                    "id": item.id,
                    "title": item.title,
                    "snippet": block[start : start + SNIPPET_CHARS].replace("\n", " ").strip(),
                }
                if number:
                    hit["page"] = number
                hits.append((score, hit))
    hits.sort(key=lambda h: -h[0])
    return [hit for _, hit in hits[:limit]]
