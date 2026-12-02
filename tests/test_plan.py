"""Validation plan from the Solution Design Report (Sections 4 and 8.2).

Each test is named after a requirement's validation question and skipped until
its build step lands. Replace the skip with a real test as you build; moving a
test out of this file is fine once it passes.
"""

from __future__ import annotations

import pytest


def step(n: int) -> pytest.MarkDecorator:
    return pytest.mark.skip(reason=f"Build step {n}")


@pytest.mark.skip(reason="Deferred: needs the Registrar class schedule (Q-3)")
def test_fr03_dismissal_counts_match_hand_count_and_skip_online_sections() -> None: ...


@step(6)
def test_fr08_explanations_contain_no_unsupported_claims() -> None: ...


@step(6)
def test_fr08_llm_timeout_falls_back_to_template() -> None: ...


@step(6)
def test_nfr08_llm_prompt_contains_no_personal_data() -> None: ...


@step(7)
def test_fr11_feedback_links_to_recommendation_and_rejects_duplicates() -> None: ...


@step(8)
def test_fr09_stale_or_atypical_data_adds_warning_and_caps_confidence() -> None: ...
