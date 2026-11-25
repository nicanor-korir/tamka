"""P7 reviewer sign-up emails and helpers (no database)."""

import httpx
import pytest

from tamka.auth.email import Email, EmailError
from tamka.core.settings import Settings
from tamka.trust import emails
from tamka.trust.applications import mask_email
from tamka.trust.interest import notice_recipients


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


def test_the_console_grant_email_says_what_they_can_do_now() -> None:
    """A6 (C-01): the invitation's link and hours, "You can now review <language>"."""
    link = "https://tamka.example/auth/callback?token=abc&next=%2Freviewer%3Fwelcome%3D1"
    mail = emails.role_granted(
        "me@example.com",
        role="reviewer",
        lang_name="Nandi",
        link=link,
        hours=72,
        web="https://t.ex",
    )
    assert mail.subject == "You can now review Nandi on Tamka"
    assert mail.text.startswith("You can now review Nandi on Tamka.")
    assert "72 hours" in mail.text and mail.link == link and link in mail.text
    assert "never approve something you're unsure of" in mail.text
    assert "https://t.ex/save?intent=login" in mail.text and "https://t.ex/reviewer" in mail.text
    lead = emails.role_granted(
        "me@example.com", role="lead", lang_name="Nandi", link=link, hours=72, web="https://t.ex"
    )
    assert "lead reviewer for Nandi" in lead.text
    admin = emails.role_granted(
        "me@example.com", role="admin", lang_name=None, link=link, hours=72, web="https://t.ex"
    )
    assert admin.subject == "You're now an admin on Tamka"
    assert "https://t.ex/admin" in admin.text and "approve" not in admin.text
    for m in (mail, lead, admin):
        assert "me@example.com" not in m.subject + m.text


def test_notice_recipients_dedupe_and_mask_leads() -> None:
    """A3: the owner list first (whole emails), each lead once (masked unless an admin), never
    the applicant."""
    got = notice_recipients(
        ["owner@example.com"],
        [("Owner@Example.com", False), ("lead@example.com", False), ("boss@example.com", True),
         ("me@example.com", False)],
        "Me@Example.com",
    )  # fmt: skip
    assert got == [
        ("owner@example.com", False),
        ("lead@example.com", True),
        ("boss@example.com", False),
    ]


def test_the_contact_address_falls_back_to_the_sender() -> None:
    """C-01 /privacy and /terms: CONTACT_EMAIL, else the address in EMAIL_FROM."""
    assert Settings(contact_email=" Privacy@Tamka.example ").contact_address == (
        "privacy@tamka.example"
    )
    assert Settings(email_from="Tamka <hello@tamka.example>").contact_address == (
        "hello@tamka.example"
    )
    assert Settings(email_from="hello@tamka.example").contact_address == "hello@tamka.example"
    assert Settings(email_from="Tamka <no-reply@localhost>").contact_address is None
    assert Settings(email_from="Tamka").contact_address is None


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
