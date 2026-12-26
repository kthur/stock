"""
Broker Abstraction, Direct Market Access & Kernel-Bypass Network Transport Package
Phase 112 (Release R128 / v119 Production Master, Feature F530)

Provides unified connectivity across domestic and global institutional brokers:
  - Native OpenAPI Connectors: Korea Investment & Securities (KIS) & LS Securities (eBest Xing)
    REST & Real-Time WebSocket DMA interfaces with 10-level orderbook depth and OAuth token lifecycle.
  - Multi-Venue Execution: Kiwoom, Daishin, Hanwha, Mirae Asset, NH, Interactive Brokers (IBKR), FIX 4.4 DMA.
  - Kernel-Bypass Transport: DPDK/AF_XDP Mock DMA transport engine with UMEM memory pools,
    zero-copy FIX 4.4, binary LOB multicast, and sub-microsecond descriptor ring queues.
"""

from __future__ import annotations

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

# Base Connector & Shared Data Models (Milestone 1 DIP Refactoring)
from .base_connector import (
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
# Unified Broker Adapter (Milestone 1 Interface Standardization)
from .unified_adapter import (
    UnifiedBrokerAdapter,
)
# Native OpenAPI Connectors (Phase 112 F530)
from .kis_broker_connector import (
    KISBrokerConnector,
    KISConnector,
    KoreaInvestmentOpenAPIConnector,
    Phase112KISConnector,
)
from .ls_broker_connector import (
    EBestXingConnector,
    LSBrokerConnector,
    LSOpenAPIConnector,
    LSSecuritiesConnector,
    Phase112LSConnector,
)

# Kernel-Bypass Transport Engine & related abstractions
try:
    from .kernel_bypass_transport import (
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
except ImportError:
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

# Institutional Multi-Broker Management & Protocol
try:
    from .protocol import BrokerProtocol
    from .multi_broker_manager import BrokerType, MultiBrokerManager
    from .daishin import DaishinConnector
    from .hanwha import HanwhaConnector
    from .kiwoom import KiwoomConnector
    from .korea_investment import KoreaInvestmentConnector
    from .ls import LSConnector
    from .miraeasset import MiraeAssetConnector
    from .nh import NHConnector
    from .interactive_brokers import InteractiveBrokersConnector
    from .fix_protocol_engine import FIXProtocolEngine, FIX44Engine
except ImportError:
    from src.broker.protocol import BrokerProtocol
    from src.broker.multi_broker_manager import BrokerType, MultiBrokerManager
    from src.broker.daishin import DaishinConnector
    from src.broker.hanwha import HanwhaConnector
    from src.broker.kiwoom import KiwoomConnector
    from src.broker.korea_investment import KoreaInvestmentConnector
    from src.broker.ls import LSConnector
    from src.broker.miraeasset import MiraeAssetConnector
    from src.broker.nh import NHConnector
    from src.broker.interactive_brokers import InteractiveBrokersConnector
    from src.broker.fix_protocol_engine import FIXProtocolEngine, FIX44Engine

# Phase 118 Sub-Nanosecond DMA Broker Gateway (F563)
try:
    from .sub_nano_dma_broker_gateway import (
        SubNanoDMABrokerGateway,
        DMAGatewayConfig,
        DMAOrder,
        BrokerState,
        OrderSide,
        OrderType,
        DispatchReceipt,
        MemoryMappedRingBuffer,
    )
except ImportError:
    try:
        from src.broker.sub_nano_dma_broker_gateway import (
            SubNanoDMABrokerGateway,
            DMAGatewayConfig,
            DMAOrder,
            BrokerState,
            OrderSide,
            OrderType,
            DispatchReceipt,
            MemoryMappedRingBuffer,
        )
    except ImportError:
        pass

__all__ = [
    # Phase 118 Sub-Nanosecond DMA Broker Gateway (F563)
    "SubNanoDMABrokerGateway",
    "DMAGatewayConfig",
    "DMAOrder",
    "BrokerState",
    "OrderSide",
    "OrderType",
    "DispatchReceipt",
    "MemoryMappedRingBuffer",
    # Phase 112 Native OpenAPI Connectors & Data Models
    "BaseBrokerConnector",
    "KISBrokerConnector",
    "KoreaInvestmentOpenAPIConnector",
    "KISConnector",
    "Phase112KISConnector",
    "LSBrokerConnector",
    "LSSecuritiesConnector",
    "EBestXingConnector",
    "LSOpenAPIConnector",
    "Phase112LSConnector",
    "OrderbookLevel",
    "OrderbookDepth",
    "MarketTradeTick",
    "ExecutionNotice",
    "PositionSnapshot",
    "AccountBalanceSnapshot",
    "TokenBucketRateLimiter",
    "ConnectedState",
    "BrokerResponse",
    # Institutional Multi-Broker Infrastructure
    "UnifiedBrokerAdapter",
    "BrokerProtocol",
    "BrokerType",
    "MultiBrokerManager",
    "DaishinConnector",
    "HanwhaConnector",
    "KiwoomConnector",
    "KoreaInvestmentConnector",
    "LSConnector",
    "MiraeAssetConnector",
    "NHConnector",
    "InteractiveBrokersConnector",
    "FIXProtocolEngine",
    "FIX44Engine",
    # Kernel-Bypass DPDK/AF_XDP Mock DMA Infrastructure
    "KernelBypassTransportEngine",
    "KernelBypassTransport",
    "KernelBypassDMAEngine",
    "AFXDPTransportEngine",
    "DPDKMockTransport",
    "ZeroCopyDMATransport",
    "Phase109KernelBypassTransport",
    "UMEMMemoryPool",
    "UMEMFramePool",
    "PacketDescriptor",
    "UMEMDescriptor",
    "DescriptorRingQueue",
    "SPSCRingQueue",
    "AFXDPRingQueue",
    "LOBMulticastPacket",
    "BinaryLOBPacket",
    "FIXMessage",
    # Sub-Microsecond Multi-Broker Event-Driven Bridge (Phase 119 F568)
    "EventDrivenMultiBrokerBridge",
    "BridgeEvent",
    "BridgeEventType",
    "BrokerProtocolType",
    "BridgeSessionState",
    "BridgeOrderSide",
    "BridgeOrderType",
    "BrokerSessionConfig",
    "BrokerSession",
    "ProtocolAdapter",
    "LocklessEventRingBuffer",
    "BridgeTelemetry",
    # Ultra-Low Latency Kernel Bypass eBPF/XDP Router (Phase 120 F573)
    "EBPFXDPOrderRouter",
    "XDPOrderPacket",
    "XDPDescriptor",
    "SPSCDescriptorRingQueue",
    "XDPUMEMRingBuffer",
    "SyntheticMidpointCrossingEngine",
    "AntiLatencyJitterEngine",
    "CancelOnDisconnectWatchdog",
    "OrderStateReconciler",
    "EBPFBrokerSession",
    "MultiBrokerSessionFailover",
    "HardwareTimestampTelemetry",
    "XDPAction",
    "XDPDriverMode",
    "XDPRoutingVenue",
]

# Event-Driven Multi-Broker Bridge (Phase 119 F568)
try:
    from .event_driven_multi_broker_bridge import (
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
except ImportError:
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

# Ultra-Low Latency Kernel Bypass eBPF/XDP Router (Phase 120 F573)
try:
    from .ebpf_xdp_order_router import (
        EBPFXDPOrderRouter,
        XDPOrderPacket,
        XDPDescriptor,
        SPSCDescriptorRingQueue,
        XDPUMEMRingBuffer,
        SyntheticMidpointCrossingEngine,
        AntiLatencyJitterEngine,
        CancelOnDisconnectWatchdog,
        OrderStateReconciler,
        EBPFBrokerSession,
        MultiBrokerSessionFailover,
        HardwareTimestampTelemetry,
        XDPAction,
        XDPDriverMode,
        XDPRoutingVenue,
    )
except ImportError:
    from src.broker.ebpf_xdp_order_router import (
        EBPFXDPOrderRouter,
        XDPOrderPacket,
        XDPDescriptor,
        SPSCDescriptorRingQueue,
        XDPUMEMRingBuffer,
        SyntheticMidpointCrossingEngine,
        AntiLatencyJitterEngine,
        CancelOnDisconnectWatchdog,
        OrderStateReconciler,
        EBPFBrokerSession,
        MultiBrokerSessionFailover,
        HardwareTimestampTelemetry,
        XDPAction,
        XDPDriverMode,
        XDPRoutingVenue,
    )

# FPGA-Emulated PCIe DMA Trading Engine (Phase 121 F578)
try:
    from .pcie_dma_trading_engine import (
        PCIeDMATradingEngine,
        PCIeOrderMessage,
        PCIeBAR0Registers,
        PCIeDMARingBuffer,
        PriorityClass,
        EngineStatus,
        BrokerID,
        fnv1a_32,
        PCIE_ORDER_STRUCT,
        PCIE_ORDER_SIZE,
    )
except ImportError:
    from src.broker.pcie_dma_trading_engine import (
        PCIeDMATradingEngine,
        PCIeOrderMessage,
        PCIeBAR0Registers,
        PCIeDMARingBuffer,
        PriorityClass,
        EngineStatus,
        BrokerID,
        fnv1a_32,
        PCIE_ORDER_STRUCT,
        PCIE_ORDER_SIZE,
    )

# Phase 122 Kernel-Bypass Routing Gateway (F583)
try:
    from .kernel_bypass_routing_gateway import (
        KernelBypassRoutingGateway,
        AFXDPKernelBypassGateway,
        ZeroCopyDPDKRoutingGateway,
        MultiVenueKernelBypassRouter,
        KernelBypassOrderDescriptor,
        GatewayExecutionTelemetry,
        VenueCode,
        HardwarePriority,
        OrderSide,
    )
except ImportError:
    try:
        from src.broker.kernel_bypass_routing_gateway import (
            KernelBypassRoutingGateway,
            AFXDPKernelBypassGateway,
            ZeroCopyDPDKRoutingGateway,
            MultiVenueKernelBypassRouter,
            KernelBypassOrderDescriptor,
            GatewayExecutionTelemetry,
            VenueCode,
            HardwarePriority,
            OrderSide,
        )
    except ImportError:
        pass


