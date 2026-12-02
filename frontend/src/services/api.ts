import AsyncStorage from '@react-native-async-storage/async-storage';

// Storage keys
const STORAGE_KEYS = {
  USERNAME: '@denizquiz_username',
  SETTINGS: '@denizquiz_settings',
  EPISODE_SCORES: '@denizquiz_episode_scores',
  MIXED_BEST_SCORE: '@denizquiz_mixed_best',
  EPISODE_BEST_SCORES: '@denizquiz_episode_bests',
  SCORES_SYNCED: '@denizquiz_scores_synced',
};

// === TYPES ===

export interface Episode {
  id: number;
  name: string;
  question_count: number;
  is_locked: boolean;
  description: string;
}

export interface QuestionOption {
  id: string;
  text: string;
}

export interface Question {
  id: string;
  text: string;
  options: QuestionOption[];
  correct_option: string;
  difficulty: string;
  points: number;
}

export interface QuizResponse {
  episode_id: number | null;
  episode_name: string;
  questions: Question[];
  total_questions: number;
  max_possible_score: number;
  mode: 'episode' | 'mixed';
}

export interface Settings {
  soundEnabled: boolean;
  vibrationEnabled: boolean;
}

// === USERNAME MANAGEMENT ===

export async function getUsername(): Promise<string | null> {
  try {
    return await AsyncStorage.getItem(STORAGE_KEYS.USERNAME);
  } catch {
    return null;
  }
}

export async function setUsername(name: string): Promise<void> {
  await AsyncStorage.setItem(STORAGE_KEYS.USERNAME, name);
  // Scores must reach the leaderboard under the new name
  await AsyncStorage.setItem(STORAGE_KEYS.SCORES_SYNCED, '0');
}

export async function hasUsername(): Promise<boolean> {
  const name = await getUsername();
  return name !== null && name.length > 0;
}

// === SETTINGS MANAGEMENT ===

export async function getSettings(): Promise<Settings> {
  try {
    const stored = await AsyncStorage.getItem(STORAGE_KEYS.SETTINGS);
    if (stored) {
      return JSON.parse(stored);
    }
  } catch {}
  return { soundEnabled: true, vibrationEnabled: true };
}

export async function saveSettings(settings: Settings): Promise<void> {
  await AsyncStorage.setItem(STORAGE_KEYS.SETTINGS, JSON.stringify(settings));
}

// === LOCAL SCORE MANAGEMENT ===

export async function getLocalEpisodeScores(): Promise<Record<number, number>> {
  try {
    const stored = await AsyncStorage.getItem(STORAGE_KEYS.EPISODE_BEST_SCORES);
    if (stored) {
      return JSON.parse(stored);
    }
  } catch {}
  return {};
}

async function saveLocalEpisodeBestScore(episodeId: number, score: number): Promise<{ is_new_record: boolean; best_score: number }> {
  const scores = await getLocalEpisodeScores();
  const currentBest = scores[episodeId] || 0;
  const isNewRecord = score > currentBest;
  
  if (isNewRecord) {
    scores[episodeId] = score;
    await AsyncStorage.setItem(STORAGE_KEYS.EPISODE_BEST_SCORES, JSON.stringify(scores));
  }
  
  return {
    is_new_record: isNewRecord,
    best_score: isNewRecord ? score : currentBest,
  };
}

export async function getLocalMixedBestScore(): Promise<number> {
  try {
    const stored = await AsyncStorage.getItem(STORAGE_KEYS.MIXED_BEST_SCORE);
    if (stored) {
      return parseInt(stored, 10) || 0;
    }
  } catch {}
  return 0;
}

async function saveLocalMixedBestScore(score: number): Promise<{ is_new_record: boolean; best_score: number }> {
  const currentBest = await getLocalMixedBestScore();
  const isNewRecord = score > currentBest;
  
  if (isNewRecord) {
    await AsyncStorage.setItem(STORAGE_KEYS.MIXED_BEST_SCORE, score.toString());
  }
  
  return {
    is_new_record: isNewRecord,
    best_score: isNewRecord ? score : currentBest,
  };
}


// === SERVER ACCESS ===

const API_BASE = `${process.env.EXPO_PUBLIC_BACKEND_URL}/api`;
const REQUEST_TIMEOUT_MS = 15000;

async function request<T>(path: string, body?: object): Promise<T> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      method: body ? 'POST' : 'GET',
      headers: { 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    return await res.json();
  } finally {
    clearTimeout(timeout);
  }
}

export function getEpisodes(): Promise<Episode[]> {
  return request('/episodes');
}

export function getEpisodeQuiz(episodeId: number): Promise<QuizResponse> {
  return request(`/quiz/episode/${episodeId}`);
}

export function getMixedQuiz(): Promise<QuizResponse> {
  return request('/quiz/mixed');
}

// === SCORE FUNCTIONS (saved on the phone, then sent to the leaderboard) ===

type ScoreResult = { success: boolean; is_new_record: boolean; best_score: number };

async function sendScore(path: string, body: object): Promise<void> {
  try {
    await request(path, body);
  } catch (e) {
    // Leaderboard will be brought up to date on the next app start
    console.log('[API] Score could not be sent, will retry:', e);
    await AsyncStorage.setItem(STORAGE_KEYS.SCORES_SYNCED, '0');
  }
}

export async function submitEpisodeScore(
  episodeId: number,
  score: number,
  correctCount: number,
  speedBonus: number
): Promise<ScoreResult> {
  const result = await saveLocalEpisodeBestScore(episodeId, score);
  const playerName = await getUsername();
  if (result.is_new_record && playerName) {
    await sendScore('/score/episode', {
      player_name: playerName,
      episode_id: episodeId,
      score,
      correct_count: correctCount,
      speed_bonus: speedBonus,
    });
  }
  return { success: true, ...result };
}

export async function submitMixedScore(
  score: number,
  correctCount: number,
  speedBonus: number,
  questionsAnswered: number
): Promise<ScoreResult> {
  const result = await saveLocalMixedBestScore(score);
  const playerName = await getUsername();
  if (result.is_new_record && playerName) {
    await sendScore('/score/mixed', {
      player_name: playerName,
      score,
      correct_count: correctCount,
      speed_bonus: speedBonus,
      questions_answered: questionsAnswered,
    });
  }
  return { success: true, ...result };
}

// Sends every best score stored on the phone to the leaderboard (server keeps the highest).
// Runs on app start until it succeeds once; re-armed when a score fails to send or the name changes.
export async function syncScores(): Promise<void> {
  if ((await AsyncStorage.getItem(STORAGE_KEYS.SCORES_SYNCED)) === '1') return;
  const playerName = await getUsername();
  if (!playerName) return;
  try {
    const episodeScores = await getLocalEpisodeScores();
    for (const [episodeId, score] of Object.entries(episodeScores)) {
      await request('/score/episode', { player_name: playerName, episode_id: Number(episodeId), score });
    }
    const mixedBest = await getLocalMixedBestScore();
    if (mixedBest > 0) {
      await request('/score/mixed', { player_name: playerName, score: mixedBest });
    }
    await AsyncStorage.setItem(STORAGE_KEYS.SCORES_SYNCED, '1');
  } catch (e) {
    console.log('[API] Score sync failed, will retry:', e);
  }
}

// === LEADERBOARDS ===

export interface LeaderboardEntry {
  rank: number;
  player_name: string;
  score: number;
}

export interface LeaderboardResponse {
  entries: LeaderboardEntry[];
  player_rank: number | null;
  player_score: number | null;
  total_players: number;
}

async function leaderboard(path: string): Promise<LeaderboardResponse> {
  const playerName = await getUsername();
  const query = playerName ? `?player_name=${encodeURIComponent(playerName)}` : '';
  return request(`${path}${query}`);
}

export function getGeneralLeaderboard(): Promise<LeaderboardResponse> {
  return leaderboard('/leaderboard/general');
}

export function getEpisodeLeaderboard(episodeId: number): Promise<LeaderboardResponse> {
  return leaderboard(`/leaderboard/episode/${episodeId}`);
}

export function getMixedLeaderboard(): Promise<LeaderboardResponse> {
  return leaderboard('/leaderboard/mixed');
}

// === PLAYER STATS (from the phone) ===

export interface PlayerStats {
  player_name: string;
  global_score: number;
  episodes_completed: number;
  episode_scores: Record<number, number>;
  mixed_best_score: number;
}

export async function getPlayerStats(): Promise<PlayerStats | null> {
  const username = await getUsername();
  if (!username) return null;

  const episodeScores = await getLocalEpisodeScores();
  const mixedBest = await getLocalMixedBestScore();

  return {
    player_name: username,
    global_score: Object.values(episodeScores).reduce((sum, s) => sum + s, 0) + mixedBest,
    episodes_completed: Object.keys(episodeScores).length,
    episode_scores: episodeScores,
    mixed_best_score: mixedBest,
  };
}

