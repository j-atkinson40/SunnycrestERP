"""Inject week 44's REAL Payentry files through the inbound door, locally.

⚠️ **THE REAL FILES NEVER ENTER THE REPOSITORY.** They carry names, clock
times, pay rates and employee numbers. This script reads them from the same
env vars `tests/test_payroll_real_files_local.py` uses and sends their bytes
through a local stub; nothing is written into the tree.

    PAYROLL_EMPLOYEE_HOURS_PDF=~/Downloads/Payentry_Employee_Hours_...pdf \
    PAYROLL_PUNCH_LOCATION=~/Downloads/Sunnycrest_..._Punch_Location.xls \
    DATABASE_URL=postgresql://localhost:5432/note5a_clean \
    SECRET_KEY=... CREDENTIAL_ENCRYPTION_KEY=... \
    PAYROLL_INBOUND_WEBHOOK_SECRET=whsec_... \
      python scripts/walk_payroll_inbound.py --slug backfillco

⚠️ **IT DRIVES THE REAL DOOR, NOT A COPY OF IT.** The webhook is Svix-signed
over the raw body and posted to the running backend; the backend fetches the
attachment bytes from a stub this script serves, because the one thing a unit
test cannot exercise is the whole path through a live process — signature,
provider read, decrypt, detect, import, release.

Point the backend at the stub with `RESEND_API_BASE=http://127.0.0.1:<port>`.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib import error, request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

HOURS_ENV = "PAYROLL_EMPLOYEE_HOURS_PDF"
PUNCH_ENV = "PAYROLL_PUNCH_LOCATION"


def _real(var: str) -> Path:
    raw = os.environ.get(var)
    if not raw:
        sys.exit(f"{var} is not set. It must point at the real export, which "
                 "lives outside this repository.")
    p = Path(raw).expanduser()
    if not p.exists():
        sys.exit(f"{var} points at {p}, which does not exist.")
    return p


class _Stub(BaseHTTPRequestHandler):
    """Serves exactly the two calls the door makes, and nothing else."""

    files: dict[str, bytes] = {}
    body: dict = {}

    def do_GET(self):                                          # noqa: N802
        if "/attachments/" in self.path:
            att = self.path.rsplit("/", 1)[-1]
            data = self.files.get(att)
            if data is None:
                self.send_response(404); self.end_headers(); return
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        payload = json.dumps(self.body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *a):                                 # noqa: D102
        return


def _sign(raw: bytes, secret: str, msg_id: str) -> dict:
    ts = int(time.time())
    key = base64.b64decode(secret.split("_", 1)[1])
    mac = hmac.new(key, f"{msg_id}.{ts}.".encode() + raw, hashlib.sha256)
    return {"svix-id": msg_id, "svix-timestamp": str(ts),
            "svix-signature": "v1," + base64.b64encode(mac.digest()).decode()}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slug", default="backfillco")
    ap.add_argument("--backend", default="http://127.0.0.1:8000")
    ap.add_argument("--port", type=int, default=8777)
    ap.add_argument("--sender", default="reports@payentry.example.com")
    args = ap.parse_args()

    secret = os.environ.get("PAYROLL_INBOUND_WEBHOOK_SECRET")
    if not secret:
        sys.exit("PAYROLL_INBOUND_WEBHOOK_SECRET is not set. The door refuses "
                 "every message without it, which is the point of it.")

    hours = _real(HOURS_ENV).read_bytes()
    punch = _real(PUNCH_ENV).read_bytes()
    print(f"hours  {len(hours):>9,} bytes  sha {hashlib.sha256(hours).hexdigest()[:16]}")
    print(f"punch  {len(punch):>9,} bytes  sha {hashlib.sha256(punch).hexdigest()[:16]}")

    from app.database import SessionLocal
    from app.models.company import Company
    from app.services.payroll import inbound

    db = SessionLocal()
    try:
        company = db.query(Company).filter(Company.slug == args.slug).first()
        if company is None:
            sys.exit(f"no tenant with slug {args.slug}")
        address = inbound.ensure_address(db, company.id)
        inbound.set_allowed_senders(company, [args.sender])
        company.set_setting("payroll_data_enabled", True)
        db.commit()
        to_address = inbound.address_of(address.token)
    finally:
        db.close()
    print(f"address  {to_address}")
    print(f"sender   {args.sender} (allow-listed)")

    email_id = f"em_walk_{int(time.time())}"
    atts = [
        {"id": "att_hours", "filename": "Employee_Hours.pdf",
         "content_type": "application/pdf",
         "content_disposition": "attachment", "content_id": None},
        {"id": "att_punch", "filename": "Punch_Location.xls",
         "content_type": "application/vnd.ms-excel",
         "content_disposition": "attachment", "content_id": None},
    ]
    _Stub.files = {"att_hours": hours, "att_punch": punch}
    _Stub.body = {
        "object": "email", "id": email_id, "from": args.sender,
        "to": [to_address], "received_for": to_address,
        "subject": "Employee Hours and Punch Location",
        "text": "Your scheduled reports are attached.", "html": "",
        "headers": {}, "authentication": {"spf": "pass", "dkim": "pass",
                                          "dmarc": "pass"},
        "attachments": [{**a, "size": len(_Stub.files[a["id"]])}
                        for a in atts],
    }

    srv = HTTPServer(("127.0.0.1", args.port), _Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"stub     http://127.0.0.1:{args.port} "
          "(set RESEND_API_BASE to this on the backend)")

    payload = {"type": "email.received", "created_at": "", "data": {
        "email_id": email_id, "from": args.sender, "to": [to_address],
        "cc": [], "bcc": [], "received_for": to_address,
        "message_id": f"<{email_id}@payentry>", "subject":
        "Employee Hours and Punch Location", "attachments": atts}}
    raw = json.dumps(payload).encode()
    req = request.Request(
        f"{args.backend}/api/v1/payroll-inbound/webhooks/resend", data=raw,
        headers={**_sign(raw, secret, f"svix_{email_id}"),
                 "Content-Type": "application/json"})
    try:
        with request.urlopen(req, timeout=120) as r:
            print("webhook ", r.status, r.read().decode())
    except error.HTTPError as e:
        print("webhook ", e.code, e.read().decode()[:400])
        return 1
    finally:
        srv.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
