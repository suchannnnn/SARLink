-- Optional: a read-only account for teammates who only need to look at data
-- (connect through:  ssh -L 3306:127.0.0.1:3306 user@sarlink-host )
CREATE USER IF NOT EXISTS 'sarlink_ro'@'localhost' IDENTIFIED BY 'change-me';
GRANT SELECT ON sarlink.* TO 'sarlink_ro'@'localhost';
-- Duplicate test evidence (report 6.5): should return 1 row per messageId
-- SELECT message_id, COUNT(*) FROM location_events GROUP BY message_id HAVING COUNT(*) > 1;
