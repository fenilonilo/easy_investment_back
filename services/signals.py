"""Sinais puros sobre dados que a API já tem: tags de notícia, indicadores
técnicos e adequação ao perfil do investidor.

Adaptado do day-trader-skill (MIT, Jake Schincariol,
https://github.com/Jakeschincariol/day-trader-skill): `KEYWORDS`/`tag`/`dedupe`
de trader-news/news.py e `rsi`/`find_setups` de trader-scanner/scan.py.
Sem I/O: tudo aqui é testável offline.
"""

import math
import re
from typing import Dict, List, Optional, Sequence

# ---------------------------------------------------------------- notícias

# Regex bilíngue (o Yahoo devolve manchetes em inglês; B3 às vezes em português).
NEWS_TAGS = [
    ("resultado", r"\bearnings\b|\bresults\b|\bEPS\b|\bguidance\b|\bforecast\b|\bbalan[çc]o\b|"
                  r"\bresultados?\b|\blucro\b|\bpreju[ií]zo\b|\breceita\b|\btrimestre\b"),
    ("analistas", r"\bupgrade[sd]?\b|\bdowngrade[sd]?\b|price target|\boutperform\b|\bunderperform\b|"
                  r"pre[çc]o[- ]alvo|\brecomenda[çc][ãa]o\b|\brebaix|\beleva[mr]? recomenda"),
    ("juridico", r"\blawsuit\b|\bsued\b|\bprobe\b|\binvestigation\b|\bSEC charges\b|\bantitrust\b|"
                 r"\bcourt\b|\bprocesso\b|\binvestiga[çc][ãa]o\b|\bCVM\b|\bCADE\b|\bjustiça\b"),
    ("fusao_aquisicao", r"\bacqui(?:re|res|red|sition)\b|\bmerger\b|\bbuyout\b|\btakeover\b|"
                        r"\baquisi[çc][ãa]o\b|\bfus[ãa]o\b|\bincorpora[çc][ãa]o\b|\bcompra d[ae]\b"),
    ("proventos", r"\bdividends?\b|\bbuyback\b|\brepurchase\b|\bstock split\b|\boffering\b|"
                  r"\bdividendos?\b|\bJCP\b|juros sobre (?:o )?capital|\bproventos?\b|\brecompra\b|"
                  r"\bdesdobramento\b|\bbonifica[çc][ãa]o\b|\bfollow[- ]on\b"),
    ("gestao", r"\bCEO\b|\bCFO\b|\bresign|\bsteps down\b|\bappoint|\bpresidente\b|\bdiretor\b|\brenuncia"),
    ("risco", r"\brecall\b|\bbankrupt|\bdefault\b|\bdelist|\bhack|\bbreach\b|\boutage\b|"
              r"recupera[çc][ãa]o judicial|\bfal[êe]ncia\b|\bcalote\b"),
    ("regulatorio", r"\bFDA\b|\bapproval\b|\bapproves\b|\bFTC\b|\bDOJ\b|\bANEEL\b|\bANP\b|\bANATEL\b|"
                    r"\bBACEN\b|\bBanco Central\b|\bregula[çc][ãa]o\b"),
    ("macro", r"\bFed\b|\bFOMC\b|\bCPI\b|\binflation\b|\bjobs report\b|\bpayrolls\b|\btariffs?\b|"
              r"\bSelic\b|\bCopom\b|\bIPCA\b|\binfla[çc][ãa]o\b|\bjuros\b|\bc[âa]mbio\b|\bd[óo]lar\b"),
]
_NEWS_RX = [(label, re.compile(rx, re.I)) for label, rx in NEWS_TAGS]


def tag_text(text: str) -> List[str]:
    """Rótulos do que a manchete trata (pode ser vazio)."""
    return [label for label, rx in _NEWS_RX if rx.search(text or "")]


def _norm_title(title: str) -> str:
    return re.sub(r"\W+", " ", (title or "").lower()).strip()


def tag_and_dedupe(items: Sequence) -> list:
    """Uma notícia por história (mesmo link ou mesmo título) e `tags` preenchidas.
    Aceita objetos com atributos title/summary/link/tags (NewsItem)."""
    seen, out = set(), []
    for it in items:
        keys = {k for k in (it.link, _norm_title(it.title)) if k}
        if keys & seen:
            continue
        seen |= keys
        it.tags = tag_text(f"{it.title} {it.summary or ''}")
        out.append(it)
    return out


# ---------------------------------------------------------------- indicadores

def rsi(closes: Sequence[float], n: int = 14) -> Optional[float]:
    """RSI de Wilder sobre fechamentos (mais antigo primeiro)."""
    if len(closes) < n + 1:
        return None
    g = [max(0.0, closes[i] - closes[i - 1]) for i in range(1, len(closes))]
    lo = [max(0.0, closes[i - 1] - closes[i]) for i in range(1, len(closes))]
    ag, al = sum(g[:n]) / n, sum(lo[:n]) / n
    for i in range(n, len(g)):
        ag = (ag * (n - 1) + g[i]) / n
        al = (al * (n - 1) + lo[i]) / n
    return 100 - 100 / (1 + ag / al) if al else 100.0


def annual_volatility(closes: Sequence[float], per_year: int = 252) -> Optional[float]:
    """Desvio-padrão dos retornos log diários anualizado, em %.
    per_year: pregões por ano (252 em bolsa, ~365 em cripto)."""
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))
            if closes[i - 1] > 0 and closes[i] > 0]
    if len(rets) < 20:
        return None
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return math.sqrt(var) * math.sqrt(per_year) * 100


def max_drawdown(closes: Sequence[float]) -> Optional[float]:
    """Maior queda de um topo até um fundo posterior, em % (número negativo)."""
    if len(closes) < 2:
        return None
    peak, worst = closes[0], 0.0
    for c in closes:
        peak = max(peak, c)
        if peak > 0:
            worst = min(worst, c / peak - 1)
    return worst * 100


SIGNAL_LABELS = {
    "rompimento_20d": "Fechou acima da máxima dos últimos 20 pregões",
    "recuperou_mm20": "Voltou a fechar acima da média de 20 dias",
    "sobrevendido": "RSI abaixo de 30 (sobrevendido)",
    "repique_sobrevendido": "Estava sobrevendido e fechou em alta",
    "sobrecomprado": "RSI acima de 70 (sobrecomprado)",
    "abaixo_mm200": "Abaixo da média de 200 dias (tendência longa de baixa)",
}


def technical_signals(closes: Sequence[float], per_year: int = 252) -> Dict:
    """Fechamentos diários (mais antigo primeiro, >= 30) -> números e sinais.
    Sinal descreve o gráfico; não é recomendação de compra ou venda."""
    c = list(closes)
    out = {"last_close": c[-1] if c else None, "rsi14": None, "ma20": None, "ma200": None,
           "high20": None, "volatility_annual_pct": annual_volatility(c, per_year),
           "max_drawdown_pct": max_drawdown(c), "signals": []}
    if len(c) < 30:
        return out
    last = c[-1]
    hi20 = max(c[-21:-1])
    ma20 = sum(c[-20:]) / 20.0
    ma20_prev = sum(c[-21:-1]) / 20.0
    r, r_prev = rsi(c), rsi(c[:-1])
    ma200 = sum(c[-200:]) / 200.0 if len(c) >= 200 else None
    keys = []
    if last > hi20:
        keys.append("rompimento_20d")
    if c[-2] < ma20_prev and last > ma20:
        keys.append("recuperou_mm20")
    if r is not None and r < 30:
        keys.append("sobrevendido")
    if r_prev is not None and r_prev < 30 and last > c[-2]:
        keys.append("repique_sobrevendido")
    if r is not None and r > 70:
        keys.append("sobrecomprado")
    if ma200 is not None and last < ma200:
        keys.append("abaixo_mm200")
    out.update(rsi14=r, ma20=ma20, ma200=ma200, high20=hi20,
               signals=[{"key": k, "label": SIGNAL_LABELS[k]} for k in keys])
    return out


# ---------------------------------------------------------------- perfil

# Volatilidade anual (%) -> nível de risco. Limites de mercado comuns:
# renda fixa/ETF amplo < 25%, ação média 25–45%, small caps/cripto > 45%.
RISK_LEVELS = ((25.0, "baixo"), (45.0, "moderado"))
ACCEPTS = {
    "CONSERVATIVE": {"baixo"},
    "MODERATE": {"baixo", "moderado"},
    "AGGRESSIVE": {"baixo", "moderado", "alto"},
}
PROFILE_PT = {"CONSERVATIVE": "conservador", "MODERATE": "moderado", "AGGRESSIVE": "arrojado"}


def risk_level(vol_pct: Optional[float]) -> Optional[str]:
    if vol_pct is None:
        return None
    for limit, label in RISK_LEVELS:
        if vol_pct <= limit:
            return label
    return "alto"


def profile_fit(vol_pct: Optional[float], profile: str) -> Dict:
    """Ativo combina com o perfil? Sem histórico suficiente -> fits=None (sem opinião)."""
    level = risk_level(vol_pct)
    if level is None:
        return {"risk_level": None, "fits": None,
                "message": "Histórico insuficiente para medir o risco deste ativo."}
    fits = level in ACCEPTS.get(profile, ACCEPTS["AGGRESSIVE"])
    perfil = PROFILE_PT.get(profile, profile.lower())
    msg = (f"Risco {level} (volatilidade de {vol_pct:.0f}% ao ano): compatível com o perfil {perfil}."
           if fits else
           f"Risco {level} (volatilidade de {vol_pct:.0f}% ao ano): acima do indicado para o perfil "
           f"{perfil}. Considere uma fatia pequena da carteira.")
    return {"risk_level": level, "fits": fits, "message": msg}
