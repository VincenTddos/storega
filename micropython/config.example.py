# 複製成 config.py 後填入自己的設定，再用 Thonny 上傳到 ESP32（config.py 不要推上 GitHub）。

WIFI_SSID = "你的WiFi名稱"
WIFI_PASSWORD = "你的WiFi密碼"

# 跑 Node-RED 的那台電腦的 IP（Windows：cmd 打 ipconfig 看「IPv4 位址」），ESP32 和電腦要連同一個 Wi-Fi
MQTT_HOST = "192.168.1.100"
MQTT_PORT = 1883
MQTT_USER = ""        # Aedes 有設帳號密碼才填（npm run connect 時的 --mqtt-user / --mqtt-pass）
MQTT_PASS = ""

NODE_ID = "entry-01"
CAPACITY = 10         # 人數上限 10–80；教室展示用小一點，比較容易看到「人滿關閘」

# 超音波（內側感測器）：距離小於這個公分數就算「有人擋住」。先在 Thonny 看實際距離再調。
ULTRA_BLOCK_CM = 40

# 紅外線接近開關（外側感測器）：老師範例是有東西時讀到 0，所以預設 True
IR_ACTIVE_LOW = True
# 手觸按鍵：老師的門鈴範例是 not button() 代表按下，所以預設 True；若相反就改 False
BUTTON_ACTIVE_LOW = True

# SG90 伺服馬達的 PWM duty（老師範例範圍約 26–123）。裝好閘門後實際試，調到「開」「關」角度剛好
SERVO_OPEN_DUTY = 95
SERVO_CLOSED_DUTY = 45

# 看門狗：程式卡住 15 秒自動重開。開發時用 Thonny 停止程式也會被重開，所以先設 False，正式展示前再改 True
USE_WATCHDOG = False

LED_BRIGHTNESS = 0.25  # 全彩燈條亮度 0–1，太亮會吃電
