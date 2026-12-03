"""Checks for the whole-report approach (whole_report.py, radiologyApproach "whole") that need no
model call: a fake client stands in for the network.

    python test_whole_report.py        (or: python -m pytest test_whole_report.py)
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from fastapi import HTTPException

import app
import router
from chat_ai import ChatAIError, Completion
from rebase import rebase, strip_image_references, strip_markdown
from whole_report import (ASSESSMENT_GIVEN, ASSESSMENT_RULES, ASSESSMENT_WRITE, INSTRUCTIONS_RULE,
                          REQUEST, prompts, unfence)

# Made up, like every report in these tests
PREVIOUS = """\
CT Thorax/Abdomen vom 02.04.2025 10:12

Befund:
Lunge: Kein Rundherd. Kein Pleuraerguss.
Leber: Metastase in Segment 7 (Serie 3, Ima 45). Größenkonstant zur VU.

Beurteilung:
1. Kein Tumornachweis."""

DICTATION = "Aktuelle Bildgebung vom 25.11.2026. Neu Pleuraerguss rechts."
MODEL = "deepseek-v4.1-flash-1017"
THINKING_OFF = {"chat_template_kwargs": {"enable_thinking": False}}
USAGE = {"prompt_tokens": 900, "completion_tokens": 120, "total_tokens": 1020}

# sha256 of system + "\0" + user, computed from the prompt as tested on 2026-12-03 (v10). A
# mismatch means the prompt's wording changed: that needs a re-test, not a new checksum.
TESTED = {
    ("", ""): "36ed574bf18fe61f19c6b1781123db287384e9fd94a749fd2564e086defcd32b",
    ("", "Bitte ausformulieren."): "be5be7924ed2503bcb69ee71844f5a730318ed024aee3b51ca9e1201c289ccae",
    ("1. Progress.", ""): "99f2f7aec397fab71f24b89c226adb30d97c0fa052bdd6291f9dd72ad57e3490",
    ("1. Progress.", "Bitte ausformulieren."): "428c66eb3ac4d48e295963de9fe5e47ebb7125fa8125fe520ee8bbe2b701ae63",
}


def answer(content: str, finish_reason: str = "stop") -> Completion:
    return Completion(content=content, reasoning="", model=MODEL, finish_reason=finish_reason, usage=USAGE)


@contextmanager
def fake_model(reply, approach: str = "whole"):
    """app with a fake ChatAI: every call is recorded and answered by reply(call), no network.

    Yields (calls, clients): the keyword arguments of each complete() and of each client.
    """
    calls: list[dict] = []
    clients: list[dict] = []

    class FakeChatAI:
        def __init__(self, **settings) -> None:
            clients.append(settings)

        def complete(self, **call) -> Completion:
            calls.append(call)
            result = reply(call)
            if isinstance(result, Exception):
                raise result
            return result

    saved = app.ChatAI, app.API_KEY, app.APPROACH
    app.ChatAI, app.API_KEY, app.APPROACH = FakeChatAI, "test-key", approach
    try:
        yield calls, clients
    finally:
        app.ChatAI, app.API_KEY, app.APPROACH = saved


def request(**fields) -> app.ReportRequest:
    return app.ReportRequest(**{"previous_report": PREVIOUS, "dictation": DICTATION, "model": MODEL,
                                "reasoning": THINKING_OFF, **fields})


def refused(call, status: int) -> str:
    """The detail of the HTTPException that call() must raise with this status."""
    try:
        call()
    except HTTPException as error:
        assert error.status_code == status, (error.status_code, error.detail)
        return error.detail
    raise AssertionError(f"no HTTP {status}")


# --- the prompt --------------------------------------------------------------


def test_prompt_is_the_tested_v10() -> None:
    for (assessment, instructions), digest in TESTED.items():
        system, user = prompts("Vorbefund.", "Diktat.", assessment, instructions)
        assert hashlib.sha256((system + "\0" + user).encode()).hexdigest() == digest, (
            "whole_report.py no longer gives the tested v10 prompt: re-test before changing it")


def test_prompt_without_assessment_asks_the_model_to_update_it() -> None:
    for assessment in ("", " \n"):
        system, user = prompts("Vorbefund.", "Diktat.", assessment)
        assert ASSESSMENT_WRITE in system and system.endswith(ASSESSMENT_RULES)
        assert ASSESSMENT_GIVEN not in system
        assert "BEURTEILUNG DES RADIOLOGEN" not in user and "HINWEISE" not in user
        assert user.endswith("Diktat.\n---\n" + REQUEST)


def test_prompt_with_assessment_pastes_it_verbatim() -> None:
    system, user = prompts("Vorbefund.", "Diktat.", " 1. Progress.\n")
    assert ASSESSMENT_GIVEN in system
    assert ASSESSMENT_WRITE not in system and ASSESSMENT_RULES not in system
    assert user.endswith("BEURTEILUNG DES RADIOLOGEN (ersetzt die Beurteilung des Vorbefunds wörtlich):\n"
                         "---\n1. Progress.\n---\n" + REQUEST)


def test_instructions_add_one_rule_and_one_block() -> None:
    for assessment in ("", "1. Progress."):
        plain_system, plain_user = prompts("Vorbefund.", "Diktat.", assessment)
        system, user = prompts("Vorbefund.", "Diktat.", assessment, " Bitte ausformulieren.\n")
        assert system == plain_system + INSTRUCTIONS_RULE
        assert user == plain_user[:-len(REQUEST)] + "\nHINWEISE DES RADIOLOGEN:\n---\nBitte ausformulieren.\n---\n" + REQUEST
        # instructions of only whitespace are none
        assert prompts("Vorbefund.", "Diktat.", assessment, " \n") == (plain_system, plain_user)


def test_code_fence_around_the_whole_answer_is_stripped() -> None:
    assert unfence("```\nBefund:\nLunge frei.\n```") == "Befund:\nLunge frei."
    assert unfence("```text\nBefund:\nLunge frei.\n```\n") == "Befund:\nLunge frei."
    assert unfence("Befund:\nLunge frei.") == "Befund:\nLunge frei."
    # a fence that does not wrap the whole answer is left alone
    inner = "Befund:\n```\nLunge frei.\n```"
    assert unfence(inner) == inner


# --- /report on the whole path -------------------------------------------------


def stripped(report: str) -> str:
    """What the whole path sends: markdown and image references out, dates left to the model."""
    return strip_image_references(strip_markdown(report))


def test_whole_report_is_one_call_on_the_stripped_report() -> None:
    with fake_model(lambda call: answer("CT Thorax/Abdomen vom 25.11.2026\n\nBefund: neu")) as (calls, clients):
        result = app.report(request())
    assert result == {"report": "CT Thorax/Abdomen vom 25.11.2026\n\nBefund: neu", "edit_log": [],
                      "sections": [], "usage": USAGE, "assessment_generated": True}
    [call] = calls  # no second call for the assessment
    system, user = prompts(stripped(PREVIOUS), DICTATION)
    assert (call["system"], call["user"]) == (system, user)
    assert "Serie 3" not in call["user"]  # the old image reference is taken out
    assert call["temperature"] == 0.0 and call["max_tokens"] == app.MAX_TOKENS == 16000
    assert "response_format" not in call
    # the thinking setting reaches the request as it came
    assert [client["extra_body"] for client in clients] == [THINKING_OFF]


def test_typed_assessment_is_not_generated() -> None:
    with fake_model(lambda call: answer("Befund: neu")) as (calls, _):
        result = app.report(request(assessment="1. Progress.", instructions="Bitte ausformulieren."))
    assert result["assessment_generated"] is False
    [call] = calls
    assert (call["system"], call["user"]) == prompts(stripped(PREVIOUS), DICTATION, "1. Progress.",
                                                     "Bitte ausformulieren.")


def test_whole_path_leaves_the_comparison_date_to_the_model() -> None:
    # rebase() would put the title's 02.04.2025 here; on the whole path the model does it (v10)
    previous = PREVIOUS.replace("Befund:\n", "Befund:\nEs liegen Voruntersuchungen zum Vergleich vor, zuletzt vom 01.01.2025.\n")
    assert "zuletzt vom 02.04.2025" in rebase(previous)
    with fake_model(lambda call: answer("Befund: neu")) as (calls, _):
        app.report(request(previous_report=previous + "\n**Fett**"))
    [call] = calls
    assert "zuletzt vom 01.01.2025" in call["user"] and "zuletzt vom 02.04.2025" not in call["user"]
    assert "**" not in call["user"]  # markdown still goes


def test_whole_report_answer_in_a_code_fence() -> None:
    with fake_model(lambda call: answer("```\nBefund: neu\n```")):
        assert app.report(request())["report"] == "Befund: neu"


def test_cut_off_or_empty_answer_is_a_502() -> None:
    with fake_model(lambda call: answer("Befund: Lunge", finish_reason="length")):
        detail = refused(lambda: app.report(request()), 502)
    assert "cut off" in detail
    for empty in ("", "```\n \n```"):
        with fake_model(lambda call: answer(empty)):
            assert "cut off" not in refused(lambda: app.report(request()), 502)


def test_failed_model_call_is_a_502() -> None:
    with fake_model(lambda call: ChatAIError(f"{MODEL}: failed after 2 attempts")):
        assert refused(lambda: app.report(request()), 502) == f"{MODEL}: failed after 2 attempts"
    with fake_model(lambda call: KeyError("choices")):
        assert refused(lambda: app.report(request()), 500) == "The report pipeline failed (KeyError)."


def test_input_checks_still_apply() -> None:
    with fake_model(lambda call: answer("x")) as (calls, _):
        assert "dictation" in refused(lambda: app.report(request(dictation=" ")), 422)
        app.API_KEY = ""
        refused(lambda: app.report(request()), 503)
    assert calls == []


def test_whole_path_skips_the_routing_guards() -> None:
    # Both would be refused by routing: nothing to route, or headings not recognised
    for previous in ("Beurteilung:\n1. Kein Tumornachweis.", "Bericht\n\nLunge frei.\n\nKein Erguss."):
        with fake_model(lambda call: answer("Befund: neu")) as (calls, _):
            assert app.report(request(previous_report=previous))["report"] == "Befund: neu"
        assert len(calls) == 1
        with fake_model(lambda call: answer("{}"), approach="routing") as (calls, _):
            refused(lambda: app.report(request(previous_report=previous)), 422)
        assert calls == []


# --- radiologyApproach "routing" ---------------------------------------------


def test_routing_still_takes_the_old_path() -> None:
    # S1 Kein Rundherd, S2 Kein Pleuraerguss, S3/S4 Leber
    routing = {"edits": [{"section": "Befund > Lunge", "replaces": ["S2"], "text": "Neu Pleuraerguss rechts."}],
               "new_sections": []}

    def reply(call: dict) -> Completion:
        return answer(json.dumps(routing) if "response_format" in call else "1. Progress.")

    with fake_model(reply, approach="routing") as (calls, _):
        result = app.report(request())
    assert sorted(call["system"] for call in calls) == sorted([router.SYSTEM_PROMPT, app.ASSESSMENT_SYSTEM_PROMPT])
    assert "Lunge: Kein Rundherd. Neu Pleuraerguss rechts.\n" in result["report"]
    assert result["report"].endswith("Beurteilung:\n1. Progress.")
    assert [entry["status"] for entry in result["edit_log"]] == ["replaced 1"]
    assert result["sections"] and result["assessment_generated"] is True
    assert result["usage"]["total_tokens"] == 2 * USAGE["total_tokens"]  # both calls counted


def test_approach_is_read_from_back_json() -> None:
    def approach(config: dict) -> str:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "back.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            run = subprocess.run([sys.executable, "-c", "import app; print(app.APPROACH)"],
                                 cwd=Path(__file__).parent, capture_output=True, text=True, check=True,
                                 env={**os.environ, "CONFIG_LOCATION": str(path)})
            return run.stdout.strip()

    assert approach({}) == "whole"  # missing: the default
    assert approach({"radiologyApproach": ""}) == "whole"
    assert approach({"radiologyApproach": "routing"}) == "routing"
    assert approach({"radiologyApproach": "Routing"}) == "whole"  # unknown: the default, with a warning


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
    print(f"\n{len(tests)} passed")
