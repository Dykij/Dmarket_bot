"""
core.py — DMarketAPIClient orchestrator.

Holds the lifecycle (init, session, close) and the request pipeline
(signing, rate limit, dry-run guard, retries). The high-level endpoint
groups (market, account, offers, targets, fees) live in sibling mixin
modules and are composed here.
"""

from __future__ import annotations

import asyncio
import time
import urllib.parse
from typing import Any

import aiohttp
import structlog
import yarl
from nacl.signing import SigningKey
from tenacity import (
    AsyncRetrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from src.api.dmarket_api_client.response_handler import (
    _ResponseMixin,
)
from src.api.dmarket_api_client.retry_policy import (  # noqa: F401
    _is_mutation,
    _parse_error_body,
    _retry_if_not_processed,
    _retry_on_transient,
)
from src.config import Config  # P1-20: centralized DRY_RUN
from src.utils.vault import vault  # noqa: F401  # backward compat re-export

from .account import _AccountMixin
from .backoff import BREAKER_GROUPS, CircuitBreaker, CircuitOpenError, CircuitState, breaker_group
from .exceptions import DMarketResponseError, SecurityViolation, drop_request_headers  # noqa: F401  (re-exported)
from .fees import _FeesMixin
from .json_codec import _dumps
from .market import _MarketMixin
from .offers import _OffersMixin
from .rate_limiter import rate_limiter
from .targets import _TargetsMixin
from .user_targets import _UserTargetsMixin

logger = structlog.get_logger("DMarketAPI")

# Preserve the original module-level vault import for backward compat


class DMarketAPIClient(_ResponseMixin, _MarketMixin,
    _AccountMixin,
    _OffersMixin,
    _TargetsMixin,
    _UserTargetsMixin,
    _FeesMixin,
):
    """DMarket Trading API v2 Client (TargetSniper Optimized Async)."""

    BASE_URL = "https://api.dmarket.com"

    def __init__(self, public_key: str, secret_key: str, base_url: str = "https://api.dmarket.com") -> None:
        self.public_key = public_key
        self.secret_key = secret_key
        self.BASE_URL = base_url
        self._vault_redacted = False
        self._session: aiohttp.ClientSession | None = None
        self._session_lock = asyncio.Lock()
        self._lock = asyncio.Lock()
        self._last_request_time = 0.0
        self._rate_limit_delay = 0.22  # 4-5 requests per second

        # v16.3: Global concurrency semaphore — max 3 simultaneous HTTP
        # requests to DMarket to stay within ~3 req/s real limit
        self._semaphore = asyncio.Semaphore(3)

        # v15.6: Adaptive rate limiting tracking
        self._429_count = 0
        self._total_requests = 0

        # v16.3: Dynamic backoff state (adaptive delays on 429)
        self._backoff_delay = 2.0   # current delay in seconds
        self._backoff_min = 2.0     # minimum delay
        self._backoff_max = 60.0    # maximum delay
        self._backoff_up = 1.8      # multiplier on 429
        self._backoff_down = 0.9    # divisor on success

        # --- PHASE 7.8: Safe Key Initialization ---
        self._signing_key = None
        is_sandbox = Config.DRY_RUN

        # v16.4: Use local variable for raw secret to prevent traceback leakage.
        # If any exception occurs during key derivation, structlog's exc_info=True
        # captures frame locals — a local variable is del'd before the frame exits,
        # so self.secret_key never holds the plaintext hex.
        self._encrypted_secret: bytes | None = None
        _raw_key = secret_key  # local ref — never stored on self
        if _raw_key and len(_raw_key) >= 64:
            # Ed25519 signing key (Python fallback)
            try:  # noqa: SIM105
                self._signing_key = SigningKey(bytes.fromhex(_raw_key[:64]))
            except Exception:
                pass

            # Encrypt using the VaultProvider's Fernet (if available)
            try:
                from src.utils.vault import vault
                if vault._fernet is not None:
                    self._encrypted_secret = vault._fernet.encrypt(_raw_key[:64].encode("utf-8"))
                else:
                    self._encrypted_secret = _raw_key[:64].encode("utf-8")
            except Exception:
                self._encrypted_secret = _raw_key[:64].encode("utf-8")

        # Clear raw key from local scope and overwrite instance attribute
        del _raw_key
        self.secret_key = "VAULT_REDACTED"
        self._vault_redacted = True

        # Python (PyNaCl) Signing Key Initialization
        try:
            if self._encrypted_secret and len(self._encrypted_secret) > 128:
                clean_secret = self._decrypt_secret()
                if clean_secret:
                    self._signing_key = SigningKey(bytes.fromhex(clean_secret))
                    self._secure_zero(clean_secret)
            if not self._signing_key and not is_sandbox:
                logger.error("DMarket Secret Key is invalid or missing in Production!")
            elif not self._signing_key:
                # No placeholder key: DMarket would answer 401 to every request signed with it
                logger.warning("DMarket secret key is missing or invalid: requests will not be signed")
        except Exception as e:
            if not is_sandbox:
                logger.error(f"Failed to initialize Ed25519 key: {e}", exc_info=True)
            else:
                logger.warning(f"Failed to initialize Ed25519 key (DRY_RUN): {e}")

        # One breaker per endpoint group: opens after 5 consecutive failures of the group for
        # about 30 s. A rejected key (401/403) counts for every group.
        self._breakers = {
            group: CircuitBreaker(
                name=f"dmarket-{group}",
                fail_threshold=5,
                base_cooldown=30.0,
                max_cooldown=300.0,
                jitter_pct=0.2,
            )
            for group in BREAKER_GROUPS
        }

    # ------------------------------------------------------------------
    # v12.9: Secure memory helpers for encrypted key storage
    # ------------------------------------------------------------------
    @staticmethod
    def _secure_zero(data: str) -> None:
        """Release reference for GC. Python strings are immutable — true
        zeroing is impossible without ctypes (and even then unreliable).
        This is a best-effort hint, NOT a security guarantee."""
        del data

    def _decrypt_secret(self) -> str | None:
        """Decrypt the stored encrypted secret. Returns hex string or None."""
        if self._encrypted_secret is None:
            return None
        try:
            from src.utils.vault import vault
            if vault._fernet is not None:
                return vault._fernet.decrypt(self._encrypted_secret).decode("utf-8")
            return self._encrypted_secret.decode("utf-8")
        except Exception as e:
            logger.error(f"[DMarketClient] Secret decryption failed: {e}")
            return None

    async def get_session(self) -> aiohttp.ClientSession:
        """Return the shared aiohttp session, creating it on first use."""
        if self._session is not None and not self._session.closed:
            return self._session
        async with self._session_lock:
            if self._session is not None and not self._session.closed:
                return self._session
            # v12.7: High-performance connection pooling with per-host limits.
            # limit=100: total concurrent connections across all hosts.
            # limit_per_host=20: prevent connection starvation to single host.
            # keepalive_timeout=60: reuse connections for 60s (reduces TLS handshake).
            # enable_cleanup_closed=True: properly close stale connections.
            connector = aiohttp.TCPConnector(
                limit=100,
                limit_per_host=20,
                ssl=True,
                keepalive_timeout=60,
                enable_cleanup_closed=True,
            )
            # v12.7: Response compression for ~60% bandwidth reduction.
            # DMarket API supports gzip/deflate responses.
            default_headers = {
                "Accept-Encoding": "gzip, deflate",
                "Accept": "application/json",
            }
            self._session = aiohttp.ClientSession(
                connector=connector,
                headers=default_headers,
                timeout=aiohttp.ClientTimeout(total=30, connect=10),
                json_serialize=_dumps,  # P0-1 FIX: use same serializer for body and signature
            )

            # v12.2: Initial clock sync with DMarket server
            from src.utils.clock_sync import clock_sync

            await clock_sync.sync_with_dmarket(self._session)
            status = clock_sync.get_status()
            if status["is_healthy"]:
                logger.info(f"🕐 ClockSync OK: offset={status['offset_seconds']}s")
            else:
                logger.warning(
                    f"🕐 ClockSync drift: offset={status['offset_seconds']}s "
                    f"(may cause 401 errors)"
                )

        return self._session

    async def close(self) -> None:
        """Close the shared aiohttp session."""
        if self._session and not self._session.closed:
            await self._session.close()

    async def _wait_for_rate_limit(self, path: str) -> None:
        """v15.6: Token bucket rate limiting per endpoint.

        Rates from EndpointRateLimiter: documented limit x margin; the margin
        starts at 0.5 and without 429s reaches 0.7 in ~10 min. RPS at 0.5 -> 0.7:
        - offers v2: 5 -> 7 (10 RPS limit)
        - customized-fees, last-sales: 3 -> 4.2 (6 RPS limit)
        - all other endpoints together: 10 -> 14 (20 RPS limit)
        """
        wait_time = await rate_limiter.acquire(path)
        if wait_time > 0.1:
            logger.debug(f"[RateLimiter] waited {wait_time:.2f}s for {path}")

    def _generate_signature(
        self, method: str, api_path: str, body: str, timestamp: str
    ) -> str:
        """API v2 Ed25519 signature scheme (PyNaCl).
        
        v12.9: Decrypts the stored encrypted key on-the-fly, signs, then
        zeros the plaintext key immediately. This prevents the raw secret
        from lingering in process memory between requests.
        """
        # v12.9: Decrypt the secret on the fly (zeroed after use)
        raw_secret = self._decrypt_secret()
        if not raw_secret:
            # P1-21: Fail immediately when secret decryption fails (removed dead guard)
            raise RuntimeError(
                "Failed to decrypt DMarket secret key. "
                "Check VAULT_ENCRYPTION_KEY and encrypted_secret. Cannot sign requests."
            )

        # Python (PyNaCl) Ed25519 signature
        if self._signing_key is not None:
            signature_prefix = f"{method.upper()}{api_path}{body}{timestamp}"  # rs2:sign-msg
            signed_message = self._signing_key.sign(signature_prefix.encode("utf-8"))
            result = signed_message.signature.hex()
            self._secure_zero(raw_secret)
            return result

        self._secure_zero(raw_secret)
        raise RuntimeError("No signing key available for Ed25519 signature")
    def _simulate_dry_run(self, method: str, path: str) -> dict | None:
        """None = send the request for real. Any dict, even an empty one, is a fake answer: nothing is sent.

        In DRY_RUN every mutating request gets one; it holds no offer ids, and for a purchase it is empty.
        """
        is_write_op = _is_mutation(method, path)
        if is_write_op and Config.DRY_RUN:
            logger.info(f"🧪 [DRY RUN] Simulating {method} to {path}")
            if (
                "batch" in path
                or "create" in path
                or "delete" in path
                or "close" in path
                or "edit" in path
            ):
                return {"status": "success", "simulated": True, "message": "Simulation Mode Active"}
            return {}
        return None
    
    async def _prepare_request_params(self, method: str, path: str, params: dict | None, body: dict | None) -> tuple[str, str, dict]:
        from src.utils.clock_sync import clock_sync
        timestamp = str(int(clock_sync.now()))

        api_path = path
        base_url_path = str(yarl.URL(f"{self.BASE_URL}{path}"))
        if params:
            query_string = urllib.parse.urlencode(params)
            api_path = f"{path}?{query_string}"
            url = f"{base_url_path}?{query_string}"
        else:
            url = base_url_path

        body_str = _dumps(body) if body else ""
        signature = self._generate_signature(method, api_path, body_str, timestamp)

        headers = {
            "X-Api-Key": self.public_key,
            "X-Sign-Date": timestamp,
            "X-Request-Sign": f"dmar ed25519 {signature}",
            "Content-Type": "application/json",
        }
        return url, body_str, headers

    # Backoff between attempts; tests replace it with tenacity.wait_none().
    RETRY_WAIT = wait_exponential(multiplier=1, min=2, max=10)

    def _retry_wait(self, retry_state: Any) -> float:
        """After HTTP 429 wait the adaptive delay set by _handle_response_error, else RETRY_WAIT."""
        exc = retry_state.outcome.exception() if retry_state.outcome else None
        if isinstance(exc, aiohttp.ClientResponseError) and exc.status == 429:
            return self._backoff_delay
        return float(self.RETRY_WAIT(retry_state))

    async def make_request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute API request with retries and Dry Run support ($0.00 Risk).

        Reads (GET, read-only POST) are retried on transient errors. Mutations
        are retried only when the server certainly did not process the request
        (HTTP 429, connection never established); see `_retry_if_not_processed`.
        Exhausted retries raise tenacity.RetryError (unchanged behaviour).
        """
        method = method.upper()
        predicate = (
            _retry_if_not_processed
            if _is_mutation(method, path)
            else _retry_on_transient
        )
        retrying = AsyncRetrying(
            stop=stop_after_attempt(3),
            wait=self._retry_wait,
            retry=retry_if_exception(predicate),
        )
        return await retrying(self._request_once, method, path, params, body)

    async def _request_once(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """One attempt: DRY-run simulation, rate limit, request slot, signing, HTTP call."""
        from src.utils.clock_sync import clock_sync

        method = method.upper()

        sim_result = self._simulate_dry_run(method, path)
        if sim_result is not None:
            return sim_result

        await self._wait_for_rate_limit(path)
        self._total_requests += 1

        session = await self.get_session()
        await clock_sync.ensure_synced()

        async with self._semaphore:
            return await self._send(session, method, path, params, body)

    async def _send(
        self,
        session: aiohttp.ClientSession,
        method: str,
        path: str,
        params: dict[str, Any] | None,
        body: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """Sign and send one request; the caller holds a request slot."""
        breaker = self._breakers[breaker_group(path)]
        if not breaker.allow_request():
            cooldown_remaining = breaker.current_cooldown - (time.time() - breaker.opened_at)
            raise CircuitOpenError(
                breaker_name=breaker.name,
                cooldown_remaining=max(0.0, cooldown_remaining),
            )
        is_probe = breaker.state == CircuitState.HALF_OPEN

        try:
            # Signed after the wait for a slot: DMarket rejects X-Sign-Date older than 2 minutes
            url, _, headers = await self._prepare_request_params(method, path, params, body)
            # A redirect is an error: aiohttp would send the key and the signature to the new address
            async with session.request(
                method, yarl.URL(url, encoded=True), headers=headers, json=body if body else None,
                allow_redirects=False,
            ) as response:
                if response.status != 200:
                    text = await response.text()
                    await self._handle_response_error(response, text, path)

                response_bytes = await response.read()
                return await self._handle_response_success(response_bytes, path)
        except (asyncio.TimeoutError, aiohttp.ClientConnectionError, aiohttp.ClientPayloadError) as e:
            breaker.record_failure(e)
            raise
        except CircuitOpenError:
            logger.warning(f"Circuit breaker OPEN for {method} {path}, re-raising")
            raise
        except aiohttp.ClientResponseError as e:
            # Those of _handle_response_error and those of aiohttp itself, such as an unreadable answer
            drop_request_headers(e)
            raise
        finally:
            if is_probe:
                breaker.release_probe()

    def circuit_breaker_status(self) -> dict[str, dict]:
        """Diagnostic snapshot of the circuit breakers, by endpoint group."""
        return {group: breaker.status() for group, breaker in self._breakers.items()}

    # ------------------------------------------------------------------
    # v15.6: Rate limiter status
    # ------------------------------------------------------------------
    def rate_limiter_status(self) -> dict:
        """Return rate limiter status for diagnostics."""
        return rate_limiter.status()
