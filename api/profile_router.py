import asyncio
import logging
from typing import List
from sqlalchemy.orm import Session
from core.security import get_current_user
from infrastructure.database import get_db
from models.asset import Asset, AssetRemove
from models.user import User, UserWatchlist
from sqlalchemy.orm.attributes import flag_modified
from fastapi import APIRouter, Body, Depends, HTTPException, status
from api.asset_router import get_asset_service
from services.asset_service import AssetService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/profile", tags=["Profile"], dependencies=[Depends(get_current_user)])


async def validated_assets(
        assets: List[Asset] = Body(..., min_length=1),
        service: AssetService = Depends(get_asset_service),
) -> List[Asset]:
    """Rejeita (422) tickers que o provider diz DEFINITIVAMENTE não existirem.
    Falha do provider/timeout: aceita (fail open) e loga warning."""
    tickers = list({a.ticker for a in assets})
    results = await asyncio.gather(*(service.get_asset_quote(t) for t in tickers), return_exceptions=True)
    invalid = []
    for ticker, res in zip(tickers, results):
        if isinstance(res, HTTPException) and res.status_code == 404:
            invalid.append(ticker)
        elif isinstance(res, BaseException):
            logger.warning("Validação de ticker %s ignorada (provider indisponível): %s", ticker, type(res).__name__)
    if invalid:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Ticker(s) não encontrado(s): {', '.join(sorted(invalid))}",
        )
    return assets


async def profile_warnings(
        assets: List[Asset] = Depends(validated_assets),
        service: AssetService = Depends(get_asset_service),
        current_user: User = Depends(get_current_user),
) -> List[str]:
    """Avisos de ativos com risco acima do perfil do usuário. Só informa, nunca bloqueia;
    falha/timeout do provider -> sem aviso (fail open)."""
    tickers = list(dict.fromkeys(a.ticker for a in assets))

    async def check(t):
        ind = await asyncio.wait_for(service.get_indicators(t, current_user.investor_profile), timeout=8)
        return f"{t}: {ind.profile_fit.message}" if ind.profile_fit and ind.profile_fit.fits is False else None

    results = await asyncio.gather(*(check(t) for t in tickers), return_exceptions=True)
    return [r for r in results if isinstance(r, str)]


@router.post("/watchlist/add", status_code=status.HTTP_200_OK)
def add_to_watchlist(
        assets: List[Asset] = Depends(validated_assets),
        warnings: List[str] = Depends(profile_warnings),
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user)
):
    # 1. Busca a watchlist do usuário
    watchlist = db.query(UserWatchlist).filter(UserWatchlist.user_id == current_user.id).with_for_update().first()

    # Converte os objetos Pydantic para dicionários
    new_assets_dicts = [a.model_dump(exclude_none=True) for a in assets]

    # 2. Se não existir, cria uma nova com todos os ativos da lista
    if not watchlist:
        # Dica: remover duplicatas da própria lista enviada (caso o usuário mande o mesmo ticker 2x)
        unique_new_assets = {a['ticker']: a for a in new_assets_dicts}.values()

        new_watchlist = UserWatchlist(
            user_id=current_user.id,
            tickers=list(unique_new_assets)
        )
        db.add(new_watchlist)
    else:
        # 3. Se existir, mesclamos as listas evitando duplicatas
        current_tickers = watchlist.tickers or []
        existing_tickers_set = {item['ticker'] for item in current_tickers}

        added_count = 0
        for asset_dict in new_assets_dicts:
            if asset_dict['ticker'] not in existing_tickers_set:
                current_tickers.append(asset_dict)
                existing_tickers_set.add(asset_dict['ticker'])
                added_count += 1

        if added_count == 0:
            raise HTTPException(status_code=400, detail="Todos os ativos já estão na sua lista.")

        watchlist.tickers = current_tickers
        flag_modified(watchlist, "tickers")

    db.commit()
    return {"message": "Ativos processados com sucesso!", "added_count": len(new_assets_dicts),
            "warnings": warnings}


@router.post("/watchlist/remove", status_code=status.HTTP_200_OK)
def remove_from_watchlist(
        assets_to_remove: List[AssetRemove],  # Agora aceita uma lista
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user)
):
    # 1. Busca a watchlist do usuário
    watchlist = db.query(UserWatchlist).filter(UserWatchlist.user_id == current_user.id).with_for_update().first()

    if not watchlist or not watchlist.tickers:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Watchlist não encontrada ou já está vazia."
        )

    # 2. Criamos um set com os tickers que devem ser removidos (para busca rápida O(1))
    tickers_to_delete = {a.ticker for a in assets_to_remove}

    original_size = len(watchlist.tickers)

    # 3. Filtramos a lista mantendo apenas quem NÃO está nos tickers para deletar
    watchlist.tickers = [
        item for item in watchlist.tickers
        if item['ticker'] not in tickers_to_delete
    ]

    # 4. Verifica se algo foi realmente removido
    if len(watchlist.tickers) == original_size:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Nenhum dos ativos informados foi encontrado na sua lista."
        )

    # 5. Notifica o SQLAlchemy da mudança no JSONB e salva
    flag_modified(watchlist, "tickers")
    db.commit()

    return {
        "message": "Remoção processada com sucesso!",
        "removed_count": original_size - len(watchlist.tickers)
    }


@router.get("/watchlist", response_model=List[Asset], status_code=status.HTTP_200_OK)
def get_watchlists(db: Session = Depends(get_db),
                   current_user: User = Depends(get_current_user)):

    watchlist = db.query(UserWatchlist).filter(UserWatchlist.user_id == current_user.id).first()

    if not watchlist:
        return []

    return watchlist.tickers
