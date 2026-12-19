"""Persist and show Toss holdings using the AllBlue dashboard."""

import json
from hashlib import sha256
import sqlite3
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import streamlit as st

from allblue_portfolio_dashboard import KST, render_home, render_portfolio, won_profit
from toss_api import (
    BuyingPower, ExchangeRate, TossApiError, TossHolding, fetch_buying_power, fetch_exchange_rate, fetch_holdings,
    refresh_holding_prices, fetch_purchase_costs,
)
from toss_login import connection_controls, reset_toss_session


DB_PATH = Path(__file__).parent / ".allblue" / "portfolio.sqlite3"
HOLDING_NUMBERS = ("quantity", "average_price", "last_price", "value", "gain", "return_rate")
REFRESHED = "toss_holdings_refreshed"


def _database():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    return closing(sqlite3.connect(DB_PATH))


def _snapshot_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS latest_toss_portfolio (
        id INTEGER PRIMARY KEY CHECK (id = 1), fetched_at TEXT NOT NULL, payload TEXT NOT NULL
    )""")


def save_snapshot(holdings, fetched_at, fx, *, buying_power):
    payload = json.dumps({
        "holdings": [asdict(item) for item in holdings],
        "fx": {"rate": str(fx.won_per_dollar), "time": fx.timestamp.isoformat()} if fx else None,
        "buying_power": asdict(buying_power),
    }, ensure_ascii=False, default=str)
    with _database() as db, db:
        _snapshot_table(db)
        db.execute("""INSERT INTO latest_toss_portfolio (id, fetched_at, payload) VALUES (1, ?, ?)
            ON CONFLICT (id) DO UPDATE SET fetched_at = excluded.fetched_at, payload = excluded.payload
            WHERE excluded.fetched_at >= latest_toss_portfolio.fetched_at""",
                   (fetched_at.astimezone(timezone.utc).isoformat(timespec="microseconds"), payload))


def load_snapshot():
    with _database() as db:
        _snapshot_table(db)
        saved = db.execute("SELECT fetched_at, payload FROM latest_toss_portfolio WHERE id = 1").fetchone()
    if saved is None:
        return None
    stamp, payload = saved
    data = json.loads(payload)
    try:
        holdings = []
        for record in data["holdings"]:
            purchase = record.get("purchase_amount")
            quote_time = record.get("quoted_at")
            balance_price = record.get("balance_price")
            api_gain = record.get("api_gain")
            api_return_rate = record.get("api_return_rate")
            holdings.append(TossHolding(
                **{name: record[name] for name in ("name", "symbol", "currency")},
                **{name: Decimal(record[name]) for name in HOLDING_NUMBERS},
                purchase_amount=Decimal(purchase) if purchase is not None else None,
                quoted_at=datetime.fromisoformat(quote_time) if quote_time else None,
                balance_price=Decimal(balance_price) if balance_price is not None else None,
                retained_quote=record.get("retained_quote", False),
                api_gain=Decimal(api_gain) if api_gain is not None else None,
                api_return_rate=Decimal(api_return_rate) if api_return_rate is not None else None,
                purchase_krw=Decimal(record["purchase_krw"]) if record.get("purchase_krw") is not None else None,
                cost_status=record.get("cost_status", "원화 매입원가 미조회 · 잔고 재조회 필요"),
            ))
        rate = data.get("fx")
        fx = ExchangeRate(Decimal(rate["rate"]), datetime.fromisoformat(rate["time"])) if rate else None
        cash = data.get("buying_power") or {}
        power = BuyingPower(*(Decimal(cash[currency]) if cash.get(currency) is not None else None
                              for currency in ("krw", "usd")))
        return holdings, datetime.fromisoformat(stamp), fx, power
    except (ValueError, TypeError, KeyError, InvalidOperation):
        raise ValueError("Invalid holdings snapshot") from None


def _money(value, currency, *, signed=False):
    prefix = "+" if signed and value > 0 else ""
    if currency == "KRW":
        return f"{prefix}{value:,.0f}원"
    if currency == "USD":
        sign = "-" if value < 0 else prefix
        return f"{sign}${abs(value):,.2f}"
    return f"{prefix}{value:,.2f} {currency}"


def _display_currency(key):
    shared = "allblue_display_currency"

    def remember():
        st.session_state[shared] = st.session_state[key]

    st.session_state[key] = st.session_state.get(shared, "달러")
    return st.radio("표시 통화", ("달러", "원화"), horizontal=True, key=key,
                    label_visibility="collapsed", on_change=remember) == "원화"


def _row(item, show_krw, fx):
    convert = bool(show_krw and item.currency == "USD" and fx is not None)
    rate = fx.won_per_dollar if convert else Decimal(1)
    currency = "KRW" if convert else item.currency
    _, gain, return_rate = won_profit(item, fx)
    basis = "원화"
    if gain is None:
        gain = item.gain * rate
        return_rate = item.return_rate
        basis = f"{item.currency} · 원화 원가 미확인"
    elif currency == "USD":
        gain /= fx.won_per_dollar
    return {
        "종목": item.name, "티커": item.symbol, "통화": currency,
        "수량": f"{item.quantity.normalize():,f}",
        "평균 매입가": _money(item.average_price * rate, currency),
        "현재가": _money(item.last_price * rate, currency),
        "평가금액": _money(item.value * rate, currency),
        "평가손익": _money(gain, currency, signed=True) if gain is not None else "원가 확인 필요",
        "수익률": f"{return_rate:+.2%}" if return_rate is not None else "원가 확인 필요",
        "손익 기준": basis,
        "시세 시각": item.quoted_at.astimezone(KST).strftime("%m/%d %H:%M:%S") if item.quoted_at else "잔고값",
    }


def _color(value):
    if value.startswith("+") and not value.startswith("+0.00"):
        return "#ff8396"
    if value.startswith("-"):
        return "#7fb8ff"
    return "#edf2fa"


def display_portfolio(holdings, fetched_at, fx, buying_power, *, currency_key):
    render_portfolio(holdings, fetched_at, fx, buying_power, currency_key=currency_key,
                     currency_toggle=_display_currency, row_for_holding=_row, profit_color=_color)
    if not holdings:
        return
    with st.expander("시세 비교"):
        api_path = Path(__file__).with_name("toss_api.py")
        st.caption(f"실행 위치 {api_path.parent.resolve()} · 코드 확인값 {sha256(api_path.read_bytes()).hexdigest()[:12]}")
        st.caption("토스증권과 비교할 때 현재가의 통화를 맞춰 주세요. 달러 종목의 원화 평가금액에는 위 매매기준율이 적용돼요.")
        comparisons = []
        for item in holdings:
            if item.retained_quote:
                source = "이전 시세 유지 · 이번 응답이 더 오래됨"
            elif item.quoted_at:
                source = "현재가 API"
            else:
                source = "잔고 API · 시세 시각 미확인"
            comparisons.append({
                "티커": item.symbol,
                "잔고 API 현재가": _money(item.balance_price, item.currency) if item.balance_price is not None else "—",
                "적용 현재가": _money(item.last_price, item.currency),
                "거래 통화": item.currency,
                "API 원본 손익": str(item.api_gain) if item.api_gain is not None else "잔고 재조회 필요",
                "API 원본 수익률 (비율)": str(item.api_return_rate) if item.api_return_rate is not None else "잔고 재조회 필요",
                "거래 통화 계산 손익": _money(item.gain, item.currency, signed=True),
                "거래 통화 계산 수익률": f"{item.return_rate:+.2%}",
                "화면 손익": _row(item, True, fx)["평가손익"],
                "화면 수익률": _row(item, True, fx)["수익률"],
                "화면 손익 기준": _row(item, True, fx)["손익 기준"],
                "원화 매입원가": _money(item.value - item.gain, "KRW") if item.currency == "KRW" else (
                    _money(item.purchase_krw, "KRW") if item.purchase_krw is not None else "미확인"),
                "원가 확인 상태": "잔고 API · 원화" if item.currency == "KRW" else item.cost_status,
                "시세 시각 (KST)": item.quoted_at.astimezone(KST).strftime("%m/%d %H:%M:%S") if item.quoted_at else "—",
                "출처": source,
            })
        st.dataframe(comparisons, hide_index=True, width="stretch")


def refresh_toss_holdings(token, account):
    try:
        with st.spinner("보유 종목과 현재가를 조회하고 있어요."):
            rows = fetch_holdings(token, account)
            stamp = datetime.now(timezone.utc)
            try:
                previous = load_snapshot()
            except (OSError, sqlite3.Error, ValueError):
                previous = None
            rows = refresh_holding_prices(token, rows, previous[0] if previous else ())
            fx = fetch_exchange_rate(token)
            rows = fetch_purchase_costs(token, account, rows)
            cash = fetch_buying_power(token, account)
    except TossApiError as error:
        st.error(f"보유 종목을 새로 조회하지 못했어요. {error}")
        return
    st.session_state["toss_snapshot"] = account, rows, stamp, fx, cash
    try:
        save_snapshot(rows, stamp, fx, buying_power=cash)
    except (OSError, sqlite3.Error):
        st.error("보유 종목은 조회했지만 포트폴리오에 저장하지 못했어요.")
    else:
        quoted = sum(item.quoted_at is not None and not item.retained_quote for item in rows)
        st.session_state[REFRESHED] = (
            f"잔고를 조회했어요. 현재가 API 응답 {quoted}/{len(rows)}종목 적용."
            if rows else "잔고를 조회했어요. 보유 종목이 없어요."
        )
        st.rerun()


def display_saved_portfolio():
    if notice := st.session_state.pop(REFRESHED, None):
        st.toast(notice)
    render_home(load_snapshot, display_portfolio, refresh_toss_holdings)


def toss_dashboard():
    st.subheader("토스증권 보유 종목")
    connection_controls()
    connection = st.session_state.get("toss_connection")
    if connection is None:
        return
    token, accounts = connection
    account = accounts[0] if accounts else None
    if len(accounts) > 1:
        account = st.selectbox("조회할 계좌", accounts, format_func=lambda item: item.label)
    left, right = st.columns(2)
    if right.button("연결 해제"):
        reset_toss_session()
        st.rerun()
    if left.button("보유 종목 조회", type="primary", disabled=account is None) and account is not None:
        refresh_toss_holdings(token, account)
    snapshot = st.session_state.get("toss_snapshot")
    if snapshot is not None and snapshot[0] == account:
        display_portfolio(*snapshot[1:], currency_key="toss_live_currency")
