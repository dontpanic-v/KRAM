"""In-process registry of live generations, for resumable streaming.

When the agent generates an answer it runs in a background thread and pushes
events (content deltas, tool steps, usage). Normally those events flow to the
one SSE connection that started the request. This registry lets *additional*
clients — a refreshed tab, or the same conversation reopened — attach to a
generation that's still in flight, replay everything produced so far, and then
receive the rest live. The database write path (flush + finalize) remains the
durable fallback for anything this in-memory layer can't cover (a finished
generation, or one running in a different worker process).

Thread-safety: a Generation is published to from the worker thread and consumed
from the asyncio event loop. The replay buffer and subscriber list are guarded
by a lock; queue puts from the worker thread go through call_soon_threadsafe so
they land on the loop. Each asyncio.Queue is only ever touched on the loop.
"""

import asyncio
import threading


class Generation:
    def __init__(self, loop):
        self._loop = loop
        self._events = []          # replay buffer: every event produced so far
        self._subscribers = []     # asyncio.Queue per attached client
        self._done = False
        self._lock = threading.Lock()

    def publish(self, event):
        """Append an event and fan it out to all current subscribers."""
        with self._lock:
            self._events.append(event)
            subscribers = list(self._subscribers)
        for q in subscribers:
            self._loop.call_soon_threadsafe(q.put_nowait, event)

    def finish(self):
        """Mark the generation complete and signal end-of-stream (None)."""
        with self._lock:
            self._done = True
            subscribers = list(self._subscribers)
            self._subscribers = []
        for q in subscribers:
            self._loop.call_soon_threadsafe(q.put_nowait, None)

    def subscribe(self):
        """Return a queue pre-loaded with the replay buffer.

        Catching up and subscribing happen atomically under the lock, so an
        event published concurrently is either in the replay or delivered live
        — never dropped or duplicated. Call from the event loop thread.
        """
        q = asyncio.Queue()
        with self._lock:
            for event in self._events:
                q.put_nowait(event)
            if self._done:
                q.put_nowait(None)
            else:
                self._subscribers.append(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            try:
                self._subscribers.remove(q)
            except ValueError:
                pass


_registry = {}
_registry_lock = threading.Lock()


def start(key, loop):
    """Register a new generation for `key` (a conversation hash_id).

    If one is already registered (a concurrent request to the same
    conversation), the newest one becomes the resume target; the older one
    keeps streaming to its own subscribers and cleans itself up via end().
    """
    gen = Generation(loop)
    with _registry_lock:
        _registry[key] = gen
    return gen


def get(key):
    with _registry_lock:
        return _registry.get(key)


def end(key, gen):
    """Remove `key` only if it still points at this generation.

    The identity check keeps a finishing generation from evicting a newer one
    that replaced it for the same conversation.
    """
    with _registry_lock:
        if _registry.get(key) is gen:
            del _registry[key]
