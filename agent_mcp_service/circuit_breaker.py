from enum import Enum
from dataclasses import dataclass
from threading import Lock
import time


class CircuitState(Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


@dataclass(frozen=True)
class RequestTicket:
    generation: int
    is_trial: bool = False


class CircuitOpenError(Exception):
    """Raised when the circuit breaker rejects a request."""
    pass

class CircuitBreaker:

    def __init__(
        self,
        failure_threshold=5,
        recovery_timeout=30,
        trial_timeout=10
    ):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.trial_timeout = trial_timeout

        self.state = CircuitState.CLOSED
        self.failure_count = 0

        self.opened_at = None
        self.trial_started_at = None
        self.trial_in_flight = False

        self.generation = 0

        self.lock = Lock()

    # Centralised OPEN transition
    def _open_circuit(self, now):

        self.state = CircuitState.OPEN
        self.opened_at = now

        self.trial_in_flight = False
        self.trial_started_at = None

        self.generation += 1

        print(
            f"Circuit: transitioned to OPEN. "
            f"Generation: {self.generation}"
        )

    # Check whether HALF-OPEN trial has expired
    def _expire_trial_if_needed(self, now):

        if (
            self.state == CircuitState.HALF_OPEN
            and self.trial_in_flight
            and now - self.trial_started_at >= self.trial_timeout
        ):

            print("Circuit: HALF-OPEN trial timed out")

            self._open_circuit(now)
            return True

        return False

    # Decide whether a new request can pass
    def allow_request(self):

        with self.lock:

            now = time.monotonic()

            # 1. Check trial timeout first
            if self._expire_trial_if_needed(now):
                return None

            # 2. Handle OPEN state
            if self.state == CircuitState.OPEN:

                if now - self.opened_at >= self.recovery_timeout:

                    self.state = CircuitState.HALF_OPEN
                    self.generation += 1

                    self.trial_in_flight = False

                    print(
                        f"Circuit: OPEN -> HALF_OPEN. "
                        f"Generation: {self.generation}"
                    )

                else:

                    print("Circuit: OPEN - Request rejected")
                    return None

            # 3. Handle HALF-OPEN state
            if self.state == CircuitState.HALF_OPEN:

                if self.trial_in_flight:

                    print("Circuit: Trial already in progress")
                    return None

                # Admit exactly one trial request
                self.trial_in_flight = True
                self.trial_started_at = now

                print("Circuit: Trial request admitted")

                return RequestTicket(
                    generation=self.generation,
                    is_trial=True
                )

            # 4. Normal CLOSED-state request
            return RequestTicket(
                generation=self.generation,
                is_trial=False
            )

    # Process successful response
    def record_success(self, ticket):

        with self.lock:

            now = time.monotonic()

            # Expire trial before processing response
            self._expire_trial_if_needed(now)

            # Reject stale-generation response
            if ticket.generation != self.generation:

                print("Ignoring stale success response")
                return

            # HALF-OPEN trial succeeded
            if ticket.is_trial:

                if self.state != CircuitState.HALF_OPEN:
                    return

                self.state = CircuitState.CLOSED
                self.failure_count = 0

                self.trial_in_flight = False
                self.trial_started_at = None

                # Invalidate duplicate trial responses
                self.generation += 1

                print(
                    f"Circuit: HALF_OPEN -> CLOSED. "
                    f"Generation: {self.generation}"
                )

                return

            # Normal CLOSED-state success
            if self.state == CircuitState.CLOSED:

                self.failure_count = 0

    # Process failed response
    def record_failure(self, ticket):

        with self.lock:

            now = time.monotonic()

            # Expire trial before processing response
            self._expire_trial_if_needed(now)

            # Reject stale-generation response
            if ticket.generation != self.generation:

                print("Ignoring stale failure response")
                return

            # HALF-OPEN trial failed
            if ticket.is_trial:

                if self.state != CircuitState.HALF_OPEN:
                    return

                self._open_circuit(now)
                return

            # Normal CLOSED-state failure
            if self.state == CircuitState.CLOSED:

                self.failure_count += 1

                print(
                    f"Failure count: "
                    f"{self.failure_count}/"
                    f"{self.failure_threshold}"
                )

                if self.failure_count >= self.failure_threshold:

                    self._open_circuit(now)

    
    def execute(self, operation, *args, **kwargs):

        # 1. Check whether request is allowed
        ticket = self.allow_request()

        if ticket is None:
            raise CircuitOpenError(
                "Circuit is OPEN or HALF-OPEN trial is in progress"
            )

        try:

            # 2. Execute downstream operation
            response = operation(*args, **kwargs)

        except (TimeoutError, ConnectionError):
            self.record_failure(ticket)
            raise

        except Exception:
    # Programming errors must not trip the circuit breaker.
            raise

        # 4. Classify HTTP response
        status_code = response.status_code

        if should_count_failure(status_code):

            self.record_failure(ticket)

        else:

            # Non-countable responses indicate the service responded.
            self.record_success(ticket)

        # 5. Return original downstream response
        return response




def should_count_failure(status_code):

    if status_code in (400, 401, 403):
        return False

    if status_code == 429:
        return True  # Initial policy; configurable later

    if status_code in (500, 502, 503, 504):
        return True

    return False
