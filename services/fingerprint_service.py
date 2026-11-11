from __future__ import annotations

from data.repository import Repository


class FingerprintService:
    def __init__(
        self,
        repository,
        enabled=False,
        port="/dev/ttyUSB0",
        baudrate=57600,
        start_id=0,
        end_id=300,
    ):
        self.repository = repository
        self.enabled = enabled
        self.port = port
        self.baudrate = baudrate
        self.start_id = start_id
        self.end_id = end_id

        if self.enabled:
            from drivers.FingerModule import FingerPrintDevManager
            self.fp = FingerPrintDevManager(self.port, self.baudrate)
            self.fp.deviceInit()

    def _next_finger_id(self) -> int:
        rows = self.repository.fetch_all(
            "SELECT finger_id FROM user WHERE finger_id IS NOT NULL"
        )
        used = {int(row["finger_id"]) for row in rows if row["finger_id"] is not None}
        for finger_id in range(int(self.start_id), int(self.end_id) + 1):
            if finger_id not in used:
                return finger_id
        raise RuntimeError("指纹模板ID已用完，请清理旧用户或扩大配置范围")

    def register_fingerprint(self) -> tuple[bool, int | None]:
        if not self.enabled:
            return True, self._next_finger_id()

        if self.fp is None:
            return False, None

        finger_id = self._next_finger_id()

        def wait_finger_up(step: int):
            print(f"第 {step} 次录入后请抬手")

        def recognise_done(step: int):
            print(f"第 {step} 次录入完成")

        ok = self.fp.recordeFingerPoint(
            fingerId=finger_id,
            times=2,
            waitFingerUp=wait_finger_up,
            recognisePerTime=recognise_done,
        )

        return bool(ok), finger_id if ok else None

    def verify(self) -> tuple[bool, int | None, int | None]:
        if not self.enabled:
            return True, 1, 100

        if self.fp is None:
            return False, None, None

        result = self.fp.checkFingerChar(self.start_id, self.end_id)
        if not result:
            return False, None, None

        found_id, score = result
        if found_id is None:
            return False, None, score

        return True, found_id, score
