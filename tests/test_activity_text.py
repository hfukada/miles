from fastapi.testclient import TestClient
from helpers import activity_row, insert_activity, memory_db

from miles import api, db


def _edit(conn, activity_id: int, **body: str):
    return TestClient(api.app).post(f"/api/activity-edit?id={activity_id}", json=body)


def test_an_edited_title_survives_a_resync_and_an_unedited_one_follows_the_source(monkeypatch) -> None:
    conn = memory_db()
    db.upsert_activities(conn, [activity_row(1, name="千種区 ラン"), activity_row(2, name="Afternoon Run")])
    db.edit_activity_text(conn, 1, name="Easy shakeout")
    conn.commit()

    assert db.upsert_activities(conn, [activity_row(1, name="千種区 ラン"), activity_row(2, name="Renamed at source")]) == (1, [])
    names = dict(conn.execute("SELECT activity_id, name FROM activities").fetchall())
    assert names == {1: "Easy shakeout", 2: "Renamed at source"}


def test_an_edited_description_is_never_replaced_by_a_source_or_cleared_by_a_changed_recording() -> None:
    conn = memory_db()
    db.upsert_activities(conn, [activity_row(1)])
    db.edit_activity_text(conn, 1, description="legs heavy")
    conn.commit()

    db.set_activity_description(conn, 1, "")
    moved = activity_row(1, distance_m=9000.0)  # a different recording: laps and description are dropped
    db.upsert_activities(conn, [moved])
    assert conn.execute("SELECT description FROM activities").fetchone()[0] == "legs heavy"


def test_the_activity_page_saves_a_title_and_description(monkeypatch) -> None:
    conn = memory_db()
    insert_activity(conn, 1, name="Afternoon Run", strava_url="", description="")
    monkeypatch.setattr(api, "_conn", lambda: conn)

    res = _edit(conn, 1, name="  Long run with the club ", description="hot\n\nfaded late ")
    assert res.status_code == 200
    assert res.json() == {"name": "Long run with the club", "description": "hot\n\nfaded late"}
    detail = TestClient(api.app).get("/api/activity-detail?id=1").json()
    assert (detail["name"], detail["description"]) == ("Long run with the club", "hot\n\nfaded late")

    assert _edit(conn, 1, description="").json()["description"] == ""  # clearing a description is allowed
    assert _edit(conn, 1, name="   ").status_code == 400  # a title is not
    assert _edit(conn, 1, name="x" * 201).status_code == 400
    assert _edit(conn, 404, name="x").status_code == 404


def test_a_new_title_relabels_a_workout_labelled_from_the_old_one_but_keeps_a_chosen_label(monkeypatch) -> None:
    conn = memory_db()
    insert_activity(conn, 1, name="Afternoon Run", workout_type=3, run_type="workout", strava_url="", description="")
    insert_activity(conn, 2, name="Afternoon Run", workout_type=3, run_type="workout", strava_url="", description="",
                    workout_label="tempo")
    monkeypatch.setattr(api, "_conn", lambda: conn)

    _edit(conn, 1, name="LT 3x2mi")
    _edit(conn, 2, name="LT 3x2mi")
    labels = dict(conn.execute("SELECT activity_id, workout_label FROM activities").fetchall())
    assert labels[1] == "LT"
    assert labels[2] == "tempo"  # set by the athlete, not read from the old title
