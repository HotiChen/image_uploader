# Fly.io 部署指南

## 前置條件

- 已完成 `docs/pre-deploy-checklist.md` 所有項目
- Docker Desktop 可正常運作（用於本地驗證）
- Fly.io 帳號

---

## 1. 安裝 flyctl

```bash
# macOS
brew install flyctl

# 或用官方安裝腳本
curl -L https://fly.io/install.sh | sh

# 確認安裝
fly version
```

---

## 2. 登入 Fly.io

```bash
fly auth login
# 會開啟瀏覽器，完成 OAuth 登入

fly auth whoami  # 確認登入狀態
```

---

## 3. 建立 Fly App

在專案根目錄執行：

```bash
fly apps create photo-manager
# 或指定 region（台灣/亞洲最近的是 nrt = Tokyo）
fly apps create photo-manager --region nrt
```

---

## 4. fly.toml 完整範本

將以下內容儲存為專案根目錄的 `fly.toml`：

```toml
# fly.toml — Photo Manager Fly.io configuration
# 請將 <YOUR_APP_NAME> 換成你的 app 名稱

app = "photo-manager"
primary_region = "nrt"  # Tokyo；可改為 sin (Singapore) / hkg (Hong Kong)

[build]
  dockerfile = "Dockerfile"

[env]
  PORT = "8000"
  AUTH_MODE = "jwt"
  TASK_BACKEND = "celery"
  ALLOWED_ORIGINS = "https://photo-manager.fly.dev"

[http_service]
  internal_port = 8000
  force_https = true
  auto_stop_machines = true
  auto_start_machines = true
  min_machines_running = 1

  [http_service.concurrency]
    type = "connections"
    hard_limit = 100
    soft_limit = 80

[[vm]]
  cpu_kind = "shared"
  cpus = 1
  memory_mb = 512

[processes]
  app = "uvicorn backend.main:app --host 0.0.0.0 --port 8000 --workers 2"
  worker = "celery -A backend.tasks.celery_app.celery_app worker --loglevel=info --concurrency=2"

[[statics]]
  guest_path = "/app/frontend"
  url_prefix = "/static"
```

---

## 5. Fly Postgres 建立與連結

```bash
# 建立 Postgres cluster（免費層：1 CPU, 256MB RAM, 1GB storage）
fly postgres create \
  --name photo-manager-db \
  --region nrt \
  --initial-cluster-size 1 \
  --vm-size shared-cpu-1x \
  --volume-size 1

# 將 Postgres 附加到 app（自動設定 DATABASE_URL secret）
fly postgres attach photo-manager-db --app photo-manager

# 確認 DATABASE_URL 已設定
fly secrets list --app photo-manager | grep DATABASE_URL
```

---

## 6. Upstash Redis 設定（Celery broker）

Fly.io 原生 Redis 已停止支援，改用 Upstash（免費層夠用）：

```bash
# 方法 A：透過 Fly.io Extensions（推薦）
fly ext upstash redis create \
  --name photo-manager-redis \
  --region nrt \
  --app photo-manager
# 此指令會自動設定 REDIS_URL secret

# 方法 B：手動設定（已有 Upstash Redis URL）
fly secrets set REDIS_URL="rediss://:password@hostname:port" \
  --app photo-manager
```

---

## 7. 設定所有 Secrets

```bash
# 一次設定所有環境變數（從 .env 複製真實值）
fly secrets set \
  SECRET_KEY="<Fernet.generate_key() 產生的 key>" \
  GOOGLE_CLIENT_ID="<your_google_client_id>" \
  GOOGLE_CLIENT_SECRET="<your_google_client_secret>" \
  GOOGLE_REDIRECT_URI="https://photo-manager.fly.dev/api/v1/auth/google/callback" \
  FLICKR_API_KEY="<your_flickr_api_key>" \
  FLICKR_API_SECRET="<your_flickr_api_secret>" \
  FLICKR_REDIRECT_URI="https://photo-manager.fly.dev/api/v1/auth/flickr/callback" \
  R2_ACCESS_KEY="<your_r2_access_key>" \
  R2_SECRET_KEY="<your_r2_secret_key>" \
  R2_ENDPOINT="https://<account_id>.r2.cloudflarestorage.com" \
  R2_BUCKET="<your_bucket_name>" \
  LOCAL_USER_ID="local" \
  --app photo-manager

# 確認所有 secrets 已設定
fly secrets list --app photo-manager
```

**注意**：`DATABASE_URL` 和 `REDIS_URL` 應已由步驟 5 和 6 自動設定。

---

## 8. 執行 DB Migration

部署前先跑 alembic migration（透過 fly console）：

```bash
# 方法 A：部署前用 fly ssh console 執行（需先部署一次）
fly ssh console --app photo-manager
# 進入 container 後：
cd /app && alembic upgrade head

# 方法 B：用 fly release_command（推薦，在每次部署時自動執行）
# 在 fly.toml 加入：
# [deploy]
#   release_command = "alembic upgrade head"
```

建議在 `fly.toml` 加入 `release_command`：

```toml
[deploy]
  release_command = "alembic upgrade head"
```

---

## 9. 首次部署

```bash
# 在專案根目錄執行
fly deploy --app photo-manager

# 監看部署日誌
fly logs --app photo-manager

# 確認 machines 狀態
fly status --app photo-manager
```

---

## 10. Celery Worker 部署

`fly.toml` 已在 `[processes]` 定義 `worker` process。Fly.io 會同時啟動 `app` 和 `worker` 兩個 process 群組。

確認 worker 正常運行：

```bash
# 查看所有 machines
fly machines list --app photo-manager

# 查看 worker logs
fly logs --app photo-manager --process-group worker
```

若需要 scale worker：

```bash
fly scale count worker=2 --app photo-manager
```

---

## 11. 更新 OAuth Callback URL

### Google Cloud Console

1. 前往 [console.cloud.google.com](https://console.cloud.google.com)
2. APIs & Services → Credentials → 選擇你的 OAuth 2.0 Client
3. 在 "Authorized redirect URIs" 加入：
   ```
   https://photo-manager.fly.dev/api/v1/auth/google/callback
   ```
4. 儲存

### Flickr App

1. 前往 [flickr.com/services/apps](https://www.flickr.com/services/apps)
2. 選擇你的 App → Edit
3. 更新 "Callback URL"：
   ```
   https://photo-manager.fly.dev/api/v1/auth/flickr/callback
   ```
4. 儲存

---

## 12. 部署後驗證

```bash
# 1. 確認服務回應
curl https://photo-manager.fly.dev/api/v1/stats

# 2. 確認 health check
curl https://photo-manager.fly.dev/api/v1/stats | python3 -m json.tool

# 3. 確認 HTTPS 強制 redirect
curl -I http://photo-manager.fly.dev/

# 4. 確認各雲端服務 auth 狀態
curl https://photo-manager.fly.dev/api/v1/auth/status

# 5. 確認 worker 有在跑（觸發一次 sync）
curl -X POST https://photo-manager.fly.dev/api/v1/sync

# 6. 查看即時 logs
fly logs --app photo-manager
```

---

## 常用管理指令

```bash
# 查看 app 狀態
fly status --app photo-manager

# SSH 進入 container
fly ssh console --app photo-manager

# 查看 secrets（只顯示 key 名稱，不顯示值）
fly secrets list --app photo-manager

# 更新單一 secret
fly secrets set SECRET_KEY="new-value" --app photo-manager

# Scale up
fly scale vm shared-cpu-2x --app photo-manager
fly scale count app=2 --app photo-manager

# 查看 Postgres 連線資訊
fly postgres connect -a photo-manager-db

# 回滾到上一個部署
fly releases --app photo-manager
fly deploy --image <previous-image> --app photo-manager
```

---

## 注意事項

- Fly.io 免費層每月有機器小時限制，若有閒置需求可設 `auto_stop_machines = true`
- `min_machines_running = 1` 確保至少一台機器常駐，避免冷啟動
- Fly Postgres 不包含在免費層，需要付費（最低 $0.15/GB/month）
- 定期備份 Postgres：`fly postgres backup list --app photo-manager-db`
