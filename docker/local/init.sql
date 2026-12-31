-- CREATEDB lets pytest-django create and remove its isolated test database.
CREATE ROLE club_local LOGIN CREATEDB;
ALTER DATABASE club_local OWNER TO club_local;
