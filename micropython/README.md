# 入口節點：MicroPython 版

課程指定用 MicroPython，所以入口節點另外寫了這一版。**接線照課程的「引腳配置 v3 優化版」**，麵包板不用重接；訊息格式和 C++ 韌體相同（`docs/mqtt.md`），Node-RED 和儀表板不用改。

| 零件 | 接腳 | 在系統裡做什麼 |
| --- | --- | --- |
| 紅外線接近感應開關 | 35 | 外側感測器：先擋到它 |
| 超音波測距 HC-SR04 | Trig 16／Echo 17 | 內側感測器：再擋到它 = 進場（反過來 = 離場） |
| RFID MFRC-522 | SS 5、SCK 18、MOSI 23、MISO 19、RST 32（和繼電器共用腳位，照老師的範例；繼電器可能在開機時跳一下） | 刷卡 = 結帳一次 |
| 伺服馬達 SG90（5V） | 27 | 閘門，人滿自動關 |
| 4 位數 LED TM1637 | CLK 14／DIO 13 | 場內人數，滿了閃 FULL |
| 全彩燈條 WS2812 ×8（5V） | 15 | 綠 → 黃 → 紅 |
| 溫濕度 DHT11 | 33 | 溫濕度 |
| 蜂鳴器 | 4 | 進場短音、結帳音、人滿長音 |
| 手觸按鍵 | 36 | 要求 Node-RED 立刻重新校正 |
| OLED SSD1306 | SDA 21／SCL 22 | 進場／離場／場內／閘門狀態 |

紅外線放在門外側、超音波放在門內側，兩個相距約 30–40 公分，面向同一條走道。

## 檔案

| 檔案 | 說明 |
| --- | --- |
| `main.py` | 主程式：感測器、閘門、顯示、Wi-Fi、MQTT |
| `storega_logic.py` | 純邏輯：進出方向、人數與閘門、指令（`test_logic.py` 在電腦上測） |
| `config.example.py` | 設定範本，複製成 `config.py` 再填 |
| `test_logic.py` | 電腦上的測試：`python3 micropython/test_logic.py` |

## 上傳到板子（Thonny）

1. ESP32 已照課堂燒好 MicroPython 直譯器（W12 教過）。
2. 把 `config.example.py` 複製成 `config.py`，填 Wi-Fi、跑 Node-RED 的電腦 IP（Windows 用 `ipconfig` 查 IPv4）。
3. Thonny 連上板子，把這些檔案存到板子根目錄（檔案 → 另存為 → MicroPython 裝置）：`storega_logic.py`、`config.py`，還有課堂下載過的 `mfrc522.py`、`tm1637.py`、`ssd1306.py`。
4. 打開 `main.py` 按執行。Shell 應該看到「Wi-Fi 已連線」「MQTT 已連線」。
5. 手從外側往內側揮過兩個感測器：Shell 印「進場 場內 1」，儀表板人數 +1。反方向揮：「離場」。
6. 都正常後，把 `main.py` 也存到板子，之後通電就自己跑。

### 常見狀況

- **進出方向相反**：紅外線和超音波裝反了，對調位置，或把 `main.py` 裡 `outer_blocked`／`inner_blocked` 對調。
- **一直顯示有人**：先看超音波平常量到的距離，把 `ULTRA_BLOCK_CM` 設得比它小；紅外線模組上的旋鈕可以調距離。
- **按鍵反過來**：把 `BUTTON_ACTIVE_LOW` 改 `False`。
- **閘門角度不對**：改 `SERVO_OPEN_DUTY`／`SERVO_CLOSED_DUTY`（老師範例範圍約 26–123）。
- **MQTT 連線失敗**：電腦和板子要連同一個 Wi-Fi；Windows 防火牆要允許 1883 埠；`MQTT_HOST` 是電腦 IP，不是 localhost。

## 和 C++ 版的差別

- 內側感測器用超音波代替第二顆紅外線（課程材料只有一顆紅外線開關）。
- 訊號要維持 40 毫秒以上才算數（去彈跳），走太快可能漏算；實際漏多少要在現場量。
- 斷網時照樣計數、關閘。broker 找不到時每 10 秒試一次，每次最多停 1 秒，這 1 秒內感測器不讀取。
- 沒有分區 Wi-Fi 監聽：MicroPython 沒有開放這個功能，分區節點仍用 `firmware/zone_node`（Arduino IDE）。

**驗證狀態**：邏輯有單元測試；`main.py` 在電腦上用模擬的感測器、真的 MQTT broker 跑過（進出、刷卡、指令回覆、broker 關掉仍會關閘）。**還沒有在實體板子上跑過**，第一次上板請照上面的步驟逐項確認。
