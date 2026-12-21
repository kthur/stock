"""
Strategy Factory and Service Container for Dependency Injection.
Enables decoupled instantiation, lifecycle management, and test mocking across all 31 quantitative engines.
"""

from typing import Dict, Any, Type, Optional, Callable
import logging
import math

logger = logging.getLogger(__name__)


class ServiceContainer:
    """
    Lightweight dependency injection container for sharing core infrastructure
    services (Storage, RiskManager, Scorer, Config) across trading components.
    """
    _instance: Optional['ServiceContainer'] = None

    def __init__(self):
        self._services: Dict[str, Any] = {}
        self._factories: Dict[str, Callable[['ServiceContainer'], Any]] = {}
        self._resolving: set = set()

    @classmethod
    def get_instance(cls) -> 'ServiceContainer':
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset(cls):
        """Reset container singleton (useful for test isolation)."""
        cls._instance = None

    def register(self, service_name: str, instance: Any) -> None:
        """Register an existing singleton service instance."""
        self._services[service_name] = instance

    def register_factory(self, service_name: str, factory_fn: Callable[['ServiceContainer'], Any]) -> None:
        """Register a lazy service factory."""
        self._factories[service_name] = factory_fn

    def resolve(self, service_name: str) -> Any:
        """Resolve a registered service or construct it via factory with circular dependency protection."""
        if service_name in self._services:
            return self._services[service_name]
        if service_name in self._factories:
            if service_name in self._resolving:
                raise RuntimeError(
                    f"Circular dependency detected in ServiceContainer while resolving {service_name!r}. "
                    f"Active resolution chain: {list(self._resolving)}"
                )
            self._resolving.add(service_name)
            try:
                instance = self._factories[service_name](self)
                self._services[service_name] = instance
                return instance
            finally:
                self._resolving.remove(service_name)
        raise KeyError(f"Service {service_name!r} is not registered in the ServiceContainer.")

    def has(self, service_name: str) -> bool:
        return service_name in self._services or service_name in self._factories


class StrategyFactory:
    """
    Factory for creating and configuring quantitative strategy engines with injected dependencies.
    """
    _registered_strategies: Dict[int, Type] = {}
    _strategy_names: Dict[int, str] = {}

    @classmethod
    def register(cls, strategy_id: int, name: str):
        """Decorator to register a strategy engine class by its unique ID."""
        def decorator(engine_cls: Type):
            cls._registered_strategies[strategy_id] = engine_cls
            cls._strategy_names[strategy_id] = name
            return engine_cls
        return decorator

    @classmethod
    def create(cls, strategy_id: int, container: Optional[ServiceContainer] = None, **kwargs) -> Any:
        """Instantiate a registered strategy engine with dependency resolution."""
        if strategy_id not in cls._registered_strategies:
            raise KeyError(f"Strategy ID {strategy_id} is not registered.")
        engine_cls = cls._registered_strategies[strategy_id]
        return engine_cls(**kwargs)

    @classmethod
    def list_strategies(cls) -> Dict[int, str]:
        """Return a mapping of registered strategy IDs to human-readable names."""
        return dict(cls._strategy_names)


# SystemFactory moved to src.pipeline.system_factory to keep core layer pure.

