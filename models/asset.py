from pydantic import BaseModel
from typing import List, Optional


class Asset(BaseModel):
    ticker: str
    name: str
    icon_url: str
    exchange: Optional[str] = None  # ex.: "NASDAQ", "São Paulo" (só na busca)
    type: Optional[str] = None      # ex.: "Equity", "ETF", "Cryptocurrency"

class AssetRemove(BaseModel):
    ticker: str

class AssetQuote(Asset):
    price_usd: float
    direction: str  # "subindo", "caindo", "estável"
    currency: Optional[str] = None  # ISO (USD, BRL...) da moeda em que price_usd está cotado
    previous_close: Optional[float] = None
    change_percent: Optional[float] = None  # variação % vs fechamento anterior

class HistoryPoint(BaseModel):
    date: str
    close: float

class Dividend(BaseModel):
    date: str
    amount: float

class Financials(BaseModel):
    market_cap: Optional[int]
    pe_ratio: Optional[float]
    dividend_yield: Optional[float]
    target_price: Optional[float]
    recommendation: Optional[str]

class NewsItem(BaseModel):
    title: str
    link: str
    publisher: str
    summary: Optional[str] = ""
    provider_publish_time: str
    tags: List[str] = []  # resultado, proventos, fusao_aquisicao... (services/signals.py)


class Signal(BaseModel):
    key: str
    label: str


class ProfileFit(BaseModel):
    risk_level: Optional[str]  # baixo | moderado | alto | None (histórico curto)
    fits: Optional[bool]
    message: str


class Indicators(BaseModel):
    """Indicadores técnicos sobre 1 ano de fechamentos diários. Descreve o gráfico, não recomenda."""
    ticker: str
    last_close: Optional[float]
    rsi14: Optional[float]
    ma20: Optional[float]
    ma200: Optional[float]
    high20: Optional[float]
    volatility_annual_pct: Optional[float]
    max_drawdown_pct: Optional[float]
    signals: List[Signal]
    profile_fit: Optional[ProfileFit] = None