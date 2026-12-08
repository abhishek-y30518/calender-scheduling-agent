"""Read-only calendar queries and date/time interpretation used by the app and LLM tools."""

import re
from datetime import date, datetime, time, timedelta

import calendar_db as cal

ATTENDS = "(m.organizer_email = ? OR m.id IN (SELECT meeting_id FROM meeting_participants WHERE user_email = ?))"
SKIP_WORDS = {
    "the",
    "a",
    "an",
    "my",
    "with",
    "to",
    "for",
    "of",
    "on",
    "at",
    "and",
    "meeting",
    "one",
    "that",
    "this",
}


def _round_up(moment: datetime) -> datetime:
    return moment + timedelta(minutes=(-moment.minute) % 15)


def get_user(email: str) -> cal.User | None:
    """Find a registered user by email."""
    with cal.open_db() as conn:
        row = conn.execute(
            "SELECT email, full_name FROM users WHERE email = ?",
            (email.strip().lower(),),
        ).fetchone()
    return cal.User(row["email"], row["full_name"]) if row else None


def list_users() -> list[cal.User]:
    with cal.open_db() as conn:
        rows = conn.execute(
            "SELECT email, full_name FROM users ORDER BY full_name"
        ).fetchall()
    return [cal.User(row["email"], row["full_name"]) for row in rows]


def find_user(name: str) -> cal.User | None:
    """Find a registered user by full name, first name, or email."""
    text = " ".join(str(name).lower().split())
    with cal.open_db() as conn:
        rows = conn.execute(
            "SELECT email, full_name FROM users "
            "WHERE email = ? OR lower(full_name) = ? OR lower(full_name) LIKE ?",
            (text, text, text + " %"),
        ).fetchall()
    if not rows:
        return None
    if len(rows) > 1:
        emails = ", ".join(row["email"] for row in rows)
        raise cal.CalendarError(
            f"'{name}' matches more than one user ({emails}); please use their email."
        )
    return cal.User(rows[0]["email"], rows[0]["full_name"])


def _load_meetings(conn, where: str, params: tuple) -> list[cal.Meeting]:
    rows = conn.execute(cal.MEETING_SELECT + where, params).fetchall()
    return [
        cal.Meeting(
            row["id"],
            row["title"],
            cal._parse(row["start_at"]),
            cal._parse(row["end_at"]),
            cal.User(row["organizer_email"], row["organizer_name"]),
            cal._participants(conn, row["id"]),
        )
        for row in rows
    ]


def find_meetings(organizer: cal.User, reference: str) -> list[cal.Meeting]:
    """Find upcoming meetings organized by the user that match an ID or description."""
    with cal.open_db() as conn:
        meetings = _load_meetings(
            conn,
            " WHERE m.status = 'booked' AND m.organizer_email = ? AND m.end_at > ?"
            " ORDER BY m.start_at",
            (organizer.email, cal._fmt(cal.now_local())),
        )
    by_id = re.fullmatch(r"#?\s*(\d+)", reference.strip())
    if by_id:
        return [meeting for meeting in meetings if meeting.id == int(by_id.group(1))]
    words = [
        word for word in re.findall(r"\w+", reference.lower()) if word not in SKIP_WORDS
    ]
    return [
        meeting
        for meeting in meetings
        if words and all(word in meeting.search_text() for word in words)
    ]


def list_meetings(
    user: cal.User, day: date, number_of_days: int = 1
) -> tuple[date, date, list[cal.Meeting]]:
    """List meetings the user organizes or attends over a date range."""
    if not 1 <= number_of_days <= 31:
        raise cal.CalendarError("I can list between 1 and 31 days at a time.")
    start = datetime.combine(day, time.min)
    end = start + timedelta(days=number_of_days)
    with cal.open_db() as conn:
        meetings = _load_meetings(
            conn,
            " WHERE m.status = 'booked' AND m.start_at < ? AND m.end_at > ? AND "
            + ATTENDS
            + " ORDER BY m.start_at",
            (cal._fmt(end), cal._fmt(start), user.email, user.email),
        )
    return day, day + timedelta(days=number_of_days - 1), meetings


def upcoming_meetings(user: cal.User, days: int | None = None) -> list[cal.Meeting]:
    """List all upcoming meetings, optionally limited to a number of days."""
    start = cal.now_local()
    end = start + timedelta(days=days) if days else datetime.max
    with cal.open_db() as conn:
        return _load_meetings(
            conn,
            " WHERE m.status = 'booked' AND m.start_at < ? AND m.end_at > ? AND "
            + ATTENDS
            + " ORDER BY m.start_at",
            (cal._fmt(end), cal._fmt(start), user.email, user.email),
        )


def free_windows(
    people: list[cal.User], day: date, min_minutes: int
) -> list[tuple[datetime, datetime]]:
    """Find working-hour windows when all given users are free."""
    work_start, work_end = cal._work_hours(day)
    cursor = max(work_start, _round_up(cal.now_local()))
    busy = []
    with cal.open_db() as conn:
        for person in people:
            rows = conn.execute(
                "SELECT m.start_at, m.end_at FROM meetings m "
                "WHERE m.status = 'booked' AND m.start_at < ? AND m.end_at > ? AND "
                + ATTENDS,
                (cal._fmt(work_end), cal._fmt(work_start), person.email, person.email),
            ).fetchall()
            busy.extend(
                (cal._parse(row["start_at"]), cal._parse(row["end_at"])) for row in rows
            )

    windows = []
    for busy_start, busy_end in sorted(busy):
        if busy_start - cursor >= timedelta(minutes=min_minutes):
            windows.append((cursor, busy_start))
        cursor = max(cursor, busy_end)
    if work_end - cursor >= timedelta(minutes=min_minutes):
        windows.append((cursor, work_end))
    return windows
