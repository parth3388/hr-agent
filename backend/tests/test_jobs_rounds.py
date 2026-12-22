import pytest

DEFAULT_NAMES = ["Online Exam", "Technical Interview", "HR Interview"]


def test_create_job_default_rounds(make_job):
    job = make_job()
    assert [r["name"] for r in job["rounds"]] == DEFAULT_NAMES
    assert [r["position"] for r in job["rounds"]] == [1, 2, 3]
    assert [r["round_type"] for r in job["rounds"]] == ["exam", "technical_interview", "hr_interview"]


def test_create_job_custom_rounds_keep_order(make_job):
    job = make_job(rounds=[{"round_type": "hr_interview"}, {"round_type": "exam", "name": "Coding Test"}])
    assert [(r["position"], r["round_type"], r["name"]) for r in job["rounds"]] == [
        (1, "hr_interview", "HR Interview"),
        (2, "exam", "Coding Test"),
    ]


def test_blank_round_name_falls_back_to_default(make_job):
    job = make_job(rounds=[{"round_type": "exam", "name": "   "}])
    assert job["rounds"][0]["name"] == "Online Exam"


@pytest.mark.parametrize(
    "rounds",
    [[], [{"round_type": "exam"}] * 7, [{"round_type": "coding"}]],
    ids=["zero", "seven", "unknown_type"],
)
def test_rounds_validation(client, rounds):
    r = client.post("/jobs", json={"title": "T", "description_text": "d", "rounds": rounds})
    assert r.status_code == 422
    assert client.get("/jobs").json() == []


def test_get_job_includes_rounds(client, make_job):
    job = make_job()
    got = client.get(f"/jobs/{job['job_id']}").json()
    assert len(got["rounds"]) == 3
    assert client.get("/jobs").json()[0]["rounds"] == got["rounds"]
