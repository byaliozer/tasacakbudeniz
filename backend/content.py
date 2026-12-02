"""Episode / question storage and Excel parsing (sheets: Bolumler, Sorular)."""
import io
import uuid
from datetime import datetime
from itertools import islice
from pathlib import Path
from typing import Dict, List, Optional

from openpyxl import load_workbook

from database import db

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
