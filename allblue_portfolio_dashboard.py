"""Portfolio dashboard for the saved and freshly fetched Toss snapshots."""

import sqlite3
from dataclasses import dataclass
from datetime import timedelta, timezone
from decimal import Decimal
from html import escape

import pandas as pd
import streamlit as st


ZERO = Decimal(0)
KST = timezone(timedelta(hours=9))
GROUPS = {
    "KRW": ("원화 종목", "#edaa72"),
    "USD": ("달러 종목", "#6bb4ff"),
    "CASH": ("현금", "#6edbc2"),
}
POSITIVE = "#ff8396"
NEGATIVE = "#7fb8ff"

STYLE = """
<style>
[data-testid="stMainBlockContainer"]:has(.ab-dashboard) {padding-top:3.65rem;}
.ab-dashboard {font-variant-numeric:tabular-nums; color:#ecf1fa;}
.ab-dashboard .ab-meta {display:flex;flex-wrap:wrap;gap:.3rem 1.1rem;color:#a6b4c8;font-size:.81rem;}
.ab-dashboard .ab-meta strong {color:#e2ebf9;font-weight:550;}
.ab-dashboard .ab-metrics {display:grid;grid-template-columns:1.22fr 1fr 1fr;gap:.8rem;margin:0;padding:0;}
.ab-dashboard .ab-panel {min-width:0;background:#151d2a;border:1px solid #28364a;border-radius:12px;}
.ab-dashboard .ab-metric {padding:.95rem 1.05rem;display:flex;flex-direction:column;gap:.35rem;border-top:2px solid #2e4058;}
.ab-dashboard .ab-metric:first-child {background:linear-gradient(135deg,#17283e,#151d2a 76%);border-top-color:#549ee5;}
.ab-dashboard .ab-metric dt {color:#b6c3d7;font-size:.83rem;}
.ab-dashboard .ab-metric dd {margin:0;}
.ab-dashboard .ab-metric-value {font-size:clamp(1.22rem,2.7vw,1.92rem);font-weight:700;line-height:1.27;overflow-wrap:anywhere;}
.ab-dashboard .ab-metric-detail {color:#b3c0d4;font-size:.79rem;}
.ab-dashboard .ab-allocation {padding:.95rem 1.05rem;}
.ab-dashboard .ab-section-head {display:flex;flex-wrap:wrap;align-items:baseline;gap:.35rem .8rem;margin-bottom:.7rem;}
.ab-dashboard .ab-section-head h3 {color:#edf3ff;font-size:1rem;font-weight:650;margin:0;padding:0;}
.ab-dashboard .ab-section-head span,.ab-dashboard .ab-empty {color:#aab8cc;font-size:.8rem;}
.ab-dashboard .ab-holdings-head {margin:0;}
.ab-dashboard .ab-holdings-head h3 {font-size:1.12rem;}
.ab-dashboard .ab-allocation-row {
  display:grid;grid-template-columns:minmax(6.2rem,auto) minmax(0,1fr) 4rem;
  align-items:center;gap:.75rem;padding:.38rem 0;font-size:.87rem;
}
.ab-dashboard .ab-group {display:flex;align-items:center;gap:.45rem;min-width:0;}
.ab-dashboard .ab-dot {width:.55rem;height:.55rem;border-radius:3px;background:var(--ab-series);flex:none;}
.ab-dashboard .ab-track {min-width:0;display:block;height:.45rem;border-radius:8px;background:#263349;}
.ab-dashboard .ab-fill {display:block;height:100%;border-radius:8px;background:var(--ab-series);}
.ab-dashboard .ab-weight {text-align:right;font-weight:600;}
.ab-dashboard .ab-loss {color:#7fb8ff;}
.ab-dashboard .ab-gain {color:#ff8396;}
@media(max-width:700px) {
  .ab-dashboard .ab-metrics {grid-template-columns:repeat(2,minmax(0,1fr));gap:.6rem;}
  .ab-dashboard .ab-metric:first-child {grid-column:1/-1;}
}
@media(max-width:440px) {
  .ab-dashboard .ab-metric,.ab-dashboard .ab-allocation {padding:.75rem;}
  .ab-dashboard .ab-allocation-row {grid-template-columns:5.4rem minmax(0,1fr) 3.2rem;gap:.45rem;}
}
</style>
"""


@dataclass
class Balance:
    shares: Decimal | None
    cash: Decimal | None
    gain: Decimal | None
    cost: Decimal | None
    groups: dict[str, Decimal]
    values: list[Decimal | None]
    native_profit: bool = False

    @property
    def total(self) -> Decimal | None:
        if self.shares is None or self.cash is None:
            return None
        return self.shares + self.cash

    @property
    def allocation_base(self) -> Decimal | None:
        return self.total if self.total is not None else self.shares


def won_profit(item, fx):
    if item.currency == "KRW":
        return item.value - item.gain, item.gain, item.return_rate
    if item.currency != "USD" or fx is None or item.purchase_krw is None:
        return None, None, None
    gain = item.value * fx.won_per_dollar - item.purchase_krw
    rate = gain / item.purchase_krw if item.purchase_krw > ZERO else ZERO
    return item.purchase_krw, gain, rate


def balance(holdings, fx, buying_power) -> Balance:
    rates = {"KRW": Decimal(1)}
    if fx is not None and fx.won_per_dollar.is_finite() and fx.won_per_dollar > ZERO:
        rates["USD"] = fx.won_per_dollar

    cash_krw, cash_usd = buying_power.krw, buying_power.usd
    cash = None
    if cash_krw is not None and cash_usd is not None and (cash_usd == ZERO or "USD" in rates):
        cash = cash_krw + cash_usd * rates.get("USD", ZERO)

    values = [item.value * rates[item.currency] if item.currency in rates else None for item in holdings]
    if any(value is None for value in values):
        return Balance(None, cash, None, None, {}, values)
    shares = sum(values, ZERO)
    costs = [won_profit(item, fx)[0] for item in holdings]
    native_profit = any(value is None for value in costs)
    if native_profit:
        gain = sum((item.gain * rates[item.currency] for item in holdings), ZERO)
        cost = shares - gain
    else:
        cost = sum(costs, ZERO)
        gain = shares - cost
    groups = dict.fromkeys(("KRW", "USD"), ZERO)
    for item, value in zip(holdings, values):
        groups[item.currency] += value
    if cash is not None:
        groups["CASH"] = cash
    return Balance(shares, cash, gain, cost, groups, values, native_profit)


def _money(value: Decimal | None, currency="KRW", *, signed=False) -> str:
    if value is None:
        return "미조회"
    if value == ZERO:
        value = ZERO
    prefix = ("+" if value > ZERO else "") if signed else ""
    return f"{prefix}{value:,.0f}원" if currency == "KRW" else f"{prefix}{value:,.2f}$"


def _percent(value: Decimal) -> str:
    return f"{value:.1f}%"


def _card(label, value, detail, accent="") -> str:
    return (
        '<div class="ab-panel ab-metric">'
        f'<dt>{escape(label)}</dt>'
        f'<dd class="ab-metric-value {accent}">{escape(value)}</dd>'
        f'<dd class="ab-metric-detail">{escape(detail)}</dd></div>'
    )


def _metrics(totals: Balance, buying_power) -> None:
    gain = totals.gain
    accent = "ab-gain" if gain is not None and gain > ZERO else "ab-loss" if gain is not None and gain < ZERO else ""
    rate = f"{gain / totals.cost * 100:+.2f}%" if gain is not None and totals.cost is not None and totals.cost > ZERO else None
    if totals.total is not None:
        main = _card("총자산 · 원화 환산", _money(totals.total), f"주식 평가금액 {_money(totals.shares)}")
    elif totals.shares is not None:
        main = _card("주식 평가금액 · 원화 환산", _money(totals.shares), "현금 합계 미조회")
    else:
        main = _card("총자산 · 원화 환산", "환산 대기", "원화 환산에 필요한 환율을 조회해 주세요.")

    gain_value = _money(gain, signed=True) if gain is not None else "원가 확인 필요"
    gain_note = " · ".join(part for part in (rate, f"매입 {_money(totals.cost)}" if totals.cost is not None else None) if part)
    cash_detail = f"원화 {_money(buying_power.krw)} · 달러 {_money(buying_power.usd, 'USD')}"
    cash_value = _money(totals.cash) if totals.cash is not None else (
        "환산 대기" if buying_power.usd is not None and buying_power.krw is not None else "조회 대기"
    )
    st.html(
        '<div class="ab-dashboard"><dl class="ab-metrics">' + main
        + _card("평가손익 · 거래 통화 손익 환산" if totals.native_profit else "평가손익 · 원화 기준",
                gain_value, gain_note or "원화 매입원가가 확인된 뒤 합산해요.", accent)
        + _card("주문 가능 현금", cash_value, cash_detail)
        + '</dl></div>'
    )


def _allocation(totals: Balance) -> None:
    base = totals.allocation_base
    description = "거래 통화 기준 · 현금 포함" if totals.total is not None else "조회된 보유 종목 기준"
    heading = (
        '<div class="ab-section-head"><h3>자산배분</h3>'
        f'<span>{description}</span></div>'
    )
    rows = []
    if base is not None and base > ZERO:
        for code, value in totals.groups.items():
            label, color = GROUPS[code]
            weight = value / base * 100
            width = min(Decimal(100), max(ZERO, weight))
            rows.append(
                f'<div class="ab-allocation-row" style="--ab-series:{color}">'
                f'<span class="ab-group"><i class="ab-dot" aria-hidden="true"></i>{label}</span>'
                f'<span class="ab-track" aria-hidden="true"><i class="ab-fill" style="width:{width:.3f}%"></i></span>'
                f'<span class="ab-weight">{_percent(weight)}</span></div>'
            )
    else:
        message = "원화 환산 후 비중을 표시해요." if base is None else "표시할 보유 자산이 없어요."
        rows.append(f'<div class="ab-empty">{message}</div>')
    st.html('<div class="ab-dashboard"><section class="ab-panel ab-allocation">' + heading + "".join(rows) + '</section></div>')


def _meta(fetched_at, fx) -> None:
    stamp = fetched_at.astimezone(KST).strftime("%m/%d %H:%M:%S")
    labels = [f'잔고 조회 시각 <strong>{stamp} KST</strong>']
    if fx is not None:
        fx_stamp = fx.timestamp.astimezone(KST).strftime("%m/%d %H:%M:%S")
        labels.append(f'USD/KRW 매매기준율 <strong>{fx.won_per_dollar:,.2f}</strong> · {fx_stamp} KST')
    st.html('<div class="ab-dashboard"><div class="ab-meta">' + "".join(f"<span>{label}</span>" for label in labels) + '</div></div>')


def render_portfolio(holdings, fetched_at, fx, buying_power, *, currency_key, currency_toggle, row_for_holding, profit_color):
    st.html(STYLE)
    _meta(fetched_at, fx)
    totals = balance(holdings, fx, buying_power)
    _metrics(totals, buying_power)
    _allocation(totals)

    with st.container(border=True):
        title, controls = st.columns([3, 1.3], vertical_alignment="center")
        title.html(
            '<div class="ab-dashboard"><div class="ab-section-head ab-holdings-head">'
            f'<h3>보유 종목</h3><span>{len(holdings)}개 · 토스증권</span></div></div>'
        )
        with controls:
            show_krw = currency_toggle(currency_key)
        if not holdings:
            st.info("이 계좌에 보유 종목이 없어요.")
            return
        st.caption("시세 시각은 한국 시간이에요.")
        st.caption("손익 기준을 종목별로 표시해요. 원화 원가가 확인되면 원화 기준, 미확인 종목은 거래 통화 기준으로 계산해요. 수수료·세금 공제 전이에요.")
        if any(item.currency == "USD" and item.purchase_krw is None for item in holdings):
            st.caption("원화 원가 미확인 종목은 거래 통화 손익을 표시해요. 상단 합계도 거래 통화 손익을 환산한 값이며, 토스 앱의 원화 손익과 차이가 날 수 있어요. ‘시세 비교’에서 조회 실패 사유를 확인할 수 있어요.")
        fallback = sum(item.quoted_at is None for item in holdings)
        if fallback:
            st.caption(f"현재가 API에서 시세 시각을 확인하지 못한 {fallback}종목은 잔고값을 표시해요.")
        retained = sum(item.retained_quote for item in holdings)
        if retained:
            st.caption(f"{retained}종목은 이번 시세 응답이 더 오래돼 앞서 확인한 시세를 유지했어요.")
        if show_krw and any(item.currency == "USD" for item in holdings):
            if totals.shares is None:
                st.caption("환율을 조회하면 달러 종목의 금액도 원화로 표시돼요.")
            else:
                st.caption("달러 금액은 조회 매매기준율로 환산해요. 수익률의 계산 기준은 ‘손익 기준’ 열에서 확인할 수 있어요.")

        rows = []
        base = totals.allocation_base
        for item, value in zip(holdings, totals.values):
            weight = _percent(value / base * 100) if value is not None and base is not None and base > ZERO else "—"
            label = GROUPS.get(item.currency, ("기타 통화", ""))[0]
            rows.append({**row_for_holding(item, show_krw, fx), "자산군": label, "비중": weight})

        table = pd.DataFrame(rows)
        first_columns = [label for label in ("종목", "티커", "자산군") if label in table.columns]
        table = table[first_columns + [label for label in table.columns if label not in first_columns]]

        def group_style(label):
            color = next((color for name, color in GROUPS.values() if name == label), "#a6b4c8")
            return f"color: {color}"

        styler = table.style.map(group_style, subset=["자산군"])
        gain_columns = [column for column in ("평가손익", "수익률") if column in table.columns]
        if gain_columns:
            styler = styler.map(lambda value: f"color: {profit_color(value)}", subset=gain_columns)
        st.dataframe(styler, hide_index=True, width="stretch", key=f"{currency_key}_holdings")


def render_home(load_snapshot, render_snapshot, refresh):
    title, actions = st.columns([3, 1.4], vertical_alignment="center")
    title.subheader("토스증권 포트폴리오")
    connection = st.session_state.get("toss_connection")
    account = None
    if connection is not None:
        token, accounts = connection
        if len(accounts) == 1:
            account = accounts[0]
        elif snapshot := st.session_state.get("toss_snapshot"):
            account = next((item for item in accounts if item == snapshot[0]), None)
    with actions:
        with st.container(horizontal=True, horizontal_alignment="right"):
            requested = st.button("잔고 새로고침", type="primary", key="allblue_home_refresh",
                                  disabled=account is None)
    if requested and account is not None:
        refresh(token, account)

    try:
        saved = load_snapshot()
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
        st.warning("저장한 보유 내역을 불러오지 못했어요. 잔고를 다시 조회해 주세요.")
        return

    if not saved:
        if account is None:
            st.info("토스증권 조회에서 연결하고 보유 종목을 조회하면 이곳에 포트폴리오가 표시돼요.")
        else:
            st.info("잔고 새로고침을 누르면 이곳에 포트폴리오가 표시돼요.")
        return
    if account is None:
        hint = ("토스증권 조회에서 계좌를 선택해 조회해 주세요." if connection else
                "저장된 잔고를 보고 있어요. 토스증권에 연결하면 새 잔고를 조회할 수 있어요.")
        st.caption(hint)
    render_snapshot(*saved, currency_key="toss_saved_currency")
