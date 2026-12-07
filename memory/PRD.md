# Taşacak Bu Deniz - Quiz (Expo + FastAPI + MongoDB)

## Current architecture (Dec 2026: ONLINE again, internet required)
- Questions/episodes live in MongoDB (`episodes`, `questions`), served by FastAPI. App has NO embedded questions.
- First start seeds DB from `backend/seed_questions.xlsx` (22 open episodes, 544 questions, ep 23 locked).
- App start gate (`app/_layout.tsx`): if server unreachable -> full screen "İnternet bağlantısı gerekli" + retry. Same component on episodes/quiz/leaderboard/my-scores.
- Scores: best scores kept on phone (AsyncStorage) AND sent to server leaderboards (general / episode / mixed). `syncScores()` uploads phone scores on start until success.
- Admin page (backend-served HTML): `/api/admin` -> login (JWT), upload Excel -> preview (Yeni/Değişti/Aynı) -> publish selected episodes; lock/unlock episodes. Replaced questions are retired (`retired_at`), never hard-deleted.
- Excel format: sheet `Bolumler` (Bölüm No, Bölüm Adı, Durum, Açıklama), sheet `Sorular` (Bölüm, Soru ID, Soru, A, B, C, D, Doğru Cevap, Zorluk, Puan).
- Custom domain is NOT supported by Emergent for mobile apps; backend stays on Emergent URL (user was told; earlier mobile-data reachability problem may recur -> support@emergent.sh).

## Files
- backend: server.py (public API), content.py (xlsx parse + storage), admin.py + admin.html (admin), database.py
- frontend: src/services/api.ts (server calls + local scores), src/components/ConnectionError.tsx, app/leaderboard.tsx (restored), app/index.tsx (Skorlarım / Liderlik / Ayarlar)

## Other
- AdMob ads, local notifications (expo-notifications; needs real Android build to verify), version 1.1.5 / versionCode 31 (1.1.4/30 crashed on launch before splash on real phone, cause NOT identified: no trace; 1.1.5 disables R8 minify via expo-build-properties + adds root react-native-google-mobile-ads app ids + yarn.lock staged in git; unverified). User builds AAB on own Expo account (EAS, Build from GitHub, production profile; eas.json production env points to https://quiz-offline-1.emergentapps.tr). app.plugin.js no longer writes android.defaults.buildfeatures.buildconfig (removed in AGP 9).

## Dec 2026 updates
- Expo SDK 54 -> 58 (RN 0.88, React 19.3). expo-av -> expo-audio (SoundContext), @expo/vector-icons -> @react-native-vector-icons/ionicons, react-navigation pkgs removed, google-mobile-ads 17.5, compile/target SDK pins removed from app.json, package-lock.json removed (yarn only). expo-doctor 20/20, android prebuild OK. NOT verified on a real Android build (sounds, ads, notifications).
- Main menu: Instagram box replaced by Splat & Paint promo image (opens https://splat-paint-emergent.emergentapps.tr/api/go).

- Google Sheet auto-sync restored: backend/content.py sync_from_sheet() runs every 120s (GOOGLE_SHEET_ID in backend/.env), publishes changed episodes, skips episodes with broken rows, Mongo lock in db.sync_state. Admin page shows status + 'Şimdi Eşitle'. Sheet is source of truth (admin Excel upload / lock toggle get overwritten).
- Interstitial: only on result screen open and on Liderlik button.

## Backlog
- Verify local notifications on installed Android build
- Vibration feedback in quiz.tsx (toggle exists, calls missing)
- Unique player names (leaderboard is keyed by name)
