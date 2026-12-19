"""Ask a local Ollama model about saved investment notes and portfolio weights."""

import json
import sqlite3
from contextlib import closing

import streamlit as st

from allblue_portfolio_dashboard import KST, balance
from ollama_client import MODEL, OllamaError, chat_fragments, model_available, pull_progress
from toss_login import local_access
from toss_portfolio import load_snapshot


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


def model_ready():
    try:
        ready = model_available()
    except OllamaError as error:
        st.warning(str(error))
        st.caption("Ollama를 설치한 뒤 Start-AllBlue.cmd로 열어 주세요. [Ollama 설치](https://ollama.com/download/windows)")
        st.button("연결 다시 확인")
        return False
    if ready:
        st.caption(f"Ollama 연결됨 · {MODEL}")
        return True

    st.caption(f"Ollama 연결됨 · {MODEL} 모델 다운로드 필요")
    if st.button("모델 다운로드", type="primary", help="인터넷 연결과 약 2.5GB의 다운로드 용량이 필요합니다."):
        progress = st.progress(0.0, "모델 파일을 내려받고 있어요.")
        try:
            with closing(pull_progress()) as updates:
                for fraction in updates:
                    progress.progress(fraction, "모델 파일을 내려받고 있어요.")
        except OllamaError as error:
            st.error(str(error))
        else:
            st.rerun()
        finally:
            progress.empty()
    return False


def render_local_ai(notes):
    st.subheader("로컬 AI")
    if not local_access():
        st.info("로컬 AI를 사용하려면 이 PC에서 Start-AllBlue.cmd로 AllBlue를 실행해 주세요.")
        return
    if not model_ready():
        return
    include_context = st.checkbox(
        "저장한 투자 원칙과 보유 비중 참고",
        help=f"메모 앞 {NOTE_LIMIT:,}자와 최근 조회한 비중 상위 {HOLDING_LIMIT}개 종목을 답변에 사용합니다.",
        on_change=clear_chat,
    )
    history = st.session_state.get(CHAT_KEY, [])
    if history:
        st.button("대화 지우기", on_click=clear_chat)
    thread = st.container(height=365 if history else "content", border=False, autoscroll=True)
    with thread:
        for message in history:
            with st.chat_message(message["role"]):
                st.markdown(message["content"])

    question = st.chat_input("로컬 AI에 질문하세요", key="allblue_ollama_question", max_chars=750)
    if not question or not question.strip():
        return
    question = question.strip()
    with thread.chat_message("user"):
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
    with thread.chat_message("assistant"):
        try:
            with st.spinner("Ollama가 답변을 만들고 있어요."), closing(chat_fragments(messages)) as reply:
                answer = st.write_stream(reply).strip()
        except OllamaError as error:
            st.error(str(error))
            return
    st.session_state[CHAT_KEY] = [
        *history[-10:],
        {"role": "user", "content": question},
        {"role": "assistant", "content": answer},
    ]
    st.rerun()
