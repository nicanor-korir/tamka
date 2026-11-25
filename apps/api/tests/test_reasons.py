"""M8-06: the reviewer-only reject reason "agreement/grammar" (no database needed)."""

import pytest
from pydantic import ValidationError

from tamka.trust.api import DecisionIn, ReportIn
from tamka.trust.reasons import REASONS, REPORT_REASONS, REVIEWER_ONLY_REASONS, SHARED_REASONS


def test_reviewer_only_reasons_are_reject_reasons_not_report_reasons() -> None:
    assert REVIEWER_ONLY_REASONS == ("agreement_grammar",)
    assert set(REVIEWER_ONLY_REASONS) <= set(REASONS)
    assert not set(REVIEWER_ONLY_REASONS) & set(REPORT_REASONS)
    assert set(REPORT_REASONS) == {*SHARED_REASONS, "other"}


def test_a_reviewer_can_reject_for_agreement() -> None:
    body = DecisionIn(decision="reject", reasons=["agreement_grammar", "unnatural"])
    assert body.reasons == ["agreement_grammar", "unnatural"]
    every = DecisionIn(decision="reject", reasons=list(REASONS))  # all codes at once
    assert len(every.reasons) == len(REASONS)
    with pytest.raises(ValidationError, match="unknown reasons"):
        DecisionIn(decision="reject", reasons=["not_a_reason"])
    # R-10: the fast word review's "Other" is the learners' `other` code, accepted from reviewers.
    assert DecisionIn(decision="reject", reasons=["other"]).reasons == ["other"]


def test_a_learner_cannot_report_agreement() -> None:
    with pytest.raises(ValidationError, match="reason must be one of"):
        ReportIn(item_id="sw.u01.l01.i01", reason="agreement_grammar")
    assert ReportIn(item_id="sw.u01.l01.i01", reason="other").reason == "other"
