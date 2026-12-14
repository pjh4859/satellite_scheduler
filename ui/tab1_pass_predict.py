import os
from datetime import datetime, timedelta, timezone, time, date

from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QListWidget, 
                             QDateTimeEdit, QSpinBox, QPushButton, QTableWidget, 
                             QTableWidgetItem, QLabel, QFileDialog, QHeaderView, QMessageBox, 
                             QInputDialog, QDialog, QListWidgetItem, QDialogButtonBox, QCheckBox,
                             QRadioButton, QGroupBox, QComboBox, QProgressBar, QApplication)
from PyQt6.QtCore import Qt, QUrl, QDateTime, QTimer
from PyQt6.QtGui import QColor, QFont, QDesktopServices

from core.scheduler import (parse_tle_from_dir, parse_stations_from_dir, calculate_passes,
                             build_capacity_lookup, find_capacity_overflow, compute_time_weighted_avg_capacity)
from core.exporter import export_to_csv, export_to_yaml, export_to_excel_with_color
from core.tle_fetcher import search_satellites_from_celestrak, download_tle_by_norad_id
from core.config_manager import config_manager
from core.timezone_manager import tz_manager
from core.timezone_manager import to_kst_string
from core.pass_filters import is_filtered_pass, is_hidden_when_hide_filtered

DUAL_TZ_TEXT = "UTC + KST (동시 표시)"
from core.schedule_processor import assign_conflict_groups
from core.conflict_resolver import resolve_conflicts

from ui.dialog_tle_generator import TleFromSepVectorDialog
from ui.dialog_gantt_chart import GanttChartDialog
from ui.dialog_equalize_rules import EqualizeRuleDialog
from ui.dialog_shift_rules import ShiftRuleDialog
from ui.tab1_file_loader import ExternalScheduleLoader
from ui.dialog_orbit_map import OrbitMapDialog
from ui.dialog_conflict_solver import ConflictSolverDialog
from ui.dialog_analytics import AnalyticsDashboardDialog
from ui.dialog_station_manager import StationManagerDialog
from ui.dialog_antenna_overrides import AntennaOverrideDialog

class PassPredictTab(QWidget):
    def __init__(self, main_app):
        super().__init__()
        self.main_app = main_app
        self.tle_dir = "tle"
        self.stations_dir = "stations"
        self.plans_dir = "plans"
        self.pass_output_dir = "pass_output"
        self.color_mode = "STATION"
        
        self.equalize_target_sats = None
        self.min_pass_targets = {}
        self.max_pass_targets = {}
        self.shift_hours_rules = []
        self.shift_exempt_stations = []
        
        self.auto_resolve_weights = None
        self.auto_resolve_priorities = None
        self.auto_resolve_excluded_stations = []
        
        if not os.path.exists(self.pass_output_dir):
            os.makedirs(self.pass_output_dir)
        if not os.path.exists(self.plans_dir):
            os.makedirs(self.plans_dir)
            
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_countdown)
        self.timer.start(1000)
            
        self.init_ui()
        self.refresh_tle_files()
        self.refresh_stations()
        self.restore_settings()

    def init_ui(self):
        layout = QHBoxLayout(self)
        left_panel = QVBoxLayout()
        
        # 1. TLE 파일 목록
        left_panel.addWidget(QLabel("<b>1. Detected TLE Files:</b>"))
        self.tle_file_list = QListWidget()
        self.tle_file_list.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
        self.tle_file_list.itemSelectionChanged.connect(self.save_settings)
        left_panel.addWidget(self.tle_file_list)
        
        tle_btn_layout = QHBoxLayout()
        self.btn_refresh_tle = QPushButton("Refresh")
        self.btn_refresh_tle.clicked.connect(self.refresh_tle_files)
        tle_btn_layout.addWidget(self.btn_refresh_tle)
        
        self.btn_open_tle_folder = QPushButton("📂 Open Folder")
        self.btn_open_tle_folder.clicked.connect(lambda: self.open_local_folder(self.tle_dir))
        tle_btn_layout.addWidget(self.btn_open_tle_folder)
        
        self.btn_fetch_tle = QPushButton("🌐 Fetch Online")
        self.btn_fetch_tle.setStyleSheet("font-weight: bold; color: #0D47A1;")
        self.btn_fetch_tle.clicked.connect(self.click_fetch_online_tle)
        tle_btn_layout.addWidget(self.btn_fetch_tle)

        self.btn_gen_vector_tle = QPushButton("🚀 TLE from Sep Vector")
        self.btn_gen_vector_tle.setStyleSheet("font-weight: bold; color: #E65100;")
        self.btn_gen_vector_tle.clicked.connect(self.click_generate_tle_from_vector)
        tle_btn_layout.addWidget(self.btn_gen_vector_tle)
        left_panel.addLayout(tle_btn_layout)
        
        # 2. 지상국 목록
        left_panel.addWidget(QLabel("<b>2. Detected Ground Stations:</b>"))
        self.gs_list = QListWidget()
        self.gs_list.setSelectionMode(QListWidget.SelectionMode.MultiSelection)
        self.gs_list.itemSelectionChanged.connect(self.save_settings)
        left_panel.addWidget(self.gs_list)
        
        gs_btn_layout = QHBoxLayout()
        self.btn_refresh_gs = QPushButton("Refresh")
        self.btn_refresh_gs.clicked.connect(self.refresh_stations)
        gs_btn_layout.addWidget(self.btn_refresh_gs)
        
        self.btn_open_gs_folder = QPushButton("📂 Open Folder")
        self.btn_open_gs_folder.clicked.connect(lambda: self.open_local_folder(self.stations_dir))
        gs_btn_layout.addWidget(self.btn_open_gs_folder)

        # 💡 [M1 UI 노출] 텍스트 파일을 직접 안 만져도 RX/TX 안테나 대수를 설정할 수 있는 관리 화면
        self.btn_manage_stations = QPushButton("🛰️ Manage Stations")
        self.btn_manage_stations.setStyleSheet("font-weight: bold; color: #1B5E20;")
        self.btn_manage_stations.clicked.connect(self.click_manage_stations)
        gs_btn_layout.addWidget(self.btn_manage_stations)

        # 💡 [안테나 점검 일정 지원] 지상국 안테나의 일시적 용량 변경(점검 등)을 관리하는 화면
        self.btn_manage_antenna_overrides = QPushButton("🔧 Maintenance Schedule")
        self.btn_manage_antenna_overrides.setStyleSheet("font-weight: bold; color: #E65100;")
        self.btn_manage_antenna_overrides.clicked.connect(self.click_manage_antenna_overrides)
        gs_btn_layout.addWidget(self.btn_manage_antenna_overrides)
        left_panel.addLayout(gs_btn_layout)

        # 💡 [사용성 개선] 등록된 점검 일정 중 몇 개가 "지금 이 순간" 진행 중인지 한눈에 보여줌
        self.lbl_antenna_override_status = QLabel("등록된 점검 일정 없음")
        self.lbl_antenna_override_status.setStyleSheet("color: #666666; font-size: 11px; padding-left: 2px;")
        left_panel.addWidget(self.lbl_antenna_override_status)
        
        # 3. 시간 설정
        left_panel.addWidget(QLabel("<b>3. Time Window (UTC):</b>"))
        now_utc_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        
        left_panel.addWidget(QLabel("Start Time:"))
        self.start_time_edit = QDateTimeEdit(now_utc_naive)
        self.start_time_edit.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.start_time_edit.setCalendarPopup(True)
        self.start_time_edit.dateTimeChanged.connect(self.save_settings)
        left_panel.addWidget(self.start_time_edit)
        
        left_panel.addWidget(QLabel("End Time:"))
        self.end_time_edit = QDateTimeEdit(now_utc_naive + timedelta(days=1))
        self.end_time_edit.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.end_time_edit.setCalendarPopup(True)
        self.end_time_edit.dateTimeChanged.connect(self.save_settings)
        left_panel.addWidget(self.end_time_edit)
        
        # 4. 필터 및 스케쥴링 규칙
        left_panel.addWidget(QLabel("<b>4. Filters & Scheduling Rules:</b>"))
        el_layout = QHBoxLayout()
        el_layout.addWidget(QLabel("Min El (deg):"))
        self.min_el_spin = QSpinBox()
        self.min_el_spin.setRange(0, 90)
        self.min_el_spin.setValue(5)
        self.min_el_spin.valueChanged.connect(self.save_settings)
        el_layout.addWidget(self.min_el_spin)
        left_panel.addLayout(el_layout)
        
        dur_layout = QHBoxLayout()
        dur_layout.addWidget(QLabel("Min Dur (sec):"))
        self.min_dur_spin = QSpinBox()
        self.min_dur_spin.setRange(0, 3600)
        self.min_dur_spin.setValue(300)
        self.min_dur_spin.valueChanged.connect(self.save_settings)
        dur_layout.addWidget(self.min_dur_spin)
        left_panel.addLayout(dur_layout)
        
        pass_no_layout = QHBoxLayout()
        pass_no_layout.addWidget(QLabel("Start Pass No.:"))
        self.start_pass_spin = QSpinBox()
        self.start_pass_spin.setRange(1, 99999)
        self.start_pass_spin.setValue(1)
        self.start_pass_spin.valueChanged.connect(self.save_settings)
        pass_no_layout.addWidget(self.start_pass_spin)
        left_panel.addLayout(pass_no_layout)

        self.chk_use_shift_hours = QCheckBox("Apply Shift Hours Filter (UTC)")
        self.chk_use_shift_hours.setChecked(False)
        self.chk_use_shift_hours.setStyleSheet("font-weight: bold; color: #0D47A1;")
        self.chk_use_shift_hours.toggled.connect(self.save_settings)
        left_panel.addWidget(self.chk_use_shift_hours)

        self.btn_open_shift_dialog = QPushButton("⚙️ Set Work Shift Hours (UTC)")
        self.btn_open_shift_dialog.setStyleSheet("background-color: #0288D1; color: white; font-weight: bold; margin-top: 1px; margin-bottom: 2px;")
        self.btn_open_shift_dialog.clicked.connect(self.click_open_shift_dialog)
        left_panel.addWidget(self.btn_open_shift_dialog)
        
        self.chk_equalize_sat = QCheckBox("Equalize Sat Allocation (Fairness)")
        self.chk_equalize_sat.setChecked(True)
        self.chk_equalize_sat.setStyleSheet("font-weight: bold; color: #1B5E20;")
        self.chk_equalize_sat.toggled.connect(self.save_settings)
        left_panel.addWidget(self.chk_equalize_sat)

        self.btn_open_equalize_dialog = QPushButton("⚙️ Set Allocation Target & Rules")
        self.btn_open_equalize_dialog.setStyleSheet("background-color: #388E3C; color: white; font-weight: bold; margin-top: 2px; margin-bottom: 2px;")
        self.btn_open_equalize_dialog.clicked.connect(self.click_open_equalize_dialog)
        left_panel.addWidget(self.btn_open_equalize_dialog)
        
        self.lbl_logic_desc = QLabel("<i>ℹ️ Shift Hours & Swarm fair distribution algorithm per satellite.</i>")
        self.lbl_logic_desc.setWordWrap(True)
        self.lbl_logic_desc.setStyleSheet("color: #555555; font-size: 11px; margin-bottom: 5px; margin-left: 15px;")
        left_panel.addWidget(self.lbl_logic_desc)
        
        self.btn_calculate = QPushButton("Calculate Pass Schedule")
        self.btn_calculate.setStyleSheet("background-color: #4CAF50; color: white; font-weight: bold; padding: 8px;")
        self.btn_calculate.clicked.connect(self.run_scheduling)
        left_panel.addWidget(self.btn_calculate)

        # 💡 [성능/UX 개선] 궤도 전파 진행률 표시줄. 평소엔 숨겨져 있다가 계산 중에만 나타남.
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%p%  (%v / %m 위성 완료)")
        left_panel.addWidget(self.progress_bar)
        layout.addLayout(left_panel, stretch=1)
        
        # ----------------------------------------------------------------------
        # 우측 패널
        # ----------------------------------------------------------------------
        right_panel = QVBoxLayout()
        
        top_tz_bar = QHBoxLayout()
        self.lbl_countdown = QLabel("⏳ Next Pass: No passes scheduled")
        self.lbl_countdown.setStyleSheet(
            "font-size: 13px; font-weight: bold; color: #0D47A1; "
            "background-color: #E3F2FD; padding: 6px 12px; border-radius: 4px;"
        )
        top_tz_bar.addWidget(self.lbl_countdown, stretch=1)
        
        top_tz_bar.addWidget(QLabel("<b>🌐 Timezone Display:</b>"))
        self.combo_tz = QComboBox()
        self.combo_tz.addItems(["UTC", "KST (UTC+9)"])
        self.combo_tz.currentIndexChanged.connect(self.on_timezone_changed)
        top_tz_bar.addWidget(self.combo_tz)
        right_panel.addLayout(top_tz_bar)

        select_all_layout = QHBoxLayout()
        select_all_layout.addWidget(QLabel("<b>Pass Prediction Timeline Matrix:</b>"))

        select_all_layout.addSpacing(10)
        self.combo_import_engine = QComboBox()
        self.combo_import_engine.addItems([
            "Auto Engine (Standard ➔ DRM 시 xlwings 자동 전환)",
            "Standard Engine (openpyxl / CSV)",
            "DRM Bypass Engine (xlwings)"
        ])
        self.combo_import_engine.setToolTip("사내 DRM(문서 보안)이 걸린 Excel 파일은 DRM Bypass 또는 Auto 모드로 읽습니다.")
        select_all_layout.addWidget(self.combo_import_engine)

        self.btn_import_schedule = QPushButton("📂 Import Schedule File (.xlsx / .csv / .yaml)")
        self.btn_import_schedule.setStyleSheet("background-color: #0288D1; color: white; font-weight: bold; padding: 4px 8px;")
        self.btn_import_schedule.clicked.connect(self.click_import_external_schedule)
        select_all_layout.addWidget(self.btn_import_schedule)
        
        self.btn_open_pass_out = QPushButton("📂 Open Pass Output")
        self.btn_open_pass_out.clicked.connect(lambda: self.open_local_folder(self.pass_output_dir))
        select_all_layout.addWidget(self.btn_open_pass_out)       
        select_all_layout.addStretch()

        self.chk_highlight_conflict = QCheckBox("Highlight Conflicts (⚠️)")
        self.chk_highlight_conflict.setChecked(True)
        self.chk_highlight_conflict.setStyleSheet("font-weight: bold; color: #D32F2F;")
        self.chk_highlight_conflict.toggled.connect(self.populate_table)
        select_all_layout.addWidget(self.chk_highlight_conflict)

        # 💡 UTC 옆에 KST를 함께 표시하는 모드 + 필터로 제외된 패스 숨기기 옵션
        if self.combo_tz.findText(DUAL_TZ_TEXT) < 0:
            self.combo_tz.addItem(DUAL_TZ_TEXT)
        self.chk_hide_filtered = QCheckBox("필터 제외 패스 숨기기")
        self.chk_hide_filtered.setToolTip("근무시간 / 최소 앙각 / 최소 지속시간 필터에 걸려 제외된 패스를 목록에서 숨깁니다.\n"
                                          "숨겨진 상태에서 '전체 선택'을 누르면 보이는 패스만 선택됩니다.")
        self.chk_hide_filtered.setChecked(True)
        self.chk_hide_filtered.setStyleSheet("font-weight: bold; color: #455A64;")
        self.chk_hide_filtered.toggled.connect(self.apply_filtered_row_visibility)
        select_all_layout.addWidget(self.chk_hide_filtered)

        group_color = QGroupBox("Color Mode")
        layout_color = QHBoxLayout(group_color)
        
        self.radio_color_station = QRadioButton("By Station")
        self.radio_color_station.setChecked(True)
        self.radio_color_station.toggled.connect(self.on_color_mode_changed)
        layout_color.addWidget(self.radio_color_station)

        self.radio_color_sat = QRadioButton("By Satellite")
        self.radio_color_sat.toggled.connect(self.on_color_mode_changed)
        layout_color.addWidget(self.radio_color_sat)
        select_all_layout.addWidget(group_color)
        
        self.btn_select_all = QPushButton("☑ Check All")
        self.btn_select_all.setFixedWidth(100)
        self.btn_select_all.clicked.connect(lambda: self.set_all_checkboxes(True))
        select_all_layout.addWidget(self.btn_select_all)
        
        self.btn_unselect_all = QPushButton("☒ Unselect All")
        self.btn_unselect_all.setFixedWidth(100)
        self.btn_unselect_all.clicked.connect(lambda: self.set_all_checkboxes(False))
        select_all_layout.addWidget(self.btn_unselect_all)
        right_panel.addLayout(select_all_layout)
        
        self.lbl_summary_bar = QLabel("📊 Satellite Pass Distribution Summary: Run calculation or import schedule file.")
        self.lbl_summary_bar.setStyleSheet("background-color: #F1F8E9; border: 1px solid #C8E6C9; padding: 6px; font-weight: bold; color: #2E7D32;")
        right_panel.addWidget(self.lbl_summary_bar)

        # 💡 [추가기능 2] TX(커맨딩) 사전 경고 배너
        # ------------------------------------------------------------------------------
        # Tab1은 미션 플랜(어떤 작업이 CMD를 요구하는지)을 모르기 때문에, "정확히 몇 개가
        # 충돌할지"는 Tab3에 가야 알 수 있습니다. 다만 "이 지상국은 안테나가 N대라 동시에
        # N개를 뽑아놨는데, TX 채널은 M개뿐이다(N>M)"라는 구조적 사실은 Tab1에서도 미리
        # 알 수 있으므로, 이걸 조기 경고로 보여줍니다. (숨겨져 있다가 필요할 때만 나타남)
        self.lbl_tx_warning = QLabel("")
        self.lbl_tx_warning.setStyleSheet("background-color: #FFF3E0; border: 1px solid #FFB74D; padding: 6px; font-weight: bold; color: #E65100;")
        self.lbl_tx_warning.setWordWrap(True)
        self.lbl_tx_warning.setVisible(False)
        right_panel.addWidget(self.lbl_tx_warning)
        
        self.table = QTableWidget()
        self.table.setColumnCount(9)
        self.table.setHorizontalHeaderLabels([
            "Select", "Ground Station", "Satellite", "Pass No. (Orbit)", "AOS", "LOS", "Duration (s)", "Max El (deg)", "Status"
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setDefaultSectionSize(145)
        self.table.itemChanged.connect(self.handle_table_lock)
        right_panel.addWidget(self.table)
        
        btn_layout = QHBoxLayout()
        self.btn_gantt_chart = QPushButton("📊 View Gantt Timeline Chart")
        self.btn_gantt_chart.setStyleSheet("background-color: #6A1B9A; color: white; font-weight: bold;")
        self.btn_gantt_chart.clicked.connect(self.click_view_gantt_chart)
        btn_layout.addWidget(self.btn_gantt_chart)

        self.btn_auto_resolve = QPushButton("⚡ Auto Resolve")
        self.btn_auto_resolve.setStyleSheet("background-color: #D81B60; color: white; font-weight: bold;")
        self.btn_auto_resolve.clicked.connect(self.click_auto_resolve)
        select_all_layout.addWidget(self.btn_auto_resolve)

        self.btn_orbit_map = QPushButton("🌐 View 2D Orbit Map")
        self.btn_orbit_map.setStyleSheet("background-color: #00796B; color: white; font-weight: bold;")
        self.btn_orbit_map.clicked.connect(self.click_view_orbit_map)
        btn_layout.addWidget(self.btn_orbit_map)

        self.btn_analytics = QPushButton("📊 View Analytics Report")
        self.btn_analytics.setStyleSheet("background-color: #D81B60; color: white; font-weight: bold;")
        self.btn_analytics.clicked.connect(self.click_view_analytics)
        btn_layout.addWidget(self.btn_analytics)
        
        self.btn_csv = QPushButton("Export Selected to CSV")
        self.btn_csv.clicked.connect(self.click_export_csv)
        btn_layout.addWidget(self.btn_csv)
        
        self.btn_excel = QPushButton("🎨 Export Selected to Excel (.xlsx)")
        self.btn_excel.setStyleSheet("font-weight: bold; color: #1E7145;")
        self.btn_excel.clicked.connect(self.click_export_excel)
        btn_layout.addWidget(self.btn_excel)
        
        self.btn_yaml = QPushButton("Export Selected to YAML")
        self.btn_yaml.clicked.connect(self.click_export_yaml)
        btn_layout.addWidget(self.btn_yaml)
        
        right_panel.addLayout(btn_layout)
        layout.addLayout(right_panel, stretch=3)

    # --------------------------------------------------------------------------
    # ⏰ 실시간 카운트다운 & 타임존 이벤트
    # --------------------------------------------------------------------------
    def _on_timezone_changed_base(self, idx):
        selected_tz = "KST" if idx == 1 else "UTC"
        tz_manager.set_timezone(selected_tz)
        tz_str = tz_manager.current_tz
        self.table.setHorizontalHeaderItem(4, QTableWidgetItem(f"AOS ({tz_str})"))
        self.table.setHorizontalHeaderItem(5, QTableWidgetItem(f"LOS ({tz_str})"))
        self.populate_table()

    def click_view_analytics(self):
        if not getattr(self.main_app, 'calculated_passes', None):
            QMessageBox.warning(self, "Warning", "Please calculate or import pass schedule first.")
            return

        start_dt = self.start_time_edit.dateTime().toPyDateTime()
        end_dt = self.end_time_edit.dateTime().toPyDateTime()

        # 💡 [M3] 안테나 대수를 반영한 가동률 계산을 위해 지상국별 RX 용량을 함께 전달
        station_capacity = {
            st[0]: (st[5] if len(st) > 5 else 1)
            for st in getattr(self.main_app, 'station_data', [])
        }

        dialog = AnalyticsDashboardDialog(
            calculated_passes=self.main_app.calculated_passes,
            start_dt=start_dt,
            end_dt=end_dt,
            station_capacity=station_capacity,
            antenna_overrides=getattr(self.main_app, 'antenna_overrides', []),
            parent=self
        )
        dialog.exec()

    def update_countdown(self):
        if not getattr(self.main_app, 'calculated_passes', None):
            self.lbl_countdown.setText("⏳ Next Pass: No passes scheduled")
            self.lbl_countdown.setStyleSheet(
                "font-size: 13px; font-weight: bold; color: #555555; "
                "background-color: #F5F5F5; padding: 6px 12px; border-radius: 4px;"
            )
            return

        now_utc = datetime.now(timezone.utc)
        selected_passes = [p for p in self.main_app.calculated_passes if p.get('selected', True)]
        
        if not selected_passes:
            self.lbl_countdown.setText("⏳ Next Pass: No pass selected")
            return

        next_pass = None
        in_progress_pass = None
        
        for p in sorted(selected_passes, key=lambda x: x['aos']):
            aos_utc = p['aos'].replace(tzinfo=timezone.utc) if p['aos'].tzinfo is None else p['aos']
            los_utc = p['los'].replace(tzinfo=timezone.utc) if p['los'].tzinfo is None else p['los']
            
            if aos_utc <= now_utc <= los_utc:
                in_progress_pass = p
                break
            elif aos_utc > now_utc:
                next_pass = p
                break

        if in_progress_pass:
            los_utc = in_progress_pass['los'].replace(tzinfo=timezone.utc) if in_progress_pass['los'].tzinfo is None else in_progress_pass['los']
            rem = los_utc - now_utc
            m, s = divmod(int(rem.total_seconds()), 60)
            h, m = divmod(m, 60)
            
            sat = in_progress_pass['satellite'].split('(')[0].strip()
            st = in_progress_pass['station']
            
            self.lbl_countdown.setText(f"🟢 PASS IN PROGRESS | 🛰️ {sat} @ {st} | LOS in {h:02d}:{m:02d}:{s:02d}")
            self.lbl_countdown.setStyleSheet(
                "font-size: 13px; font-weight: bold; color: #FFFFFF; "
                "background-color: #2E7D32; padding: 6px 12px; border-radius: 4px;"
            )
        elif next_pass:
            aos_utc = next_pass['aos'].replace(tzinfo=timezone.utc) if next_pass['aos'].tzinfo is None else next_pass['aos']
            diff = aos_utc - now_utc
            total_sec = int(diff.total_seconds())
            
            days, remainder = divmod(total_sec, 86400)
            hours, remainder = divmod(remainder, 3600)
            minutes, seconds = divmod(remainder, 60)
            
            sat = next_pass['satellite'].split('(')[0].strip()
            st = next_pass['station']
            
            if days > 0:
                time_str = f"{days}d {hours:02d}:{minutes:02d}:{seconds:02d}"
            else:
                time_str = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
                
            self.lbl_countdown.setText(f"⏳ Next AOS in {time_str} | 🛰️ {sat} @ {st}")
            self.lbl_countdown.setStyleSheet(
                "font-size: 13px; font-weight: bold; color: #0D47A1; "
                "background-color: #E3F2FD; padding: 6px 12px; border-radius: 4px;"
            )
        else:
            self.lbl_countdown.setText("✅ All scheduled passes completed")
            self.lbl_countdown.setStyleSheet(
                "font-size: 13px; font-weight: bold; color: #424242; "
                "background-color: #E0E0E0; padding: 6px 12px; border-radius: 4px;"
            )

    def click_auto_resolve(self):
        if not getattr(self.main_app, 'calculated_passes', None):
            QMessageBox.warning(self, "Warning", "Please calculate or import pass schedule first.")
            return

        all_sats = set()
        for p in self.main_app.calculated_passes:
            sat_clean = p['satellite'].split('(')[0].strip()
            all_sats.add(sat_clean)

        all_st_names = [st[0] for st in getattr(self.main_app, 'station_data', [])]
        # 💡 [추가기능 3] 가중치 조정 화면에서 지상국별 RX/TX 용량을 참고할 수 있도록 함께 전달
        station_capacity_info = {
            st[0]: (st[5] if len(st) > 5 else 1, st[6] if len(st) > 6 else 1)
            for st in getattr(self.main_app, 'station_data', [])
        }

        dialog = ConflictSolverDialog(
            all_satellites=all_sats,
            equalize_target_sats=self.equalize_target_sats,
            min_pass_targets=self.min_pass_targets,
            max_pass_targets=self.max_pass_targets,
            saved_weights=getattr(self, 'auto_resolve_weights', None),
            saved_priorities=getattr(self, 'auto_resolve_priorities', None),
            all_stations=all_st_names,
            station_capacity=station_capacity_info,
            antenna_overrides=getattr(self.main_app, 'antenna_overrides', []),
            saved_excluded_stations=getattr(self, 'auto_resolve_excluded_stations', []),
            parent=self
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            weights, sat_priorities, eq_targets, min_targets, max_targets, excluded_stations = dialog.get_results()

            self.auto_resolve_weights = weights
            self.auto_resolve_priorities = sat_priorities
            self.equalize_target_sats = eq_targets
            self.min_pass_targets = min_targets
            self.max_pass_targets = max_targets
            self.auto_resolve_excluded_stations = excluded_stations
            self.save_settings()

            # 💡 최초 계산(calculate_passes) 때와 동일한 지상국별 RX 용량(안테나 대수)을 넘겨줘야,
            #    "Auto Resolve"를 나중에 다시 눌러도 안테나 개수 제약이 그대로 유지됩니다.
            # 💡 [안테나 점검 일정 지원] 정수 대신, 점검 일정을 반영한 "시간대별 용량 조회 함수"로 구성합니다.
            #    (build_capacity_lookup은 오버라이드가 없으면 항상 기본값만 반환하므로 하위 호환됩니다)
            antenna_overrides = getattr(self.main_app, 'antenna_overrides', [])
            station_capacity = {}
            for st in getattr(self.main_app, 'station_data', []):
                st_name = st[0]
                base_rx = st[5] if len(st) > 5 else 1
                overrides_for_station = [ov for ov in antenna_overrides if ov.get("station") == st_name]
                station_capacity[st_name] = build_capacity_lookup(base_rx, overrides_for_station, "rx_capacity")

            # 💡 [기능2 후속 개선] 최초 계산 때와 동일하게, 근무시간 자격 검증도 그대로 유지해야
            #    Auto Resolve를 다시 눌렀을 때 근무시간 밖 패스가 실수로 재선정되지 않습니다.
            if self.chk_use_shift_hours.isChecked():
                is_pass_eligible = lambda p: self.is_pass_in_shift_hours(p['aos'], p['los'], p.get('station'))
            else:
                is_pass_eligible = None

            resolved_passes = resolve_conflicts(
                passes=self.main_app.calculated_passes,
                weights=weights,
                sat_priorities=sat_priorities,
                equalize_target_sats=self.equalize_target_sats,
                min_pass_targets=self.min_pass_targets,
                max_pass_targets=self.max_pass_targets,
                excluded_stations=self.auto_resolve_excluded_stations,
                station_capacity=station_capacity,
                is_pass_eligible=is_pass_eligible
            )
            self.main_app.calculated_passes = resolved_passes
            self.populate_table()

            ex_msg = f"\n\n🚫 Excluded Ground Stations:\n• {', '.join(excluded_stations)}" if excluded_stations else ""
            QMessageBox.information(
                self, "Auto Resolution Complete", 
                f"Successfully resolved conflicts with saved weighted strategy!{ex_msg}"
            )

    # --------------------------------------------------------------------------
    # 외부 파일 로더 연결
    # --------------------------------------------------------------------------
    def _validate_import_capacity(self, passes):
        """
        💡 [추가기능 5] 외부에서 불러온 스케줄이 "이미 selected로 표시된 상태"로 들어오므로,
        혹시 현재 설정된 지상국 용량(안테나 대수, 점검 일정 포함)을 초과해서 동시에
        선택된 패스가 있는지 검사합니다. TX(커맨딩) 쪽은 미션 플랜(Tab2/3) 정보가 있어야
        판단 가능해서 Tab1 단계에서는 검사하지 않고, RX(수신 동시성)만 검사합니다.
        :return: 경고 문자열 리스트 (문제 없으면 빈 리스트)
        """
        station_data = getattr(self.main_app, 'station_data', [])
        antenna_overrides = getattr(self.main_app, 'antenna_overrides', [])
        capacity_fns = {}
        for st in station_data:
            base_rx = st[5] if len(st) > 5 else 1
            overrides_for_station = [ov for ov in antenna_overrides if ov.get("station") == st[0]]
            capacity_fns[st[0]] = build_capacity_lookup(base_rx, overrides_for_station, "rx_capacity")

        by_station = {}
        for p in passes:
            if p.get('selected', True):
                by_station.setdefault(p['station'], []).append(p)

        warnings = []
        for st_name, plist in by_station.items():
            capacity_fn = capacity_fns.get(st_name, lambda dt: 1)
            _peak, worst_excess = find_capacity_overflow(plist, capacity_fn)
            if worst_excess > 0:
                warnings.append(
                    f"'{st_name}': 동시에 선택된 패스가 지상국 용량을 최대 {worst_excess}개 초과합니다 "
                    f"(안테나 대수 또는 점검 일정을 확인해주세요)"
                )
        return warnings

    def click_import_external_schedule(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Schedule File", self.pass_output_dir, 
            "Supported Schedule Files (*.xlsx *.xls *.csv *.yaml *.yml)"
        )
        if not path:
            return

        engine_idx = self.combo_import_engine.currentIndex()
        engine_map = {0: "auto", 1: "standard", 2: "xlwings"}
        selected_engine = engine_map[engine_idx]

        try:
            parsed_passes = ExternalScheduleLoader.parse_external_schedule_file(path, engine=selected_engine)
            if not parsed_passes:
                QMessageBox.warning(self, "Warning", "The selected schedule file contains no valid pass data.")
                return

            self.main_app.calculated_passes = assign_conflict_groups(parsed_passes)
            self.populate_table()

            filename = os.path.basename(path)
            conflict_count = len({p['conflict_group'] for p in self.main_app.calculated_passes if p.get('conflict_group') is not None})
            
            msg = f"Successfully loaded {len(parsed_passes)} pass records from:\n'{filename}'"
            if conflict_count > 0:
                msg += f"\n\n⚠️ Identified {conflict_count} conflict group(s) (Ready for Auto Resolve)."

            # 💡 [추가기능 5] 현재 설정된 지상국 용량(안테나 대수) 기준으로 초과 여부 검사
            capacity_warnings = self._validate_import_capacity(self.main_app.calculated_passes)
            if capacity_warnings:
                msg += "\n\n🔧 지상국 용량 초과 가능성:\n" + "\n".join(f"• {w}" for w in capacity_warnings)

            QMessageBox.information(self, "Import Complete", msg)
        except Exception as e:
            QMessageBox.critical(self, "Import Error", f"Failed to load schedule file:\n{str(e)}")

    def is_pass_in_shift_hours(self, aos_dt, los_dt, station_name=None):
        """지상국 24/7 예외 검사 및 기간별 매일 시프트(자정 넘김 포함)/요일 필터링"""
        if not self.chk_use_shift_hours.isChecked():
            return True

        # 1. 24/7 예외 지상국 바이패스
        if station_name and station_name in getattr(self, 'shift_exempt_stations', []):
            return True

        if not self.shift_hours_rules:
            return True

        aos_naive = aos_dt.replace(tzinfo=None) if aos_dt.tzinfo else aos_dt
        los_naive = los_dt.replace(tzinfo=None) if los_dt.tzinfo else los_dt

        for rule in self.shift_hours_rules:
            # 💡 [기능 2 신규] 이 규칙이 이 지상국에 적용되는 규칙인지 먼저 확인합니다.
            #    applies_to_stations가 None이면 "전체 지상국 적용"(기존 동작과 동일, 하위 호환).
            #    리스트가 있으면 그 안에 이 지상국 이름이 있을 때만 이 규칙을 검사합니다.
            #    -> 이렇게 하면 지상국마다 서로 다른 근무시간 규칙을 가질 수 있습니다.
            applies_to = rule.get("applies_to_stations")
            if applies_to is not None and station_name not in applies_to:
                continue

            s_date = rule["start_date"]
            e_date = rule["end_date"]
            active_days = rule.get("days", [0, 1, 2, 3, 4, 5, 6])

            # 24H Full 모드인 경우 기간 전체 + 시작 요일 검사
            if rule.get("is_24h", False):
                full_start = datetime.combine(s_date, time.min)
                full_end = datetime.combine(e_date, time.max)
                if full_start <= aos_naive and los_naive <= full_end:
                    if aos_naive.weekday() in active_days:
                        return True
                continue

            s_time = rule["start_time"]
            e_time = rule["end_time"]

            # start_date부터 end_date까지 매일의 근무 구간 생성 검사
            curr_date = s_date
            while curr_date <= e_date:
                # 시작 날짜의 요일이 활성 요일인지 확인
                if curr_date.weekday() in active_days:
                    shift_start = datetime.combine(curr_date, s_time)
                    
                    # 💡 자정을 넘기는 교대 근무 (예: 23:00 ~ 07:00) -> 익일 07:00까지
                    if s_time > e_time:
                        shift_end = datetime.combine(curr_date + timedelta(days=1), e_time)
                    else:
                        shift_end = datetime.combine(curr_date, e_time)

                    # 패스의 AOS ~ LOS가 이 근무 구간 내에 완전히 들어오는지 검사
                    if shift_start <= aos_naive and los_naive <= shift_end:
                        return True

                curr_date += timedelta(days=1)

        return False

    def click_open_shift_dialog(self):
        base_start_dt = self.start_time_edit.dateTime().toPyDateTime()
        all_st_names = [st[0] for st in getattr(self.main_app, 'station_data', [])]

        dialog = ShiftRuleDialog(
            current_rules=self.shift_hours_rules,
            base_start_dt=base_start_dt,
            all_stations=all_st_names,
            exempt_stations=getattr(self, 'shift_exempt_stations', []),
            parent=self
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.shift_hours_rules, self.shift_exempt_stations = dialog.get_results()
            self.chk_use_shift_hours.setChecked(True)
            self.save_settings()
            
            day_labels = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
            info_tokens = []
            for r in self.shift_hours_rules:
                d_range = f"{r['start_date']} ~ {r['end_date']}"
                d_list = r.get("days", [0, 1, 2, 3, 4, 5, 6])
                d_str = "All Days" if len(d_list) == 7 else ("Weekdays" if d_list == [0, 1, 2, 3, 4] else "/".join([day_labels[i] for i in d_list]))
                
                if r.get("is_24h", False):
                    info_tokens.append(f"• {r['phase_name']}: {d_range} (24H Full, {d_str})")
                else:
                    overnight = " 🌙(+1d)" if r['start_time'] > r['end_time'] else ""
                    t_str = f"{r['start_time'].strftime('%H:%M')} ~ {r['end_time'].strftime('%H:%M')}{overnight} UTC"
                    info_tokens.append(f"• {r['phase_name']}: {d_range} [{t_str}] ({d_str})")

                # 💡 [기능 2] 이 규칙이 전체 지상국이 아니라 특정 지상국에만 적용되면 명시적으로 표기
                applies_to = r.get("applies_to_stations")
                if applies_to is not None:
                    scope_str = ", ".join(applies_to) if applies_to else "(없음 - 어느 지상국에도 적용 안 됨)"
                    info_tokens[-1] += f"\n    ↳ 적용 지상국: {scope_str}"

            exempt_msg = f"\n\n🌐 24/7 Always Active Stations:\n• {', '.join(self.shift_exempt_stations)}" if self.shift_exempt_stations else "\n\n🌐 24/7 Always Active Stations: None"
            msg = "Updated Shift Hours Rules (UTC):\n" + "\n".join(info_tokens) + exempt_msg
            QMessageBox.information(self, "Shift Rules Updated", msg)

    def save_settings(self):
        if getattr(self, 'is_restoring', False):
            return

        selected_tle = [item.text() for item in self.tle_file_list.selectedItems()]
        selected_gs = [item.text() for item in self.gs_list.selectedItems()]

        serialized_shift_rules = []
        for r in self.shift_hours_rules:
            serialized_shift_rules.append({
                "phase_name": r.get("phase_name", ""),
                "start_date": r["start_date"].isoformat() if isinstance(r["start_date"], date) else str(r["start_date"]),
                "end_date": r["end_date"].isoformat() if isinstance(r["end_date"], date) else str(r["end_date"]),
                "start_time": r["start_time"].strftime("%H:%M:%S") if isinstance(r["start_time"], time) else str(r["start_time"]),
                "end_time": r["end_time"].strftime("%H:%M:%S") if isinstance(r["end_time"], time) else str(r["end_time"]),
                "is_24h": r.get("is_24h", False),
                "days": r.get("days", [0, 1, 2, 3, 4, 5, 6]),
                # 💡 [기능 2] None(전체 적용) 또는 지상국 이름 리스트 그대로 저장
                "applies_to_stations": r.get("applies_to_stations", None)
            })

        # 💡 [안테나 점검 일정 지원] datetime은 JSON으로 바로 못 담으므로 isoformat 문자열로 변환
        serialized_antenna_overrides = []
        for ov in getattr(self.main_app, 'antenna_overrides', []):
            serialized_antenna_overrides.append({
                "station": ov.get("station", ""),
                "start_dt": ov["start_dt"].isoformat() if isinstance(ov.get("start_dt"), datetime) else str(ov.get("start_dt")),
                "end_dt": ov["end_dt"].isoformat() if isinstance(ov.get("end_dt"), datetime) else str(ov.get("end_dt")),
                "rx_capacity": ov.get("rx_capacity"),
                "tx_capacity": ov.get("tx_capacity"),
                "reason": ov.get("reason", "")
            })

        start_dt_str = self.start_time_edit.dateTime().toString("yyyy-MM-dd HH:mm:ss")
        end_dt_str = self.end_time_edit.dateTime().toString("yyyy-MM-dd HH:mm:ss")

        config_data = config_manager.load_config()
        config_data["tab1"] = {
            "start_time_utc": start_dt_str,
            "end_time_utc": end_dt_str,
            "selected_tle_files": selected_tle,
            "selected_gs_items": selected_gs,
            "min_el": self.min_el_spin.value(),
            "min_dur": self.min_dur_spin.value(),
            "start_pass_no": self.start_pass_spin.value(),
            "use_shift_hours": self.chk_use_shift_hours.isChecked(),
            "shift_hours_rules": serialized_shift_rules,
            "shift_exempt_stations": list(getattr(self, 'shift_exempt_stations', [])),
            "antenna_overrides": serialized_antenna_overrides,
            "use_equalize": self.chk_equalize_sat.isChecked(),
            "equalize_target_sats": list(self.equalize_target_sats) if self.equalize_target_sats else None,
            "min_pass_targets": self.min_pass_targets,
            "max_pass_targets": self.max_pass_targets,
            "color_mode": self.color_mode,
            "display_tz": tz_manager.current_tz,
            "display_tz_mode": tz_manager.display_mode,
            "hide_filtered_passes": self.chk_hide_filtered.isChecked(),
            "auto_resolve_weights": getattr(self, 'auto_resolve_weights', None),
            "auto_resolve_priorities": getattr(self, 'auto_resolve_priorities', None),
            "auto_resolve_excluded_stations": getattr(self, 'auto_resolve_excluded_stations', [])
        }
        config_manager.save_config(config_data)

    def restore_settings(self):
        config_data = config_manager.load_config()
        tab1_cfg = config_data.get("tab1", {})
        if not tab1_cfg:
            return

        self.is_restoring = True
        self.blockSignals(True)
        try:
            if "start_time_utc" in tab1_cfg:
                s_qdt = QDateTime.fromString(tab1_cfg["start_time_utc"], "yyyy-MM-dd HH:mm:ss")
                if s_qdt.isValid():
                    self.start_time_edit.setDateTime(s_qdt)

            if "end_time_utc" in tab1_cfg:
                e_qdt = QDateTime.fromString(tab1_cfg["end_time_utc"], "yyyy-MM-dd HH:mm:ss")
                if e_qdt.isValid():
                    self.end_time_edit.setDateTime(e_qdt)

            if "min_el" in tab1_cfg: self.min_el_spin.setValue(tab1_cfg["min_el"])
            if "min_dur" in tab1_cfg: self.min_dur_spin.setValue(tab1_cfg["min_dur"])
            if "start_pass_no" in tab1_cfg: self.start_pass_spin.setValue(tab1_cfg["start_pass_no"])
            if "use_shift_hours" in tab1_cfg: self.chk_use_shift_hours.setChecked(tab1_cfg["use_shift_hours"])
            if "use_equalize" in tab1_cfg: self.chk_equalize_sat.setChecked(tab1_cfg["use_equalize"])

            raw_rules = tab1_cfg.get("shift_hours_rules", [])
            restored_rules = []
            for r in raw_rules:
                try:
                    if "start_date" in r:
                        s_date = datetime.strptime(r["start_date"], "%Y-%m-%d").date()
                        e_date = datetime.strptime(r["end_date"], "%Y-%m-%d").date()
                        s_time = datetime.strptime(r["start_time"], "%H:%M:%S").time()
                        e_time = datetime.strptime(r["end_time"], "%H:%M:%S").time()
                    else:
                        s_dt = datetime.strptime(r["start_dt"], "%Y-%m-%d %H:%M:%S")
                        e_dt = datetime.strptime(r["end_dt"], "%Y-%m-%d %H:%M:%S")
                        s_date, e_date = s_dt.date(), e_dt.date()
                        s_time, e_time = s_dt.time(), e_dt.time()

                    restored_rules.append({
                        "phase_name": r.get("phase_name", "Shift"),
                        "start_date": s_date,
                        "end_date": e_date,
                        "start_time": s_time,
                        "end_time": e_time,
                        "is_24h": r.get("is_24h", False),
                        "days": r.get("days", [0, 1, 2, 3, 4, 5, 6]),
                        # 💡 [기능 2] 구버전 저장 파일(필드 없음)이면 기본값 None(전체 적용) - 하위 호환
                        "applies_to_stations": r.get("applies_to_stations", None)
                    })
                except Exception:
                    continue
            if restored_rules:
                self.shift_hours_rules = restored_rules

            self.shift_exempt_stations = tab1_cfg.get("shift_exempt_stations", [])

            # 💡 [안테나 점검 일정 지원] main_app(허브)의 공유 상태로 복원합니다.
            raw_overrides = tab1_cfg.get("antenna_overrides", [])
            restored_overrides = []
            for ov in raw_overrides:
                try:
                    restored_overrides.append({
                        "station": ov.get("station", ""),
                        "start_dt": datetime.fromisoformat(ov["start_dt"]),
                        "end_dt": datetime.fromisoformat(ov["end_dt"]),
                        "rx_capacity": ov.get("rx_capacity"),
                        "tx_capacity": ov.get("tx_capacity"),
                        "reason": ov.get("reason", "")
                    })
                except Exception:
                    continue  # 손상된 항목 하나 때문에 전체 복원이 실패하지 않도록 개별적으로 건너뜀
            self.main_app.antenna_overrides = restored_overrides
            self.update_antenna_override_status_label()

            if tab1_cfg.get("equalize_target_sats") is not None:
                self.equalize_target_sats = set(tab1_cfg["equalize_target_sats"])
            self.min_pass_targets = tab1_cfg.get("min_pass_targets", {})
            self.max_pass_targets = tab1_cfg.get("max_pass_targets", {})

            self.auto_resolve_weights = tab1_cfg.get("auto_resolve_weights", None)
            self.auto_resolve_priorities = tab1_cfg.get("auto_resolve_priorities", None)
            self.auto_resolve_excluded_stations = tab1_cfg.get("auto_resolve_excluded_stations", [])

            saved_tle = set(tab1_cfg.get("selected_tle_files", []))
            for i in range(self.tle_file_list.count()):
                item = self.tle_file_list.item(i)
                if saved_tle:
                    item.setSelected(item.text() in saved_tle)
                else:
                    item.setSelected(True)

            saved_gs = set(tab1_cfg.get("selected_gs_items", []))
            for i in range(self.gs_list.count()):
                item = self.gs_list.item(i)
                if saved_gs:
                    item.setSelected(item.text() in saved_gs)
                else:
                    item.setSelected(True)

            color_mode = tab1_cfg.get("color_mode", "STATION")
            if color_mode == "SATELLITE":
                self.radio_color_sat.setChecked(True)
            else:
                self.radio_color_station.setChecked(True)

            self._set_display_mode_ui(tab1_cfg.get("display_tz_mode") or tab1_cfg.get("display_tz", "UTC"))
            self.chk_hide_filtered.setChecked(bool(tab1_cfg.get("hide_filtered_passes", True)))
        finally:
            self.blockSignals(False)
            self.is_restoring = False

    def run_scheduling(self):
        self.save_settings()
        selected_files = [item.text() for item in self.tle_file_list.selectedItems()]
        tle_data = parse_tle_from_dir(self.tle_dir, selected_files)
        selected_stations = [self.main_app.station_data[self.gs_list.row(item)] for item in self.gs_list.selectedItems()]
        
        start_dt = self.start_time_edit.dateTime().toPyDateTime()
        end_dt = self.end_time_edit.dateTime().toPyDateTime()
        if start_dt >= end_dt:
            QMessageBox.critical(self, "Time Window Error", "Start Time must be earlier than End Time!")
            return
            
        min_el = self.min_el_spin.value()
        min_dur = self.min_dur_spin.value()
        start_pass_no = self.start_pass_spin.value()
        equalize = self.chk_equalize_sat.isChecked()
        
        if not tle_data or not selected_stations:
            QMessageBox.warning(self, "Warning", "No TLE files or Ground Stations selected.")
            return
            
        # 💡 [기능2 후속 개선] 근무시간 필터를 "선정 이후 걸러내기"가 아니라
        #    "선정 이전 자격 검증"으로 넘깁니다. 이렇게 하면 자격 없는 후보 때문에
        #    자격 있는 차점자가 밀려나는 일 없이, 애초에 자격 있는 후보들끼리만 경합합니다.
        if self.chk_use_shift_hours.isChecked():
            is_pass_eligible = lambda p: self.is_pass_in_shift_hours(p['aos'], p['los'], p.get('station'))
        else:
            is_pass_eligible = None

        # 💡 [성능/UX 개선] 위성 궤도 전파가 하나 끝날 때마다 진행률 표시줄을 갱신합니다.
        #    이 계산은 단일 스레드에서 동기적으로 돌기 때문에, QApplication.processEvents()를
        #    직접 호출해서 그 순간의 화면 갱신(페인트 이벤트)을 강제로 처리시켜줘야 실제로
        #    진행률 표시줄이 실시간으로 움직이는 게 보입니다 (안 하면 계산 끝난 뒤에야 한번에 그려짐).
        self.progress_bar.setVisible(True)
        self.progress_bar.setMinimum(0)
        self.progress_bar.setMaximum(len(tle_data))
        self.progress_bar.setValue(0)
        self.btn_calculate.setEnabled(False)  # 계산 중 중복 클릭 방지

        def _on_progress(done, total, sat_name):
            self.progress_bar.setMaximum(total)
            self.progress_bar.setValue(done)
            QApplication.processEvents()

        try:
            raw_passes = calculate_passes(
                tle_data, selected_stations, start_dt, end_dt, min_el, min_dur, start_pass_no,
                equalize_allocation=equalize,
                equalize_target_sats=self.equalize_target_sats,
                min_pass_targets=self.min_pass_targets,
                max_pass_targets=self.max_pass_targets,
                is_pass_eligible=is_pass_eligible,
                antenna_overrides=getattr(self.main_app, 'antenna_overrides', []),
                progress_callback=_on_progress
            )
        finally:
            self.progress_bar.setVisible(False)
            self.btn_calculate.setEnabled(True)

        # 💡 근무시간 밖으로 걸러진 패스도 이제 목록에서 통째로 사라지지 않고,
        #    "Shift Hours Blocked" 상태로 남아 표에 계속 보입니다 (다른 Bypassed/Capped 패스들과 동일한 방식).
        self.main_app.calculated_passes = raw_passes

        self.populate_table()

    def click_open_equalize_dialog(self):
        selected_files = [item.text() for item in self.tle_file_list.selectedItems()]
        tle_data = parse_tle_from_dir(self.tle_dir, selected_files)
        
        if not tle_data:
            QMessageBox.warning(self, "Warning", "Please select at least one TLE file first.")
            return
            
        all_sats = list(tle_data.keys())
        
        dialog = EqualizeRuleDialog(
            all_satellites=all_sats,
            current_targets=self.equalize_target_sats,
            current_min_targets=self.min_pass_targets,
            current_max_targets=self.max_pass_targets,
            parent=self
        )
        
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.equalize_target_sats, self.min_pass_targets, self.max_pass_targets = dialog.get_results()
            self.save_settings()
            
            target_info_tokens = []
            for sat in sorted(self.equalize_target_sats):
                mn = self.min_pass_targets.get(sat, 1)
                mx = self.max_pass_targets.get(sat, 0)
                mx_str = "No Limit" if mx == 0 else f"{mx} max"
                target_info_tokens.append(f"• {sat}: Min {mn} / Max ({mx_str})")
                
            info_msg = "Updated Allocation Rules:\n" + "\n".join(target_info_tokens) if target_info_tokens else "No satellites targeted."
            QMessageBox.information(self, "Rules Updated", info_msg)

    def on_color_mode_changed(self):
        if self.radio_color_sat.isChecked():
            self.color_mode = "SATELLITE"
        else:
            self.color_mode = "STATION"
            
        self.save_settings()
        if getattr(self.main_app, 'calculated_passes', None):
            self.populate_table()

    def click_generate_tle_from_vector(self):
        dialog = TleFromSepVectorDialog(tle_dir=self.tle_dir, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh_tle_files()

    def open_local_folder(self, folder_path):
        if not os.path.exists(folder_path):
            os.makedirs(folder_path)
        abs_path = os.path.abspath(folder_path)
        QDesktopServices.openUrl(QUrl.fromLocalFile(abs_path))

    def refresh_tle_files(self):
        self.tle_file_list.blockSignals(True)
        try:
            self.tle_file_list.clear()
            parse_tle_from_dir(self.tle_dir)
            if os.path.exists(self.tle_dir):
                for filename in os.listdir(self.tle_dir):
                    if filename.endswith(".tle") or filename.endswith(".txt"):
                        self.tle_file_list.addItem(filename)
        finally:
            self.tle_file_list.blockSignals(False)

    def update_antenna_override_status_label(self):
        """💡 [사용성 개선] 등록된 점검 일정 개수와, 그중 지금 진행 중인 개수를 요약해서 보여줍니다."""
        overrides = getattr(self.main_app, 'antenna_overrides', [])
        if not overrides:
            self.lbl_antenna_override_status.setText("등록된 점검 일정 없음")
            return

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        active_count = 0
        for ov in overrides:
            s = ov["start_dt"].replace(tzinfo=None) if ov["start_dt"].tzinfo else ov["start_dt"]
            e = ov["end_dt"].replace(tzinfo=None) if ov["end_dt"].tzinfo else ov["end_dt"]
            if s <= now < e:
                active_count += 1

        if active_count > 0:
            self.lbl_antenna_override_status.setText(
                f"🔧 점검 일정 {len(overrides)}건 등록됨 (🔴 지금 {active_count}건 진행 중)"
            )
            self.lbl_antenna_override_status.setStyleSheet("color: #C62828; font-size: 11px; font-weight: bold; padding-left: 2px;")
        else:
            self.lbl_antenna_override_status.setText(f"🔧 점검 일정 {len(overrides)}건 등록됨 (현재 진행 중인 것 없음)")
            self.lbl_antenna_override_status.setStyleSheet("color: #666666; font-size: 11px; padding-left: 2px;")

    def click_manage_antenna_overrides(self):
        """
        '🔧 Maintenance Schedule' 버튼 핸들러.
        antenna_overrides는 main_app(허브)에 공유 상태로 있으므로(Tab3도 참조해야 하기 때문),
        여기서 읽고 쓸 때도 항상 self.main_app.antenna_overrides를 통해서 합니다.
        """
        current_overrides = getattr(self.main_app, 'antenna_overrides', [])
        all_st_names = [st[0] for st in getattr(self.main_app, 'station_data', [])]

        dialog = AntennaOverrideDialog(
            current_overrides=current_overrides,
            all_stations=all_st_names,
            parent=self
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.main_app.antenna_overrides = dialog.get_results()
            self.save_settings()
            self.update_antenna_override_status_label()
            # 안테나 용량이 바뀌었으니, 이미 계산된 결과가 있다면 다시 계산이 필요하다는 것을 알려줌
            if self.main_app.calculated_passes:
                QMessageBox.information(
                    self, "안내",
                    "점검 일정이 변경되었습니다. 반영하려면 스케줄을 다시 계산해주세요."
                )
            self.update_summary_dashboard()

    def click_manage_stations(self):
        """
        '🛰️ Manage Stations' 버튼 핸들러.
        다이얼로그에서 사용자가 [Save]를 눌러 저장을 완료하면(Accepted),
        디스크에 반영된 최신 내용을 다시 읽어와 화면 목록(gs_list)을 갱신합니다.
        [Cancel]을 누르면 아무 파일도 바뀌지 않으므로 화면도 갱신하지 않습니다.
        """
        dialog = StationManagerDialog(stations_dir=self.stations_dir, parent=self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh_stations()

    def refresh_stations(self):
        self.gs_list.blockSignals(True)
        try:
            self.gs_list.clear()
            self.main_app.station_data = parse_stations_from_dir(self.stations_dir)
            for cfg in self.main_app.station_data:
                # 💡 RX/TX_Capacity는 station_data 튜플의 6, 7번째 값(인덱스 5, 6). 구버전 파일이면 항상 1.
                rx_cap = cfg[5] if len(cfg) > 5 else 1
                tx_cap = cfg[6] if len(cfg) > 6 else 1
                self.gs_list.addItem(
                    f"{cfg[0]} (Lat: {cfg[1]}, Lon: {cfg[2]}) [Down:{cfg[3]} / Cmd:{cfg[4]}] [RX:{rx_cap} / TX:{tx_cap}]"
                )
        finally:
            self.gs_list.blockSignals(False)

    def click_fetch_online_tle(self):
        query, ok = QInputDialog.getText(
            self, "CelesTrak Satellite Search", "Enter Satellite Keyword or NORAD CatNR (e.g. NEONSAT, ISS, 39634):"
        )
        if not ok or not query.strip(): return

        success, sat_list, msg = search_satellites_from_celestrak(query)
        if not success or not sat_list:
            QMessageBox.warning(self, "Search Failed", f"Search results for '{query}':\n{msg}\n\n(No changes were made.)")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle(f"Select Satellites to Fetch ({len(sat_list)} found)")
        dialog.resize(500, 360)
        
        dlg_layout = QVBoxLayout(dialog)
        dlg_layout.addWidget(QLabel(f"<b>Search Results for '{query}':</b><br>(Use Ctrl / Shift or 'Select All' to download multiple satellites)"))
        
        list_widget = QListWidget()
        list_widget.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        
        for sat in sat_list:
            display_text = f"🛰️  {sat['sat_name']}  |  NORAD ID: {sat['norad_id']}  ({sat['int_designator']})"
            item = QListWidgetItem(display_text)
            item.setData(Qt.ItemDataRole.UserRole, sat)
            list_widget.addItem(item)
            
        dlg_layout.addWidget(list_widget)
        
        select_ctrl_layout = QHBoxLayout()
        btn_sel_all = QPushButton("☑ Select All")
        btn_sel_all.clicked.connect(list_widget.selectAll)
        select_ctrl_layout.addWidget(btn_sel_all)
        
        btn_desel_all = QPushButton("☒ Unselect All")
        btn_desel_all.clicked.connect(list_widget.clearSelection)
        select_ctrl_layout.addWidget(btn_desel_all)
        dlg_layout.addLayout(select_ctrl_layout)
        
        button_box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        button_box.accepted.connect(dialog.accept)
        button_box.rejected.connect(dialog.reject)
        dlg_layout.addWidget(button_box)
        
        if dialog.exec() == QDialog.DialogCode.Accepted:
            selected_items = list_widget.selectedItems()
            if not selected_items: return
            
            success_count = 0
            failed_sats = []
            
            for item in selected_items:
                sat_data = item.data(Qt.ItemDataRole.UserRole)
                target_norad_id = sat_data['norad_id']
                target_sat_name = sat_data['sat_name']
                
                dl_success, save_path = download_tle_by_norad_id(target_norad_id, target_sat_name, self.tle_dir)
                if dl_success:
                    success_count += 1
                else:
                    failed_sats.append(target_sat_name)
            
            if success_count > 0:
                msg = f"Successfully fetched TLE files for {success_count} satellite(s)."
                if failed_sats:
                    msg += f"\n\nFailed satellites: {', '.join(failed_sats)}"
                QMessageBox.information(self, "Download Complete", msg)
                self.refresh_tle_files()
            else:
                QMessageBox.critical(self, "Download Error", f"Failed to download selected satellites.")    

    def _max_concurrent_selected(self, selected_passes_for_station):
        """
        💡 [추가기능 2] 이 지상국에서 '선택된' 패스들 중, 어느 한 순간에 최대 몇 개가
        동시에 겹치는지(peak concurrency)를 계산합니다. AOS/LOS 이벤트 스윕 방식이며,
        core/scheduler.py의 resolve_station_group_with_capacity와 같은 원리를 사용하되
        여기서는 배정이 아니라 '순수 집계'만 하면 되므로 훨씬 단순합니다.
        """
        if not selected_passes_for_station:
            return 0
        events = []
        for p in selected_passes_for_station:
            events.append((p['aos'], 1))
            events.append((p['los'], 0))
        events.sort(key=lambda e: (e[0], e[1]))  # 같은 시각이면 LOS(0)를 AOS(1)보다 먼저 처리

        current = 0
        peak = 0
        for _time_val, ev_type in events:
            if ev_type == 0:
                current -= 1
            else:
                current += 1
                peak = max(peak, current)
        return peak

    def update_tx_warning_banner(self):
        """
        💡 [추가기능 2] 지상국별로 '동시 선택된 패스 수'가 'TX 용량'을 넘는 경우를 찾아
        경고 배너에 표시합니다. 정확한 커맨딩 충돌 여부는 Tab3에서만 알 수 있으므로,
        여기서는 어디까지나 "가능성이 있다"는 사전 안내입니다.

        ⚠️ [버그 수정] 예전에는 지상국의 '평소' TX 용량만 봤기 때문에, 점검 일정으로
        TX 용량이 일시적으로 줄어든 시간대를 놓칠 수 있었습니다. 이제
        find_capacity_overflow()로 그 시간대의 실제 유효 용량까지 반영해서 검사합니다.
        """
        station_data = getattr(self.main_app, 'station_data', [])
        antenna_overrides = getattr(self.main_app, 'antenna_overrides', [])
        tx_capacity_fns = {}
        for st in station_data:
            base_tx = st[6] if len(st) > 6 else 1
            overrides_for_station = [ov for ov in antenna_overrides if ov.get("station") == st[0]]
            tx_capacity_fns[st[0]] = build_capacity_lookup(base_tx, overrides_for_station, "tx_capacity")

        selected_by_station = {}
        for p in getattr(self.main_app, 'calculated_passes', []) or []:
            if p.get('selected', False):
                selected_by_station.setdefault(p['station'], []).append(p)

        warning_lines = []
        for st_name, passes_here in selected_by_station.items():
            tx_capacity_fn = tx_capacity_fns.get(st_name, lambda dt: 1)
            peak, excess = find_capacity_overflow(passes_here, tx_capacity_fn)
            if excess > 0:
                warning_lines.append(
                    f"'{st_name}': 최대 {peak}개 동시 선택 (해당 시간대 TX 용량 초과분 {excess}개) → Tab3에서 커맨딩 대기/스왑될 수 있음"
                )

        if warning_lines:
            self.lbl_tx_warning.setText("⚠️ TX 사전 경고 (실제 충돌 여부는 Tab3에서 확정됩니다):\n" + "\n".join(warning_lines))
            self.lbl_tx_warning.setVisible(True)
        else:
            self.lbl_tx_warning.setVisible(False)

    def update_summary_dashboard(self):
        if not self.main_app.calculated_passes:
            self.lbl_summary_bar.setText("📊 Satellite Pass Distribution Summary: No data calculated.")
            self.lbl_tx_warning.setVisible(False)
            return
            
        sat_stats = {}
        for p in self.main_app.calculated_passes:
            sat_clean = p['satellite'].split("(")[0].strip()
            if sat_clean not in sat_stats:
                sat_stats[sat_clean] = {'selected_count': 0, 'total_count': 0, 'total_duration_sec': 0.0}
                
            sat_stats[sat_clean]['total_count'] += 1
            if p.get('selected', False):
                sat_stats[sat_clean]['selected_count'] += 1
                sat_stats[sat_clean]['total_duration_sec'] += float(p.get('duration', 0))
                
        summary_tokens = []
        for sat_name, stats in sorted(sat_stats.items()):
            dur_min = stats['total_duration_sec'] / 60.0
            summary_tokens.append(f"🛰️ <b>{sat_name}</b>: {stats['selected_count']}/{stats['total_count']} passes ({dur_min:.1f} min)")
            
        summary_text = "📊 <b>Pass Allocation Summary:</b> &nbsp;&nbsp;|&nbsp;&nbsp; " + " &nbsp;&nbsp;|&nbsp;&nbsp; ".join(summary_tokens)
        self.lbl_summary_bar.setText(summary_text)
        self.update_tx_warning_banner()

    def _populate_table_base(self):
        if getattr(self.main_app, 'is_populating', False): return
        self.table.setRowCount(0)
        if not self.main_app.calculated_passes: return
            
        self.main_app.is_populating = True
        self.table.blockSignals(True)
        try:
            self.table.setRowCount(len(self.main_app.calculated_passes))
            from core.color_manager import color_manager
            
            show_conflict_highlight = self.chk_highlight_conflict.isChecked()
            
            for row_idx, p in enumerate(self.main_app.calculated_passes):
                chk_item = QTableWidgetItem()
                chk_item.setCheckState(Qt.CheckState.Checked if p.get('selected', True) else Qt.CheckState.Unchecked)
                chk_item.setData(Qt.ItemDataRole.UserRole, (row_idx, p.get('conflict_group', None), p['station']))
                self.table.setItem(row_idx, 0, chk_item)
                
                self.table.setItem(row_idx, 1, QTableWidgetItem(p['station']))
                self.table.setItem(row_idx, 2, QTableWidgetItem(p['satellite']))
                self.table.setItem(row_idx, 3, QTableWidgetItem(f"Pass {p['pass_no']}"))
                
                aos_val = tz_manager.format_datetime(p['aos'])
                los_val = tz_manager.format_datetime(p['los'])
                
                self.table.setItem(row_idx, 4, QTableWidgetItem(aos_val))
                self.table.setItem(row_idx, 5, QTableWidgetItem(los_val))
                self.table.setItem(row_idx, 6, QTableWidgetItem(str(p['duration'])))
                self.table.setItem(row_idx, 7, QTableWidgetItem(str(p['max_el'])))
                
                status_text = p.get('status', 'Normal')
                status_item = QTableWidgetItem(status_text)
                
                if self.color_mode == "SATELLITE":
                    sat_raw = str(p['satellite'])
                    _, base_color = color_manager.get_colors(sat_raw)
                else:
                    st_raw = str(p['station'])
                    _, base_color = color_manager.get_station_colors(st_raw)

                if "Conflict" in status_text and show_conflict_highlight:
                    if not status_text.startswith("⚠️"):
                        status_item.setText(f"⚠️ {status_text}")
                    status_item.setForeground(QColor(180, 0, 0))
                    status_item.setFont(QFont("", -1, QFont.Weight.Bold))
                    row_color = QColor(
                        min(255, base_color.red() + 25),
                        max(0, base_color.green() - 25),
                        max(0, base_color.blue() - 25)
                    )
                else:
                    row_color = base_color

                self.table.setItem(row_idx, 8, status_item)

                for col_idx in range(self.table.columnCount()):
                    cell = self.table.item(row_idx, col_idx)
                    if cell:
                        cell.setBackground(row_color)
                    
            self.update_summary_dashboard()
        finally:
            self.table.blockSignals(False)
            self.main_app.is_populating = False

    def click_view_gantt_chart(self):
        if not self.main_app.calculated_passes:
            QMessageBox.warning(self, "Warning", "Please calculate or import pass schedule first.")
            return
        dialog = GanttChartDialog(
            calculated_passes=self._visible_passes(),
            color_mode=self.color_mode,
            parent=self
        )
        dialog.exec()

    def click_view_orbit_map(self):
        if not self.main_app.calculated_passes:
            QMessageBox.warning(self, "Warning", "Please calculate or import pass schedule first.")
            return

        dialog = OrbitMapDialog(
            calculated_passes=self.main_app.calculated_passes,
            station_data=self.main_app.station_data,
            color_mode=self.color_mode,
            parent=self
        )
        dialog.exec()

    def handle_table_lock(self, item):
        if self.main_app.is_populating or item.column() != 0:
            return
            
        user_data = item.data(Qt.ItemDataRole.UserRole)
        if not user_data:
            return
            
        current_row, _, _ = user_data
        is_checked = (item.checkState() == Qt.CheckState.Checked)
        self.main_app.calculated_passes[current_row]['selected'] = is_checked

        # 💡 [M3] 사용자가 수동으로 체크(선택)했을 때, 이 지상국의 안테나 용량을
        #    초과하게 되는지 확인해서 알려줍니다. 강제로 막지는 않습니다 - 사용자가
        #    의도적으로 용량을 넘겨 확인하고 싶은 경우도 있을 수 있으니, 정보 제공용 경고입니다.
        if is_checked:
            self._warn_if_capacity_exceeded(current_row)

        self.update_summary_dashboard()

    def _warn_if_capacity_exceeded(self, row_idx):
        """이 패스를 선택한 결과, 같은 지상국·같은 시간대에 겹치는 '선택된' 패스 개수가
        해당 지상국의 RX 용량(안테나 대수)을 넘는지 확인하고, 넘으면 경고창을 띄웁니다."""
        target = self.main_app.calculated_passes[row_idx]
        st_name = target.get('station', '')

        station_capacity = {
            st[0]: (st[5] if len(st) > 5 else 1)
            for st in getattr(self.main_app, 'station_data', [])
        }
        capacity = station_capacity.get(st_name, 1)

        overlapping_selected = [
            p for p in self.main_app.calculated_passes
            if p is not target
            and p.get('station') == st_name
            and p.get('selected', False)
            and not (p.get('los', '') <= target.get('aos', '') or p.get('aos', '') >= target.get('los', ''))
        ]
        # 자기 자신 포함 총 동시 선택 개수
        total_concurrent = len(overlapping_selected) + 1

        if total_concurrent > capacity:
            QMessageBox.warning(
                self, "안테나 용량 초과 경고",
                f"'{st_name}' 지상국은 동시에 {capacity}개까지만 수신 가능합니다.\n"
                f"현재 이 시간대에 {total_concurrent}개의 패스가 선택되어 있어 용량을 초과합니다.\n\n"
                f"(선택은 그대로 유지됩니다 - 의도적인 선택이라면 무시하셔도 됩니다)"
            )

    def click_export_csv(self):
        if not self.main_app.calculated_passes: return
        path, _ = QFileDialog.getSaveFileName(self, "Save CSV Schedule", self.pass_output_dir, "CSV Files (*.csv)")
        if path: export_to_csv(path, self.main_app.calculated_passes, include_kst=tz_manager.show_kst_alongside)
    
    def click_export_yaml(self):
        if not self.main_app.calculated_passes: return
        path, _ = QFileDialog.getSaveFileName(self, "Save YAML Schedule", self.pass_output_dir, "YAML Files (*.yaml)")
        if path:
            # 💡 선택된 패스와 함께 전체 계산 패스 풀을 넘겨 Tab 3 스왑에 활용
            export_to_yaml(
                path, self.main_app.calculated_passes,
                all_passes=getattr(self.main_app, 'calculated_passes', None),
                station_data=getattr(self.main_app, 'station_data', None),
                antenna_overrides=getattr(self.main_app, 'antenna_overrides', None), include_kst=tz_manager.show_kst_alongside)

    def set_all_checkboxes(self, check_state):
        if not self.main_app.calculated_passes: return
        self.main_app.is_populating = True
        target_state = Qt.CheckState.Checked if check_state else Qt.CheckState.Unchecked
        for r in range(self.table.rowCount()):
            if self.table.isRowHidden(r):
                continue  # 💡 숨겨진 행(필터 제외 패스)은 전체 선택/해제 대상에서 제외 - 보이는 것만 적용
            item = self.table.item(r, 0)
            if item:
                item.setCheckState(target_state)
                self.main_app.calculated_passes[r]['selected'] = check_state
        self.main_app.is_populating = False
        self.populate_table()

    def click_export_excel(self):
        if not self.main_app.calculated_passes: return
        if not any(p['selected'] for p in self.main_app.calculated_passes):
            QMessageBox.warning(self, "Warning", "No passes are selected.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save Colorized Excel Schedule", self.pass_output_dir, "Excel Files (*.xlsx)")
        if path:
            success, msg = export_to_excel_with_color(
                path, self.main_app.calculated_passes,
                station_data=getattr(self.main_app, 'station_data', None),
                antenna_overrides=getattr(self.main_app, 'antenna_overrides', None), include_kst=tz_manager.show_kst_alongside)
            if success:
                QMessageBox.information(self, "Export Success", "Excel file generated successfully!")
            else:
                QMessageBox.critical(self, "Export Error", f"Failed to save Excel file:\n{msg}")

    # ==========================================================================
    # 💡 UTC + KST 동시 표시 / 필터로 제외된 패스 숨기기
    # ==========================================================================
    def _display_mode_from_combo(self):
        text = self.combo_tz.currentText()
        if text == DUAL_TZ_TEXT:
            return "UTC+KST"
        return "KST" if text.upper().startswith("KST") else "UTC"

    def _set_display_mode_ui(self, mode):
        """저장된 표시 방식("UTC"/"KST"/"UTC+KST")을 콤보박스에 반영"""
        if mode == "UTC+KST":
            idx = self.combo_tz.findText(DUAL_TZ_TEXT)
        elif mode == "KST":
            idx = 1
        else:
            idx = 0
        self.combo_tz.setCurrentIndex(max(idx, 0))

    def on_timezone_changed(self, *args):
        # 기존 단일 타임존(UTC/KST) 전환 로직을 먼저 실행하고,
        # "UTC + KST"는 UTC를 기준 시간축으로 두고 KST 열을 덧붙이는 모드이므로 이어서 상태를 맞춥니다.
        try:
            self._on_timezone_changed_base(*args)
        except TypeError:
            self._on_timezone_changed_base()
        tz_manager.set_display_mode(self._display_mode_from_combo())
        self.populate_table()
        tab3 = getattr(self.main_app, 'tab3', None)
        if tab3 is not None and hasattr(tab3, 'on_timezone_mode_changed'):
            tab3.on_timezone_mode_changed()

    def populate_table(self, *_args):
        # 이전에 끼워 넣은 KST 열이 있으면 제거해서 기본 9열 상태로 되돌린 뒤 원래 로직으로 채웁니다.
        if getattr(self, '_kst_cols_inserted', False):
            self.table.removeColumn(7)
            self.table.removeColumn(6)
            self._kst_cols_inserted = False
        self._populate_table_base()
        if tz_manager.show_kst_alongside and self.table.rowCount() > 0:
            self._insert_kst_columns()
        self._update_time_headers()
        self.apply_filtered_row_visibility()

    def _insert_kst_columns(self):
        """LOS(UTC) 열 바로 뒤에 AOS(KST), LOS(KST) 열을 끼워 넣습니다 (순서: UTC AOS, UTC LOS, KST AOS, KST LOS)."""
        self.table.insertColumn(6)
        self.table.insertColumn(7)
        self._kst_cols_inserted = True
        passes = self.main_app.calculated_passes
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        for row in range(min(self.table.rowCount(), len(passes))):
            p = passes[row]
            src = self.table.item(row, 5)   # LOS(UTC) 셀의 색/서식/속성을 그대로 따라감
            for col, dt in ((6, p['aos']), (7, p['los'])):
                item = QTableWidgetItem(tz_manager.format_kst(dt))
                if src is not None:
                    item.setBackground(src.background())
                    item.setForeground(src.foreground())
                    item.setFont(src.font())
                    item.setFlags(src.flags())
                self.table.setItem(row, col, item)

    def _update_time_headers(self):
        if self.table.columnCount() == 11:
            labels = {4: "AOS (UTC)", 5: "LOS (UTC)", 6: "AOS (KST)", 7: "LOS (KST)"}
        else:
            tz = tz_manager.current_tz
            labels = {4: f"AOS ({tz})", 5: f"LOS ({tz})"}
        for col, text in labels.items():
            self.table.setHorizontalHeaderItem(col, QTableWidgetItem(text))

    def _is_pass_hidden(self, p):
        return self.chk_hide_filtered.isChecked() and is_hidden_when_hide_filtered(p)

    def apply_filtered_row_visibility(self, *_args):
        """'필터 제외 패스 숨기기' 상태에 맞춰 행을 숨기거나 보여줍니다 (행 순서/인덱스는 그대로 유지)."""
        passes = self.main_app.calculated_passes or []
        for r in range(min(self.table.rowCount(), len(passes))):
            self.table.setRowHidden(r, self._is_pass_hidden(passes[r]))

    def _visible_passes(self):
        """현재 화면에 보이는 패스들 (간트 차트 등 다른 화면에 넘길 때 사용)"""
        return [p for p in (self.main_app.calculated_passes or []) if not self._is_pass_hidden(p)]
