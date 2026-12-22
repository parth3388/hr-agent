def test_jobs_list_starts_empty(client):
    assert client.get("/jobs").json() == []


def test_health_endpoint(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}
