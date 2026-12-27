"""Kill Switch — 실거래 즉시 중단 게이트.

운영자가 트레이딩 시스템을 즉시 정지시킬 수 있는 3중 안전장치:

1. 파일 기반:  프로젝트 루트(``KILL_SWITCH`` 파일)에 ``KILL_SWITCH`` 파일 생성 → 모든 신규 주문 차단.
2. 환경변수:   ``KILL_SWITCH=1`` (또는 true/yes) → 동일 효과.
3. API:        ``kill_switch.engage(reason)`` / ``disengage()`` — 동작 중 프로그래밍 방식 정지.

킬 스위치가 활성화되면:
- ``ExecutionOMSEngine.generate_order_plan`` → 신규 주문 계획 생성 차단
- ``TradeExecutor.execute`` → 매수/매도 신규 실행 차단 (포지션 청산 지시는 ``force_liquidate=True``로만 허용)
- 파이프라인 검증 단계에서 상태 로그 기록

활성화 상태는 ``kill_switch_state.json`` 에 기록되어 운영자가 원인을 추적할 수 있다.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
KILL_SWITCH_FILE = _PROJECT_ROOT / "KILL_SWITCH"
WORKSPACE_KILL_SWITCH_FILE = _PROJECT_ROOT / "KILL_SWITCH"
STATE_FILE = _PROJECT_ROOT / "kill_switch_state.json"

_TRUTHY = {"1", "true", "yes", "on"}


def _candidate_files() -> list[Path]:
    paths = [KILL_SWITCH_FILE, WORKSPACE_KILL_SWITCH_FILE]
    env_ks = os.getenv("KILL_SWITCH_PATH", "").strip()
    if env_ks:
        paths.append(Path(env_ks))
    return list({p.resolve() for p in paths})


def _effective_state_file() -> Path:
    env_sf = os.getenv("KILL_SWITCH_STATE_FILE", "").strip()
    return Path(env_sf) if env_sf else STATE_FILE


def _file_engaged() -> bool:
    for kf in _candidate_files():
        try:
            if kf.exists():
                return True
        except Exception:
            pass
    return False


def _env_engaged() -> bool:
    val = os.getenv("KILL_SWITCH", "").strip().lower()
    return val in _TRUTHY


def is_kill_switch_active() -> bool:
    """True이면 시스템 전체가 주문을 거부해야 한다."""
    return _file_engaged() or _env_engaged()


def is_order_blocked(*, side: str = "BUY", force_liquidate: bool = False) -> bool:
    """Return True if the kill switch blocks this order.

    Only explicit risk-reducing SELL/LIQUIDATE orders with ``force_liquidate=True``
    may bypass an engaged kill switch.
    """
    if not is_kill_switch_active():
        return False
    norm_side = str(side or "").strip().upper()
    if bool(force_liquidate) and (norm_side in ("SELL", "LIQUIDATE", "CLOSE") or norm_side.startswith("SELL")):
        logger.warning("KILL SWITCH BYPASS PERMITTED for emergency force_liquidate side=%s.", norm_side)
        return False
    return True


def engage(reason: str = "") -> None:
    """프로그래밍 방식으로 킬 스위치를 켠다 (KILL_SWITCH 파일 생성)."""
    env_ks = os.getenv("KILL_SWITCH_PATH", "").strip()
    target = Path(env_ks) if env_ks else KILL_SWITCH_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.touch(exist_ok=True)
    _write_state("engaged", reason or "programmatic engage()")
    logger.critical("KILL SWITCH ENGAGED: all order generation/execution blocked. reason=%s", reason)


def disengage() -> None:
    """킬 스위치를 해제한다 (KILL_SWITCH 파일 삭제)."""
    for kf in _candidate_files():
        try:
            kf.unlink(missing_ok=True)
        except OSError as e:
            logger.warning(f"KILL_SWITCH file removal failed for {kf}: {e}")
    _write_state("disengaged", "")
    logger.warning("KILL SWITCH DISENGAGED: order generation/execution re-enabled.")


def get_state() -> dict[str, Any]:
    """현재 킬 스위치 상태 딕셔너리."""
    sf = _effective_state_file()
    try:
        if sf.exists():
            with open(sf, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return data
    except Exception as e:
        logger.debug(f"kill_switch_state read failed: {e}")
    return {}


def _write_state(status: str, reason: str) -> None:
    from datetime import datetime

    sf = _effective_state_file()
    env_ks = os.getenv("KILL_SWITCH_PATH", "").strip()
    kf = Path(env_ks) if env_ks else KILL_SWITCH_FILE
    tmp_state = sf.with_suffix(".tmp.json")
    try:
        payload = {
            "status": status,
            "reason": reason,
            "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "file": str(kf),
        }
        sf.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp_state, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        tmp_state.replace(sf)
    except Exception as e:
        if tmp_state.exists():
            try:
                tmp_state.unlink()
            except Exception:
                pass
        logger.debug(f"kill_switch_state write failed: {e}")
