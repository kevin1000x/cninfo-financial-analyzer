"""Bounded per-job serialization for the single API instance.

Never hold these thread locks across an async await; async handlers dispatch
the entire guarded action to one thread. Collisions only serialize extra work.
"""

import threading


_locks = [threading.RLock() for _ in range(256)]


def job_action_lock(job_id: str):
    return _locks[hash(job_id) % len(_locks)]
