"""Daily candles and Wilder RSI for a Toss symbol."""

import altair as alt
import pandas as pd
import streamlit as st

from toss_api import TossApiError, stock_candles


def rsi_series(closes, period=14):
    changes = closes.diff().dropna()
    if len(changes) < period:
        return pd.Series(dtype=float)
    gains = changes.clip(lower=0)
    losses = -changes.clip(upper=0)
    gain, loss = gains.iloc[:period].mean(), losses.iloc[:period].mean()

    def score():
        if gain == loss == 0:
            return 50.0
        return 100.0 - 100.0 / (1.0 + gain / loss) if loss else 100.0

    values = [score()]
    for current_gain, current_loss in zip(gains.iloc[period:], losses.iloc[period:]):
        gain = (gain * (period - 1) + current_gain) / period
        loss = (loss * (period - 1) + current_loss) / period
        values.append(score())
    return pd.Series(values, index=changes.index[period - 1:])


def stock_analysis(token):
    st.subheader("종목 분석")
    if not token:
        st.info("토스증권에 연결하면 종목 일봉과 RSI를 볼 수 있어요.")
        return
    with st.form("analysis_symbol"):
        symbol = st.text_input("종목 티커", placeholder="005930 또는 AAPL").strip().upper()
        fetch = st.form_submit_button("일봉 조회", type="primary")
    if fetch:
        st.session_state.pop("stock_candle_snapshot", None)
        if not symbol:
            st.warning("종목 티커를 입력해 주세요.")
            return
        try:
            st.session_state["stock_candle_snapshot"] = symbol, stock_candles(token, symbol)
        except TossApiError as error:
            st.error(str(error))
            return
    saved = st.session_state.get("stock_candle_snapshot")
    if not saved:
        return
    ticker, records = saved
    if not records:
        st.info("조회된 일봉 가격이 없어요.")
        return
    data = pd.DataFrame(records)
    data["날짜"] = pd.to_datetime(data["날짜"])
    base = alt.Chart(data).encode(
        x=alt.X("날짜:T", title=None),
        color=alt.condition("datum.종가 >= datum.시가", alt.value("#ff8396"), alt.value("#7fb8ff")),
        tooltip=["날짜:T", "시가:Q", "고가:Q", "저가:Q", "종가:Q"],
    )
    chart = (
        base.mark_rule().encode(y=alt.Y("저가:Q", scale=alt.Scale(zero=False)), y2="고가:Q")
        + base.mark_bar(size=6).encode(y=alt.Y("시가:Q", title="가격", scale=alt.Scale(zero=False)), y2="종가:Q")
    ).properties(height=330, title=f"{ticker} 일봉")
    st.altair_chart(chart, width="stretch")
    prices = data.set_index("날짜")["종가"]
    rsi = rsi_series(prices)
    if not rsi.empty:
        st.subheader("RSI (14)")
        st.line_chart(rsi.rename("RSI"), height=210)
