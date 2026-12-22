# -*- coding: utf-8 -*-
"""官方 SDK 字段表里登记过的「可触发动作」清单（不是编的）

来源：starcitizen-sdk-sc-5.0.4/crates/sc-field-catalog/fields.toml
      每个字段的 access = { Toggle = "v_xxx" } 就是引擎里合法的动作 id；
      另有 api.proto 注释里点名的 v_invoke_ping（可长按）。

游戏在线时 ListTriggerableActions 会返回当前这艘船真正能用的完整清单（实测 191 条），
界面上永远以游戏返回的为准；下面这张底表是给「游戏没开」时先摆按钮用的，
同时给游戏返回的英文 id 配中文名。
"""

# (动作 id, 中文名, 分组, 是否可长按)
SDK_ACTIONS = [
    ("v_toggle_landing_system", "起落架 收/放", "起落架与变形", False),
    ("v_vtol_toggle", "VTOL 推进模式", "起落架与变形", False),
    ("v_transform_deploy", "变形 展开", "起落架与变形", False),
    ("v_transform_retract", "变形 收起", "起落架与变形", False),

    ("v_power_toggle", "全船电力 开/关", "电力", False),
    ("v_power_toggle_thrusters", "引擎电源", "电力", False),
    ("v_power_toggle_weapons", "武器电源", "电力", False),
    ("v_power_toggle_shields", "护盾电源", "电力", False),
    ("v_toggle_qdrive_engagement", "量子跃迁 启动/取消", "量子", False),

    ("v_ifcs_vector_decoupling_toggle", "解耦模式（倒置）", "飞行辅助 IFCS", False),
    ("v_ifcs_toggle_esp", "增强摇杆精度 ESP", "飞行辅助 IFCS", False),
    ("v_ifcs_gravity_compensation_toggle", "重力补偿", "飞行辅助 IFCS", False),
    ("v_ifcs_toggle_gforce_safety", "G 力保护", "飞行辅助 IFCS", False),
    ("v_ifcs_throttle_swap_mode", "巡航控制", "飞行辅助 IFCS", False),
    ("v_ifcs_speed_limiter_toggle", "速度限制器", "飞行辅助 IFCS", False),
    ("v_ifcs_proximity_assist_toggle", "近地辅助", "飞行辅助 IFCS", False),
    ("v_ifcs_stability_toggle", "稳定辅助", "飞行辅助 IFCS", False),
    ("v_ifcs_core_toggle", "IFCS 核心", "飞行辅助 IFCS", False),
    ("v_ifcs_wind_compensation_toggle", "风补偿", "飞行辅助 IFCS", False),
    ("v_ifcs_command_toggle", "舵面控制行为", "飞行辅助 IFCS", False),
    ("v_master_mode_cycle", "主模式 循环（NAV/SCM）", "飞行辅助 IFCS", False),

    ("v_weapon_gimbals_state_toggle", "武器万向节锁定", "武器", False),
    ("v_weapon_staggered_fire_toggle", "交替射击", "武器", False),
    ("v_weapon_pip_prec_line_toggle", "精确瞄准线", "武器", False),
    ("v_weapon_pip_combination_type_toggle", "单点融合 PIP", "武器", False),
    ("v_weapon_pip_toggle_lead_lag", "提前 / 滞后指示", "武器", False),
    ("v_weapon_pip_fade_toggle", "指示点淡出", "武器", False),
    ("v_weapon_ui_scale_toggle", "武器 UI 放大", "武器", False),
    ("v_set_guns_mode", "切到 武器模式", "武器", False),

    ("v_lights", "外部灯光", "灯光与舱门", False),
    ("v_lights_on", "开灯", "灯光与舱门", False),
    ("v_lights_off", "关灯", "灯光与舱门", False),
    ("v_light_amplification_toggle", "增光 LAMP", "灯光与舱门", False),
    ("v_toggle_all_doors", "全部舱门 开/关", "灯光与舱门", False),
    ("v_open_all_doors", "全开舱门", "灯光与舱门", False),
    ("v_close_all_doors", "全关舱门", "灯光与舱门", False),
    ("v_toggle_all_doorlocks", "舱门锁 开/关", "灯光与舱门", False),
    ("v_lock_all_doors", "全锁舱门", "灯光与舱门", False),
    ("v_unlock_all_doors", "全解锁舱门", "灯光与舱门", False),

    ("v_invoke_ping", "扫描 Ping（可长按）", "雷达与其它", True),
    ("v_scanning_trigger_scan", "扫描", "雷达与其它", False),
    ("v_atc_request", "请求空管 ATC", "雷达与其它", False),
    ("v_toggle_docking_request", "请求对接", "雷达与其它", False),
    ("v_flightready", "准备起飞 FlightReady", "雷达与其它", False),
    ("v_target_hail", "呼叫目标", "雷达与其它", False),
    ("v_flight_advanced_hud_toggle", "高级 HUD", "雷达与其它", False),
]

# 游戏返回的分类英文 → 中文分组
CAT = {
    "lights_controller": "灯光",
    "player": "玩家",
    "player_choice": "玩家",
    "player_emotes": "表情动作",
    "player_input_optical_tracking": "头瞄 / 眼动 / VR",
    "seat_general": "座位 · 舱门 · 模式",
    "spaceship_docking": "对接",
    "spaceship_general": "飞船通用",
    "spaceship_mining": "采矿",
    "spaceship_movement": "飞行 · 起落架 · IFCS",
    "spaceship_power": "电力",
    "spaceship_quantum": "量子",
    "spaceship_radar": "雷达",
    "spaceship_salvage": "打捞",
    "spaceship_scanning": "扫描",
    "spaceship_target_hailing": "呼叫",
    "spaceship_weapons": "武器",
}

_EMOTE = {
    "agree": "同意", "angry": "生气", "atease": "放松", "attention": "立正",
    "blah": "唠叨", "bored": "无聊", "bow": "鞠躬", "burp": "打嗝",
    "cheer": "欢呼", "chicken": "挑衅", "clap": "鼓掌", "come": "招手",
    "cry": "哭", "dance": "跳舞", "disagree": "反对", "failure": "泄气",
    "flex": "秀肌肉", "flirt": "撩人", "gasp": "惊讶", "gloat": "得意",
    "greet": "问候", "laugh": "大笑", "launch": "跃起", "point": "指",
    "rude": "粗鲁", "salute": "敬礼", "sit": "坐下", "sleep": "躺下",
    "smell": "闻", "taunt": "嘲讽", "threaten": "威胁", "wait": "等待",
    "wave": "挥手", "whistle": "吹口哨",
}

# 英文 id → 中文名（游戏返回的清单靠这张表翻，查不到就自动把下划线换成空格）
LAB = {
    "v_lights": "外部灯光 开/关", "v_lights_on": "开灯", "v_lights_off": "关灯",
    "v_toggle_landing_system": "起落架 收/放",
    "v_deploy_landing_system": "放起落架", "v_retract_landing_system": "收起落架",
    "v_vtol_toggle": "VTOL 开/关", "v_vtol_on": "VTOL 开", "v_vtol_off": "VTOL 关",
    "v_transform_cycle": "变形 循环", "v_transform_deploy": "变形 展开",
    "v_transform_retract": "变形 收起",

    "v_power_toggle": "全船电力 开/关",
    "v_power_toggle_thrusters": "引擎电源", "v_power_toggle_weapons": "武器电源",
    "v_power_toggle_shields": "护盾电源",
    "v_power_set_on": "全部电力 开", "v_power_set_off": "全部电力 关",
    "v_power_set_thrusters_on": "引擎电 开", "v_power_set_thrusters_off": "引擎电 关",
    "v_power_set_weapons_on": "武器电 开", "v_power_set_weapons_off": "武器电 关",
    "v_power_set_shields_on": "护盾电 开", "v_power_set_shields_off": "护盾电 关",

    "v_toggle_qdrive_engagement": "量子跃迁 启动/取消",
    "v_set_quantum_mode": "切到 量子模式",

    "v_ifcs_vector_decoupling_toggle": "解耦模式 开/关",
    "v_ifcs_vector_decoupling_on": "解耦 开", "v_ifcs_vector_decoupling_off": "解耦 关",
    "v_ifcs_toggle_esp": "增强摇杆精度 ESP",
    "v_ifcs_gravity_compensation_toggle": "重力补偿 开/关",
    "v_ifcs_gravity_compensation_on": "重力补偿 开",
    "v_ifcs_gravity_compensation_off": "重力补偿 关",
    "v_ifcs_toggle_gforce_safety": "G 力保护 开/关",
    "v_ifcs_gsafe_on": "G 力保护 开", "v_ifcs_gsafe_off": "G 力保护 关",
    "v_ifcs_throttle_swap_mode": "巡航控制",
    "v_ifcs_throttle_set_sticky": "油门 粘滞", "v_ifcs_throttle_set_normal": "油门 常规",
    "v_ifcs_speed_limiter_toggle": "速度限制器 开/关",
    "v_ifcs_speed_limiter_on": "限速器 开", "v_ifcs_speed_limiter_off": "限速器 关",
    "v_ifcs_speed_limiter_up": "限速 +", "v_ifcs_speed_limiter_down": "限速 −",
    "v_ifcs_proximity_assist_toggle": "近地辅助 开/关",
    "v_ifcs_proximity_assist_on": "近地辅助 开", "v_ifcs_proximity_assist_off": "近地辅助 关",
    "v_ifcs_stability_toggle": "稳定辅助 开/关",
    "v_ifcs_stability_on": "稳定辅助 开", "v_ifcs_stability_off": "稳定辅助 关",
    "v_ifcs_core_toggle": "IFCS 核心 开/关",
    "v_ifcs_core_on": "IFCS 核心 开", "v_ifcs_core_off": "IFCS 核心 关",
    "v_ifcs_wind_compensation_toggle": "风补偿 开/关",
    "v_ifcs_wind_compensation_on": "风补偿 开", "v_ifcs_wind_compensation_off": "风补偿 关",
    "v_ifcs_command_toggle": "舵面控制 开/关",
    "v_ifcs_command_on": "舵面控制 开", "v_ifcs_command_off": "舵面控制 关",
    "v_ifcs_reset_gmeter_max": "重置 G 表峰值",
    "v_master_mode_cycle": "主模式 循环",
    "v_master_mode_set_nav": "主模式 NAV", "v_master_mode_set_scm": "主模式 SCM",
    "v_flight_advanced_hud_toggle": "高级 HUD 开/关",
    "v_flight_advanced_hud_on": "高级 HUD 开", "v_flight_advanced_hud_off": "高级 HUD 关",
    "v_flightready": "准备起飞",

    "v_weapon_gimbals_state_toggle": "武器万向节 锁定/自由",
    "v_weapon_gimbals_state_set_locked": "万向节 锁定",
    "v_weapon_gimbals_state_set_unlocked": "万向节 自由",
    "v_weapon_staggered_fire_toggle": "交替射击 开/关",
    "v_weapon_staggered_fire_on": "交替射击 开", "v_weapon_staggered_fire_off": "交替射击 关",
    "v_weapon_pip_prec_line_toggle": "精确瞄准线 开/关",
    "v_weapon_pip_prec_line_on": "精确瞄准线 开", "v_weapon_pip_prec_line_off": "精确瞄准线 关",
    "v_weapon_pip_combination_type_toggle": "单点融合 开/关",
    "v_weapon_pip_combination_type_set_single": "PIP 单点",
    "v_weapon_pip_combination_type_set_combined_weapon_group": "PIP 组合",
    "v_weapon_pip_toggle_lead_lag": "提前 / 滞后 切换",
    "v_weapon_pip_set_lead": "提前指示", "v_weapon_pip_set_lag": "滞后指示",
    "v_weapon_pip_fade_toggle": "指示点淡出 开/关",
    "v_weapon_pip_fade_on": "指示点淡出 开", "v_weapon_pip_fade_off": "指示点淡出 关",
    "v_weapon_ui_scale_toggle": "武器 UI 放大 开/关",
    "v_weapon_ui_scale_on": "武器 UI 放大 开", "v_weapon_ui_scale_off": "武器 UI 放大 关",

    "v_toggle_all_doors": "全部舱门 开/关", "v_open_all_doors": "全开舱门",
    "v_close_all_doors": "全关舱门",
    "v_toggle_all_doorlocks": "舱门锁 开/关", "v_lock_all_doors": "全锁舱门",
    "v_unlock_all_doors": "全解锁舱门",
    "v_toggle_all_portlocks": "舱口锁 开/关", "v_lock_all_ports": "全锁舱口",
    "v_unlock_all_ports": "全解锁舱口",
    "v_light_amplification_toggle": "增光 LAMP 开/关",
    "v_light_amplification_on": "增光 开", "v_light_amplification_off": "增光 关",

    "v_invoke_ping": "扫描 Ping（可长按）",
    "v_scanning_trigger_scan": "扫描",
    "v_inc_scan_focus_level": "扫描聚焦 +", "v_dec_scan_focus_level": "扫描聚焦 −",
    "v_atc_request": "请求空管 ATC", "v_atc_loading_area_request": "请求装货区",
    "v_toggle_docking_request": "请求对接", "v_target_hail": "呼叫目标",

    "v_set_flight_mode": "切到 飞行模式", "v_set_guns_mode": "切到 武器模式",
    "v_set_scan_mode": "切到 扫描模式", "v_set_mining_mode": "切到 采矿模式",
    "v_set_salvage_mode": "切到 打捞模式", "v_set_refuel_mode": "切到 加油模式",
    "v_operator_mode_cycle_forward": "操作模式 下一个",
    "v_operator_mode_cycle_back": "操作模式 上一个",

    "v_eject": "弹射座椅", "v_emergency_exit": "紧急离舱",
    "v_self_destruct": "自毁（注意！）",
    "v_enter_remote_turret_1": "进入遥控炮塔 1",
    "v_enter_remote_turret_2": "进入遥控炮塔 2",
    "v_enter_remote_turret_3": "进入遥控炮塔 3",

    "mobiglas": "随身电脑 MobiGlas", "toggle_flashlight": "手电", "v_starmap": "星图",
    "toggleEquipHelmet": "戴/摘头盔", "visor_wipe": "擦面罩",
    "pc_pit_inventory": "背包", "headtrack_enabled": "头部追踪 开/关",
    "headtrack_recenter_device": "头部追踪 居中", "hmd_recenter": "VR 居中",
    "hmd_toggle": "VR 开/关", "hmd_theater_mode_toggle": "VR 影院模式",
    "foip_cyclechannel": "FOIP 通道", "foip_viewownplayer": "FOIP 看自己",

    "v_jettison_volatile_cargo": "抛弃挥发货物",
    "v_toggle_mining_laser_type": "采矿激光 类型",
    "v_mining_use_consumable1": "采矿消耗品 1",
    "v_mining_use_consumable2": "采矿消耗品 2",
    "v_mining_use_consumable3": "采矿消耗品 3",
    "v_mining_use_permanent_modifier": "采矿永久模块",
    "v_salvage_toggle_gimbal_mode": "打捞 万向节模式",
    "v_salvage_reset_gimbal": "打捞 重置万向节",
    "v_salvage_increase_beam_spacing": "打捞 光束间距 +",
    "v_salvage_decrease_beam_spacing": "打捞 光束间距 −",
    "v_salvage_toggle_beam_spacing_axis": "打捞 光束轴 切换",
    "v_salvage_focus_all_heads": "打捞 全部头聚焦",
    "v_salvage_focus_left": "打捞 左聚焦", "v_salvage_focus_right": "打捞 右聚焦",
    "v_salvage_focus_fracture": "打捞 裂解", "v_salvage_focus_disintegrate": "打捞 分解",
    "v_salvage_cycle_modifiers_focused": "打捞 模块 聚焦头",
    "v_salvage_cycle_modifiers_left": "打捞 模块 左",
    "v_salvage_cycle_modifiers_right": "打捞 模块 右",
    "v_salvage_cycle_modifiers_structural": "打捞 模块 结构",
    "tractor_beam_vehicle_increase_distance": "牵引光束 拉远",
    "tractor_beam_vehicle_decrease_distance": "牵引光束 拉近",
}

for _k, _v in _EMOTE.items():
    LAB["emote_" + _k] = "表情：" + _v


def label_of(name):
    n = str(name or "")
    if n in LAB:
        return LAB[n]
    for a, l, _c, _h in SDK_ACTIONS:
        if a == n:
            return l
    if n.startswith("v_"):
        n = n[2:]
    return n.replace("_", " ")


def cat_of(c):
    c = str(c or "")
    return CAT.get(c, c or "其它")


# ---- 按钮指示灯：知道真实状态的，就用遥测字段点亮（绿=开/启用，黄=关/禁用）
# 动作名 -> (遥测字段, 是否取反)
STATE = {
    "v_lights": ("lights", 0), "v_lights_on": ("lights", 0), "v_lights_off": ("lights", 0),
    "v_toggle_landing_system": ("gear", 0), "v_deploy_landing_system": ("gear", 0),
    "v_retract_landing_system": ("gear", 0),
    "v_vtol_toggle": ("vtol", 0), "v_vtol_on": ("vtol", 0), "v_vtol_off": ("vtol", 0),
    "v_transform_deploy": ("transform", 0), "v_transform_retract": ("transform", 0),
    "v_transform_cycle": ("transform", 0),

    "v_toggle_all_doors": ("doors", 0), "v_open_all_doors": ("doors", 0),
    "v_close_all_doors": ("doors", 0),
    "v_toggle_all_doorlocks": ("doors_lock", 0), "v_lock_all_doors": ("doors_lock", 0),
    "v_unlock_all_doors": ("doors_lock", 0),

    "v_power_toggle": ("power_on", 0),
    "v_power_toggle_thrusters": ("engines", 0), "v_power_set_thrusters_on": ("engines", 0),
    "v_power_set_thrusters_off": ("engines", 0),
    "v_power_toggle_weapons": ("pwr_weapons", 0), "v_power_set_weapons_on": ("pwr_weapons", 0),
    "v_power_set_weapons_off": ("pwr_weapons", 0),
    "v_power_toggle_shields": ("shield_gen", 0), "v_power_set_shields_on": ("shield_gen", 0),
    "v_power_set_shields_off": ("shield_gen", 0),

    "v_ifcs_vector_decoupling_toggle": ("ifcs_coupled", 1),
    "v_ifcs_vector_decoupling_on": ("ifcs_coupled", 1),
    "v_ifcs_vector_decoupling_off": ("ifcs_coupled", 1),
    "v_ifcs_toggle_esp": ("ifcs_esp", 0),
    "v_ifcs_gravity_compensation_toggle": ("ifcs_gcomp", 0),
    "v_ifcs_gravity_compensation_on": ("ifcs_gcomp", 0),
    "v_ifcs_gravity_compensation_off": ("ifcs_gcomp", 0),
    "v_ifcs_toggle_gforce_safety": ("ifcs_gsafe", 0),
    "v_ifcs_gsafe_on": ("ifcs_gsafe", 0), "v_ifcs_gsafe_off": ("ifcs_gsafe", 0),
    "v_ifcs_throttle_swap_mode": ("ifcs_cruise", 0),
    "v_ifcs_speed_limiter_toggle": ("ifcs_limit", 0),
    "v_ifcs_speed_limiter_on": ("ifcs_limit", 0), "v_ifcs_speed_limiter_off": ("ifcs_limit", 0),
    "v_ifcs_proximity_assist_toggle": ("ifcs_prox", 0),
    "v_ifcs_proximity_assist_on": ("ifcs_prox", 0),
    "v_ifcs_proximity_assist_off": ("ifcs_prox", 0),
    "v_ifcs_stability_toggle": ("ifcs_stab", 0),
    "v_ifcs_stability_on": ("ifcs_stab", 0), "v_ifcs_stability_off": ("ifcs_stab", 0),
    "v_ifcs_core_toggle": ("ifcs_core", 0),
    "v_ifcs_core_on": ("ifcs_core", 0), "v_ifcs_core_off": ("ifcs_core", 0),
    "v_ifcs_wind_compensation_toggle": ("ifcs_wind", 0),
    "v_ifcs_wind_compensation_on": ("ifcs_wind", 0),
    "v_ifcs_wind_compensation_off": ("ifcs_wind", 0),
    "v_ifcs_command_toggle": ("ifcs_command", 0),

    "v_weapon_gimbals_state_toggle": ("gimbal", 0),
    "v_weapon_gimbals_state_set_locked": ("gimbal", 0),
    "v_weapon_gimbals_state_set_unlocked": ("gimbal", 0),
    "v_weapon_pip_toggle_lead_lag": ("lag_pip", 0),
    "v_weapon_pip_set_lead": ("lag_pip", 0), "v_weapon_pip_set_lag": ("lag_pip", 0),
    "v_light_amplification_toggle": ("light_amp", 0),
    "v_light_amplification_on": ("light_amp", 0), "v_light_amplification_off": ("light_amp", 0),

    # ---- 下面这批是「有字段可判、但与动作名不同形」的映射（2026-12-22 补）
    # 三元的第三项 = 命中这个值才算「开」
    "v_master_mode_set_scm": ("mode", 0, "SCM"),
    "v_master_mode_set_nav": ("mode", 0, "NAV"),
    "v_master_mode_cycle": ("mode", 0),
    "v_toggle_qdrive_engagement": ("qt", 0),
    "v_flight_advanced_hud_on": ("hud_scm", 0),
    "v_flight_advanced_hud_off": ("hud_scm", 0),
    "v_flight_advanced_hud_toggle": ("hud_scm", 0),
    "v_weapon_staggered_fire_on": ("wpn_stagger", 0),
    "v_weapon_staggered_fire_off": ("wpn_stagger", 0),
    "v_weapon_staggered_fire_toggle": ("wpn_stagger", 0),
    "v_weapon_pip_prec_line_on": ("wpn_prec", 0),
    "v_weapon_pip_prec_line_off": ("wpn_prec", 0),
    "v_weapon_pip_prec_line_toggle": ("wpn_prec", 0),
    "v_weapon_pip_fade_on": ("wpn_pip_fade", 0),
    "v_weapon_pip_fade_off": ("wpn_pip_fade", 0),
    "v_weapon_pip_fade_toggle": ("wpn_pip_fade", 0),
    "v_weapon_ui_scale_on": ("wpn_magnified", 0),
    "v_weapon_ui_scale_off": ("wpn_magnified", 0),
    "v_weapon_ui_scale_toggle": ("wpn_magnified", 0),
    "v_weapon_pip_combination_type_set_single": ("wpn_single_pip", 0),
    "v_weapon_pip_combination_type_set_combined_weapon_group": ("wpn_single_pip", 0),
    "v_weapon_pip_combination_type_toggle": ("wpn_single_pip", 0),
    "v_ifcs_command_on": ("ifcs_command", 0),
    "v_ifcs_command_off": ("ifcs_command", 0),
    "v_ifcs_speed_limiter_up": ("ifcs_limit", 0),
    "v_ifcs_speed_limiter_down": ("ifcs_limit", 0),
    "v_ifcs_throttle_set_normal": ("ifcs_cruise", 0),
    "v_ifcs_throttle_set_sticky": ("ifcs_cruise", 0),
    "v_ifcs_reset_gmeter_max": ("g_max", 0),
    "v_power_set_on": ("power_on", 0),
    "v_power_set_off": ("power_on", 0),
    # 操纵模式（actor.state.operator_mode）：命中才算开
    "v_set_flight_mode": ("operator", 0, "飞行"),
    "v_set_guns_mode": ("operator", 0, "战斗"),
    "v_set_scan_mode": ("operator", 0, "扫描"),
    "v_scanning_trigger_scan": ("operator", 0, "扫描"),
    "v_set_mining_mode": ("operator", 0, "采矿"),
    "v_set_salvage_mode": ("operator", 0, "打捞"),
    "v_set_refuel_mode": ("operator", 0, "加油"),
    "v_set_quantum_mode": ("operator", 0, "量子导航"),
    "v_enter_remote_turret_1": ("operator", 0, "炮塔"),
    "v_enter_remote_turret_2": ("operator", 0, "炮塔"),
    "v_enter_remote_turret_3": ("operator", 0, "炮塔"),
    "v_operator_mode_cycle_forward": ("operator", 0),
    "v_operator_mode_cycle_back": ("operator", 0),
}

_ON = {"是", "开", "已开", "打开", "放下", "已放下", "展开", "已展开", "部署", "已部署",
       "锁", "已锁", "锁定", "启用", "就绪"}
_OFF = {"否", "关", "已关", "关闭", "收起", "已收起", "未部署", "解锁", "未锁",
        "未启用", "禁用"}


def _norm(raw):
    """把 live 的 bool / int 和 demo 的中文统一成中文词"""
    if raw is True:
        return "是"
    if raw is False:
        return "否"
    if raw is None:
        return ""
    s = str(raw).strip()
    return {"True": "是", "False": "否", "true": "是", "false": "否"}.get(s, s)


_BUSY_WORDS = ("展开中", "收起中", "部署中", "收回中", "过渡", "进行中", "启动中", "充能中")


def state_of_x(name, vals):
    """返回 (灯, 是否在动作中)：1=开(绿) 0=关(黄) -1=不知道(不亮)，第二项 1 表示机械正在动"""
    ent = STATE.get(str(name or ""))
    if not ent or not isinstance(vals, dict):
        return -1, 0
    field = ent[0]
    s = _norm(vals.get(field))
    busy = 1 if (s and (("中" in s and s not in _ON and s not in _OFF)
                        or s in _BUSY_WORDS)) else 0
    return state_of(name, vals), busy


def want_of(name, vals=None):
    """点下去之后这个字段「应该变成什么」。want=None 表示「只要值变了就算成功」"""
    n = str(name or "")
    ent = STATE.get(n)
    if not ent:
        return None, None
    if len(ent) > 2:
        return ent[0], ent[2]
    for suf, w in (("_on", 1), ("_deploy", 1), ("_open", 1), ("_locked", 1),
                   ("_off", 0), ("_retract", 0), ("_close", 0), ("_unlocked", 0)):
        if n.endswith(suf):
            return ent[0], w
    return ent[0], None


def state_of(name, vals):
    """1=开(绿) 0=关(黄) -1=不知道(不亮)"""
    ent = STATE.get(str(name or ""))
    if not ent or not isinstance(vals, dict):
        return -1
    field, inv = ent[0], ent[1]
    expect = ent[2] if len(ent) > 2 else None
    raw = vals.get(field)
    s = _norm(raw)
    if expect is not None:      # 文字型字段：等于期望值才算开（SCM / NAV / 战斗 / 扫描…）
        if not s or s in ("未知", "无", "--", "?"):
            return -1
        v = 1 if s == expect else 0
        return (1 - v) if inv else v
    if field in ("power_on", "g_max", "ifcs_limit"):   # 数值型：不冒充布尔
        if field == "power_on":
            if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                v = 1 if int(raw) >= 9 else 0
                return (1 - v) if inv else v
            if "/" in s:
                a, _, b = s.partition("/")
                v = 1 if a.strip() == b.strip() and a.strip() not in ("", "0") else 0
                return (1 - v) if inv else v
        return -1
    if s in _ON:
        v = 1
    elif s in _OFF:
        v = 0
    else:
        return -1
    return (1 - v) if inv else v


def merge(live):
    """把「游戏实测返回的清单」和「SDK 底表」合起来：游戏在前，缺的用底表补"""
    out, seen = [], {}
    for a in (live or []):
        try:
            n = str(a.get("n") or "")
        except AttributeError:
            continue
        if not n or n in seen:
            continue
        seen[n] = 1
        out.append({"n": n, "c": cat_of(a.get("c")), "h": bool(a.get("h")),
                    "s": "game", "l": label_of(n)})
    for n, l, c, h in SDK_ACTIONS:
        if n in seen:
            continue
        out.append({"n": n, "c": c, "h": h, "s": "sdk", "l": l})
    return out
