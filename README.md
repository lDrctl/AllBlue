# AllBlue

AllBlue: Stock &amp; ETF Portfolio Analytics

새 PC에서 사용할 수 있는 AllBlue 소스 복구본입니다. 토스증권 API로 보유 종목과 주문 가능 현금을 조회하고, 원화 환산 잔고와 평가손익을 대시보드에서 볼 수 있습니다. 시장 지수와 주요 발표 일정, 일봉과 RSI, 수동 포트폴리오, 투자 원칙 메모를 포함합니다.

## Windows에서 시작

1. Python 3.11 이상을 설치하고 ZIP을 풉니다.
2. `AllBlue` 폴더의 `Start-AllBlue.cmd`를 실행합니다. 첫 실행에는 Python 패키지를 설치할 인터넷 연결이 필요합니다.
3. 앱이 열리면 토스증권 Open API Client ID와 Client Secret을 입력하거나 **건너뛰기**를 누릅니다. **이 Windows 계정에 저장**을 선택하면 같은 Windows 계정에서 다음 실행에 다시 연결합니다.

[Python 다운로드](https://www.python.org/downloads/windows/) · [토스증권 Open API](https://developers.tossinvest.com/)

기존 PC의 투자 기록과 저장된 인증정보는 해당 PC에 있습니다. 이 복구본의 새 데이터는 실행 폴더의 `.allblue`에 저장됩니다. Windows API 인증정보는 현재 Windows 사용자의 로컬 저장소에 암호화됩니다.

투자 원칙은 이 PC에 저장하는 메모입니다. 이전 ChatGPT 연결과 재무제표 화면을 사용하려면 기존 PC의 원본 소스를 확인해야 합니다.
