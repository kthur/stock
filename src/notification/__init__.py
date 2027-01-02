"""
Notification Package — Multi-Channel Alert Dispatcher & Interactive Telegram Ops Bot.

Uses PEP 562 lazy exports so lightweight consumers do not eagerly pull in heavy submodules.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.notification.alert_dispatcher import (
        AlertDispatcher,
        AlertLevel,
        ChannelType,
        MultiChannelAlertDispatcher,
        MultiChannelNotifier,
        NotificationDispatcher,
        Phase106AlertDispatcher,
    )
    from src.notification.interactive_telegram_ops_bot import (
        CallbackTokenPayload,
        InteractiveOpsBot,
        InteractiveTelegramOpsBot,
        Phase112TelegramOpsBot,
        TelegramOpsBot,
        TelegramOpsCommandResult,
        TwoWayTelegramBot,
    )

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    'AlertDispatcher': ('src.notification.alert_dispatcher', 'AlertDispatcher'),
    'AlertLevel': ('src.notification.alert_dispatcher', 'AlertLevel'),
    'CallbackTokenPayload': ('src.notification.interactive_telegram_ops_bot', 'CallbackTokenPayload'),
    'ChannelType': ('src.notification.alert_dispatcher', 'ChannelType'),
    'InteractiveOpsBot': ('src.notification.interactive_telegram_ops_bot', 'InteractiveOpsBot'),
    'InteractiveTelegramOpsBot': ('src.notification.interactive_telegram_ops_bot', 'InteractiveTelegramOpsBot'),
    'MultiChannelAlertDispatcher': ('src.notification.alert_dispatcher', 'MultiChannelAlertDispatcher'),
    'MultiChannelNotifier': ('src.notification.alert_dispatcher', 'MultiChannelNotifier'),
    'NotificationDispatcher': ('src.notification.alert_dispatcher', 'NotificationDispatcher'),
    'Phase106AlertDispatcher': ('src.notification.alert_dispatcher', 'Phase106AlertDispatcher'),
    'Phase112TelegramOpsBot': ('src.notification.interactive_telegram_ops_bot', 'Phase112TelegramOpsBot'),
    'TelegramOpsBot': ('src.notification.interactive_telegram_ops_bot', 'TelegramOpsBot'),
    'TelegramOpsCommandResult': ('src.notification.interactive_telegram_ops_bot', 'TelegramOpsCommandResult'),
    'TwoWayTelegramBot': ('src.notification.interactive_telegram_ops_bot', 'TwoWayTelegramBot'),
}


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = target
    value = getattr(importlib.import_module(mod_name), attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals().keys()) | set(__all__))


__all__ = [
    'AlertDispatcher',
    'MultiChannelAlertDispatcher',
    'NotificationDispatcher',
    'MultiChannelNotifier',
    'Phase106AlertDispatcher',
    'AlertLevel',
    'ChannelType',
    'InteractiveTelegramOpsBot',
    'TelegramOpsBot',
    'InteractiveOpsBot',
    'TwoWayTelegramBot',
    'Phase112TelegramOpsBot',
    'TelegramOpsCommandResult',
    'CallbackTokenPayload',
]
