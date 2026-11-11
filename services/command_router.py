from __future__ import annotations

from typing import Callable, Iterable, Optional

from common.logger import get_logger


logger = get_logger("command_router")


class CommandRouter:
    REMOVE_CHARS = set(" \t\r\n,，。.!！?？;；:：、\"'“”‘’（）()[]{}<>《》【】/\\|_-+=~`·")
    COMMAND_PHRASES = (
        "开灯", "打开灯", "打开灯光", "灯打开", "点亮灯", "打开全部灯", "打开所有灯", "全屋开灯",
        "开客厅灯", "打开客厅灯", "客厅开灯", "关闭客厅灯", "关客厅灯", "客厅关灯",
        "开卧室灯", "打开卧室灯", "卧室开灯", "关闭卧室灯", "关卧室灯", "卧室关灯",
        "开卫生间灯", "打开卫生间灯", "卫生间开灯", "关闭卫生间灯", "关卫生间灯", "卫生间关灯",
        "开厕所灯", "打开厕所灯", "厕所开灯", "关闭厕所灯", "关厕所灯", "厕所关灯",
        "开红灯", "打开红灯", "关红灯", "关闭红灯",
        "开黄灯", "打开黄灯", "关黄灯", "关闭黄灯",
        "开绿灯", "打开绿灯", "关绿灯", "关闭绿灯",
        "屋里有点暗", "好暗", "好黑", "好黑呀", "太黑了", "需要照明",
        "关灯", "关闭灯", "关闭灯光", "灯关掉", "熄灯", "关闭全部灯", "关闭所有灯", "全屋关灯",
        "开风扇", "打开风扇", "启动风扇", "风扇打开", "我有点热", "好热", "太热了", "有点闷",
        "关风扇", "关闭风扇", "停止风扇", "风扇关闭", "风扇关掉", "不要吹风", "风太大",
        "开门", "打开门", "打开门禁", "门打开", "解锁门",
        "关门", "关闭门", "关闭门禁", "门关上", "锁门",
        "刷新状态", "更新状态", "刷新设备", "查看状态", "当前状态",
        "打开注册页", "打开注册页面", "用户注册", "注册用户", "注册新用户", "添加用户", "注册页面", "进入注册页",
        "关闭注册页", "关闭注册页面", "退出注册页", "退出注册页面",
        "打开人脸页", "打开人脸页面", "打开人脸识别页", "人脸识别", "人脸登录", "登录页面",
        "关闭人脸页", "关闭人脸页面", "关闭人脸识别", "退出人脸识别", "返回首页",
        "关闭程序", "退出程序", "停止程序", "结束程序", "关掉程序", "关程序",
        "关闭软件", "退出软件", "关闭系统", "退出系统", "关闭应用", "退出应用",
        "你是谁", "你叫什么", "你能做什么", "有什么功能", "介绍一下项目",
    )

    def __init__(
        self,
        device_service,
        home_page=None,
        ui_executor: Optional[Callable] = None,
        llm_client=None,
        shutdown_callback: Optional[Callable[[], None]] = None,
    ):
        self.device_service = device_service
        self.home_page = home_page
        self.ui_executor = ui_executor
        self.llm_client = llm_client
        self.shutdown_callback = shutdown_callback
        self._shutdown_requested = False

    def set_home_page(self, home_page, ui_executor: Optional[Callable] = None) -> None:
        self.home_page = home_page
        if ui_executor is not None:
            self.ui_executor = ui_executor

    def set_shutdown_callback(self, callback: Optional[Callable[[], None]]) -> None:
        self.shutdown_callback = callback

    def pop_shutdown_requested(self) -> bool:
        requested = self._shutdown_requested
        self._shutdown_requested = False
        return requested

    def perform_shutdown(self) -> None:
        if callable(self.shutdown_callback):
            self.shutdown_callback()

    def recognition_phrases(self):
        return list(self.COMMAND_PHRASES)

    @staticmethod
    def normalize_text(text: str) -> str:
        text = (text or "").lower()
        return "".join(ch for ch in text if ch not in CommandRouter.REMOVE_CHARS)

    def _contains_any(self, normalized_text: str, aliases: Iterable[str]) -> bool:
        for alias in aliases:
            if self.normalize_text(alias) in normalized_text:
                return True
        return False

    def _invoke_first(self, names, *args):
        for name in names:
            fn = getattr(self.device_service, name, None)
            if callable(fn):
                return fn(*args)
        raise AttributeError("No callable device method found: %s" % ", ".join(names))

    def _run_on_ui(self, fn: Callable[[], None]) -> None:
        if not callable(fn):
            return
        if callable(self.ui_executor):
            self.ui_executor(fn)
            return
        fn()

    def _refresh_ui_state(self) -> None:
        if self.home_page and hasattr(self.home_page, "refresh_state"):
            self._run_on_ui(self.home_page.refresh_state)

    def _show_action_feedback(self, intent: str) -> None:
        if self.home_page and hasattr(self.home_page, "show_action_feedback"):
            self._run_on_ui(lambda: self.home_page.show_action_feedback(intent))

    def _open_register_page(self) -> None:
        if self.home_page and hasattr(self.home_page, "on_register_clicked"):
            self._run_on_ui(self.home_page.on_register_clicked)

    def _open_face_page(self) -> None:
        if self.home_page and hasattr(self.home_page, "on_face_clicked"):
            self._run_on_ui(self.home_page.on_face_clicked)

    def _close_register_page(self) -> bool:
        if self.home_page and hasattr(self.home_page, "close_register_page"):
            self._run_on_ui(self.home_page.close_register_page)
            return True
        return False

    def _close_face_page(self) -> bool:
        if self.home_page and hasattr(self.home_page, "close_face_page"):
            self._run_on_ui(self.home_page.close_face_page)
            return True
        return False

    def _back_home(self) -> bool:
        if self.home_page and hasattr(self.home_page, "close_child_pages"):
            self._run_on_ui(self.home_page.close_child_pages)
            return True
        return False

    def _llm_active(self) -> bool:
        return self.llm_client is not None and bool(getattr(self.llm_client, "enabled", False))

    def _execute_intent(self, intent: str) -> Optional[str]:
        self._show_action_feedback(intent)

        if intent == "open_register_page":
            self._open_register_page()
            return "已打开注册页面"
        if intent == "open_face_page":
            self._open_face_page()
            return "已打开人脸识别页面"
        if intent == "close_register_page":
            closed = self._close_register_page()
            return "已关闭注册页面" if closed else "注册页面未打开"
        if intent == "close_face_page":
            closed = self._close_face_page()
            return "已关闭人脸识别页面" if closed else "人脸识别页面未打开"
        if intent == "back_home":
            closed = self._back_home()
            return "已返回首页" if closed else "当前已在首页"
        if intent == "refresh_status":
            self._refresh_ui_state()
            return "状态已刷新"
        if intent == "turn_on_light":
            self._invoke_first(("turn_on_all_lights",))
            self._refresh_ui_state()
            return "已打开全部灯光"
        if intent == "turn_off_light":
            self._invoke_first(("turn_off_all_lights",))
            self._refresh_ui_state()
            return "已关闭全部灯光"
        if intent == "turn_on_living_light":
            self._invoke_first(("turn_on_red",))
            self._refresh_ui_state()
            return "已打开客厅灯"
        if intent == "turn_off_living_light":
            self._invoke_first(("turn_off_red",))
            self._refresh_ui_state()
            return "已关闭客厅灯"
        if intent == "turn_on_bedroom_light":
            self._invoke_first(("turn_on_yellow",))
            self._refresh_ui_state()
            return "已打开卧室灯"
        if intent == "turn_off_bedroom_light":
            self._invoke_first(("turn_off_yellow",))
            self._refresh_ui_state()
            return "已关闭卧室灯"
        if intent == "turn_on_bathroom_light":
            self._invoke_first(("turn_on_green",))
            self._refresh_ui_state()
            return "已打开卫生间灯"
        if intent == "turn_off_bathroom_light":
            self._invoke_first(("turn_off_green",))
            self._refresh_ui_state()
            return "已关闭卫生间灯"
        if intent == "fan_on":
            self._invoke_first(("fan_on", "turn_on_fan", "open_fan"))
            self._refresh_ui_state()
            return "已打开风扇"
        if intent == "fan_off":
            self._invoke_first(("fan_off", "turn_off_fan", "close_fan"))
            self._refresh_ui_state()
            return "已关闭风扇"
        if intent == "open_door":
            self._invoke_first(("open_door", "door_on", "turn_on_door"))
            self._refresh_ui_state()
            return "门已打开"
        if intent == "close_door":
            self._invoke_first(("close_door", "door_off", "turn_off_door"))
            self._refresh_ui_state()
            return "门已关闭"
        return None

    def _route_rule(self, normalized: str) -> Optional[str]:
        if not normalized:
            return "我没有听清，请再说一遍"

        llm_active = self._llm_active()

        if not llm_active and self._contains_any(normalized, ("你是谁", "你叫什么", "你叫什么名字")):
            return "我是离线语音助手"

        if not llm_active and self._contains_any(normalized, ("你能做什么", "你会做什么", "可以做什么", "有什么功能", "功能介绍")):
            return "我可以控制客厅、卧室、卫生间灯光，也能控制风扇和门禁"

        if not llm_active and self._contains_any(normalized, ("介绍一下项目", "项目介绍", "介绍项目", "介绍一下系统")):
            return "本项目实现语音控制、人脸识别、指纹门禁和环境监测"

        if self._contains_any(
            normalized,
            (
                "关闭程序", "退出程序", "停止程序", "结束程序", "关掉程序", "关程序",
                "关闭软件", "退出软件", "关闭系统", "退出系统", "关闭应用", "退出应用",
            ),
        ):
            self._shutdown_requested = True
            return "正在关闭程序"

        if self._contains_any(normalized, ("关闭人脸页", "关闭人脸页面", "关闭人脸识别", "退出人脸页", "退出人脸页面", "退出人脸识别", "关掉人脸页", "关掉人脸识别")):
            return self._execute_intent("close_face_page")

        if self._contains_any(normalized, ("关闭注册页", "关闭注册页面", "退出注册页", "退出注册页面", "关掉注册页", "关掉注册页面")):
            return self._execute_intent("close_register_page")

        if self._contains_any(normalized, ("返回首页", "回到首页", "退出页面", "关闭页面", "返回主页", "回到主页")):
            return self._execute_intent("back_home")

        if self._contains_any(normalized, ("打开注册页", "打开注册页面", "用户注册", "注册用户", "注册新用户", "添加用户", "注册页面", "进入注册页")):
            return self._execute_intent("open_register_page")

        if self._contains_any(
            normalized,
            ("打开人脸页", "打开人脸页面", "打开人脸识别页", "人脸识别", "人脸登录", "登录页面"),
        ):
            return self._execute_intent("open_face_page")

        if self._contains_any(normalized, ("刷新状态", "更新状态", "刷新设备", "查看状态", "当前状态")):
            return self._execute_intent("refresh_status")

        if self._contains_any(normalized, ("有点热", "太热", "很热", "好热", "屋里热", "房间热", "有点闷", "太闷", "降温", "凉快一点")):
            return self._execute_intent("fan_on")

        if self._contains_any(
            normalized,
            (
                "有点冷", "太冷", "很冷", "好冷", "风太大", "不要吹风", "别吹风", "关掉风",
                "关闭风尚", "关风尚", "停止风尚", "关闭通风", "关通风", "关闭通车", "关通车",
            ),
        ):
            return self._execute_intent("fan_off")

        if self._contains_any(
            normalized,
            ("开客厅灯", "打开客厅灯", "客厅开灯", "客厅灯打开", "打开红灯", "开红灯", "红灯打开"),
        ):
            return self._execute_intent("turn_on_living_light")

        if self._contains_any(
            normalized,
            ("关客厅灯", "关闭客厅灯", "客厅关灯", "客厅灯关闭", "客厅灯关掉", "关闭红灯", "关红灯", "红灯关闭", "红灯关掉"),
        ):
            return self._execute_intent("turn_off_living_light")

        if self._contains_any(
            normalized,
            ("开卧室灯", "打开卧室灯", "卧室开灯", "卧室灯打开", "打开黄灯", "开黄灯", "黄灯打开"),
        ):
            return self._execute_intent("turn_on_bedroom_light")

        if self._contains_any(
            normalized,
            ("关卧室灯", "关闭卧室灯", "卧室关灯", "卧室灯关闭", "卧室灯关掉", "关闭黄灯", "关黄灯", "黄灯关闭", "黄灯关掉"),
        ):
            return self._execute_intent("turn_off_bedroom_light")

        if self._contains_any(
            normalized,
            (
                "开卫生间灯", "打开卫生间灯", "卫生间开灯", "卫生间灯打开",
                "开厕所灯", "打开厕所灯", "厕所开灯", "厕所灯打开",
                "开洗手间灯", "打开洗手间灯", "洗手间开灯", "洗手间灯打开",
                "打开绿灯", "开绿灯", "绿灯打开",
            ),
        ):
            return self._execute_intent("turn_on_bathroom_light")

        if self._contains_any(
            normalized,
            (
                "关卫生间灯", "关闭卫生间灯", "卫生间关灯", "卫生间灯关闭", "卫生间灯关掉",
                "关厕所灯", "关闭厕所灯", "厕所关灯", "厕所灯关闭", "厕所灯关掉",
                "关洗手间灯", "关闭洗手间灯", "洗手间关灯", "洗手间灯关闭", "洗手间灯关掉",
                "关闭绿灯", "关绿灯", "绿灯关闭", "绿灯关掉",
            ),
        ):
            return self._execute_intent("turn_off_bathroom_light")

        if self._contains_any(
            normalized,
            ("有点暗", "太暗", "很暗", "好暗", "屋里暗", "房间暗", "看不清", "需要照明", "好黑", "太黑", "很黑", "黑呀", "屋里黑", "房间黑"),
        ):
            return self._execute_intent("turn_on_light")

        if self._contains_any(normalized, ("太亮", "很亮", "有点亮", "睡觉", "休息了")):
            return self._execute_intent("turn_off_light")

        if self._contains_any(normalized, ("开灯", "打开灯", "打开灯光", "灯打开", "点亮灯", "打开全部灯", "打开所有灯", "全屋开灯")):
            return self._execute_intent("turn_on_light")

        if self._contains_any(normalized, ("关灯", "关闭灯", "关闭灯光", "灯关掉", "熄灯", "关闭全部灯", "关闭所有灯", "全屋关灯")):
            return self._execute_intent("turn_off_light")

        if self._contains_any(normalized, ("开风扇", "打开风扇", "启动风扇", "风扇打开")):
            return self._execute_intent("fan_on")

        if self._contains_any(
            normalized,
            (
                "关风扇", "关闭风扇", "停止风扇", "风扇关闭", "风扇关掉",
                "关风尚", "关闭风尚", "停止风尚", "风尚关闭", "风尚关掉",
                "关通风", "关闭通风", "关通车", "关闭通车",
            ),
        ):
            return self._execute_intent("fan_off")

        if self._contains_any(normalized, ("开门", "打开门", "门打开", "解锁门")):
            return self._execute_intent("open_door")

        if self._contains_any(normalized, ("关门", "关闭门", "门关上", "把门关上", "锁门", "门锁上")):
            return self._execute_intent("close_door")

        return None

    def route(self, text: str) -> str:
        normalized = self.normalize_text(text)
        rule_reply = self._route_rule(normalized)
        if rule_reply:
            return rule_reply

        if normalized in ("开", "关", "打开", "关闭", "启动", "停止", "打开一下", "关闭一下"):
            logger.info("Ambiguous voice command rejected: %s", text)
            return "请说清楚要控制哪个设备"

        if self._llm_active():
            result = self.llm_client.classify(text)
            if result:
                if result.get("type") == "command":
                    intent = result.get("intent")
                    reply = self._execute_intent(intent) if intent else None
                    if reply:
                        return reply
                    return "我没有理解这条指令"

                reply = str(result.get("reply") or "").strip()
                if reply:
                    return reply

        logger.info("Unmatched voice command: %s", text)
        return "抱歉，我没有理解这条指令"
