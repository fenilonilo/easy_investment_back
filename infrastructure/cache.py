from abc import ABC, abstractmethod
from typing import Optional
import redis.asyncio as redis
from core.config import REDIS_URL, CACHE_TTL_SECONDS


class ICacheProvider(ABC):
    @abstractmethod
    async def get(self, key: str) -> Optional[str]: pass

    @abstractmethod
    async def set(self, key: str, value: str, ttl: int): pass


class RedisCache(ICacheProvider):
    # Um pool por processo: criar o client por request abria conexão nova a cada chamada.
    _client: Optional[redis.Redis] = None

    def __init__(self):
        if RedisCache._client is None:
            RedisCache._client = redis.from_url(REDIS_URL, decode_responses=True)
        self.client = RedisCache._client

    async def get(self, key: str) -> Optional[str]:
        return await self.client.get(key)

    async def set(self, key: str, value: str, ttl: int = CACHE_TTL_SECONDS):
        await self.client.setex(key, ttl, value)