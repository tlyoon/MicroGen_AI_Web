"""Regression: source-grounded vector names are unambiguously letters, while
unqualified mid-sentence 'A' remains blocking; no QA gate is disabled.
"""
from selenium_pipeline.vendor_template_v2.script_tts_risk import collect_tts_risks


def test_vector_a_letter_has_explicit_scientific_context():
    sentence = (
        "In the diagram, two vectors labelled vector A and vector B meet. "
        "The magnitude of vector A is combined with that of vector B."
    )
    findings = collect_tts_risks(sentence, slide=16)
    assert not any(f["severity"] == "blocking" for f in findings)
    assert any(f["text"] == "A" and f["severity"] == "warning" for f in findings)


def test_unexplained_mid_sentence_capital_a_remains_blocking():
    findings = collect_tts_risks(
        "The symbol A represents something that has not been identified.",
        slide=16,
    )
    assert any(f["kind"] == "ambiguous_capital_a" and
               f["severity"] == "blocking" for f in findings)


def test_disallowed_external_source_reference_remains_blocking():
    from selenium_pipeline.vendor_template_v2.script_tts_risk import analyze_script_text
    script = (
        "**Slide 1 [10 sec]:\nDemonstration**\n\n"
        "**Slide 2 [30 sec]:\nAccording to the textbook, this is a vector.**"
    )
    result = analyze_script_text(script)
    assert result["summary"]["blocking"] >= 1


def test_context_requires_exact_vector_role():
    sentence = "The vectors A and B are visible, and vector A has a horizontal component."
    findings = collect_tts_risks(sentence, slide=16)
    # Plural 'vectors A' is not treated as an exact 'vector A' role;
    # maintaining fail-closed behavior avoids a broad global waiver.
    assert any(f["kind"] == "ambiguous_capital_a" and f["severity"] == "blocking"
               for f in findings)
