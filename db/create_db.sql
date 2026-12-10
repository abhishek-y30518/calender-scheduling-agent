-- create_db.sql - creates the calendar database and loads the registered users.
--
-- Run it with SQLite's own command-line tool:   sqlite3 calendar.db < create_db.sql
-- (Or with Python:  python tools.py  - it creates exactly the same thing.)
--
-- Safe to run again: tables are only created if missing, and users only added if missing.
-- It never deletes a meeting. test_tools.py checks that this file and tools.py stay the same.

BEGIN TRANSACTION;  -- everything below is saved together, or not at all

-- The registered users: the only people who can organize or attend a meeting.
CREATE TABLE IF NOT EXISTS users (
    email      TEXT PRIMARY KEY,     -- e.g. 'sam.wilson@example.com'
    full_name  TEXT NOT NULL         -- e.g. 'Sam Wilson'
);

-- One row per meeting.
CREATE TABLE IF NOT EXISTS meetings (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    title            TEXT NOT NULL,
    organizer_email  TEXT NOT NULL,  -- the users.email of the person who booked it
    start_at         TEXT NOT NULL,  -- 'YYYY-MM-DD HH:MM', e.g. '2026-12-08 15:00'
    end_at           TEXT NOT NULL   -- same format
);

-- One row per person attending a meeting (the organizer is not listed here).
CREATE TABLE IF NOT EXISTS meeting_participants (
    meeting_id  INTEGER NOT NULL,    -- a meetings.id
    user_email  TEXT NOT NULL,       -- a users.email (the organizer is not listed here)
    PRIMARY KEY (meeting_id, user_email)
);

-- Load the users. "OR IGNORE" skips anyone who is already there.
INSERT OR IGNORE INTO users (email, full_name) VALUES
    ('john.doe@example.com',     'John Doe'),
    ('sam.wilson@example.com',   'Sam Wilson'),
    ('priya.sharma@example.com', 'Priya Sharma'),
    ('arjun.mehta@example.com',  'Arjun Mehta'),
    ('neha.gupta@example.com',   'Neha Gupta');

COMMIT;
