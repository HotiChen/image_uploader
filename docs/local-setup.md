# 本地開發快速入門

## 前置條件

- Python 3.11+
- pip（建議搭配 venv 或 conda）
- Git

---

## 1. Clone 與安裝依賴

```bash
git clone <repo-url> photo-manager
cd photo-manager

# 建立虛擬環境
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

# 安裝所有依賴
pip install -r requirements.txt
```

---

## 2. 設定環境變數（.env）

複製範本並填入真實值：

```bash
cp .env.example .env
```

用編輯器打開 `.env`，逐一填入下列設定：

### 2a. 生成 Fernet Secret Key

**這個 key 用於加密 OAuth token，必須用以下指令產生，不可手動輸入任意字串：**

```bash
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

複製輸出結果，貼到 `.env` 的 `SECRET_KEY=` 後面。

---

## 3. Google OAuth2 App 設定

### 建立 Google Cloud Project

1. 前往 [console.cloud.google.com](https://console.cloud.google.com)
2. 建立新專案（或選擇現有專案）
3. 左側選單 → APIs & Services → Library
4. 啟用以下兩個 API：
   - **Google Photos Library API**
   - **Google Drive API**

### 建立 OAuth 2.0 憑證

1. APIs & Services → Credentials → Create Credentials → OAuth 2.0 Client IDs
2. Application type：**Web application**
3. Name：`Photo Manager (Local)`
4. Authorized redirect URIs，加入：
   ```
   http://localhost:8000/api/v1/auth/google/callback
   ```
5. 建立後，複製 **Client ID** 和 **Client Secret**

### 設定 OAuth Consent Screen

1. APIs & Services → OAuth consent screen
2. User Type：**External**（測試時選此，讓你自己的 Google 帳號能授權）
3. App name、User support email 填入任意值
4. Scopes：加入
   - `https://www.googleapis.com/auth/photoslibrary.readonly`
   - `https://www.googleapis.com/auth/drive.readonly`
   - `https://www.googleapis.com/auth/drive.file`
5. Test users：加入你的 Google Email

### 填入 .env

```bash
GOOGLE_CLIENT_ID=<複製的 Client ID>
GOOGLE_CLIENT_SECRET=<複製的 Client Secret>
GOOGLE_REDIRECT_URI=http://localhost:8000/api/v1/auth/google/callback
```

---

## 4. Flickr App 申請

1. 前往 [flickr.com/services/apps/create](https://www.flickr.com/services/apps/create)
2. 選擇 **Apply for a Non-Commercial Key**（個人使用）
3. 填入 App 名稱與說明
4. 申請後，記錄 **Key** 和 **Secret**
5. 編輯 App 設定，將 **Callback URL** 設為：
   ```
   http://localhost:8000/api/v1/auth/flickr/callback
   ```

### 填入 .env

```bash
FLICKR_API_KEY=<你的 Key>
FLICKR_API_SECRET=<你的 Secret>
FLICKR_REDIRECT_URI=http://localhost:8000/api/v1/auth/flickr/callback
```

---

## 5. Cloudflare R2 設定

### 建立 R2 Bucket

1. 登入 [Cloudflare Dashboard](https://dash.cloudflare.com)
2. 左側選單 → R2 Object Storage
3. Create bucket，輸入 bucket 名稱（例如 `photo-manager`）

### 建立 API Token

1. 右上角頭像 → My Profile → API Tokens
2. Create Token → Custom token
3. 設定：
   - Token name：`photo-manager-r2`
   - Permissions：`Object Read & Write`（選擇你的 bucket）
4. 建立後記錄 **Access Key ID** 和 **Secret Access Key**
5. 在 R2 首頁找到你的 **Account ID**（右側欄）

### 填入 .env

```bash
R2_ACCESS_KEY=<Access Key ID>
R2_SECRET_KEY=<Secret Access Key>
R2_ENDPOINT=https://<account_id>.r2.cloudflarestorage.com
R2_BUCKET=<bucket 名稱>
```

---

## 6. 啟用服務（config.yaml）

根據你申請到的服務，編輯 `config.yaml`：

```yaml
services:
  google_drive:
    enabled: true     # 改為 true 啟用
  google_photos:
    enabled: true     # 改為 true 啟用
  flickr:
    enabled: true     # 改為 true 啟用
  cloudflare_r2:
    enabled: true     # 改為 true 啟用
```

若某個服務尚未設定，保持 `enabled: false`，不會影響其他服務。

---

## 7. 執行 DB Migration

```bash
alembic upgrade head
```

成功後會建立 `data.db`（SQLite）並建立所有 table。

---

## 8. 啟動伺服器

```bash
uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
```

打開瀏覽器：[http://localhost:8000](http://localhost:8000)

---

## 9. 連線各服務並觸發同步

### Google（Google Drive 或 Google Photos）

1. 瀏覽器前往：
   ```
   http://localhost:8000/api/v1/auth/google/start
   ```
2. 跳轉到 Google 授權頁，選擇你的帳號並允許
3. Callback 成功後回傳 `{"status": "ok"}`

### Flickr

1. 前往：
   ```
   http://localhost:8000/api/v1/auth/flickr/start
   ```
2. 跳轉到 Flickr 授權頁，允許後自動 callback

### Cloudflare R2

R2 不需要 OAuth，只要 `.env` 填入正確即可。
確認連線狀態：

```bash
curl http://localhost:8000/api/v1/auth/status
```

預期輸出：

```json
{
  "google": "connected",
  "flickr": "connected",
  "cloudflare_r2": "connected"
}
```

### 觸發同步

```bash
# 同步所有服務
curl -X POST http://localhost:8000/api/v1/sync

# 同步特定服務
curl -X POST http://localhost:8000/api/v1/sync/google_drive
```

---

## 10. 執行測試

```bash
# 執行所有測試
pytest tests/ -v

# 執行特定測試
pytest tests/test_dedup.py -v
pytest tests/test_upload.py -v
```

---

## 常見問題

### Q: `alembic upgrade head` 失敗，提示找不到 module

確認你在虛擬環境中，且工作目錄是專案根目錄（有 `alembic.ini` 的那層）。

### Q: Google OAuth callback 後頁面空白

確認 Google Cloud Console 的 redirect URI 完全符合（包含 `http://`，不是 `https://`）。

### Q: Flickr OAuth 提示 `oauth_problem=callback_not_confirmed`

確認 Flickr App 的 Callback URL 已設定，並與 `.env` 的 `FLICKR_REDIRECT_URI` 一致。

### Q: R2 連線失敗

確認 `R2_ENDPOINT` 格式為 `https://<account_id>.r2.cloudflarestorage.com`（注意 account_id 在子域名，不是路徑）。

### Q: 重複偵測沒有結果

需要先觸發 pHash 計算：

```bash
curl -X POST http://localhost:8000/api/v1/duplicates/scan
```
