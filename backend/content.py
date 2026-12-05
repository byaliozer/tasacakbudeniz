"""Episode / question storage and Excel parsing (sheets: Bolumler, Sorular)."""
import io
import logging
import os
import uuid
from datetime import datetime, timedelta
from itertools import islice
from pathlib import Path
from typing import Dict, List, Optional

import httpx
from openpyxl import load_workbook

from database import db

logger = logging.getLogger(__name__)

SHEET_ID = os.environ.get("GOOGLE_SHEET_ID", "")
SYNC_INTERVAL_SECONDS = 120
SEED_FILE = Path(__file__).parent / "seed_questions.xlsx"
OPTION_KEYS = ["A", "B", "C", "D"]
DIFFICULTY_POINTS = {"kolay": 10, "orta": 20, "zor": 50}


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _int(value) -> Optional[int]:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def parse_workbook(data: bytes) -> Dict:
    """Returns {"episodes": [{id, name, is_locked, description, questions, errors}], "errors": [...]}."""
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise ValueError("Geçersiz Excel dosyası")
    if "Bolumler" not in wb.sheetnames or "Sorular" not in wb.sheetnames:
        raise ValueError("Excel dosyasında 'Bolumler' ve 'Sorular' sayfaları bulunmalı")

    episodes: Dict[int, Dict] = {}
    for row in islice(wb["Bolumler"].iter_rows(values_only=True), 1, None):
        row = (list(row) + [None] * 4)[:4]
        eid = _int(row[0])
        if eid is None:
            continue
        episodes[eid] = {
            "id": eid,
            "name": _cell(row[1]) or f"{eid}. Bölüm",
            "is_locked": _cell(row[2]).lower() in ("kilitli", "locked"),
            "description": _cell(row[3]),
            "questions": [],
            "errors": [],
        }

    errors: List[str] = []
    for n, row in enumerate(islice(wb["Sorular"].iter_rows(values_only=True), 1, None), start=2):
        row = (list(row) + [None] * 10)[:10]
        if all(c is None for c in row):
            continue
        eid = _int(row[0])
        if eid is None:
            errors.append(f"Satır {n}: bölüm numarası okunamadı")
            continue
        episode = episodes.get(eid)
        if episode is None:
            errors.append(f"Satır {n}: {eid}. bölüm 'Bolumler' sayfasında yok")
            continue

        text = _cell(row[2])
        options = {key: _cell(row[3 + i]) for i, key in enumerate(OPTION_KEYS)}
        correct = _cell(row[7]).upper()
        difficulty = _cell(row[8]).lower()

        problems = []
        if not text:
            problems.append("soru metni boş")
        if any(not v for v in options.values()):
            problems.append("şıklardan biri boş")
        if correct not in OPTION_KEYS:
            problems.append("doğru cevap A, B, C veya D olmalı")
        if difficulty not in DIFFICULTY_POINTS:
            problems.append("zorluk kolay, orta veya zor olmalı")
        if problems:
            episode["errors"].append(f"Satır {n}: " + ", ".join(problems))
            continue

        points = _int(row[9])
        episode["questions"].append({
            "id": _cell(row[1]) or f"q{eid}_{len(episode['questions']) + 1}",
            "episode_id": eid,
            "text": text,
            "options": options,
            "correct_answer": correct,
            "difficulty": difficulty,
            "points": points if points is not None else DIFFICULTY_POINTS[difficulty],
        })

    for episode in episodes.values():
        if not episode["is_locked"] and not episode["questions"] and not episode["errors"]:
            episode["errors"].append("Açık bölümde hiç soru yok")

    return {"episodes": [episodes[k] for k in sorted(episodes)], "errors": errors}


async def get_episodes() -> List[Dict]:
    counts = {}
    async for c in db.questions.aggregate([
        {"$match": {"retired_at": None}},
        {"$group": {"_id": "$episode_id", "n": {"$sum": 1}}},
    ]):
        counts[c["_id"]] = c["n"]
    episodes = await db.episodes.find({}, {"_id": 0}).sort("id", 1).to_list(1000)
    return [{**e, "question_count": counts.get(e["id"], 0)} for e in episodes]


async def get_questions(episode_ids: List[int]) -> List[Dict]:
    return await db.questions.find(
        {"episode_id": {"$in": episode_ids}, "retired_at": None},
        {"_id": 0, "batch": 0},
    ).to_list(100000)


async def replace_episode(episode: Dict):
    """Publish one parsed episode: metadata + all of its questions."""
    # New questions go in first; the previous ones are only retired (kept, not deleted).
    batch = str(uuid.uuid4())
    if episode["questions"]:
        await db.questions.insert_many([{**q, "batch": batch} for q in episode["questions"]])
    await db.questions.update_many(
        {"episode_id": episode["id"], "batch": {"$ne": batch}, "retired_at": None},
        {"$set": {"retired_at": datetime.utcnow()}},
    )
    await db.episodes.update_one(
        {"id": episode["id"]},
        {"$set": {
            "id": episode["id"],
            "name": episode["name"],
            "is_locked": episode["is_locked"],
            "description": episode["description"],
        }},
        upsert=True,
    )


async def seed_if_empty():
    if await db.episodes.count_documents({}) > 0:
        return
    parsed = parse_workbook(SEED_FILE.read_bytes())
    for episode in parsed["episodes"]:
        await replace_episode(episode)


def comparable(questions: List[Dict]) -> List:
    return sorted(
        (q["id"], q["text"], tuple(sorted(q["options"].items())), q["correct_answer"], q["difficulty"], q["points"])
        for q in questions
    )


async def episode_state(parsed_episode: Dict, live: Optional[Dict]) -> str:
    """'new', 'changed' or 'same' compared with what is live."""
    if live is None:
        return "new"
    same_meta = all(live.get(k) == parsed_episode[k] for k in ("name", "is_locked", "description"))
    same_questions = comparable(await get_questions([parsed_episode["id"]])) == comparable(parsed_episode["questions"])
    return "same" if same_meta and same_questions else "changed"


async def sync_from_sheet() -> Dict:
    """Download the Google Sheet and publish every episode that changed.
    Episodes with broken rows keep their previous live version until the sheet is fixed."""
    now = datetime.utcnow()
    # Only one server instance syncs at a time
    lock = await db.sync_state.find_one_and_update(
        {"_id": "sheet", "$or": [{"locked_until": None}, {"locked_until": {"$lt": now}}]},
        {"$set": {"locked_until": now + timedelta(seconds=90)}},
    )
    if lock is None:
        if await db.sync_state.find_one({"_id": "sheet"}):
            return {"ok": False, "message": "Eşitleme zaten sürüyor"}
        await db.sync_state.update_one(
            {"_id": "sheet"}, {"$setOnInsert": {"locked_until": now + timedelta(seconds=90)}}, upsert=True
        )

    result: Dict = {"ok": False, "checked_at": now, "published": [], "skipped": [], "errors": [], "message": ""}
    try:
        url = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/export?format=xlsx"
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as http:
            response = await http.get(url)
        if response.status_code != 200 or "spreadsheetml" not in response.headers.get("content-type", ""):
            raise ValueError("Google Tablosu okunamadı (paylaşım 'bağlantıya sahip herkes görüntüleyebilir' olmalı)")
        parsed = parse_workbook(response.content)
        if not parsed["episodes"]:
            raise ValueError("Tabloda hiç bölüm bulunamadı")

        live = {e["id"]: e for e in await get_episodes()}
        result["errors"] = list(parsed["errors"])
        for episode in parsed["episodes"]:
            if episode["errors"]:
                result["skipped"].append(episode["id"])
                result["errors"] += [f"{episode['id']}. bölüm: {e}" for e in episode["errors"]]
            elif await episode_state(episode, live.get(episode["id"])) != "same":
                await replace_episode(episode)
                result["published"].append(episode["id"])
        result["ok"] = True
        if result["published"]:
            logger.info("Sheet sync published episodes %s", result["published"])
    except Exception as e:
        result["message"] = str(e) if isinstance(e, ValueError) else "Google Tablosuna ulaşılamadı"
        logger.warning("Sheet sync failed: %r", e)

    update = {**result, "locked_until": None}
    if result["published"]:
        update["last_published"] = result["published"]
        update["last_published_at"] = now
    await db.sync_state.update_one({"_id": "sheet"}, {"$set": update})
    return result


async def sync_status() -> Dict:
    state = await db.sync_state.find_one({"_id": "sheet"}, {"_id": 0, "locked_until": 0}) or {}
    return {**state, "sheet_id": SHEET_ID, "interval_seconds": SYNC_INTERVAL_SECONDS}
