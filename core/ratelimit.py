import time
from collections import defaultdict, deque
import config

class RateLimiter:
    def __init__(self):
        self._calls: dict[int, deque] = defaultdict(deque)

    def is_limited(self, uid: int) -> bool:
        now = time.monotonic(); dq = self._calls[uid]; cutoff = now - config.RL_WINDOW
        while dq and dq[0] < cutoff: dq.popleft()
        if len(dq) >= config.RL_MESSAGES: return True
        dq.append(now); return False

    def cooldown(self, uid: int) -> float:
        dq = self._calls.get(uid)
        if not dq: return 0.0
        return max(0.0, config.RL_WINDOW - (time.monotonic() - dq[0]))

limiter = RateLimiter()
