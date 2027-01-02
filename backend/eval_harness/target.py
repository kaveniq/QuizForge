"""Abstract evaluation target interface and plugin registry."""

from __future__ import annotations

import importlib
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

from eval_harness.schema import EvalCase, TargetResult


class BaseEvalTarget(ABC):
    """Abstract base class for any system/agent under evaluation."""

    name: str = "unnamed-target"

    @abstractmethod
    def run(self, case: EvalCase) -> TargetResult:
        """Execute the target on a single EvalCase and return a structured TargetResult."""

    @abstractmethod
    def get_config_snapshot(self) -> dict[str, Any]:
        """Return a sanitized, JSON-serializable snapshot of active runtime config (no secrets)."""

    def get_app_version(self) -> str:
        """Return the version string of the system under test if available."""
        snapshot = self.get_config_snapshot()
        version = snapshot.get("app_version")
        return str(version) if version is not None else "unknown"


TargetFactory = Callable[..., BaseEvalTarget]


class TargetRegistry:
    """Registry mapping target names to factory callables without hardcoding business imports."""

    def __init__(self) -> None:
        self._factories: dict[str, TargetFactory] = {}

    def register(self, name: str, factory: TargetFactory) -> None:
        key = name.strip()
        if not key:
            raise ValueError("Target 名称不能为空")
        self._factories[key] = factory

    def has(self, name: str) -> bool:
        return name.strip() in self._factories

    def create(self, name: str, **kwargs: Any) -> BaseEvalTarget:
        key = name.strip()
        factory = self._factories.get(key)
        if factory is None:
            available = ", ".join(self.list_targets()) or "(无已注册 Target)"
            raise KeyError(f"未找到测评 Target '{key}'，当前已注册: {available}")
        return factory(**kwargs)

    def list_targets(self) -> list[str]:
        return sorted(self._factories)

    def load_module(self, module_path: str) -> list[str]:
        """Dynamically import an adapter module and invoke its register_targets(registry) hook."""
        before = set(self._factories)
        module = importlib.import_module(module_path)
        hook = getattr(module, "register_targets", None)
        if not callable(hook):
            raise AttributeError(
                f"适配器模块 '{module_path}' 缺少可调用的 register_targets(registry) 函数"
            )
        hook(self)
        return sorted(set(self._factories) - before)
