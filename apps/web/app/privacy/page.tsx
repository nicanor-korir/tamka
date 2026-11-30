import type { Metadata } from "next";
import Link from "next/link";
import { Contact, LegalPage, LegalSection, legalStyles as styles, loadLegal } from "@/components/legal/LegalPage";
import { publicMetadata } from "@/lib/seo";

export const metadata: Metadata = publicMetadata(
  "/privacy",
  "Privacy notice",
  "What Tamka keeps about you, why, for how long, and how to download or delete it.",
);

const SECTIONS = [
  ["who", "Who we are"],
  ["what", "What we keep and why"],
  ["not", "What we never collect"],
  ["voice", "Voice recordings"],
  ["device", "On your device"],
  ["shared", "Who else handles it"],
  ["keep", "How long we keep it"],
  ["rights", "Your rights"],
  ["contact", "Contact"],
] as const;

/**
 * /privacy (C-01): the privacy notice, in plain English, written only from
 * docs/09-DATA-ETHICS-PRIVACY.md and what the app does. Server-rendered, no client JS. The contact
 * address and what happens after an account's 30 days come from the server (GET /v1/legal).
 */
export default async function PrivacyPage() {
  const legal = await loadLegal();
  const days = legal.deletion_grace_days;
  return (
    <LegalPage
      title="Privacy notice"
      lead={
        <>
          Tamka is a voice-first app for learning Kenyan languages. This page says what Tamka keeps about you, why, for how long, and how to download or delete
          it. In short: we keep what teaching you needs, nothing is sold or used for advertising, and you can take your data or close your account from{" "}
          <Link className="tk-link" href="/settings#privacy">
            Profile → Privacy and data
          </Link>
          .
        </>
      }
    >
      <nav className={styles.toc} aria-label="On this page">
        <ul>
          {SECTIONS.map(([id, label]) => (
            <li key={id}>
              <a className="tk-link" href={`#${id}`}>
                {label}
              </a>
            </li>
          ))}
        </ul>
      </nav>

      <LegalSection id="who" title="Who we are">
        <p>
          Tamka is run by its author as a portfolio project in language technology for low-resource languages. It launches in Kenya, and Kenya&apos;s Data
          Protection Act, 2019 applies to how it handles your personal data: lawfully, openly, only for the purposes below, and with your rights to see,
          correct and delete it.
        </p>
      </LegalSection>

      <LegalSection id="what" title="What we keep and why">
        <ul>
          <li>
            <b>A guest session.</b> When you start learning, your browser gets a random guest id in a cookie, so your progress is kept without an account.
            Nothing about you is attached to it.
          </li>
          <li>
            <b>Your email, if you make an account.</b> Only to send you sign-in links and the few other emails Tamka sends: a confirmation if you delete your
            account, and for reviewers their invitation. The server never writes it to its logs.
          </li>
          <li>
            <b>Your learning.</b> Every answer you give (to grade it on the server and schedule your reviews), the lessons and review sessions you finish, and
            your memory of each word. We also use answers, without your name, to see which lessons and exercises work.
          </li>
          <li>
            <b>Your choices.</b> Your settings (such as strict tildes, playback speed, theme), your time zone (so a day is your day), and for each course its
            daily goal, why you&apos;re learning it, and how the goal changed over time. The reason only changes a line of text on your home page.
          </li>
          <li>
            <b>Reports you send</b> about a lesson item, with the details you type. They help fix content and are kept, also if you later delete your account.
          </li>
          <li>
            <b>If you offer to review a language:</b> your email, the language, how well you speak it, the dialect or area you gave, whether you can record
            audio and your note. Only to contact you about reviewing. Lead reviewers see your email partly hidden. The sign-up is deleted once you&apos;re
            invited or declined; if you&apos;re invited, the dialect or area you gave stays on your reviewer role.
          </li>
          <li>
            <b>If you review:</b> your decisions (approve, correct, reject) with your account, so every lesson can show it was checked by native speakers.
            Your name is shown only if you agree to be credited.
          </li>
          <li>
            <b>Anonymous usage events.</b> Counts of lessons started and finished, answers checked and reports sent, to measure whether lessons work. They
            carry a key that changes every 30 days instead of any id: no email, account, IP address, browser details or anything you typed.
          </li>
          <li>
            <b>Error reports.</b> When something breaks, a short description of the error, scrubbed of emails, tokens and addresses, to fix it.
          </li>
        </ul>
        <p>
          Tamka only sets the cookies it needs to keep you signed in and to protect its forms. There are no advertising or tracking cookies and no third-party
          tracking scripts.
        </p>
      </LegalSection>

      <LegalSection id="not" title="What we never collect">
        <ul>
          <li>Your voice when you practise: Speak records only into your browser&apos;s memory. Tamka never uploads or keeps it.</li>
          <li>Your name, phone number, location or contacts.</li>
          <li>Your IP address: it is used briefly in memory to stop abuse (rate limits) and never stored.</li>
        </ul>
      </LegalSection>

      <LegalSection id="voice" title="Voice recordings">
        <p>
          Only reviewers can record audio for lessons, and only after agreeing to it. Before the first recording, Tamka asks you to confirm you are 18 or
          over and that learners may hear your recordings and Tamka may use them to train its speech models. Two more choices are optional and never ticked
          for you: including your recordings in an open dataset without your name, and being credited by name.
        </p>
        <p>
          You can delete any recording, or withdraw your consent at any time (in the reviewer desk or Profile → Privacy and data). Withdrawing deletes every
          recording you made and keeps them out of future training. If a version of an open dataset has already been released with your recordings, that
          version can&apos;t be recalled; Tamka hasn&apos;t released one yet.
        </p>
      </LegalSection>

      <LegalSection id="device" title="On your device">
        <p>
          So lessons work offline, your browser keeps the current lessons, their audio and any answers waiting to be sent. Signing out sends what&apos;s
          waiting and then deletes all of it from the device. Your theme and motion choices stay on the device.
        </p>
      </LegalSection>

      <LegalSection id="shared" title="Who else handles it">
        <ul>
          <li>
            <b>Resend</b> delivers Tamka&apos;s emails, so it receives your email address and the message.
          </li>
          <li>
            <b>The hosting provider</b> runs the servers Tamka and its database live on.
          </li>
          <li>
            <b>Backups</b> are encrypted before they are stored anywhere; a provider that stores them off the server only ever sees encrypted data. It will be
            named here when it is chosen.
          </li>
        </ul>
        <p>Nobody else gets your data. Tamka doesn&apos;t sell it, share it for advertising or use it to profile you.</p>
      </LegalSection>

      <LegalSection id="keep" title="How long we keep it">
        <div className={styles.scroll} role="region" aria-labelledby="keep-caption" tabIndex={0}>
          <table className={styles.table}>
            <caption id="keep-caption">What Tamka keeps, and for how long</caption>
            <thead>
              <tr>
                <th scope="col">Data</th>
                <th scope="col">Kept</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">A guest session and its progress</th>
                <td>Until 180 days without use, or until you save it to an account</td>
              </tr>
              <tr>
                <th scope="row">Your account, learning and settings</th>
                <td>While you have the account; see “Delete your account” below for what happens after</td>
              </tr>
              <tr>
                <th scope="row">A reviewer sign-up</th>
                <td>Until you&apos;re invited or declined, or sooner if you ask</td>
              </tr>
              <tr>
                <th scope="row">Voice recordings</th>
                <td>Until you delete them or withdraw your consent</td>
              </tr>
              <tr>
                <th scope="row">Anonymous usage events</th>
                <td>400 days (about 13 months)</td>
              </tr>
              <tr>
                <th scope="row">Error reports</th>
                <td>30 days</td>
              </tr>
              <tr>
                <th scope="row">Encrypted backups</th>
                <td>Up to about 6 months, then they are replaced</td>
              </tr>
            </tbody>
          </table>
        </div>
      </LegalSection>

      <LegalSection id="rights" title="Your rights">
        <ul>
          <li>
            <b>See and take your data.</b>{" "}
            <Link className="tk-link" href="/settings#privacy">
              Download my data
            </Link>{" "}
            gives you one file with everything Tamka holds about you, guests included.
          </li>
          <li>
            <b>Correct it.</b> Change your settings and each course&apos;s goal in /settings; for anything else, write to us.
          </li>
          <li>
            <b>Delete your account.</b> “Delete account” in /settings closes it at once: you&apos;re signed out everywhere and your recordings stop playing. For{" "}
            {days} days you can change your mind by signing in again. After that the account is closed for good.{" "}
            {legal.deletion_final_action === "anonymise"
              ? "Your email, name and settings are then removed and your voice recordings deleted; your learning history, reviews and reports stay without anything that names you."
              : "By default Tamka keeps the data it holds (including your email), never uses the account again, and never plays its recordings. Withdrawing your voice consent deletes them: in /settings before you delete the account, or by writing to us after."}{" "}
            The same email can always start a new account.
          </li>
          <li>
            <b>Ask for erasure.</b> Section 40 of the Data Protection Act gives you the right to have your personal data erased. Write to us and we will remove
            your email and other direct details and delete your recordings, keeping only learning and review records that no longer name you.
          </li>
        </ul>
      </LegalSection>

      <LegalSection id="contact" title="Contact">
        <p>
          Questions, requests or complaints about your data: write to <Contact email={legal.contact_email} />.
        </p>
        <p>
          See also the{" "}
          <Link className="tk-link" href="/terms">
            terms of use
          </Link>
          .
        </p>
      </LegalSection>
    </LegalPage>
  );
}
