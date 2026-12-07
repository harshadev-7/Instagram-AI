"""End-to-End Integration Package for Instagram AI Pipeline.

This package coordinates the complete workflow from Content Research
through Source Manager, AI Orchestrator, Video Editor, Quality Validation,
Human Approval, to Final MP4 Output.
"""

from .models import (
    IntegrationWorkflow,
    IntegrationState,
    IntegrationResult,
    PipelineStage,
    WorkflowStatus,
    QualityResult,
)
from .config import (
    IntegrationConfig,
    FFmpegPaths,
    DatabasePaths,
    TimeoutConfig,
    QualityCriteria,
)
from .quality_check import QualityChecker
from .service_registry import ServiceRegistry, ServiceStatus
from .pipeline import EndToEndPipeline, PipelineExecutor

__all__ = [
    # Models
    "IntegrationWorkflow",
    "IntegrationState",
    "IntegrationResult",
    "PipelineStage",
    "WorkflowStatus",
    # Config
    "IntegrationConfig",
    "FFmpegPaths",
    "DatabasePaths",
    "TimeoutConfig",
    # Quality Check
    "QualityChecker",
    "QualityResult",
    "QualityCriteria",
    # Service Registry
    "ServiceRegistry",
    "ServiceStatus",
    # Pipeline
    "EndToEndPipeline",
    "PipelineExecutor",
]