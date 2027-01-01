from sparkth.lib.cache import get_cache_service
from sparkth.lib.settings import get_settings
from sparkth.lib.testing import FakeRedis


def test_the_shared_cache_service_uses_an_in_memory_redis_without_asking() -> None:
    settings = get_settings()

    cache = get_cache_service(settings.REDIS_URL, settings.REDIS_KEY_TTL)

    assert isinstance(cache._redis, FakeRedis)
