def test_defaults_for_first_user(auth_client):
    p = auth_client.get("/api/v1/preferences").json()
    assert p == {"retellings_enabled": True, "retelling_input_mode": "write", "retelling_language": "uk",
                 "track_reading_time": False, "timezone": "Europe/Warsaw", "yearly_goals": {}}


def test_update_preferences(auth_client):
    r = auth_client.patch("/api/v1/preferences", json={"track_reading_time": True, "yearly_goals": {"2026": 30}})
    assert r.status_code == 200
    p = auth_client.get("/api/v1/preferences").json()
    assert p["track_reading_time"] is True and p["yearly_goals"] == {"2026": 30}


def test_invalid_timezone_rejected(auth_client):
    assert auth_client.patch("/api/v1/preferences", json={"timezone": "Mars/Base"}).status_code == 422


def test_talk_mode_rejected_without_voice(auth_client):
    assert auth_client.patch("/api/v1/preferences", json={"retelling_input_mode": "talk"}).status_code == 422


def test_talk_mode_allowed_with_voice(app, auth_client):
    app.state.settings.voice_enabled = True
    assert auth_client.patch("/api/v1/preferences", json={"retelling_input_mode": "talk"}).status_code == 200


def test_toggling_retellings_keeps_text(auth_client):
    bid = auth_client.post("/api/v1/books", json={"title": "D", "kind": "fiction"}).json()["id"]
    rid = auth_client.post(f"/api/v1/books/{bid}/reads", json={"started_on": "2026-12-01"}).json()["id"]
    auth_client.post("/api/v1/sessions", json={"read_id": rid, "retelling_text": "Текст"})
    auth_client.patch("/api/v1/preferences", json={"retellings_enabled": False})
    auth_client.patch("/api/v1/preferences", json={"retellings_enabled": True})
    assert auth_client.get(f"/api/v1/reads/{rid}/sessions").json()[0]["retelling_text"] == "Текст"


def test_preferences_are_per_user(auth_client, other_client):
    auth_client.patch("/api/v1/preferences", json={"track_reading_time": True})
    assert other_client.get("/api/v1/preferences").json()["track_reading_time"] is False
