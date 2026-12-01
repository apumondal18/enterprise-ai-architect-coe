
import time
import threading

from circuit_breaker import CircuitBreaker, CircuitState
from circuit_breaker import should_count_failure
from circuit_breaker import CircuitOpenError


def test_closed_to_open():

    print("\n--- Test 1: CLOSED -> OPEN ---")

    cb = CircuitBreaker(
        failure_threshold=3,
        recovery_timeout=5,
        trial_timeout=3
    )

    tickets = []

    # Admit and fail three requests
    for i in range(3):

        ticket = cb.allow_request()
        tickets.append(ticket)

        print(f"Request {i + 1}: admitted")
        cb.record_failure(ticket)

    print("State:", cb.state)
    print("Generation:", cb.generation)

    assert cb.state == CircuitState.OPEN
    assert cb.generation == 1

    # Fourth request must be rejected
    ticket = cb.allow_request()

    assert ticket is None

    print("Fourth request: rejected")
    print("Test 1 PASSED")


def test_open_to_half_open():

    print("\n--- Test 2: OPEN -> HALF_OPEN ---")

    cb = CircuitBreaker(
        failure_threshold=1,
        recovery_timeout=2,
        trial_timeout=3
    )

    ticket = cb.allow_request()
    cb.record_failure(ticket)

    assert cb.state == CircuitState.OPEN

    print("Waiting for recovery timeout...")
    time.sleep(2.1)

    trial = cb.allow_request()

    assert trial is not None
    assert trial.is_trial is True
    assert cb.state == CircuitState.HALF_OPEN

    print("Trial admitted:", trial)
    print("Test 2 PASSED")


def test_half_open_success():

    print("\n--- Test 3: HALF_OPEN -> CLOSED ---")

    cb = CircuitBreaker(
        failure_threshold=1,
        recovery_timeout=1,
        trial_timeout=3
    )

    ticket = cb.allow_request()
    cb.record_failure(ticket)

    time.sleep(1.1)

    trial = cb.allow_request()

    cb.record_success(trial)

    assert cb.state == CircuitState.CLOSED
    assert cb.failure_count == 0

    print("State:", cb.state)
    print("Generation:", cb.generation)
    print("Test 3 PASSED")


def test_half_open_failure():

    print("\n--- Test 4: HALF_OPEN -> OPEN ---")

    cb = CircuitBreaker(
        failure_threshold=1,
        recovery_timeout=1,
        trial_timeout=3
    )

    ticket = cb.allow_request()
    cb.record_failure(ticket)

    time.sleep(1.1)

    trial = cb.allow_request()
    cb.record_failure(trial)

    assert cb.state == CircuitState.OPEN

    print("State:", cb.state)
    print("Generation:", cb.generation)
    print("Test 4 PASSED")


def test_stale_response_ignored():

    print("\n--- Test 5: Stale response ignored ---")

    cb = CircuitBreaker(
        failure_threshold=1,
        recovery_timeout=5,
        trial_timeout=2
    )

    # Generation 0 request
    old_ticket = cb.allow_request()

    # Failure opens circuit; generation becomes 1
    cb.record_failure(old_ticket)

    # Old request returns success after circuit opened
    cb.record_success(old_ticket)

    assert cb.state == CircuitState.OPEN
    assert cb.generation == 1

    print("Old response ignored")
    print("State:", cb.state)
    print("Generation:", cb.generation)
    print("Test 5 PASSED")


def test_trial_timeout_and_late_success():

    print("\n--- Test 6: Trial timeout and late success ---")

    cb = CircuitBreaker(
        failure_threshold=1,
        recovery_timeout=1,
        trial_timeout=1
    )

    # Open circuit
    ticket = cb.allow_request()
    cb.record_failure(ticket)

    # Wait for recovery
    time.sleep(1.1)

    # Admit HALF-OPEN trial at generation 2
    trial = cb.allow_request()

    assert trial.is_trial is True
    assert trial.generation == 2

    # Trial exceeds its timeout
    time.sleep(1.1)

    # Late success must not close the circuit
    cb.record_success(trial)

    assert cb.state == CircuitState.OPEN
    assert cb.generation == 3

    print("Late trial success ignored")
    print("State:", cb.state)
    print("Generation:", cb.generation)
    print("Test 6 PASSED")



def test_concurrent_half_open_requests():

    print("\n--- Test 7: Concurrent HALF-OPEN requests ---")

    cb = CircuitBreaker(
        failure_threshold=1,
        recovery_timeout=1,
        trial_timeout=5
    )

    # First, open the circuit
    ticket = cb.allow_request()
    cb.record_failure(ticket)

    time.sleep(1.1)

    # Move circuit to HALF-OPEN
    trial = cb.allow_request()

    assert trial.is_trial is True

    # Complete this trial as failed so we can prepare
    # a fresh HALF-OPEN state for the concurrency test
    cb.record_failure(trial)

    time.sleep(1.1)

    # Five threads will compete for the HALF-OPEN trial
    barrier = threading.Barrier(5)

    results = []
    results_lock = threading.Lock()

    def make_request(request_id):

        barrier.wait()

        ticket = cb.allow_request()

        with results_lock:
            results.append((request_id, ticket))

        if ticket is None:
            print(f"Request {request_id}: REJECTED")
        else:
            print(
                f"Request {request_id}: "
                f"ADMITTED, trial={ticket.is_trial}, "
                f"generation={ticket.generation}"
            )

    threads = []

    for i in range(5):

        thread = threading.Thread(
            target=make_request,
            args=(i + 1,)
        )

        threads.append(thread)
        thread.start()

    for thread in threads:
        thread.join()

    admitted = [
        item for item in results
        if item[1] is not None
    ]

    rejected = [
        item for item in results
        if item[1] is None
    ]

    assert len(admitted) == 1
    assert len(rejected) == 4

    assert admitted[0][1].is_trial is True

    print("\nAdmitted requests:", len(admitted))
    print("Rejected requests:", len(rejected))
    print("Test 7 PASSED")



def test_concurrent_closed_requests():

    print("\n--- Test 8: Concurrent CLOSED requests ---")

    cb = CircuitBreaker(
        failure_threshold=3,
        recovery_timeout=5,
        trial_timeout=3
    )

    barrier = threading.Barrier(5)
    results = []
    results_lock = threading.Lock()

    def make_request(request_id):

        barrier.wait()

        ticket = cb.allow_request()

        with results_lock:
            results.append((request_id, ticket))

        print(
            f"Request {request_id}: "
            f"ADMITTED, generation={ticket.generation}"
        )

    threads = []

    # Five requests compete while circuit is CLOSED
    for i in range(5):

        thread = threading.Thread(
            target=make_request,
            args=(i + 1,)
        )

        threads.append(thread)
        thread.start()

    for thread in threads:
        thread.join()

    # All five should have been admitted
    assert len(results) == 5
    assert all(ticket is not None for _, ticket in results)

    assert all(
        ticket.generation == 0
        for _, ticket in results
    )

    print("\nAll five requests admitted.")

    # First three responses fail
    for request_id, ticket in results[:3]:

        print(f"Request {request_id}: returning FAILURE")
        cb.record_failure(ticket)

    # Circuit should now be OPEN at generation 1
    assert cb.state == CircuitState.OPEN
    assert cb.generation == 1

    # Remaining two requests return late
    for request_id, ticket in results[3:]:

        print(f"Request {request_id}: returning late SUCCESS")
        cb.record_success(ticket)

    # Late responses must not alter circuit state
    assert cb.state == CircuitState.OPEN
    assert cb.generation == 1

    # New request must be rejected
    new_ticket = cb.allow_request()

    assert new_ticket is None

    print("\nFinal state:", cb.state)
    print("Final generation:", cb.generation)
    print("Test 8 PASSED")


def test_failure_classification():

    print("\n--- Test 9: Failure classification ---")

    test_cases = {
        400: False,
        401: False,
        403: False,
        429: True,
        500: True,
        502: True,
        503: True,
        504: True
    }

    for status_code, expected in test_cases.items():

        actual = should_count_failure(status_code)

        assert actual == expected, (
            f"HTTP {status_code}: expected {expected}, got {actual}"
        )

        print(
            f"HTTP {status_code}: "
            f"{'COUNT' if actual else 'IGNORE'}"
        )

    print("Test 9 PASSED")



class MockResponse:

    def __init__(self, status_code):
        self.status_code = status_code


def mock_server_success():
    return MockResponse(200)


def mock_server_error():
    return MockResponse(500)


def mock_client_error():
    return MockResponse(400)


def test_execution_wrapper():

    print("\n--- Test 10: Execution wrapper ---")

    cb = CircuitBreaker(
        failure_threshold=2,
        recovery_timeout=5,
        trial_timeout=3
    )

    # Successful downstream response
    response = cb.execute(mock_server_success)

    assert response.status_code == 200
    assert cb.failure_count == 0

    print("HTTP 200: Success")

    # Client error: dependency responded
    response = cb.execute(mock_client_error)

    assert response.status_code == 400
    assert cb.failure_count == 0

    print("HTTP 400: Not counted as failure")

    # First server failure
    cb.execute(mock_server_error)

    assert cb.failure_count == 1

    print("HTTP 500: Failure count = 1")

    # Second server failure opens circuit
    cb.execute(mock_server_error)

    assert cb.state == CircuitState.OPEN

    print("HTTP 500: Circuit OPEN")

    # Next call must be rejected without executing operation
    try:
        cb.execute(mock_server_success)
        assert False, "Expected CircuitOpenError"

    except CircuitOpenError:
        print("New request rejected: Circuit OPEN")

    print("Test 10 PASSED")


if __name__ == "__main__":

    test_closed_to_open()
    test_open_to_half_open()
    test_half_open_success()
    test_half_open_failure()
    test_stale_response_ignored()
    test_trial_timeout_and_late_success()
    test_concurrent_half_open_requests()
    test_concurrent_closed_requests()
    test_failure_classification()
    test_execution_wrapper()

    print("\nAll basic circuit breaker tests completed.")

    print("\n--- Test 11: Exception classification ---")

    test_cases = [
        (TimeoutError("Request timed out"), 1),
        (ConnectionError("Connection failed"), 1),
        (TypeError("Invalid argument"), 0),
    ]

    for error, expected_failures in test_cases:

        cb = CircuitBreaker(failure_threshold=5)

        def failing_operation():
            raise error

        try:
            cb.execute(failing_operation)

        except (TimeoutError, ConnectionError, TypeError):
            pass

        assert cb.failure_count == expected_failures

        print(
            f"{type(error).__name__}: "
            f"failure_count={cb.failure_count} — PASS"
        )

    print("Test 11 PASSED")
