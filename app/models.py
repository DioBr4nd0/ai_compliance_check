from __future__ import annotations

from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field


class JobStatus(str, Enum):
    QUEUED = "queued"
    SCRAPING_POLICY = "scraping_policy"
    SCRAPING_TARGET = "scraping_target"
    ANALYZING = "analyzing"
    COMPLETED = "completed"
    FAILED = "failed"


class Severity(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


# ── Request ──────────────────────────────────────────────────────────────────

class ComplianceCheckRequest(BaseModel):
    """Both URLs are required — both get scraped fresh every time."""
    policy_url: str = Field(
        ...,
        description="URL of the compliance policy page to scrape",
        examples=["https://stripe.com/docs/treasury/marketing-treasury"],
    )
    target_url: str = Field(
        ...,
        description="URL of the webpage to check against the policy",
        examples=["https://mercury.com"],
    )


# ── Response pieces ──────────────────────────────────────────────────────────

class Finding(BaseModel):
    rule_violated: str
    severity: Severity
    text_snippet: str = Field(description="Exact text from the target page")
    explanation: str = Field(description="Why this violates the policy")
    suggestion: str = Field(description="How to fix it")


class ComplianceResult(BaseModel):
    job_id: str
    status: JobStatus
    policy_url: str
    target_url: str
    policy_content_length: Optional[int] = None
    target_content_length: Optional[int] = None
    findings: List[Finding] = Field(default_factory=list)
    summary: Optional[str] = None
    created_at: str
    completed_at: Optional[str] = None
    error: Optional[str] = None


class JobAccepted(BaseModel):
    job_id: str
    status: JobStatus
    message: str = "Job queued — poll GET /api/v1/check/{job_id} for results"


class HealthResponse(BaseModel):
    status: str
    queue: str
    ollama: str