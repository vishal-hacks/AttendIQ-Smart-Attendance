CREATE DATABASE IF NOT EXISTS attendance CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
-- Development credentials only: change before deployment.
CREATE USER IF NOT EXISTS 'attendance'@'localhost' IDENTIFIED BY 'change-me';
GRANT CREATE, SELECT, INSERT, UPDATE, DELETE, REFERENCES, INDEX ON attendance.* TO 'attendance'@'localhost';
-- The application initializes its tables on startup.
