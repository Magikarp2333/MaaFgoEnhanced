"""Bounded, read-only controller jobs. A failed request never authorizes a cache read."""
from __future__ import annotations

from concurrent.futures import Future
import os
import sys
from threading import Event, Thread

from .runtime_state import installation_value


class CaptureFailed(RuntimeError):
    pass


CaptureFailed = installation_value("device.capture_failed", CaptureFailed)


class EmptyFrame(CaptureFailed):
    pass


EmptyFrame = installation_value("device.empty_frame", EmptyFrame)


def capture(controller, *, timeout=4.0):
    """Wait for this job, including its success status, before accepting pixels.

    On remote controllers the native wait itself can block. A timed-out reader
    performs no further requests and callers must abort the current operation.
    """
    reply = Future()
    abandoned = Event()

    def receive():
        try:
            job = controller.post_screencap().wait()
            if abandoned.is_set():
                return
            if getattr(job, "succeeded", True) is False:
                raise CaptureFailed("截图作业失败")
            if abandoned.is_set():
                return
            image = job.get()
            if image is None:
                raise EmptyFrame("截图为空")
            reply.set_result(image)
        except Exception as exc:
            reply.set_exception(exc)

    Thread(target=receive, daemon=True, name="maa-frame").start()
    try:
        return reply.result(timeout=timeout)
    except TimeoutError as exc:
        abandoned.set()
        raise TimeoutError("截图等待超时，停止使用当前控制器") from exc
    except CaptureFailed:
        raise
    except Exception as exc:
        raise CaptureFailed(f"无法获取本次截图：{exc}") from exc


def is_android() -> bool:
    return sys.platform == "android" or os.environ.get("MAAFGO_PLATFORM") == "android"


def platform_timeout(desktop: float, android: float) -> float:
    return android if is_android() else desktop
