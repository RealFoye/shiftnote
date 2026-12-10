"""Memoization helper shared across platform services.

Vendored from platform-utils. Do not edit: this file is overwritten on sync.

Unlike functools.lru_cache, memoize also works when arguments are unhashable
(lists, dicts), which is how most of our services pass grids around.
"""

import functools


def memoize(fn):
    entries = []  # (args, kwargs, result)

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        for a, k, result in entries:
            if a == args and k == kwargs:
                return result
        result = fn(*args, **kwargs)
        entries.append((args, kwargs, result))
        return result

    wrapper.cache_clear = entries.clear
    return wrapper
