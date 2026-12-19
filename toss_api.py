"""Read-only Toss Securities Open API client."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal, InvalidOperation
from time import time

import requests


API = "https://openapi.tossinvest.com"


class TossApiError(Exception):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Account:
    sequence: int
    label: str


@dataclass(frozen=True)
class TossHolding:
    name: str
    symbol: str
    currency: str
    quantity: Decimal
    average_price: Decimal
    last_price: Decimal
    value: Decimal
    gain: Decimal
    return_rate: Decimal
    purchase_amount: Decimal | None = None
    quoted_at: datetime | None = None
    balance_price: Decimal | None = None
    retained_quote: bool = False
    api_gain: Decimal | None = None
    api_return_rate: Decimal | None = None
    purchase_krw: Decimal | None = None
    cost_status: str = "원화 매입원가 미조회"


@dataclass(frozen=True)
class ExchangeRate:
    won_per_dollar: Decimal
    timestamp: datetime


@dataclass(frozen=True)
class BuyingPower:
    krw: Decimal | None = None
    usd: Decimal | None = None


def _request(method, path, *, token=None, account=None, params=None, data=None):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if account is not None:
        headers["X-Tossinvest-Account"] = str(account.sequence)
    try:
        response = requests.request(method, API + path, headers=headers, params=params, data=data,
                                    timeout=(4, 8), allow_redirects=False)
    except requests.RequestException:
        raise TossApiError("토스증권에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.") from None
    if response.status_code != 200:
        message = {
            400: "토스증권에서 요청을 받지 못했어요. 입력 내용을 확인해 주세요.",
            401: "토스증권 인증에 실패했어요. API 키나 연결 상태를 확인해 주세요.",
            403: "토스증권 접근이 제한됐어요. 등록 IP와 API 권한을 확인해 주세요.",
            429: "토스증권 API 요청이 많아요. 잠시 뒤 다시 시도해 주세요.",
        }.get(response.status_code, "토스증권 API 응답에 문제가 있어요.")
        raise TossApiError(message, response.status_code)
    try:
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError
        return result
    except ValueError:
        raise TossApiError("토스증권 응답 형식을 읽지 못했어요.") from None


def issue_token(client_id, client_secret):
    start = time()
    payload = _request("POST", "/oauth2/token",
                       data={"grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret})
    token, ttl = payload.get("access_token"), payload.get("expires_in")
    if not isinstance(token, str) or not token or type(ttl) is not int or ttl <= 0:
        raise TossApiError("토스증권 토큰 정보를 읽지 못했어요.")
    return token, start + ttl


def fetch_accounts(token):
    try:
        rows = _request("GET", "/api/v1/accounts", token=token)["result"]
        if not isinstance(rows, list):
            raise TypeError
        accounts = []
        for number, row in enumerate(rows, 1):
            sequence = row["accountSeq"]
            if type(sequence) is not int:
                raise TypeError
            accounts.append(Account(sequence, f"종합매매 계좌 {number}"))
        if accounts:
            return accounts
    except (TypeError, KeyError):
        raise TossApiError("토스증권 계좌 목록을 읽지 못했어요.") from None
    raise TossApiError("조회 가능한 종합매매 계좌가 없어요.")


def amount(value):
    number = Decimal(str(value))
    if not number.is_finite():
        raise ValueError("Invalid amount")
    return number


def fetch_holdings(token, account):
    try:
        rows = _request("GET", "/api/v1/holdings", token=token, account=account)["result"]["items"]
        if not isinstance(rows, list):
            raise TypeError
        holdings = []
        for row in rows:
            value = row["marketValue"]
            profit = row["profitLoss"]
            if not isinstance(value, dict):
                raise TypeError
            purchase = value.get("purchaseAmount")
            holdings.append(TossHolding(
                name=row["name"],
                symbol=row["symbol"],
                currency=row["currency"],
                quantity=amount(row["quantity"]),
                average_price=amount(row["averagePurchasePrice"]),
                last_price=amount(row["lastPrice"]),
                value=amount(value["amount"]),
                gain=amount(profit["amount"]),
                return_rate=amount(profit["rate"]),
                api_gain=amount(profit["amount"]),
                api_return_rate=amount(profit["rate"]),
                purchase_amount=amount(purchase) if purchase is not None else None,
            ))
        return holdings
    except (TypeError, ValueError, KeyError, InvalidOperation):
        raise TossApiError("토스증권 보유 종목을 읽지 못했어요.") from None


def _price_batch(token, symbols):
    try:
        rows = _request("GET", "/api/v1/prices", token=token, params={"symbols": ",".join(symbols)})["result"]
    except (TossApiError, KeyError):
        return {}
    if not isinstance(rows, list):
        return {}

    quotes = {}
    for row in rows:
        try:
            price = amount(row["lastPrice"])
            stamp = datetime.fromisoformat(row["timestamp"])
            symbol, currency = row["symbol"], row["currency"]
        except (TypeError, ValueError, KeyError, InvalidOperation):
            continue
        if symbol not in symbols or currency not in ("KRW", "USD") or stamp.utcoffset() is None or price <= 0:
            continue
        key = symbol, currency
        existing = quotes.get(key)
        if existing is None or stamp > existing[1]:
            quotes[key] = (price, stamp)
    return quotes


def refresh_holding_prices(
    token: str, holdings: list[TossHolding], previous: Sequence[TossHolding] = (),
) -> list[TossHolding]:
    """Value positions at the applied quote, retaining the original API profit/loss."""
    symbols = list(dict.fromkeys(item.symbol for item in holdings))
    quotes = {}
    for start in range(0, len(symbols), 200):
        quotes.update(_price_batch(token, symbols[start:start + 200]))

    previous_quotes = {(item.symbol, item.currency): item for item in previous if item.quoted_at is not None}
    refreshed = []
    for item in holdings:
        key = item.symbol, item.currency
        item = replace(item, balance_price=item.last_price)
        quote = quotes.get(key)
        if quote is None:
            refreshed.append(item)
            continue
        price, stamp = quote
        earlier = previous_quotes.get(key)
        if earlier is not None and stamp < earlier.quoted_at:
            price, stamp = earlier.last_price, earlier.quoted_at
            item = replace(item, retained_quote=True)
        cost = item.purchase_amount
        if cost is None:
            cost = item.quantity * item.average_price
        value = item.quantity * price
        gain = value - cost
        rate = gain / cost if cost > 0 else Decimal(0)
        refreshed.append(replace(item, last_price=price, quoted_at=stamp,
                                 value=value, gain=gain, return_rate=rate))
    return refreshed


def fetch_purchase_costs(token, account, holdings):
    """Recover verified buy-only KRW costs without substituting today's FX rate."""
    if not any(item.currency == "USD" for item in holdings):
        return holdings
    transactions = []
    params = {"transactionTypes": "BUY,SELL,SECURITIES_TRANSFER_IN,SECURITIES_TRANSFER_OUT", "limit": 100}
    seen_cursors = set()
    try:
        while True:
            page = _request("GET", "/api/v1/transactions", token=token, account=account, params=params)["result"]
            if not isinstance(page["transactions"], list) or type(page["hasNext"]) is not bool:
                raise ValueError
            transactions.extend(page["transactions"])
            if not page["hasNext"]:
                break
            cursor = page["nextCursor"]
            if not isinstance(cursor, str) or not cursor or cursor in seen_cursors:
                raise ValueError
            seen_cursors.add(cursor)
            params = {**params, "cursor": cursor}
    except TossApiError as error:
        status = f" (HTTP {error.status})" if error.status else ""
        reason = f"거래내역 조회 실패{status} · {error}"
        return [replace(item, purchase_krw=None, cost_status=reason)
                if item.currency == "USD" else item for item in holdings]
    except (KeyError, TypeError, ValueError):
        return [replace(item, purchase_krw=None, cost_status="거래내역 응답 형식 불일치 · 원화 원가 미확인")
                if item.currency == "USD" else item for item in holdings]

    by_symbol = {}
    for row in transactions:
        if isinstance(row, dict) and row.get("currency") == "USD" and row.get("assetClass") == "STOCK":
            by_symbol.setdefault(row.get("symbol"), []).append(row)
    result = []
    for item in holdings:
        if item.currency != "USD":
            result.append(item)
            continue
        rows = by_symbol.get(item.symbol, [])
        reason = "매수내역 부족 · 원화 손익 확인 불가"
        cost_krw = None
        try:
            quantity = Decimal(0)
            cost_usd = Decimal(0)
            total_krw = Decimal(0)
            for row in rows:
                if row.get("transactionType") != "BUY" or row.get("isCancellation") is not False:
                    reason = "매도·입출고·취소 내역의 원가 확인 필요"
                    raise ValueError
                if row.get("settled") is not True:
                    reason = "미결제 거래 · 원화 매입원가 확정 대기"
                    raise ValueError
                reason = "거래 환율·매수금액 누락 · 원화 손익 확인 불가"
                rate = amount(row["exchangeRate"])
                value = amount(row["amount"])
                count = amount(row["quantity"])
                if rate <= 0 or value < 0 or count <= 0:
                    raise ValueError
                quantity += count
                cost_usd += value
                total_krw += value * rate
            reason = "매수내역과 보유 수량·원가 불일치"
            expected = item.purchase_amount
            if expected is None:
                expected = item.quantity * item.average_price
            if not rows or quantity != item.quantity or abs(cost_usd - expected) > Decimal("0.01"):
                raise ValueError
            cost_krw = total_krw
            reason = "결제 완료 매수내역의 금액·환율로 확인 · 비용 공제 전"
        except (KeyError, TypeError, ValueError, InvalidOperation):
            pass
        result.append(replace(item, purchase_krw=cost_krw, cost_status=reason))
    return result


def fetch_exchange_rate(token):
    try:
        row = _request("GET", "/api/v1/exchange-rate", token=token,
                       params={"baseCurrency": "USD", "quoteCurrency": "KRW"})["result"]
        rate = amount(row["midRate"])
        stamp = datetime.fromisoformat(row["validFrom"])
        if row["baseCurrency"] == "USD" and row["quoteCurrency"] == "KRW" and rate > 0 and stamp.utcoffset() is not None:
            return ExchangeRate(rate, stamp)
    except (TossApiError, TypeError, ValueError, KeyError, InvalidOperation):
        pass
    return None


def fetch_buying_power(token, account):
    totals = []
    for currency in ("KRW", "USD"):
        value = None
        try:
            row = _request("GET", "/api/v1/buying-power", token=token, account=account,
                           params={"currency": currency})["result"]
            if row["currency"] == currency:
                value = amount(row["cashBuyingPower"])
        except (TossApiError, TypeError, ValueError, KeyError, InvalidOperation):
            pass
        totals.append(value)
    return BuyingPower(*totals)


def stock_candles(token, symbol):
    try:
        result = _request("GET", "/api/v1/candles", token=token,
                          params={"symbol": symbol, "interval": "1d", "count": 90, "adjusted": "true"})
        records = {}
        for row in result["result"]["candles"]:
            day = datetime.fromisoformat(row["timestamp"]).date()
            records[day] = {
                "날짜": day, "시가": float(amount(row["openPrice"])), "고가": float(amount(row["highPrice"])),
                "저가": float(amount(row["lowPrice"])), "종가": float(amount(row["closePrice"])),
            }
        return [records[day] for day in sorted(records)]
    except (TypeError, ValueError, KeyError, InvalidOperation):
        raise TossApiError("일봉 가격 정보를 읽지 못했어요.") from None
