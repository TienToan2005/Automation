"""Bảo vệ dữ liệu: vector khuôn mặt mã hóa trong DB, ảnh chụp hết hạn thì xóa, ẩn bớt dữ liệu gửi cho bên thứ ba."""
import json
import os
import time

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text

from app.core import crypto
from app.core.config import settings
from app.core.database import SessionLocal
from app.models import User

EMB = [0.1, -0.2, 0.3]


@pytest.fixture()
def key(monkeypatch):
    monkeypatch.setattr(settings, "data_key", Fernet.generate_key().decode())


def _raw(student_id):
    with SessionLocal() as db:
        return db.execute(text("select face_embedding from users where student_id=:s"), {"s": student_id}).scalar()


# ---------- mã hóa vector ----------
def test_embedding_is_encrypted_in_the_database(client, student, key):
    with SessionLocal() as db:
        u = db.query(User).filter(User.student_id == "B23DCAT286").one()
        u.set_embedding(EMB)
        db.commit()
    raw = _raw("B23DCAT286")
    assert raw.startswith("enc:v1:") and "0.1" not in raw
    with SessionLocal() as db:
        assert db.query(User).filter(User.student_id == "B23DCAT286").one().get_embedding() == EMB


def test_without_a_key_the_embedding_stays_readable_for_backward_compatibility(client, student, monkeypatch):
    monkeypatch.setattr(settings, "data_key", "")
    with SessionLocal() as db:
        u = db.query(User).filter(User.student_id == "B23DCAT286").one()
        u.set_embedding(EMB)
        db.commit()
    assert json.loads(_raw("B23DCAT286")) == EMB


def test_old_plaintext_rows_stay_readable_after_a_key_is_added(client, student, key):
    with SessionLocal() as db:
        db.execute(text("update users set face_embedding=:e where student_id='B23DCAT286'"), {"e": json.dumps(EMB)})
        db.commit()
        assert db.query(User).filter(User.student_id == "B23DCAT286").one().get_embedding() == EMB


def test_startup_migration_encrypts_existing_plaintext_embeddings(client, student, key):
    with SessionLocal() as db:
        db.execute(text("update users set face_embedding=:e where student_id='B23DCAT286'"), {"e": json.dumps(EMB)})
        db.commit()
    assert crypto.encrypt_existing_embeddings() == 1
    assert _raw("B23DCAT286").startswith("enc:v1:")
    assert crypto.encrypt_existing_embeddings() == 0          # chạy lại không làm gì
    with SessionLocal() as db:
        assert db.query(User).filter(User.student_id == "B23DCAT286").one().get_embedding() == EMB


def test_wrong_key_does_not_return_garbage(client, student, key, monkeypatch):
    with SessionLocal() as db:
        u = db.query(User).filter(User.student_id == "B23DCAT286").one()
        u.set_embedding(EMB)
        db.commit()
    monkeypatch.setattr(settings, "data_key", Fernet.generate_key().decode())
    with SessionLocal() as db:
        assert db.query(User).filter(User.student_id == "B23DCAT286").one().get_embedding() is None


def test_login_and_user_api_never_return_the_embedding(admin, student, key):
    r = admin.get("/api/v1/users")
    assert r.status_code == 200 and "embedding" not in r.text and "enc:v1" not in r.text


# ---------- ảnh chụp hết hạn ----------
def test_old_snapshots_are_purged_and_recent_ones_kept(tmp_path, monkeypatch):
    from app.services import retention
    monkeypatch.setattr(retention, "SNAPSHOT_DIR", tmp_path)
    monkeypatch.setattr(settings, "snapshot_retention_days", 30)
    old, new = tmp_path / "old.jpg", tmp_path / "new.jpg"
    old.write_bytes(b"x"); new.write_bytes(b"x")
    ancient = time.time() - 31 * 86400
    os.utime(old, (ancient, ancient))
    assert retention.purge_old_snapshots() == 1
    assert not old.exists() and new.exists()


def test_retention_zero_means_keep_forever(tmp_path, monkeypatch):
    from app.services import retention
    monkeypatch.setattr(retention, "SNAPSHOT_DIR", tmp_path)
    monkeypatch.setattr(settings, "snapshot_retention_days", 0)
    f = tmp_path / "a.jpg"; f.write_bytes(b"x")
    os.utime(f, (1, 1))
    assert retention.purge_old_snapshots() == 0 and f.exists()


# ---------- dữ liệu gửi cho bên thứ ba ----------
def test_student_id_can_be_pseudonymised_for_thingsboard(monkeypatch):
    from app.models import AccessLog, AccessResult
    from app.services import thingsboard
    row = AccessLog(event="face_verify", result=AccessResult.GRANTED, student_id="B23DCAT286", device="cam")
    assert thingsboard._payload(row)["student_id"] == "B23DCAT286"
    monkeypatch.setattr(settings, "thingsboard_anonymize_student_id", True)
    a = thingsboard._payload(row)["student_id"]
    assert a != "B23DCAT286" and len(a) == 12 and a == thingsboard._payload(row)["student_id"]       # ổn định để vẫn thống kê được
