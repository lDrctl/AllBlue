"""Open the local Toss API login and restore a remembered session."""

from contextlib import nullcontext
from dataclasses import replace
from time import time

import streamlit as st

from toss_api import TossApiError, fetch_accounts, issue_token
from toss_credentials import Login, StorageError, forget_login, load_login, locked_login, login_path, save_login


CHECKED = "toss_login_checked"
EXPIRES = "toss_login_expires"
ERROR = "toss_login_error"
NOTICE = "toss_login_notice"
REFRESH_ON_CONNECT = "toss_refresh_on_connect"


def _has_saved():
    path = login_path()
    return path is not None and path.is_file()


def _connect(login):
    if login.token and login.expires_at > time() + 20:
        try:
            return login, fetch_accounts(login.token)
        except TossApiError as error:
            if error.status != 401:
                raise
    token, expires = issue_token(login.client_id, login.client_secret)
    return replace(login, token=token, expires_at=expires), fetch_accounts(token)


def _activate(login, accounts):
    st.session_state["toss_connection"] = (login.token, accounts)
    st.session_state[EXPIRES] = login.expires_at
    st.session_state[CHECKED] = True
    st.session_state[REFRESH_ON_CONNECT] = len(accounts) == 1
    st.session_state.pop(ERROR, None)


def reset_toss_session():
    for key in ("toss_connection", "toss_snapshot", EXPIRES, ERROR, NOTICE, REFRESH_ON_CONNECT):
        st.session_state.pop(key, None)
    st.session_state[CHECKED] = True


@st.dialog("토스증권 API를 입력해 주세요", on_dismiss="rerun")
def login_dialog():
    st.caption("토스증권 개발자센터에서 발급받은 Client ID와 Client Secret을 사용해요.")
    if st.session_state.get(ERROR):
        st.warning(st.session_state[ERROR])

    with st.form("toss_login_form"):
        client = st.text_input("Client ID").strip()
        secret = st.text_input("Client Secret", type="password").strip()
        remember = login_path() is not None and st.checkbox("이 Windows 계정에 저장", value=_has_saved())
        left, right = st.columns(2)
        submit = left.form_submit_button("연결", type="primary", width="stretch")
        if right.form_submit_button("건너뛰기", width="stretch"):
            st.session_state.pop(ERROR, None)
            st.rerun()

    if not submit:
        return
    if not client or not secret:
        st.error("Client ID와 Client Secret을 모두 입력해 주세요.")
        return
    try:
        storage = locked_login() if remember or _has_saved() else nullcontext()
        with st.spinner("토스증권 연결 중…"), storage as path:
            try:
                cached = load_login(path)
            except StorageError:
                cached = None
            previous = cached if cached and (cached.client_id, cached.client_secret) == (client, secret) else None
            login, accounts = _connect(previous or Login(client, secret, "", 0))
            if remember and path and login != cached:
                try:
                    save_login(path, login)
                except StorageError:
                    st.session_state[NOTICE] = "이번 실행에서는 연결됐어요. Windows에 인증정보를 저장하지 못했어요."
    except (TossApiError, StorageError) as error:
        st.error(str(error))
        return
    _activate(login, accounts)
    st.rerun()


def _restore():
    if not _has_saved():
        return False
    with locked_login() as path:
        saved = load_login(path)
        if saved is None:
            return False
        login, accounts = _connect(saved)
        if login != saved:
            try:
                save_login(path, login)
            except StorageError:
                st.session_state[NOTICE] = "연결됐어요. 새 인증정보를 Windows에 저장하지 못했어요."
    _activate(login, accounts)
    return True


def local_access():
    return st.get_option("server.address") in {"127.0.0.1", "localhost", "::1"}


def start_toss_login():
    if not local_access():
        return
    connected = st.session_state.get("toss_connection")
    if connected and time() < st.session_state.get(EXPIRES, float("inf")):
        return
    if not connected and st.session_state.get(CHECKED):
        return
    if connected:
        reset_toss_session()
    st.session_state[CHECKED] = True
    try:
        if _restore():
            return
    except (TossApiError, StorageError) as error:
        st.session_state[ERROR] = str(error)
    login_dialog()


def connection_controls():
    if not local_access():
        st.info("이 PC의 Start-AllBlue.cmd로 실행하면 토스증권에 연결할 수 있어요.")
        return
    notice = st.session_state.pop(NOTICE, None)
    if notice:
        st.warning(notice)
    saved = _has_saved()
    if saved and st.button("저장된 API 지우기"):
        try:
            forget_login()
        except StorageError as error:
            st.error(str(error))
        else:
            reset_toss_session()
            st.rerun()
    if st.session_state.get("toss_connection"):
        return
    if saved and st.button("저장된 API로 연결", type="primary"):
        try:
            if _restore():
                st.rerun()
        except (TossApiError, StorageError) as error:
            st.session_state[ERROR] = str(error)
        login_dialog()
    if st.button("API 다시 입력" if saved else "토스증권 API 연결"):
        login_dialog()
