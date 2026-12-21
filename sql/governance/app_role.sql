-- Run once by a database administrator, after the migrations, in the application's schema.
-- The application then connects as a login that is a member of publisher_app and owns nothing.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'publisher_app') THEN
        CREATE ROLE publisher_app NOLOGIN;
    END IF;
    EXECUTE format('GRANT USAGE ON SCHEMA %I TO publisher_app', current_schema());
END $$;
GRANT SELECT, INSERT, UPDATE ON datasets, versions TO publisher_app;
GRANT SELECT, INSERT ON audit_events TO publisher_app;
