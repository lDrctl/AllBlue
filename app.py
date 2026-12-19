"""Local AllBlue launcher."""

from pathlib import Path

import streamlit as st

from local_ai import render_local_ai
from market_home import market_home
from portfolio import manual_dashboard
from stock_analysis import stock_analysis
from toss_login import REFRESH_ON_CONNECT, start_toss_login
from toss_portfolio import display_saved_portfolio, refresh_toss_holdings, toss_dashboard


def investment_notes():
    st.subheader("투자 원칙")
    path = Path(__file__).parent / ".allblue" / "investment-principles.txt"
    try:
        initial = path.read_text(encoding="utf-8") if path.exists() else ""
    except (OSError, UnicodeError):
        st.error("저장한 투자 원칙을 읽지 못했어요.")
        return ""
    with st.form("investment_notes"):
        notes = st.text_area("내 투자 원칙", value=initial, height=230)
        if st.form_submit_button("투자 원칙 저장", type="primary"):
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(notes, encoding="utf-8")
            except OSError:
                st.error("투자 원칙을 저장하지 못했어요.")
            else:
                initial = notes
                st.success("이 PC에 저장했어요.")
    st.caption("왼쪽 로컬 AI 패널에서 저장한 투자 원칙을 참고할 수 있어요.")
    return initial


st.set_page_config(page_title="AllBlue", layout="wide")
st.title("AllBlue")
start_toss_login()
connection = st.session_state.get("toss_connection")
token = connection[0] if connection else None
if connection and st.session_state.pop(REFRESH_ON_CONNECT, False):
    refresh_toss_holdings(connection[0], connection[1][0])

home, toss, analysis, notes = st.tabs(("내 포트폴리오", "토스증권 조회", "종목 분석", "투자 원칙"))
with home:
    display_saved_portfolio()
    market = st.expander("시장 지수와 주요 일정", key="market_panel", on_change="rerun")
    if market.open:
        with market:
            with st.spinner("시장 지수와 일정을 확인하고 있어요."):
                market_home(token)
    with st.expander("수동 포트폴리오"):
        manual_dashboard()
with toss:
    toss_dashboard()
with analysis:
    stock_analysis(token)
with notes:
    principles = investment_notes()
with st.sidebar:
    render_local_ai(principles)
