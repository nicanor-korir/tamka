"""The studio's local HTTP server. Standard library only; 127.0.0.1 only.

`StudioApp.handle()` is the whole application as one function of (method, path, headers,
body) → Response, so the tests call it directly (the sandbox can't bind ports).
`serve()` wraps it in `http.server` on 127.0.0.1.

Safety:
- binds 127.0.0.1 only (there is no host option); browsers allow the microphone there;
- refuses a request whose Host isn't 127.0.0.1:<port> or localhost:<port> (DNS rebinding) and a
  POST whose Origin isn't the studio itself (another site can't post to it);
- serves only the files listed in STATIC_FILES; recordings are reachable only through checked
  speaker / language / line id parameters (store.py), never through a path;
- takes must be 16-bit PCM mono WAV, ≤ 30 s, ≤ 10 MB (wavcheck.py);
- the page's Content-Security-Policy allows nothing outside the studio (no CDN, no requests).
"""

from __future__ import annotations

import json
import socket
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from tamka_voices.studio import LANGS, StudioPaths
from tamka_voices.studio.qc import THRESHOLDS, WARNINGS, analyse
from tamka_voices.studio.scripts import (
    Script,
    ScriptLine,
    apply_edits,
    eval_exclusions,
    load_script,
)
from tamka_voices.studio.store import (
    CONSENT_TEXT,
    EDIT_MAX,
    LABEL_REASONS,
    Store,
    StoreError,
    check_lang,
)
from tamka_voices.studio.wavcheck import (
    MAX_BYTES,
    MAX_SECONDS,
    WavError,
    encode_wav,
    parse_wav,
)

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
JSON_MAX_BYTES = 64 * 1024
BREAK_AFTER_MINUTES = 45

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/static/studio.css": ("studio.css", "text/css; charset=utf-8"),
    "/static/studio.js": ("studio.js", "text/javascript; charset=utf-8"),
    "/static/qc.js": ("qc.js", "text/javascript; charset=utf-8"),
    "/static/recorder-worklet.js": ("recorder-worklet.js", "text/javascript; charset=utf-8"),
}

CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "media-src 'self' blob:; img-src 'self' data:; worker-src 'self'; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
}


@dataclass
class Response:
    status: int
    body: bytes = b""
    content_type: str = "application/json; charset=utf-8"
    headers: dict[str, str] = field(default_factory=dict)

    def json(self) -> Any:
        return json.loads(self.body)


def json_response(data: Any, status: int = 200) -> Response:
    return Response(status, json.dumps(data, ensure_ascii=False).encode())


def error(status: int, message: str) -> Response:
    return json_response({"error": message}, status)


class StudioApp:
    def __init__(self, paths: StudioPaths, port: int = DEFAULT_PORT) -> None:
        self.paths = paths
        self.port = port
        self.store = Store(paths.recordings)

    # request plumbing ----------------------------------------------------------------------
    @property
    def origins(self) -> set[str]:
        return {f"http://{HOST}:{self.port}", f"http://localhost:{self.port}"}

    def body_limit(self, path: str) -> int:
        return MAX_BYTES if urlsplit(path).path == "/api/take" else JSON_MAX_BYTES

    def handle(
        self, method: str, raw_path: str, headers: Mapping[str, str], body: bytes = b""
    ) -> Response:
        """headers: lower-case names."""
        host = headers.get("host", "")
        if host not in {o.removeprefix("http://") for o in self.origins}:
            return error(403, "the studio only answers on 127.0.0.1 / localhost")
        url = urlsplit(raw_path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if method in ("GET", "HEAD"):
                return self._get(url.path, query)
            if method == "POST":
                if headers.get("origin") not in self.origins:
                    return error(403, "cross-origin request refused")
                if len(body) > self.body_limit(raw_path):
                    return error(413, "request too large")
                return self._post(url.path, query, headers, body)
            return error(405, "method not allowed")
        except StoreError as exc:
            return error(exc.status, str(exc))
        except WavError as exc:
            return error(415, f"take refused: {exc}")

    # GET ----------------------------------------------------------------------------------
    def _get(self, path: str, query: Mapping[str, str]) -> Response:
        if path in STATIC_FILES:
            name, ctype = STATIC_FILES[path]
            file = self.paths.static / name
            if not file.is_file():
                return error(404, "not found")
            return Response(200, file.read_bytes(), ctype)
        if path == "/api/config":
            return json_response(self.config())
        if path == "/api/speakers":
            speakers = [
                {"name": s, "consent": self.store.has_consent(s)} for s in self.store.speakers()
            ]
            return json_response({"speakers": speakers})
        if path == "/api/session":
            return json_response(self.session(query.get("speaker", ""), query.get("lang", "")))
        if path == "/api/audio":
            take = query.get("take")
            wav = self.store.wav_path(
                query.get("speaker", ""),
                query.get("lang", ""),
                query.get("id", ""),
                int(take) if take and take.isdigit() else None,
            )
            if not wav.is_file():
                return error(404, "no recording")
            return Response(200, wav.read_bytes(), "audio/wav")
        return error(404, "not found")

    def config(self) -> dict[str, Any]:
        return {
            "langs": [{"code": code, **meta} for code, meta in LANGS.items()],
            "thresholds": THRESHOLDS,
            "warnings": WARNINGS,
            "limits": {"max_seconds": MAX_SECONDS, "max_bytes": MAX_BYTES},
            "break_after_minutes": BREAK_AFTER_MINUTES,
            "consent": CONSENT_TEXT,
            "label_reasons": LABEL_REASONS,
            "edit_max": EDIT_MAX,
        }

    def script(self, lang: str) -> Script:
        """Re-read on every request: the owner may add lines while the server runs."""
        return load_script(self.paths.scripts, check_lang(lang), eval_exclusions(self.paths.evals))

    def script_for(self, speaker: str, lang: str) -> Script:
        """The script with this speaker's own edits of corpus lines (R-13)."""
        exclusions = eval_exclusions(self.paths.evals)
        script = load_script(self.paths.scripts, check_lang(lang), exclusions)
        return apply_edits(script, self.store.edits(speaker, lang), exclusions)

    def session(self, speaker: str, lang: str) -> dict[str, Any]:
        script = self.script_for(speaker, lang)
        consent = self.store.consent(speaker)
        status = self.store.line_status(speaker, lang)
        lines: list[dict[str, Any]] = []
        accepted_seconds = 0.0
        done = 0
        for line in script.lines:
            entry = status.get(line.id, {})
            accepted = entry.get("accepted")
            takes = entry.get("takes", [])
            row = line.to_json()
            row["status"] = entry.get("status", "new")
            row["takes"] = [
                {"take": t["take"], "kept": bool(t.get("file")), "warnings": t["warnings"]}
                for t in takes
            ]
            row["accepted"] = (
                None
                if accepted is None
                else {
                    "take": accepted["take"],
                    "duration_s": accepted["duration_s"],
                    "warnings": accepted["warnings"],
                    "qc": accepted.get("qc"),
                    "text_changed": accepted["text"] != line.text,
                }
            )
            skip = entry.get("skip")
            row["skip_reason"] = skip["reason"] if skip and row["status"] == "skipped" else None
            if accepted is not None:
                accepted_seconds += float(accepted["duration_s"])
            if line.excluded is None and row["status"] in ("accepted", "skipped"):
                done += 1
            lines.append(row)
        recordable = len(script.recordable)
        return {
            "speaker": speaker,
            "lang": lang,
            "consent": consent,
            "consent_ok": self.store.has_consent(speaker),
            "lines": lines,
            "problems": script.problems,
            "progress": {
                "done": done,
                "total": recordable,
                "accepted": sum(1 for row in lines if row["status"] == "accepted"),
                "skipped": sum(1 for row in lines if row["status"] == "skipped"),
                "accepted_minutes": round(accepted_seconds / 60, 2),
            },
        }

    # POST ---------------------------------------------------------------------------------
    def _post(
        self, path: str, query: Mapping[str, str], headers: Mapping[str, str], body: bytes
    ) -> Response:
        if path == "/api/take":
            if not headers.get("content-type", "").startswith("audio/wav"):
                return error(415, "send the take as audio/wav")
            return self._take(query, body)
        if not headers.get("content-type", "").startswith("application/json"):
            return error(415, "send JSON")
        try:
            data = json.loads(body or b"{}")
        except json.JSONDecodeError:
            return error(400, "bad JSON")
        if not isinstance(data, dict):
            return error(400, "bad JSON")
        speaker = str(data.get("speaker", ""))
        if path == "/api/consent":
            answers = data.get("answers")
            if not isinstance(answers, dict):
                return error(400, "answers missing")
            credit = data.get("credit_name")
            self.store.speaker_dir(speaker)  # validates the name before anything is written
            record = self.store.save_consent(
                speaker, answers, credit if isinstance(credit, str) else None
            )
            return json_response({"consent": record})
        line = self._line(speaker, str(data.get("lang", "")), str(data.get("id", "")))
        if path == "/api/accept":
            take = data.get("take")
            if not isinstance(take, int) or take < 1:
                return error(400, "take must be a take number")
            return json_response({"accepted": self.store.accept(speaker, line, take)})
        if path == "/api/skip":
            reason = data.get("reason", "")
            label = data.get("label")
            record = self.store.skip(
                speaker,
                line,
                reason if isinstance(reason, str) else "",
                label if isinstance(label, str) else None,
            )
            return json_response({"skipped": record})
        if path == "/api/edit":
            text = data.get("text")
            if not isinstance(text, str):
                return error(400, "text missing")
            exclusions = eval_exclusions(self.paths.evals)
            if (
                apply_edits(Script(lang=line.lang, lines=[line]), {line.id: text}, exclusions)
                .lines[0]
                .excluded
                and not line.excluded
            ):
                return error(409, "that text is in the Nandi clean eval set; it can't be recorded")
            return json_response({"edit": self.store.edit(speaker, line, text)})
        return error(404, "not found")

    def _line(self, speaker: str, lang: str, line_id: str) -> ScriptLine:
        line = self.script_for(speaker, lang).get(line_id)
        if line is None:
            raise StoreError("no such line in the script", status=404)
        return line

    def _take(self, query: Mapping[str, str], body: bytes) -> Response:
        speaker = query.get("speaker", "")
        self.store.speaker_dir(speaker)
        line = self._line(speaker, query.get("lang", ""), query.get("id", ""))
        if not self.store.has_consent(speaker):
            return error(403, "consent_required: confirm the consent form first")
        pcm = parse_wav(body)
        qc = analyse(pcm.samples, pcm.rate, line.text)
        # Re-encode what was parsed, so the stored file is exactly 16-bit mono PCM.
        record = self.store.add_take(
            speaker, line, encode_wav(pcm.samples, pcm.rate), pcm.rate, qc, query.get("device", "")
        )
        return json_response({"take": record}, status=201)


class _Handler(BaseHTTPRequestHandler):
    app: StudioApp
    server_version = "TamkaStudio/1"
    sys_version = ""

    def _run(self, method: str) -> None:
        headers = {k.lower(): v for k, v in self.headers.items()}
        body = b""
        if method == "POST":
            length = headers.get("content-length", "")
            if not length.isdigit():
                self._send(error(411, "Content-Length required"))
                return
            if int(length) > self.app.body_limit(self.path):
                self._send(error(413, "request too large"))
                return
            body = self.rfile.read(int(length))
        self._send(self.app.handle(method, self.path, headers, body), head=method == "HEAD")

    def _send(self, response: Response, head: bool = False) -> None:
        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(response.body)))
        for name, value in {**SECURITY_HEADERS, **response.headers}.items():
            self.send_header(name, value)
        self.end_headers()
        if not head:
            self.wfile.write(response.body)

    def do_GET(self) -> None:
        self._run("GET")

    def do_HEAD(self) -> None:
        self._run("HEAD")

    def do_POST(self) -> None:
        self._run("POST")

    def log_message(self, format: str, *args: Any) -> None:
        # Paths only (they carry no audio); quiet for the static files.
        if not self.path.startswith("/static/"):
            sys.stderr.write(f"{self.log_date_time_string()} {format % args}\n")


def bind(paths: StudioPaths, port: int = DEFAULT_PORT, tries: int = 20) -> ThreadingHTTPServer:
    """A server on 127.0.0.1, on `port` or the next free one."""
    last: OSError | None = None
    for candidate in range(port, port + tries):
        app = StudioApp(paths, candidate)
        handler = type("StudioHandler", (_Handler,), {"app": app})
        try:
            server = ThreadingHTTPServer((HOST, candidate), handler)
        except OSError as exc:  # in use
            last = exc
            continue
        server.daemon_threads = True
        return server
    raise OSError(f"no free port in {port}-{port + tries - 1} on {HOST}") from last


def serve(paths: StudioPaths, port: int = DEFAULT_PORT) -> None:
    server = bind(paths, port)
    host, actual = server.server_address[:2]
    if host != HOST or server.socket.family != socket.AF_INET:  # never 0.0.0.0
        server.server_close()
        raise RuntimeError(f"refusing to serve on {host!r}")
    print(f"Tamka voice studio: http://{HOST}:{actual}  (this computer only; Ctrl+C stops it)")
    print(f"Recordings go to {paths.recordings}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
