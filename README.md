# CRT IS KING

Free CRT + TBS crypto strategy system for **Delta Exchange India** (4H range → 15m entry).

## Coins Tracked
`BTCUSD`, `XRPUSD`, `XAUTUSD`, `SUIUSD`, `ADAUSD`, `TRXUSD`, `DOTUSD`, `MEMEUSD`

## Confirmed Strategy Rules
1. **4H CRT Candle**: Body bigger than both wicks combined **AND** candle range bigger than the average of the last 10 candles (cuts weak/small candles).
2. **4 Manipulation Models**: `2-candle`, `3-candle`, `multiple-candle`, `inside-bar`.
3. **Key Level**: CRT or 2nd candle must touch/mitigate/sweep an Order Block, FVG, or Previous Swing High/Low. **IFVG is invalid.**
4. **SMT vs BTC**: Shown as `Yes` / `No` (`N/A` for BTCUSD).
5. **15m TBS**: Candle **body** closes beyond a newer 15m high/low past the CRT level (wick only is invalid), with **2 to 6 candles** between.
6. **Entry**: 15m close beyond **Model #1 (Order Block candle)**.
7. **Risk Management**:
   - **SL**: At the sweep high/low
   - **TP1**: 50% of CRT range → close **50%**, move SL to **breakeven**
   - **TP2**: **1:2 R:R**

## Run Locally
```bash
# Run tests
python3 -m unittest discover -s tests -v

# Run live 30-day scan across all 8 Delta Exchange India coins
python3 -m strategy.scanner --days 30
```
