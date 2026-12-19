"""Read model status and call the Ollama API on this computer."""

import json
from contextlib import closing, contextmanager

import requests


BASE_URL = "http://127.0.0.1:11434"
MODEL = "qwen3:4b"


class OllamaError(Exception):
    """An error that can be shown in AllBlue."""


@contextmanager
def _request(method, path, *, payload=None, timeout=(3, 150), stream=False):
    try:
        with requests.Session() as session:
            session.trust_env = False
            with session.request(
                method, BASE_URL + path, json=payload, timeout=timeout, stream=stream, allow_redirects=False,
            ) as response:
                if path == "/api/chat" and response.status_code == 404:
                    raise OllamaError(f"{MODEL} 모델이 없어요. 로컬 AI 패널에서 모델을 받아 주세요.")
                if response.status_code != 200:
                    raise OllamaError(f"Ollama 요청에 실패했어요. 오류 코드 {response.status_code}")
                yield response
    except requests.Timeout:
        raise OllamaError("Ollama 응답이 지연되고 있어요. 잠시 뒤 다시 시도해 주세요.") from None
    except requests.ConnectionError:
        raise OllamaError("이 PC의 Ollama에 연결할 수 없어요.") from None
    except requests.RequestException:
        raise OllamaError("Ollama에 요청을 전달하지 못했어요.") from None


def _local_json(path):
    with _request("GET", path, timeout=(0.5, 1.5)) as response:
        try:
            record = response.json()
        except ValueError:
            record = None
        if not isinstance(record, dict):
            raise OllamaError("Ollama의 연결 정보를 읽지 못했어요.")
        return record


def server_available():
    try:
        return isinstance(_local_json("/api/version").get("version"), str)
    except OllamaError:
        return False


def model_available():
    models = _local_json("/api/tags").get("models")
    if not isinstance(models, list):
        raise OllamaError("Ollama의 모델 목록을 읽지 못했어요.")
    return any(isinstance(item, dict) and MODEL in (item.get("name"), item.get("model")) for item in models)


def _events(path, payload):
    with _request("POST", path, payload=payload, stream=True) as response:
        for line in response.iter_lines(chunk_size=64):
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                event = None
            if not isinstance(event, dict):
                raise OllamaError("Ollama 응답을 읽지 못했어요.")
            if event.get("error"):
                raise OllamaError("Ollama가 요청을 완료하지 못했어요.")
            yield event


def chat_fragments(messages):
    payload = {
        "model": MODEL,
        "messages": messages,
        "stream": True,
        "think": False,
        "options": {"num_ctx": 4096, "num_predict": 768},
    }
    has_answer = False
    with closing(_events("/api/chat", payload)) as stream:
        for event in stream:
            message = event.get("message")
            fragment = message.get("content") if isinstance(message, dict) else None
            if isinstance(fragment, str) and fragment:
                has_answer = has_answer or bool(fragment.strip())
                yield fragment
            if event.get("done") is True:
                if has_answer:
                    return
                raise OllamaError("Ollama에서 읽을 수 있는 답변을 받지 못했어요.")
    raise OllamaError("답변 생성 중 Ollama 연결이 끊어졌어요.")


def pull_progress():
    with closing(_events("/api/pull", {"model": MODEL, "stream": True})) as stream:
        for event in stream:
            total, completed = event.get("total"), event.get("completed")
            if isinstance(total, int) and isinstance(completed, int) and total > 0:
                yield min(1.0, max(0.0, completed / total))
            if event.get("status") == "success":
                return
    raise OllamaError("모델 다운로드를 완료하지 못했어요.")
