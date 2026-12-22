def test_jobs_list_starts_empty(client):
    assert client.get("/jobs").json() == []


def test_health_endpoint(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_cors_origins_include_https_domain():
    from app.config import cors_origins

    origins = cors_origins(frontend_url="http://localhost:8080", domain="3-110-124-214.sslip.io")
    assert "https://3-110-124-214.sslip.io" in origins
    assert "http://localhost:8080" in origins
    assert cors_origins(frontend_url="http://localhost:8080", domain="") == ["http://localhost:8080", "http://127.0.0.1:8080"]
