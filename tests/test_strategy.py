"""Unit tests for CRT IS KING strategy rules (stdlib unittest)."""

import unittest
from strategy.crt import (
    CRTSetup,
    KeyLevel,
    check_smt_vs_btc,
    detect_model,
    find_key_levels,
    is_crt_candle,
    match_key_level,
)
from strategy.delta_api import Candle
from strategy.entry_15m import find_15m_entry, simulate_trade

BASE_4H = 1798000000
STEP_4H = 14400
STEP_15M = 900


def c4(i: int, o: float, h: float, l: float, c: float) -> Candle:
    return Candle(time=BASE_4H + i * STEP_4H, open=o, high=h, low=l, close=c)


def c15(i: int, o: float, h: float, l: float, c: float, base: int = BASE_4H) -> Candle:
    return Candle(time=base + i * STEP_15M, open=o, high=h, low=l, close=c)


class TestCRTRules(unittest.TestCase):
    def test_crt_body_bigger_than_wicks(self):
        candles = [c4(i, 100, 105, 95, 102) for i in range(10)]
        # Strong body (100->118 = 18), wicks = 2+2=4, range = 22 > avg 10
        candles.append(c4(10, 100, 120, 98, 118))
        ok, ratio = is_crt_candle(candles, 10, require_larger_than_avg=True)
        self.assertTrue(ok)
        self.assertGreater(ratio, 2.0)

    def test_crt_rejects_small_candle_with_size_filter(self):
        candles = [c4(i, 100, 120, 90, 110) for i in range(10)]  # avg range = 30
        # Body bigger than wicks (100->108 = 8 > wicks 2), but range 10 < avg 30
        candles.append(c4(10, 100, 109, 99, 108))
        ok_filtered, _ = is_crt_candle(candles, 10, require_larger_than_avg=True)
        ok_raw, _ = is_crt_candle(candles, 10, require_larger_than_avg=False)
        self.assertFalse(ok_filtered)
        self.assertTrue(ok_raw)

    def test_crt_rejects_wick_heavy_candle(self):
        candles = [c4(0, 100, 115, 85, 104)]  # body 4, wicks 26
        ok, _ = is_crt_candle(candles, 0, require_larger_than_avg=False)
        self.assertFalse(ok)

    def test_model_2_candle_sell_and_buy(self):
        sell = [c4(0, 100, 110, 90, 108), c4(1, 108, 115, 95, 105)]
        hit = detect_model(sell, 0)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], "2-candle")
        self.assertEqual(hit[1], "SELL")

        buy = [c4(0, 110, 120, 100, 102), c4(1, 102, 115, 95, 107)]
        hit2 = detect_model(buy, 0)
        self.assertIsNotNone(hit2)
        self.assertEqual(hit2[0], "2-candle")
        self.assertEqual(hit2[1], "BUY")

    def test_model_inside_bar(self):
        candles = [
            c4(0, 100, 120, 90, 115),  # CRT
            c4(1, 105, 115, 95, 110),  # Inside bar
            c4(2, 110, 125, 100, 112),  # Sweeps high & closes inside
        ]
        hit = detect_model(candles, 0)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], "inside-bar")
        self.assertEqual(hit[1], "SELL")

    def test_model_3_candle(self):
        candles = [
            c4(0, 100, 120, 90, 115),  # CRT
            c4(1, 115, 128, 112, 124),  # Sweeps & closes outside
            c4(2, 124, 126, 108, 110),  # Closes back inside
        ]
        hit = detect_model(candles, 0)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], "3-candle")
        self.assertEqual(hit[1], "SELL")

    def test_model_multiple_candle(self):
        candles = [
            c4(0, 100, 120, 90, 115),  # CRT
            c4(1, 115, 125, 114, 123),  # Outside
            c4(2, 123, 129, 121, 126),  # Higher outside
            c4(3, 126, 127, 118, 121),  # Still outside
            c4(4, 121, 122, 108, 111),  # Finally closes inside
        ]
        hit = detect_model(candles, 0)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], "multiple-candle")
        self.assertEqual(hit[1], "SELL")
        self.assertEqual(hit[4].high, 129)

    def test_ifvg_is_excluded(self):
        candles = [
            c4(0, 100, 102, 98, 101),  # c0 high = 102
            c4(1, 101, 112, 101, 111),  # displacement up
            c4(2, 111, 115, 108, 114),  # c2 low = 108 -> Bullish FVG [102, 108]
            c4(3, 114, 114, 99, 100),  # closes BELOW 102 -> inverts FVG into IFVG!
            c4(4, 100, 107, 99, 105),
        ]
        levels = find_key_levels(candles, up_to_idx=5)
        bull_fvgs = [lv for lv in levels if lv.kind == "FVG" and lv.side == "BULL"]
        self.assertEqual(len(bull_fvgs), 0)

    def test_valid_fvg_matched(self):
        candles = [
            c4(0, 100, 102, 98, 101),
            c4(1, 101, 112, 101, 111),
            c4(2, 111, 115, 108, 114),  # Bullish FVG [102, 108]
            c4(3, 114, 116, 110, 112),  # stays above 102
        ]
        levels = find_key_levels(candles, up_to_idx=4)
        crt = c4(4, 112, 113, 105, 109)  # touches [102, 108]
        c2 = c4(5, 109, 111, 104, 108)
        hit = match_key_level(crt, c2, levels, "BUY")
        self.assertIsNotNone(hit)
        self.assertEqual(hit.kind, "FVG")

    def test_smt_vs_btc_rules(self):
        t0, t1 = BASE_4H, BASE_4H + STEP_4H
        btc = {
            t0: c4(0, 100, 110, 90, 108),
            t1: c4(1, 108, 109, 95, 102),  # BTC failed to sweep high 110
        }
        # Alt swept high -> SMT = Yes
        self.assertEqual(check_smt_vs_btc("XRPUSD", "SELL", t0, t1, 10.0, 10.5, btc), "Yes")
        # BTCUSD itself -> N/A
        self.assertEqual(check_smt_vs_btc("BTCUSD", "SELL", t0, t1, 110.0, 115.0, btc), "N/A")
        # Both swept -> SMT = No
        btc_swept = {t0: c4(0, 100, 110, 90, 108), t1: c4(1, 108, 114, 95, 102)}
        self.assertEqual(check_smt_vs_btc("XRPUSD", "SELL", t0, t1, 10.0, 10.5, btc_swept), "No")


class TestEntry15mAndRisk(unittest.TestCase):
    def _make_sell_setup(self) -> CRTSetup:
        crt = c4(0, 90, 100, 80, 98)
        manip = c4(1, 98, 106, 92, 95)
        return CRTSetup(
            symbol="BTCUSD",
            direction="SELL",
            model="2-candle",
            crt_idx=0,
            manip_start_idx=1,
            manip_end_idx=1,
            crt_candle=crt,
            manip_candle=manip,
            confirm_candle=manip,
            crt_high=100,
            crt_low=80,
            crt_mid=90,
            sweep_extreme=106,
            key_level=KeyLevel("OB", "BEAR", 99, 105, 0, BASE_4H),
            smt_vs_btc="N/A",
            avg_range_ratio=1.5,
        )

    def test_tbs_wick_only_is_invalid(self):
        setup = self._make_sell_setup()
        base = setup.manip_candle.time
        c15_list = [
            c15(0, 101, 106, 100, 104, base),  # Swing past CRT high=100, ref low=100
            c15(1, 104, 105, 101, 103, base),  # gap 1
            c15(2, 103, 104, 101, 102, base),  # gap 2
            c15(3, 102, 103, 98, 100.5, base),  # Wick below 100, BODY closes ABOVE 100 -> invalid!
        ]
        plan = find_15m_entry(setup, c15_list)
        self.assertIsNone(plan)

    def test_tbs_gap_too_small_invalid(self):
        setup = self._make_sell_setup()
        base = setup.manip_candle.time
        c15_list = [
            c15(0, 101, 106, 100, 104, base),  # swing
            c15(1, 104, 104, 95, 96, base),  # gap=0 -> invalid!
            c15(2, 96, 97, 94, 95, base),  # gap=1 -> invalid!
        ]
        # Note: need min_gap=2; index 1 (gap 0) and index 2 (gap 1) must NOT trigger
        plan = find_15m_entry(setup, c15_list)
        self.assertIsNone(plan)

    def test_rejects_entry_before_4h_close_by_default(self):
        setup = self._make_sell_setup()
        base = setup.manip_candle.time
        c15_list = [
            c15(0, 101, 106, 100, 104, base),
            c15(1, 104, 105, 101, 102, base),
            c15(2, 102, 104, 101, 103, base),
            c15(3, 103, 103, 97, 98, base),  # inside unclosed 4H candle
        ]
        # Default require_4h_close=True must NOT peek inside unclosed 4H candle
        self.assertIsNone(find_15m_entry(setup, c15_list))

    def test_valid_sell_entry_tp1_partial_be_and_tp2_2r(self):
        setup = self._make_sell_setup()
        base = setup.manip_candle.time
        c15_list = [
            c15(0, 101, 106, 100, 104, base),  # swing high past 100, low=100
            c15(1, 104, 105, 101, 102, base),  # gap 1
            c15(2, 102, 104, 101, 103, base),  # gap 2 (bullish -> Model #1 OB, low=101)
            c15(3, 103, 103, 97, 98, base),  # TBS body close < 100 AND < OB low 101! Entry=98
            c15(4, 98, 99, 89, 91, base),  # hits TP1 (90) -> close 50%, SL moves to BE (98)
            c15(5, 91, 92, 81, 82, base),  # hits TP2 = 98 - 2*(106-98) = 82 -> WIN!
        ]
        plan = find_15m_entry(setup, c15_list, require_4h_close=False)
        self.assertIsNotNone(plan)
        self.assertEqual(plan.gap_candles, 2)
        self.assertEqual(plan.entry_price, 98)
        self.assertEqual(plan.sl_price, 106)
        self.assertEqual(plan.tp1_price, 90)
        self.assertEqual(plan.tp2_price, 82)  # 1:2 R:R

        res = simulate_trade(plan, c15_list)
        self.assertEqual(res.outcome, "WIN")
        self.assertTrue(res.tp1_hit)
        self.assertEqual(res.r_multiple, 1.5)  # 50% * 1R (TP1) + 50% * 2R (TP2)

    def test_tp1_then_retracement_to_entry_is_be(self):
        setup = self._make_sell_setup()
        base = setup.manip_candle.time
        c15_list = [
            c15(0, 101, 106, 100, 104, base),
            c15(1, 104, 105, 101, 102, base),
            c15(2, 102, 104, 101, 103, base),
            c15(3, 103, 103, 97, 98, base),  # Entry 98, SL 106, TP1 90, TP2 82
            c15(4, 98, 99, 89, 91, base),  # Hits TP1 -> SL moved to 98 (BE)
            c15(5, 91, 99, 90, 98, base),  # Comes back to 98 -> BE exit!
        ]
        plan = find_15m_entry(setup, c15_list, require_4h_close=False)
        res = simulate_trade(plan, c15_list)
        self.assertEqual(res.outcome, "BE")
        self.assertTrue(res.tp1_hit)
        self.assertEqual(res.r_multiple, 0.5)  # 50% locked +1R, 50% stopped at BE

    def test_full_loss_before_tp1(self):
        setup = self._make_sell_setup()
        base = setup.manip_candle.time
        c15_list = [
            c15(0, 101, 106, 100, 104, base),
            c15(1, 104, 105, 101, 102, base),
            c15(2, 102, 104, 101, 103, base),
            c15(3, 103, 103, 97, 98, base),  # Entry 98, SL 106
            c15(4, 98, 107, 97, 105, base),  # Hits SL 106
        ]
        plan = find_15m_entry(setup, c15_list, require_4h_close=False)
        res = simulate_trade(plan, c15_list)
        self.assertEqual(res.outcome, "LOSS")
        self.assertFalse(res.tp1_hit)
        self.assertEqual(res.r_multiple, -1.0)


if __name__ == "__main__":
    unittest.main()
