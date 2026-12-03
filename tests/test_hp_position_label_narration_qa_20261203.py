"""Original §2.1 graph labels are letter-named positions, not articles.
Keep ambiguous mid-sentence articles blocked while allowing clearly
labelled positions through to TTS acoustic verification.
"""
from selenium_pipeline.vendor_template_v2.script_tts_risk import (
    analyze_script_text,collect_tts_risks
)


def risks(text):
    return collect_tts_risks(text,slide=7)


def test_position_a_label_is_contextual_and_acoustic_warning():
    examples=[
        "The car starts at position A and moves right to position B.",
        "From position A at 30 meters, the car travels to position B at 52 meters.",
        "The particle returns to position A during the final part of the trip.",
        "A graph connects position A with position B.",
        "The car moves left from position A through position D to position F.",
    ]
    for example in examples:
        matched=[x for x in risks(example)
                 if x["text"]=="A"]
        assert matched,example
        assert all(x["kind"]!="ambiguous_capital_a" for x in matched),example
        assert all(x["severity"]=="warning" for x in matched),example


def test_unexplained_mid_sentence_capital_a_stays_blocking():
    for text in [
        "A car then reverses toward A vehicle which is stopped.",
        "We refer to A object without giving it a label.",
        "The car drives from A warehouse across the bridge.",
    ]:
        findings=risks(text)
        assert any(x["kind"]=="ambiguous_capital_a"
                   and x["severity"]=="blocking" for x in findings),text


def test_existing_letter_roles_remain_contextual():
    for text in ["The particle goes to point A from point B.",
                 "Consider vector A and its magnitude.",
                 "Consider coordinate A as a diagram label."]:
        assert not any(x["kind"]=="ambiguous_capital_a" for x in risks(text))


def test_original_graph_label_in_eighteen_slide_script_has_no_tts_blocking():
    bodies=[
        "We start at position A, then move to position B.",
        "The car reverses direction toward position C.",
        "The object passes from position D through position E to position F.",
    ]
    script="\n\n".join(f"**Slide {i+1} [40 sec]:\n{text}**"
                       for i,text in enumerate(bodies))
    result=analyze_script_text(script)
    assert result["summary"]["slides"]==3
    assert result["summary"]["blocking"]==0
    assert result["summary"]["warnings"]>=1
