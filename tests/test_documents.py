import json

import docx
import pytest

from rsi_eval.documents import UnsupportedFormatError, extract_text, is_supported


def test_plain_text(tmp_path):
    p = tmp_path / "a.txt"
    p.write_text("  hello world \n")
    assert extract_text(p) == "hello world"


def test_json_prefers_text_field(tmp_path):
    p = tmp_path / "a.json"
    p.write_text(json.dumps({"title": "T", "content": "the body"}))
    assert extract_text(p) == "the body"


def test_json_renders_labelled_text_when_no_text_field(tmp_path):
    p = tmp_path / "a.json"
    p.write_text(json.dumps({"a": "first", "b": [{"c": "second"}], "n": 3}))
    assert extract_text(p) == "A: first\nN: 3\n\n# B 1\nC: second"


def test_json_ignores_a_short_text_named_field(tmp_path):
    """A metadata key such as "source" must not stand in for the whole document."""
    p = tmp_path / "a.json"
    p.write_text(json.dumps({
        "source": "transcriptService",
        "interview_questions": [
            {"number": 36, "question": "Who do you fear?", "answer": "A neighbour who threatened the family twice."},
            {"number": 37, "question": "Did you report it?", "answer": "Yes, to the local police in March."},
        ],
    }))
    text = extract_text(p)
    assert "# Interview questions 36\nQuestion: Who do you fear?\nAnswer: A neighbour" in text
    assert "# Interview questions 37" in text and "local police in March" in text


def test_json_uses_a_text_field_that_holds_the_content(tmp_path):
    p = tmp_path / "a.json"
    body = "The whole document lives in this one field. " * 5
    p.write_text(json.dumps({"id": 7, "text": body}))
    assert extract_text(p) == body.strip()


def test_html_strips_tags(tmp_path):
    p = tmp_path / "a.html"
    p.write_text("<html><style>x{}</style><p>One &amp; two</p><p>Three</p></html>")
    assert extract_text(p) == "One & two\nThree"


def test_docx(tmp_path):
    p = tmp_path / "a.docx"
    d = docx.Document()
    d.add_paragraph("First paragraph.")
    d.add_paragraph("Second paragraph.")
    d.save(p)
    assert extract_text(p) == "First paragraph.\nSecond paragraph."


def test_unsupported(tmp_path):
    p = tmp_path / "a.xyz"
    p.write_text("x")
    assert not is_supported(p)
    with pytest.raises(UnsupportedFormatError):
        extract_text(p)
