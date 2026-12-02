# Test Credentials

## Admin (question management page)
- URL: {EXPO_PUBLIC_BACKEND_URL}/api/admin  (HTML page served by backend)
- Username: admin
- Password: 6etn1bb9HbbMyvEW  (backend/.env ADMIN_PASSWORD)
- Token endpoint: POST /api/admin/token (form: username, password) -> Bearer JWT, 30 min
- 5 wrong passwords from one IP => 15 min lock (db.login_attempts)

## Players
- No login. Player name is stored on the phone (AsyncStorage '@denizquiz_username').
