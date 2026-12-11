"""Regression tests for the December 2026 review fixes."""

from __future__ import annotations

from pathlib import Path

from analysis.investor_risks import cite_absence
from models.schemas import (
    Competitor,
    Consent,
    Evidence,
    MatrixRow,
    CompetitiveMatrix,
    SourceType,
)
from research.competitor_discovery import split_name, verify_deck_mentions

ROOT = Path(__file__).resolve().parent.parent


# -- 1. one name, describing competitive analysis -------------------------------


def test_interface_names_the_competitive_analysis():
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'page_title="Competitive Landscape Analyzer' in source
    assert "Investor One" not in source
    assert "single-page investor PDF" not in source
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert readme.startswith("# Competitive Landscape Analyzer")


# -- 3. "named in deck" only when the deck names it -----------------------------


def _competitor(name: str) -> Competitor:
    return Competitor(
        name=name, named_in_deck=True,
        sources=[Evidence(source_type=SourceType.PITCH_DECK, locator="Page 8")],
    )


def test_category_only_deck_does_not_name_competitors(diagnostics):
    deck = "Competition: farm management software, equipment OEM platforms, extension tools."
    comps = [_competitor("Bayer Climate FieldView"), _competitor("John Deere Operations Center")]
    verify_deck_mentions(comps, deck, diagnostics)
    for c in comps:
        assert not c.named_in_deck
        assert c.deck_category_match
        assert c.sources[0].source_type is SourceType.ANALYST_INFERENCE


def test_a_competitor_the_deck_does_name_keeps_the_tag(diagnostics):
    comps = [_competitor("John Deere Operations Center"), _competitor("Granular")]
    verify_deck_mentions(comps, "Unlike John Deere and Granular, we ...", diagnostics)
    assert all(c.named_in_deck for c in comps)


def test_lowercase_category_label_cannot_match_deck_category_text(diagnostics):
    # A two-word prefix of an uncapitalised category label never counts.
    comps = [_competitor("Local ag retailers network")]
    verify_deck_mentions(comps, "local ag are the status quo", diagnostics)
    assert not comps[0].named_in_deck
    comps = [_competitor("Land-grant extension tools")]
    verify_deck_mentions(comps, "land-grant extension offices", diagnostics)
    assert not comps[0].named_in_deck


# -- 4/5. dollar signs survive markdown -----------------------------------------


def test_markdown_escaper_protects_dollar_amounts():
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'replace("$", "\\\\$")' in source
    # Every model-written note list goes through the escaper.
    assert 'st.markdown(f"- {note}")' not in source
    assert 'st.markdown(f"- {_md(note)}")' in source


# -- 6. absence is analyst inference, not a deck citation -----------------------


def test_absence_finding_is_not_cited_to_deck_pages():
    text = "Key IP, proprietary data and network effects are NOT ESTABLISHED (deck p3/p8)."
    fixed = cite_absence(text)
    assert "p3" not in fixed and "p8" not in fixed
    assert "analyst inference" in fixed


def test_positive_deck_citation_is_left_alone():
    text = "Revenue of $310K is stated on Slide 10."
    assert cite_absence(text) == text


# -- 7. no operator warning shown to clients ------------------------------------


def test_public_instance_warning_is_logged_not_shown():
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "Anyone with the URL can run analyses" not in source
    assert "st.warning(\n                \"This instance is publicly reachable" not in source


# -- 8. current model ------------------------------------------------------------


def test_default_model_is_current(monkeypatch):
    from config import Settings

    monkeypatch.delenv("CI_MODEL", raising=False)
    assert Settings().model == "claude-opus-5-5"


# -- 9. short names in the matrix ------------------------------------------------


def test_long_descriptive_name_is_split_into_name_and_detail():
    name, detail = split_name(
        "Local ag retailer / co-op agronomist (Nutrien Ag Solutions, "
        "Helena Agri-Enterprises, ..."
    )
    assert "(" not in name and len(name) <= 40
    assert "Nutrien Ag Solutions" in detail


def test_short_name_is_unchanged():
    assert split_name("Bayer Climate FieldView") == ("Bayer Climate FieldView", "")


# -- 11. Word output -------------------------------------------------------------


def test_word_report_is_written(sample_decks, settings, tmp_path):
    from docx import Document

    from pipeline import render, render_docx, run_analysis

    analysis, pdf_path, _ = run_analysis(
        sample_decks["pptx"], consent=Consent().grant(public_research=False),
        settings=settings, output_dir=tmp_path, email=False,
    )
    analysis.matrix = analysis.matrix or CompetitiveMatrix(rows=[MatrixRow(company="X")])
    docx_path = render_docx(analysis, pdf_path)
    assert docx_path and docx_path.exists() and docx_path.suffix == ".docx"
    text = "\n".join(p.text for p in Document(str(docx_path)).paragraphs)
    assert "Differentiation score" in text


# -- 2. speed: review screen after research; background email mode ---------------


def test_research_only_run_stops_before_assessment(sample_decks, settings):
    from pipeline import analyse

    seen: list = []
    analysis = analyse(
        sample_decks["pptx"], settings=settings, through="research",
        progress=lambda i, n, label: seen.append(i),
    )
    assert seen == [1, 2, 3, 4]
    assert analysis.dimensions == []


def test_email_job_runs_to_a_delivered_report_without_the_page(
    sample_decks, settings, monkeypatch
):
    import jobs
    import pipeline
    from models.schemas import UserInputs

    sent = {}

    def fake_deliver(analysis, pdf_path, json_path, settings, docx_path=None):
        sent.update(pdf=pdf_path, docx=docx_path)
        return True, "sent"

    monkeypatch.setattr(pipeline, "deliver", fake_deliver)
    job = jobs.start(
        "email", sample_decks["pptx"], UserInputs(),
        Consent().grant(public_research=False), [], settings, background=False,
    )
    assert job.status == "done", job.error
    assert jobs.get(job.id) is job
    assert sent["pdf"].exists() and sent["docx"].exists()
    assert job.delivery == (True, "sent")


def test_review_job_stops_for_competitor_review(sample_decks, settings):
    import jobs
    from models.schemas import UserInputs

    job = jobs.start(
        "review", sample_decks["pptx"], UserInputs(),
        Consent().grant(public_research=False), [], settings, background=False,
    )
    assert job.status == "done"
    assert job.pdf_path is None and job.total == 4
