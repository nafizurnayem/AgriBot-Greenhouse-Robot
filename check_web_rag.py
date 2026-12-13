from __future__ import annotations

from web_app import app


def main() -> None:
    client = app.test_client()

    status = client.get("/api/rag/status")
    assert status.status_code == 200
    payload = status.get_json()
    assert not payload["index_errors"]
    assert payload["ready"] == (payload["indexed_chunks"] > 0)

    reloaded = client.post("/api/rag/reload")
    assert reloaded.status_code == 200
    assert reloaded.get_json()["ready"] == payload["ready"]

    health = client.get("/health")
    assert health.status_code == 200
    assert health.get_json()["chat"]["treatment_rag"]["ready"] == payload["ready"]

    app_page = client.get("/")
    assert app_page.status_code == 200 and b"/static/app/app.js" in app_page.data
    script = client.get("/static/app/app.js")
    assert script.status_code == 200
    assert b"/api/chat" in script.data and b"Assistant" in script.data

    for message in ("hi", "hlw", "thanks"):
        response = client.post("/api/chat", json={"message": message, "language": "auto"})
        assert response.status_code == 200
        assert response.get_json()["chat_route"] == "friendly_chat"
    assert client.post("/api/chat", json={"message": "hi", "inspection_id": "missing"}).status_code == 404
    assert client.post("/api/chat", json=[]).status_code == 400
    assert client.post("/api/chat", json={"message": ""}).status_code == 400

    print("PASS: RAG status/reload API, health exposure, app assistant wiring and chat API")


if __name__ == "__main__":
    main()
