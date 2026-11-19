# Changelog

All notable changes are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versioning follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [Unreleased]

### Added
- Phase 1: repository scaffold, FastAPI `/health` endpoint, docker-compose
  with PostgreSQL + pgvector, baseline CI (ruff + pytest), project layout.
- Phase 2: 15-table data model (SQLAlchemy 2.0), DB session factory,
  Alembic migration setup, initial schema migration with pgvector extension,
  insert-and-read test across all 15 tables, db published on host port 5433
  to avoid conflict with native Windows PostgreSQL.