"""Read-only, bounded projection of ONE synthetic order. No transports or credentials."""
import contextlib
import json
import os
import sqlite3
import stat
from pathlib import Path

ROOTS = {"demo": ".ai-workflow-assistant-demo"}
KINDS = ("incoming", "draft", "additional")
DELIVERY = {"not_sent", "smtp_accepted", "delivery_unknown", "received_verified"}
RESPONSE = {"awaiting_reply", "test_needs_revision", "test_confirmed"}
MODELS = {"demo": "fixture-replay"}
SOURCE_SHA = "04739f7c22e2e4804656da7490c5928aacc470bf48bf37ac8907378990983778"

def private(path, directory=False):
    st = path.lstat()
    if st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError("unsafe_permissions")
    if directory:
        if not stat.S_ISDIR(st.st_mode):
            raise ValueError("not_directory")
    elif not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise ValueError("not_private_regular_file")

def read_status(root, mode):
    if mode not in ROOTS:
        raise ValueError("invalid_mode")
    result = {"synthetic": True, "mode": mode, "simulated_transports": mode == "demo",
              "source": "current_database", "state": "not_initialized", "application_number": None,
              "documents": {kind: False for kind in KINDS}, "complete": False}
    root = Path(root)
    if not root.exists() and not root.is_symlink():
        return result
    private(root, True)
    path = root / "pilot.sqlite"
    if not path.exists() and not path.is_symlink():
        return result
    private(path)
    for suffix in ("-journal", "-wal", "-shm"):
        p = root / ("pilot.sqlite" + suffix)
        if p.exists() or p.is_symlink():
            private(p)
    with contextlib.closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        job = db.execute("SELECT model, phase, source_sha FROM model_job WHERE id=1").fetchone()
        row = db.execute("SELECT application_number, CASE WHEN length(extracted_json)<=16000 THEN extracted_json ELSE NULL END, delivery, response FROM shipment WHERE id=1").fetchone()
        files = db.execute("SELECT kind, disk_verified FROM files").fetchall()
        db.rollback()
    if job is not None and (job[0] != MODELS[mode] or job[1] not in ("pending","validated","blocked") or job[2] != SOURCE_SHA):
        raise ValueError("unexpected_model_state")
    if not row:
        if files or (job and job[1] == "validated"):
            raise ValueError("inconsistent_state")
        result["state"] = "awaiting_new" if job is None else "model_" + job[1]
        return result
    if row[0] != "DEMO-001" or not row[1] or not job or job[1] != "validated":
        raise ValueError("outside_synthetic_scope")
    x = json.loads(row[1])
    if (x["synthetic"] is not True or x["signed"] is not False
        or x["application_number"] != "DEMO-001" or x["customer"] != "Тестовая компания Альфа"
        or x["carrier"] != "Тестовая компания Бета" or x["loading"]["city"] != "Москва"
        or x["unloading"]["city"] != "Казань" or x["price"]["amount"] != 65000
        or x["price"]["currency"] != "RUB"):
        raise ValueError("outside_synthetic_scope")
    if row[2] not in DELIVERY or row[3] not in RESPONSE:
        raise ValueError("unknown_status")
    if len(files) > len(KINDS) or any(k not in KINDS or v not in (0,1) for k,v in files) or len(dict(files)) != len(files):
        raise ValueError("unknown_document")
    result["documents"].update({kind: bool(verified) for kind,verified in files})
    result.update(state="registered", application_number=row[0], customer=x["customer"], carrier=x["carrier"],
                  loading_city=x["loading"]["city"], unloading_city=x["unloading"]["city"], price_rub=65000,
                  delivery=row[2], response=row[3], model=job[0],
                  complete=row[2]=="received_verified" and row[3]=="test_confirmed" and all(result["documents"].values()))
    return result
