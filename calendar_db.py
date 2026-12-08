"""Calendar write operations and authoritative scheduling invariants.

Read-only queries live in calendar_queries.py. Reads in this module are limited to the
transactions that must verify ownership and availability before a write.
"""

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import config

TIME_FORMAT = "%Y-%m-%d %H:%M"  # how times are stored, e.g. "2026-12-07 15:00"
# A meeting plus its organizer (JOIN = combine two tables on a matching column)
MEETING_SELECT = """
SELECT m.id, m.title, m.start_at, m.end_at, u.email AS organizer_email, u.full_name AS organizer_name
FROM meetings m
JOIN users u ON u.email = m.organizer_email
"""


class CalendarError(Exception):
    """A rule was broken. The message is a full sentence, safe to show to the user."""


class BusyError(CalendarError):
    """Someone attending is already busy at that time (so the agent can suggest another time)."""


@dataclass
class User:
    email: str
    full_name: str


@dataclass
class Meeting:
    id: int
    title: str
    start: datetime
    end: datetime
    organizer: User
    participants: list[User]

    @property
    def minutes(self) -> int:
        return int((self.end - self.start).total_seconds() // 60)

    def describe(self) -> str:
        people = ", ".join(p.full_name for p in self.participants) or "none"
        return (
            f'#{self.id} "{self.title}" on {self.start:%a %d %b %Y}, {self.start:%H:%M}-{self.end:%H:%M} '
            f"| organizer: {self.organizer.full_name} | participants: {people}"
        )

    def search_text(self) -> str:
        """Words a user might use to point at this meeting: title, people, weekday and date."""
        names = " ".join(p.full_name for p in self.participants)
        return f"{self.title} {names} {self.start:%A %d %B %b}".lower()


# ---------------- Opening the database ----------------


@contextmanager
def open_db():
    """Open the database. Save (commit) if everything worked, undo (rollback) if anything failed."""
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row  # read columns by name: row["title"]
    conn.execute(
        "PRAGMA foreign_keys = ON"
    )  # make SQLite enforce REFERENCES (it's off by default)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ---------------- Dates and times ----------------


def now_local() -> datetime:
    """The current time in the calendar's time zone, to the minute."""
    return datetime.now(ZoneInfo(config.TIMEZONE)).replace(
        tzinfo=None, second=0, microsecond=0
    )


def _fmt(moment: datetime) -> str:
    return moment.strftime(TIME_FORMAT)


def _parse(text: str) -> datetime:
    return datetime.strptime(text, TIME_FORMAT)


def _work_hours(day: date) -> tuple[datetime, datetime]:
    return (
        datetime.combine(day, time.fromisoformat(config.WORK_START)),
        datetime.combine(day, time.fromisoformat(config.WORK_END)),
    )


def _within_work_hours(start: datetime, end: datetime) -> bool:
    day_start, day_end = _work_hours(start.date())
    return (
        day_start <= start and end <= day_end
    )  # also false if the meeting runs past midnight


def _check_time_rules(start: datetime, end: datetime) -> None:
    """Not in the past, not too far ahead, inside working hours."""
    now = now_local()
    if start < now:
        raise CalendarError(f"{start:%a %d %b, %H:%M} is in the past.")
    if start > now + timedelta(days=config.MAX_DAYS_AHEAD):
        raise CalendarError(
            f"I can only book up to {config.MAX_DAYS_AHEAD} days ahead."
        )
    if not _within_work_hours(start, end):
        raise CalendarError(
            f"{start:%H:%M}-{end:%H:%M} is outside working hours "
            f"({config.WORK_START}-{config.WORK_END})."
        )


# ---------------- Meeting helpers ----------------


def _participants(conn: sqlite3.Connection, meeting_id: int) -> list[User]:
    rows = conn.execute(
        "SELECT u.email, u.full_name FROM meeting_participants p JOIN users u ON u.email = p.user_email "
        "WHERE p.meeting_id = ? ORDER BY u.full_name",
        (meeting_id,),
    ).fetchall()
    return [User(r["email"], r["full_name"]) for r in rows]


def _load_meetings(
    conn: sqlite3.Connection, where: str, params: tuple
) -> list[Meeting]:
    """Run MEETING_SELECT with a WHERE part and turn each row into a Meeting."""
    rows = conn.execute(MEETING_SELECT + where, params).fetchall()
    return [
        Meeting(
            r["id"],
            r["title"],
            _parse(r["start_at"]),
            _parse(r["end_at"]),
            User(r["organizer_email"], r["organizer_name"]),
            _participants(conn, r["id"]),
        )
        for r in rows
    ]


def _check_details(title: str, minutes: int) -> str:
    """Checks shared by every new or changed meeting. Returns the cleaned title."""
    title = " ".join(str(title).split())
    if not title:
        raise CalendarError("The meeting needs a title.")
    if len(title) > config.MAX_TITLE_CHARS:
        raise CalendarError(
            f"The title is too long (maximum {config.MAX_TITLE_CHARS} characters)."
        )
    if not config.MIN_DURATION_MINUTES <= minutes <= config.MAX_DURATION_MINUTES:
        raise CalendarError("Each meeting must last between 5 minutes and 8 hours.")
    return title


def _busy_meeting(
    conn: sqlite3.Connection,
    person: User,
    start: datetime,
    end: datetime,
    skip_meeting_id: int = 0,
):
    """The first booked meeting this person attends that overlaps start-end, or None if they're free.
    skip_meeting_id: when changing a meeting, don't compare it with itself."""
    return conn.execute(
        "SELECT id, title, start_at, end_at FROM meetings "
        "WHERE status = 'booked' AND start_at < ? AND end_at > ? AND id != ? "
        "AND (organizer_email = ? OR id IN (SELECT meeting_id FROM meeting_participants WHERE user_email = ?))",
        (_fmt(end), _fmt(start), skip_meeting_id, person.email, person.email),
    ).fetchone()


def _check_free(
    conn: sqlite3.Connection,
    people: list[User],
    start: datetime,
    end: datetime,
    skip_meeting_id: int = 0,
) -> None:
    """Raise BusyError if anyone attending already has a booked meeting at that time."""
    for person in people:
        clash = _busy_meeting(conn, person, start, end, skip_meeting_id)
        if clash:
            raise BusyError(
                f'{person.full_name} is already busy with #{clash["id"]} "{clash["title"]}" '
                f'({_parse(clash["start_at"]):%H:%M}-{_parse(clash["end_at"]):%H:%M}).'
            )


def _insert(
    conn: sqlite3.Connection,
    organizer: User,
    title: str,
    start: datetime,
    end: datetime,
    people: list[User],
) -> Meeting:
    """Save one meeting row plus one row per participant."""
    cursor = conn.execute(
        "INSERT INTO meetings (title, organizer_email, start_at, end_at) VALUES (?, ?, ?, ?)",
        (title, organizer.email, _fmt(start), _fmt(end)),
    )
    meeting_id = cursor.lastrowid
    conn.executemany(
        "INSERT INTO meeting_participants (meeting_id, user_email) VALUES (?, ?)",
        [(meeting_id, p.email) for p in people],
    )
    return Meeting(
        meeting_id,
        title,
        start,
        end,
        organizer,
        sorted(people, key=lambda p: p.full_name),
    )


def series_slots(
    first_start: datetime, minutes: int, buffer: int, count: int
) -> list[tuple[datetime, datetime]]:
    """Times for back-to-back meetings: 10:00-10:30, (10 min buffer), 10:40-11:10, ..."""
    slots, start = [], first_start
    for _ in range(count):
        end = start + timedelta(minutes=minutes)
        slots.append((start, end))
        start = end + timedelta(minutes=buffer)
    return slots


# ---------------- Meetings: create, change, cancel ----------------


def create_meeting(
    organizer: User, title: str, start: datetime, minutes: int, people: list[User]
) -> Meeting:
    """Save one new meeting. Raises CalendarError (or BusyError), and saves nothing, if a rule is broken."""
    title = _check_details(title, minutes)
    end = start + timedelta(minutes=minutes)
    _check_time_rules(start, end)
    people = [
        p for p in people if p.email != organizer.email
    ]  # the organizer isn't their own participant
    with open_db() as conn:
        _check_free(conn, [organizer] + people, start, end)
        return _insert(conn, organizer, title, start, end, people)


def create_series(
    organizer: User,
    base_title: str,
    first_start: datetime,
    minutes: int,
    buffer: int,
    people: list[User],
) -> list[Meeting]:
    """A SEPARATE meeting with each person, one after another, `buffer` minutes apart.
    All or nothing: every slot is checked first; if any slot fails, nothing is saved."""
    base_title = _check_details(base_title, minutes)
    if not 0 <= buffer <= 120:
        raise CalendarError(
            "The buffer between meetings must be between 0 and 120 minutes."
        )
    people = [p for p in people if p.email != organizer.email]
    if not people:
        raise CalendarError("Tell me who the separate meetings are with.")
    if len(people) > config.MAX_SERIES:
        raise CalendarError(
            f"I can book at most {config.MAX_SERIES} back-to-back meetings at once."
        )

    slots = series_slots(first_start, minutes, buffer, len(people))
    with open_db() as conn:
        for number, ((start, end), person) in enumerate(
            zip(slots, people), start=1
        ):  # 1. check every slot
            try:
                _check_time_rules(start, end)
                _check_free(conn, [organizer, person], start, end)
            except (
                CalendarError
            ) as exc:  # keep the same error type (BusyError stays BusyError)
                raise type(exc)(
                    f"Meeting {number} ({start:%H:%M}-{end:%H:%M} with {person.full_name}): {exc}"
                ) from None
        return [
            _insert(
                conn,
                organizer,
                f"{base_title} with {person.full_name}",
                start,
                end,
                [person],
            )  # 2. save
            for (start, end), person in zip(slots, people)
        ]


def update_meeting(
    organizer: User,
    meeting_id: int,
    title: str,
    start: datetime,
    minutes: int,
    add: list[User],
    remove: list[User],
) -> Meeting:
    """Change a meeting the user organizes: title, time, duration and/or participants."""
    title = _check_details(title, minutes)
    end = start + timedelta(minutes=minutes)
    with open_db() as conn:
        found = _load_meetings(
            conn,
            " WHERE m.id = ? AND m.status = 'booked' AND m.organizer_email = ?",
            (meeting_id, organizer.email),
        )
        if not found:
            raise CalendarError(f"You don't organize a booked meeting #{meeting_id}.")
        old = found[0]
        if (start, end) != (
            old.start,
            old.end,
        ):  # only check time rules if the time changes
            _check_time_rules(start, end)

        people = {p.email: p for p in old.participants}  # email -> User
        for person in remove:
            if person.email not in people:
                raise CalendarError(
                    f"{person.full_name} is not in meeting #{meeting_id}."
                )
            del people[person.email]
        for person in add:
            if person.email != organizer.email:
                people[person.email] = person

        _check_free(
            conn,
            [organizer] + list(people.values()),
            start,
            end,
            skip_meeting_id=meeting_id,
        )
        conn.execute(
            "UPDATE meetings SET title = ?, start_at = ?, end_at = ? WHERE id = ?",
            (title, _fmt(start), _fmt(end), meeting_id),
        )
        # Simplest way to update a list: remove the old participant rows, insert the new list
        conn.execute(
            "DELETE FROM meeting_participants WHERE meeting_id = ?", (meeting_id,)
        )
        conn.executemany(
            "INSERT INTO meeting_participants (meeting_id, user_email) VALUES (?, ?)",
            [(meeting_id, email) for email in people],
        )
    return Meeting(
        meeting_id,
        title,
        start,
        end,
        organizer,
        sorted(people.values(), key=lambda p: p.full_name),
    )


def cancel_meeting(organizer: User, meeting_id: int) -> Meeting:
    """Cancel a meeting the user organizes (the row is kept with status 'cancelled')."""
    with open_db() as conn:
        found = _load_meetings(
            conn,
            " WHERE m.id = ? AND m.status = 'booked' AND m.organizer_email = ?",
            (meeting_id, organizer.email),
        )
        if not found:
            raise CalendarError(f"You don't organize a booked meeting #{meeting_id}.")
        conn.execute(
            "UPDATE meetings SET status = 'cancelled' WHERE id = ?", (meeting_id,)
        )
    return found[0]
