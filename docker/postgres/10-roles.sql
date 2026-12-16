-- Local Compose logins. Neither owns the database or has administrative privileges.
CREATE ROLE inventory_app LOGIN PASSWORD 'local-app';
CREATE ROLE inventory_worker LOGIN PASSWORD 'local-worker';
