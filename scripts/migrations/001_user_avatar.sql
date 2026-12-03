-- Foto de perfil do usuário (PUT/GET/DELETE /user/me/avatar). Idempotente.
ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar bytea;
ALTER TABLE users ADD COLUMN IF NOT EXISTS avatar_mime varchar(32);
