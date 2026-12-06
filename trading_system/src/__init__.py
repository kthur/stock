"""
trading_system/src/__init__.py
Canonical Proxy Forwarder for Single-Tree Architecture.

This package dynamically routes all submodules to the root `src` package,
establishing a single source of truth across the repository.
"""
from __future__ import annotations

import os
import sys

_root_src = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "src"))
_root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

if _root_dir not in sys.path:
    sys.path.insert(0, _root_dir)
if _root_src not in sys.path:
    sys.path.insert(0, _root_src)

__path__ = [_root_src]
