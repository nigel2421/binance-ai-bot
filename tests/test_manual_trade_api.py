from unittest.mock import AsyncMock
from starlette.testclient import TestClient
from src.api.auth import create_access_token
from src.api.main import app, bus


def test_binance_manual_trade_requires_jwt_and_queues(monkeypatch):
    published = []

    async def fake_publish(channel, payload, source=None):
        published.append((channel, payload, source))

    monkeypatch.setattr(bus, "publish", fake_publish)
    client = TestClient(app)

    unauth = client.post("/api/v1/trades/manual", json={"symbol": "BTCUSDT", "side": "BUY", "amount_usd": 25})
    assert unauth.status_code == 401

    token = create_access_token({"sub": "admin"})
    ok = client.post(
        "/api/v1/trades/manual",
        headers={"Authorization": f"Bearer {token}"},
        json={"symbol": "BTCUSDT", "side": "BUY", "amount_usd": 25},
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "QUEUED"
    assert published and published[0][1]["command"] == "MANUAL_TRADE"

