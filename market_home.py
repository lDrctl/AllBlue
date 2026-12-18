"""Daily market levels and official economic announcements."""

import csv
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from io import StringIO
import re

from dateutil.tz import gettz
import pandas as pd
import requests
import streamlit as st

from allblue_portfolio_dashboard import KST
from toss_api import TossApiError, _request


SERIES = {
    "SP500": "S&P 500", "NASDAQCOM": "나스닥 종합", "NASDAQ100": "나스닥 100",
    "NASDAQSOX": "필라델피아 반도체", "VIXCLS": "VIX", "DEXKOUS": "달러/원", "CBBTCUSD": "비트코인",
}
CALENDARS = {
    "BEA": "https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics",
    "BLS": "https://www.bls.gov/schedule/news_release/bls.ics",
}
EASTERN = gettz("America/New_York")


def _fred(series, today):
    try:
        response = requests.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": series},
                                timeout=(3, 5))
        response.raise_for_status()
        data = csv.DictReader(StringIO(response.text))
        points = {}
        for row in data:
            if not row.get(series) or row[series] == ".":
                continue
            day = date.fromisoformat(row.get("observation_date") or row["DATE"])
            if day <= today:
                points[day] = float(row[series])
        return sorted(points.items())[-14:]
    except (requests.RequestException, ValueError, KeyError):
        return []


@st.cache_data(ttl=900, show_spinner=False)
def _public_series(today):
    with ThreadPoolExecutor(max_workers=len(SERIES)) as executor:
        levels = executor.map(lambda series: _fred(series, today), SERIES)
        return dict(zip(SERIES.values(), levels))


@st.cache_data(ttl=120, show_spinner=False)
def _domestic_series(token):
    codes = {"KOSPI": "코스피", "KOSDAQ": "코스닥"}
    results = {}
    for symbol, label in codes.items():
        try:
            payload = _request("GET", f"/api/v1/market-indicators/{symbol}/candles", token=token,
                               params={"interval": "1d", "count": 14})
            points = {datetime.fromisoformat(row["timestamp"]).astimezone(KST).date(): float(row["closePrice"])
                      for row in payload["result"]["candles"]}
            results[label] = sorted(points.items())
        except (TossApiError, TypeError, ValueError, KeyError):
            results[label] = []
    return results


def _release_name(summary):
    for prefix, name in (
        ("GDP (Advance Estimate)", "미국 GDP 속보치"),
        ("GDP (Second Estimate)", "미국 GDP 잠정치"),
        ("GDP (Third Estimate)", "미국 GDP 확정치"),
        ("Personal Income and Outlays", "미국 개인소비지출(PCE)"),
        ("Consumer Price Index", "미국 소비자물가지수(CPI)"),
        ("Producer Price Index", "미국 생산자물가지수(PPI)"),
        ("Employment Situation", "미국 고용보고서"),
        ("Job Openings and Labor Turnover Survey", "미국 구인·이직 보고서(JOLTS)"),
    ):
        if summary.startswith(prefix):
            return name
    return None


def _calendar(source, url, now):
    try:
        response = requests.get(url, timeout=(3, 5))
        response.raise_for_status()
    except requests.RequestException:
        return []
    content = re.sub(r"\r?\n[ \t]", "", response.text)
    releases = []
    for event in content.split("BEGIN:VEVENT")[1:]:
        fields = dict(line.split(":", 1) for line in event.splitlines() if ":" in line)
        title = _release_name(fields.get("SUMMARY", ""))
        if not title or fields.get("STATUS") == "CANCELLED":
            continue
        for key, value in fields.items():
            if key.split(";", 1)[0] != "DTSTART":
                continue
            try:
                if value.endswith("Z"):
                    when = datetime.fromisoformat(value).astimezone(KST)
                elif key.endswith(("=US-Eastern", "=America/New_York")):
                    when = datetime.fromisoformat(value).replace(tzinfo=EASTERN).astimezone(KST)
                else:
                    continue
            except ValueError:
                continue
            if now <= when <= now + timedelta(days=21):
                releases.append((when, title, source))
            break
    return releases


@st.cache_data(ttl=900, show_spinner=False)
def _schedule():
    now = datetime.now(KST)
    with ThreadPoolExecutor(max_workers=len(CALENDARS)) as executor:
        feeds = executor.map(lambda entry: _calendar(*entry, now), CALENDARS.items())
        return sorted({event for events in feeds for event in events})


def market_home(token=None):
    quotes = _domestic_series(token) if token else {"코스피": [], "코스닥": []}
    quotes.update(_public_series(datetime.now(KST).date()))
    st.caption("국내 일봉은 토스증권, 해외 지수·환율·비트코인은 [FRED 일별 값](https://fred.stlouisfed.org/)을 사용해요.")
    columns = st.columns(3)
    for index, (title, points) in enumerate(quotes.items()):
        with columns[index % len(columns)], st.container(border=True):
            if not points:
                st.metric(title, "조회 대기")
                continue
            day, latest = points[-1]
            difference = None
            if len(points) > 1 and points[-2][1]:
                previous = points[-2][1]
                difference = (latest - previous) / previous
            st.metric(title, f"{latest:,.2f}", chart_data=[value for _, value in points], chart_type="line")
            if difference is not None:
                color = "#ff8396" if difference > 0 else "#7fb8ff" if difference < 0 else "#b3c0d4"
                st.html(f'<span style="color:{color}">{difference:+.2%}</span> · {day:%m/%d} 기준')
            else:
                st.caption(f"{day:%m/%d} 기준")

    st.subheader("주요 일정")
    st.caption("미국 BEA·BLS 발표 · 한국 시간")
    schedule = _schedule()
    for when, title, source in schedule[:6]:
        st.write(f"{when:%m/%d %H:%M}  ·  {title}  ·  {source}")
    if not schedule:
        st.caption("현재 표시할 일정이 없어요.")
