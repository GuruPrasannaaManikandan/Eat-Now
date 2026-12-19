import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.core.errors import AppError
from app.routes import cart, orders, staff

logger = logging.getLogger("campuseats")

app = FastAPI(
    title="CampusEats - Cart & Order Management",
    version="1.0.0",
    description="Cart, checkout, orders and order lifecycle. Money is in integer paise (INR).",
)
app.include_router(cart.router)
app.include_router(orders.router)
app.include_router(staff.router)


def _error(status: int, code: str, message: str, details=None) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message, "details": details}})


@app.exception_handler(AppError)
async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
    return _error(exc.status_code, exc.code, exc.message, exc.details)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    details = [{"field": ".".join(str(p) for p in e["loc"]), "message": e["msg"]} for e in exc.errors()]
    return _error(422, "VALIDATION_ERROR", "The request is invalid.", details)


@app.exception_handler(SQLAlchemyError)
async def handle_db_error(_: Request, exc: SQLAlchemyError) -> JSONResponse:
    logger.exception("Database error", exc_info=exc)  # full detail only in server logs
    return _error(503, "DATABASE_ERROR", "A database error occurred. Please try again.")


@app.exception_handler(Exception)
async def handle_unexpected(_: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error", exc_info=exc)
    return _error(500, "INTERNAL_ERROR", "Something went wrong.")


@app.get("/health", tags=["Health"])
def health() -> dict[str, str]:
    return {"status": "ok"}
