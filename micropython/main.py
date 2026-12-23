# StoreGA 入口節點（MicroPython 版）
# 接線：課程「引腳配置 v3 優化版」的 NodeMCU-32S 標準接法，不用另外改線。
# 需要的檔案（用 Thonny 上傳到 ESP32 根目錄）：
#   main.py、storega_logic.py、config.py，以及課堂下載過的 mfrc522.py、tm1637.py、ssd1306.py
# 訊息格式和 C++ 韌體一樣（docs/mqtt.md），所以 Node-RED 和網頁儀表板不用改。

import gc
import json
import socket
import struct
import time

import machine
import network
from machine import PWM, Pin, SoftI2C

import config
import storega_logic as L

FW = "mp-1.0"
NODE = config.NODE_ID
T_COUNTER = "sga/%s/counter" % NODE
T_STATUS = "sga/%s/status" % NODE
T_EVENT = "sga/%s/event" % NODE
T_ACK = "sga/%s/ack" % NODE
T_CMD = "sga/%s/cmd" % NODE
STATE_FILE = "storega_state.json"

# ---- 課程 v3 腳位 ----------------------------------------------------------------
GPIO_IR = 35          # 紅外線接近感應開關（外側）
GPIO_TRIG, GPIO_ECHO = 16, 17   # 超音波測距（內側）
GPIO_SERVO = 27       # SG90 閘門（5V 供電）
GPIO_TM_CLK, GPIO_TM_DIO = 14, 13   # 4 位數 LED 顯示器
GPIO_LED_STRIP = 15   # WS2812 ×8
GPIO_DHT = 33         # DHT11
GPIO_BUZZER = 4       # 無源蜂鳴器
GPIO_BUTTON = 36      # 手觸按鍵
GPIO_SDA, GPIO_SCL = 21, 22     # OLED
RFID_SCK, RFID_MOSI, RFID_MISO, RFID_RST, RFID_SS = 18, 23, 19, 32, 5
NUM_LEDS = 8


def now_ms():
    return time.ticks_ms()


def since(t):
    return time.ticks_diff(time.ticks_ms(), t)


# ---- 硬體 ------------------------------------------------------------------------
class Board:
    def __init__(self):
        # 先把蜂鳴器設成 PWM duty 0，避免伺服馬達轉動時干擾出聲（老師講義的建議）
        self.buzzer = PWM(Pin(GPIO_BUZZER), freq=2000, duty=0)
        self.buzz_until = None
        self.ir = Pin(GPIO_IR, Pin.IN)
        self.trig = Pin(GPIO_TRIG, Pin.OUT)
        self.echo = Pin(GPIO_ECHO, Pin.IN)
        self.trig.off()
        self.button = Pin(GPIO_BUTTON, Pin.IN)
        self.servo = PWM(Pin(GPIO_SERVO, Pin.OUT), freq=50)
        self.gate_now = None
        import neopixel
        self.strip = neopixel.NeoPixel(Pin(GPIO_LED_STRIP), NUM_LEDS)
        import dht
        self.dht = dht.DHT11(Pin(GPIO_DHT))
        self.tm = self.oled = self.rfid = None
        try:
            import tm1637
            self.tm = tm1637.TM1637(clk=Pin(GPIO_TM_CLK), dio=Pin(GPIO_TM_DIO))
        except Exception as e:
            print("TM1637 沒有啟用：", e)
        try:
            import ssd1306
            self.oled = ssd1306.SSD1306_I2C(128, 64, SoftI2C(sda=Pin(GPIO_SDA), scl=Pin(GPIO_SCL)))
        except Exception as e:
            print("OLED 沒有啟用：", e)
        try:
            import mfrc522
            self.rfid = mfrc522.MFRC522(RFID_SCK, RFID_MOSI, RFID_MISO, RFID_RST, RFID_SS)
        except Exception as e:
            print("RFID 沒有啟用：", e)

    def outer_blocked(self):
        v = self.ir.value()
        return v == 0 if config.IR_ACTIVE_LOW else v == 1

    def distance_cm(self):
        self.trig.on()
        time.sleep_us(10)
        self.trig.off()
        t = machine.time_pulse_us(self.echo, 1, 26100)
        return t / 58 if t > 0 else -1

    def inner_blocked(self):
        d = self.distance_cm()
        return 0 < d < config.ULTRA_BLOCK_CM

    def button_pressed(self):
        v = self.button.value()
        return v == 0 if config.BUTTON_ACTIVE_LOW else v == 1

    def set_gate(self, is_open):
        if is_open != self.gate_now:
            self.servo.duty(config.SERVO_OPEN_DUTY if is_open else config.SERVO_CLOSED_DUTY)
            self.gate_now = is_open

    def beep(self, freq=2000, ms=80):
        self.buzzer.freq(freq)
        self.buzzer.duty(512)
        self.buzz_until = time.ticks_add(now_ms(), ms)

    def tick_buzzer(self):
        if self.buzz_until is not None and time.ticks_diff(now_ms(), self.buzz_until) >= 0:
            self.buzzer.duty(0)
            self.buzz_until = None

    def show_bar(self, occ, cap, blink_on=None):
        if blink_on is not None:  # 「閃燈找裝置」指令：整條藍色閃爍
            c = (0, 60, 255) if blink_on else (0, 0, 0)
            for i in range(NUM_LEDS):
                self.strip[i] = c
        else:
            lit, (r, g, b) = L.led_bar(occ, cap, NUM_LEDS)
            k = config.LED_BRIGHTNESS
            for i in range(NUM_LEDS):
                self.strip[i] = (int(r * k), int(g * k), int(b * k)) if i < lit else (0, 0, 0)
        self.strip.write()

    def show_number(self, occ, gate_closed):
        if not self.tm:
            return
        if gate_closed and (time.time() % 2):
            self.tm.show("FULL")
        else:
            self.tm.number(min(occ, 9999))

    def show_oled(self, store, online, temp):
        if not self.oled:
            return
        o = self.oled
        o.fill(0)
        o.text("StoreGA " + NODE, 0, 0)
        o.text("IN %d  OUT %d" % (store.inn, store.out), 0, 14)
        o.text("OCC %d / %d" % (store.occupancy(), store.capacity), 0, 26)
        o.text("GATE " + ("OPEN" if store.gate_open() else "CLOSED") + " " + store.mode, 0, 38)
        o.text(("MQTT OK" if online else "MQTT --") + ("  %dC" % temp if temp is not None else ""), 0, 52)
        o.show()

    def read_card(self):
        if not self.rfid:
            return ""
        try:
            return self.rfid.getCardValue()
        except Exception:
            return ""

    def read_dht(self):
        try:
            self.dht.measure()
            return self.dht.temperature(), self.dht.humidity()
        except Exception:
            return None, None


def sntp_ms():
    """向 NTP 伺服器問時間，回傳 1970 年起的毫秒。ntptime 只到秒，量延遲不夠用。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.settimeout(1)
        t0 = now_ms()
        s.sendto(b"\x1b" + 47 * b"\0", socket.getaddrinfo(getattr(config, "NTP_HOST", "pool.ntp.org"), 123)[0][-1])
        m = s.recv(48)
        sec, frac = struct.unpack("!II", m[40:48])
        return (sec - 2208988800) * 1000 + (frac * 1000 >> 32) + since(t0) // 2
    finally:
        s.close()


# ---- 網路 ------------------------------------------------------------------------
class Net:
    def __init__(self):
        self.wlan = network.WLAN(network.STA_IF)
        self.client = None
        self.online = False
        self.seq = 0
        self.last_try = None
        self.wifi_try = None
        self.wifi_was = False
        self.on_cmd = None
        self.clock_ok = False
        self.base = None

    def wifi_up(self):
        """不等待：沒連上就請它連，下一圈再看。這樣斷網時感測器和閘門不會停。"""
        if self.wlan.isconnected():
            if not self.wifi_was:
                self.wifi_was = True
                print("Wi-Fi 已連線：", self.wlan.ifconfig()[0])
                self.sync_clock()
            return True
        self.wifi_was = False
        if self.wifi_try is None or since(self.wifi_try) > 15000:
            self.wifi_try = now_ms()
            print("連接 Wi-Fi：", config.WIFI_SSID)
            try:
                self.wlan.active(True)
                self.wlan.connect(config.WIFI_SSID, config.WIFI_PASSWORD)
            except Exception as e:
                print("Wi-Fi：", e)
        return False

    def broker_reachable(self):
        """先用 1 秒逾時試連；broker 沒開時才不會在 connect() 卡住十幾秒。"""
        s = socket.socket()
        try:
            s.settimeout(1)
            s.connect(socket.getaddrinfo(config.MQTT_HOST, config.MQTT_PORT)[0][-1])
            return True
        except Exception:
            return False
        finally:
            s.close()

    def sync_clock(self):
        try:
            import ntptime
            ntptime.settime()       # 設定板子時鐘（只到秒），換日用
            self.clock_ok = True
            self.base = (sntp_ms(), now_ms())   # 毫秒對時，算延遲用
        except Exception as e:
            print("NTP 校時失敗：", e)

    def epoch_ms(self):
        if not self.base:
            return 0                # 還沒對時：協定規定送 0，網頁就不算延遲
        return self.base[0] + since(self.base[1])

    def connect_mqtt(self):
        from umqtt.simple import MQTTClient
        self.last_try = now_ms()
        if not self.broker_reachable():
            print("找不到 broker：", config.MQTT_HOST, "（繼續離線計數）")
            return False
        try:
            c = MQTTClient("esp32-" + NODE, config.MQTT_HOST, port=config.MQTT_PORT,
                           user=config.MQTT_USER or None, password=config.MQTT_PASS or None, keepalive=30)
            # 遺言：板子突然斷電斷網時，broker 會替它發出「離線」
            c.set_last_will(T_STATUS, b'{"online":false}', qos=1)
            c.set_callback(self._on_message)
            c.connect()
            c.subscribe(T_CMD, qos=1)
            self.client, self.online = c, True
            print("MQTT 已連線：", config.MQTT_HOST)
            return True
        except Exception as e:
            print("MQTT 連線失敗：", e)
            self.client, self.online = None, False
            return False

    def _on_message(self, topic, msg):
        try:
            cmd = json.loads(msg)
        except Exception:
            return
        if self.on_cmd:
            self.on_cmd(cmd)

    def publish(self, topic, obj, qos=0):
        if not self.online:
            return
        self.seq += 1
        obj["seq"] = self.seq
        obj["ts"] = self.epoch_ms()
        try:
            self.client.publish(topic, json.dumps(obj), qos=qos)
        except Exception as e:
            print("發布失敗，稍後重連：", e)
            self.online = False

    def poll(self):
        if self.online:
            try:
                self.client.check_msg()
            except Exception as e:
                print("MQTT 中斷：", e)
                self.online = False
        elif self.wifi_up() and (self.last_try is None or since(self.last_try) > 10000):
            self.connect_mqtt()

    def status(self):
        try:
            rssi = self.wlan.status("rssi")
        except Exception:
            rssi = None
        return {"rssi": rssi, "ip": self.wlan.ifconfig()[0], "fw": FW, "uptime": time.ticks_ms() // 1000,
                "heap": gc.mem_free(), "reset": reset_reason()}


def reset_reason():
    c = machine.reset_cause()
    if c == machine.PWRON_RESET:
        return "poweron"
    if c == machine.WDT_RESET:
        return "watchdog"
    if c == machine.SOFT_RESET:
        return "software"
    return "other"


# ---- 存檔：每 30 秒把今天的數字存進快閃記憶體，斷電後接續 --------------------------------
def today_key(net):
    if not net.clock_ok:
        return None
    t = time.localtime(time.time() + 8 * 3600)  # 台灣時間
    return "%04d-%02d-%02d" % (t[0], t[1], t[2])


def load_state(store):
    try:
        with open(STATE_FILE) as f:
            s = json.load(f)
        store.inn, store.out, store.checkout = s["in"], s["out"], s["checkout"]
        store.capacity, store.mode = s.get("capacity", store.capacity), s.get("mode", "auto")
        return s.get("date")
    except Exception:
        return None


def save_state(store, date):
    try:
        with open(STATE_FILE, "w") as f:
            json.dump({"date": date, "in": store.inn, "out": store.out, "checkout": store.checkout,
                       "capacity": store.capacity, "mode": store.mode}, f)
    except Exception as e:
        print("存檔失敗：", e)


# ---- 主程式 ----------------------------------------------------------------------
def main():
    wdt = machine.WDT(timeout=15000) if config.USE_WATCHDOG else None
    board = Board()
    store = L.Store(capacity=config.CAPACITY)
    door = L.DoorCounter()
    checkout = L.CheckoutDebounce()
    dwell = L.DwellEstimator()
    net = Net()
    saved_date = load_state(store)
    print("StoreGA %s %s  場內 %d / %d（上次重開：%s）" % (NODE, FW, store.occupancy(), store.capacity, reset_reason()))

    blink_until = None
    pending = []

    def on_cmd(cmd):
        pending.append(cmd)

    net.on_cmd = on_cmd
    date = saved_date  # 校時後發現不是同一天，會在下面「換日」歸零

    temp = hum = None
    t_counter = t_status = t_dht = t_save = t_card = t_screen = None
    last_sent = None
    button_was = False
    dirty = False

    while True:
        if wdt:
            wdt.feed()
        net.poll()

        # 1) 進出方向（板子自己判斷，不等網路）
        ev = door.update(board.outer_blocked(), board.inner_blocked(), now_ms())
        if ev != L.NONE:
            was_open = store.gate_open()
            store.apply(ev)
            dirty = True
            if ev == L.IN:
                board.beep(1800, 60)
            if was_open and not store.gate_open():
                board.beep(600, 600)  # 剛好滿了：長音
            print(("", "進場", "離場", "門口等待")[ev], "場內", store.occupancy())

        # 2) RFID 結帳
        if t_card is None or since(t_card) > 200:
            t_card = now_ms()
            uid = board.read_card()
            if uid and checkout.accept(uid, now_ms()):
                store.checkout += 1
                dirty = True
                board.beep(2600, 120)
                print("結帳", uid, "今日", store.checkout)

        # 3) 按鍵：要求 Node-RED 立刻重新校正 k
        pressed = board.button_pressed()
        if pressed and not button_was:
            net.publish(T_EVENT, {"type": "button", "action": "calibrate"})
            board.beep(1200, 100)
        button_was = pressed

        # 4) 指令
        while pending:
            cmd = pending.pop(0)
            ok, reason, effect = L.handle_command(store, cmd)
            if ok is None:
                continue
            if isinstance(effect, tuple) and effect[0] == "blink":
                blink_until = time.ticks_add(now_ms(), effect[1] * 1000)
            elif effect == "reset_day":
                dwell.reset()
            if cmd.get("id"):
                ack = {"id": cmd["id"], "action": cmd.get("action"), "ok": bool(ok)}
                if reason:
                    ack["reason"] = reason
                net.publish(T_ACK, ack, qos=1)
            if effect == "reboot":
                time.sleep_ms(300)
                machine.reset()
            dirty = True

        # 5) 閘門、燈條、顯示器
        board.set_gate(store.gate_open())
        board.tick_buzzer()
        if t_screen is None or since(t_screen) > 250:
            t_screen = now_ms()
            dwell.tick(store.occupancy(), now_ms())
            blinking = blink_until is not None and time.ticks_diff(blink_until, now_ms()) > 0
            board.show_bar(store.occupancy(), store.capacity, ((now_ms() // 250) % 2 == 0) if blinking else None)
            board.show_number(store.occupancy(), not store.gate_open())
            board.show_oled(store, net.online, temp)

        # 6) 溫濕度（DHT11 最快 1 秒一次）
        if t_dht is None or since(t_dht) > 5000:
            t_dht = now_ms()
            temp, hum = board.read_dht()

        # 7) 上傳：有變化最快 4 次／秒，否則每 2 秒
        snap = (store.inn, store.out, store.checkout, store.queue, store.gate_open(), store.mode, store.capacity)
        if (snap != last_sent and (t_counter is None or since(t_counter) > 250)) or t_counter is None or since(t_counter) > 2000:
            t_counter = now_ms()
            last_sent = snap
            net.publish(T_COUNTER, L.counter_payload(store, temp, hum, dwell.average_sec(store.inn)))

        if t_status is None or since(t_status) > 5000:
            t_status = now_ms()
            net.publish(T_STATUS, net.status())

        # 8) 存檔、換日
        if t_save is None or since(t_save) > 30000:
            t_save = now_ms()
            d = today_key(net)
            if d and date and d != date:
                store.reset_day()
                dwell.reset()
                dirty = True
            date = d or date
            if dirty:
                save_state(store, date)
                dirty = False

        time.sleep_ms(20)


try:
    main()
except KeyboardInterrupt:
    print("已停止")
