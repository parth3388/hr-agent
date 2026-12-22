def test_selected_and_rejected_counted(client, db, make_job, make_candidate):
    job = make_job()
    a = make_candidate(job["job_id"], name="A", email="a@example.com")
    b = make_candidate(job["job_id"], name="B", email="b@example.com")
    c = make_candidate(job["job_id"], name="C", email="c@example.com")
    a.pipeline_status, b.pipeline_status, c.pipeline_status = "selected", "rejected", "in_round"
    db.commit()
    body = client.get("/analytics/dashboard").json()
    funnel = body.get("pipeline", body)
    assert funnel["offer_sent"] == 1
    assert funnel["rejected"] == 1
