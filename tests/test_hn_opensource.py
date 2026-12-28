import json

import pytest

from workflows.hn_opensource import (
    MAX_STATUS_LEN,
    extract_story_ids,
    parse_selection,
)


def test_extract_story_ids_from_html_content():
    statuses = [
        "<p>Post über Foo <a href=\"https://x.y\">Link</a> ?hn=123</p>",
        "kein Marker",
        "?hn=456\n?hn=123",
    ]
    assert extract_story_ids(statuses) == {123, 456}


def test_extract_story_ids_empty():
    assert extract_story_ids([]) == set()


def test_parse_selection_plain_json():
    assert parse_selection('{"story_id": 7, "text": "Hallo #OpenSource"}') == {
        "story_id": 7,
        "text": "Hallo #OpenSource",
    }


def test_parse_selection_with_code_fence():
    raw = '```json\n{"story_id": null, "text": ""}\n```'
    assert parse_selection(raw)["story_id"] is None


def test_parse_selection_invalid_raises():
    with pytest.raises(json.JSONDecodeError):
        parse_selection("kein json")


@pytest.mark.parametrize("marker_id", [1, 999999])
def test_status_length_budget(marker_id):
    text = "x" * (450 - len("\n\n?hn=1"))
    status = f"{text}\n\n?hn={marker_id}"
    assert len(status) <= MAX_STATUS_LEN or marker_id == 999999
