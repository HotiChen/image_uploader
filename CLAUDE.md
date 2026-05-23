# Photo Manager — 系統設計規範 (System Design Spec)

> **本文件是所有開發工作的唯一權威來源。**
> 所有 Agent、開發者在開始任何任務前必須先讀完本文件。
> **若需變更本文件，必須先提出問題點並取得 Tim 的明確同意，不得自行修改。**

---

## 變更管控規則（Agent 必讀）

1. **禁止自行修改本文件**。若你認為某個設計有問題或需要調整，請以文字提出：
   - 問題點是什麼
   - 建議的變更內容
   - 變更的原因
   然後等待 Tim 同意後才能修改。

2. **禁止實作本文件未描述的功能**，除非 Tim 明確要求。

3. **技術決策若與本文件衝突，以本文件為準**。若有技術上的不可行性，提出說明，不要自行繞過。

4. **每個任務完成後，檢查你的實作是否與本文件一致**。若有偏差，主動回報。

---

## 一、專案目標

打造一個本地運行的多雲端照片管理工具，讓使用者能夠：

1. **統一瀏覽**分散在各雲端服務的照片
2. **統計**各服務的照片數量與剩餘儲存空間
3. **偵測重複**照片（跨服務比對）
4. **上傳照片**到指定的雲端服務

未來可擴充為 SaaS，架構從一開始就需考慮多租戶設計。

---

## 二、設計理念

### 核心原則

- **Adapter 模式**：每個雲端服務都是一個可插拔的 Adapter，主程式不感知底層差異
- **本地優先**：所有 metadata 快取在本地 SQLite，減少 API 呼叫次數
- **最小下載**：使用 thumbnail 計算 pHash，不需下載原始照片
- **SaaS Ready**：DB 從第一天就加 `user_id`，token 加密存放，方便日後遷移
- **漸進式開發**：MVP 先跑起來，再加功能，不過度設計

### 不做的事（明確排除）

- 不儲存原始照片到本地
- 不自動刪除任何雲端照片（只標記，讓使用者決定）
- 不做 AI 照片分類（超出範疇）
- 不支援影片（第一版僅照片）

---

## 三、技術棧（Tech Stack）

| 層次 | 技術 | 原因 |
|------|------|------|
| Backend | Python 3.11+ / FastAPI | 生態豐富、非同步支援好 |
| ORM | SQLAlchemy 2.x | SQLite/PostgreSQL 無縫切換 |
| DB（本地版） | SQLite | 零設定、單人使用足夠 |
| DB（SaaS版） | PostgreSQL | 多租戶並發寫入 |
| 背景任務（本地） | APScheduler | 輕量、不需額外服務 |
| 背景任務（SaaS） | Celery + Redis | 多機器擴展 |
| pHash | imagehash + Pillow | 業界標準 pHash 實作 |
| BK-tree | pybktree | 漢明距離快速搜尋 |
| HTTP Client | httpx（非同步） | FastAPI 生態標配 |
| Google API | google-auth + google-api-python-client | 官方 SDK |
| Flickr API | flickrapi | OAuth1 + REST |
| Cloudflare R2 | boto3（S3 相容） | R2 完全相容 S3 API |
| Frontend（MVP） | Vanilla HTML/CSS/JS | 快速開發，不依賴 build tool |
| Frontend（完整版） | React（按需升級） | 按需，不強制 |
| Token 加密 | cryptography（Fernet） | 對稱加密，簡單可靠 |
| 密碼 Hash | bcrypt | timing-safe、內建 salt、GPU 抵抗性（Phase 4 升級自 SHA-256） |

---

## 四、初始支援的雲端服務

| 服務 | 認證方式 | SDK/API |
|------|---------|---------|
| Google Photos | OAuth2 | Google Photos Library API |
| Google Drive | OAuth2（與 Photos 共用） | Google Drive API v3 |
| Flickr | OAuth1 | Flickr REST API |
| Cloudflare R2 | API Key（S3 相容） | boto3 |

### 擴充原則

新增服務只需新增一個 Adapter 檔案，實作 `StorageAdapter` 介面，並在 `config.yaml` 啟用。
主程式零修改。候選服務包含：Dropbox、OneDrive、Amazon Photos、自架 Nextcloud。

---

## 五、目錄結構

```
photo-manager/
├── backend/
│   ├── main.py                    # FastAPI entry point
│   ├── config.py                  # 設定讀取（env / config.yaml）
│   ├── database.py                # SQLAlchemy setup
│   │
│   ├── adapters/                  # Adapter Plugin 層
│   │   ├── base.py                # StorageAdapter 抽象介面（見第六節）
│   │   ├── google_photos.py
│   │   ├── google_drive.py
│   │   ├── flickr.py
│   │   ├── cloudflare_r2.py
│   │   └── registry.py            # 動態載入已啟用的 Adapter
│   │
│   ├── models/                    # SQLAlchemy ORM models（見第七節）
│   │   ├── user.py
│   │   ├── photo.py
│   │   ├── service_token.py
│   │   └── duplicate_group.py
│   │
│   ├── api/                       # FastAPI routers（見第八節）
│   │   ├── auth.py
│   │   ├── photos.py
│   │   ├── stats.py
│   │   ├── duplicates.py
│   │   ├── upload.py
│   │   └── users.py               # 使用者註冊、登入（Phase 4）
│   │
│   ├── dependencies.py            # get_current_user_id dependency（Phase 4）
│   ├── limiter.py                 # slowapi Rate Limiter（Phase 4）
│   │
│   ├── services/                  # 業務邏輯
│   │   ├── sync.py                # 同步各服務 metadata
│   │   ├── dedup.py               # 重複偵測引擎（見第九節）
│   │   └── upload.py              # 上傳協調
│   │
│   ├── utils/                     # 共用工具
│   │   └── crypto.py              # Fernet 加密/解密封裝
│   │
│   └── tasks/                     # 背景工作
│       ├── sync_task.py
│       ├── dedup_task.py
│       └── celery_app.py          # Celery app（Phase 4）
│
├── alembic/                       # DB migration（Phase 4）
│   ├── env.py
│   └── versions/
│       └── 001_initial_schema.py
├── alembic.ini
├── Dockerfile                     # Multi-stage build（Phase 4）
└── docker-compose.yml             # api + worker + redis + postgres（Phase 4）
│
├── frontend/
│   ├── index.html
│   ├── app.js
│   └── styles.css
│
├── config.yaml                    # 服務啟用設定
├── .env                           # OAuth keys、API tokens（不進版本控制）
├── .env.example                   # 範本（進版本控制）
├── requirements.txt
├── CLAUDE.md                      # 本文件
└── README.md
```

---

## 六、Adapter 介面定義（不可隨意更改）

```python
# adapters/base.py
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

@dataclass
class PhotoMeta:
    remote_id: str       # 該服務的原始 ID
    filename: str
    file_size: int       # bytes
    width: int | None
    height: int | None
    taken_at: datetime | None  # 拍攝時間（EXIF）
    thumbnail_url: str

@dataclass
class QuotaInfo:
    used_bytes: int
    total_bytes: int | None  # None = 無限制
    photo_count: int

class StorageAdapter(ABC):
    service_name: str  # 子類別必須定義為 class variable

    @abstractmethod
    async def list_photos(
        self, page_token: str | None = None
    ) -> tuple[list[PhotoMeta], str | None]:
        """回傳 (照片列表, 下一頁 token)，token=None 表示最後一頁"""

    @abstractmethod
    async def get_storage_quota(self) -> QuotaInfo: ...

    @abstractmethod
    async def upload(self, file_path: str, filename: str) -> PhotoMeta: ...

    @abstractmethod
    async def get_thumbnail_url(self, remote_id: str, size: int = 256) -> str: ...

    @abstractmethod
    async def validate_token(self) -> bool:
        """檢查 token 是否還有效，用於連線狀態 API"""
```

---

## 七、資料模型（DB Schema）

所有 table 必須包含 `user_id` 欄位，即使本地版只有一個使用者。

```sql
-- 使用者
CREATE TABLE users (
    id          TEXT PRIMARY KEY,   -- UUID
    email       TEXT UNIQUE,
    created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 各服務的 OAuth Token（Fernet 加密存放）
CREATE TABLE service_tokens (
    id            TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL REFERENCES users(id),
    service       TEXT NOT NULL,    -- 'google', 'flickr', 'r2', ...
    access_token  TEXT NOT NULL,    -- 加密
    refresh_token TEXT,             -- 加密
    token_expiry  DATETIME,
    extra_data    TEXT,             -- JSON，存 OAuth1 secret 等
    UNIQUE(user_id, service)
);

-- 照片 Metadata 快取（不存原始檔案）
CREATE TABLE photos (
    id            TEXT PRIMARY KEY,  -- 內部 UUID
    user_id       TEXT NOT NULL REFERENCES users(id),
    service       TEXT NOT NULL,     -- 來源服務名稱
    remote_id     TEXT NOT NULL,     -- 該服務的原始 ID
    filename      TEXT,
    file_size     INTEGER,           -- bytes
    width         INTEGER,
    height        INTEGER,
    taken_at      DATETIME,
    synced_at     DATETIME,
    thumbnail_url TEXT,
    phash         TEXT,              -- 64-bit pHash hex string，可為 NULL（尚未計算）
    UNIQUE(user_id, service, remote_id)
);
CREATE INDEX idx_photos_user_service ON photos(user_id, service);
CREATE INDEX idx_photos_phash        ON photos(user_id, phash);

-- 重複群組
CREATE TABLE duplicate_groups (
    id          TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL REFERENCES users(id),
    detected_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE duplicate_members (
    group_id  TEXT NOT NULL REFERENCES duplicate_groups(id),
    photo_id  TEXT NOT NULL REFERENCES photos(id),
    PRIMARY KEY (group_id, photo_id)
);

-- 儲存空間統計快取
CREATE TABLE storage_stats (
    user_id     TEXT NOT NULL REFERENCES users(id),
    service     TEXT NOT NULL,
    used_bytes  INTEGER,
    total_bytes INTEGER,   -- NULL = 無限制
    photo_count INTEGER,
    updated_at  DATETIME,
    PRIMARY KEY (user_id, service)
);
```

---

## 八、API 設計（REST Endpoints）

Base URL：`http://localhost:8000/api/v1`

### 認證
```
GET  /auth/{service}/start       → 回傳 OAuth 授權 URL
GET  /auth/{service}/callback    → OAuth callback，存 token
GET  /auth/status                → 各服務連線狀態 {service: connected|disconnected}
```

### 統計
```
GET  /stats                      → 所有服務的空間 + 照片數
GET  /stats/{service}            → 單一服務統計
```

### 同步
```
POST /sync                       → 觸發全部服務同步（背景執行，回傳 task_id）
POST /sync/{service}             → 觸發單一服務同步
GET  /sync/status                → 同步進度 {service: running|idle, progress: 0-100}
```

### 照片
```
GET  /photos                     → 列出照片
     query: service, page, limit, sort_by(taken_at|synced_at)
GET  /photos/{photo_id}          → 單張照片詳情
```

### 重複偵測
```
POST /duplicates/scan            → 觸發掃描（背景執行，回傳 task_id）
GET  /duplicates                 → 列出重複群組（含各成員資訊）
DELETE /duplicates/{group_id}/{photo_id}  → 標記為已處理（不刪除雲端照片）
```

### 上傳
```
POST /upload                     → multipart form
     fields: file (binary), target_service (string)
     回傳: PhotoMeta
```

---

## 九、重複偵測演算法

### 流程

1. 同步完成後，批次處理 `phash IS NULL` 的照片：
   - 下載 thumbnail（256px，節省流量）
   - 用 `imagehash.phash()` 計算 64-bit hash
   - 更新 `photos.phash`

2. 重複比對：
   - 用 BK-tree（pybktree）對所有 phash 做漢明距離搜尋
   - 漢明距離 ≤ 10 視為重複（可設定）
   - 結果寫入 `duplicate_groups` + `duplicate_members`
   - 每次只比對新增照片（增量比對，不重算所有）

### 閾值說明

| 漢明距離 | 意義 |
|---------|------|
| 0 | 完全相同（包含不同格式的同一張照片） |
| 1–5 | 輕微壓縮差異、縮圖品質不同 |
| 6–10 | 同場景、輕微裁切或濾鏡（建議閾值） |
| > 10 | 不同照片 |

---

## 十、認證流程

### Google OAuth2（Photos + Drive 共用）

1. `/auth/google/start`：產生隨機 state，存 session，回傳 Google 授權 URL
   - Scope：`photoslibrary.readonly` + `drive.readonly` + `drive.file`
2. Google callback → `/auth/google/callback?code=...&state=...`
   - 驗證 state（防 CSRF）
   - 用 code 換 `access_token` + `refresh_token`
   - Fernet 加密後存入 `service_tokens`（service='google'）
3. Token 過期（1 小時）自動 refresh，refresh_token 長期有效

### Flickr OAuth1

1. `/auth/flickr/start`：向 Flickr 取得 request_token，導向授權頁
2. `/auth/flickr/callback?oauth_token=...&oauth_verifier=...`
   - 用 verifier 換 `access_token` + `token_secret`
   - 兩者都加密存入 `extra_data`（JSON）

### Cloudflare R2（API Key）

- 不需 OAuth，直接從 `.env` 讀取 `R2_ACCESS_KEY`、`R2_SECRET_KEY`、`R2_ENDPOINT`、`R2_BUCKET`
- 驗證方式：嘗試呼叫 `list_objects`，成功則視為已連線

---

## 十一、開發順序（Phase）

### Phase 1 — MVP（目標：跑起來看到資料）✅ 已完成

- [x] DB schema + SQLAlchemy models
- [x] Cloudflare R2 Adapter（API Key，最簡單）
- [x] Google Drive Adapter + OAuth2 流程
- [x] `/stats` API
- [x] `/sync` API（前景同步，不需背景執行）
- [x] 最簡單的 HTML Dashboard（只顯示統計）

### Phase 2 — 核心功能 ✅ 已完成

- [x] Google Photos Adapter
- [x] Flickr Adapter + OAuth1 流程
- [x] pHash 計算 + 重複偵測
- [x] `/photos` 瀏覽 API + thumbnail 顯示
- [x] `/duplicates` API
- [x] Dashboard：照片瀏覽、重複列表

### Phase 3 — 完整功能 ✅ 已完成

- [x] 上傳功能（`/upload`）
- [x] 背景同步（APScheduler）
- [x] 同步進度 polling（或 WebSocket）
- [x] Token 加密存放
- [x] 完整錯誤處理 + retry 邏輯（指數退避）

### Phase 4 — SaaS 遷移 ✅ 已完成（部署除外）

- [x] 加入使用者登入（FastAPI Users + JWT）
- [x] 切換 PostgreSQL（alembic migration 已建立）
- [ ] OAuth callback URL 改為正式 domain（ops 工作，部署時處理）
- [x] 背景任務改 Celery + Redis
- [x] Docker 化（Dockerfile + docker-compose.yml）
- [ ] 部署到 Fly.io 或 Railway（待執行）

---

## 十二、SaaS 遷移檢查清單

### 資料層
- [ ] SQLite → PostgreSQL（改 `DATABASE_URL` 環境變數）
- [ ] 確認所有 query 都有 `WHERE user_id = ?`（防資料洩漏）
- [ ] Token 加密 key 改用 per-user key 或雲端 KMS

### 認證層
- [ ] 加入使用者系統（FastAPI Users 推薦）
- [ ] Google Cloud Console 加入正式 domain 為 redirect URI
- [ ] Flickr App 更新 callback URL
- [ ] Session 改用 JWT（無狀態，方便多機器部署）

### 部署層
- [ ] 加入 Dockerfile + docker-compose
- [ ] 環境變數改用 Secret Manager（不用 .env 檔）
- [ ] 背景任務：APScheduler → Celery + Redis
- [ ] 設定 Rate Limiting（slowapi）
- [ ] 設定 CORS（正式 domain）
- [ ] 強制 HTTPS

### API Rate Limit 注意事項

| 服務 | Limit |
|------|-------|
| Google Photos API | 10,000 req/day（免費） |
| Flickr API | 3,600 req/hour |
| Cloudflare R2 | 無特別限制（按量計費） |

---

## 十三、環境設定範本（.env.example）

```bash
# Google OAuth2
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
GOOGLE_REDIRECT_URI=http://localhost:8000/api/v1/auth/google/callback

# Flickr OAuth1
FLICKR_API_KEY=
FLICKR_API_SECRET=
FLICKR_REDIRECT_URI=http://localhost:8000/api/v1/auth/flickr/callback

# Cloudflare R2
R2_ACCESS_KEY=
R2_SECRET_KEY=
R2_ENDPOINT=https://<account_id>.r2.cloudflarestorage.com
R2_BUCKET=

# App
SECRET_KEY=                        # Fernet 加密 key，用 Fernet.generate_key() 產生
DATABASE_URL=sqlite:///./data.db   # 本地版；SaaS 版改為 postgresql://...
LOCAL_USER_ID=local                # 本地版固定 user_id
```

---

## 十四、Trade-off 記錄

| 決策 | 選擇 | 捨棄 | 原因 |
|------|------|------|------|
| Frontend | Vanilla JS | React | MVP 快速開發；之後按需升級 |
| 重複偵測 | pHash + thumbnail | MD5 原圖 | 不需下載原圖；pHash 對壓縮/格式轉換有容忍度 |
| 背景任務 | APScheduler | Celery | 本地版不需 Redis；SaaS 再升級 |
| DB | SQLite → PostgreSQL | 只用 PostgreSQL | 本地版零設定；ORM 抽象層保證可切換 |
| Token 儲存 | Fernet 加密存 DB | OS Keychain | 跨平台相容；SaaS 版直接用 KMS 替換 |
| 縮圖大小 | 256px | 512px / 原圖 | 節省頻寬；256px 對 pHash 已足夠精確 |
| OAuth state | in-memory dict（Phase 1-3）| Redis session | 本地單 worker 夠用；Phase 4 SaaS 再換 Redis |

---

## 十五、Agent 分工

本專案由多個專責 Agent 協作完成，每個 Agent 讀取本文件後才能開始工作。

### 核心 Agents（每個 Phase 都會用到）

| Agent | 技能 | 職責 |
|-------|------|------|
| **Developer** | `general-purpose` | 實作程式碼，Phase 的主力 |
| **Code Reviewer** | `engineering:code-review` | 每個 Phase 完成後審查程式碼品質 |
| **Security Reviewer** | `security-review` | 審查 OAuth 流程、Token 加密、API 安全 |
| **Debugger** | `engineering:debug` | 修 bug、追查執行期錯誤 |

### 按 Phase 出動的 Agents

```
Phase 1 — MVP
  Developer → Code Reviewer

Phase 2 — 核心功能
  Developer（Flickr、pHash、重複偵測）
  → Security Reviewer（OAuth1、Fernet Token）
  → Testing Strategy（規劃測試計畫）

Phase 3 — 完整功能
  Developer（上傳、APScheduler、WebSocket）
  → Debugger（背景任務、OAuth 邊界情況）
  → Code Reviewer

Phase 4 — SaaS
  Architecture（多租戶設計決策）
  → Developer（PostgreSQL、Celery、Docker）
  → Security Reviewer（JWT、Rate Limiting、HTTPS）
  → Deploy Checklist（Fly.io / Railway 上線）
```

### 輔助 Agents（按需）

| Agent | 技能 | 使用時機 |
|-------|------|---------|
| System Designer | `engineering:system-design` | 需要重大架構決策時 |
| Tech Debt | `engineering:tech-debt` | Phase 3 後整理技術債 |
| Documentation | `engineering:documentation` | 產生 API 文件、README |
| Testing Strategy | `engineering:testing-strategy` | 規劃 unit / integration 測試 |
| Standup | `engineering:standup` | 定期產生進度摘要 |

### Agent 行為規範

1. 每個 Agent 開始工作前必須讀完本文件
2. 不得跨越自己的職責範圍（Developer 不做 Security Review，反之亦然）
3. 若發現問題超出自己的職責，回報給 Tim，由 Tim 決定召喚哪個 Agent
4. 任何需要變更本文件的發現，整理成清單回報，不得自行修改

---

## 十六、已知問題與待決定事項

> 此節記錄 Agent 在實作過程中回報的問題，等待 Tim 決策後更新。

### Phase 1 實作後發現（Developer 回報）

| # | 問題 | 目前做法 | 建議 | 狀態 |
|---|------|---------|------|------|
| 1 | OAuth state 用 in-memory dict，重啟 server 遺失，多 worker 不安全 | in-memory `_state_store` | Phase 1-3 允許 in-memory；Phase 4 換 Redis | ✅ 已決定，見十四節 Trade-off |
| 2 | `backend/utils/` 目錄原本不在規範的目錄結構內 | 已新增 `backend/utils/crypto.py` | 已補充到第五節目錄結構 | ✅ 已更新 |
| 3 | `GET /sync/status` 與 `POST /sync/{service}` 路由在文件排列容易誤解（實際因 HTTP method 不同不衝突） | 無問題 | 文件說明已足夠，無需修改 | ✅ 確認無問題 |
| 4 | Flickr `flickrapi` 套件是同步的，Phase 2 實作時需特別處理 | Phase 2 尚未實作 | Phase 2 Developer 實作時用 `asyncio.run_in_executor` 包裝 | ✅ Phase 2 已處理 |

### Phase 2 實作後發現（Developer 回報）

| # | 問題 | 目前做法 | 建議 | 狀態 |
|---|------|---------|------|------|
| 5 | `backend/config.py` 使用 Pydantic V2 舊式 `class Config`，產生 DeprecationWarning | 可正常運行，只是 warning | Phase 3 升級為 `model_config = ConfigDict(...)` | ✅ Phase 3 已修復 |
| 6 | `sync.py` 的 adapter 載入邏輯目前不支援 `google_photos` 和 `flickr` | fallback 給 google_drive | Phase 3 補上完整 adapter 載入 | ✅ Phase 3 已修復 |
| 7 | Google Photos Library API 的 `mediaItems.list` 不回傳 `file_size`（API 限制） | `file_size=0` 作為預設值 | 文件中補記此 API 限制，非 bug | ✅ 已知限制，接受現狀 |

### Phase 3 實作後發現（Developer 回報）

| # | 問題 | 目前做法 | 建議 | 狀態 |
|---|------|---------|------|------|
| 8 | `HTTP_422_UNPROCESSABLE_ENTITY` 在新版 Starlette 已 deprecated，應改為 `HTTP_422_UNPROCESSABLE_CONTENT` | 功能正常，只有 deprecation warning | Phase 4 升級時一併修改 | ⏳ Phase 4 處理 |
| 9 | `backend/api/upload.py` 為新建檔案，未在第五節目錄結構列出 | 已補充到第五節 | 已更新 | ✅ 已更新 |
| 10 | Phase 3 checklist「Token 加密存放」實際上 Phase 1 已實作（crypto.py），Phase 3 只確認正確運作 | 已標記完成 | 接受現狀 | ✅ 確認完成 |

### Phase 4 實作後發現（Developer 回報）

| # | 問題 | 目前做法 | 建議 | 狀態 |
|---|------|---------|------|------|
| 11 | `backend/dependencies.py`、`backend/limiter.py` 未列在第五節目錄結構 | 已補充到第五節 | 已更新 | ✅ 已更新 |
| 12 | `backend/api/users.py` 未列在第五節 | 已補充到第五節 | 已更新 | ✅ 已更新 |
| 13 | `backend/tasks/celery_app.py` 和 `alembic/` 目錄未列在第五節 | 已補充到第五節 | 已更新 | ✅ 已更新 |
| 14 | User model 新增了 `password_hash`、`password_salt` 欄位，第七節 DB Schema 未更新 | 實作中已加入 | 建議補充到第七節 users table | ⏳ 待 Tim 決定是否更新文件 |
| 15 | Phase 4 checklist 中「OAuth callback URL」和「部署到 Fly.io」屬 ops 工作，TDD 階段無法涵蓋 | 標記為待執行 | 部署時由 Deploy Checklist agent 處理 | ⏳ 部署時處理 |
| 16 | 密碼 hashing 目前使用 SHA-256+salt，非 bcrypt/argon2 | 功能正常，但安全性較低 | Security Reviewer 審查後決定是否升級 | ✅ 已升級為 bcrypt（rounds=12） |

### Deploy Checklist 審查後發現

| # | 問題 | 目前做法 | 建議 | 狀態 |
|---|------|---------|------|------|
| 17 | `requirements.txt` 缺少 `bcrypt`，Docker 環境 runtime 會崩潰 | 已補上 `bcrypt==4.2.1` | 已修復 | ✅ 已修復 |
| 18 | `docker-compose.yml` 缺少 `GOOGLE_REDIRECT_URI`、`FLICKR_REDIRECT_URI`、`LOCAL_USER_ID` | 已補齊三個環境變數到 api/worker service | 已修復 | ✅ 已修復 |
| 19 | `api` service 缺少 healthcheck，其他 service 無法以 `service_healthy` 依賴它 | 已補上 healthcheck 區塊 | 已修復 | ✅ 已修復 |
| 20 | `SECRET_KEY` 同時承擔 Fernet 加密 + JWT 簽名兩種用途，違反密碼學最小權限原則 | 共用 `SECRET_KEY` | 建議加入獨立 `JWT_SECRET_KEY`；部署前處理 | ⏳ SaaS 部署前處理 |

### Security Review 發現（Security Reviewer 回報）

#### 高風險（必須在部署前修復）

| # | 問題 | 影響範圍 | 狀態 |
|---|------|---------|------|
| S1 | `DELETE /duplicates/{group_id}/{photo_id}` 缺少認證與 ownership 驗證（IDOR 漏洞） | `backend/api/duplicates.py` | ✅ 已修復 |
| S2 | `POST /upload` 缺少 `get_current_user_id` 認證 | `backend/api/upload.py` | ✅ 已修復 |
| S3 | 所有 sync endpoints 完全無認證，可被匿名觸發耗盡 API quota | `backend/api/sync.py` | ✅ 已修復 |
| S4 | `SECRET_KEY` 未設定時靜默產生臨時 key，server 重啟後所有加密 token 無法解密 | `backend/utils/crypto.py` | ✅ 已修復（空值時 raise RuntimeError） |
| S5 | 密碼 hashing 使用 SHA-256，不適合生產環境，SaaS 上線前必須升級為 bcrypt/argon2 | `backend/api/users.py` | ✅ 已升級為 bcrypt（rounds=12） |

#### 中風險（建議修復）

| # | 問題 | 影響範圍 | 狀態 |
|---|------|---------|------|
| S6 | 密碼比對使用 `==`，存在 timing attack 風險 | `backend/api/users.py` | ⏳ 待修復 |
| S7 | `RegisterRequest.email` 未用 `EmailStr`，無格式驗證 | `backend/api/users.py` | ⏳ 待修復 |
| S8 | login / register endpoint 無 rate limiting | `backend/api/users.py` | ⏳ 待修復 |
| S9 | Google OAuth callback 將 `client_secret` 存入加密 token（應只留在 .env） | `backend/api/auth.py` | ⏳ 待修復 |
| S10 | `GET /auth/status` 無認證保護，可被匿名查詢連線狀態 | `backend/api/auth.py` | ⏳ 待修復 |
| S11 | OAuth callback 在 JWT mode 下永遠把 token 綁 "local" user，多租戶設計缺陷 | `backend/api/auth.py` | ⏳ 待修復（SaaS 部署前） |
| S12 | 上傳 MIME 驗證只依賴 Content-Type header，可被偽造繞過 | `backend/api/upload.py` | ⏳ 待修復 |
| S13 | 上傳無檔案大小上限，可被 DoS | `backend/api/upload.py` | ⏳ 待修復 |

#### 已確認安全的項目

- Google OAuth2 CSRF 防護（state 驗證）✅
- OAuth Token Fernet 加密存放 ✅
- 多租戶 user_id 隔離（GET /photos、/stats、/duplicates）✅
- CORS 白名單設定 ✅
- Flickr OAuth1 token 雙重保護 ✅
- Google token refresh 無洩漏 ✅
