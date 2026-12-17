"""Shared retry logic for ATS scrapers and LLM calls."""

import logging
import time

import httpx

logger = logging.getLogger(__name__)

_MAX_RETRIES = 3
_BACKOFF_BASE = 2  # seconds: 2, 4, 8

_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def fetch(method: str, url: str, *, retries: int = _MAX_RETRIES, **kwargs) -> httpx.Response:
    """HTTP request with exponential backoff retry on transient failures.

    Retries on: connection errors, timeouts, 429, 5xx.
    """
    kwargs.setdefault("timeout", 20)
    last_exc = None
    for attempt in range(retries):
        try:
            resp = httpx.request(method, url, **kwargs)
            if resp.status_code in _RETRYABLE_STATUS and attempt < retries - 1:
                wait = _BACKOFF_BASE * (2 ** attempt)
                logger.info("HTTP retry %d/%d (status %d), waiting %ds", attempt + 1, retries, resp.status_code, wait)
                time.sleep(wait)
                continue
            return resp
        except (httpx.ConnectError, httpx.TimeoutException, httpx.ReadTimeout) as e:
            last_exc = e
            if attempt < retries - 1:
                wait = _BACKOFF_BASE * (2 ** attempt)
                logger.info("HTTP retry %d/%d (%s), waiting %ds", attempt + 1, retries, type(e).__name__, wait)
                time.sleep(wait)
    raise last_exc


def get(url: str, **kwargs) -> httpx.Response:
    return fetch("GET", url, **kwargs)


def post(url: str, **kwargs) -> httpx.Response:
    return fetch("POST", url, **kwargs)


async def async_fetch(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    retries: int = _MAX_RETRIES,
    **kwargs,
) -> httpx.Response:
    """Async HTTP request with retry on transient failures."""
    import asyncio

    kwargs.setdefault("timeout", 20)
    last_exc = None
    for attempt in range(retries):
        try:
            resp = await client.request(method, url, **kwargs)
            if resp.status_code in _RETRYABLE_STATUS and attempt < retries - 1:
                wait = _BACKOFF_BASE * (2 ** attempt)
                await asyncio.sleep(wait)
                continue
            return resp
        except (httpx.ConnectError, httpx.TimeoutException, httpx.ReadTimeout) as e:
            last_exc = e
            if attempt < retries - 1:
                wait = _BACKOFF_BASE * (2 ** attempt)
                await asyncio.sleep(wait)
    raise last_exc


async def async_get(client: httpx.AsyncClient, url: str, **kwargs) -> httpx.Response:
    return await async_fetch(client, "GET", url, **kwargs)


async def async_post(client: httpx.AsyncClient, url: str, **kwargs) -> httpx.Response:
    return await async_fetch(client, "POST", url, **kwargs)
