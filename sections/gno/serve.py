#!/usr/bin/env python3
"""Serve the read-only proposal inspector locally, without external dependencies."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import subprocess
import sys
from threading import BoundedSemaphore
from urllib.parse import parse_qs, urlsplit
import importlib.util

# The file-based import also works in a test harness loaded by absolute path.
_API = importlib.util.spec_from_file_location("inspector_api_v1", Path(__file__).resolve().parent / "engine" / "api_v1.py")
api = importlib.util.module_from_spec(_API)
_API.loader.exec_module(api)

ROOT = Path(__file__).resolve().parent
UI = ROOT / "ui"
ENGINE = ROOT / "engine" / "validator_inspector.py"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/inspector.js": ("inspector.js", "text/javascript; charset=utf-8"),
}
SLOTS = BoundedSemaphore(2)


class Handler(BaseHTTPRequestHandler):
    def write_result(self, code, content_type, payload):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self';"
                         " base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def answer(self, code, data):
        self.write_result(code, "application/json; charset=utf-8",
                          json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode())

    def log_request(self, code="-", size="-"):
        # Never include a voter's custom group and threshold in request logs.
        self.log_message("%s %s %s", self.command, self.path.partition("?")[0], code)

    def versioned(self, url):
        proposal = None
        args = None
        try:
            query = parse_qs(url.query, keep_blank_values=True, strict_parsing=True,
                             max_num_fields=23, errors="strict")
            if url.path == "/v1/validators":
                if query:
                    raise ValueError
            else:
                ids = query.get("proposal", [])
                if len(ids) != 1 or not re.fullmatch(r"[1-9][0-9]{0,8}", ids[0]):
                    raise ValueError
                proposal = int(ids[0])
                if (set(query) - {"proposal", "threshold", "group", "signer"}
                        or len(query.get("threshold", [])) != 1 or len(query.get("group", [])) != 1):
                    raise ValueError
                args = {"proposal": proposal, "group": query["group"][0],
                        "threshold": query["threshold"][0], "signers": query.get("signer", [])}
                api.request_rule(args["group"], args["threshold"], args["signers"])
        except api.Unknown as exc:
            self.answer(400, api.refusal(str(exc), proposal))
            return
        except ValueError:
            self.answer(400, api.refusal("Invalid or repeated request parameters.", proposal))
            return

        if not SLOTS.acquire(blocking=False):
            self.answer(503, api.refusal("Inspector busy. Please retry.", proposal))
            return
        try:
            p = subprocess.run([sys.executable, str(ENGINE.with_name("api_v1.py"))],
                               input=json.dumps(args), capture_output=True, text=True,
                               timeout=70, cwd=ROOT, check=True)
            data = json.loads(p.stdout)
            if not isinstance(data, dict) or data.get("schema_version") != api.SCHEMA:
                raise ValueError
            if data.get("status") in ("unknown", "unsupported"):
                self.answer(200, api.refusal(data["reason"], proposal, data["status"]))
                return
            if args is None:
                if data.get("status") != "available" or not data.get("validators"):
                    raise ValueError
            elif (data.get("status") != "scenario" or data.get("proposal_id") != proposal
                  or data.get("decision") not in api.DECISIONS
                  or data.get("rule", {}).get("group") != args["group"]):
                raise ValueError
            self.answer(200, data)
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, AttributeError, TypeError) as exc:
            if isinstance(exc, subprocess.CalledProcessError):
                print("Validator engine diagnostic:", (exc.stderr or "")[:950], file=sys.stderr, flush=True)
            self.answer(503, api.refusal("Evidence engine unavailable.", proposal))
        finally:
            SLOTS.release()

    def submission_access(self, url):
        proposal = None

        def refuse(code, reason, status="unknown"):
            sources = [{"label":"Official GovDAO proposal",
                        "url":"https://gno.land/r/gov/dao:"+str(proposal)}] if proposal is not None else []
            data = {"schema_version":"1.0", "status":status, "reason":reason, "sources":sources}
            if proposal is not None:
                data["proposal_id"] = proposal
            self.answer(code, data)

        try:
            query = parse_qs(url.query, keep_blank_values=True, strict_parsing=True,
                             max_num_fields=1, errors="strict")
            if query:
                ids = query.get("proposal", [])
                if set(query)!={"proposal"} or len(ids)!=1 or not re.fullmatch(r"[1-9][0-9]{0,8}", ids[0]):
                    raise ValueError
                proposal = int(ids[0])
        except ValueError:
            refuse(400, "Use no parameters for current access or a single positive proposal ID.")
            return
        if not SLOTS.acquire(blocking=False):
            refuse(503, "Inspector busy. Please retry.")
            return
        try:
            checked = subprocess.run([sys.executable, str(ENGINE.with_name("submission_access.py"))],
                                     input=json.dumps(proposal),capture_output=True,text=True,
                                     timeout=70,cwd=ROOT,check=True)
            data = json.loads(checked.stdout)
            if not isinstance(data,dict) or data.get("schema_version")!="1.0" or data.get("proposal_id")!=proposal:
                raise ValueError
            status = data.get("status")
            if status in ("unknown", "unsupported"):
                refuse(200, data["reason"],status)
                return
            if (status!=("observed" if proposal is None else "scenario")
                    or "current" not in data
                    or ("projected" in data)!=(proposal is not None)):
                raise ValueError
            self.answer(200,data)
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
            refuse(503,"Submission-access evidence engine unavailable.")
        finally:
            SLOTS.release()

    def admission_preflight(self, url):
        candidate = None

        def refuse(code, reason):
            data = {"schema_version":"1.0", "status":"unknown", "candidate_gate":"cannot_verify",
                    "reason":reason, "sources":[]}
            if candidate is not None:
                data["candidate"] = candidate
            self.answer(code,data)

        try:
            query = parse_qs(url.query, keep_blank_values=True, strict_parsing=True,
                             max_num_fields=1, errors="strict")
            choices = query.get("candidate",[])
            if set(query)!={"candidate"} or len(choices)!=1 or not re.fullmatch(r"g1[a-z0-9]{38}",choices[0]):
                raise ValueError
            candidate = api.engine["address"](choices[0])
        except (ValueError,api.Unknown):
            refuse(400,"Use exactly one valid lowercase Gno candidate address.")
            return
        if not SLOTS.acquire(blocking=False):
            refuse(503,"Inspector busy. Please retry.")
            return
        try:
            child = subprocess.run([sys.executable,str(ENGINE.with_name("admission_preflight.py"))],
                                   input=json.dumps(candidate),capture_output=True,text=True,
                                   timeout=70,cwd=ROOT,check=True)
            data = json.loads(child.stdout)
            if not isinstance(data,dict) or data.get("schema_version")!="1.0" or data.get("candidate")!=candidate:
                raise ValueError
            if data.get("status")=="unknown" and data.get("candidate_gate")=="cannot_verify":
                refuse(200,data["reason"])
                return
            if (data.get("status")!="scenario" or data.get("hypothesis")!="admit_to_t1_keep_allowlist"
                    or data.get("candidate_gate") not in ("would_pass","would_be_blocked","already_t1")
                    or "current" not in data or "projected" not in data):
                raise ValueError
            self.answer(200,data)
        except (OSError,subprocess.SubprocessError,ValueError,TypeError,KeyError,AttributeError):
            refuse(503,"Admission-preflight evidence engine unavailable.")
        finally:
            SLOTS.release()

    def do_GET(self):
        try:
            url = urlsplit(self.path)
        except ValueError:
            self.answer(400, {"status": "unknown", "reason": "invalid request"})
            return
        if url.path == "/v1/admission-preflight":
            self.admission_preflight(url)
            return
        if url.path == "/v1/submission-access":
            self.submission_access(url)
            return
        if url.path in ("/v1/inspect", "/v1/validators"):
            self.versioned(url)
            return
        if url.path in STATIC:
            file, mime = STATIC[url.path]
            try:
                self.write_result(200, mime, (UI / file).read_bytes())
            except OSError:
                self.answer(404, {"status": "unknown", "reason": "asset unavailable"})
            return
        if url.path != "/inspect":
            self.answer(404, {"status": "unknown", "reason": "route not found"})
            return

        try:
            query = parse_qs(url.query, keep_blank_values=True, strict_parsing=True, max_num_fields=2)
        except ValueError:
            query = {}
        ids, heights = query.get("proposal", []), query.get("height", [])
        if (set(query) - {"proposal", "height"} or len(ids) != 1
                or not re.fullmatch(r"[1-9][0-9]{0,8}", ids[0])
                or (heights and (len(heights) != 1 or not re.fullmatch(r"[1-9][0-9]{0,9}", heights[0])))):
            self.answer(400, {"status": "unknown", "reason": "invalid proposal or height"})
            return

        id = int(ids[0])
        if not SLOTS.acquire(blocking=False):
            self.answer(503, {"proposal_id":id, "status":"unknown", "reason":"inspector busy"})
            return
        try:
            command = [sys.executable, str(ENGINE), ids[0]]
            if heights:
                command += ["--height", heights[0]]
            completed = subprocess.run(command, capture_output=True, text=True, timeout=70, cwd=ROOT,
                                       check=False)
            data = json.loads(completed.stdout)
            if not isinstance(data, dict) or type(data.get("proposal_id")) is not int or data["proposal_id"] != id:
                raise ValueError("mismatched proposal")
            if data.get("status") not in ("scenario", "unsupported", "unknown"):
                raise ValueError("unsupported status")
            if data["status"] == "scenario" and completed.returncode != 0:
                raise ValueError("engine reported a failure")
            self.answer(200, data)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            self.answer(503, {"proposal_id":id, "status":"unknown", "reason":"evidence engine unavailable"})
        finally:
            SLOTS.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    ip = "127.0.0.1"
    server = ThreadingHTTPServer((ip, args.port), Handler)
    print(f"Proposal Inspector: http://{ip}:{server.server_address[1]}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
