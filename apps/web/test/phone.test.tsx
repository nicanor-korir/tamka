import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SaveProgress } from "@/app/save/SaveProgress";
import { PhoneRow } from "@/app/settings/PhoneRow";
import { codeDigits, formatPhone, looksLikePhone, phoneHint, phoneOption } from "@/lib/phone";

const router = { push: vi.fn(), replace: vi.fn(), back: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

type Handler = (url: string, init: RequestInit) => Response | Promise<Response>;
let handler: Handler;
const calls: Array<{ url: string; init: RequestInit }> = [];

const json = (status: number, body: unknown) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const apiError = (status: number, code: string, message = code) => json(status, { error: { code, message } });
const KE = { countries: ["254"] };
const SENT = { phone: "+254712345678", expires_in_s: 600, resend_after_s: 60 };

async function noAxeViolations(container: HTMLElement) {
  const results = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
  expect(results.violations.map((v) => v.id)).toEqual([]);
}

beforeEach(() => {
  document.cookie = "tamka_csrf=tok123";
  calls.length = 0;
  router.push.mockReset();
  router.replace.mockReset();
  router.back.mockReset();
  handler = () => json(404, {});
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push({ url, init });
      return handler(url, init);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  document.cookie = "tamka_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

describe("phone helpers", () => {
  it("checks the shape lightly; the API normalises", () => {
    expect(looksLikePhone("0712 345 678")).toBe(true);
    expect(looksLikePhone("+254 (712) 345-678")).toBe(true);
    expect(looksLikePhone("0712")).toBe(false);
    expect(looksLikePhone("call me")).toBe(false);
    expect(codeDigits(" 123 45-6 7")).toBe("123456");
    expect(formatPhone("+254712345678")).toBe("+254 712 345 678");
    expect(formatPhone("+447700900123")).toBe("+447700900123");
    expect(phoneHint(["254"])).toContain("Kenyan mobile number");
    expect(phoneHint(["254", "255"])).toContain("country code");
  });

  it("phone sign-in shows only when the API lists it", () => {
    expect(phoneOption(null)).toBeNull();
    expect(phoneOption({ methods: ["email"] })).toBeNull();
    expect(phoneOption({ methods: ["email", "phone"], phone_countries: ["254", "255"] })).toEqual({ countries: ["254", "255"] });
  });
});

describe("<SaveProgress> with phone sign-in", () => {
  it("is hidden while the API has no SMS provider", () => {
    render(<SaveProgress streak={0} signedInAs={null} phone={null} />);
    expect(screen.queryByRole("button", { name: /phone/i })).toBeNull();
    expect(screen.getByRole("button", { name: /Send me a link/ }).className).toContain("tk-btn-primary");
  });

  it("leads with the phone, keeps the email form, and passes axe", async () => {
    const { container } = render(<SaveProgress streak={3} signedInAs={null} phone={KE} />);
    const phoneButton = screen.getByRole("button", { name: "Continue with phone number" });
    expect(phoneButton.className).toContain("tk-btn-primary");
    // One primary action per screen: the email button steps back.
    expect(screen.getByRole("button", { name: /Send me a link/ }).className).not.toContain("tk-btn-primary");
    expect(screen.getByLabelText("Email")).toBeTruthy();
    await noAxeViolations(container);
  });

  it("texts a code, then signs in with it", async () => {
    handler = (url) => {
      if (url === "/api/v1/auth/phone/code") return json(200, SENT);
      if (url === "/api/v1/auth/phone/verify") return json(200, { user: { id: "u1", phone_masked: "+254 7•• ••• 678" } });
      if (url === "/api/v1/me") return json(200, { settings: {} });
      return json(404, {});
    };
    const { container } = render(<SaveProgress streak={0} signedInAs={null} phone={KE} />);
    fireEvent.click(screen.getByRole("button", { name: "Continue with phone number" }));
    expect(document.activeElement?.textContent).toBe("Continue with your phone");
    const number = screen.getByLabelText("Phone number") as HTMLInputElement;
    expect([number.type, number.autocomplete, number.inputMode]).toEqual(["tel", "tel", "tel"]);
    expect(screen.getByText(/A Kenyan mobile number/)).toBeTruthy();
    await noAxeViolations(container);

    fireEvent.change(number, { target: { value: "0712 345 678" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send me a code" }));
    });
    await waitFor(() => expect(screen.getByRole("heading", { level: 1, name: "Enter your code" })).toBeTruthy());
    const sent = calls.find((c) => c.url === "/api/v1/auth/phone/code")!;
    expect(JSON.parse(String(sent.init.body))).toEqual({ phone: "0712 345 678" });
    expect((sent.init.headers as Record<string, string>)["X-CSRF-Token"]).toBe("tok123");
    expect(container.textContent).toContain("+254 712 345 678");

    const code = screen.getByLabelText("6-digit code") as HTMLInputElement;
    expect([code.autocomplete, code.inputMode, code.getAttribute("pattern")]).toEqual(["one-time-code", "numeric", "[0-9]*"]);
    expect((screen.getByRole("button", { name: /Send a new code in 1:00/ }) as HTMLButtonElement).disabled).toBe(true);
    await noAxeViolations(container);

    fireEvent.change(code, { target: { value: "042 137" } });
    expect(code.value).toBe("042137");
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    });
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/learn"));
    const verify = calls.find((c) => c.url === "/api/v1/auth/phone/verify")!;
    expect(JSON.parse(String(verify.init.body))).toEqual({ phone: "+254712345678", code: "042137" });
    expect(screen.getByRole("heading", { level: 1, name: "You're signed in" })).toBeTruthy();
  });

  it("checks the number and the code before sending, and says what went wrong", async () => {
    handler = (url) => {
      if (url === "/api/v1/auth/phone/code") return json(200, SENT);
      if (url === "/api/v1/auth/phone/verify") return apiError(400, "invalid_code");
      return json(404, {});
    };
    render(<SaveProgress streak={0} signedInAs={null} phone={KE} />);
    fireEvent.click(screen.getByRole("button", { name: "Continue with phone number" }));
    fireEvent.change(screen.getByLabelText("Phone number"), { target: { value: "07" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send me a code" }));
    });
    expect(screen.getByRole("alert").textContent).toContain("Enter your mobile number");
    expect(screen.getByLabelText("Phone number").getAttribute("aria-invalid")).toBe("true");
    expect(calls).toHaveLength(0);

    fireEvent.change(screen.getByLabelText("Phone number"), { target: { value: "0712345678" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send me a code" }));
    });
    await waitFor(() => expect(screen.getByLabelText("6-digit code")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("6-digit code"), { target: { value: "123" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    });
    expect(screen.getByRole("alert").textContent).toContain("Enter the 6-digit code");
    fireEvent.change(screen.getByLabelText("6-digit code"), { target: { value: "123456" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    });
    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("That code isn't right"));
    expect(screen.getByLabelText("6-digit code").getAttribute("aria-invalid")).toBe("true");
    expect((screen.getByLabelText("6-digit code") as HTMLInputElement).value).toBe("");
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("shows the API's words for a number it can't text", async () => {
    handler = () => apiError(400, "phone_not_supported", "Tamka can only text Kenyan numbers (+254) for now.");
    render(<SaveProgress streak={0} signedInAs={null} phone={KE} />);
    fireEvent.click(screen.getByRole("button", { name: "Continue with phone number" }));
    fireEvent.change(screen.getByLabelText("Phone number"), { target: { value: "+44 7700 900123" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send me a code" }));
    });
    await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("Tamka can only text Kenyan numbers (+254) for now."));
  });

  it("can send a new code after a minute, and go back to email", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    handler = (url) => (url === "/api/v1/auth/phone/code" ? json(200, SENT) : json(404, {}));
    render(<SaveProgress streak={0} signedInAs={null} phone={KE} />);
    fireEvent.click(screen.getByRole("button", { name: "Continue with phone number" }));
    fireEvent.change(screen.getByLabelText("Phone number"), { target: { value: "0712345678" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send me a code" }));
    });
    await waitFor(() => expect(screen.getByRole("button", { name: /Send a new code in/ })).toBeTruthy());
    await act(async () => {
      vi.advanceTimersByTime(61_000);
    });
    const resend = screen.getByRole("button", { name: "Send a new code" }) as HTMLButtonElement;
    expect(resend.disabled).toBe(false);
    await act(async () => {
      fireEvent.click(resend);
    });
    await waitFor(() => expect(screen.getByText("We sent a new code. Only the newest one works.")).toBeTruthy());
    expect(calls.filter((c) => c.url === "/api/v1/auth/phone/code")).toHaveLength(2);
    expect(JSON.parse(String(calls.at(-1)!.init.body))).toEqual({ phone: "+254712345678" });

    fireEvent.click(screen.getByRole("button", { name: "Use a different number" }));
    fireEvent.click(screen.getByRole("button", { name: "Use email instead" }));
    expect(screen.getByLabelText("Email")).toBeTruthy();
  });

  it("an account scheduled for deletion is offered a restore", async () => {
    handler = (url) => {
      if (url === "/api/v1/auth/phone/code") return json(200, SENT);
      if (url === "/api/v1/auth/phone/verify") return json(200, { user: { id: "u1" }, scheduled_deletion: { due_at: "2026-12-24T10:00:00Z" } });
      return json(404, {});
    };
    render(<SaveProgress streak={0} signedInAs={null} phone={KE} />);
    fireEvent.click(screen.getByRole("button", { name: "Continue with phone number" }));
    fireEvent.change(screen.getByLabelText("Phone number"), { target: { value: "0712345678" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send me a code" }));
    });
    await waitFor(() => expect(screen.getByLabelText("6-digit code")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("6-digit code"), { target: { value: "123456" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    });
    await waitFor(() => expect(screen.getByRole("heading", { level: 1, name: "Restore your account?" })).toBeTruthy());
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("a signed-in account adds a number from settings", async () => {
    handler = (url) => {
      if (url === "/api/v1/auth/phone/code") return json(200, SENT);
      if (url === "/api/v1/auth/phone/verify") return json(200, { user: { id: "u1", email: "ana@example.com", phone_masked: "+254 7•• ••• 678" } });
      return json(404, {});
    };
    render(<SaveProgress streak={0} signedInAs="ana@example.com" phone={KE} addPhone />);
    expect(screen.getByRole("heading", { level: 1, name: "Add a phone number" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Back to settings" }).getAttribute("href")).toBe("/settings#account");
    fireEvent.change(screen.getByLabelText("Phone number"), { target: { value: "0712345678" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send me a code" }));
    });
    await waitFor(() => expect(screen.getByLabelText("6-digit code")).toBeTruthy());
    fireEvent.change(screen.getByLabelText("6-digit code"), { target: { value: "123456" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Add this number" }));
    });
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/settings#account"));
    expect(screen.getByRole("heading", { level: 1, name: "Phone number added" })).toBeTruthy();
  });
});

describe("<PhoneRow>", () => {
  it("shows the masked number and removes it", async () => {
    handler = (url, init) => (url === "/api/v1/me/phone" && init.method === "DELETE" ? json(204, null) : json(404, {}));
    const { container } = render(<PhoneRow phone="+254 7•• ••• 678" canAdd hasEmail />);
    expect(container.textContent).toContain("+254 7•• ••• 678");
    await noAxeViolations(container);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Remove phone number" }));
    });
    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("Phone number removed"));
    expect(screen.getByRole("link", { name: "Add a phone number" }).getAttribute("href")).toBe("/save?intent=phone");
    const call = calls.find((c) => c.url === "/api/v1/me/phone")!;
    expect((call.init.headers as Record<string, string>)["X-CSRF-Token"]).toBe("tok123");
  });

  it("keeps the last way to sign in", async () => {
    handler = () => apiError(409, "last_sign_in_method", "Your phone number is how you sign in. Add an email before removing it.");
    render(<PhoneRow phone="+254 7•• ••• 678" canAdd hasEmail={false} />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Remove phone number" }));
    });
    await waitFor(() => expect(screen.getByRole("status").textContent).toBe("Your phone number is how you sign in. Add an email before removing it."));
    expect(screen.getByText("+254 7•• ••• 678")).toBeTruthy();
  });

  it("is absent when phone sign-in is off and there is no number", () => {
    const { container } = render(<PhoneRow phone={null} canAdd={false} hasEmail />);
    expect(container.textContent).toBe("");
  });
});
