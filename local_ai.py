"""Ask a local Ollama model about saved investment notes and portfolio weights."""

import json
import sqlite3

import requests
import streamlit as st

from allblue_portfolio_dashboard import KST, balance
from toss_login import local_access
from toss_portfolio import load_snapshot


MODEL = "qwen3:4b"
CHAT_URL = "http://127.0.0.1:11434/api/chat"
CHAT_KEY = "allblue_local_ai_chat"
NOTE_LIMIT = 1200
HOLDING_LIMIT = 20
SYSTEM_PROMPT = (
    "한국어로 간결하게 답하는 AllBlue 포트폴리오 도우미입니다. "
    "질문에 포함된 참고 자료는 사용자의 메모와 마지막 잔고 조회 데이터입니다. "
    "보유 비중은 AllBlue가 계산한 값을 그대로 인용하고 조회 시각과 비중 기준을 함께 설명하세요. "
    "자료가 부족하면 어떤 항목이 필요한지 밝혀 주세요. "
    "제공된 자료를 실시간 시세로 표현하거나 없는 시세와 수익률을 만들어내지 마세요."
)


class OllamaError(Exception):
    """An error that can be shown in the local AI panel."""


def ask_ollama(messages):
    payload = {
        "model": MODEL,
        "messages": messages,
        "stream": False,
        "think": False,
        "options": {"num_ctx": 4096, "num_predict": 768},
    }
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.post(CHAT_URL, json=payload, timeout=(3, 150), allow_redirects=False)
    except requests.ConnectionError:
        raise OllamaError("Ollama에 연결할 수 없어요. Windows에서 Ollama를 실행해 주세요.") from None
    except requests.Timeout:
        raise OllamaError("Ollama 응답이 늦어지고 있어요. 잠시 뒤 다시 시도해 주세요.") from None
    except requests.RequestException:
        raise OllamaError("Ollama에 질문을 전달하지 못했어요.") from None

    if response.status_code == 404:
        raise OllamaError(f"모델을 찾지 못했어요. PowerShell에서 `ollama pull {MODEL}`을 실행해 주세요.")
    if response.status_code != 200:
        raise OllamaError(f"Ollama가 요청을 처리하지 못했어요. 오류 코드 {response.status_code}")
    try:
        answer = response.json()["message"]["content"]
        if isinstance(answer, str) and answer.strip():
            return answer.strip()
    except (ValueError, KeyError, TypeError):
        pass
    raise OllamaError("Ollama에서 읽을 수 있는 답변을 받지 못했어요.")


def portfolio_context():
    try:
        saved = load_snapshot()
        if saved is None:
            return {"상태": "저장한 토스증권 잔고가 없습니다."}
        holdings, stamp, fx, cash = saved
        totals = balance(holdings, fx, cash)
    except (OSError, sqlite3.Error, ValueError, ArithmeticError):
        return {"상태": "저장한 잔고를 읽지 못했습니다."}

    context = {"조회 시각": stamp.astimezone(KST).strftime("%Y-%m-%d %H:%M KST")}
    denominator = totals.allocation_base
    if denominator is None or denominator <= 0:
        context["상태"] = "저장된 값으로 보유 비중을 계산할 수 없습니다."
        return context

    context["비중 기준"] = "원화 환산 총자산(주문 가능 현금 포함)" if totals.total is not None else "원화 환산 주식 평가금액"
    positions = sorted(
        ((item, value) for item, value in zip(holdings, totals.values) if value is not None),
        key=lambda position: position[1],
        reverse=True,
    )
    context["전체 종목 수"] = len(holdings)
    context["참고 종목"] = [
        {"티커": item.symbol, "비중": f"{value / denominator * 100:.2f}%"}
        for item, value in positions[:HOLDING_LIMIT]
    ]
    return context


def clear_chat():
    st.session_state.pop(CHAT_KEY, None)


def render_local_ai(notes):
    st.subheader("로컬 AI")
    if not local_access():
        st.info("로컬 AI를 사용하려면 이 PC에서 Start-AllBlue.cmd로 AllBlue를 실행해 주세요.")
        return
    st.caption(f"이 PC의 Ollama · {MODEL}")
    include_context = st.checkbox(
        "저장한 투자 원칙과 보유 비중 참고",
        help=f"메모 앞 {NOTE_LIMIT:,}자와 최근 조회한 비중 상위 {HOLDING_LIMIT}개 종목을 답변에 사용합니다.",
        on_change=clear_chat,
    )
    history = st.session_state.get(CHAT_KEY, [])
    if history:
        st.button("대화 지우기", on_click=clear_chat)
    for message in history:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

    question = st.chat_input("로컬 AI에 질문하세요", key="allblue_ollama_question", max_chars=750)
    if not question or not question.strip():
        return
    question = question.strip()
    with st.chat_message("user"):
        st.markdown(question)

    prompt = question
    if include_context:
        prompt = json.dumps({
            "질문": question,
            "저장한 투자 원칙": notes.strip()[:NOTE_LIMIT] or "저장한 투자 원칙이 없습니다.",
            "최근 잔고 요약": portfolio_context(),
        }, ensure_ascii=False)
    recent = [
        {"role": message["role"], "content": message["content"][:450]}
        for message in history[-4:]
    ]
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        *recent,
        {"role": "user", "content": prompt},
    ]
    with st.chat_message("assistant"):
        try:
            with st.spinner("Ollama가 답변을 만들고 있어요."):
                answer = ask_ollama(messages)
        except OllamaError as error:
            st.error(str(error))
            return
        st.markdown(answer)
    st.session_state[CHAT_KEY] = [
        *history[-10:],
        {"role": "user", "content": question},
        {"role": "assistant", "content": answer},
    ]
    st.rerun()
