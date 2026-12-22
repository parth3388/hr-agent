import pytest

from app import models
from app.config import settings
from tests.test_onboarding import _day, _job_with_details, _selected

PDF = b"%PDF-1.4\n% test document\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
ALL_TYPES = ("id_proof", "address_proof", "education_certificate", "pan_card")


@pytest.fixture(autouse=True)
def _upload_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def hire(client, db, as_user):
    """An onboarding whose offer was accepted; returns (onboarding_id, candidate client)."""
    job = _job_with_details(client)
    _, ob = _selected(client, db, job["job_id"])
    me = as_user("candidate", "ann@example.com")
    assert me.post(f"/onboardings/{ob['onboarding_id']}/accept", json={"joining_date": _day(5)}).status_code == 200
    return ob["onboarding_id"]


def _upload(c, oid, doc_type="id_proof", name="id.pdf", data=PDF):
    return c.post(f"/onboardings/{oid}/documents", data={"doc_type": doc_type},
                  files={"file": (name, data, "application/octet-stream")})


def _hr(as_user):
    return as_user("hr_admin", "hr@example.com")


def test_upload_and_download(hire, as_user, _upload_dir):
    me = as_user("candidate", "ann@example.com")
    r = _upload(me, hire, name="my aadhaar.pdf")
    assert r.status_code == 200, r.text
    docs = r.json()["documents"]
    assert [(d["doc_type"], d["status"], d["filename"]) for d in docs] == [("id_proof", "uploaded", "my aadhaar.pdf")]
    assert (_upload_dir / str(hire) / "id_proof.pdf").read_bytes() == PDF

    got = me.get(f"/onboardings/{hire}/documents/id_proof")
    assert got.status_code == 200 and got.content == PDF
    assert got.headers["content-type"] == "application/pdf"
    assert got.headers["x-content-type-options"] == "nosniff"
    assert _hr(as_user).get(f"/onboardings/{hire}/documents/id_proof").status_code == 200
    assert as_user("candidate", "other@example.com").get(f"/onboardings/{hire}/documents/id_proof").status_code == 403
    assert _hr(as_user).get(f"/onboardings/{hire}/documents/pan_card").status_code == 404

    # a PNG replaces the PDF; the old file is removed
    assert _upload(me, hire, name="id.png", data=PNG).status_code == 200
    assert not (_upload_dir / str(hire) / "id_proof.pdf").exists()
    assert me.get(f"/onboardings/{hire}/documents/id_proof").headers["content-type"] == "image/png"


def test_upload_rejects_bad_type_and_big_file(hire, as_user, _upload_dir):
    me = as_user("candidate", "ann@example.com")
    assert _upload(me, hire, name="virus.exe", data=b"MZ\x90\x00").status_code == 400
    assert _upload(me, hire, name="fake.pdf", data=b"<html>not a pdf</html>").status_code == 400
    assert _upload(me, hire, name="photo.jpg", data=PNG).status_code == 400  # content must match extension
    assert _upload(me, hire, doc_type="passport_photo").status_code == 400
    big = PDF + b"0" * (5 * 1024 * 1024)
    assert _upload(me, hire, name="big.pdf", data=big).status_code == 413
    assert _upload(me, hire, name="ok.jpeg", data=JPG).status_code == 200  # jpeg works
    docs = me.get("/my-onboarding").json()[0]["documents"]
    assert [d["doc_type"] for d in docs] == ["id_proof"]
    assert sorted(p.name for p in (_upload_dir / str(hire)).iterdir()) == ["id_proof.jpg"]


def test_upload_before_accept_is_409(client, db, as_user, _upload_dir):
    job = _job_with_details(client)
    _, ob = _selected(client, db, job["job_id"])
    me = as_user("candidate", "ann@example.com")
    assert _upload(me, ob["onboarding_id"]).status_code == 409
    me.post(f"/onboardings/{ob['onboarding_id']}/decline", json={})
    assert _upload(me, ob["onboarding_id"]).status_code == 409
    assert not any(_upload_dir.iterdir())


def test_reject_emails_reason_and_reupload_resets(hire, as_user, sent):
    me = as_user("candidate", "ann@example.com")
    _upload(me, hire, doc_type="pan_card", name="pan.jpg", data=JPG)
    hr = _hr(as_user)
    assert hr.post(f"/onboardings/{hire}/documents/pan_card/reject", json={"reason": "  "}).status_code == 422
    sent.clear()
    r = hr.post(f"/onboardings/{hire}/documents/pan_card/reject", json={"reason": "Photo is blurry"})
    assert r.status_code == 200
    doc = r.json()["documents"][0]
    assert doc["status"] == "rejected" and doc["reject_reason"] == "Photo is blurry"
    assert [(to, "Photo is blurry" in body) for to, _, body in sent] == [("ann@example.com", True)]

    me = as_user("candidate", "ann@example.com")
    doc = _upload(me, hire, doc_type="pan_card", name="pan2.jpg", data=JPG).json()["documents"][0]
    assert doc["status"] == "uploaded" and doc["reject_reason"] is None and doc["filename"] == "pan2.jpg"
    _hr(as_user).post(f"/onboardings/{hire}/documents/pan_card/reject", json={"reason": "Wrong card"})
    assert len(sent) == 2 and "Wrong card" in sent[1][2]  # a second rejection emails again


def test_all_four_approved_verifies(hire, as_user, sent, db):
    me = as_user("candidate", "ann@example.com")
    for t in ALL_TYPES:
        assert _upload(me, hire, doc_type=t).status_code == 200
    hr = _hr(as_user)
    for t in ALL_TYPES[:3]:
        assert hr.post(f"/onboardings/{hire}/documents/{t}/approve").json()["status"] == "offer_accepted"
    sent.clear()
    r = hr.post(f"/onboardings/{hire}/documents/pan_card/approve")
    assert r.json()["status"] == "documents_verified"
    assert len(sent) == 1 and sent[0][0] == "ann@example.com" and "verified" in sent[0][1].lower()
    assert hr.post(f"/onboardings/{hire}/documents/pan_card/approve").status_code == 409
    assert hr.post(f"/onboardings/{hire}/documents/missing_doc/approve").status_code == 404
    me = as_user("candidate", "ann@example.com")
    assert _upload(me, hire, doc_type="pan_card").status_code == 409  # approved documents are final


def test_joined_hire_stays_joined_when_documents_complete(hire, as_user, db):
    me = as_user("candidate", "ann@example.com")
    for t in ALL_TYPES:
        _upload(me, hire, doc_type=t)
    ob = db.get(models.Onboarding, hire)
    ob.status = "joined"
    db.commit()
    hr = _hr(as_user)
    for t in ALL_TYPES:
        last = hr.post(f"/onboardings/{hire}/documents/{t}/approve")
    assert last.json()["status"] == "joined"


def test_hr_only_review(hire, as_user):
    me = as_user("candidate", "ann@example.com")
    _upload(me, hire)
    assert me.post(f"/onboardings/{hire}/documents/id_proof/approve").status_code == 403
    assert me.post(f"/onboardings/{hire}/documents/id_proof/reject", json={"reason": "x"}).status_code == 403
    assert _upload(as_user("candidate", "other@example.com"), hire).status_code == 403
