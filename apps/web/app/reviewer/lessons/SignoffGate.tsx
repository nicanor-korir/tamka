import { Banner } from "@tamka/ui";
import Link from "next/link";
import { redirect } from "next/navigation";
import desk from "../reviewer.module.css";

const LOGIN = "/save?intent=login";

/** Not signed in, not a lead (403 lead_only), not your language, or the API is down. */
export function SignoffGate({ status, code }: { status: number; code?: string }) {
  if (status === 401) redirect(LOGIN);
  const notReviewer = status === 403 && code === "forbidden_role";
  const text =
    status === 404
      ? "That lesson doesn't exist."
      : notReviewer
        ? "Lesson sign-off needs a reviewer account. If you've been invited to review, log in with that email."
        : status === 403 && code === "lead_only"
          ? "Signing off a whole lesson is for lead reviewers. Review its items one at a time on the desk instead."
          : status === 403
            ? "You don't review that language."
            : "The review service isn't answering right now. Nothing you decided is lost.";
  return (
    <main id="main" className={desk.gate}>
      <h1 className={desk.gateTitle}>We couldn&apos;t open lesson sign-off</h1>
      <Banner tone="error">{text}</Banner>
      <Link className="tk-btn tk-btn-primary" href={notReviewer ? LOGIN : "/reviewer"}>
        {notReviewer ? "Log in" : "Open the review queue"}
      </Link>
    </main>
  );
}
