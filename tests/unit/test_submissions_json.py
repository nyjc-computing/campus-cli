"""Submission --json projection (#124) and responses add --response-data-file (#125).

#124: _format_submission used to put the SDK's Response/Feedback MODEL
objects into the --json dict, so json.dumps crashed ("Object of type
Response is not JSON serializable") for any submission that carried
responses. #125: document-snapshot heals had no CLI path — the typed
helper carries only response_text while the server route accepts the
full payload.

Run: poetry run pytest tests/unit/test_submissions_json.py
"""

import dataclasses
import json
from unittest.mock import MagicMock, patch

from campus.model import Feedback, Response, Submission
from typer.testing import CliRunner

from campus_cli.cli import app
from campus_cli.resources.submissions import _format_submission

runner = CliRunner()


def _model_submission() -> Submission:
    """A Submission carrying model responses/feedback, as the SDK
    deserializes them (campus-cli#124 crash shape)."""
    return Submission(
        assignment_id="uid-assignment-1",
        student_id="uid-user-student",
        course_id="888684407230",
        responses=[
            Response(
                question_id="uid-question-1",
                response_text="typed answer",
                question_type="free-response",
            ),
            Response(
                question_id="uid-question-2",
                question_type="document",
                response_data={"html": "<!DOCTYPE html><p>snapshot</p>"},
            ),
        ],
        feedback=[
            Feedback(
                question_id="uid-question-1",
                feedback_text="well done",
                teacher_id="uid-user-teacher",
            ),
        ],
    )


# --- #124: --json survives model responses --------------------------------


def test_format_submission_projects_models_to_plain_dicts():
    formatted = _format_submission(_model_submission())
    # The exact crash from #124: json.dumps over the formatted dict.
    dumped = json.dumps(formatted)
    payload = json.loads(dumped)
    assert payload["responses"][1]["response_data"] == {
        "html": "<!DOCTYPE html><p>snapshot</p>"
    }
    assert payload["responses"][0]["response_text"] == "typed answer"
    assert payload["feedback"][0]["feedback_text"] == "well done"


def test_format_submission_passes_raw_dicts_through():
    response = {"question_id": "q1", "response_data": {"html": "<b>x</b>"}}
    submission = MagicMock(responses=[response], feedback=[])
    formatted = _format_submission(submission)
    assert formatted["responses"] == [response]


def test_submission_get_json_outputs_response_data():
    with patch("campus_cli.resources.submissions.get_api_client") as mock_get:
        api = MagicMock()
        api.api_submissions["uid-submission-1"].get.return_value = (
            _model_submission()
        )
        mock_get.return_value = api
        result = runner.invoke(app, [
            "submission", "get", "--submission-id", "uid-submission-1", "--json",
        ])
    assert result.exit_code == 0, result.stdout
    payload = json.loads(result.stdout)
    assert payload["responses"][1]["response_data"]["html"].startswith("<!DOCTYPE")


def test_submission_get_plain_form_shows_response_shape():
    with patch("campus_cli.resources.submissions.get_api_client") as mock_get:
        api = MagicMock()
        api.api_submissions["uid-submission-1"].get.return_value = (
            _model_submission()
        )
        mock_get.return_value = api
        result = runner.invoke(app, [
            "submission", "get", "--submission-id", "uid-submission-1",
        ])
    assert result.exit_code == 0, result.stdout
    # #125: the plain form names the question, its type, and the
    # response_data shape without dumping multi-KB snapshots.
    assert "uid-question-2: document" in result.stdout
    assert "html (" in result.stdout


# --- #125: responses add --response-data-file ------------------------------


def test_responses_add_data_file_document(tmp_path):
    snapshot = tmp_path / "snapshot.html"
    snapshot.write_text("<!DOCTYPE html><p>healed</p>", encoding="utf-8")
    with patch("campus_cli.resources.submissions.get_api_client") as mock_get:
        api = MagicMock()
        mock_get.return_value = api
        resource = api.api_submissions["uid-submission-1"].responses
        result = runner.invoke(app, [
            "submission", "responses", "add",
            "--submission-id", "uid-submission-1",
            "--question-id", "uid-question-2",
            "--response-data-file", str(snapshot),
            "--question-type", "document",
        ])
    assert result.exit_code == 0, result.stdout
    resource.add.assert_not_called()  # typed helper carries only text
    call = resource._post_json.call_args
    assert call.args[0] == resource.make_path.return_value
    assert call.kwargs["json"] == {
        "question_id": "uid-question-2",
        "question_type": "document",
        "response_data": {"html": "<!DOCTYPE html><p>healed</p>"},
    }


def test_responses_add_data_file_text_question(tmp_path):
    answer = tmp_path / "answer.txt"
    answer.write_text("essay body", encoding="utf-8")
    with patch("campus_cli.resources.submissions.get_api_client") as mock_get:
        api = MagicMock()
        mock_get.return_value = api
        resource = api.api_submissions["uid-submission-1"].responses
        result = runner.invoke(app, [
            "submission", "responses", "add",
            "--submission-id", "uid-submission-1",
            "--question-id", "uid-question-1",
            "--response-data-file", str(answer),
            "--question-type", "free-response",
        ])
    assert result.exit_code == 0, result.stdout
    assert resource._post_json.call_args.kwargs["json"]["response_data"] == {
        "text": "essay body"
    }


def test_responses_add_text_lane_still_uses_typed_helper():
    with patch("campus_cli.resources.submissions.get_api_client") as mock_get:
        api = MagicMock()
        mock_get.return_value = api
        resource = api.api_submissions["uid-submission-1"].responses
        result = runner.invoke(app, [
            "submission", "responses", "add",
            "--submission-id", "uid-submission-1",
            "--question-id", "uid-question-1",
            "--response-text", "typed answer",
        ])
    assert result.exit_code == 0, result.stdout
    resource.add.assert_called_once_with(
        question_id="uid-question-1", response_text="typed answer"
    )
    resource._post_json.assert_not_called()


def test_responses_add_rejects_both_sources():
    result = runner.invoke(app, [
        "submission", "responses", "add",
        "--submission-id", "uid-submission-1",
        "--question-id", "uid-question-1",
        "--response-text", "typed answer",
        "--response-data-file", "whatever.html",
        "--question-type", "document",
    ])
    assert result.exit_code == 1
    assert "exactly one" in result.stderr


def test_responses_add_rejects_neither_source():
    result = runner.invoke(app, [
        "submission", "responses", "add",
        "--submission-id", "uid-submission-1",
        "--question-id", "uid-question-1",
    ])
    assert result.exit_code == 1
    assert "exactly one" in result.stderr


def test_responses_add_data_file_requires_question_type(tmp_path):
    snapshot = tmp_path / "snapshot.html"
    snapshot.write_text("<p>healed</p>", encoding="utf-8")
    result = runner.invoke(app, [
        "submission", "responses", "add",
        "--submission-id", "uid-submission-1",
        "--question-id", "uid-question-2",
        "--response-data-file", str(snapshot),
    ])
    assert result.exit_code == 1
    assert "--question-type" in result.stderr


def test_responses_add_data_file_dry_run_hints_primitive(tmp_path):
    snapshot = tmp_path / "snapshot.html"
    snapshot.write_text("<p>healed</p>", encoding="utf-8")
    result = runner.invoke(app, [
        "submission", "responses", "add",
        "--submission-id", "uid-submission-1",
        "--question-id", "uid-question-2",
        "--response-data-file", str(snapshot),
        "--question-type", "document",
        "--dry-run",
    ])
    assert result.exit_code == 0, result.stdout
    assert "_post_json" in result.stdout
    assert "'html'" in result.stdout


def test_submission_models_are_dataclasses():
    # Guard the #124 premise: the SDK hands back dataclass models, not
    # dicts — dataclasses.asdict-style projection is what makes --json
    # possible.
    assert dataclasses.is_dataclass(Response)
    assert dataclasses.is_dataclass(Feedback)
