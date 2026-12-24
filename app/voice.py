from __future__ import annotations

import threading
import time
from pathlib import Path

_lock = threading.Lock()
_model = None
_last_used = 0.0
_unload_timer: threading.Timer | None = None
UNLOAD_AFTER_SECONDS = 180  # Free RAM 3 minutes after last voice note

MIXED_VOICE_PROMPT = (
    "以下是中文、英文或中英夹杂的电脑语音控制指令，例如："
    "帮我把报告文件发给我，看看电脑屏幕，查一下电脑状态和电量，"
    "音量调到30，亮度调到60，静音，暂停播放，下一首，打开YouTube，打开Chrome，"
    "游戏加速，追剧模式，学习模式，锁屏，30分钟后休眠，把照片做成PDF，清理垃圾。"
)


def _schedule_unload() -> None:
    global _unload_timer
    if _unload_timer:
        _unload_timer.cancel()

    def _maybe_unload():
        global _model
        with _lock:
            if _model is not None and (time.time() - _last_used) >= UNLOAD_AFTER_SECONDS - 5:
                _model = None

    _unload_timer = threading.Timer(UNLOAD_AFTER_SECONDS, _maybe_unload)
    _unload_timer.daemon = True
    _unload_timer.start()


def transcribe_audio_file(audio_path: str | Path) -> str:
    """Transcribe a voice note (.ogg/.webm/.mp3/.wav) 100% offline on CPU (0% GPU)."""
    global _model, _last_used
    from faster_whisper import WhisperModel

    with _lock:
        if _model is None:
            _model = WhisperModel("base", device="cpu", compute_type="int8")
        _last_used = time.time()
        segments, _info = _model.transcribe(
            str(audio_path),
            beam_size=1,
            vad_filter=True,
            initial_prompt=MIXED_VOICE_PROMPT,
        )
        text = " ".join((seg.text or "").strip() for seg in segments).strip()
        _last_used = time.time()
        _schedule_unload()
        return text
