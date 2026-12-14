"""
패스 필터링 관련 공용 상수/헬퍼 (scheduler / conflict_resolver / exporter / UI가 함께 사용)

[배경]
예전에는 "최소 앙각"이 AOS/LOS를 계산하는 기준 자체였습니다 (그 앙각을 넘는 구간만 패스로 잡힘).
이제는 AOS/LOS를 항상 지평선(앙각 0°) 기준으로 계산하고, 사용자가 설정한 최소 앙각은
"그 패스를 후보로 인정할지 거르는 필터"로만 사용합니다. 그래서 필터에 걸린 패스도
목록에는 남아 있어야 하고(상태로 사유 표시), 원하면 화면에서 숨길 수 있습니다.

필터로 제외된 패스는 아래 상태 문자열 중 하나를 가집니다.
"""

STATUS_SHIFT_BLOCKED = "Shift Hours Blocked"        # 근무시간 밖
STATUS_LOW_ELEVATION = "Low Elevation Filtered"      # 최대 고도각이 설정한 최소 앙각 미만
STATUS_SHORT_DURATION = "Short Duration Filtered"    # 지속시간이 설정한 최소 지속시간 미만

# 패스 계산 단계에서 이미 확정된 필터 (이후 콜백으로 다시 평가할 수 없는 것들)
CALC_STAGE_FILTERED_STATUSES = {STATUS_LOW_ELEVATION, STATUS_SHORT_DURATION}

FILTERED_STATUSES = CALC_STAGE_FILTERED_STATUSES | {STATUS_SHIFT_BLOCKED}


def is_filtered_pass(p):
    """필터(근무시간/앙각/지속시간)에 걸려 제외된 패스인지 여부."""
    return p.get('status') in FILTERED_STATUSES


def is_hidden_when_hide_filtered(p):
    """'필터 제외 패스 숨기기'가 켜져 있을 때 화면에서 숨겨질 패스인지.
    필터에 걸렸더라도 사용자가 직접 선택(selected=True)한 패스는 계속 보여줍니다."""
    return is_filtered_pass(p) and not p.get('selected', False)
