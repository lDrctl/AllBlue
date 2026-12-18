"""Edit manually tracked positions in a local SQLite table."""

import sqlite3
from pathlib import Path

import pandas as pd
import streamlit as st

from toss_api import amount

DB = Path(__file__).parent / ".allblue" / "manual.sqlite3"
LABELS = ("종목", "티커", "통화", "수량", "평균 매입가", "현재가")


def _storage(rows=None):
    DB.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB)
    try:
        with connection:
            connection.execute("""CREATE TABLE IF NOT EXISTS manual_holdings (
                name TEXT, symbol TEXT, currency TEXT, quantity TEXT, entry TEXT, price TEXT
            )""")
            if rows is not None:
                connection.execute("DELETE FROM manual_holdings")
                connection.executemany("INSERT INTO manual_holdings VALUES (?, ?, ?, ?, ?, ?)", rows)
            return connection.execute("SELECT * FROM manual_holdings ORDER BY rowid").fetchall()
    finally:
        connection.close()


def manual_dashboard():
    try:
        rows = _storage()
    except (OSError, sqlite3.Error):
        st.error("수동 포트폴리오를 불러오지 못했어요.")
        return
    data = pd.DataFrame(rows, columns=LABELS)
    st.caption("행을 추가하거나 수정하고 저장할 수 있어요.")
    with st.form("manual_holdings_form"):
        edited = st.data_editor(data, hide_index=True, num_rows="dynamic", width="stretch",
                                column_config={"통화": st.column_config.SelectboxColumn(options=["KRW", "USD"], required=True)})
        save = st.form_submit_button("수동 포트폴리오 저장", type="primary")
    if not save:
        return
    output = []
    try:
        for name, symbol, currency, quantity, entry, price in edited.itertuples(index=False, name=None):
            if not isinstance(name, str) or not name.strip() or not isinstance(symbol, str) or not symbol.strip():
                raise ValueError
            if currency not in {"KRW", "USD"}:
                raise ValueError
            numbers = [amount(value) for value in (quantity, entry, price)]
            if any(value < 0 for value in numbers):
                raise ValueError
            output.append((name.strip(), symbol.strip().upper(), currency, *(str(value) for value in numbers)))
    except (ArithmeticError, TypeError, ValueError):
        st.error("각 종목의 이름·티커·통화·수량·가격을 확인해 주세요.")
        return
    try:
        _storage(output)
    except (OSError, sqlite3.Error):
        st.error("수동 포트폴리오를 저장하지 못했어요.")
    else:
        st.success("수동 포트폴리오를 저장했어요.")
