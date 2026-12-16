# Database migrations

Alembic owns the production-like PostgreSQL schema history. The lightweight
SQLite development path uses the same SQLAlchemy metadata and migrations for
contract checks. Run `alembic upgrade head` before starting services; creating
tables implicitly is retained only for isolated tests and the zero-Docker demo.
