"""
backend/limiter.py — Shared slowapi Limiter instance.

Import this module in endpoints that need per-route rate limiting.
The same limiter instance is attached to app.state.limiter in main.py.
"""
from slowapi import Limiter
from slowapi.util import get_remote_address

# Shared limiter instance — referenced in both main.py and API routes
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["60/minute"],
)
