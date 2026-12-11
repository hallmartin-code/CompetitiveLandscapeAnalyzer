"""
Background analysis jobs.

A full analysis takes minutes. Running it inside the Streamlit script thread
ties it to the browser tab: close the tab and the run is abandoned. Here each
run is a thread in the server process, recorded in a module-level registry, so

  * the page only polls for progress and can be closed and reopened (the job
    id travels in the URL), and
  * in "email" mode the run goes all the way to a delivered report with no
    one watching.

Nothing here imports Streamlit, so the job logic is testable on its own.
The registry is per process and in memory: a redeploy drops running jobs,
which is acceptable for a tool whose output is also emailed.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, Optional

from config import Settings
from models.schemas import CompetitiveAnalysis, Consent, UserInputs

logger = logging.getLogger(__name__)

#: "review": stop after research so the analyst can confirm competitors.
#: "email": run everything, render, and email the result.
MODES = ("review", "email")

#: Jobs older than this are dropped from the registry.
_RETENTION_SECONDS = 24 * 3600


@dataclass
class Job:
    id: str
    mode: str
    status: str = "running"          # running | done | failed
    step: int = 0
    total: int = 10
    label: str = "Starting…"
    analysis: Optional[CompetitiveAnalysis] = None
    pdf_path: Optional[Path] = None
    json_path: Optional[Path] = None
    docx_path: Optional[Path] = None
    delivery: Optional[tuple] = None
    error: Optional[str] = None
    created: float = field(default_factory=time.time)
    settings: Optional[Settings] = None

    @property
    def finished(self) -> bool:
        return self.status in {"done", "failed"}


_JOBS: Dict[str, Job] = {}
_LOCK = threading.Lock()


def get(job_id: Optional[str]) -> Optional[Job]:
    if not job_id:
        return None
    with _LOCK:
        return _JOBS.get(job_id)


def _prune() -> None:
    cutoff = time.time() - _RETENTION_SECONDS
    with _LOCK:
        for key in [k for k, j in _JOBS.items() if j.created < cutoff and j.finished]:
            _JOBS.pop(key, None)


def start(
    mode: str,
    deck_path: Path,
    user: UserInputs,
    consent: Consent,
    supporting_paths: Iterable[Path],
    settings: Settings,
    delivery_settings: Optional[Settings] = None,
    background: bool = True,
) -> Job:
    """Register a job and run it. Returns immediately when `background`."""
    if mode not in MODES:
        raise ValueError(f"unknown job mode: {mode}")
    _prune()
    job = Job(id=uuid.uuid4().hex[:16], mode=mode, settings=settings)
    with _LOCK:
        _JOBS[job.id] = job

    args = (job, deck_path, user, consent, list(supporting_paths), settings,
            delivery_settings or settings)
    if background:
        threading.Thread(target=_run, args=args, name=f"ci-job-{job.id}", daemon=True).start()
    else:
        _run(*args)
    return job


def _run(
    job: Job,
    deck_path: Path,
    user: UserInputs,
    consent: Consent,
    supporting_paths: list,
    settings: Settings,
    delivery_settings: Settings,
) -> None:
    from pipeline import analyse, deliver, render, render_docx

    def progress(i: int, n: int, label: str) -> None:
        job.step, job.label = i, label
        # In review mode the run stops after step 4 of 10.
        job.total = 4 if job.mode == "review" else n

    try:
        analysis = analyse(
            deck_path,
            user=user,
            consent=consent,
            supporting_paths=supporting_paths,
            settings=settings,
            progress=progress,
            through="research" if job.mode == "review" else "all",
        )
        job.analysis = analysis

        if job.mode == "email":
            if not analysis.competitors and analysis.diagnostics.errors:
                job.error = "; ".join(analysis.diagnostics.errors)
                job.status = "failed"
                return
            job.label = "Rendering the report"
            job.pdf_path, job.json_path = render(analysis, settings=settings)
            job.docx_path = render_docx(analysis, job.pdf_path)
            job.label = "Emailing the report"
            job.delivery = deliver(
                analysis, job.pdf_path, job.json_path, delivery_settings,
                docx_path=job.docx_path,
            )
        job.status = "done"
    except Exception as exc:  # the thread must record failure, not vanish
        logger.exception("Analysis job %s failed", job.id)
        job.error = f"{exc.__class__.__name__}: {exc}"
        job.status = "failed"
