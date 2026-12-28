# MCL 打卡伺服器版

常駐在一台主機上，時間到自動到人事系統（HumanSys）簽到、簽退。每個人在網頁面板設定自己的班表、請假日和通知。

GitHub Actions 的排程不保證準時：2026 年 10 月實測，17:10 的簽退晚了約 7 小時，跨過午夜後就無法簽退。需要準時打卡請用這個版本。

原本用 GitHub Actions 執行的版本在上一層目錄，兩者互不影響。**同一個人不要兩邊同時開排程。**

## 使用前要知道

- 打卡會留下真實的工時紀錄。系統只看班表，不知道人有沒有到，沒上班的日子要設請假或按跳過。
- 主機會保存每個人的 Portal 密碼或 cookie。資料有加密，但能管理主機的人技術上仍能解密，只給彼此信任的人使用。
- 遇到 CAPTCHA 會停下並通知，不會代解。主機要在校內網路，或開啟下面的 WireGuard。

## 部署

需要 Docker 與 Docker Compose。

```sh
cd server
./setup.sh                      # 產生 .env 和加密金鑰
docker compose up -d --build
docker compose logs app         # 找到管理員的註冊連結
```

用紀錄裡的連結註冊第一個帳號，它就是管理員。其他人由管理員在「管理」頁建立邀請連結。

第一次使用請依序做：

1. 「設定」填 Portal 登入資料，會自動測試登入，不會打卡。
2. 「排班」加入時段。
3. 「設定」加入 Discord 通知，並送出測試通知。

### 放在遠端（GCP 等）

1. `.env` 的 `PUBLIC_URL` 改成 `https://` 開頭的正式網址。
2. `BIND` 維持 `127.0.0.1:8080`，前面放 Cloudflare Tunnel 或 Caddy 提供 HTTPS。不要把 8080 直接開到外網。
3. 開啟 WireGuard，讓連線從校內出去。
4. 記憶體只有 1 GB 時，把 `MAX_BROWSERS` 設為 `1`。

### WireGuard（選用）

把設定檔放在 `server/wg0.conf`，再取消 `.env` 裡這行的註解：

```sh
COMPOSE_FILE=compose.yml:compose.wireguard.yml
```

重新執行 `docker compose up -d`。只有打卡用的瀏覽器走通道，面板不受影響，也不需要特權容器。
設定檔的 `AllowedIPs` 要包含學校網站（`140.115.0.0/16` 或 `0.0.0.0/0`）；有寫 `DNS` 的話，那台 DNS 也要能從通道連到。
通道中斷時打卡會失敗並通知，不會改走一般網路。

### Discord bot（選用）

只用 webhook 的人不需要這一段。要私訊和「這次跳過」按鈕才要設定：

1. 在 [Discord Developer Portal](https://discord.com/developers/applications) 建立應用程式，複製 bot token 到 `.env` 的 `DISCORD_BOT_TOKEN`。
2. 用 `bot` 和 `applications.commands` 權限範圍產生邀請連結，把 bot 加到大家都在的伺服器。
3. 執行 `docker compose up -d`。
4. 每個人在面板產生綁定碼，再到 Discord 輸入 `/bind 綁定碼`。`/today` 可以看今天的打卡。

## 行為

| 情況 | 系統怎麼做 |
|---|---|
| 打卡前 | 預設提前 10 分鐘通知，不處理就照常打卡 |
| 跳過簽到 | 同一班的簽退也一起跳過 |
| 打卡後 | 重新讀取人事系統，狀態真的改變才算成功 |
| 已經簽到過 | 不重複送出 |
| 按下按鈕後無法確認 | 不重試，通知本人去人事系統查看 |
| 連線逾時 | 最多試 3 次 |
| 帳密錯誤、cookie 失效 | 停止嘗試，更新登入資料後才恢復，避免帳號被鎖 |
| 主機晚醒超過 15 分鐘 | 不補打，標記為錯過並通知 |
| 會超過每月時數上限 | 不簽到並通知；時數只計算這個系統打的卡 |

## 維護

- **備份**：`.env` 和 `data` volume 都要備份，而且分開放。只有其中一個無法還原登入資料。
- **更新**：`git pull && docker compose up -d --build`
- **網頁改版**：打卡失敗時到「紀錄」看截圖，選擇器都在 `app/punch.py`。

## 測試

```sh
docker build --target test -t mcl-sign-in-server-test . && docker run --rm mcl-sign-in-server-test
```

測試用的 `tests/mock_site.py` 是依照舊程式的選擇器寫的模擬網站，不是人事系統的複本。測試通過不代表真的人事系統一定能用。
