from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from infrastructure.database import get_db
from models.user import User, UserCreate, UserResponse, UserUpdate
from core.security import (
    get_password_hash,
    verify_password,
    create_access_token,
    get_current_user
)

router = APIRouter(prefix="/user", tags=["User"])

@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
        user: UserCreate,
        db: Session = Depends(get_db),
        # Descomente a linha abaixo se quiser que APENAS usuários logados criem outros
        # current_user: User = Depends(get_current_user)
):
    db_user = db.query(User).filter(User.email == user.email).first()
    if db_user:
        raise HTTPException(status_code=400, detail="E-mail já registrado.")

    new_user = User(
        name=user.name,
        email=user.email,
        password_hash=get_password_hash(user.password),
        birth_date=user.birth_date,
        investor_profile=user.investor_profile
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user


@router.delete("/delete/{user_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(get_current_user)])
def delete_user(
        user_id: str,
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user)  # Exige login
):
    # Proteção: Um usuário comum só pode deletar a si mesmo?
    # Se sim, validamos se o ID do token é igual ao ID da URL
    if str(current_user.id) != user_id:
        raise HTTPException(
            status_code=403,
            detail="Você não tem permissão para deletar este usuário."
        )

    db_user = db.query(User).filter(User.id == user_id).first()
    if not db_user:
        raise HTTPException(status_code=404, detail="Usuário não encontrado.")

    db.delete(db_user)
    db.commit()
    return


@router.put("/update/{user_id}", status_code=status.HTTP_200_OK, dependencies=[Depends(get_current_user)])
def update_user(
        user_id: str,
        user_data: UserUpdate,  # Recebe o JSON com os novos dados
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user)
):
    # Proteção: Garante que o usuário só edite o próprio perfil
    if str(current_user.id) != user_id:
        raise HTTPException(
            status_code=403,
            detail="Você não tem permissão para atualizar este usuário."
        )

    # Busca o usuário no banco
    db_user = db.query(User).filter(User.id == user_id).first()
    if not db_user:
        raise HTTPException(status_code=404, detail="Usuário não encontrado.")

    update_data = user_data.dict(exclude_unset=True)
    for key, value in update_data.items():
        setattr(db_user, key, value)

    db.commit()
    db.refresh(db_user)

    return db_user


# --------------------------------------------------------------- foto de perfil

AVATAR_MAX_BYTES = 2 * 1024 * 1024


def _image_mime(data: bytes):
    """Tipo pelo conteúdo (assinatura), não pelo header/nome que o cliente manda."""
    if data.startswith(bytes.fromhex("ffd8ff")):
        return "image/jpeg"
    if data.startswith(bytes.fromhex("89504e470d0a1a0a")):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@router.put("/me/avatar", response_model=UserResponse)
async def upload_avatar(
        file: UploadFile = File(...),
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user),
):
    """Envia ou troca a foto de perfil (JPEG, PNG ou WebP, até 2 MB)."""
    data = await file.read(AVATAR_MAX_BYTES + 1)
    if len(data) > AVATAR_MAX_BYTES:
        raise HTTPException(status_code=413, detail="A foto deve ter no máximo 2 MB.")
    mime = _image_mime(data)
    if not mime:
        raise HTTPException(status_code=415, detail="Envie uma imagem JPEG, PNG ou WebP.")
    current_user.avatar, current_user.avatar_mime = data, mime
    db.add(current_user)
    db.commit()
    db.refresh(current_user)
    return current_user


@router.get("/me/avatar")
def get_avatar(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Bytes da foto do usuário logado; 404 se não tiver."""
    if not current_user.avatar_mime:
        raise HTTPException(status_code=404, detail="Sem foto de perfil.")
    return Response(content=current_user.avatar, media_type=current_user.avatar_mime,
                    headers={"Cache-Control": "private, no-cache"})


@router.delete("/me/avatar", status_code=status.HTTP_204_NO_CONTENT)
def delete_avatar(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Remove a foto de perfil (idempotente)."""
    current_user.avatar, current_user.avatar_mime = None, None
    db.add(current_user)
    db.commit()
