import pytest
from django.core.cache import cache

from apps.core import locks


class TestCollectionLock:
    def test_second_holder_is_refused(self):
        with locks.collection_lock() as first, locks.collection_lock() as second:
            assert (first, second) == (True, False)

        assert cache.get(locks.COLLECTION_LOCK_KEY) is None

    def test_lock_is_released_after_error(self):
        with pytest.raises(RuntimeError), locks.collection_lock():
            raise RuntimeError

        with locks.collection_lock() as acquired:
            assert acquired

    def test_refused_holder_does_not_release_the_foreign_lock(self):
        with locks.collection_lock(), locks.collection_lock():
            pass

        assert cache.get(locks.COLLECTION_LOCK_KEY) is None
