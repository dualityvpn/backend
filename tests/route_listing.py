"""Paths of an application's routes, whatever the framework version nests them in."""
from collections.abc import Iterable, Iterator


def route_paths(routes: Iterable) -> Iterator[str]:
    """Every route path under ``routes``.

    Starlette 1.x keeps an included router as one entry with no path of its own; its routes
    carry their full paths (the routers here set their prefix themselves).
    """
    for route in routes:
        path = getattr(route, "path", None)
        if path is not None:
            yield path
            continue
        nested = getattr(route, "original_router", None)
        if nested is not None:
            yield from route_paths(nested.routes)
