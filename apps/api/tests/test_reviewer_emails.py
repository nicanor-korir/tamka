"""P7 reviewer sign-up emails and helpers (no database)."""

import httpx
import pytest

from tamka.auth.email import Email, EmailError
from tamka.core.settings import Settings
from tamka.trust import emails
from tamka.trust.applications import mask_email


def test_mask_email_keeps_the_domain_and_two_letters() -> None:
    assert mask_email("wanjiru@example.com") == "wa•••@example.com"
    assert mask_email("ab@example.com") == "a•••@example.com"
    assert mask_email("k@example.com") == "k•••@example.com"


def test_notify_list_reads_commas_and_spaces() -> None:
    s = Settings(reviewer_signup_notify=" Owner@Example.com, lead@example.com  lead@example.com ,")
    assert s.reviewer_signup_notify_list == ["owner@example.com", "lead@example.com"]
    assert Settings().reviewer_signup_notify_list == []


def test_the_thank_you_email_has_no_links() -> None:
    mail = emails.offer_received("me@example.com", "Sheng")
    assert mail.subject == "Thanks for offering to review Sheng"
    assert mail.link is None
    assert "http" not in mail.text and "<a " not in mail.html


def test_the_notice_escapes_what_the_applicant_typed() -> None:
    mail = emails.signup_notice(
        "owner@example.com",
        lang_name="Kiswahili",
        applicant="me@example.com",
        proficiency="fluent",
        dialect='<script>alert("x")</script>',
        can_record=False,
        note=None,
        link="https://tamka.example/reviewer/applications?lang=sw",
    )
    assert mail.subject == "New reviewer sign-up for Kiswahili"
    assert "me@example.com" not in mail.subject
    assert "Speaks it: fluent, not native" in mail.text and "Can record audio: no" in mail.text
    assert "<script>" not in mail.html and "&lt;script&gt;" in mail.html
    assert '<a href="https://tamka.example/reviewer/applications?lang=sw">' in mail.html


def test_the_invitation_links_the_sign_in_and_says_how_long_it_works() -> None:
    link = "https://tamka.example/auth/callback?token=abc&next=%2Freviewer%3Fwelcome%3D1"
    mail = emails.invitation(
        "me@example.com", lang_name="Nandi", lead=True, link=link, hours=72, web="https://t.ex"
    )
    assert mail.subject == "You're invited to review Nandi on Tamka"
    assert "a lead reviewer for Nandi" in mail.text and "72 hours" in mail.text
    assert mail.link == link and link in mail.text
    assert 'href="https://tamka.example/auth/callback?token=abc&amp;next=' in mail.html
    assert "https://t.ex/save?intent=login" in mail.text


def test_the_decline_email_has_no_links() -> None:
    mail = emails.declined("me@example.com", "Kiswahili")
    assert mail.link is None and "http" not in mail.text


@pytest.mark.parametrize(
    "error", [EmailError("Resend returned 500"), httpx.ConnectTimeout("timed out")]
)
def test_send_soft_never_raises(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    class Broken:
        def send(self, email: Email) -> None:
            raise error

    monkeypatch.setattr(emails, "get_email_sender", lambda settings: Broken())
    assert emails.send_soft(Settings(), emails.declined("a@b.co", "Sheng"), "declined") is False


def test_send_soft_reports_success(monkeypatch: pytest.MonkeyPatch) -> None:
    got: list[Email] = []

    class Ok:
        def send(self, email: Email) -> None:
            got.append(email)

    monkeypatch.setattr(emails, "get_email_sender", lambda settings: Ok())
    assert emails.send_soft(Settings(), emails.declined("a@b.co", "Sheng"), "declined") is True
    assert [m.to for m in got] == ["a@b.co"]
