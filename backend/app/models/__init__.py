"""SQLAlchemy models for LLM Observatory."""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy models."""

    pass


from app.models.alerts import AlertEvent, AlertRule  # noqa: E402
from app.models.datasets import Dataset, DatasetItem  # noqa: E402
from app.models.evaluation import Evaluation  # noqa: E402
from app.models.ingestion import IngestionReceipt  # noqa: E402
from app.models.runs import DatasetRun, RunResult  # noqa: E402
from app.models.sender import SenderReport  # noqa: E402
from app.models.settings import ProjectConfig, ProjectSetting  # noqa: E402
from app.models.trace import Span, Trace, TraceCorrelation  # noqa: E402
from app.models.vcs import VcsEvent  # noqa: E402

__all__ = [
    "Base",
    "Trace",
    "TraceCorrelation",
    "SenderReport",
    "Span",
    "Evaluation",
    "IngestionReceipt",
    "AlertRule",
    "AlertEvent",
    "Dataset",
    "DatasetItem",
    "DatasetRun",
    "RunResult",
    "ProjectSetting",
    "ProjectConfig",
    "VcsEvent",
]
