"""Sinais puros (services/signals.py), indicadores no service e aviso de perfil na watchlist."""
import json
import math

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import profile_router
from api.asset_router import get_asset_service
from core.security import get_current_user
from infrastructure.database import get_db
from models.asset import NewsItem
from services.asset_service import AssetService
from services.signals import (annual_volatility, max_drawdown, profile_fit, rsi, tag_and_dedupe,
                              tag_text, technical_signals)


def test_tags_bilingues():
    assert tag_text("Petrobras anuncia JCP e recompra de ações") == ["proventos"]
    assert tag_text("Apple earnings beat; analysts raise price target") == ["resultado", "analistas"]
    assert set(tag_text("Copom mantém Selic; Vale conclui aquisição")) == {"fusao_aquisicao", "macro"}
    assert tag_text("Ações sobem no pregão") == []


def test_dedupe_por_link_e_titulo():
    n = lambda title, link: NewsItem(title=title, link=link, publisher="Y", provider_publish_time="")
    out = tag_and_dedupe([n("Lucro da Vale sobe", "a"), n("Lucro da Vale sobe!", "b"), n("Outra", "a")])
    assert [i.link for i in out] == ["a"] and out[0].tags == ["resultado"]


def test_rsi_extremos():
    assert rsi(list(range(1, 30))) == 100.0          # só alta
    assert rsi(list(range(30, 1, -1))) < 1           # só queda
    assert rsi([1, 2]) is None                       # curto demais


def test_volatilidade_e_drawdown():
    flat = [100.0] * 40
    assert annual_volatility(flat) == 0
    zigzag = [100 * (1.01 if i % 2 else 1) for i in range(60)]  # ±1% alternado
    assert 14 < annual_volatility(zigzag) < 18                   # ~1% * sqrt(252)
    assert math.isclose(max_drawdown([100, 120, 60, 130]), -50.0)


def test_sinais_sobrevendido_e_repique():
    closes = [100 - i for i in range(40)] + [62]  # 40 dias caindo, último dia sobe
    sig = technical_signals(closes)
    keys = {s["key"] for s in sig["signals"]}
    assert "repique_sobrevendido" in keys and sig["rsi14"] is not None


def test_sinais_rompimento():
    closes = [100.0] * 30 + [110.0]
    assert "rompimento_20d" in {s["key"] for s in technical_signals(closes)["signals"]}


def test_historico_curto_sem_sinais():
    sig = technical_signals([10.0, 11.0])
    assert sig["signals"] == [] and sig["rsi14"] is None


def test_perfil():
    assert profile_fit(15, "CONSERVATIVE")["fits"] is True
    assert profile_fit(60, "CONSERVATIVE")["fits"] is False
    assert profile_fit(35, "MODERATE")["fits"] is True
    assert profile_fit(80, "AGGRESSIVE")["fits"] is True
    assert profile_fit(None, "CONSERVATIVE")["fits"] is None


class HistCache:
    def __init__(self, closes):
        self.store = {"hist_BTC-USD_1y": json.dumps([{"date": str(i), "close": c} for i, c in enumerate(closes)])}
    async def get(self, k): return self.store.get(k)
    async def set(self, k, v, ttl=None): self.store[k] = v


async def test_service_indicadores_usa_historico_em_cache():
    swings = [100 * (1.05 if i % 2 else 0.95) for i in range(250)]  # ~80% a.a.
    ind = await AssetService(provider=None, cache=HistCache(swings)).get_indicators("BTC", "CONSERVATIVE")
    assert ind.ticker == "BTC-USD" and ind.profile_fit.fits is False and ind.ma200 is not None


def test_watchlist_add_avisa_risco_acima_do_perfil():
    class Svc:
        async def get_asset_quote(self, t): return "ok"
        async def get_indicators(self, t, profile):
            return type("I", (), {"profile_fit": type("F", (), {"fits": t != "ITUB4", "message": "m"})()})()

    class Db:
        def query(self, _): return self
        def filter(self, *_): return self
        def with_for_update(self): return self
        def first(self): return None
        def add(self, _): pass
        def commit(self): pass

    app = FastAPI()
    app.include_router(profile_router.router)
    app.dependency_overrides[get_asset_service] = lambda: Svc()
    app.dependency_overrides[get_db] = lambda: Db()
    app.dependency_overrides[get_current_user] = lambda: type("U", (), {"id": 1, "investor_profile": "CONSERVATIVE"})()
    a = lambda t: {"ticker": t, "name": t, "icon_url": ""}
    r = TestClient(app).post("/profile/watchlist/add", json=[a("BTC"), a("ITUB4")])
    assert r.status_code == 200 and r.json()["warnings"] == ["ITUB4: m"]
