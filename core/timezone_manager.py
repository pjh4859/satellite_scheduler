from datetime import datetime, timedelta, timezone

KST_TZ = timezone(timedelta(hours=9))


def to_kst_string(value):
    """
    UTC 시각(datetime 또는 "YYYY-MM-DD HH:MM:SS" / ISO 문자열)을 KST 문자열
    "YYYY-MM-DD HH:MM:SS"로 변환합니다. 내보내기(CSV/Excel/YAML)와 Tab3처럼
    시각을 문자열로 들고 있는 곳에서 공용으로 사용합니다. 해석할 수 없으면 빈 문자열.
    naive datetime / 문자열은 UTC로 간주합니다 (이 프로그램의 모든 내부 시각은 UTC 기준).
    """
    if value is None or value == "":
        return ""
    dt = value
    if not isinstance(dt, datetime):
        text = str(value).strip().replace("T", " ").replace("Z", "")
        dt = None
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S.%f"):
            try:
                dt = datetime.strptime(text.split("+")[0].strip(), fmt)
                break
            except ValueError:
                continue
        if dt is None:
            return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(KST_TZ).strftime("%Y-%m-%d %H:%M:%S")


class TimezoneManager:
    # 화면 표시 방식: "UTC" / "KST" / "UTC+KST"(UTC 옆에 KST 열을 함께 표시)
    DISPLAY_MODES = ("UTC", "KST", "UTC+KST")

    def __init__(self):
        self._current_tz = "UTC"  # "UTC" or "KST" (간트/분석 차트 등 단일 시간축 기준)
        self._show_kst_alongside = False  # True면 표/내보내기에 UTC와 KST를 나란히 표시

    @property
    def current_tz(self):
        return self._current_tz

    def set_timezone(self, tz_str):
        if tz_str in ["UTC", "KST"]:
            self._current_tz = tz_str

    # --- 💡 UTC + KST 동시 표시 모드 -------------------------------------------------
    # "UTC+KST"는 단일 타임존 값이 아니라 "UTC를 기준으로 두고 KST 열을 추가로 보여주는" 모드입니다.
    # 그래서 current_tz는 "UTC"로 유지되고(간트/분석 차트 등은 그대로 UTC 시간축을 사용),
    # 표와 내보내기만 이 플래그를 보고 KST 열을 더 만듭니다.
    @property
    def show_kst_alongside(self):
        return self._show_kst_alongside

    @property
    def display_mode(self):
        return "UTC+KST" if self._show_kst_alongside else self._current_tz

    def set_display_mode(self, mode):
        if mode == "UTC+KST":
            self._current_tz = "UTC"
            self._show_kst_alongside = True
        elif mode in ("UTC", "KST"):
            self._current_tz = mode
            self._show_kst_alongside = False

    def format_utc(self, dt):
        if dt is None:
            return "-"
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    def format_kst(self, dt):
        if dt is None:
            return "-"
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(KST_TZ).strftime("%Y-%m-%d %H:%M:%S KST")

    def format_datetime(self, dt):
        """dt(datetime 객체)를 현재 설정된 타임존 문자열로 변환하여 반환"""
        if dt is None:
            return "-"
        
        # dt가 timezone 정보가 없는 naive인 경우 UTC 기준 가정
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
            
        if self._current_tz == "KST":
            kst_dt = dt.astimezone(timezone(timedelta(hours=9)))
            return kst_dt.strftime("%Y-%m-%d %H:%M:%S KST")
        else:
            utc_dt = dt.astimezone(timezone.utc)
            return utc_dt.strftime("%Y-%m-%d %H:%M:%S UTC")

    def convert_dt(self, dt):
        """dt 객체를 현재 타임존 시간대의 datetime 객체로 변환"""
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
            
        if self._current_tz == "KST":
            return dt.astimezone(timezone(timedelta(hours=9)))
        else:
            return dt.astimezone(timezone.utc)


tz_manager = TimezoneManager()