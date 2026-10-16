CREATE TABLE IF NOT EXISTS team_messages (
 id INTEGER PRIMARY KEY,
 sender_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
 sender_name TEXT NOT NULL,
 body TEXT NOT NULL CHECK(length(trim(body)) BETWEEN 1 AND 4000),
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS team_message_recipients (
 message_id INTEGER NOT NULL REFERENCES team_messages(id) ON DELETE CASCADE,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 read_at TEXT NOT NULL DEFAULT '',
 PRIMARY KEY(message_id,user_id)
);
CREATE INDEX IF NOT EXISTS team_message_inbox ON team_message_recipients(user_id,read_at,message_id);
