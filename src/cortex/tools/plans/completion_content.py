"""Content parsing and manipulation helpers for plan completion.

Handles roadmap bullet lookup, Completed Work section parsing,
and progress entry appending logic.
"""

import re


def today_iso() -> str:
    """Return today's date in YYYY-MM-DD."""
    from datetime import date

    return date.today().strftime("%Y-%m-%d")


def find_roadmap_bullet_line(content: str, plan_title: str) -> int | None:
    """Return 1-based line number of first bullet line containing plan_title, or None."""
    for i, line in enumerate(content.split("\n"), start=1):
        stripped = line.strip()
        if stripped.startswith("- ") and plan_title.strip() in line:
            return i
    return None


def remove_roadmap_bullet_line(content: str, one_based_line: int) -> str:
    """Remove a completed plan's bullet and merge the blank lines it separates."""
    lines = content.split("\n")
    index = one_based_line - 1
    if index < 0 or index >= len(lines):
        return content

    end = index + 1
    # AI: The final split element can represent only the trailing newline.
    if (
        0 < index
        and end < len(lines) - 1
        and not lines[index - 1].strip()
        and not lines[end].strip()
    ):
        end += 1
    del lines[index:end]
    return "\n".join(lines)


def find_completed_work_section(content: str, date_str: str) -> tuple[int, int] | None:
    """Return (start_line_1based, end_line_1based) of '## Completed Work (date_str)' or None."""
    lines = content.split("\n")
    pattern = re.compile(
        r"^##\s+Completed Work\s+\(\s*" + re.escape(date_str) + r"\s*\)"
    )
    start = None
    for i, line in enumerate(lines):
        if pattern.match(line.strip()):
            start = i + 1
            break
    if start is None:
        return None
    end = start
    for i in range(start, len(lines)):
        if lines[i].strip().startswith("## ") and i + 1 != start:
            end = i
            break
        end = i + 1
    return (start, end)


def last_bullet_line_in_range(lines: list[str], start_0: int, end_0: int) -> int | None:
    """Return 0-based index of last line in [start_0, end_0) that starts with '- ', or None."""
    last = None
    for i in range(start_0, min(end_0, len(lines))):
        if lines[i].strip().startswith("- "):
            last = i
    return last


def has_completed_entry_for_date_and_title(
    content: str, date_str: str, title: str
) -> bool:
    """True if activeContext has a completed entry with same date and title (avoids duplicate bullets)."""
    section = find_completed_work_section(content, date_str.strip())
    if not section:
        return False
    start_1, end_1 = section
    lines = content.split("\n")
    want = title.strip()
    for i in range(start_1 - 1, min(end_1, len(lines))):
        line = lines[i].strip()
        if not line.startswith("- "):
            continue
        if "**" in line:
            parts = line.split("**", 2)
            if len(parts) >= 2:
                existing_title = parts[1].strip()
                if existing_title == want:
                    return True
    return False


def record_body_end(lines: list[str], bullet_0: int, end_0: int) -> int:
    """Return the exclusive end of the record starting at bullet_0, including
    continuation body lines until a blank line, a new bullet, a heading, or
    the section end."""
    i = bullet_0 + 1
    while i < min(end_0, len(lines)):
        stripped = lines[i].strip()
        if not stripped or stripped.startswith(("- ", "#")):
            break
        i += 1
    return i


def append_completed_entry(
    content: str, date_str: str, title: str, summary: str
) -> tuple[str, int | None]:
    """Append completed entry to activeContext. Returns (new_content, 1-based line inserted)."""
    lines = content.split("\n")
    section = find_completed_work_section(content, date_str)
    if not section:
        return (content, None)
    start_1, end_1 = section
    start_0, end_0 = start_1 - 1, end_1
    last_bullet = last_bullet_line_in_range(lines, start_0, end_0)
    # AI: A completed record spans its bullet plus continuation body lines;
    # inserting right after the bullet splits the previous record in two.
    insert_at = (
        record_body_end(lines, last_bullet, end_0)
        if last_bullet is not None
        else start_0 + 1
    )
    entry = f"- ✅ **{title}** - COMPLETE ({date_str}) - {summary}"
    new_lines = lines[:insert_at] + [""] + [entry] + lines[insert_at:]
    new_content = "\n".join(new_lines)
    line_inserted = insert_at + 2
    return (new_content, line_inserted)


def create_section_and_append(
    content: str, date_str: str, title: str, summary: str
) -> tuple[str, int | None]:
    """If no section for date exists, add it before the first '## Completed Work'
    heading (dated or undated); if there is no such heading at all, append the
    section at the end of the file. Never fails."""
    section = find_completed_work_section(content, date_str)
    if section:
        return append_completed_entry(content, date_str, title, summary)
    lines = content.split("\n")
    new_section_header = f"## Completed Work ({date_str})"
    entry = f"- ✅ **{title}** - COMPLETE ({date_str}) - {summary}"
    block = [new_section_header, "", entry, ""]
    # AI: match undated '## Completed Work' too — activeContext.md files commonly
    # carry a single plain heading, which the old dated-only regex missed and
    # which made plan(operation="complete") abort after removing the roadmap line.
    for i, line in enumerate(lines):
        if re.match(r"^##\s+Completed Work\b", line.strip()):
            new_lines = lines[:i] + block + lines[i:]
            return ("\n".join(new_lines), i + 3)
    insert_at = len(lines)
    new_lines = lines + ["", *block]
    return ("\n".join(new_lines), insert_at + 4)


def find_progress_date_section(content: str, date_str: str) -> tuple[int, int] | None:
    """Return (start_0, end_0) 0-based line range for ## date_str in progress.md, or None."""
    lines = content.split("\n")
    target = f"## {date_str.strip()}"
    start = None
    for i, line in enumerate(lines):
        if line.strip() == target:
            start = i
            break
    if start is None:
        return None
    end = start + 1
    for i in range(start + 1, len(lines)):
        if lines[i].strip().startswith("## "):
            end = i
            break
        end = i + 1
    return (start, end)


def append_progress_entry_content(
    content: str, date_str: str, entry_text: str
) -> tuple[str, int | None]:
    """Append one bullet to progress.md under ## date_str. Returns (new_content, 1-based line)."""
    section = find_progress_date_section(content, date_str)
    lines = content.split("\n")
    bullet = f"- {entry_text.strip()}"
    if section:
        start_0, end_0 = section
        last_bullet = last_bullet_line_in_range(lines, start_0 + 1, end_0)
        insert_at = (last_bullet + 1) if last_bullet is not None else start_0 + 2
        new_lines = lines[:insert_at] + [bullet] + lines[insert_at:]
        return ("\n".join(new_lines), insert_at + 1)
    header = f"## {date_str.strip()}"
    for i, line in enumerate(lines):
        if line.strip().startswith("# ") and "Progress" in line:
            insert_at = i + 2
            new_lines = lines[:insert_at] + [header, "", bullet, ""] + lines[insert_at:]
            return ("\n".join(new_lines), insert_at + 3)
    new_lines = [header, "", bullet, ""] + lines
    return ("\n".join(new_lines), 3)
