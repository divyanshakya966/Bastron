"""
HTTP Client - Robust HTTP client with caching, retries, and rate limiting.

Provides a unified interface for making external API calls with:
- Automatic retries with exponential backoff
- In-memory and disk caching
- Per-host rate limiting
- Request/response logging
- Timeout handling
"""

import hashlib
import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

LOG = logging.getLogger("bastron.http_client")


@dataclass
class CacheEntry:
    """A single cache entry with metadata."""

    data: Any
    timestamp: float
    etag: str | None = None
    expires_at: float | None = None


@dataclass
class RateLimitBucket:
    """Token bucket for rate limiting."""

    tokens: float
    last_refill: float
    capacity: int
    refill_rate: float  # tokens per second


class HTTPClient:
    """Robust HTTP client with caching, retries, and rate limiting."""

    def __init__(
        self,
        cache_dir: Path | None = None,
        default_timeout: int = 30,
        max_retries: int = 3,
        backoff_factor: float = 0.5,
        enable_disk_cache: bool = True,
        enable_memory_cache: bool = True,
        default_rate_limit: float = 10.0,  # requests per second
        user_agent: str | None = None,
    ):
        self.default_timeout = default_timeout
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor
        self.enable_disk_cache = enable_disk_cache
        self.enable_memory_cache = enable_memory_cache
        self.default_rate_limit = default_rate_limit
        if user_agent is None:
            from bastron import __version__

            user_agent = f"Bastron/{__version__}"
        self.user_agent = user_agent

        # Memory cache
        self._memory_cache: dict[str, CacheEntry] = {}

        # Disk cache
        self.cache_dir = cache_dir or (Path.home() / ".cache" / "bastron" / "http")
        if self.enable_disk_cache:
            self.cache_dir.mkdir(parents=True, exist_ok=True)

        # Rate limiting buckets per host
        self._rate_buckets: dict[str, RateLimitBucket] = {}

        # Session with retry strategy
        self.session = self._create_session()

    def _create_session(self) -> requests.Session:
        """Create a requests session with retry strategy."""
        session = requests.Session()

        retry_strategy = Retry(
            total=self.max_retries,
            backoff_factor=self.backoff_factor,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["HEAD", "GET", "OPTIONS"],
            raise_on_status=False,
        )

        adapter = HTTPAdapter(max_retries=retry_strategy)
        session.mount("http://", adapter)
        session.mount("https://", adapter)

        session.headers.update({"User-Agent": self.user_agent})
        return session

    def _get_host(self, url: str) -> str:
        """Extract host from URL for rate limiting."""
        from urllib.parse import urlparse

        return urlparse(url).netloc

    def _wait_for_rate_limit(self, host: str, rate_limit: float | None = None) -> None:
        """Wait if necessary to respect rate limit for a host."""
        if host not in self._rate_buckets:
            capacity = int(rate_limit or self.default_rate_limit)
            self._rate_buckets[host] = RateLimitBucket(
                tokens=capacity,
                last_refill=time.time(),
                capacity=capacity,
                refill_rate=rate_limit or self.default_rate_limit,
            )

        bucket = self._rate_buckets[host]
        now = time.time()
        elapsed = now - bucket.last_refill
        bucket.tokens = min(bucket.capacity, bucket.tokens + elapsed * bucket.refill_rate)
        bucket.last_refill = now

        if bucket.tokens < 1:
            wait_time = (1 - bucket.tokens) / bucket.refill_rate
            LOG.debug("Rate limit reached for %s, waiting %.2fs", host, wait_time)
            time.sleep(wait_time)
            bucket.tokens = 0
        else:
            bucket.tokens -= 1

    def _cache_key(self, method: str, url: str, params: dict | None = None, data: dict | None = None) -> str:
        """Generate a cache key for a request."""
        key_parts = [method.upper(), url]
        if params:
            key_parts.append(json.dumps(params, sort_keys=True))
        if data:
            key_parts.append(json.dumps(data, sort_keys=True))
        key_string = "|".join(key_parts)
        # codeql[py/weak-cryptographic-algorithm] SHA256 is secure for cache key generation
        return hashlib.sha256(key_string.encode()).hexdigest()[:32]

    def _get_from_memory_cache(self, key: str) -> Any | None:
        """Get response from memory cache if valid."""
        if not self.enable_memory_cache:
            return None
        entry = self._memory_cache.get(key)
        if entry is None:
            return None
        if entry.expires_at and time.time() > entry.expires_at:
            del self._memory_cache[key]
            return None
        LOG.debug("Memory cache hit for %s", key)
        return entry.data

    def _save_to_memory_cache(self, key: str, data: Any, expires_at: float | None = None) -> None:
        """Save response to memory cache."""
        if not self.enable_memory_cache:
            return
        self._memory_cache[key] = CacheEntry(
            data=data,
            timestamp=time.time(),
            expires_at=expires_at,
        )

    def _get_disk_cache_path(self, key: str) -> Path:
        """Get the disk cache file path for a key."""
        return self.cache_dir / f"{key}.json"

    def _get_from_disk_cache(self, key: str) -> Any | None:
        """Get response from disk cache if valid."""
        if not self.enable_disk_cache:
            return None
        cache_file = self._get_disk_cache_path(key)
        if not cache_file.exists():
            return None
        try:
            with open(cache_file) as f:
                entry_data = json.load(f)
            entry = CacheEntry(**entry_data)
            if entry.expires_at and time.time() > entry.expires_at:
                cache_file.unlink(missing_ok=True)
                return None
            LOG.debug("Disk cache hit for %s", key)
            return entry.data
        except Exception:
            LOG.debug("Failed to read disk cache for %s", key, exc_info=True)
            return None

    def _save_to_disk_cache(self, key: str, data: Any, expires_at: float | None = None) -> None:
        """Save response to disk cache."""
        if not self.enable_disk_cache:
            return
        cache_file = self._get_disk_cache_path(key)
        try:
            entry = CacheEntry(
                data=data,
                timestamp=time.time(),
                expires_at=expires_at,
            )
            with open(cache_file, "w") as f:
                json.dump(entry.__dict__, f, default=str)
        except Exception:
            LOG.debug("Failed to write disk cache for %s", key, exc_info=True)

    def _parse_cache_headers(self, response: requests.Response) -> tuple[float | None, str | None]:
        """Parse cache-related headers from response."""
        expires_at = None
        etag = response.headers.get("ETag")

        # Parse Expires header
        expires_header = response.headers.get("Expires")
        if expires_header:
            try:
                from email.utils import parsedate_to_datetime

                expires_dt = parsedate_to_datetime(expires_header)
                expires_at = expires_dt.timestamp()
            except Exception:
                LOG.debug("Failed to parse Expires header: %s", expires_header)

        # Parse Cache-Control max-age
        cache_control = response.headers.get("Cache-Control", "")
        if "max-age=" in cache_control:
            try:
                max_age = int(cache_control.split("max-age=")[1].split(",")[0].strip())
                expires_at = time.time() + max_age
            except Exception:
                LOG.debug("Failed to parse Cache-Control max-age: %s", cache_control)

        return expires_at, etag

    def request(
        self,
        method: str,
        url: str,
        *,
        params: dict | None = None,
        data: dict | None = None,
        json_data: dict | None = None,
        headers: dict | None = None,
        timeout: int | None = None,
        use_cache: bool = True,
        cache_ttl: int | None = None,  # seconds
        rate_limit: float | None = None,
        allow_redirects: bool = True,
    ) -> requests.Response:
        """Make an HTTP request with caching, retries, and rate limiting."""
        cache_key = self._cache_key(method, url, params, json_data or data)

        # Check cache first
        if use_cache and method.upper() == "GET":
            cached = self._get_from_memory_cache(cache_key)
            if cached is not None:
                # Create a mock response object from cached data
                mock_resp = requests.Response()
                mock_resp._content = json.dumps(cached).encode() if not isinstance(cached, bytes) else cached
                mock_resp.status_code = 200
                mock_resp.headers["X-Cache"] = "HIT"
                return mock_resp

            cached = self._get_from_disk_cache(cache_key)
            if cached is not None:
                mock_resp = requests.Response()
                mock_resp._content = json.dumps(cached).encode() if not isinstance(cached, bytes) else cached
                mock_resp.status_code = 200
                mock_resp.headers["X-Cache"] = "HIT"
                return mock_resp

        # Rate limiting
        host = self._get_host(url)
        self._wait_for_rate_limit(host, rate_limit)

        # Make request
        request_timeout = timeout or self.default_timeout
        request_headers = {"User-Agent": self.user_agent}
        if headers:
            request_headers.update(headers)

        LOG.debug("Making %s request to %s", method, url)
        response = self.session.request(
            method=method,
            url=url,
            params=params,
            data=data,
            json=json_data,
            headers=request_headers,
            timeout=request_timeout,
            allow_redirects=allow_redirects,
        )

        # Cache successful GET responses
        if use_cache and method.upper() == "GET" and response.status_code == 200:
            try:
                response_data = response.json()
            except Exception:
                response_data = response.text

            expires_at = None
            if cache_ttl:
                expires_at = time.time() + cache_ttl
            else:
                expires_at, _ = self._parse_cache_headers(response)

            self._save_to_memory_cache(cache_key, response_data, expires_at)
            self._save_to_disk_cache(cache_key, response_data, expires_at)
            response.headers["X-Cache"] = "MISS"

        return response

    def get(self, url: str, **kwargs) -> requests.Response:
        """Convenience method for GET requests."""
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs) -> requests.Response:
        """Convenience method for POST requests."""
        return self.request("POST", url, **kwargs)

    def clear_cache(self, memory: bool = True, disk: bool = True) -> None:
        """Clear caches."""
        if memory:
            self._memory_cache.clear()
        if disk and self.cache_dir.exists():
            for cache_file in self.cache_dir.glob("*.json"):
                cache_file.unlink(missing_ok=True)

    def get_cache_stats(self) -> dict:
        """Get cache statistics."""
        disk_count = 0
        disk_size = 0
        if self.cache_dir.exists():
            for f in self.cache_dir.glob("*.json"):
                disk_count += 1
                disk_size += f.stat().st_size
        return {
            "memory_entries": len(self._memory_cache),
            "disk_entries": disk_count,
            "disk_size_bytes": disk_size,
        }


# Global client instance
_global_client: HTTPClient | None = None


def get_http_client() -> HTTPClient:
    """Get the global HTTP client instance."""
    global _global_client
    if _global_client is None:
        _global_client = HTTPClient()
    return _global_client


def configure_http_client(**kwargs) -> HTTPClient:
    """Configure and return the global HTTP client."""
    global _global_client
    _global_client = HTTPClient(**kwargs)
    return _global_client
