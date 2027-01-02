"""
Broker Abstraction, Direct Market Access & Kernel-Bypass Network Transport Package.

Only KISBrokerConnector / LSBrokerConnector implement real HTTP REST/WebSocket broker calls.
Modules listed in SIMULATOR_ONLY_BROKER_MODULES are in-memory research simulators only.

Uses PEP 562 lazy exports so lightweight consumers do not eagerly pull in heavy submodules.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

# Phase 2 explicit separation: modules below are in-memory research simulators (no live sockets/NIC drivers).
# Only KISBrokerConnector / LSBrokerConnector implement real HTTP REST/WebSocket broker calls.
SIMULATOR_ONLY_BROKER_MODULES: tuple[str, ...] = (
    "ebpf_xdp_order_router",
    "pcie_dma_trading_engine",
    "sub_nano_dma_broker_gateway",
    "kernel_bypass_transport",
    "kernel_bypass_routing_gateway",
    "synthetic_dark_pool",
    "simulated_broker",
)
LIVE_REST_BROKER_MODULES: tuple[str, ...] = (
    "kis_broker_connector",
    "ls_broker_connector",
)

if TYPE_CHECKING:
    from src.broker.base_connector import (
        AccountBalanceSnapshot,
        BaseBrokerConnector,
        BrokerResponse,
        ConnectedState,
        ExecutionNotice,
        MarketTradeTick,
        OrderbookDepth,
        OrderbookLevel,
        PositionSnapshot,
        TokenBucketRateLimiter,
    )
    from src.broker.daishin import DaishinConnector
    from src.broker.ebpf_xdp_order_router import (
        AntiLatencyJitterEngine,
        CancelOnDisconnectWatchdog,
        EBPFBrokerSession,
        EBPFXDPOrderRouter,
        HardwareTimestampTelemetry,
        MultiBrokerSessionFailover,
        OrderStateReconciler,
        SPSCDescriptorRingQueue,
        SyntheticMidpointCrossingEngine,
        XDPAction,
        XDPDescriptor,
        XDPDriverMode,
        XDPOrderPacket,
        XDPRoutingVenue,
        XDPUMEMRingBuffer,
    )
    from src.broker.event_driven_multi_broker_bridge import (
        BridgeEvent,
        BridgeEventType,
        BridgeOrderSide,
        BridgeOrderType,
        BridgeSessionState,
        BridgeTelemetry,
        BrokerProtocolType,
        BrokerSession,
        BrokerSessionConfig,
        EventDrivenMultiBrokerBridge,
        LocklessEventRingBuffer,
        ProtocolAdapter,
    )
    from src.broker.fix_protocol_engine import (
        FIX44Engine,
        FIXProtocolEngine,
    )
    from src.broker.hanwha import HanwhaConnector
    from src.broker.interactive_brokers import InteractiveBrokersConnector
    from src.broker.kernel_bypass_routing_gateway import (
        AFXDPKernelBypassGateway,
        GatewayExecutionTelemetry,
        HardwarePriority,
        KernelBypassOrderDescriptor,
        KernelBypassRoutingGateway,
        MultiVenueKernelBypassRouter,
        OrderSide,
        VenueCode,
        ZeroCopyDPDKRoutingGateway,
    )
    from src.broker.kernel_bypass_transport import (
        AFXDPRingQueue,
        AFXDPTransportEngine,
        BinaryLOBPacket,
        DPDKMockTransport,
        DescriptorRingQueue,
        FIXMessage,
        KernelBypassDMAEngine,
        KernelBypassTransport,
        KernelBypassTransportEngine,
        LOBMulticastPacket,
        PacketDescriptor,
        Phase109KernelBypassTransport,
        SPSCRingQueue,
        UMEMDescriptor,
        UMEMFramePool,
        UMEMMemoryPool,
        ZeroCopyDMATransport,
    )
    from src.broker.kis_broker_connector import (
        KISBrokerConnector,
        KISConnector,
        KoreaInvestmentOpenAPIConnector,
        Phase112KISConnector,
    )
    from src.broker.kiwoom import KiwoomConnector
    from src.broker.korea_investment import KoreaInvestmentConnector
    from src.broker.ls import LSConnector
    from src.broker.ls_broker_connector import (
        EBestXingConnector,
        LSBrokerConnector,
        LSOpenAPIConnector,
        LSSecuritiesConnector,
        Phase112LSConnector,
    )
    from src.broker.miraeasset import MiraeAssetConnector
    from src.broker.multi_broker_manager import (
        BrokerType,
        MultiBrokerManager,
    )
    from src.broker.nh import NHConnector
    from src.broker.pcie_dma_trading_engine import (
        BrokerID,
        EngineStatus,
        PCIE_ORDER_SIZE,
        PCIE_ORDER_STRUCT,
        PCIeBAR0Registers,
        PCIeDMARingBuffer,
        PCIeDMATradingEngine,
        PCIeOrderMessage,
        PriorityClass,
        fnv1a_32,
    )
    from src.broker.protocol import BrokerProtocol
    from src.broker.sub_nano_dma_broker_gateway import (
        BrokerState,
        DMAGatewayConfig,
        DMAOrder,
        DispatchReceipt,
        MemoryMappedRingBuffer,
        OrderType,
        SubNanoDMABrokerGateway,
    )
    from src.broker.unified_adapter import UnifiedBrokerAdapter

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    'AFXDPKernelBypassGateway': ('src.broker.kernel_bypass_routing_gateway', 'AFXDPKernelBypassGateway'),
    'AFXDPRingQueue': ('src.broker.kernel_bypass_transport', 'AFXDPRingQueue'),
    'AFXDPTransportEngine': ('src.broker.kernel_bypass_transport', 'AFXDPTransportEngine'),
    'AccountBalanceSnapshot': ('src.broker.base_connector', 'AccountBalanceSnapshot'),
    'AntiLatencyJitterEngine': ('src.broker.ebpf_xdp_order_router', 'AntiLatencyJitterEngine'),
    'BaseBrokerConnector': ('src.broker.base_connector', 'BaseBrokerConnector'),
    'BinaryLOBPacket': ('src.broker.kernel_bypass_transport', 'BinaryLOBPacket'),
    'BridgeEvent': ('src.broker.event_driven_multi_broker_bridge', 'BridgeEvent'),
    'BridgeEventType': ('src.broker.event_driven_multi_broker_bridge', 'BridgeEventType'),
    'BridgeOrderSide': ('src.broker.event_driven_multi_broker_bridge', 'BridgeOrderSide'),
    'BridgeOrderType': ('src.broker.event_driven_multi_broker_bridge', 'BridgeOrderType'),
    'BridgeSessionState': ('src.broker.event_driven_multi_broker_bridge', 'BridgeSessionState'),
    'BridgeTelemetry': ('src.broker.event_driven_multi_broker_bridge', 'BridgeTelemetry'),
    'BrokerID': ('src.broker.pcie_dma_trading_engine', 'BrokerID'),
    'BrokerProtocol': ('src.broker.protocol', 'BrokerProtocol'),
    'BrokerProtocolType': ('src.broker.event_driven_multi_broker_bridge', 'BrokerProtocolType'),
    'BrokerResponse': ('src.broker.base_connector', 'BrokerResponse'),
    'BrokerSession': ('src.broker.event_driven_multi_broker_bridge', 'BrokerSession'),
    'BrokerSessionConfig': ('src.broker.event_driven_multi_broker_bridge', 'BrokerSessionConfig'),
    'BrokerState': ('src.broker.sub_nano_dma_broker_gateway', 'BrokerState'),
    'BrokerType': ('src.broker.multi_broker_manager', 'BrokerType'),
    'CancelOnDisconnectWatchdog': ('src.broker.ebpf_xdp_order_router', 'CancelOnDisconnectWatchdog'),
    'ConnectedState': ('src.broker.base_connector', 'ConnectedState'),
    'DMAGatewayConfig': ('src.broker.sub_nano_dma_broker_gateway', 'DMAGatewayConfig'),
    'DMAOrder': ('src.broker.sub_nano_dma_broker_gateway', 'DMAOrder'),
    'DPDKMockTransport': ('src.broker.kernel_bypass_transport', 'DPDKMockTransport'),
    'DaishinConnector': ('src.broker.daishin', 'DaishinConnector'),
    'DescriptorRingQueue': ('src.broker.kernel_bypass_transport', 'DescriptorRingQueue'),
    'DispatchReceipt': ('src.broker.sub_nano_dma_broker_gateway', 'DispatchReceipt'),
    'EBPFBrokerSession': ('src.broker.ebpf_xdp_order_router', 'EBPFBrokerSession'),
    'EBPFXDPOrderRouter': ('src.broker.ebpf_xdp_order_router', 'EBPFXDPOrderRouter'),
    'EBestXingConnector': ('src.broker.ls_broker_connector', 'EBestXingConnector'),
    'EngineStatus': ('src.broker.pcie_dma_trading_engine', 'EngineStatus'),
    'EventDrivenMultiBrokerBridge': ('src.broker.event_driven_multi_broker_bridge', 'EventDrivenMultiBrokerBridge'),
    'ExecutionNotice': ('src.broker.base_connector', 'ExecutionNotice'),
    'FIX44Engine': ('src.broker.fix_protocol_engine', 'FIX44Engine'),
    'FIXMessage': ('src.broker.kernel_bypass_transport', 'FIXMessage'),
    'FIXProtocolEngine': ('src.broker.fix_protocol_engine', 'FIXProtocolEngine'),
    'GatewayExecutionTelemetry': ('src.broker.kernel_bypass_routing_gateway', 'GatewayExecutionTelemetry'),
    'HanwhaConnector': ('src.broker.hanwha', 'HanwhaConnector'),
    'HardwarePriority': ('src.broker.kernel_bypass_routing_gateway', 'HardwarePriority'),
    'HardwareTimestampTelemetry': ('src.broker.ebpf_xdp_order_router', 'HardwareTimestampTelemetry'),
    'InteractiveBrokersConnector': ('src.broker.interactive_brokers', 'InteractiveBrokersConnector'),
    'KISBrokerConnector': ('src.broker.kis_broker_connector', 'KISBrokerConnector'),
    'KISConnector': ('src.broker.kis_broker_connector', 'KISConnector'),
    'KernelBypassDMAEngine': ('src.broker.kernel_bypass_transport', 'KernelBypassDMAEngine'),
    'KernelBypassOrderDescriptor': ('src.broker.kernel_bypass_routing_gateway', 'KernelBypassOrderDescriptor'),
    'KernelBypassRoutingGateway': ('src.broker.kernel_bypass_routing_gateway', 'KernelBypassRoutingGateway'),
    'KernelBypassTransport': ('src.broker.kernel_bypass_transport', 'KernelBypassTransport'),
    'KernelBypassTransportEngine': ('src.broker.kernel_bypass_transport', 'KernelBypassTransportEngine'),
    'KiwoomConnector': ('src.broker.kiwoom', 'KiwoomConnector'),
    'KoreaInvestmentConnector': ('src.broker.korea_investment', 'KoreaInvestmentConnector'),
    'KoreaInvestmentOpenAPIConnector': ('src.broker.kis_broker_connector', 'KoreaInvestmentOpenAPIConnector'),
    'LOBMulticastPacket': ('src.broker.kernel_bypass_transport', 'LOBMulticastPacket'),
    'LSBrokerConnector': ('src.broker.ls_broker_connector', 'LSBrokerConnector'),
    'LSConnector': ('src.broker.ls', 'LSConnector'),
    'LSOpenAPIConnector': ('src.broker.ls_broker_connector', 'LSOpenAPIConnector'),
    'LSSecuritiesConnector': ('src.broker.ls_broker_connector', 'LSSecuritiesConnector'),
    'LocklessEventRingBuffer': ('src.broker.event_driven_multi_broker_bridge', 'LocklessEventRingBuffer'),
    'MarketTradeTick': ('src.broker.base_connector', 'MarketTradeTick'),
    'MemoryMappedRingBuffer': ('src.broker.sub_nano_dma_broker_gateway', 'MemoryMappedRingBuffer'),
    'MiraeAssetConnector': ('src.broker.miraeasset', 'MiraeAssetConnector'),
    'MultiBrokerManager': ('src.broker.multi_broker_manager', 'MultiBrokerManager'),
    'MultiBrokerSessionFailover': ('src.broker.ebpf_xdp_order_router', 'MultiBrokerSessionFailover'),
    'MultiVenueKernelBypassRouter': ('src.broker.kernel_bypass_routing_gateway', 'MultiVenueKernelBypassRouter'),
    'NHConnector': ('src.broker.nh', 'NHConnector'),
    'OrderSide': ('src.broker.kernel_bypass_routing_gateway', 'OrderSide'),
    'OrderStateReconciler': ('src.broker.ebpf_xdp_order_router', 'OrderStateReconciler'),
    'OrderType': ('src.broker.sub_nano_dma_broker_gateway', 'OrderType'),
    'OrderbookDepth': ('src.broker.base_connector', 'OrderbookDepth'),
    'OrderbookLevel': ('src.broker.base_connector', 'OrderbookLevel'),
    'PCIE_ORDER_SIZE': ('src.broker.pcie_dma_trading_engine', 'PCIE_ORDER_SIZE'),
    'PCIE_ORDER_STRUCT': ('src.broker.pcie_dma_trading_engine', 'PCIE_ORDER_STRUCT'),
    'PCIeBAR0Registers': ('src.broker.pcie_dma_trading_engine', 'PCIeBAR0Registers'),
    'PCIeDMARingBuffer': ('src.broker.pcie_dma_trading_engine', 'PCIeDMARingBuffer'),
    'PCIeDMATradingEngine': ('src.broker.pcie_dma_trading_engine', 'PCIeDMATradingEngine'),
    'PCIeOrderMessage': ('src.broker.pcie_dma_trading_engine', 'PCIeOrderMessage'),
    'PacketDescriptor': ('src.broker.kernel_bypass_transport', 'PacketDescriptor'),
    'Phase109KernelBypassTransport': ('src.broker.kernel_bypass_transport', 'Phase109KernelBypassTransport'),
    'Phase112KISConnector': ('src.broker.kis_broker_connector', 'Phase112KISConnector'),
    'Phase112LSConnector': ('src.broker.ls_broker_connector', 'Phase112LSConnector'),
    'PositionSnapshot': ('src.broker.base_connector', 'PositionSnapshot'),
    'PriorityClass': ('src.broker.pcie_dma_trading_engine', 'PriorityClass'),
    'ProtocolAdapter': ('src.broker.event_driven_multi_broker_bridge', 'ProtocolAdapter'),
    'SPSCDescriptorRingQueue': ('src.broker.ebpf_xdp_order_router', 'SPSCDescriptorRingQueue'),
    'SPSCRingQueue': ('src.broker.kernel_bypass_transport', 'SPSCRingQueue'),
    'SubNanoDMABrokerGateway': ('src.broker.sub_nano_dma_broker_gateway', 'SubNanoDMABrokerGateway'),
    'SyntheticMidpointCrossingEngine': ('src.broker.ebpf_xdp_order_router', 'SyntheticMidpointCrossingEngine'),
    'TokenBucketRateLimiter': ('src.broker.base_connector', 'TokenBucketRateLimiter'),
    'UMEMDescriptor': ('src.broker.kernel_bypass_transport', 'UMEMDescriptor'),
    'UMEMFramePool': ('src.broker.kernel_bypass_transport', 'UMEMFramePool'),
    'UMEMMemoryPool': ('src.broker.kernel_bypass_transport', 'UMEMMemoryPool'),
    'UnifiedBrokerAdapter': ('src.broker.unified_adapter', 'UnifiedBrokerAdapter'),
    'VenueCode': ('src.broker.kernel_bypass_routing_gateway', 'VenueCode'),
    'XDPAction': ('src.broker.ebpf_xdp_order_router', 'XDPAction'),
    'XDPDescriptor': ('src.broker.ebpf_xdp_order_router', 'XDPDescriptor'),
    'XDPDriverMode': ('src.broker.ebpf_xdp_order_router', 'XDPDriverMode'),
    'XDPOrderPacket': ('src.broker.ebpf_xdp_order_router', 'XDPOrderPacket'),
    'XDPRoutingVenue': ('src.broker.ebpf_xdp_order_router', 'XDPRoutingVenue'),
    'XDPUMEMRingBuffer': ('src.broker.ebpf_xdp_order_router', 'XDPUMEMRingBuffer'),
    'ZeroCopyDMATransport': ('src.broker.kernel_bypass_transport', 'ZeroCopyDMATransport'),
    'ZeroCopyDPDKRoutingGateway': ('src.broker.kernel_bypass_routing_gateway', 'ZeroCopyDPDKRoutingGateway'),
    'fnv1a_32': ('src.broker.pcie_dma_trading_engine', 'fnv1a_32'),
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
    'SubNanoDMABrokerGateway',
    'DMAGatewayConfig',
    'DMAOrder',
    'BrokerState',
    'OrderSide',
    'OrderType',
    'DispatchReceipt',
    'MemoryMappedRingBuffer',
    'BaseBrokerConnector',
    'KISBrokerConnector',
    'KoreaInvestmentOpenAPIConnector',
    'KISConnector',
    'Phase112KISConnector',
    'LSBrokerConnector',
    'LSSecuritiesConnector',
    'EBestXingConnector',
    'LSOpenAPIConnector',
    'Phase112LSConnector',
    'OrderbookLevel',
    'OrderbookDepth',
    'MarketTradeTick',
    'ExecutionNotice',
    'PositionSnapshot',
    'AccountBalanceSnapshot',
    'TokenBucketRateLimiter',
    'ConnectedState',
    'BrokerResponse',
    'UnifiedBrokerAdapter',
    'BrokerProtocol',
    'BrokerType',
    'MultiBrokerManager',
    'DaishinConnector',
    'HanwhaConnector',
    'KiwoomConnector',
    'KoreaInvestmentConnector',
    'LSConnector',
    'MiraeAssetConnector',
    'NHConnector',
    'InteractiveBrokersConnector',
    'FIXProtocolEngine',
    'FIX44Engine',
    'KernelBypassTransportEngine',
    'KernelBypassTransport',
    'KernelBypassDMAEngine',
    'AFXDPTransportEngine',
    'DPDKMockTransport',
    'ZeroCopyDMATransport',
    'Phase109KernelBypassTransport',
    'UMEMMemoryPool',
    'UMEMFramePool',
    'PacketDescriptor',
    'UMEMDescriptor',
    'DescriptorRingQueue',
    'SPSCRingQueue',
    'AFXDPRingQueue',
    'LOBMulticastPacket',
    'BinaryLOBPacket',
    'FIXMessage',
    'EventDrivenMultiBrokerBridge',
    'BridgeEvent',
    'BridgeEventType',
    'BrokerProtocolType',
    'BridgeSessionState',
    'BridgeOrderSide',
    'BridgeOrderType',
    'BrokerSessionConfig',
    'BrokerSession',
    'ProtocolAdapter',
    'LocklessEventRingBuffer',
    'BridgeTelemetry',
    'EBPFXDPOrderRouter',
    'XDPOrderPacket',
    'XDPDescriptor',
    'SPSCDescriptorRingQueue',
    'XDPUMEMRingBuffer',
    'SyntheticMidpointCrossingEngine',
    'AntiLatencyJitterEngine',
    'CancelOnDisconnectWatchdog',
    'OrderStateReconciler',
    'EBPFBrokerSession',
    'MultiBrokerSessionFailover',
    'HardwareTimestampTelemetry',
    'XDPAction',
    'XDPDriverMode',
    'XDPRoutingVenue',
]
