# StoreGA 入口節點的純邏輯（不碰任何硬體），MicroPython 與電腦上的 Python 都能跑。
# 和 firmware/common/storega_core.h 是同一套規則，所以 Node-RED 與儀表板完全不用改。
# 時間單位都是毫秒（time.ticks_ms() 或測試給的數字）。

# ---------------------------------------------------------------------------
# 進出方向：A 是外側感測器（紅外線接近開關），B 是內側感測器（超音波測距）。
# 走進來：先擋 A、再擋 B、兩個都放開 → 進場。反過來 → 離場。
# 只擋到 A 就退開（或在關著的閘門前等）→ 在門口等待。

NONE, IN, OUT, WAITING = 0, 1, 2, 3

_IDLE, _SAW_A, _SAW_B, _BOTH_A, _BOTH_B, _LEAVE_B, _LEAVE_A, _STUCK = range(8)


class DoorCounter:
    def __init__(self, timeout_ms=1500, debounce_ms=40):
        self.timeout = timeout_ms
        self.debounce = debounce_ms
        self.state = _IDLE
        self.t0 = 0
        self._a = self._b = False
        self._a_since = self._b_since = None

    def _stable(self, raw, which, now):
        cur = self._a if which == 'a' else self._b
        since = self._a_since if which == 'a' else self._b_since
        if raw != cur:
            if since is None:
                since = now
            if now - since >= self.debounce:
                cur, since = raw, None
        else:
            since = None
        if which == 'a':
            self._a, self._a_since = cur, since
        else:
            self._b, self._b_since = cur, since
        return cur

    def update(self, a, b, now):
        """a、b：感測器是否被擋住。每圈呼叫一次，回傳 NONE / IN / OUT / WAITING。"""
        a = self._stable(a, 'a', now)
        b = self._stable(b, 'b', now)
        s, ev = self.state, NONE
        if s == _IDLE:
            if a and not b:
                s, self.t0 = _SAW_A, now
            elif b and not a:
                s, self.t0 = _SAW_B, now
        elif s == _SAW_A:
            if b:
                s = _BOTH_A
            elif not a:
                s, ev = _IDLE, WAITING
            elif now - self.t0 > self.timeout:
                s, ev = _STUCK, WAITING
        elif s == _SAW_B:
            if a:
                s = _BOTH_B
            elif not b:
                s = _IDLE
            elif now - self.t0 > self.timeout:
                s = _STUCK
        elif s == _BOTH_A:
            if not a and not b:
                s, ev = _IDLE, IN
            elif not a and b:
                s = _LEAVE_B
        elif s == _LEAVE_B:
            if not b:
                s, ev = _IDLE, IN
            elif a:
                s = _BOTH_A
        elif s == _BOTH_B:
            if not a and not b:
                s, ev = _IDLE, OUT
            elif not b and a:
                s = _LEAVE_A
        elif s == _LEAVE_A:
            if not a:
                s, ev = _IDLE, OUT
            elif b:
                s = _BOTH_B
        elif s == _STUCK:
            if not a and not b:
                s = _IDLE
        self.state = s
        return ev


# ---------------------------------------------------------------------------
# 計數與閘門：閘門由入口板子自己決定，Wi-Fi 或 Node-RED 掛掉也照樣限流。

class Store:
    def __init__(self, capacity=40):
        self.inn = 0        # 今日進場（in 是 Python 保留字）
        self.out = 0        # 今日離場
        self.checkout = 0   # 今日 RFID 結帳次數
        self.capacity = capacity
        self.queue = 0      # 閘門關著時在門口等的人
        self.mode = 'auto'  # auto / open / closed

    def occupancy(self):
        return self.inn - self.out if self.inn >= self.out else 0

    def gate_open(self):
        return self.mode == 'open' or (self.mode == 'auto' and self.occupancy() < self.capacity)

    def apply(self, ev):
        if ev == IN:
            self.inn += 1
            if self.queue:
                self.queue -= 1
        elif ev == OUT:
            if self.out < self.inn:  # 不會變成負的：開店時多算的一次離場直接忽略
                self.out += 1
        elif ev == WAITING:
            if not self.gate_open() and self.queue < 14:
                self.queue += 1

    def set_capacity(self, v):
        if not isinstance(v, int) or v < 10 or v > 80:
            return False
        self.capacity = v
        return True

    def set_occupancy(self, v):
        """店員實際數過人數：保留今日進場數，調整離場數讓場內 = v。"""
        if not isinstance(v, int) or v < 0 or v > self.inn:
            return False
        self.out = self.inn - v
        return True

    def reset_day(self):
        self.inn = self.out = self.checkout = self.queue = 0


class CheckoutDebounce:
    """同一張卡 3 秒內再刷算同一次結帳。"""

    def __init__(self, window_ms=3000):
        self.window = window_ms
        self.last = None
        self.at = 0

    def accept(self, uid, now):
        same = uid == self.last and now - self.at < self.window
        self.last, self.at = uid, now
        return not same


class DwellEstimator:
    """平均停留時間（Little's law）：場內人數對時間的積分 ÷ 進場人數。"""

    def __init__(self):
        self.area = 0.0
        self.last = None

    def tick(self, occupancy, now):
        if self.last is not None:
            self.area += occupancy * (now - self.last) / 1000.0
        self.last = now

    def average_sec(self, entries):
        return int(self.area / entries) if entries else 0

    def reset(self):
        self.area = 0.0


def led_bar(occ, cap, leds=8):
    """全彩燈條要亮幾顆、什麼顏色：六成以下綠、八成五以下黃、再上去紅。至少亮一顆代表板子活著。"""
    r = occ / cap if cap > 0 else 0
    if r < 0:
        r = 0
    lit = leds if r >= 1 else int(r * leds + 0.5)
    if lit == 0:
        lit = 1
    color = (0, 200, 80) if r < 0.6 else (255, 149, 0) if r < 0.85 else (255, 42, 26)
    return lit, color


# ---------------------------------------------------------------------------
# 指令：sga/entry-01/cmd 收到的 JSON（格式見 docs/mqtt.md）。回傳 (ok, reason, side_effect)。
# side_effect 交給 main.py 處理硬體：'blink' 秒數、'reboot'。

def handle_command(store, cmd):
    action = cmd.get('action')
    if action == 'gate':
        if cmd.get('mode') in ('auto', 'open', 'closed'):
            store.mode = cmd['mode']
            return True, None, None
        return False, 'mode must be auto/open/closed', None
    if action == 'capacity':
        if store.set_capacity(cmd.get('value')):
            return True, None, None
        return False, 'capacity must be 10-80', None
    if action == 'set_occupancy':
        if store.set_occupancy(cmd.get('value')):
            return True, None, None
        return False, "must be 0..today's entries", None
    if action == 'reset_day':
        store.reset_day()
        return True, None, 'reset_day'
    if action == 'blink':
        sec = cmd.get('seconds', 4)
        return True, None, ('blink', sec if isinstance(sec, int) and 0 < sec <= 30 else 4)
    if action == 'reboot':
        return True, None, 'reboot'
    if action in ('threshold', 'calibrate'):
        return None, None, None  # 這兩個是 Node-RED 的事，板子不處理也不回覆
    return False, 'unknown action', None


def counter_payload(store, temp, hum, dwell_avg):
    return {
        'in': store.inn, 'out': store.out, 'occupancy': store.occupancy(), 'queue': store.queue,
        'checkout': store.checkout, 'gate': store.gate_open(), 'temp': temp, 'hum': hum,
        'dwell_avg': dwell_avg, 'mode': store.mode, 'capacity': store.capacity,
    }
