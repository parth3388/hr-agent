def test_jobs_list_starts_empty(client):
    assert client.get("/jobs").json() == []
