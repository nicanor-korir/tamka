import type { Metadata } from "next";
import Link from "next/link";
import { Contact, LegalPage, LegalSection, loadLegal } from "@/components/legal/LegalPage";
import { publicMetadata } from "@/lib/seo";

export const metadata: Metadata = publicMetadata(
  "/terms",
  "Terms of use",
  "The rules for using Tamka, for learners and for native-speaker reviewers.",
);

/**
 * /terms (C-01): the terms of use in plain English, describing only what the app does (docs/09 and
 * the built behaviour), with no promises it doesn't keep. Server-rendered, no client JS.
 */
export default async function TermsPage() {
  const legal = await loadLegal();
  return (
    <LegalPage
      title="Terms of use"
      lead={
        <>
          The rules for using Tamka, for learners and for the native speakers who review it. By using Tamka you agree to them. How Tamka handles your data is
          in the{" "}
          <Link className="tk-link" href="/privacy">
            privacy notice
          </Link>
          .
        </>
      }
    >
      <LegalSection id="what" title="What Tamka is">
        <p>
          Tamka teaches Kenyan languages with short, voice-first lessons. It is free and is offered as a portfolio project. Its launch market is Kenya.
        </p>
        <p>
          AI is unreliable in these languages, so the core lessons only teach words and phrases that native speakers have checked, and every item shows where
          it came from (native-verified, pending review or AI-generated). Synthetic voices are always labelled. Even so, mistakes can slip
          through: please use “Report” on anything that looks wrong, and don&apos;t rely on Tamka where a mistake would matter (for example official, medical
          or legal translation).
        </p>
      </LegalSection>

      <LegalSection id="account" title="Your account">
        <ul>
          <li>You can learn as a guest. Saving your progress makes an account with your email; there is no password.</li>
          <li>
            Sign-in links work once and expire after 15 minutes (reviewer invitations: 72 hours). A link signs in only the browser that opens it. Don&apos;t
            forward them.
          </li>
          <li>One person per account. Keep access to your email: it is the key to your account.</li>
          <li>
            You can download your data or close your account at any time in{" "}
            <Link className="tk-link" href="/settings#privacy">
              Profile → Privacy and data
            </Link>
            . A closed account can be restored by signing in within {legal.deletion_grace_days} days.
          </li>
        </ul>
      </LegalSection>

      <LegalSection id="use" title="Using Tamka fairly">
        <ul>
          <li>Use Tamka to learn, review and report mistakes; not to copy its course content in bulk, overload it or get around its limits.</li>
          <li>Don&apos;t put personal details (yours or anyone else&apos;s) or offensive text into reports, notes or corrections.</li>
          <li>Tamka limits how often some things can be done (sign-in links, answers, reports, sign-ups) to keep it working for everyone.</li>
        </ul>
      </LegalSection>

      <LegalSection id="reviewers" title="If you review a language">
        <ul>
          <li>Reviewing is volunteer work. You are invited by a lead reviewer or an admin, and you can stop at any time.</li>
          <li>Never approve something you&apos;re unsure of: skip it and another reviewer will see it. Your decisions are recorded with your account.</li>
          <li>
            Recording audio needs your consent first (you must be 18 or over); you can delete recordings or withdraw consent at any time, as the privacy notice
            explains.
          </li>
          <li>Your name is shown only if you choose to be credited.</li>
        </ul>
      </LegalSection>

      <LegalSection id="content" title="Content and licences">
        <p>
          Tamka&apos;s code has no open licence yet (all rights reserved), and the licence for its course content is still to be decided: please don&apos;t
          republish either without asking. Datasets and models made by others are used under their own licences, and none is used if its licence doesn&apos;t
          allow it.
        </p>
      </LegalSection>

      <LegalSection id="changes" title="Availability and changes">
        <p>
          Tamka is provided as it is, without guarantees that it will always be available or free of errors. Features, courses and these terms may change;
          the date at the top of this page says when they last did.
        </p>
      </LegalSection>

      <LegalSection id="contact" title="Contact">
        <p>
          Questions about these terms: write to <Contact email={legal.contact_email} />.
        </p>
      </LegalSection>
    </LegalPage>
  );
}
