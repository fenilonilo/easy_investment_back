import yfinance as yf
import asyncio
import re
from datetime import datetime, timezone
import httpx
from abc import ABC, abstractmethod
from models.asset import Asset, AssetQuote, HistoryPoint, Dividend, Financials, NewsItem
from typing import List, Optional


_CRYPTO = ["BTC", "ETH", "SOL", "USDC", "USDT"]


def format_ticker(ticker: str) -> str:
    """B3 (5+ chars terminando em dígito) -> .SA; cripto conhecida -> -USD. Idempotente."""
    ticker = ticker.strip().upper()
    if len(ticker) >= 5 and ticker[-1].isdigit():
        return f"{ticker}.SA"
    elif ticker in _CRYPTO:
        return f"{ticker}-USD"
    return ticker


def favicon_url(website: Optional[str]) -> str:
    """Logo via favicon do site oficial (a Clearbit Logo API foi descontinuada)."""
    if not website:
        return ""
    domain = website.replace('https://', '').replace('http://', '').replace('www.', '').split('/')[0]
    return f"https://www.google.com/s2/favicons?domain={domain}&sz=128"


_CORP_SUFFIX = re.compile(r"[,]?\s+(S\.?A\.?|Inc\.?|Corp\.?|Corporation|Ltd\.?|plc|N\.?V\.?|AG|SE)$", re.I)


def company_query(name: str) -> str:
    """'Petróleo Brasileiro S.A. - Petrobras' -> 'Petrobras'; 'Vale S.A.' -> 'Vale'."""
    return _CORP_SUFFIX.sub("", name.split(" - ")[-1]).strip()


def search_news(ticker: str, count: int = 5) -> List[NewsItem]:
    """Notícias via Yahoo Search. Ticker da B3 raramente tem notícia própria, então
    cai para o nome da empresa. Síncrono: rodar em executor."""
    found = yf.Search(ticker, news_count=count)
    items = found.news or []
    if not items and found.quotes:
        q = found.quotes[0]
        name = company_query(q.get("longname") or q.get("shortname") or "")
        if name:
            items = yf.Search(name, news_count=count).news or []
    out = []
    for n in items[:count]:
        ts = n.get("providerPublishTime")
        out.append(NewsItem(
            title=n.get("title", ""),
            summary="",
            link=n.get("link", ""),
            publisher=n.get("publisher") or "Yahoo Finance",
            provider_publish_time=(
                datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if ts else ""
            ),
        ))
    return out


def _has_price(info) -> bool:
    return bool(info) and 'regularMarketPrice' in info


class IAssetProvider(ABC):
    @abstractmethod
    async def get_quote(self, ticker: str) -> AssetQuote: pass

    @abstractmethod
    async def get_available_assets(self, query: str) -> List[Asset]: pass

    @abstractmethod
    async def get_history(self, ticker: str, period: str, interval: str) -> List[HistoryPoint]: pass

    @abstractmethod
    async def get_dividends(self, ticker: str) -> List[Dividend]: pass

    @abstractmethod
    async def get_financials(self, ticker: str) -> Financials: pass

    @abstractmethod
    async def get_news(self, ticker: str) -> List[NewsItem]: pass


class YahooFinanceProvider(IAssetProvider):
    """
    Implementação completa utilizando yfinance e busca global do Yahoo.
    """

    def _format_ticker(self, ticker: str) -> str:
        return format_ticker(ticker)

    async def _ensure_exists(self, stock, ticker: str):
        """Resultado vazio é ambíguo (ticker inválido x sem dados): confirma pelo info."""
        loop = asyncio.get_event_loop()
        info = await loop.run_in_executor(None, lambda: stock.info)
        if not _has_price(info):
            raise ValueError(f"Ativo {ticker} não encontrado")

    async def _get_ticker_object(self, ticker: str):
        search_ticker = self._format_ticker(ticker)
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, lambda: yf.Ticker(search_ticker))

    async def get_quote(self, ticker: str) -> AssetQuote:
        stock = await self._get_ticker_object(ticker)
        loop = asyncio.get_event_loop()
        info = await loop.run_in_executor(None, lambda: stock.info)

        if not _has_price(info):
            raise ValueError(f"Ativo {ticker} não encontrado")

        price = float(info.get('regularMarketPrice') or info.get('previousClose') or 0)
        prev = info.get('regularMarketPreviousClose') or info.get('previousClose')
        # Variação do dia é contra o fechamento anterior (padrão de mercado), não contra a abertura.
        change = ((price - prev) / prev * 100) if prev else 0.0

        return AssetQuote(
            ticker=ticker.upper(),
            name=" ".join((info.get('shortName') or info.get('longName') or ticker).split()),
            icon_url=favicon_url(info.get('website')),
            price_usd=price,
            currency=info.get('currency'),
            previous_close=float(prev) if prev else None,
            change_percent=round(change, 2),
            direction="subindo" if change > 0 else "caindo" if change < 0 else "estável"
        )

    async def get_available_assets(self, query: str) -> List[Asset]:
        search_query = query if query else "P"
        url = f"https://query1.finance.yahoo.com/v1/finance/search?q={search_query}"
        headers = {'User-Agent': 'Mozilla/5.0'}

        async with httpx.AsyncClient() as client:
            try:
                response = await client.get(url, headers=headers)
                data = response.json()
                assets = []
                for item in data.get("quotes", []):
                    ticker = item.get("symbol")
                    assets.append(Asset(
                        ticker=ticker,
                        name=" ".join((item.get("shortname") or item.get("longname") or ticker).split()),
                        icon_url="",
                        exchange=item.get("exchDisp"),
                        type=item.get("typeDisp"),
                    ))
                return assets
            except Exception:
                return []

    async def get_history(self, ticker: str, period: str = "1mo", interval: str = "1d") -> List[HistoryPoint]:
        stock = await self._get_ticker_object(ticker)
        loop = asyncio.get_event_loop()
        df = await loop.run_in_executor(None, lambda: stock.history(period=period, interval=interval))
        if df.empty:
            await self._ensure_exists(stock, ticker)
        intraday = interval.endswith(("m", "h"))
        return [HistoryPoint(date=index.isoformat() if intraday else str(index.date()), close=row['Close'])
                for index, row in df.iterrows()]

    async def get_dividends(self, ticker: str) -> List[Dividend]:
        stock = await self._get_ticker_object(ticker)
        loop = asyncio.get_event_loop()
        divs = await loop.run_in_executor(None, lambda: stock.dividends)
        if divs.empty:
            await self._ensure_exists(stock, ticker)
        return [Dividend(date=str(index.date()), amount=float(value)) for index, value in divs.tail(10).items()]

    async def get_financials(self, ticker: str) -> Financials:
        stock = await self._get_ticker_object(ticker)
        loop = asyncio.get_event_loop()
        info = await loop.run_in_executor(None, lambda: stock.info)
        if not _has_price(info):
            raise ValueError(f"Ativo {ticker} não encontrado")
        return Financials(
            market_cap=info.get("marketCap"),
            pe_ratio=info.get("trailingPE"),
            dividend_yield=info.get("dividendYield"),
            target_price=info.get("targetMeanPrice"),
            recommendation=info.get("recommendationKey")
        )

    async def get_news(self, ticker: str) -> List[NewsItem]:
        stock = await self._get_ticker_object(ticker)
        loop = asyncio.get_event_loop()
        try:
            news = await loop.run_in_executor(None, lambda: stock.news)
        except Exception:
            # Yahoo derrubou o endpoint de news do Ticker (yfinance 1.2: "FINANCE IS CURRENTLY DOWN");
            # o Search segue respondendo.
            news = None

        if not news:
            fallback = await loop.run_in_executor(None, lambda: search_news(format_ticker(ticker)))
            if fallback:
                return fallback
            await self._ensure_exists(stock, ticker)
            return []

        news_list = []
        for n in news[:5]:
            # Acessamos a sub-chave 'content'
            content = n.get('content', {})

            # Extraímos os dados com segurança
            title = content.get('title', 'Sem título')
            summary = content.get('summary') or content.get('description') or ""
            link = content.get('canonicalUrl', {}).get('url', '')
            publisher = content.get('provider', {}).get('displayName', 'Yahoo Finance')
            publish_time = content.get('pubDate', '')

            news_list.append(NewsItem(
                title=title,
                summary=summary,  # Mapeando o resumo
                link=link,
                publisher=publisher,
                provider_publish_time=publish_time
            ))

        return news_list