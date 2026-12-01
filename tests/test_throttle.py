# -*- coding: utf-8 -*-
"""提问节流单元测试：覆盖间隔、抖动、关闭、中断、计时语义、API 豁免。"""
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import code as engine


class FakeClock:
    def __init__(self, t=0.0):
        self.t = t
        self.calls = []

    def time(self):
        return self.t

    def sleep(self, s):
        self.calls.append(s)
        self.t += s


def make_bot(**over):
    cfg = dict(engine.DEFAULT_CONFIG)
    cfg.update(over)
    bot = engine.AnswerBot(cfg, log_callback=lambda m: None)
    bot._paused = False
    return bot, cfg


class ThrottleTest(unittest.TestCase):
    def test_interval_and_segmented_sleep(self):
        clock = FakeClock(100.0)
        bot, cfg = make_bot(min_ask_interval=12, ask_jitter=0)
        bot._last_ask_time, bot._ask_delay = 100.0, 12.0
        with mock.patch.object(engine, 'time', clock):
            self.assertTrue(bot._wait_ask_slot(cfg))
        self.assertAlmostEqual(clock.t, 112.0, places=5)
        self.assertTrue(all(0 < s <= 0.5 for s in clock.calls))
        self.assertGreater(len(clock.calls), 1)

    def test_jitter_range(self):
        for jitter_value, expected in ((0.0, 12.0), (2.0, 14.0)):
            with self.subTest(jitter_value=jitter_value):
                clock = FakeClock(100.0)
                bot, cfg = make_bot(min_ask_interval=12, ask_jitter=2)
                bot._last_ask_time = 100.0
                with mock.patch.object(engine, 'time', clock), \
                     mock.patch.object(engine.random, 'uniform', return_value=jitter_value) as u:
                    bot._mark_asked(cfg)
                    self.assertTrue(bot._wait_ask_slot(cfg))
                u.assert_called_once_with(0.0, 2.0)
                self.assertAlmostEqual(bot._ask_delay, expected, places=5)
                self.assertAlmostEqual(clock.t, 100.0 + expected, places=5)

    def test_zero_interval_disables(self):
        clock = FakeClock(100.0)
        bot, cfg = make_bot(min_ask_interval=0, ask_jitter=2)
        bot._last_ask_time, bot._ask_delay = 100.0, 14.0
        with mock.patch.object(engine, 'time', clock):
            self.assertTrue(bot._wait_ask_slot(cfg))
        self.assertEqual(clock.calls, [])

    def test_first_ask_no_wait(self):
        clock = FakeClock(100.0)
        bot, cfg = make_bot(min_ask_interval=12, ask_jitter=2)
        self.assertTrue(bot._wait_ask_slot(cfg))
        self.assertEqual(clock.calls, [])

    def test_stop_before_and_mid_wait(self):
        bot, cfg = make_bot(min_ask_interval=12)
        bot._last_ask_time, bot._ask_delay = 100.0, 12.0
        bot._stop.set()
        with mock.patch.object(engine, 'time', FakeClock(100.0)):
            self.assertFalse(bot._wait_ask_slot(cfg))

        clock = FakeClock(100.0)
        bot2, cfg2 = make_bot(min_ask_interval=12)
        bot2._last_ask_time, bot2._ask_delay = 100.0, 12.0

        original_sleep = clock.sleep

        def sleep_and_stop(s):
            original_sleep(s)
            bot2._stop.set()

        clock.sleep = sleep_and_stop
        with mock.patch.object(engine, 'time', clock):
            self.assertFalse(bot2._wait_ask_slot(cfg2))
        self.assertEqual(len(clock.calls), 1)

    def test_pause_mid_wait(self):
        clock = FakeClock(100.0)
        bot, cfg = make_bot(min_ask_interval=12)
        bot._last_ask_time, bot._ask_delay = 100.0, 12.0

        original_sleep = clock.sleep

        def sleep_and_pause(s):
            original_sleep(s)
            bot._paused = True

        clock.sleep = sleep_and_pause
        with mock.patch.object(engine, 'time', clock):
            self.assertFalse(bot._wait_ask_slot(cfg))
        self.assertEqual(len(clock.calls), 1)

    def test_two_asks_gap_includes_answer_time(self):
        """端到端：回答慢 5 秒也不叠加到间隔上，第二次提问仍在 +12s 发出。"""
        clock = FakeClock(200.0)
        bot, cfg = make_bot(min_ask_interval=12, ask_jitter=0,
                            auto_finish=False, stable_wait=0, submit_wait=0,
                            answer_region=None, dry_run=False)
        region = {"left": 0, "top": 0, "width": 100, "height": 100}
        stems = iter(["第一题题干内容测试", "第二题题干内容测试"])
        sent = []

        def fake_ask(q, c, qtype):
            sent.append(clock.t)
            if len(sent) == 1:
                clock.t += 5.0
            engine.LAST_ANSWER_RAW = "依据: x\n答案: A"
            return "A"

        with mock.patch.object(engine, 'time', clock), \
             mock.patch.object(engine, 'grab', return_value=object()), \
             mock.patch.object(engine, 'changed', return_value=True), \
             mock.patch.object(engine, 'ocr_lines', return_value=[]), \
             mock.patch.object(engine, 'detect_question_type', return_value='单选题'), \
             mock.patch.object(engine, 'split_question',
                               side_effect=lambda lines, kw=None: (next(stems), {"A": "选项一"})), \
             mock.patch.object(engine, 'ask_doubao', side_effect=fake_ask), \
             mock.patch.object(engine, 'click_answer', return_value=True), \
             mock.patch.object(engine, 'click_submit', return_value=True):
            bot._tick(region, (0, 0))
            bot._tick(region, (0, 0))

        self.assertEqual(len(sent), 2)
        self.assertAlmostEqual(sent[1] - sent[0], 12.0, places=5)

    def test_api_bypasses_throttle(self):
        """API 模式：节流方法完全不调用，也不记录提问时刻。"""
        bot, cfg = make_bot(min_ask_interval=12, ask_jitter=2,
                            answer_source='api', auto_finish=False,
                            stable_wait=0, submit_wait=0, answer_region=None)
        region = {"left": 0, "top": 0, "width": 100, "height": 100}
        with mock.patch.object(bot, '_wait_ask_slot', wraps=bot._wait_ask_slot) as wait_mock, \
             mock.patch.object(bot, '_mark_asked', wraps=bot._mark_asked) as mark_mock, \
             mock.patch.object(engine, 'grab', return_value=object()), \
             mock.patch.object(engine, 'ocr_lines', return_value=[]), \
             mock.patch.object(engine, 'detect_question_type', return_value='单选题'), \
             mock.patch.object(engine, 'split_question',
                               return_value=('接口测试题干内容', {"A": "选项一"})), \
             mock.patch.object(engine, 'ask_api', return_value='A'), \
             mock.patch.object(engine, 'click_answer', return_value=True), \
             mock.patch.object(engine, 'click_submit', return_value=True):
            bot._tick(region, (0, 0))
        wait_mock.assert_not_called()
        mark_mock.assert_not_called()
        self.assertEqual(bot._last_ask_time, 0.0)


if __name__ == '__main__':
    unittest.main()
