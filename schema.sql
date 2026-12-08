-- schema.sql: the calendar's tables. Run ONCE. The app never creates tables.

-- Users: the people the calendar knows (master data). Email is the primary key.
CREATE TABLE IF NOT EXISTS users (
    email      TEXT PRIMARY KEY,          -- stored in lowercase
    full_name  TEXT NOT NULL
);

-- Meetings: one row per meeting. The organizer must be a registered user.
CREATE TABLE IF NOT EXISTS meetings (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    title            TEXT NOT NULL,
    organizer_email  TEXT NOT NULL REFERENCES users (email),
    start_at         TEXT NOT NULL,       -- 'YYYY-MM-DD HH:MM', e.g. '2026-12-07 15:00'
    end_at           TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'booked'
                     CHECK (status IN ('booked', 'cancelled'))
);

-- Participants: one row per person per meeting.
CREATE TABLE IF NOT EXISTS meeting_participants (
    meeting_id  INTEGER NOT NULL REFERENCES meetings (id),
    user_email  TEXT NOT NULL REFERENCES users (email),
    PRIMARY KEY (meeting_id, user_email)
);

-- The registered users
INSERT OR IGNORE INTO users (email, full_name) VALUES
    ('john.doe@example.com',     'John Doe'),
    ('sam.wilson@example.com',   'Sam Wilson'),
    ('priya.sharma@example.com', 'Priya Sharma'),
    ('arjun.mehta@example.com',  'Arjun Mehta'),
    ('neha.gupta@example.com',   'Neha Gupta');