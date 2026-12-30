"""Route-table inventory collector (main.py split PR1 guardrail).

Single source for "what routes does the Hub expose", used by
tests/test_main_route_inventory.py (snapshot freeze) and
scripts/route_inventory.py (snapshot regeneration). Not imported by
app.main at runtime; importing this module alone does not build the app.

FastAPI >= 0.163 keeps included routers lazy: app.routes holds
_IncludedRouter wrappers instead of the flattened APIRoutes, so the
walk recurses into original_router.routes applying the include
prefix. Older FastAPI flattened on include; the plain branch covers
that shape too.
"""


def _walk(routes, prefix=""):
    for route in routes:
        if type(route).__name__ == "_IncludedRouter":
            ctx = route.include_context
            yield from _walk(route.original_router.routes,
                             prefix + (ctx.prefix or ""))
        elif hasattr(route, "path"):
            methods = getattr(route, "methods", None)
            endpoint = getattr(route, "endpoint", None)
            module = getattr(endpoint, "__module__", "?")
            if methods:
                for method in sorted(methods):
                    if method not in ("HEAD", "OPTIONS"):
                        yield (method, prefix + route.path, module)
            else:
                yield ("WEBSOCKET", prefix + route.path, module)


def collect_routes(app):
    """All (method, path, endpoint_module) rows, HEAD/OPTIONS excluded."""
    return list(_walk(app.routes))


def route_keys(app):
    """Sorted "METHOD /path" strings: the snapshot format."""
    return sorted(f"{method} {path}"
                  for method, path, _module in collect_routes(app))
