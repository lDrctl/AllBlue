# AllBlue

*Stock & ETF Portfolio Analytics*

AllBlue입니다. Python과 Streamlit으로 만든 주식·ETF 포트폴리오 대시보드입니다. 토스증권 계좌의 보유 종목과 주문 가능 현금을 조회하고, 원화 환산 총자산과 평가손익을 한 화면에서 확인할 수 있습니다.

## Windows에서 더블클릭 실행

1. Python 3.11 이상을 설치합니다. [Python 다운로드](https://www.python.org/downloads/windows/)
2. GitHub에서 **Code → Download ZIP**을 누르고 압축을 풉니다.
3. 압축을 푼 폴더에서 `Start-AllBlue.cmd`를 더블클릭합니다. 첫 실행에는 `.venv` 가상환경과 필요한 패키지를 준비하므로 인터넷 연결이 필요합니다.

브라우저가 자동으로 열리지 않으면 명령창에 표시된 주소에 접속합니다. 기본 주소는 `http://127.0.0.1:8501`입니다. 사용 중에는 명령창을 열어 두고, 종료할 때는 명령창에서 `Ctrl+C`를 누릅니다.

## PowerShell에서 설치 및 실행

Git으로 소스를 받아 실행하려면 PowerShell에서 다음 명령을 순서대로 입력합니다.

```powershell
git clone https://github.com/lDrctl/AllBlue.git
cd AllBlue
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address=127.0.0.1
```

## 화면 구성

| 화면 | 확인할 수 있는 내용 |
| --- | --- |
| **내 포트폴리오** | 최근 조회한 총자산, 평가손익, 주문 가능 현금, 원화·달러 종목과 현금의 비중을 확인합니다. 아래에서 시장 지수와 경제 일정, 수동 포트폴리오를 펼칠 수 있습니다. |
| **토스증권 조회** | API를 연결하고 **보유 종목 조회**를 눌러 잔고를 가져옵니다. 조회 가능한 계좌가 여러 개면 계좌를 선택합니다. |
| **종목 분석** | 토스증권에 연결한 뒤 `005930`이나 `AAPL` 같은 티커를 입력하면 일봉과 종가 기준 14일 RSI를 확인할 수 있습니다. |
| **투자 원칙** | 매수·매도 기준을 메모하고, 로컬 AI에 투자 원칙이나 저장한 포트폴리오의 비중에 대해 질문합니다. |

토스증권 연결창에는 개발자센터에서 발급받은 Client ID와 Client Secret을 입력합니다. **건너뛰기**를 선택하면 수동 포트폴리오, 해외 시장 지표, 경제 일정과 투자 원칙 메모를 먼저 사용할 수 있습니다. [토스증권 Open API](https://developers.tossinvest.com/)

## Ollama로 로컬 AI 사용

Windows에서 Ollama를 설치하고 PowerShell에서 아래 명령으로 모델을 준비합니다. [Ollama 다운로드](https://ollama.com/download/windows)

```powershell
ollama pull qwen3:4b
```

Ollama가 실행 중일 때 AllBlue의 **투자 원칙 → 로컬 AI**에 질문을 입력합니다. **저장한 투자 원칙과 보유 비중 참고**를 체크하면 AllBlue가 계산한 비중과 저장한 메모를 답변에 활용합니다. 예를 들어 “최근 조회한 포트폴리오에서 내가 정한 비중 기준을 넘긴 종목이 있어?”라고 물을 수 있습니다.

질문과 선택한 참고 자료는 같은 PC의 Ollama(`127.0.0.1:11434`)에서 처리합니다. OpenAI API 키나 크레딧 없이 사용할 수 있습니다.

## 데이터 흐름

```mermaid
flowchart LR
    Toss["토스증권 Open API"] --> Read["보유 종목 · 현금 · 환율 조회"]
    Read --> Store[("최근 잔고 · 로컬 SQLite")]
    Store --> Balance["원화 환산 · 손익 · 비중 계산"]
    Balance --> UI["Streamlit 대시보드"]
    Public["FRED · BEA · BLS"] --> Market["시장 지표 · 경제 일정"]
    Market --> UI
```

### 잔고와 수익률 기준

- **잔고 새로고침** 또는 **보유 종목 조회**를 누르면, 토스증권에서 보유 종목과 통화별 주문 가능 금액을 읽어 마지막 조회 시각을 표시합니다.
- **총자산**은 주식 평가금액과 주문 가능 현금의 합계입니다. 달러 금액을 합산할 때는 조회한 USD/KRW 중간환율을 사용합니다. 환율이나 현금 정보가 빠지면 조회 가능한 금액을 표시하고, 합계에 필요한 값은 대기 상태로 보여 줍니다.
- **평가손익**은 보유 종목의 평가손익을 합산한 값입니다. 보유 종목 표에서 원화·달러 표시를 바꿔도, 종목별 수익률은 거래 통화 기준으로 표시합니다.

### 시장 지표와 경제 일정

코스피·코스닥은 토스증권 일봉을 사용합니다. S&P 500, 나스닥, VIX, 달러/원 환율 같은 지표는 FRED의 일별 값과 기준 날짜를 표시합니다. 미국 GDP·물가·고용 발표 일정은 BEA와 BLS의 공개 일정을 한국 시간으로 바꿔 보여 줍니다. [FRED](https://fred.stlouisfed.org/) · [BEA 발표 일정](https://www.bea.gov/news/schedule) · [BLS 발표 일정](https://www.bls.gov/schedule/)

## 로컬 저장

| 저장 위치 | 내용 |
| --- | --- |
| `.allblue/portfolio.sqlite3` | 마지막으로 조회한 토스증권 보유 종목과 환율, 주문 가능 현금 |
| `.allblue/manual.sqlite3` | 화면에서 직접 입력해 저장한 보유 종목 |
| `.allblue/investment-principles.txt` | 저장한 투자 원칙 메모 |

로그인 화면에서 **이 Windows 계정에 저장**을 선택하면 인증정보를 Windows의 사용자 단위 암호화 저장소에 보관합니다. 이후 같은 Windows 계정에서 앱을 열면 다시 연결하며, **토스증권 조회 → 저장된 API 지우기**에서 저장 정보를 삭제할 수 있습니다.

## 실행 확인

1. 명령창에 표시된 주소를 브라우저에서 열고 **내 포트폴리오**가 표시되는지 확인합니다.
2. 토스증권 연결 후 **보유 종목 조회**를 눌러 종목, 수량, 조회 시각을 확인합니다. 앱을 다시 열면 **내 포트폴리오**에서 마지막 조회 결과를 볼 수 있습니다.
3. 연결을 건너뛴 경우 **내 포트폴리오 → 수동 포트폴리오**에서 종목을 한 줄 추가하고 저장해 봅니다.
