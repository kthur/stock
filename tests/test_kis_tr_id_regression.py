"""KIS 연동 회귀 테스트 (2026-12-18 수정).

- 구 주문 TR(0801/0802/0803) 사용 금지, 신 TR(0011/0012/0013) 사용
- 모의 매도에도 매수 TR이 나가던 연산자 우선순위 버그 재발 방지
- 모의 WebSocket 포트 31000
- 신 규격 필수 필드 EXCG_ID_DVSN_CD 포함
- 계좌번호 8자리 입력 시 상품코드를 마지막 2자리로 잘못 쓰지 않음
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONNECTOR = (ROOT / "src" / "broker" / "kis_broker_connector.py").read_text(encoding="utf-8")
LEGACY = (ROOT / "src" / "broker" / "korea_investment.py").read_text(encoding="utf-8")


def test_no_legacy_order_tr_ids():
    for src in (CONNECTOR, LEGACY):
        for old in ("0801U", "0802U", "0803U"):
            assert old not in src


def test_new_order_tr_ids_present():
    assert "TTC0012U" in CONNECTOR and "TTC0011U" in CONNECTOR
    assert "TTC0013U" in CONNECTOR
    assert "VTTC0012U" in LEGACY and "TTTC0011U" in LEGACY


def test_mock_sell_not_forced_to_buy_tr():
    # 버그였던 한 줄 식이 다시 들어오면 실패
    assert '"VTTC0802U" if self.use_mock else' not in CONNECTOR
    assert '_prefix = "V" if self.use_mock else "T"' in CONNECTOR


def test_mock_websocket_port():
    assert 'MOCK_WS_URL = "ws://ops.koreainvestment.com:31000"' in CONNECTOR


def test_exchange_field_in_order_bodies():
    assert CONNECTOR.count('"EXCG_ID_DVSN_CD"') >= 3  # 주문/정정/취소
    assert LEGACY.count('"EXCG_ID_DVSN_CD"') >= 2


def test_account_split_helper():
    assert "def _account_parts" in CONNECTOR
    assert '(self.account_number or "")[-2:]' not in CONNECTOR
