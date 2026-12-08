"""
store_forward.py - keeps messages safe while a node is disconnected.

    outbox.put(msg)        while offline: keep it (oldest first)
    outbox.drain()         on reconnect: hand them back in order, marked buffered

Also persists the node's sequence number to nodes/.state/NODE-xx.json, so a
restarted bot continues counting (messageIds stay unique and the server's
"is this newer?" check keeps working).
"""
import json
from collections import deque
from pathlib import Path

STATE_DIR = Path(__file__).with_name(".state")


class Outbox:
    def __init__(self, max_messages: int = 5000) -> None:
        self._q: deque[tuple[str, dict]] = deque(maxlen=max_messages)  # oldest dropped if it overflows

    def put(self, topic: str, msg: dict) -> None:
        msg = dict(msg, buffered=True)
        self._q.append((topic, msg))

    def drain(self):
        while self._q:
            yield self._q.popleft()

    def __len__(self) -> int:
        return len(self._q)


class SequenceStore:
    def __init__(self, node_id: str) -> None:
        STATE_DIR.mkdir(exist_ok=True)
        self.path = STATE_DIR / f"{node_id}.json"
        self.value = json.loads(self.path.read_text()).get("sequence", 0) if self.path.exists() else 0

    def next(self) -> int:
        self.value += 1
        self.path.write_text(json.dumps({"sequence": self.value}))
        return self.value
