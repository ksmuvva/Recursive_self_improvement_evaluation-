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


def test_json_flattens_when_no_text_field(tmp_path):
    p = tmp_path / "a.json"
    p.write_text(json.dumps({"a": "first", "b": [{"c": "second"}], "n": 3}))
    assert extract_text(p) == "first\nsecond"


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
