import json
from fastapi import APIRouter, Depends, Query
from typing import List, Literal, Optional
from models.asset import AssetQuote, HistoryPoint, Dividend, Financials, NewsItem, Asset, Indicators
from models.user import User
from core.security import get_current_user
from services.asset_service import AssetService
from infrastructure.cache import RedisCache
from infrastructure.providers import YahooFinanceProvider

Period = Literal["1d", "5d", "1mo", "3mo", "6mo", "1y", "2y", "5y", "10y", "ytd", "max"]

router = APIRouter(prefix="/assets", tags=["Assets"], dependencies=[Depends(get_current_user)])

# Injeção de dependência local para o router
def get_asset_service():
    return AssetService(provider=YahooFinanceProvider(), cache=RedisCache())

@router.get("", response_model=List[Asset])
async def list_assets(
    search: Optional[str] = None,
    service: AssetService = Depends(get_asset_service),
):
    """
    Retorna a lista de ativos. Se 'search' for enviado, busca na base global do Yahoo.
    """
    return await service.search_assets(search)

@router.get("/quotes", response_model=List[AssetQuote])
async def get_quotes(
    tickers: str = Query(..., description="Tickers separados por vírgula (máx. 50)"),
    service: AssetService = Depends(get_asset_service),
):
    """Cotações em lote (paralelo). Ativos indisponíveis ficam fora da resposta."""
    lista = [t for t in tickers.split(",") if t.strip()][:50]
    return await service.get_quotes(lista)

@router.get("/{ticker}", response_model=AssetQuote)
async def get_asset(
    ticker: str,
    service: AssetService = Depends(get_asset_service),
):
    """Retorna os detalhes em tempo real de um ativo."""
    return await service.get_asset_quote(ticker)

@router.get("/{ticker}/history", response_model=List[HistoryPoint])
async def get_asset_history(ticker: str, period: Period = "1mo", service: AssetService = Depends(get_asset_service)):
    data = await service.get_history(ticker, period)
    return json.loads(data)

@router.get("/{ticker}/financials", response_model=Financials)
async def get_asset_financials(ticker: str, service: AssetService = Depends(get_asset_service)):
    data = await service.get_financial_summary(ticker)
    return Financials.parse_raw(data)

@router.get("/{ticker}/dividends", response_model=List[Dividend])
async def get_asset_dividends(ticker: str, service: AssetService = Depends(get_asset_service)):
    data = await service.get_dividends(ticker)
    return json.loads(data)

@router.get("/{ticker}/news", response_model=List[NewsItem])
async def get_asset_news(ticker: str, service: AssetService = Depends(get_asset_service)):
    data = await service.get_news(ticker)
    return json.loads(data)

@router.get("/{ticker}/indicators", response_model=Indicators)
async def get_asset_indicators(
    ticker: str,
    service: AssetService = Depends(get_asset_service),
    current_user: User = Depends(get_current_user),
):
    """RSI(14), médias de 20/200 dias, volatilidade anual, maior queda e sinais do gráfico (1 ano),
    mais a adequação do risco ao perfil do usuário logado. Não é recomendação de investimento."""
    return await service.get_indicators(ticker, current_user.investor_profile)
