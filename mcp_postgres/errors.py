"""Structured database error handling for MCP responses."""

from typing import Optional
import psycopg
from psycopg import OperationalError, ProgrammingError, IntegrityError


class DatabaseError(Exception):
    """Database error with MCP-compatible structured information.

    Attributes:
        message: Human-readable error message
        code: PostgreSQL SQLSTATE code (if available)
        recoverable: Whether the error might be resolved by retry
        suggestion: Actionable guidance for the user
    """

    def __init__(
        self,
        message: str,
        code: Optional[str] = None,
        recoverable: bool = False,
        suggestion: Optional[str] = None,
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.recoverable = recoverable
        self.suggestion = suggestion

    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        result = {
            "error": self.message,
            "recoverable": self.recoverable,
        }
        if self.code:
            result["code"] = self.code
        if self.suggestion:
            result["suggestion"] = self.suggestion
        return result


def handle_db_error(exc: psycopg.Error) -> DatabaseError:
    """Convert psycopg exceptions to structured DatabaseError.

    Maps common PostgreSQL error types to user-friendly messages
    with actionable suggestions.

    Args:
        exc: psycopg exception

    Returns:
        Structured DatabaseError with message, code, and suggestion
    """
    code = getattr(exc, 'sqlstate', None)

    if isinstance(exc, OperationalError):
        # Connection failures, timeouts, server unavailable
        return DatabaseError(
            message="Database connection failed",
            code=code,
            recoverable=True,
            suggestion="Check that PostgreSQL is running and credentials are correct "
                       "(POSTGRES_HOST, POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD)",
        )

    elif isinstance(exc, ProgrammingError):
        # SQL syntax errors, undefined tables/columns
        error_msg = str(exc).lower()
        if "relation" in error_msg and "does not exist" in error_msg:
            return DatabaseError(
                message="Table not found",
                code=code,
                recoverable=False,
                suggestion="Use pg_list_tables to see available tables, "
                           "or check the schema_name parameter",
            )
        elif "column" in error_msg and "does not exist" in error_msg:
            return DatabaseError(
                message="Column not found",
                code=code,
                recoverable=False,
                suggestion="Use pg_describe_table to see available columns",
            )
        else:
            return DatabaseError(
                message="SQL syntax or schema error",
                code=code,
                recoverable=False,
                suggestion="Check SQL syntax. For parameterized queries, use %s placeholders",
            )

    elif isinstance(exc, IntegrityError):
        # Constraint violations (unique, foreign key, check)
        error_msg = str(exc).lower()
        if "unique" in error_msg or "duplicate" in error_msg:
            return DatabaseError(
                message="Duplicate value violates unique constraint",
                code=code,
                recoverable=False,
                suggestion="A record with this value already exists. "
                           "Use UPDATE to modify or choose a different value",
            )
        elif "foreign key" in error_msg:
            return DatabaseError(
                message="Foreign key constraint violation",
                code=code,
                recoverable=False,
                suggestion="Referenced record does not exist or would orphan dependent records",
            )
        else:
            return DatabaseError(
                message="Data integrity constraint violated",
                code=code,
                recoverable=False,
                suggestion="Check that the data meets all table constraints",
            )

    else:
        # Unknown psycopg error
        return DatabaseError(
            message=f"Database error: {str(exc)}",
            code=code,
            recoverable=False,
        )


def format_error_response(exc: Exception) -> str:
    """Format any exception as JSON error response.

    For DatabaseError, returns structured format.
    For other exceptions, wraps in basic error structure.

    Args:
        exc: Any exception

    Returns:
        JSON string for MCP text response
    """
    import json

    if isinstance(exc, DatabaseError):
        return json.dumps(exc.to_dict(), indent=2)

    if isinstance(exc, psycopg.Error):
        db_error = handle_db_error(exc)
        return json.dumps(db_error.to_dict(), indent=2)

    # Generic exception
    return json.dumps({
        "error": str(exc),
        "recoverable": False,
    }, indent=2)
