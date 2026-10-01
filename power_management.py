"""Temporarily prevent Windows idle sleep on the calling worker thread."""
from contextlib import contextmanager
import ctypes
import sys
from typing import Callable, Iterator

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


@contextmanager
def prevent_idle_sleep(log: Callable[..., None]) -> Iterator[None]:
    """Keep the system awake, not the display; restore on the same thread.

    Does not change power settings or block explicit sleep/lid actions.
    A failed power request warns but does not prevent metadata retrieval.
    """
    if sys.platform != "win32":
        yield
        return

    previous = 0
    set_state = None
    try:
        set_state = ctypes.WinDLL("kernel32", use_last_error=True).SetThreadExecutionState
        set_state.argtypes = [ctypes.c_uint32]
        set_state.restype = ctypes.c_uint32
        previous = set_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        if not previous:
            raise OSError("SetThreadExecutionState returned 0")
    except (OSError, AttributeError) as error:
        log(f"自動スリープの抑止に失敗しました。取得中はPCをスリープさせないでください: {error}", level="warning")

    try:
        if previous:
            log("取得・バックアップ・差分処理が終わるまで自動スリープを抑止します（画面の消灯は許可）。", level="info")
        yield
    finally:
        if previous and set_state is not None:
            try:
                # Restore this thread's previous requirements, not a global setting.
                if not set_state(previous | ES_CONTINUOUS):
                    raise OSError("SetThreadExecutionState returned 0")
            except (OSError, AttributeError) as error:
                log(f"自動スリープ抑止の解除に失敗しました。取得ワーカースレッドの終了で要求は解放されます: {error}", level="warning")
            else:
                log("取得用の自動スリープ抑止を解除しました。", level="info")
