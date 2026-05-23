# Photo Manager

本地運行的多雲端照片管理工具，統一瀏覽、統計、去重、上傳分散在各雲端服務的照片。

---

## 核心功能

- **統一瀏覽** — 一個介面查看分散在 Google Photos、Google Drive、Flickr、Cloudflare R2 的所有照片
- **儲存統計** — 即時顯示各服務的照片數量與剩餘空間
- **重複偵測** — 基於 pHash（感知雜湊）跨服務比對，容忍壓縮差異
- **上傳照片** — 選擇目標服務，一鍵上傳

---

## 快速開始

詳細步驟請參考 [docs/local-setup.md](docs/local-setup.md)。

簡要流程：

```bash
# 1. 安裝依賴
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. 設定環境變數
cp .env.example .env
# 編輯 .env，填入 OAuth keys 和 SECRET_KEY

# 3. 生成 Fernet Secret Key（必須使用此指令，不可手動填寫）
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

# 4. 執行 DB migration
alembic upgrade head

# 5. 啟動
uvicorn backend.main:app --reload --port 8000
```

打開 [http://localhost:8000](http://localhost:8000)

---

## 系統架構

```
                    Browser
                      |
                      v
             ┌─────────────────┐
             │   FastAPI API   │  :8000
             │  (uvicorn)      │
             └────────┬────────┘
                      |
        ┌─────────────┼─────────────┐
        |             |             |
        v             v             v
  ┌──────────┐ ┌──────────┐ ┌──────────────┐
  │  SQLite  │ │ Adapter  │ │  APScheduler │
  │  (local) │ │ Registry │ │  (bg sync)   │
  │  or PG   │ └──────────┘ └──────────────┘
  └──────────┘      |
              ┌─────┴──────────────────────┐
              |         |         |        |
              v         v         v        v
         Google     Google     Flickr  Cloudflare
         Photos     Drive              R2
```

SaaS 模式（Phase 4）：SQLite → PostgreSQL，APScheduler → Celery + Redis

---

## Tech Stack

| 層次 | 技術 |
|------|------|
| Backend | Python 3.11+ / FastAPI |
| ORM | SQLAlchemy 2.x |
| DB（本地） | SQLite |
| DB（SaaS） | PostgreSQL |
| 背景任務（本地） | APScheduler |
| 背景任務（SaaS） | Celery + Redis |
| pHash 計算 | imagehash + Pillow |
| 重複搜尋 | pybktree（BK-tree 漢明距離） |
| HTTP Client | httpx（非同步） |
| Google API | google-auth + google-api-python-client |
| Flickr API | flickrapi（OAuth1） |
| Cloudflare R2 | boto3（S3 相容） |
| Token 加密 | cryptography（Fernet） |
| 認證（SaaS） | python-jose JWT + bcrypt |
| Rate Limiting | slowapi |
| DB Migration | alembic |
| Frontend | Vanilla HTML/CSS/JS |

---

## 支援的雲端服務

| 服務 | 認證方式 | 狀態 |
|------|---------|------|
| Google Photos | OAuth2 | 支援 |
| Google Drive | OAuth2（與 Photos 共用） | 支援 |
| Flickr | OAuth1 | 支援 |
| Cloudflare R2 | API Key（S3 相容） | 支援 |
| Dropbox | OAuth2 | 計畫中 |
| OneDrive | OAuth2 | 計畫中 |
| Amazon Photos | OAuth2 | 計畫中 |

新增服務只需實作 `StorageAdapter` 介面並在 `config.yaml` 啟用，主程式無需修改。

---

## 文件

- [本地開發快速入門](docs/local-setup.md)
- [Fly.io 部署指南](docs/deploy-flyio.md)
- [部署前檢查清單](docs/pre-deploy-checklist.md)
- [系統設計規範](CLAUDE.md)
