/**
 * Browser error reports (M7-03; docs/05-API.md → Observability).
 *
 * `errorBeaconScript` is an inline <script> for the root layout (like the service-worker boot
 * script, it adds nothing to any route's bundled JavaScript). It reports uncaught errors and
 * unhandled promise rejections, and defines `window.__tamkaReportError(kind, message)`, which the
 * error boundary (app/error.tsx) calls for render errors.
 *
 * A report is `{kind, message, route, release}` and nothing else: the message (at most 300
 * characters), the page's path without its query or fragment, and the build's release (the git
 * sha in deployed images). No stack, no URL query, no form input, no user data; the server scrubs
 * it again (emails, tokens, ids) and groups it on /admin/errors. At most 5 reports per page load,
 * each distinct message once; cross-origin "Script error." is skipped (it says nothing). Sent with
 * navigator.sendBeacon (fetch with keepalive where that is missing) to POST /api/v1/client-errors.
 */

export const REPORT_FN = "__tamkaReportError";
export const CLIENT_ERRORS_URL = "/api/v1/client-errors";
export const MAX_REPORTS = 5;

export type ErrorKind = "error" | "unhandledrejection" | "render";
export type ReportFn = (kind: ErrorKind, message: unknown) => void;

/** The release stamped on reports: the build's NEXT_PUBLIC_RELEASE, id-shaped, else "dev". */
export function releaseOf(value: string | undefined): string {
  const v = (value ?? "").trim().slice(0, 64);
  return /^[A-Za-z0-9._-]+$/.test(v) ? v : "dev";
}

export const errorBeaconScript = (release: string): string =>
  `(function(){var n=0,seen={},R=${JSON.stringify(releaseOf(release))};` +
  `function send(k,m){try{m=String(m==null?"":m).slice(0,300);` +
  `if(!m||m==="Script error."||n>=${MAX_REPORTS}||seen[k+"|"+m])return;seen[k+"|"+m]=1;n++;` +
  `var b=JSON.stringify({kind:k,message:m,route:location.pathname,release:R});` +
  `if(navigator.sendBeacon&&navigator.sendBeacon("${CLIENT_ERRORS_URL}",new Blob([b],{type:"application/json"})))return;` +
  `if(window.fetch)fetch("${CLIENT_ERRORS_URL}",{method:"POST",body:b,headers:{"Content-Type":"application/json"},keepalive:true}).catch(function(){})}catch(e){}}` +
  `window.${REPORT_FN}=send;` +
  `window.addEventListener("error",function(e){if(e&&e.message)send("error",e.message)});` +
  `window.addEventListener("unhandledrejection",function(e){var r=e&&e.reason;send("unhandledrejection",r&&r.message?r.message:r)})})();`;

/** Reports a render error through the global handler, if the layout installed it. */
export function reportRenderError(message: string): void {
  const fn = (window as unknown as Partial<Record<typeof REPORT_FN, ReportFn>>)[REPORT_FN];
  fn?.("render", message);
}
