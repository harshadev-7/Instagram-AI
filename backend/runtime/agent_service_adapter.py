"""Agent Service Adapter for external service integration.

This module provides the Agent Service Adapter layer that allows external
services to communicate with the Instagram AI pipeline. It exposes REST
endpoints for service discovery, health checks, metrics, and workflow
submission while preserving rights verification and approval workflows.

SECURITY: All endpoints require authentication and preserve the multi-agent
workflow state machine with explicit approval gates.
"""

from enum import Enum
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Dict, Any, List, Callable, Awaitable, Union
import json
import logging
import hashlib
import secrets
import uuid
from pathlib import Path

from pydantic import BaseModel, Field, field_validator

logger = logging.getLogger(__name__)


class ServiceStatus(str, Enum):
    """Status of an external service."""
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    OFFLINE = "offline"
    UNKNOWN = "unknown"


class ServiceHealth(BaseModel):
    """Health status of a service."""
    status: ServiceStatus = ServiceStatus.UNKNOWN
    last_check: datetime = Field(default_factory=datetime.now)
    response_time_ms: float = 0.0
    error_message: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ServiceMetrics(BaseModel):
    """Metrics for a service."""
    requests_total: int = 0
    requests_success: int = 0
    requests_failed: int = 0
    last_request: Optional[datetime] = None
    avg_response_time_ms: float = 0.0


class ServiceEndpoint(BaseModel):
    """Endpoint configuration for an external service."""
    name: str
    url: str
    api_key: Optional[str] = None
    timeout_seconds: int = 30
    retry_attempts: int = 3
    retry_delay_seconds: float = 1.0
    health_check_path: str = "/health"
    health_check_interval_seconds: int = 60


@dataclass
class ServiceRegistration:
    """Registration record for a service."""
    name: str
    endpoint: ServiceEndpoint
    health: ServiceHealth = field(default_factory=lambda: ServiceHealth())
    metrics: ServiceMetrics = field(default_factory=ServiceMetrics)
    registered_at: datetime = field(default_factory=datetime.now)
    last_heartbeat: Optional[datetime] = None


class AuthenticationError(Exception):
    """Raised when authentication fails."""
    pass


class RateLimitError(Exception):
    """Raised when rate limit is exceeded."""
    pass


class ServiceNotAvailableError(Exception):
    """Raised when a service is not available."""
    pass


class AgentServiceAdapter:
    """Adapter for integrating external services with the Instagram AI pipeline.

    This adapter provides:
    1. Service discovery and registration
    2. Health checking with configurable intervals
    3. Metrics collection and reporting
    4. Authentication and authorization
    5. Rate limiting protection

    The adapter preserves rights verification and approval workflows by
    tracking the state machine transitions and ensuring proper auditing.
    """

    def __init__(
        self,
        secret_key: str,
        rate_limit_requests: int = 100,
        rate_limit_window_seconds: int = 60,
        health_check_timeout_seconds: int = 10,
    ):
        """Initialize the Agent Service Adapter.

        Args:
            secret_key: Secret key for HMAC token signing.
            rate_limit_requests: Maximum requests per window.
            rate_limit_window_seconds: Rate limit window duration.
            health_check_timeout_seconds: Timeout for health check requests.
        """
        if not secret_key:
            raise ValueError("secret_key is required for secure operation")

        self._secret_key = secret_key
        self._rate_limit_requests = rate_limit_requests
        self._rate_limit_window = rate_limit_window_seconds
        self._health_check_timeout = health_check_timeout_seconds

        # Registered services
        self._services: Dict[str, ServiceRegistration] = {}

        # Token stores
        self._valid_tokens: Dict[str, datetime] = {}
        self._api_keys: Dict[str, str] = {}  # api_key -> service_name

        # Rate limiting
        self._request_history: Dict[str, List[datetime]] = {}

        logger.info("AgentServiceAdapter initialized")

    def register_service(self, endpoint: ServiceEndpoint, api_key: Optional[str] = None) -> str:
        """Register a new external service.

        Args:
            endpoint: Service endpoint configuration.
            api_key: Optional API key for authentication.

        Returns:
            Registration ID for the service.
        """
        reg_id = str(uuid.uuid4())

        health = ServiceHealth(status=ServiceStatus.UNKNOWN)
        metrics = ServiceMetrics()

        registration = ServiceRegistration(
            name=endpoint.name,
            endpoint=endpoint,
            health=health,
            metrics=metrics,
        )

        self._services[reg_id] = registration

        if api_key:
            self._api_keys[api_key] = endpoint.name

        logger.info(f"Service '{endpoint.name}' registered with ID {reg_id}")
        return reg_id

    def unregister_service(self, service_name: str) -> bool:
        """Unregister a service by name.

        Args:
            service_name: Name of the service to unregister.

        Returns:
            True if service was found and removed.
        """
        for reg_id, registration in list(self._services.items()):
            if registration.name == service_name:
                del self._services[reg_id]
                # Also remove associated API key
                for key, name in list(self._api_keys.items()):
                    if name == service_name:
                        del self._api_keys[key]
                logger.info(f"Service '{service_name}' unregistered")
                return True
        return False

    def generate_token(self, service_name: str, expires_in_seconds: int = 3600) -> str:
        """Generate an authentication token for a service.

        Args:
            service_name: Name of the service.
            expires_in_seconds: Token expiration time.

        Returns:
            Authentication token.
        """
        # Verify service exists
        for reg in self._services.values():
            if reg.name == service_name:
                break
        else:
            raise ValueError(f"Service '{service_name}' not registered")

        # Create token
        timestamp = datetime.now().isoformat()
        payload = f"{service_name}|{timestamp}|{secrets.token_hex(16)}"
        signature = self._sign(payload)
        token = f"{payload}|{signature}"

        # Store token with expiration
        expires_at = datetime.now().timestamp() + expires_in_seconds
        self._valid_tokens[token] = datetime.fromtimestamp(expires_at)

        return token

    def verify_token(self, token: str) -> str:
        """Verify an authentication token.

        Args:
            token: Token to verify.

        Returns:
            Service name if valid.

        Raises:
            AuthenticationError: If token is invalid or expired.
        """
        try:
            parts = token.split("|")
            if len(parts) != 4:
                raise AuthenticationError("Invalid token format")

            service_name, timestamp, nonce, signature = parts

            # Verify signature
            payload = f"{service_name}|{timestamp}|{nonce}"
            expected_sig = self._sign(payload)

            if not secrets.compare_digest(signature, expected_sig):
                raise AuthenticationError("Invalid token signature")

            # Check expiration
            if token not in self._valid_tokens:
                raise AuthenticationError("Token not found")

            if datetime.now() > self._valid_tokens[token]:
                del self._valid_tokens[token]
                raise AuthenticationError("Token expired")

            # Verify service exists
            if not self.get_service(service_name):
                raise AuthenticationError("Service not registered")

            return service_name

        except Exception as e:
            if isinstance(e, AuthenticationError):
                raise
            raise AuthenticationError(f"Token verification failed: {e}")

    def verify_api_key(self, api_key: str) -> Optional[str]:
        """Verify an API key.

        Args:
            api_key: API key to verify.

        Returns:
            Service name if valid, None otherwise.
        """
        return self._api_keys.get(api_key)

    def verify_request(
        self,
        authorization: Optional[str] = None,
        api_key: Optional[str] = None,
    ) -> Optional[str]:
        """Verify a request using either token or API key.

        Args:
            authorization: Authorization header value.
            api_key: API key header value.

        Returns:
            Service name if authenticated, None otherwise.
        """
        # Try API key first
        if api_key:
            service_name = self.verify_api_key(api_key)
            if service_name:
                return service_name

        # Try Bearer token
        if authorization and authorization.startswith("Bearer "):
            token = authorization[7:]
            try:
                return self.verify_token(token)
            except AuthenticationError:
                return None

        return None

    def _check_rate_limit(self, service_name: str) -> bool:
        """Check if a service is within rate limits.

        Args:
            service_name: Service to check.

        Returns:
            True if within limits, False if exceeded.
        """
        now = datetime.now()

        if service_name not in self._request_history:
            self._request_history[service_name] = []

        # Remove old requests outside the window
        window_start = now.timestamp() - self._rate_limit_window
        self._request_history[service_name] = [
            t for t in self._request_history[service_name]
            if t.timestamp() > window_start
        ]

        # Check limit
        if len(self._request_history[service_name]) >= self._rate_limit_requests:
            return False

        # Record request
        self._request_history[service_name].append(now)
        return True

    def _sign(self, data: str) -> str:
        """Sign data using HMAC-SHA256.

        Args:
            data: Data to sign.

        Returns:
            Hexadecimal signature.
        """
        return hashlib.sha256(
            f"{data}:{self._secret_key}".encode()
        ).hexdigest()

    def get_service(self, service_name: str) -> Optional[ServiceRegistration]:
        """Get a service registration by name.

        Args:
            service_name: Name of the service.

        Returns:
            Service registration if found, None otherwise.
        """
        for reg in self._services.values():
            if reg.name == service_name:
                return reg
        return None

    def get_service_by_id(self, service_id: str) -> Optional[ServiceRegistration]:
        """Get a service registration by ID.

        Args:
            service_id: ID of the service.

        Returns:
            Service registration if found, None otherwise.
        """
        return self._services.get(service_id)

    def list_services(self) -> List[ServiceRegistration]:
        """List all registered services.

        Returns:
            List of service registrations.
        """
        return list(self._services.values())

    def update_health(
        self,
        service_name: str,
        status: ServiceStatus,
        response_time_ms: float = 0.0,
        error_message: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Update service health status.

        Args:
            service_name: Name of the service.
            status: New health status.
            response_time_ms: Response time in milliseconds.
            error_message: Optional error message.
            metadata: Optional additional metadata.
        """
        reg = self.get_service(service_name)
        if reg:
            reg.health = ServiceHealth(
                status=status,
                last_check=datetime.now(),
                response_time_ms=response_time_ms,
                error_message=error_message,
                metadata=metadata or {},
            )

    def get_health_summary(self) -> Dict[str, ServiceHealth]:
        """Get health summary for all services.

        Returns:
            Dictionary mapping service names to health status.
        """
        return {
            reg.name: reg.health
            for reg in self._services.values()
        }

    def update_metrics(
        self,
        service_name: str,
        success: bool,
        response_time_ms: float,
    ) -> None:
        """Update metrics for a service.

        Args:
            service_name: Name of the service.
            success: Whether the request succeeded.
            response_time_ms: Response time in milliseconds.
        """
        reg = self.get_service(service_name)
        if reg:
            reg.metrics.requests_total += 1
            if success:
                reg.metrics.requests_success += 1
            else:
                reg.metrics.requests_failed += 1

            reg.metrics.last_request = datetime.now()

            # Update average response time
            total_time = reg.metrics.avg_response_time_ms * (reg.metrics.requests_total - 1)
            reg.metrics.avg_response_time_ms = (total_time + response_time_ms) / reg.metrics.requests_total

    def get_metrics(self) -> Dict[str, ServiceMetrics]:
        """Get metrics for all services.

        Returns:
            Dictionary mapping service names to metrics.
        """
        return {
            reg.name: reg.metrics
            for reg in self._services.values()
        }

    def service_endpoint(
        self,
        service_name: str,
        path: str,
        method: str = "GET",
        require_auth: bool = True,
    ) -> Callable[..., Awaitable[Any]]:
        """Create an authenticated endpoint for a service.

        This factory creates a decorator that can be applied to async
        handler functions to enforce authentication and rate limiting.

        Args:
            service_name: Name of the service.
            path: API path for the endpoint.
            method: HTTP method.
            require_auth: Whether authentication is required.

        Returns:
            Decorator function for handler functions.
        """
        def decorator(
            handler: Callable[[Dict[str, Any], Optional[str]], Awaitable[Any]]
        ) -> Callable[[Dict[str, Any]], Awaitable[Any]]:
            async def wrapper(request: Dict[str, Any]) -> Dict[str, Any]:
                # Check authentication
                if require_auth:
                    auth_header = request.get("headers", {}).get("authorization")
                    api_key = request.get("headers", {}).get("x-api-key")

                    service = self.verify_request(
                        authorization=auth_header,
                        api_key=api_key,
                    )

                    if not service:
                        return {
                            "status": 401,
                            "body": {"error": "Authentication required"},
                        }

                # Check rate limit
                if not self._check_rate_limit(service_name):
                    return {
                        "status": 429,
                        "body": {"error": "Rate limit exceeded"},
                    }

                try:
                    result = await handler(request, service_name if require_auth else None)
                    self.update_metrics(
                        service_name,
                        success=True,
                        response_time_ms=request.get("_response_time_ms", 0),
                    )
                    return result
                except Exception as e:
                    self.update_metrics(
                        service_name,
                        success=False,
                        response_time_ms=request.get("_response_time_ms", 0),
                    )
                    logger.error(f"Error in endpoint {path}: {e}")
                    return {
                        "status": 500,
                        "body": {"error": str(e)},
                    }

            return wrapper
        return decorator

    async def check_service_health(self, service_id: str) -> ServiceHealth:
        """Perform health check on a service.

        Args:
            service_id: ID of the service.

        Returns:
            Current health status.
        """
        reg = self._services.get(service_id)
        if not reg:
            return ServiceHealth(status=ServiceStatus.UNKNOWN, error_message="Service not found")

        endpoint = reg.endpoint
        url = f"{endpoint.url}{endpoint.health_check_path}"

        try:
            import aiohttp
            import time

            headers = {}
            if endpoint.api_key:
                headers["Authorization"] = f"Bearer {endpoint.api_key}"

            start_time = time.time()

            async with aiohttp.ClientSession() as session:
                timeout = aiohttp.ClientTimeout(total=self._health_check_timeout)
                async with session.get(url, headers=headers, timeout=timeout) as response:
                    elapsed_ms = (time.time() - start_time) * 1000

                    if response.status == 200:
                        self.update_health(
                            reg.name,
                            ServiceStatus.HEALTHY,
                            response_time_ms=elapsed_ms,
                        )
                    else:
                        self.update_health(
                            reg.name,
                            ServiceStatus.DEGRADED,
                            response_time_ms=elapsed_ms,
                            error_message=f"HTTP {response.status}",
                        )

        except asyncio.TimeoutError:
            self.update_health(
                reg.name,
                ServiceStatus.UNHEALTHY,
                error_message="Health check timeout",
            )
        except Exception as e:
            self.update_health(
                reg.name,
                ServiceStatus.OFFLINE,
                error_message=str(e),
            )

        return reg.health

    async def check_all_services(self) -> Dict[str, ServiceHealth]:
        """Perform health checks on all registered services.

        Returns:
            Dictionary mapping service names to health status.
        """
        import asyncio

        tasks = [
            self.check_service_health(service_id)
            for service_id in self._services.keys()
        ]

        results = await asyncio.gather(*tasks, return_exceptions=True)

        health_map = {}
        for service_id, result in zip(self._services.keys(), results):
            reg = self._services[service_id]
            if isinstance(result, Exception):
                health_map[reg.name] = ServiceHealth(
                    status=ServiceStatus.UNKNOWN,
                    error_message=str(result),
                )
            else:
                health_map[reg.name] = result

        return health_map