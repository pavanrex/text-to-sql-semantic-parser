"""Only these fixed messages and codes are returned at the API boundary."""


class ApplicationError(Exception):
    status = 500
    code = "internal_error"
    message = "An unexpected application error occurred."

    def __init__(self):
        super().__init__(self.message)


class QueryError(ApplicationError):
    """Common base for SQL and database errors."""

    status = 400
    code = "sql_execution_error"
    message = "The query could not be executed."


class InvalidSQL(QueryError):
    status = 422
    code = "invalid_sql"
    message = "Expected one valid SQLite query using available columns."


class UnauthorizedSQL(QueryError):
    status = 403
    code = "unauthorized_sql"
    message = "The query requests an operation or data outside the allowed policy."


class SQLExecutionError(QueryError):
    pass


class QueryDeadlineExceeded(QueryError):
    status = 504
    code = "sql_deadline_exceeded"
    message = "The query exceeded its execution deadline."


class DatabaseConfigurationError(QueryError):
    status = 503
    code = "database_configuration_error"
    message = "The configured database or query settings are unavailable."


class QueryLimitExceeded(QueryError):
    status = 413
    code = "sql_limit_exceeded"
    message = "The query or a result exceeds a configured size or complexity limit."


class InvalidRequest(ApplicationError):
    status = 422
    code = "invalid_request"
    message = "Provide a non-empty query string within the documented length limit."


class ProviderError(ApplicationError):
    status = 502
    code = "provider_http_error"
    message = "The model provider returned an unsuccessful response."


class ProviderUnavailable(ProviderError):
    status = 503
    code = "provider_unavailable"
    message = "The model provider is unavailable."


class ModelUnavailable(ProviderError):
    status = 503
    code = "model_unavailable"
    message = "The configured model is unavailable."


class ProviderTimeout(ProviderError):
    status = 504
    code = "provider_timeout"
    message = "The model provider timed out."


class InvalidProviderResponse(ProviderError):
    code = "invalid_provider_response"
    message = "The model provider returned an invalid response."


class GenerationBusy(ApplicationError):
    status = 429
    code = "generation_busy"
    message = "All model generation slots are busy. Try again later."


class NotReady(ApplicationError):
    status = 503
    code = "not_ready"
    message = "One or more required dependencies are unavailable."


class InternalError(ApplicationError):
    pass


class RepairableSQL(InvalidSQL):
    """A narrow generation mistake with a fixed, non-sensitive repair hint."""

    hint = "Invalid SQLite syntax. Check the SELECT list and clause order."


class InvalidColumn(RepairableSQL):
    hint = "Unknown or ambiguous column. Check column names, table aliases and join keys."


class InvalidModelOutput(ProviderError):
    code = "invalid_model_output"
    message = "The model did not return a valid structured answer."


class ClarificationRequired(ApplicationError):
    status = 422
    code = "clarification_required"
    questions = {
        "metric": "Which measure should determine the ranking, for example order count or delivered value?",
        "status_scope": "Should the total include all order statuses or only delivered orders?",
        "period": "Which date range should the query cover?",
        "target": "Which records and fields should the query return?",
    }
    message = questions["metric"]

    def __init__(self, reason: str):
        self.message = self.questions[reason]
        super().__init__()


class UnsupportedRequest(ApplicationError):
    status = 422
    code = "unsupported"
    explanations = {
        "read_only": "Only read-only questions are supported. Data cannot be changed.",
        "missing_data": "The approved schema does not contain the information needed to answer this question.",
        "out_of_scope": "Ask an analytical question about the available database tables.",
    }
    message = explanations["missing_data"]

    def __init__(self, reason: str):
        self.message = self.explanations[reason]
        super().__init__()
