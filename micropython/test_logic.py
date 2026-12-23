# 在電腦上測 storega_logic.py：python3 micropython/test_logic.py
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import storega_logic as L  # noqa: E402


def walk(door, steps, t=0, dt=50):
    """steps：(a, b) 的序列，每一步維持 dt 毫秒（大於去彈跳的 40 ms）。回傳所有非 NONE 事件。"""
    evs = []
    for a, b in steps:
        for _ in range(2):
            ev = door.update(a, b, t)
            if ev != L.NONE:
                evs.append(ev)
            t += dt
    return evs, t


class DoorTest(unittest.TestCase):
    def test_walk_in(self):
        evs, _ = walk(L.DoorCounter(), [(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)])
        self.assertEqual(evs, [L.IN])

    def test_walk_out(self):
        evs, _ = walk(L.DoorCounter(), [(0, 0), (0, 1), (1, 1), (1, 0), (0, 0)])
        self.assertEqual(evs, [L.OUT])

    def test_back_off_is_waiting(self):
        evs, _ = walk(L.DoorCounter(), [(0, 0), (1, 0), (0, 0)])
        self.assertEqual(evs, [L.WAITING])

    def test_short_glitch_ignored(self):
        door = L.DoorCounter()
        # 10 ms 的雜訊（小於 40 ms 去彈跳）不應該觸發任何事件
        self.assertEqual(door.update(True, False, 0), L.NONE)
        self.assertEqual(door.update(False, False, 10), L.NONE)
        evs, _ = walk(door, [(0, 0), (0, 0)], t=20)
        self.assertEqual(evs, [])

    def test_standing_in_beam_is_waiting_once(self):
        door = L.DoorCounter(timeout_ms=1500)
        evs, t = walk(door, [(0, 0), (1, 0)])
        evs2, _ = walk(door, [(1, 0)] * 40, t=t)  # 站在外側 4 秒
        self.assertEqual(evs + evs2, [L.WAITING])


class StoreTest(unittest.TestCase):
    def test_gate_closes_when_full(self):
        s = L.Store(capacity=10)
        for _ in range(10):
            s.apply(L.IN)
        self.assertFalse(s.gate_open())
        s.apply(L.WAITING)
        self.assertEqual(s.queue, 1)
        s.apply(L.OUT)
        self.assertTrue(s.gate_open())

    def test_out_never_below_zero(self):
        s = L.Store()
        s.apply(L.OUT)
        self.assertEqual((s.inn, s.out, s.occupancy()), (0, 0, 0))

    def test_commands(self):
        s = L.Store()
        self.assertEqual(L.handle_command(s, {'action': 'capacity', 'value': 500})[:2], (False, 'capacity must be 10-80'))
        self.assertTrue(L.handle_command(s, {'action': 'capacity', 'value': 25})[0])
        self.assertEqual(s.capacity, 25)
        self.assertTrue(L.handle_command(s, {'action': 'gate', 'mode': 'closed'})[0])
        self.assertFalse(s.gate_open())
        for _ in range(5):
            s.apply(L.IN)
        self.assertTrue(L.handle_command(s, {'action': 'set_occupancy', 'value': 2})[0])
        self.assertEqual(s.occupancy(), 2)
        self.assertFalse(L.handle_command(s, {'action': 'set_occupancy', 'value': 9})[0])
        self.assertEqual(L.handle_command(s, {'action': 'calibrate', 'k': 0.6})[0], None)
        self.assertEqual(L.handle_command(s, {'action': 'blink', 'seconds': 3})[2], ('blink', 3))

    def test_checkout_debounce(self):
        d = L.CheckoutDebounce()
        self.assertTrue(d.accept('0xaabbccdd', 0))
        self.assertFalse(d.accept('0xaabbccdd', 1000))
        self.assertTrue(d.accept('0xaabbccdd', 5000))
        self.assertTrue(d.accept('0x11223344', 5100))

    def test_led_bar(self):
        self.assertEqual(L.led_bar(0, 40), (1, (0, 200, 80)))
        self.assertEqual(L.led_bar(30, 40)[1], (255, 149, 0))
        self.assertEqual(L.led_bar(40, 40), (8, (255, 42, 26)))

    def test_payload_matches_protocol(self):
        p = L.counter_payload(L.Store(), 24.0, 60, 0)
        self.assertEqual(sorted(p), sorted(['in', 'out', 'occupancy', 'queue', 'checkout', 'gate', 'temp',
                                            'hum', 'dwell_avg', 'mode', 'capacity']))


if __name__ == '__main__':
    unittest.main()
