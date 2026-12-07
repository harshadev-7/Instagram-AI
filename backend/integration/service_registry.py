"""Service registry for integration package.

This module provides service management and coordination for the
end-to-end Instagram AI pipeline.
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Optional, Dict, Any, Callable, List
import uuid


class ServiceStatus(str, Enum):
    """Status of a service."""
    UNAVAILABLE = "unavailable"
    STANDING_BY = "standing_by"
    READY = "ready"
    BUSY = "busy"
    ERROR = "error"
    MAINTENANCE = "maintenance"


@dataclass
class ServiceInfo:
    """Information about a registered service."""
    name: str
    service_type: str
    status: ServiceStatus = ServiceStatus.STANDING_BY
    version: str = "1.0.0"
    capabilities: List[str] = field(default_factory=list)
    health_check: Optional[Callable[[], bool]] = None
    last_check: Optional[datetime] = None
    error_message: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


class ServiceRegistry:
    """Registry for managing services in the integration pipeline.

    This class maintains a registry of all available services and provides
    methods for service discovery, health checking, and coordination.
    """

    _instance: Optional['ServiceRegistry'] = None

    def __init__(self):
        """Initialize the service registry."""
        self._services: Dict[str, ServiceInfo] = {}
        self._service_type_indices: Dict[str, List[str]] = {}

    @classmethod
    def get_instance(cls) -> 'ServiceRegistry':
        """Get the singleton instance of the registry."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset the singleton instance (useful for testing)."""
        cls._instance = None

    def register(self, service_info: ServiceInfo) -> None:
        """Register a service.

        Args:
            service_info: Information about the service to register.
        """
        self._services[service_info.name] = service_info

        # Index by type
        if service_info.service_type not in self._service_type_indices:
            self._service_type_indices[service_info.service_type] = []
        if service_info.name not in self._service_type_indices[service_info.service_type]:
            self._service_type_indices[service_info.service_type].append(service_info.name)

        # Mark as standing by by default
        service_info.status = ServiceStatus.STANDING_BY

    def unregister(self, service_name: str) -> bool:
        """Unregister a service.

        Args:
            service_name: Name of the service to unregister.

        Returns:
            True if service was unregistered, False if not found.
        """
        if service_name not in self._services:
            return False

        # Remove from type index
        service = self._services[service_name]
        if service.service_type in self._service_type_indices:
            if service_name in self._service_type_indices[service.service_type]:
                self._service_type_indices[service.service_type].remove(service_name)

        del self._services[service_name]
        return True

    def get(self, service_name: str) -> Optional[ServiceInfo]:
        """Get service information by name.

        Args:
            service_name: Name of the service.

        Returns:
            ServiceInfo if found, None otherwise.
        """
        return self._services.get(service_name)

    def get_by_type(self, service_type: str) -> List[ServiceInfo]:
        """Get all services of a given type.

        Args:
            service_type: Type of service to find.

        Returns:
            List of ServiceInfo objects matching the type.
        """
        service_names = self._service_type_indices.get(service_type, [])
        return [self._services[name] for name in service_names if name in self._services]

    def update_status(self, service_name: str, status: ServiceStatus,
                     error_message: Optional[str] = None) -> bool:
        """Update the status of a service.

        Args:
            service_name: Name of the service.
            status: New status.
            error_message: Optional error message for error status.

        Returns:
            True if status was updated, False if service not found.
        """
        service = self._services.get(service_name)
        if service is None:
            return False

        service.status = status
        service.last_check = datetime.now()
        service.error_message = error_message
        return True

    def health_check(self, service_name: str) -> bool:
        """Perform health check on a service.

        Args:
            service_name: Name of the service.

        Returns:
            True if healthy, False otherwise.
        """
        service = self._services.get(service_name)
        if service is None:
            return False

        if service.health_check:
            try:
                is_healthy = service.health_check()
                service.status = ServiceStatus.READY if is_healthy else ServiceStatus.ERROR
                service.last_check = datetime.now()
                return is_healthy
            except Exception as e:
                service.status = ServiceStatus.ERROR
                service.error_message = str(e)
                service.last_check = datetime.now()
                return False

        return service.status == ServiceStatus.READY

    def get_ready_services(self, service_type: Optional[str] = None) -> List[ServiceInfo]:
        """Get all ready services, optionally filtered by type.

        Args:
            service_type: Optional service type to filter by.

        Returns:
            List of ready ServiceInfo objects.
        """
        if service_type:
            candidates = self.get_by_type(service_type)
        else:
            candidates = list(self._services.values())

        return [s for s in candidates if s.status == ServiceStatus.READY]

    def list_all(self) -> List[ServiceInfo]:
        """List all registered services.

        Returns:
            List of all ServiceInfo objects.
        """
        return list(self._services.values())

    def clear(self) -> None:
        """Clear all registered services."""
        self._services.clear()
        self._service_type_indices.clear()


# Convenience function to register standard services for integration
def register_standard_services(registry: ServiceRegistry) -> None:
    """Register standard services used by the integration pipeline.

    Args:
        registry: ServiceRegistry to register services with.
    """
    # Source Manager service
    registry.register(ServiceInfo(
        name="source_manager",
        service_type="acquisition",
        capabilities=["url_validation", "platform_detection", "download"],
        health_check=lambda: True,
        metadata={"priority": 1}
    ))

    # AI Orchestrator service
    registry.register(ServiceInfo(
        name="ai_orchestrator",
        service_type="planning",
        capabilities=["research", "planning", "review"],
        health_check=lambda: True,
        metadata={"priority": 1}
    ))

    # Video Editor service
    registry.register(ServiceInfo(
        name="video_editor",
        service_type="processing",
        capabilities=["edit", "transform", "render"],
        health_check=lambda: True,
        metadata={"priority": 2}
    ))

    # Quality Check service
    registry.register(ServiceInfo(
        name="quality_check",
        service_type="validation",
        capabilities=["ffprobe_analysis", "playback_check", "criteria_validation"],
        health_check=lambda: True,
        metadata={"priority": 3}
    ))

    # Approval service
    registry.register(ServiceInfo(
        name="approval",
        service_type="review",
        capabilities=["human_approval", "callback_routing"],
        health_check=lambda: True,
        metadata={"priority": 2}
    ))


def get_registry() -> ServiceRegistry:
    """Get the global service registry.

    Returns:
        ServiceRegistry singleton instance.
    """
    return ServiceRegistry.get_instance()