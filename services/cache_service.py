# Manages cached application data.
import json
import os

from config import CACHE_FILE


# Handles cache load.
def cache_load() -> dict:
    if not os.path.exists(CACHE_FILE):
        return {}
    try:
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


# Handles cache save.
def cache_save(cache_data: dict) -> None:
    with open(CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache_data, f, indent=2)


# Handles get cached.
def get_cached(key: str):
    cache = cache_load()
    return cache.get(key)


# Handles set cached.
def set_cached(key: str, data) -> None:
    cache = cache_load()
    cache[key] = data
    cache_save(cache)
