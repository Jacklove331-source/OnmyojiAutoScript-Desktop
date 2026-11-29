"""Bounded, asynchronous stop without blocking FastAPI's event loop."""
import asyncio
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class StopResult:
    graceful: bool
    forced: bool
    exited: bool
    pid: int | None


async def stop_worker(process, token, grace_seconds=5.0, force_seconds=1.0):
    if process is None:
        return StopResult(True, False, True, None)
    pid = process.pid
    token.cancel()
    deadline = time.monotonic() + grace_seconds
    while process.is_alive() and time.monotonic() < deadline:
        await asyncio.sleep(0.025)
    forced = process.is_alive()
    if forced:
        # The caller holds the original Process handle. No executable-name kill.
        process.terminate()
        deadline = time.monotonic() + force_seconds
        while process.is_alive() and time.monotonic() < deadline:
            await asyncio.sleep(0.025)
        if process.is_alive():
            process.kill()
            deadline = time.monotonic() + force_seconds
            while process.is_alive() and time.monotonic() < deadline:
                await asyncio.sleep(0.025)
    exited = not process.is_alive()
    if exited:
        process.join(timeout=0)
    return StopResult(not forced, forced, exited, pid)


class RuntimeSupervisor:
    def __init__(self, workers):
        self.workers = workers
        self.stopping = False

    async def shutdown(self):
        self.stopping = True
        for worker in list(self.workers.values()):
            worker.accept_starts = False
        return await asyncio.gather(*(worker.stop() for worker in list(self.workers.values())),
                                    return_exceptions=True)
