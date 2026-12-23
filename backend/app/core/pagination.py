# app/core/pagination.py
import math
from typing import Tuple

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


def normalize_pagination(page: int = 1, page_size: int = DEFAULT_PAGE_SIZE) -> Tuple[int, int, int]:
    """Return (safe_page, safe_page_size, offset)."""
    p = max(1, int(page or 1))
    ps = max(1, min(MAX_PAGE_SIZE, int(page_size or DEFAULT_PAGE_SIZE)))
    return p, ps, (p - 1) * ps


def pagination_meta(total: int, page: int, page_size: int) -> dict:
    total_pages = max(1, math.ceil(total / page_size)) if page_size else 1
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": total_pages,
        "has_next": page < total_pages,
        "has_prev": page > 1,
    }
