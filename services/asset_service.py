import json
import asyncio
import logging
from fastapi import HTTPException
from typing import List, Optional
from models.asset import Asset, AssetQuote, Indicators
from core.config import CACHE_TTL_SECONDS
from infrastructure.cache import ICacheProvider
from infrastructure.providers import IAssetProvider, format_ticker
from services.signals import profile_fit, tag_and_dedupe, technical_signals

logger = logging.getLogger(__name__)

STALE_PREFIX = "stale:"
STALE_TTL = 7 * 86400  # cópia velha serve de resposta instantânea e de fallback
# ponytail: dedupe de revalidação por processo; com várias réplicas, usar SET NX no Redis.
_refreshing: set = set()

PROVIDER_DOWN ="Provedor de dados de mercado indisponível. Tente novamente em instantes."


class AssetService:
    def __init__(self, provider: IAssetProvider, cache: ICacheProvider):
        self.provider = provider
        self.cache = cache

    async def _fetch(self, what: str, ticker: str, fetch_func):
        """Ticker inexistente -> 404; qualquer falha do provedor externo -> 503 (nunca 500)."""
        try:
            return await fetch_func()
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except HTTPException:
            raise
        except Exception as e:  # yfinance/Yahoo fora do ar, rate limit, timeout...
            logger.warning("Provedor falhou em %s(%s): %s: %s", what, ticker, type(e).__name__, e)
            raise HTTPException(status_code=503, detail=PROVIDER_DOWN)

    async def get_asset_quote(self, ticker: str) -> AssetQuote:
        ticker_upper = format_ticker(ticker)
        cache_key = f"quote_{ticker_upper}"

        # Um único .info no provider já traz preço, variação, nome e site (logo).
        data = await self._get_with_cache(
            cache_key, CACHE_TTL_SECONDS,
            lambda: self.provider.get_quote(ticker_upper), ticker_upper
        )
        return AssetQuote.model_validate_json(data)

    async def get_quotes(self, tickers: List[str]) -> List[AssetQuote]:
        """Lote em paralelo; ativos que falharem ficam de fora (o cliente marca como indisponível)."""
        unique = list(dict.fromkeys(format_ticker(t) for t in tickers if t.strip()))
        results = await asyncio.gather(*(self.get_asset_quote(t) for t in unique), return_exceptions=True)
        return [r for r in results if isinstance(r, AssetQuote)]

    async def search_assets(self, query: Optional[str]) -> List[Asset]:
        cache_key = f"search_{(query or 'default').strip().lower()}"

        cached = await self.cache.get(cache_key)
        if cached:
            return [Asset(**i) for i in json.loads(cached)]

        # Só a busca global do Yahoo (~300 ms). Buscar logo via .info por resultado
        # custava ~1,5 s por item; o app mostra avatar com a inicial no lugar.
        assets = await self.provider.get_available_assets(query)
        if assets:
            await self.cache.set(cache_key, json.dumps([a.model_dump() for a in assets]), ttl=3600)
        return assets

    async def _get_with_cache(self, key: str, ttl: int, fetch_func, ticker: str = ""):
        """Stale-while-revalidate: cópia fresca (ttl) -> serve; só cópia velha (STALE_TTL)
        -> serve na hora e atualiza em background; nada -> busca e espera.
        Provedor fora do ar com cópia velha disponível -> serve a velha em vez de 503."""
        fresh = await self.cache.get(key)
        if fresh:
            return fresh

        stale = await self.cache.get(STALE_PREFIX + key)
        if stale:
            if key not in _refreshing:
                _refreshing.add(key)
                asyncio.create_task(self._refresh_quietly(key, ttl, fetch_func, ticker))
            return stale

        return await self._refresh(key, ttl, fetch_func, ticker)

    async def _refresh(self, key: str, ttl: int, fetch_func, ticker: str) -> str:
        data = await self._fetch(key.split("_")[0], ticker, fetch_func)
        json_data = json.dumps([i.model_dump() for i in data]) if isinstance(data, list) else data.model_dump_json()
        await self.cache.set(key, json_data, ttl=ttl)
        await self.cache.set(STALE_PREFIX + key, json_data, ttl=STALE_TTL)
        return json_data

    async def _refresh_quietly(self, key: str, ttl: int, fetch_func, ticker: str):
        try:
            await self._refresh(key, ttl, fetch_func, ticker)
        except Exception as e:  # já servimos a cópia velha; só registra
            logger.info("Revalidação de %s falhou: %s", key, getattr(e, "detail", e))
        finally:
            _refreshing.discard(key)

    async def get_history(self, ticker: str, period: str):
        ticker = format_ticker(ticker)
        # 1d -> candles de 5m (senão o gráfico tem 1 ponto); cache curto no intraday
        interval, ttl = ("5m", 60) if period == "1d" else ("1d", 3600)
        return await self._get_with_cache(
            f"hist_{ticker}_{period}", ttl,
            lambda: self.provider.get_history(ticker, period, interval), ticker
        )

    async def get_financial_summary(self, ticker: str):
        ticker = format_ticker(ticker)
        return await self._get_with_cache(
            f"fin_{ticker}", 86400,  # balanços mudam pouco
            lambda: self.provider.get_financials(ticker), ticker
        )

    async def get_dividends(self, ticker: str):
        ticker = format_ticker(ticker)
        return await self._get_with_cache(
            f"div_{ticker}", 86400,
            lambda: self.provider.get_dividends(ticker), ticker
        )

    async def get_news(self, ticker: str):
        ticker = format_ticker(ticker)

        async def fetch():
            return tag_and_dedupe(await self.provider.get_news(ticker))

        return await self._get_with_cache(f"news_{ticker}", 1800, fetch, ticker)

    async def get_indicators(self, ticker: str, investor_profile: Optional[str] = None) -> Indicators:
        """RSI, médias, volatilidade e sinais sobre 1 ano de fechamentos (reusa o cache do histórico)."""
        closes = [p["close"] for p in json.loads(await self.get_history(ticker, "1y"))
                  if p.get("close") is not None]
        # 1 ano de candles diários: ~252 em bolsa, ~365 em cripto -> anualiza pelo que o ativo tem.
        data = technical_signals(closes, per_year=max(252, len(closes)))
        fit = profile_fit(data["volatility_annual_pct"], investor_profile) if investor_profile else None
        return Indicators(ticker=format_ticker(ticker), profile_fit=fit, **data)
