/** Phone number + SMS code sign-in (M8-05; docs/05-API.md → Phone sign-in). Off until the API says it's on. */
import { ApiError, APP_VERSION_HEADER, API_BASE, CSRF_COOKIE, ensureSession, postJson, readCookie, asApiError } from "@/lib/api/client";
import type { VerifyResult } from "@/lib/auth";

/** GET /v1/auth/methods: how people can sign in. `phone_countries` only when phone sign-in is on. */
export interface SignInMethods {
  methods: Array<"email" | "phone">;
  phone_countries?: string[];
}

/** What /save needs to offer phone sign-in: the country calling codes a code can go to. */
export interface PhoneOption {
  countries: string[];
}

export const phoneOption = (methods: SignInMethods | null): PhoneOption | null =>
  methods?.methods.includes("phone") ? { countries: methods.phone_countries?.length ? methods.phone_countries : ["254"] } : null;

export interface CodeSent {
  /** The number in E.164, as the API understood it. */
  phone: string;
  expires_in_s: number;
  resend_after_s: number;
}

export const CODE_LENGTH = 6;

/** A light check so obvious slips get a fast answer; the API normalises and has the final say. */
export function looksLikePhone(raw: string): boolean {
  const text = raw.normalize("NFKC").trim();
  if (!/^\+?[\d\s\-.()]+$/.test(text)) return false;
  const digits = text.replace(/\D/g, "");
  return digits.length >= 9 && digits.length <= 15;
}

/** Digits only (people paste "123 456"), at most six. */
export const codeDigits = (raw: string): string => raw.normalize("NFKC").replace(/\D/g, "").slice(0, CODE_LENGTH);

/** `+254712345678` → `+254 712 345 678`; other numbers as they are. */
export function formatPhone(e164: string): string {
  const m = /^\+254(\d{3})(\d{3})(\d{3})$/.exec(e164);
  return m ? `+254 ${m[1]} ${m[2]} ${m[3]}` : e164;
}

/** The hint under the number field: Kenyan numbers only by default (PHONE_COUNTRIES). */
export const phoneHint = (countries: string[]): string =>
  countries.length === 1 && countries[0] === "254"
    ? "A Kenyan mobile number, like 0712 345 678. We only use it to sign you in."
    : "Your mobile number with its country code, like +254 712 345 678. We only use it to sign you in.";

/** Texts a sign-in code to the number. Starts a guest session if needed (the code works only in this browser). */
export const requestPhoneCode = (phone: string): Promise<CodeSent> => postJson<CodeSent>("/auth/phone/code", { phone });

/** Checks the code. Signs this browser in (or offers a restore, M8-03); a signed-in account adds the number. */
export const verifyPhoneCode = (phone: string, code: string): Promise<VerifyResult> => postJson<VerifyResult>("/auth/phone/verify", { phone, code });

/** DELETE /v1/me/phone: the account keeps its email. */
export async function removePhone(): Promise<void> {
  await ensureSession();
  const res = await fetch(`${API_BASE}/me/phone`, {
    method: "DELETE",
    credentials: "same-origin",
    headers: { "X-CSRF-Token": readCookie(CSRF_COOKIE) ?? "", "X-App-Version": APP_VERSION_HEADER },
  });
  if (!res.ok) throw await asApiError(res);
}

/** What to tell the learner when asking for, or checking, a code fails. */
export function phoneErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    switch (error.code) {
      // Written for people by the API: which number forms work, which limit was hit, whose number it is.
      case "invalid_phone":
      case "phone_not_supported":
      case "rate_limited":
      case "phone_in_use":
      case "last_sign_in_method":
        return error.message;
      case "invalid_code":
        return "That code isn't right, or it has expired. Check it, or get a new code.";
      case "sms_unavailable":
        return "We couldn't send the text just now. Try again in a minute.";
      case "phone_sign_in_off":
        return "Signing in with a phone number isn't available right now. Use your email instead.";
    }
  }
  return "We couldn't reach Tamka. Check your connection and try again.";
}
