# 部署前檢查清單

在執行 `fly deploy` 之前，逐一確認以下所有項目。

---

## 一、環境變數（Secrets）

所有以下環境變數必須已透過 `fly secrets set` 設定，且值為非空字串。

| 變數 | 說明 | 狀態 |
|------|------|------|
| `SECRET_KEY` | Fernet 加密 key（必須由 `Fernet.generate_key()` 產生） | [ ] |
| `DATABASE_URL` | PostgreSQL 連線字串（由 `fly postgres attach` 自動設定） | [ ] |
| `REDIS_URL` | Upstash Redis 連線字串（由 `fly ext upstash redis create` 自動設定） | [ ] |
| `GOOGLE_CLIENT_ID` | Google OAuth2 Client ID | [ ] |
| `GOOGLE_CLIENT_SECRET` | Google OAuth2 Client Secret | [ ] |
| `GOOGLE_REDIRECT_URI` | 必須為 `https://<your-app>.fly.dev/api/v1/auth/google/callback` | [ ] |
| `FLICKR_API_KEY` | Flickr App Key | [ ] |
| `FLICKR_API_SECRET` | Flickr App Secret | [ ] |
| `FLICKR_REDIRECT_URI` | 必須為 `https://<your-app>.fly.dev/api/v1/auth/flickr/callback` | [ ] |
| `R2_ACCESS_KEY` | Cloudflare R2 Access Key ID | [ ] |
| `R2_SECRET_KEY` | Cloudflare R2 Secret Access Key | [ ] |
| `R2_ENDPOINT` | R2 endpoint URL（格式：`https://<account_id>.r2.cloudflarestorage.com`） | [ ] |
| `R2_BUCKET` | R2 Bucket 名稱 | [ ] |
| `AUTH_MODE` | 設為 `jwt`（SaaS 模式） | [ ] |
| `TASK_BACKEND` | 設為 `celery` | [ ] |
| `ALLOWED_ORIGINS` | 設為正式 domain（例如 `https://photo-manager.fly.dev`） | [ ] |

### 驗證指令

```bash
fly secrets list --app photo-manager
# 確認所有上方列出的 key 都出現在列表中
```

---

## 二、Security Key 檢查

### SECRET_KEY 必須由 Fernet.generate_key() 產生

```bash
# 正確：用此指令產生（輸出形如 "abc123...="，base64 encoded，44 個字元）
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

- [ ] `SECRET_KEY` 已設定，且**不是** `change-me-in-production` 或任意手填字串
- [ ] `SECRET_KEY` 長度為 44 個字元（Fernet key 的 base64 編碼長度）
- [ ] 同一個 `SECRET_KEY` 同時用於 Fernet token 加密和 JWT 簽署

> 注意：目前 `SECRET_KEY` 同時承擔 Fernet 加密和 JWT 簽署兩種用途。
> 這在 Phase 3 是可接受的設計（見 CLAUDE.md 第十四節 Trade-off）。
> Phase 4 SaaS 若要分離，可另設 `JWT_SECRET_KEY`。

---

## 三、認證與密碼安全

- [ ] `AUTH_MODE=jwt` 已設定，啟用 JWT 驗證模式
- [ ] 使用者密碼以 **bcrypt（cost factor 12）** 存放（見 `backend/api/users.py`）
- [ ] `password_salt` 欄位雖存在但 bcrypt 已自動內嵌 salt，無安全疑慮
- [ ] JWT token 有效期 24 小時（`ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24`）
- [ ] `HTTPBearer` 自動要求 Bearer token，未授權請求回 401

---

## 四、中風險安全問題（Security Reviewer 回報）

以下項目為 Security Reviewer 在 Phase 4 審查後回報。**部署前必須確認狀態**。

| # | 問題 | 風險等級 | 目前做法 | 狀態 |
|---|------|---------|---------|------|
| S6 | `_state_store` 為 in-memory dict，重啟遺失、多 worker 不安全 | 中 | Phase 1-3 允許 in-memory；Phase 4 部署前改用 Redis session | [ ] 已知，接受 / [ ] 已修正 |
| S7 | `_flickr_request_tokens` 同上，in-memory | 中 | 同 S6 | [ ] 已知，接受 / [ ] 已修正 |
| S8 | Rate limit 設定在 API layer，若多 worker 各自計算則 limit 失效 | 中 | slowapi 預設 in-memory；若需精確 limit 需改 Redis backend | [ ] 已知，接受 / [ ] 已修正 |
| S9 | `password_salt` 欄位在 DB 中存空值，可能造成誤解 | 低 | bcrypt 內嵌 salt，欄位為歷史遺留，不影響安全 | [ ] 已知，接受 |
| S10 | JWT decode 未驗證 audience（`aud` claim） | 低 | 內部服務，aud 非必要；若對外服務建議加上 | [ ] 已知，接受 |
| S11 | OAuth state token 長度為 32 bytes（`secrets.token_hex(32)` = 64 hex chars） | 低 | 符合 CSRF 防護要求 | [x] 安全 |
| S12 | Fernet 加密 key 若輪換，舊 token 無法解密 | 中 | 目前無 key rotation 機制；輪換前需重新授權所有使用者 | [ ] 已知，接受 |
| S13 | `ALLOWED_ORIGINS` 若設錯（如包含 `*`），CORS 防護失效 | 中 | 確認生產環境只列出正式 domain | [ ] 待確認 |

---

## 五、OAuth Callback URL 更新

部署前必須在各服務的 App 設定頁更新 callback URL，否則 OAuth 流程會失敗。

### Google Cloud Console

- [ ] 前往 [console.cloud.google.com](https://console.cloud.google.com) → APIs & Services → Credentials
- [ ] 選擇你的 OAuth 2.0 Client
- [ ] 在 "Authorized redirect URIs" 已加入：
  ```
  https://<your-app>.fly.dev/api/v1/auth/google/callback
  ```

### Flickr App

- [ ] 前往 [flickr.com/services/apps](https://www.flickr.com/services/apps)
- [ ] 選擇你的 App → Edit
- [ ] "Callback URL" 已更新為：
  ```
  https://<your-app>.fly.dev/api/v1/auth/flickr/callback
  ```

---

## 六、DB Migration

- [ ] `fly.toml` 已設定 `release_command = "alembic upgrade head"`，每次部署自動執行
- [ ] 或手動確認最新 migration 已執行：
  ```bash
  fly ssh console --app photo-manager
  cd /app && alembic current
  # 確認輸出顯示 head revision
  ```

---

## 七、測試通過

```bash
cd /path/to/photo-manager
source .venv/bin/activate
pytest tests/ -v
```

- [ ] 所有 162 個測試通過（0 failed）
- [ ] 沒有 ERROR（只有 warning 可以接受）

---

## 八、Docker Build 驗證

```bash
# 本地驗證 Dockerfile 可正常 build
docker build -t photo-manager:test .

# 確認 image 可啟動
docker run --rm -e SECRET_KEY="$(python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')" \
  -e DATABASE_URL="sqlite:///./data.db" \
  -p 8000:8000 \
  photo-manager:test
```

- [ ] `docker build` 成功（0 errors）
- [ ] Container 啟動後 `GET /api/v1/stats` 回傳 200

---

## 九、HTTPS 確認

- [ ] `fly.toml` 已設定 `force_https = true`
- [ ] 部署後測試 HTTP → HTTPS redirect：
  ```bash
  curl -I http://<your-app>.fly.dev/
  # 應回傳 301 或 308 redirect 到 https://
  ```

---

## 十、最終部署指令

確認以上所有 [ ] 都打勾後，執行：

```bash
fly deploy --app photo-manager

# 監看部署狀態
fly logs --app photo-manager

# 部署成功後驗證
curl https://<your-app>.fly.dev/api/v1/stats
```
