"""
Editable Word version of the competitive intelligence report.

The PDF is the polished one-pager; this is the same content in a form a client
can edit before circulating it. It is deliberately plain -- headings, short
paragraphs and one table -- so it survives whatever house template the reader
pastes it into. It reads `analysis.matrix`, so call it after `generate_pdf`
(which builds the matrix), as `pipeline.render` does.
"""

from __future__ import annotations

import logging
from pathlib import Path

from config import FOOTER_LEFT, FOOTER_RIGHT, REPORT_TITLE
from models.schemas import NOT_DISCLOSED, UNKNOWN, CompetitiveAnalysis

logger = logging.getLogger(__name__)


def _cell(value: str) -> str:
    value = " ".join(str(value or "").split())
    if value == UNKNOWN:
        return "—"
    if value == NOT_DISCLOSED:
        return "n/d"
    return value


def generate_docx(analysis: CompetitiveAnalysis, output_path: str | Path) -> Path:
    """Write the report as a .docx file and return its path."""
    from docx import Document
    from docx.shared import Pt

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10)

    profile = analysis.profile
    doc.add_heading(f"{REPORT_TITLE}: {profile.display_name()}", level=0)
    meta = " · ".join(
        v for v in (
            profile.sector.display(""),
            profile.subsector.display(""),
            profile.funding_stage.display(profile.current_round.display("")),
        ) if v
    )
    if meta:
        doc.add_paragraph(meta)

    score = analysis.score
    doc.add_heading("Differentiation score", level=1)
    doc.add_paragraph(
        f"{score.total}/100 — {score.band} (confidence {score.confidence:.0%})"
    )
    if analysis.assessment or score.explanation:
        doc.add_paragraph(analysis.assessment or score.explanation)

    pos = analysis.positioning
    doc.add_heading("Recommended positioning", level=1)
    doc.add_paragraph(pos.recommended or "Not established.")
    if pos.competitive_narrative:
        doc.add_paragraph(pos.competitive_narrative)
    for title, items in (
        ("Proof points required", pos.proof_points_required),
        ("Claims to avoid", pos.claims_to_avoid),
    ):
        if items:
            doc.add_heading(title, level=2)
            for item in items:
                doc.add_paragraph(item, style="List Bullet")

    rows = analysis.matrix.rows
    if rows:
        doc.add_heading("Competitive matrix", level=1)
        headers = ["Company", "Detail", "Customer", "Product / approach", "Pricing",
                   "Traction", "Distribution", "Primary advantage", "Threat"]
        table = doc.add_table(rows=1, cols=len(headers))
        table.style = "Light Grid Accent 1"
        for i, h in enumerate(headers):
            table.rows[0].cells[i].text = h
        for r in rows:
            cells = table.add_row().cells
            values = [r.company, r.detail, r.customer, r.product, r.pricing,
                      r.traction, r.distribution, r.advantage, r.threat]
            for i, v in enumerate(values):
                cells[i].text = _cell(v)
        if analysis.matrix.note:
            doc.add_paragraph(analysis.matrix.note)

    if analysis.whitespace:
        doc.add_heading("Whitespace", level=1)
        for w in analysis.whitespace:
            p = doc.add_paragraph(style="List Bullet")
            p.add_run(w.opportunity).bold = True
            p.add_run(f" ({w.difficulty} difficulty). {w.investor_relevance}")
            if w.evidence:
                p.add_run(f" Evidence: {w.evidence}")

    if analysis.concerns:
        doc.add_heading("Investor watchlist", level=1)
        for c in analysis.concerns:
            p = doc.add_paragraph(style="List Bullet")
            p.add_run(f"{c.concern} [{c.severity}]").bold = True
            doc.add_paragraph(f"Risk: {c.current_risk}")
            doc.add_paragraph(f"Ask: {c.diligence_question}")
            doc.add_paragraph(f"Needs: {c.evidence_needed}")

    footer = doc.sections[0].footer.paragraphs[0]
    footer.text = f"{FOOTER_LEFT} · {FOOTER_RIGHT}"

    doc.save(str(output_path))
    logger.info("Word report written to %s", output_path)
    return output_path
