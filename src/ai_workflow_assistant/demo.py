"""Offline-only demo runner. No real mail, cloud inference or Yandex requests."""
import argparse
import contextlib
import fcntl
import json
import os
import sys
import tempfile
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from pathlib import Path
from . import workflow, view

ROOT = Path.home() / ".ai-workflow-assistant-demo"
ACCOUNT = "pilot@example.invalid"  # fictional envelope; never sent over network
DUMMY = "offline-demo-not-a-credential"
SOURCE = (workflow.BASE / "test_order.txt").read_bytes()
VALIDITY = 11

class Replay:
    MODEL = "fixture-replay"
    @staticmethod
    def extract_once(data):
        if workflow.sha(data) != workflow.SOURCE_SHA:
            raise workflow.Stop("outside_demo_scope")
        return json.loads((workflow.BASE / "fixtures/001_expected.json").read_text(encoding="utf-8"))

def read_file(path):
    workflow.private(path)
    with path.open("rb") as f:
        data = f.read(workflow.MAX_MAIL + 1)
    if len(data) > workflow.MAX_MAIL:
        raise workflow.Stop("oversize_demo_file")
    return data

def write_once(path, data):
    """Atomic no-overwrite publication; identical already-written bytes are OK."""
    workflow.private(path.parent, True)
    if path.exists() or path.is_symlink():
        if read_file(path) != data:
            raise workflow.Stop("existing_demo_file_mismatch")
        return
    fd, temp = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temp, path)
        os.unlink(temp)
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)

class LocalDisk:
    def __init__(self, root, marker):
        self.root = root / "simulated_disk"
        self.folder = "app:/WorkflowDemo_" + marker
    def mkdir(self, path):
        if path != self.folder:
            raise workflow.Stop("outside_demo_disk_scope")
        self.root.mkdir(mode=0o700, exist_ok=True)
        workflow.private(self.root, True)
    def path(self, path):
        self.mkdir(self.folder)
        for name in workflow.NAMES.values():
            if path == self.folder + "/" + name:
                return self.root / name
        raise workflow.Stop("outside_demo_disk_scope")
    def put(self, path, data):
        write_once(self.path(path), data)
        self.verify(path, data)
    def verify(self, path, data):
        if read_file(self.path(path)) != data:
            raise workflow.Stop("simulated_disk_hash_mismatch")

class LocalSMTP:
    def __init__(self, root):
        self.path = root / "simulated_outgoing.eml"
    def send_message(self, msg, from_addr, to_addrs):
        if from_addr != ACCOUNT or to_addrs != [ACCOUNT]:
            raise workflow.Stop("outside_demo_recipient_scope")
        write_once(self.path, msg.as_bytes(policy=policy.SMTP))
        return {}

def source_message(marker):
    msg = EmailMessage(policy=policy.SMTP)
    msg["From"] = msg["To"] = ACCOUNT
    msg["Subject"] = workflow.source_subject(marker)
    msg["Message-ID"] = "<demo-source@invalid.example>"
    msg.set_content("OFFLINE SYNTHETIC DEMO")
    msg.add_attachment(SOURCE, maintype="application", subtype="octet-stream", filename="test_order.txt")
    return msg

def response_message(marker, command, suffix, add=False):
    msg = EmailMessage(policy=policy.SMTP)
    msg["From"] = msg["To"] = ACCOUNT
    msg["Subject"] = "Re: " + workflow.out_subject(marker)
    msg["Message-ID"] = "<demo-" + suffix + "@invalid.example>"
    msg["In-Reply-To"] = "<demo-" + marker + "@example.invalid>"
    msg.set_content(command)
    if add:
        msg.add_attachment(workflow.reply.ADD_BYTES, maintype="application", subtype="octet-stream",
                           filename="additional_test.txt")
    return msg

def advance(root):
    os.umask(0o077)
    root.mkdir(mode=0o700, exist_ok=True)
    workflow.private(root, True)
    lockpath = root / "pilot.lock"
    workflow.safe_file(lockpath)
    with lockpath.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with contextlib.closing(workflow.open_db(root)) as db:
            marker = workflow.setup(db, ACCOUNT, DUMMY, VALIDITY)
            disk = LocalDisk(root, marker)
            smtp = LocalSMTP(root)
            record = workflow.single(db, "shipment")
            if not record:
                workflow.process(db, 1, ACCOUNT, marker, source_message(marker), Replay)
                workflow.prepare_draft(db, Replay.MODEL)
                workflow.sync(db, disk)
                return "DRAFT_READY"
            # Safe recovery for interruption after registration or draft preparation.
            workflow.prepare_draft(db, Replay.MODEL)
            workflow.sync(db, disk)
            if record["delivery"] == "not_sent":
                if smtp.path.exists() or smtp.path.is_symlink():
                    raise workflow.Stop("unexpected_prior_outgoing")
                if not workflow.send_once(db, smtp, ACCOUNT, marker, disk):
                    raise workflow.Stop("not_ready")
                return "SIMULATED_SMTP_ACCEPTED"
            if record["delivery"] in ("smtp_accepted", "delivery_unknown"):
                if not smtp.path.exists():
                    raise workflow.Stop("ambiguous_send_no_retry")
                msg = BytesParser(policy=policy.default).parsebytes(read_file(smtp.path))
                workflow.process(db, 2, ACCOUNT, marker, msg, Replay)
                return "SIMULATED_RECEIPT_VERIFIED"
            if record["delivery"] != "received_verified":
                raise workflow.Stop("unknown_delivery_state")
            if record["response"] != "test_confirmed":
                workflow.process(db, 3, ACCOUNT, marker,
                                 response_message(marker, "DEMO CONFIRM", "confirm"), Replay)
                return "SIMULATED_CONFIRMED"
            if not workflow.file_row(db, "additional"):
                workflow.process(db, 4, ACCOUNT, marker,
                                 response_message(marker, "DEMO ADD", "additional", True), Replay)
                workflow.sync(db, disk)
                return "CORE_FLOW_COMPLETE" if workflow.complete(db) else "INCOMPLETE"
            if not workflow.complete(db):
                raise workflow.Stop("incomplete")
            return "ALREADY_COMPLETE"

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["step", "status"])
    args = parser.parse_args()
    try:
        if args.command == "step":
            print("OFFLINE STEP:", advance(ROOT))
        print(json.dumps(view.read_status(ROOT, "demo"), ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print("STOP:", type(exc).__name__)
        return 1

if __name__ == "__main__":
    sys.exit(main())
