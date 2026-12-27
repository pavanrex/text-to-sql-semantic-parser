from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from app.api import build_router
from app.config import Settings
from app.errors import ApplicationError, InternalError, InvalidRequest
from app.models import ErrorDetail, ErrorResponse
from app.observability import RequestMetrics


def _error(request: Request, status: int, code: str, message: str) -> JSONResponse:
    metrics = request.state.metrics
    metrics.error_code = code
    body = ErrorResponse(error=ErrorDetail(code=code, message=message, request_id=metrics.request_id))
    return JSONResponse(status_code=status, content=body.model_dump())


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    application = FastAPI(
        title="Text-to-SQL Semantic Parser",
        description=(
            "Local analytical queries over an approved SQLite schema. "
            "Every application response carries an X-Request-ID header."
        ),
    )
    application.include_router(build_router(settings))
    # Starlette's built-in documentation routes do not set scope["route"].
    docs_paths = {
        application.openapi_url, application.docs_url, application.redoc_url,
        application.swagger_ui_oauth2_redirect_url,
    }

    @application.exception_handler(ApplicationError)
    async def application_error(request: Request, exc: ApplicationError):
        return _error(request, exc.status, exc.code, exc.message)

    @application.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        return _error(request, InvalidRequest.status, InvalidRequest.code, InvalidRequest.message)

    @application.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        code, message = {
            404: ("not_found", "The requested route does not exist."),
            405: ("method_not_allowed", "This HTTP method is not allowed."),
        }.get(exc.status_code, ("invalid_request", "The request could not be processed."))
        response = _error(request, exc.status_code, code, message)
        if exc.headers and "Allow" in exc.headers:
            response.headers["Allow"] = exc.headers["Allow"]
        return response

    @application.middleware("http")
    async def observe(request: Request, call_next):
        metrics = request.state.metrics = RequestMetrics()
        try:
            response = await call_next(request)
        except Exception:
            # Never pass raw provider errors or framework tracebacks into responses or logs.
            response = _error(request, InternalError.status, InternalError.code, InternalError.message)
        response.headers["X-Request-ID"] = metrics.request_id
        path = request.scope["path"]
        route = getattr(request.scope.get("route"), "path", None)
        if not route:
            route = path if path in docs_paths else "<unmatched>"
        metrics.log(settings, request.method, route, response.status_code)
        return response

    # Outermost so even an unexpected exception receives the configured CORS headers.
    application.add_middleware(
        CORSMiddleware, allow_origins=list(settings.cors_origins), allow_credentials=True,
        allow_methods=["GET", "POST"], allow_headers=["Content-Type"],
        expose_headers=["X-Request-ID"],
    )
    return application


app = create_app()
