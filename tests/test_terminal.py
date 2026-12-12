import pytest


def test_websocket_unauthorized_ticket_fails(client):
    # Invalid ticket
    with client.websocket_connect(
        "/api/v1/terminal/ws",
        subprotocols=["terminal-ticket.invalid_ticket"],
    ) as websocket:
        msg = websocket.receive()
        assert "text" in msg
        assert "unauthorized" in msg["text"].lower()
        
        close_msg = websocket.receive()
        assert close_msg.get("type") in ("websocket.close", "websocket.disconnect")

    # Missing ticket
    with client.websocket_connect("/api/v1/terminal/ws") as websocket:
        msg = websocket.receive()
        assert "text" in msg
        assert "unauthorized" in msg["text"].lower()
        
        close_msg = websocket.receive()
        assert close_msg.get("type") in ("websocket.close", "websocket.disconnect")

@pytest.mark.parametrize("account", ["normal_user", "admin_user"])
def test_terminal_requires_owned_lab(client, request, account):
    headers = request.getfixturevalue(account)["headers"]
    for session_id in ("", "unknown"):
        response = client.post("/api/v1/terminal/ws-ticket", params={"session_id": session_id}, headers=headers)
        assert response.status_code == 404


def test_failed_attach_closes_socket(client, normal_user, monkeypatch):
    from app.api.v1.endpoints import terminal
    uid = normal_user["user"].id
    monkeypatch.setattr(terminal.sandbox_manager, "owns_lab", lambda sid, owner: sid == "test" and owner == uid)
    monkeypatch.setattr(terminal.DockerTerminalSession, "attach_to_lab", lambda self: False)
    ticket = client.post("/api/v1/terminal/ws-ticket?session_id=test", headers=normal_user["headers"]).json()["ticket"]
    with client.websocket_connect("/api/v1/terminal/ws?session_id=test",
                                  subprotocols=["terminal-ticket." + ticket]) as ws:
        assert ws.receive()["code"] == 1013
    assert ticket not in terminal._ws_tickets


def test_lifecycle_is_owner_bound_and_expires(client, normal_user, admin_user, monkeypatch):
    from app.core.sandbox import LabSession, sandbox_manager

    lab = LabSession("test", "sqli_basic")
    lab.owner_id = normal_user["user"].id
    monkeypatch.setattr(sandbox_manager, "_labs", {"test": lab})
    monkeypatch.setattr(sandbox_manager, "is_available", lambda: False)
    assert client.post("/api/v1/lab/start", json={"challenge_id": "sqli_basic"}).status_code == 401
    assert client.post("/api/v1/lab/start", headers=admin_user["headers"],
                       json={"challenge_id": "sqli_basic"}).status_code == 503
    assert sandbox_manager.owns_lab("test", lab.owner_id)
    for account in [admin_user, normal_user]:
        if account is normal_user:
            lab.expires_at = 0
        headers = account["headers"]
        assert client.get("/api/v1/lab/status/test", headers=headers).status_code == 404
        assert client.post("/api/v1/lab/stop", headers=headers, json={"session_id": "test"}).status_code == 404
        assert client.post("/api/v1/terminal/ws-ticket?session_id=test", headers=headers).status_code == 404
