from fastapi import FastAPI, APIRouter, HTTPException
from starlette.middleware.cors import CORSMiddleware
import asyncio
import logging
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
import uuid
from datetime import datetime
import random

from database import client, db
import content
import admin

# Create the main app
app = FastAPI()

# Create a router with the /api prefix
api_router = APIRouter(prefix="/api")


# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# === MODELS ===

class Episode(BaseModel):
    id: int
    name: str
    question_count: int = 25
    is_locked: bool = False
    description: str = ""

class QuestionOption(BaseModel):
    id: str
    text: str

class Question(BaseModel):
    id: str
    text: str
    options: List[QuestionOption]
    correct_option: str
    difficulty: str
    points: int

class QuizResponse(BaseModel):
    episode_id: Optional[int] = None
    episode_name: str
    questions: List[Question]
    total_questions: int
    max_possible_score: int
    mode: str = "episode"  # "episode" or "mixed"

# Score submission models
class ScoreSubmit(BaseModel):
    player_name: str = Field(min_length=1, max_length=40)
    score: int = Field(ge=0, le=1_000_000)
    correct_count: int = 0
    speed_bonus: int = 0

class EpisodeScoreSubmit(ScoreSubmit):
    episode_id: int

class MixedScoreSubmit(ScoreSubmit):
    questions_answered: int = 0

# Leaderboard response models
class LeaderboardEntry(BaseModel):
    rank: int
    player_name: str
    score: int
    timestamp: Optional[datetime] = None

class LeaderboardResponse(BaseModel):
    entries: List[Dict[str, Any]]
    player_rank: Optional[int] = None
    player_score: Optional[int] = None
    total_players: int = 0


def transform_question(q: Dict) -> Question:
    """Shuffle the options and re-letter them A-D, keeping track of the correct one"""
    option_keys = content.OPTION_KEYS
    original = [(key, q['options'][key]) for key in option_keys]
    random.shuffle(original)
    correct_id = next(option_keys[i] for i, (key, _) in enumerate(original) if key == q['correct_answer'])

    return Question(
        id=q['id'],
        text=q['text'],
        options=[QuestionOption(id=option_keys[i], text=text) for i, (_, text) in enumerate(original)],
        correct_option=correct_id,
        difficulty=q['difficulty'],
        points=q['points']
    )

# === API ENDPOINTS ===

@api_router.get("/")
async def root():
    return {"message": "Taşacak Bu Deniz Quiz API", "version": "2.0"}

@api_router.get("/episodes", response_model=List[Episode])
async def get_episodes():
    """Get all episodes (open and locked)"""
    return await content.get_episodes()

def build_quiz(questions: List[Dict], episode_id: Optional[int], name: str, mode: str) -> QuizResponse:
    random.shuffle(questions)
    quiz_questions = [transform_question(q) for q in questions]
    return QuizResponse(
        episode_id=episode_id,
        episode_name=name,
        questions=quiz_questions,
        total_questions=len(quiz_questions),
        max_possible_score=sum(q.points for q in quiz_questions) + (len(quiz_questions) * 5),  # Include speed bonus
        mode=mode
    )

@api_router.get("/quiz/episode/{episode_id}", response_model=QuizResponse)
async def get_episode_quiz(episode_id: int):
    """Get all questions of an open episode, in random order"""
    episode = await db.episodes.find_one({"id": episode_id, "is_locked": False})
    if not episode:
        raise HTTPException(status_code=400, detail="Geçersiz veya kilitli bölüm ID")

    questions = await content.get_questions([episode_id])
    if not questions:
        raise HTTPException(status_code=404, detail="Bu bölüm için soru bulunamadı")

    return build_quiz(questions, episode_id, episode["name"], "episode")

@api_router.get("/quiz/mixed", response_model=QuizResponse)
async def get_mixed_quiz():
    """Get mixed quiz with all questions from all open episodes (endless mode)"""
    open_ids = [e["id"] async for e in db.episodes.find({"is_locked": False}, {"id": 1})]
    questions = await content.get_questions(open_ids)
    if not questions:
        raise HTTPException(status_code=404, detail="Soru bulunamadı")

    return build_quiz(questions, None, "Karışık Mod", "mixed")

# === SCORE & LEADERBOARD ENDPOINTS ===

@api_router.post("/score/episode")
async def submit_episode_score(data: EpisodeScoreSubmit):
    """Submit score for episode mode - keeps best score only"""
    collection = db.episode_scores
    
    # Check if player has existing score for this episode
    existing = await collection.find_one({
        "player_name": data.player_name,
        "episode_id": data.episode_id
    })
    
    is_new_record = False
    
    if existing:
        # Update only if new score is higher
        if data.score > existing.get("score", 0):
            await collection.update_one(
                {"_id": existing["_id"]},
                {"$set": {
                    "score": data.score,
                    "correct_count": data.correct_count,
                    "speed_bonus": data.speed_bonus,
                    "timestamp": datetime.utcnow()
                }}
            )
            is_new_record = True
    else:
        # Insert new score
        await collection.insert_one({
            "id": str(uuid.uuid4()),
            "player_name": data.player_name,
            "episode_id": data.episode_id,
            "score": data.score,
            "correct_count": data.correct_count,
            "speed_bonus": data.speed_bonus,
            "timestamp": datetime.utcnow()
        })
        is_new_record = True
    
    # Update global score
    await update_global_score(data.player_name)
    
    # Get player's best for this episode
    best = await collection.find_one({
        "player_name": data.player_name,
        "episode_id": data.episode_id
    })
    
    return {
        "success": True,
        "is_new_record": is_new_record,
        "best_score": best.get("score", data.score) if best else data.score
    }

@api_router.post("/score/mixed")
async def submit_mixed_score(data: MixedScoreSubmit):
    """Submit score for mixed mode - keeps best run only"""
    collection = db.mixed_scores
    
    # Check if player has existing score
    existing = await collection.find_one({"player_name": data.player_name})
    
    is_new_record = False
    
    if existing:
        # Update only if new score is higher
        if data.score > existing.get("score", 0):
            await collection.update_one(
                {"_id": existing["_id"]},
                {"$set": {
                    "score": data.score,
                    "correct_count": data.correct_count,
                    "speed_bonus": data.speed_bonus,
                    "questions_answered": data.questions_answered,
                    "timestamp": datetime.utcnow()
                }}
            )
            is_new_record = True
    else:
        # Insert new score
        await collection.insert_one({
            "id": str(uuid.uuid4()),
            "player_name": data.player_name,
            "score": data.score,
            "correct_count": data.correct_count,
            "speed_bonus": data.speed_bonus,
            "questions_answered": data.questions_answered,
            "timestamp": datetime.utcnow()
        })
        is_new_record = True
    
    # Get player's best
    best = await collection.find_one({"player_name": data.player_name})
    
    return {
        "success": True,
        "is_new_record": is_new_record,
        "best_score": best.get("score", data.score) if best else data.score
    }

async def update_global_score(player_name: str):
    """Calculate and update global score (sum of all episode best scores)"""
    episode_collection = db.episode_scores
    global_collection = db.global_scores
    
    # Get all episode scores for this player (optimized - only fetch score field)
    cursor = episode_collection.find(
        {"player_name": player_name},
        {"score": 1, "_id": 0}
    )
    episode_scores = await cursor.to_list(length=100)
    
    # Calculate total
    total_score = sum(s.get("score", 0) for s in episode_scores)
    episodes_completed = len(episode_scores)
    
    # Update or insert global score
    await global_collection.update_one(
        {"player_name": player_name},
        {"$set": {
            "score": total_score,
            "episodes_completed": episodes_completed,
            "timestamp": datetime.utcnow()
        }},
        upsert=True
    )

@api_router.get("/leaderboard/general", response_model=LeaderboardResponse)
async def get_general_leaderboard(player_name: Optional[str] = None):
    """Get general leaderboard (sum of episode best scores)"""
    collection = db.global_scores
    
    # Get top 50
    cursor = collection.find().sort("score", -1).limit(50)
    entries = await cursor.to_list(length=50)
    
    # Get total count
    total = await collection.count_documents({})
    
    # Format entries
    formatted = []
    for i, entry in enumerate(entries):
        formatted.append({
            "rank": i + 1,
            "player_name": entry.get("player_name", "Anonim"),
            "score": entry.get("score", 0),
            "episodes_completed": entry.get("episodes_completed", 0)
        })
    
    # Find player rank
    player_rank = None
    player_score = None
    if player_name:
        player_entry = await collection.find_one({"player_name": player_name})
        if player_entry:
            player_score = player_entry.get("score", 0)
            # Count how many have higher scores
            higher_count = await collection.count_documents({"score": {"$gt": player_score}})
            player_rank = higher_count + 1
    
    return LeaderboardResponse(
        entries=formatted,
        player_rank=player_rank,
        player_score=player_score,
        total_players=total
    )

@api_router.get("/leaderboard/episode/{episode_id}", response_model=LeaderboardResponse)
async def get_episode_leaderboard(episode_id: int, player_name: Optional[str] = None):
    """Get leaderboard for specific episode"""
    if not await db.episodes.find_one({"id": episode_id}):
        raise HTTPException(status_code=400, detail="Geçersiz bölüm ID")
    
    collection = db.episode_scores
    
    # Get top 50 for this episode
    cursor = collection.find({"episode_id": episode_id}).sort("score", -1).limit(50)
    entries = await cursor.to_list(length=50)
    
    # Get total count
    total = await collection.count_documents({"episode_id": episode_id})
    
    # Format entries
    formatted = []
    for i, entry in enumerate(entries):
        formatted.append({
            "rank": i + 1,
            "player_name": entry.get("player_name", "Anonim"),
            "score": entry.get("score", 0)
        })
    
    # Find player rank
    player_rank = None
    player_score = None
    if player_name:
        player_entry = await collection.find_one({
            "player_name": player_name,
            "episode_id": episode_id
        })
        if player_entry:
            player_score = player_entry.get("score", 0)
            higher_count = await collection.count_documents({
                "episode_id": episode_id,
                "score": {"$gt": player_score}
            })
            player_rank = higher_count + 1
    
    return LeaderboardResponse(
        entries=formatted,
        player_rank=player_rank,
        player_score=player_score,
        total_players=total
    )

@api_router.get("/leaderboard/mixed", response_model=LeaderboardResponse)
async def get_mixed_leaderboard(player_name: Optional[str] = None):
    """Get mixed mode leaderboard"""
    collection = db.mixed_scores
    
    # Get top 50
    cursor = collection.find().sort("score", -1).limit(50)
    entries = await cursor.to_list(length=50)
    
    # Get total count
    total = await collection.count_documents({})
    
    # Format entries
    formatted = []
    for i, entry in enumerate(entries):
        formatted.append({
            "rank": i + 1,
            "player_name": entry.get("player_name", "Anonim"),
            "score": entry.get("score", 0),
            "questions_answered": entry.get("questions_answered", 0)
        })
    
    # Find player rank
    player_rank = None
    player_score = None
    if player_name:
        player_entry = await collection.find_one({"player_name": player_name})
        if player_entry:
            player_score = player_entry.get("score", 0)
            higher_count = await collection.count_documents({"score": {"$gt": player_score}})
            player_rank = higher_count + 1
    
    return LeaderboardResponse(
        entries=formatted,
        player_rank=player_rank,
        player_score=player_score,
        total_players=total
    )

@api_router.get("/player/{player_name}/stats")
async def get_player_stats(player_name: str):
    """Get player statistics"""
    # Get episode scores
    episode_cursor = db.episode_scores.find({"player_name": player_name})
    episode_scores = await episode_cursor.to_list(length=100)
    
    # Get mixed score
    mixed_score = await db.mixed_scores.find_one({"player_name": player_name})
    
    # Get global score
    global_score = await db.global_scores.find_one({"player_name": player_name})
    
    return {
        "player_name": player_name,
        "global_score": global_score.get("score", 0) if global_score else 0,
        "episodes_completed": len(episode_scores),
        "episode_scores": {s["episode_id"]: s["score"] for s in episode_scores},
        "mixed_best_score": mixed_score.get("score", 0) if mixed_score else 0
    }

# Legacy endpoint for backward compatibility
@api_router.post("/leaderboard")
async def legacy_save_score(data: dict):
    """Legacy endpoint - redirects to new episode score"""
    episode_id = data.get("episode_id", 1)
    player_name = data.get("player_name", "Anonim")
    score = data.get("score", 0)
    
    return await submit_episode_score(EpisodeScoreSubmit(
        episode_id=episode_id,
        player_name=player_name,
        score=score
    ))

@api_router.get("/leaderboard/{episode_id}")
async def legacy_get_leaderboard(episode_id: int, player_name: Optional[str] = None):
    """Legacy endpoint - redirects to episode leaderboard"""
    result = await get_episode_leaderboard(episode_id, player_name)
    # Convert to old format
    return {
        "top_10": result.entries[:10],
        "player_rank": result.player_rank,
        "player_entry": {"score": result.player_score} if result.player_score else None,
        "total_players": result.total_players
    }

# Include router and setup CORS
app.include_router(admin.router)
app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

async def sheet_sync_loop():
    """Keeps the game content equal to the Google Sheet."""
    while True:
        try:
            await content.sync_from_sheet()
        except Exception:
            logger.exception("Sheet sync crashed")
        await asyncio.sleep(content.SYNC_INTERVAL_SECONDS)

@app.on_event("startup")
async def startup_db_client():
    logger.info("Starting up - connecting to MongoDB")
    await db.episodes.create_index("id", unique=True)
    await db.questions.create_index("episode_id")
    await content.seed_if_empty()
    await admin.seed_admin()
    if content.SHEET_ID:
        app.state.sheet_sync = asyncio.create_task(sheet_sync_loop())
    # Create indexes
    await db.episode_scores.create_index([("player_name", 1), ("episode_id", 1)], unique=True)
    await db.episode_scores.create_index([("episode_id", 1), ("score", -1)])
    await db.mixed_scores.create_index("player_name", unique=True)
    await db.mixed_scores.create_index([("score", -1)])
    await db.global_scores.create_index("player_name", unique=True)
    await db.global_scores.create_index([("score", -1)])

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()
