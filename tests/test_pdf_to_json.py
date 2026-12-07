from rsi_eval.documents import _render
from rsi_eval.pdf_to_json import is_transcript, join_pages, transcript_record


def test_a_sentence_broken_by_a_page_break_is_rejoined():
    pages = ["Details of claim\nThe Applicant said he would kill him wherever he",
             "found him. [AIR Question 53] Next sentence.",
             "A new paragraph."]
    assert join_pages(pages) == ("Details of claim\nThe Applicant said he would kill him wherever he\n"
                                 "found him. [AIR Question 53] Next sentence.\n\nA new paragraph.")


def test_running_headers_footers_and_page_numbers_are_removed_but_body_lines_are_kept():
    pages = [f"QUESTION {n}\nWhy?\nANSWER\nYes\nSYNTHETIC INTERVIEW TRANSCRIPT\nSynthetic test data Page {n} of 4"
             for n in range(1, 5)]
    text = join_pages(pages)
    assert "SYNTHETIC INTERVIEW TRANSCRIPT" not in text and "Page" not in text
    assert text.count("ANSWER") == 4 and text.count("Yes") == 4  # repeated, but not at the page edge


TRANSCRIPT = """Synthetic asylum interview transcript
Interview ID Synth1
Claimant details
Full name Sam Example
Attendees and identification checks
Claimant identification Application registration card (ARC)
Interview questions and answers
2 question records.
QUESTION 1
Who do you fear?
ANSWER
I fear Adamu and
his group.
QUESTION 2
Anything else?
ANSWER
Source and record metadata
Interview ID Synth1"""


def test_a_transcript_becomes_numbered_questions_and_sections():
    assert is_transcript(TRANSCRIPT)
    rec = transcript_record(TRANSCRIPT, "t.pdf")
    data = rec["acsInterviewData"]
    assert data["interview_questions"] == [
        {"number": "1", "question": "Who do you fear?", "answer": "I fear Adamu and his group."},
        {"number": "2", "question": "Anything else?", "answer": ""},
    ]
    assert data["attendees_id_checks"] == {"details": "Claimant identification Application registration card (ARC)"}
    assert data["source_metadata"] == {"details": "Interview ID Synth1"}
    assert rec["record_overview"] == "Synthetic asylum interview transcript\nInterview ID Synth1"


def test_the_converted_transcript_renders_the_headings_citations_look_for():
    text = "\n".join(_render(transcript_record(TRANSCRIPT, "t.pdf")))
    assert "\n## Interview questions 1\n" in text  # "[AIR Question 1]"
    assert "\n## Attendees id checks\n" in text  # "[AIR Claimant ID]"


def test_a_summary_is_not_taken_for_a_transcript():
    assert not is_transcript("Basis of claim\nThe Applicant said the QUESTION 5 answer was unclear.")
