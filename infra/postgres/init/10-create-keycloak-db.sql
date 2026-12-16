-- Runs only when the PostgreSQL volume is initialized for the first time.
-- The bootstrap POSTGRES_USER becomes the owner, so no password is embedded here.
CREATE DATABASE keycloak;

