"""D6: loopback load checks for the two hot live paths.

Two independent loads, both against stdlib servers bound to ``127.0.0.1``; no
external network is used and no secret is printed:

1. 50 concurrent OTP DM sends through :class:`DiscordDmOtpSender`, with the
   first 10 channel-open calls answered ``429``. Rate-limit waits are injected
   as no-ops, so the assertion is that every send still converges on ``SENT``
   and that the retries did not turn into a retry storm (10 extra calls only).
2. 60 messages ingested and classified by the relevance pass, split into parts
   by the owner-approved per-call limit (40): one bucket, two model calls, 60
   decisions.

The elapsed bounds are deliberately generous. They are not latency budgets;
they catch a pathological path (a real sleep, a per-message model call, a lost
convergence) without failing on a slow machine.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from backend.ai.factory import build_ai_adapters
from backend.bucketing import BucketParams
from backend.config import (
    DISCORD_BOT_TOKEN_KEY,
    Config,
    load_ai_settings,
    load_config,
)
from backend.db.connection import connect
from backend.db.migrations import apply_migrations
from backend.discord_adapter import UrllibTransport
from backend.ingest import MessageEvent, ingest_message
from backend.notification_delivery import DiscordDmOtpSender
from backend.worker import run_pipeline_tick
from tests.discord_fake import DiscordLoopback, json_response
from tests.test_ai_settings import _ScriptedModelServer

FAKE_BOT_TOKEN = "fake-load-token-not-real"
CHANNEL_PATH = "/users/@me/channels"
FAKE_CHANNEL_ID = "111222333444555666"
MESSAGE_PATH = f"/channels/{FAKE_CHANNEL_ID}/messages"

SEND_COUNT = 50
THROTTLED_REQUESTS = 10
#: A converged run needs 50 channel opens + 10 retries + 50 message posts.
EXPECTED_REQUESTS = SEND_COUNT * 2 + THROTTLED_REQUESTS
SEND_TIME_BUDGET_SECONDS = 60.0

MESSAGE_COUNT = 60
PART_LIMIT = 40
CLASSIFY_TIME_BUDGET_SECONDS = 120.0

NOW = datetime(2026, 12, 15, 9, 0, tzinfo=UTC)
GATHERED_AT = (NOW - timedelta(seconds=60)).isoformat()


class _Throttle:
    """Thread-safe: the first ``limit`` channel-open calls answer 429."""

    def __init__(self, limit: int) -> None:
        self._lock = threading.Lock()
        self._remaining = limit

    def take(self) -> bool:
        with self._lock:
            if self._remaining <= 0:
                return False
            self._remaining -= 1
            return True


class _Sleeps:
    """Thread-safe recorder used in place of a real rate-limit sleep."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        with self._lock:
            self._calls.append(seconds)

    @property
    def calls(self) -> tuple[float, ...]:
        with self._lock:
            return tuple(self._calls)


def test_fifty_concurrent_otp_dms_converge_when_channel_opens_are_throttled(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level("WARNING", logger="asec.notification_delivery")
    throttle = _Throttle(THROTTLED_REQUESTS)

    def respond(request: object) -> tuple[int, dict[str, str], bytes]:
        if request.method == "POST" and request.path == CHANNEL_PATH:
            if throttle.take():
                return json_response(
                    429,
                    {"retry_after": 0.01},
                    headers={"Retry-After": "0.01"},
                )
            return json_response(200, {"id": FAKE_CHANNEL_ID})
        if request.method == "POST" and request.path == MESSAGE_PATH:
            return json_response(200, {"id": "777888999000111222"})
        return json_response(404, {})

    sleeps = _Sleeps()
    barrier = threading.Barrier(SEND_COUNT)
    failures: list[BaseException] = []
    failures_lock = threading.Lock()

    with DiscordLoopback(respond) as fake:
        sender = DiscordDmOtpSender(
            config=Config({DISCORD_BOT_TOKEN_KEY: FAKE_BOT_TOKEN}),
            transport=UrllibTransport(),
            base_url=fake.base_url,
            max_wait_seconds=300.0,
            sleep=sleeps,
        )

        def send_one(index: int) -> None:
            try:
                barrier.wait(timeout=30)
                sender.send(
                    discord_id=f"70000000000{index:05d}",
                    code=f"9{index:05d}",
                )
            except BaseException as error:  # noqa: BLE001 - reported below
                with failures_lock:
                    failures.append(error)

        started = time.perf_counter()
        threads = [
            threading.Thread(target=send_one, args=(index,), daemon=True)
            for index in range(SEND_COUNT)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=SEND_TIME_BUDGET_SECONDS)
        elapsed = time.perf_counter() - started
        requests = fake.snapshot()

    print(
        f"load: otp sends={SEND_COUNT} elapsed={elapsed:.2f}s"
        f" requests={len(requests)} throttled_sleeps={len(sleeps.calls)}"
    )

    assert failures == []
    assert sender.outcomes == ("SENT",) * SEND_COUNT
    assert sleeps.calls == (0.01,) * THROTTLED_REQUESTS
    # 50 channel opens + the 10 retried ones + 50 message posts, nothing else:
    # an unbounded retry loop would show up as more requests here.
    assert len(requests) == EXPECTED_REQUESTS
    assert elapsed < SEND_TIME_BUDGET_SECONDS
    # Nothing failed, so nothing was logged; no secret may appear regardless.
    assert FAKE_BOT_TOKEN not in caplog.text
    assert "70000000000" not in caplog.text


def test_sixty_messages_ingest_and_classify_in_parts() -> None:
    routes = {"/v1/relevance": "rel-load-model"}
    connection = connect(":memory:")
    try:
        apply_migrations(connection)
        connection.execute(
            "INSERT INTO source_group (id, discord_channel_id) VALUES (1, 'chan-1')"
        )
        connection.commit()

        with _ScriptedModelServer(routes) as server:
            settings = load_ai_settings(
                load_config(
                    {
                        "AI_RELEVANCE_BASE_URL": server.base_url,
                        "AI_RELEVANCE_MODEL_ID": "rel-load-model",
                        "AI_PROMPT_VERSION": "load-p1",
                    }
                )
            )
            adapters = build_ai_adapters(settings)
            assert adapters.classifier is not None

            intake_started = time.perf_counter()
            for index in range(MESSAGE_COUNT):
                ingest_message(
                    connection,
                    MessageEvent(
                        source="discord",
                        source_message_id=f"load-{index:04d}",
                        discord_channel_id="chan-1",
                        event_timestamp=GATHERED_AT,
                        received_at=GATHERED_AT,
                        content=f"stage {index} needs two more volunteers",
                    ),
                )
            intake_elapsed = time.perf_counter() - intake_started

            # Tick 1 forms the bucket from the settled messages. The bucket is
            # closed by the next tick's clock advance, which is also the tick
            # that hands it to the relevance pass - two live ticks, as the
            # worker runs them.
            formation_started = time.perf_counter()
            formed = run_pipeline_tick(
                connection,
                now=NOW.isoformat(),
                params=BucketParams(10, 5, 30, 3),
                classifier=adapters.classifier,
            )
            classify_started = time.perf_counter()
            result = run_pipeline_tick(
                connection,
                now=(NOW + timedelta(seconds=5)).isoformat(),
                params=BucketParams(10, 5, 30, 3),
                classifier=adapters.classifier,
            )
            classify_elapsed = time.perf_counter() - classify_started
            formation_elapsed = classify_started - formation_started

            requests = list(server.requests)

        decisions = connection.execute(
            "SELECT COUNT(*) AS n FROM relevance_decision"
        ).fetchone()
        buckets = connection.execute(
            "SELECT COUNT(*) AS n, MAX(processing_state) AS state FROM bucket"
        ).fetchone()
    finally:
        connection.close()

    part_sizes = [
        len(request["payload"]["input"]["messages"]) for request in requests
    ]
    print(
        f"load: messages={MESSAGE_COUNT} intake={intake_elapsed:.2f}s"
        f" formation={formation_elapsed:.2f}s"
        f" classify={classify_elapsed:.2f}s calls={len(requests)}"
        f" parts={part_sizes}"
    )

    assert formed.assigned == MESSAGE_COUNT
    assert result.assigned == 0
    assert result.relevance is not None
    assert buckets is not None and int(buckets["n"]) == 1
    assert buckets["state"] == "PROCESSED"
    assert decisions is not None and int(decisions["n"]) == MESSAGE_COUNT
    # Parts come from the per-call limit, never from a per-message call.
    assert len(requests) == 2
    assert part_sizes == [PART_LIMIT, MESSAGE_COUNT - PART_LIMIT]
    assert classify_elapsed < CLASSIFY_TIME_BUDGET_SECONDS
    assert formation_elapsed + classify_elapsed < CLASSIFY_TIME_BUDGET_SECONDS
