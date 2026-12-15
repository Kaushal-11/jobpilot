from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.deps import SessionDep
from app.config import get_settings

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    db: Literal["ok", "error"]


@router.get("/health")
def health(session: SessionDep) -> HealthResponse:
    try:
        session.exec(text("SELECT 1"))  # type: ignore[call-overload]
        db_ok = True
    except SQLAlchemyError:
        db_ok = False
    return HealthResponse(
        status="ok" if db_ok else "degraded",
        version=get_settings().version,
        db="ok" if db_ok else "error",
    )
