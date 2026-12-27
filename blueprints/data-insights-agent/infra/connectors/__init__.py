"""Pluggable enterprise SQL & cloud document connectors for Data Insights Agent."""

from infra.connectors.sql_engines import (
    SUPPORTED_SQL_ENGINES,
    BigQueryAdapter,
    ExternalSQLAdapter,
    MSSQLAdapter,
    MySQLAdapter,
    PostgresSQLAdapter,
    SnowflakeAdapter,
    build_external_sql_adapter,
    detect_external_sql_engine,
    dialect_prompt_rule_for_engine,
)

__all__ = [
    "SUPPORTED_SQL_ENGINES",
    "ExternalSQLAdapter",
    "PostgresSQLAdapter",
    "MySQLAdapter",
    "MSSQLAdapter",
    "BigQueryAdapter",
    "SnowflakeAdapter",
    "detect_external_sql_engine",
    "build_external_sql_adapter",
    "dialect_prompt_rule_for_engine",
]
