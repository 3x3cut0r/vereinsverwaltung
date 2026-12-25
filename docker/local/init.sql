-- CREATEDB lets pytest-django create and remove its isolated test database.
CREATE ROLE tsv_local LOGIN CREATEDB;
ALTER DATABASE tsv_local OWNER TO tsv_local;
