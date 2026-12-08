"""LLM-callable calendar tools. All persistence and calendar rules stay in calendar_db."""

from datetime import date, datetime, time
from typing import Any

from langchain_core.tools import tool

import calendar_db as cal
import calendar_queries as queries


def _people(user: cal.User, names: list[str] | None) -> list[cal.User]:
    people = []
    for name in names or []:
        person = queries.find_user(name)
        if person is None:
            raise cal.CalendarError(f"'{name}' is not a registered user.")
        if person.email != user.email and person not in people:
            people.append(person)
    return people


def _meeting(user: cal.User, reference: str) -> cal.Meeting:
    matches = queries.find_meetings(user, reference)
    if not matches:
        raise cal.CalendarError(
            f"No upcoming meeting you organize matches '{reference}'."
        )
    if len(matches) > 1:
        options = "\n".join(meeting.describe() for meeting in matches)
        raise cal.CalendarError(
            f"Several meetings match. Ask which meeting to use:\n{options}"
        )
    return matches[0]


def _stage(
    pending_actions: list[dict[str, Any]], payload: dict[str, Any], preview: str
) -> str:
    if pending_actions:
        raise cal.CalendarError("Approve or reject the already pending action first.")
    pending_actions.append({**payload, "preview": preview})
    return f"{preview}\nNo changes have been made. Review and approve this action in the app."


def get_calendar_tools(user: cal.User, pending_actions: list[dict[str, Any]]):
    """Build tools scoped to the current registered user."""

    @tool
    def lookup_user(name: str) -> str:
        """Check whether a person is registered by full name or email."""
        person = queries.find_user(name)
        if person is None:
            return f"'{name}' is not a registered calendar user."
        return f"Registered user: {person.full_name} ({person.email})."

    @tool
    def list_meetings(
        day: date | None = None,
        number_of_days: int = 1,
        all_upcoming: bool = False,
    ) -> str:
        """List this user's meetings for a day or date range, or all upcoming meetings."""
        if all_upcoming:
            meetings = queries.upcoming_meetings(user)
            return "\n".join(m.describe() for m in meetings) or "No upcoming meetings."
        first, last, meetings = queries.list_meetings(
            user, (day or cal.now_local().date()).isoformat(), number_of_days
        )
        heading = f"Meetings from {first:%A %d %B %Y} through {last:%A %d %B %Y}:"
        return (
            heading
            + "\n"
            + ("\n".join(m.describe() for m in meetings) or "No meetings.")
        )

    @tool
    def find_free_time(
        day: date,
        duration_minutes: int = 30,
        people: list[str] | None = None,
    ) -> str:
        """Find working-hour windows when the current user and named registered users are free."""
        attendees = [user] + _people(user, people)
        windows = queries.free_windows(attendees, day, duration_minutes)
        if not windows:
            return f"No free slot of {duration_minutes} minutes on {day:%A %d %B %Y}."
        return "\n".join(f"{start:%H:%M}-{end:%H:%M}" for start, end in windows)

    @tool
    def prepare_booking(
        title: str,
        day: date,
        start_time: time,
        duration_minutes: int,
        people: list[str] | None = None,
        separate_meetings: bool = False,
        buffer_minutes: int = 0,
    ) -> str:
        """Prepare a booking preview. This tool never validates business rules or writes to the calendar."""
        start = datetime.combine(day, start_time)
        people_list = people or []
        title_for_preview = (
            f"{title} ({len(people_list)} separate meetings)"
            if separate_meetings
            else title
        )
        preview = (
            f"Book '{title_for_preview}' on {day:%A %d %B %Y} at {start:%H:%M} "
            f"for {duration_minutes} minutes with "
            f"{', '.join(people_list) or 'no participants'}?"
        )
        return _stage(
            pending_actions,
            {
                "action": "book",
                "title": title,
                "day": day.isoformat(),
                "start_time": start_time.isoformat(),
                "duration_minutes": duration_minutes,
                "people": people_list,
                "separate_meetings": separate_meetings,
                "buffer_minutes": buffer_minutes,
            },
            preview,
        )

    @tool
    def prepare_update(
        meeting_reference: str,
        title: str | None = None,
        day: date | None = None,
        start_time: time | None = None,
        duration_minutes: int | None = None,
        add_people: list[str] | None = None,
        remove_people: list[str] | None = None,
    ) -> str:
        """Prepare an update preview. This tool never validates business rules or writes to the calendar."""
        meeting = _meeting(user, meeting_reference)
        day = day or meeting.start.date()
        start = datetime.combine(day, start_time or meeting.start.time())
        minutes = duration_minutes or meeting.minutes
        updated_title = title or meeting.title
        additions = add_people or []
        removals = remove_people or []
        removed_names = {name.casefold() for name in removals}
        participant_names = [
            person.full_name
            for person in meeting.participants
            if person.full_name.casefold() not in removed_names
        ]
        known_names = {name.casefold() for name in participant_names}
        participant_names.extend(
            name for name in additions if name.casefold() not in known_names
        )
        preview = (
            f"Current: {meeting.describe()}\n"
            f"Proposed: '{updated_title}' on {start:%A %d %B %Y} at {start:%H:%M} "
            f"for {minutes} minutes; participants: "
            f"{', '.join(participant_names) or 'none'}?"
        )
        return _stage(
            pending_actions,
            {
                "action": "update",
                "meeting_id": meeting.id,
                "title": title,
                "day": day.isoformat() if day else None,
                "start_time": start_time.isoformat() if start_time else None,
                "duration_minutes": duration_minutes,
                "add_people": additions,
                "remove_people": removals,
            },
            preview,
        )

    @tool
    def prepare_cancellation(meeting_reference: str) -> str:
        """Prepare a cancellation preview. This tool never writes to the calendar."""
        meeting = _meeting(user, meeting_reference)
        return _stage(
            pending_actions,
            {"action": "cancel", "meeting_id": meeting.id},
            f"Cancel {meeting.describe()}?",
        )

    return [
        lookup_user,
        list_meetings,
        find_free_time,
        prepare_booking,
        prepare_update,
        prepare_cancellation,
    ]


def execute_prepared_action(user: cal.User, action: dict[str, Any]) -> str:
    """Execute a staged action after an explicit human approval in the app."""
    if action["action"] == "book":
        people = _people(user, action["people"])
        start = datetime.combine(
            date.fromisoformat(action["day"]), time.fromisoformat(action["start_time"])
        )
        if action["separate_meetings"]:
            meetings = cal.create_series(
                user,
                action["title"],
                start,
                action["duration_minutes"],
                action["buffer_minutes"],
                people,
            )
            return "Booked:\n" + "\n".join(meeting.describe() for meeting in meetings)
        meeting = cal.create_meeting(
            user, action["title"], start, action["duration_minutes"], people
        )
        return f"Booked {meeting.describe()}."

    meeting = _meeting(user, f"#{action['meeting_id']}")
    if action["action"] == "cancel":
        return f"Cancelled {cal.cancel_meeting(user, meeting.id).describe()}."
    if action["action"] == "update":
        day = (
            date.fromisoformat(action["day"]) if action["day"] else meeting.start.date()
        )
        start_time = (
            time.fromisoformat(action["start_time"])
            if action["start_time"]
            else meeting.start.time()
        )
        start = datetime.combine(day, start_time)
        minutes = action["duration_minutes"] or meeting.minutes
        updated = cal.update_meeting(
            user,
            meeting.id,
            action["title"] or meeting.title,
            start,
            minutes,
            _people(user, action["add_people"]),
            _people(user, action["remove_people"]),
        )
        return f"Updated {updated.describe()}."
    raise cal.CalendarError("That staged calendar action is not supported.")
