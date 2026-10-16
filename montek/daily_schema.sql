CREATE TABLE IF NOT EXISTS daily_templates (
 id INTEGER PRIMARY KEY,
 title TEXT NOT NULL CHECK(length(trim(title)) BETWEEN 1 AND 300),
 assigned_user_id INTEGER REFERENCES users(id),
 created_by INTEGER REFERENCES users(id),
 active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
 weekday_mask INTEGER NOT NULL DEFAULT 127 CHECK(weekday_mask BETWEEN 1 AND 127),
 created_at TEXT NOT NULL,
 updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS daily_completions (
 template_id INTEGER NOT NULL REFERENCES daily_templates(id) ON DELETE CASCADE,
 work_date TEXT NOT NULL,
 done_by INTEGER REFERENCES users(id),
 completed_at TEXT NOT NULL,
 PRIMARY KEY (template_id,work_date)
);
CREATE INDEX IF NOT EXISTS idx_daily_assigned ON daily_templates(active,assigned_user_id);
CREATE INDEX IF NOT EXISTS idx_daily_completed_date ON daily_completions(work_date);
CREATE TABLE IF NOT EXISTS daily_assignees (
 template_id INTEGER NOT NULL REFERENCES daily_templates(id) ON DELETE CASCADE,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 PRIMARY KEY(template_id,user_id)
);
CREATE INDEX IF NOT EXISTS daily_assignees_user ON daily_assignees(user_id,template_id);
