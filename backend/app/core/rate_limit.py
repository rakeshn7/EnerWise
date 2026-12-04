import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Set


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            q = self._hits[key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= self.max_requests:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


class LoginBruteForceGuard:
    """Tracks failed login attempts per IP+email and IP to block brute-force attacks."""

    def __init__(self, max_failures: int = 5, window_seconds: int = 60) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._failures: Dict[str, Deque[float]] = defaultdict(deque)

    def _prune(self, key: str, now: float) -> Deque[float]:
        cutoff = now - self.window_seconds
        q = self._failures[key]
        while q and q[0] < cutoff:
            q.popleft()
        return q

    def is_blocked(self, client_ip: str, email: str) -> bool:
        now = time.monotonic()
        with self._lock:
            pair_q = self._prune(f"ip_email:{client_ip}:{email.lower()}", now)
            ip_q = self._prune(f"ip:{client_ip}", now)
            return len(pair_q) >= self.max_failures or len(ip_q) >= self.max_failures * 3

    def record_failure(self, client_ip: str, email: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._prune(f"ip_email:{client_ip}:{email.lower()}", now).append(now)
            self._prune(f"ip:{client_ip}", now).append(now)

    def record_success(self, client_ip: str, email: str) -> None:
        with self._lock:
            self._failures.pop(f"ip_email:{client_ip}:{email.lower()}", None)

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()


class ActiveJobGuard:
    """Prevents uncontrolled concurrent RL training or heavy job floods per key."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: Set[str] = set()

    def acquire(self, key: str) -> bool:
        with self._lock:
            if key in self._active:
                return False
            self._active.add(key)
            return True

    def release(self, key: str) -> None:
        with self._lock:
            self._active.discard(key)

    def reset(self) -> None:
        with self._lock:
            self._active.clear()


login_guard = LoginBruteForceGuard(max_failures=5, window_seconds=60)
expensive_op_limiter = SlidingWindowRateLimiter(max_requests=15, window_seconds=60)
rl_train_limiter = SlidingWindowRateLimiter(max_requests=3, window_seconds=60)
rl_job_guard = ActiveJobGuard()


def reset_all_rate_limiters() -> None:
    login_guard.reset()
    expensive_op_limiter.reset()
    rl_train_limiter.reset()
    rl_job_guard.reset()
