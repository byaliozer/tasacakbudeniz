"""Backend tests for 'Taşacak Bu Deniz' quiz API.

Covers:
- Public episodes/quiz endpoints
- Score/leaderboard endpoints (TEST_* players)
- Admin auth (JWT, brute-force lockout) + Excel upload/preview/publish/lock
- Full round-trip: modify xlsx, publish, verify live state, then restore from /app/TASACAK_22bolum.xlsx
"""
import io
import os
import time
import uuid
import copy

import pytest
import requests
from openpyxl import load_workbook
from pymongo import MongoClient

BASE_URL = os.environ["EXPO_PUBLIC_BACKEND_URL"].rstrip("/") if os.environ.get("EXPO_PUBLIC_BACKEND_URL") else "https://quiz-offline-1.preview.emergentagent.com"
API = f"{BASE_URL}/api"
ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "6etn1bb9HbbMyvEW"
ORIGINAL_XLSX = "/app/TASACAK_22bolum.xlsx"

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "test_database")


# --------- Fixtures ---------

@pytest.fixture(scope="session")
def mongo():
    client = MongoClient(MONGO_URL)
    yield client[DB_NAME]
    client.close()


@pytest.fixture(scope="session")
def admin_token():
    r = requests.post(f"{API}/admin/token",
                      data={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
                      timeout=15)
    assert r.status_code == 200, f"Admin login failed: {r.status_code} {r.text}"
    return r.json()["access_token"]


@pytest.fixture
def auth_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


# --------- 1. Public: episodes & quiz ---------

class TestEpisodes:
    def test_list_episodes_shape(self):
        r = requests.get(f"{API}/episodes", timeout=15)
        assert r.status_code == 200
        eps = r.json()
        assert len(eps) == 23, f"expected 23 episodes, got {len(eps)}"
        by_id = {e["id"]: e for e in eps}
        # ep 23 locked, 0 questions
        assert by_id[23]["is_locked"] is True
        assert by_id[23]["question_count"] == 0
        # 22 open
        open_eps = [e for e in eps if not e["is_locked"]]
        assert len(open_eps) == 22
        # ep 1 -> 20 questions; other open episodes mostly 25 (ep 8 has 24 in seed)
        assert by_id[1]["question_count"] == 20
        total = sum(e["question_count"] for e in open_eps)
        assert total == 544, f"open total = {total}"

    def test_episode_quiz_ep1(self):
        r = requests.get(f"{API}/quiz/episode/1", timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert data["episode_id"] == 1
        assert data["total_questions"] == 20
        assert data["mode"] == "episode"
        for q in data["questions"]:
            assert len(q["options"]) == 4
            ids = [o["id"] for o in q["options"]]
            assert ids == ["A", "B", "C", "D"]
            assert q["correct_option"] in ["A", "B", "C", "D"]

    def test_episode_quiz_correct_option_matches_seed(self):
        """Verify q4_3 (example with date-formatted options) correct answer is consistent with seed."""
        # Load seed xlsx and build a map id -> correct option text
        wb = load_workbook(ORIGINAL_XLSX, data_only=True)
        rows = list(wb["Sorular"].iter_rows(values_only=True))
        header = rows[0]
        # Find columns dynamically: episode, id, text, A, B, C, D, correct
        correct_by_id = {}
        for row in rows[1:]:
            if not row or row[0] is None:
                continue
            qid = str(row[1]).strip() if row[1] else None
            if not qid:
                continue
            opts = {"A": row[3], "B": row[4], "C": row[5], "D": row[6]}
            correct_letter = str(row[7]).strip().upper() if row[7] else ""
            # Format dates like backend does
            from datetime import datetime
            def fmt(v):
                if v is None: return ""
                if isinstance(v, datetime): return v.strftime("%d.%m.%Y")
                if isinstance(v, float) and v.is_integer(): return str(int(v))
                return str(v).strip()
            correct_by_id[qid] = fmt(opts.get(correct_letter))

        # Fetch quiz for episode 4 and verify a few questions
        r = requests.get(f"{API}/quiz/episode/4", timeout=15)
        assert r.status_code == 200
        qs = r.json()["questions"]
        checked = 0
        for q in qs:
            if q["id"] not in correct_by_id:
                continue
            expected_text = correct_by_id[q["id"]]
            # find the option the server marks as correct
            correct_opt = next(o for o in q["options"] if o["id"] == q["correct_option"])
            assert correct_opt["text"] == expected_text, (
                f"Q {q['id']}: server says correct='{correct_opt['text']}' but seed expects '{expected_text}'"
            )
            checked += 1
        assert checked >= 5, f"only verified {checked} questions"

    def test_quiz_locked_episode_400(self):
        r = requests.get(f"{API}/quiz/episode/23", timeout=15)
        assert r.status_code == 400

    def test_quiz_unknown_episode_400(self):
        r = requests.get(f"{API}/quiz/episode/999", timeout=15)
        assert r.status_code == 400

    def test_mixed_quiz_544(self):
        r = requests.get(f"{API}/quiz/mixed", timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert data["mode"] == "mixed"
        assert data["total_questions"] == 544


# --------- 2. Scores + leaderboards ---------

class TestScores:
    player = f"TEST_{uuid.uuid4().hex[:8]}"

    def test_submit_episode_score(self):
        r = requests.post(f"{API}/score/episode",
                          json={"player_name": self.player, "episode_id": 1, "score": 500,
                                "correct_count": 15, "speed_bonus": 20},
                          timeout=15)
        assert r.status_code == 200
        body = r.json()
        assert body["success"] is True
        assert body["is_new_record"] is True
        assert body["best_score"] == 500

    def test_episode_score_keeps_best(self):
        # Lower score should not replace
        r = requests.post(f"{API}/score/episode",
                          json={"player_name": self.player, "episode_id": 1, "score": 100},
                          timeout=15)
        assert r.status_code == 200
        assert r.json()["best_score"] == 500
        # Higher score does
        r = requests.post(f"{API}/score/episode",
                          json={"player_name": self.player, "episode_id": 1, "score": 700},
                          timeout=15)
        assert r.json()["best_score"] == 700

    def test_mixed_score(self):
        r = requests.post(f"{API}/score/mixed",
                          json={"player_name": self.player, "score": 1200, "correct_count": 50,
                                "speed_bonus": 10, "questions_answered": 60},
                          timeout=15)
        assert r.status_code == 200
        assert r.json()["best_score"] == 1200

    def test_validation_negative_score(self):
        r = requests.post(f"{API}/score/episode",
                          json={"player_name": "TEST_v", "episode_id": 1, "score": -1},
                          timeout=15)
        assert r.status_code == 422

    def test_validation_score_too_large(self):
        r = requests.post(f"{API}/score/episode",
                          json={"player_name": "TEST_v", "episode_id": 1, "score": 1_000_001},
                          timeout=15)
        assert r.status_code == 422

    def test_validation_empty_name(self):
        r = requests.post(f"{API}/score/episode",
                          json={"player_name": "", "episode_id": 1, "score": 10},
                          timeout=15)
        assert r.status_code == 422

    def test_leaderboards(self):
        for path in ["/leaderboard/general", "/leaderboard/episode/1", "/leaderboard/mixed"]:
            r = requests.get(f"{API}{path}", params={"player_name": self.player}, timeout=15)
            assert r.status_code == 200, f"{path} -> {r.status_code}"
            body = r.json()
            assert "entries" in body
            assert "total_players" in body
            assert body["player_rank"] is not None, f"{path} player_rank missing"
            assert body["player_score"] is not None, f"{path} player_score missing"

    def test_episode_leaderboard_invalid_episode(self):
        r = requests.get(f"{API}/leaderboard/episode/999", timeout=15)
        assert r.status_code == 400

    @classmethod
    def teardown_class(cls):
        # Clean only TEST_ scores for this player
        try:
            c = MongoClient(MONGO_URL)
            db = c[DB_NAME]
            db.episode_scores.delete_many({"player_name": cls.player})
            db.mixed_scores.delete_many({"player_name": cls.player})
            db.global_scores.delete_many({"player_name": cls.player})
            c.close()
        except Exception as e:
            print(f"cleanup failed: {e}")


# --------- 3. Admin auth ---------

class TestAdminAuth:
    def test_admin_html_page(self):
        r = requests.get(f"{API}/admin", timeout=15)
        assert r.status_code == 200
        assert "text/html" in r.headers.get("content-type", "")

    def test_login_success(self):
        r = requests.post(f"{API}/admin/token",
                          data={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
                          timeout=15)
        assert r.status_code == 200
        assert "access_token" in r.json()

    def test_login_wrong_password(self):
        r = requests.post(f"{API}/admin/token",
                          data={"username": ADMIN_USERNAME, "password": "wrong"},
                          timeout=15,
                          headers={"X-Forwarded-For": "203.0.113.99"})
        assert r.status_code == 401

    def test_protected_endpoints_without_token(self):
        for method, path, kwargs in [
            ("GET", "/admin/episodes", {}),
            ("POST", "/admin/preview", {"files": {"file": ("x.xlsx", b"x")}}),
            ("POST", "/admin/publish",
             {"files": {"file": ("x.xlsx", b"x")}, "data": {"episode_ids": "1"}}),
            ("POST", "/admin/episodes/1/lock", {"json": {"is_locked": True}}),
        ]:
            r = requests.request(method, f"{API}{path}", timeout=15, **kwargs)
            assert r.status_code == 401, f"{method} {path} -> {r.status_code}"

    def test_bad_token(self, auth_headers):
        bad = {"Authorization": "Bearer not.a.jwt"}
        r = requests.get(f"{API}/admin/episodes", headers=bad, timeout=15)
        assert r.status_code == 401


class TestAdminLockout:
    """5 wrong passwords -> 429. Uses a distinct X-Forwarded-For so real IP is safe.
    Resets db.login_attempts afterwards."""

    def test_brute_force_lockout(self, mongo):
        fake_ip = "198.51.100.77"
        headers = {"X-Forwarded-For": fake_ip}
        try:
            # Make 5 bad attempts
            for i in range(5):
                r = requests.post(f"{API}/admin/token",
                                  data={"username": ADMIN_USERNAME, "password": f"wrong{i}"},
                                  headers=headers, timeout=15)
                # First 4 should 401, 5th may 401 (triggers lock) - locked next request returns 429
            # 6th attempt - even with correct password should be 429 (locked)
            r = requests.post(f"{API}/admin/token",
                              data={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
                              headers=headers, timeout=15)
            assert r.status_code == 429, f"expected 429 after 5 wrong, got {r.status_code}"
        finally:
            # Reset lockout for this fake IP
            mongo.login_attempts.update_one(
                {"ip": fake_ip},
                {"$set": {"count": 0, "locked_until": None}}
            )


# --------- 4. Admin Excel preview / publish / lock ---------

def _build_modified_xlsx():
    """Create a copy of TASACAK_22bolum.xlsx with:
    - ep 23 set to açık + 3 new questions
    - one question text changed in ep 5
    - one broken question in ep 6 (Doğru Cevap = E)
    Returns bytes.
    """
    wb = load_workbook(ORIGINAL_XLSX)
    bolumler = wb["Bolumler"]
    sorular = wb["Sorular"]
    # Find ep 23 row and set durum (col C) to 'açık'
    for row in bolumler.iter_rows(min_row=2):
        if row[0].value == 23:
            row[2].value = "açık"
            break
    # Add 3 valid questions for episode 23
    for i in range(1, 4):
        sorular.append([23, f"TEST_q23_{i}", f"TEST question 23-{i}?",
                        "optA", "optB", "optC", "optD", "A", "kolay", 10])
    # Change one question text in ep 5 (find first q for ep 5)
    for row in sorular.iter_rows(min_row=2):
        if row[0].value == 5:
            row[2].value = "TEST_MODIFIED_TEXT_EP5?"
            break
    # Add broken row for ep 6 with wrong correct answer letter
    sorular.append([6, "TEST_bad_q6", "bad q?", "a", "b", "c", "d", "E", "orta", 20])

    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return out.read()


class TestAdminExcel:
    def test_preview_original_all_same(self, auth_headers):
        with open(ORIGINAL_XLSX, "rb") as f:
            r = requests.post(f"{API}/admin/preview",
                              headers=auth_headers,
                              files={"file": ("orig.xlsx", f,
                                              "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                              timeout=30)
        assert r.status_code == 200
        body = r.json()
        assert body["errors"] == []
        for ep in body["episodes"]:
            assert ep["state"] == "same", f"ep {ep['id']} state={ep['state']}"
            assert ep["errors"] == []

    def test_preview_modified_detects_changes(self, auth_headers):
        data = _build_modified_xlsx()
        r = requests.post(f"{API}/admin/preview",
                          headers=auth_headers,
                          files={"file": ("mod.xlsx", data,
                                          "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                          timeout=30)
        assert r.status_code == 200
        body = r.json()
        by_id = {e["id"]: e for e in body["episodes"]}
        assert by_id[23]["state"] == "changed"
        assert by_id[23]["is_locked"] is False
        assert by_id[23]["question_count"] == 3
        assert by_id[5]["state"] == "changed"
        assert by_id[6]["errors"], "ep 6 should have row errors"
        # row number should be mentioned
        assert any("Satır" in e for e in by_id[6]["errors"])

    def test_publish_rejects_broken_episode(self, auth_headers):
        data = _build_modified_xlsx()
        r = requests.post(f"{API}/admin/publish",
                          headers=auth_headers,
                          files={"file": ("mod.xlsx", data, "application/vnd.ms-excel")},
                          data={"episode_ids": "6"},
                          timeout=30)
        assert r.status_code == 400

    def test_publish_non_xlsx_400(self, auth_headers):
        r = requests.post(f"{API}/admin/publish",
                          headers=auth_headers,
                          files={"file": ("bad.txt", b"hello", "text/plain")},
                          data={"episode_ids": "1"},
                          timeout=30)
        assert r.status_code == 400

    def test_preview_missing_sheets_400(self, auth_headers):
        # Build a workbook without required sheets
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "OtherSheet"
        ws.append(["a", "b"])
        buf = io.BytesIO()
        wb.save(buf); buf.seek(0)
        r = requests.post(f"{API}/admin/preview",
                          headers=auth_headers,
                          files={"file": ("bad.xlsx", buf.read(),
                                          "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                          timeout=30)
        assert r.status_code == 400

    def test_publish_modified_and_verify(self, auth_headers):
        data = _build_modified_xlsx()
        r = requests.post(f"{API}/admin/publish",
                          headers=auth_headers,
                          files={"file": ("mod.xlsx", data,
                                          "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                          data={"episode_ids": "23,5"},
                          timeout=30)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["ok"] is True
        assert sorted(body["published"]) == [5, 23]

        # /api/episodes should now show ep 23 open with 3 questions
        eps = requests.get(f"{API}/episodes", timeout=15).json()
        by_id = {e["id"]: e for e in eps}
        assert by_id[23]["is_locked"] is False
        assert by_id[23]["question_count"] == 3
        # mixed quiz count = old 544 + 3 = 547
        mixed = requests.get(f"{API}/quiz/mixed", timeout=15).json()
        assert mixed["total_questions"] == 547, f"got {mixed['total_questions']}"
        # quiz endpoint for ep 23 works
        q23 = requests.get(f"{API}/quiz/episode/23", timeout=15)
        assert q23.status_code == 200
        assert q23.json()["total_questions"] == 3

    def test_lock_toggle(self, auth_headers):
        # Lock episode 2
        r = requests.post(f"{API}/admin/episodes/2/lock",
                          headers=auth_headers, json={"is_locked": True}, timeout=15)
        assert r.status_code == 200
        # quiz should 400
        q = requests.get(f"{API}/quiz/episode/2", timeout=15)
        assert q.status_code == 400
        # episodes shows locked
        eps = {e["id"]: e for e in requests.get(f"{API}/episodes", timeout=15).json()}
        assert eps[2]["is_locked"] is True
        # unlock
        r = requests.post(f"{API}/admin/episodes/2/lock",
                          headers=auth_headers, json={"is_locked": False}, timeout=15)
        assert r.status_code == 200
        eps = {e["id"]: e for e in requests.get(f"{API}/episodes", timeout=15).json()}
        assert eps[2]["is_locked"] is False

    def test_unlock_empty_episode_400(self, auth_headers, mongo):
        """Try to unlock an episode that has no questions (if we could find one).
        We'll temporarily create such a state by locking ep 23's content via a separate flow -
        But ep 23 just got 3 questions. We'll test using an episode that currently has no questions.
        Create a temp episode via the publish mechanism is too invasive. Skip gracefully if none."""
        # Check the Mongo state
        eps = {e["id"]: e for e in requests.get(f"{API}/episodes", timeout=15).json()}
        empty = [eid for eid, e in eps.items() if e["question_count"] == 0]
        if not empty:
            pytest.skip("no empty episode available")
        eid = empty[0]
        # Make sure it's locked first
        requests.post(f"{API}/admin/episodes/{eid}/lock",
                      headers=auth_headers, json={"is_locked": True}, timeout=15)
        r = requests.post(f"{API}/admin/episodes/{eid}/lock",
                          headers=auth_headers, json={"is_locked": False}, timeout=15)
        assert r.status_code == 400

    def test_retired_questions_kept(self, mongo):
        """After publishing ep 5 again, old questions should be retired (retired_at set), not deleted."""
        retired = mongo.questions.count_documents({"episode_id": 5, "retired_at": {"$ne": None}})
        assert retired > 0, "expected retired questions for ep 5"


# --------- 5. Restore original ---------

class TestRestore:
    def test_restore_from_original(self, auth_headers):
        """Publish all 23 episodes from original xlsx; back to 22 open / 544 / ep23 locked."""
        with open(ORIGINAL_XLSX, "rb") as f:
            file_bytes = f.read()
        r = requests.post(f"{API}/admin/publish",
                          headers=auth_headers,
                          files={"file": ("orig.xlsx", file_bytes,
                                          "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                          data={"episode_ids": ",".join(str(i) for i in range(1, 24))},
                          timeout=60)
        assert r.status_code == 200, r.text
        eps = requests.get(f"{API}/episodes", timeout=15).json()
        by_id = {e["id"]: e for e in eps}
        assert by_id[23]["is_locked"] is True
        assert by_id[23]["question_count"] == 0
        open_eps = [e for e in eps if not e["is_locked"]]
        assert len(open_eps) == 22
        assert sum(e["question_count"] for e in open_eps) == 544
        assert by_id[1]["question_count"] == 20
