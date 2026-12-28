"""At most one local app restart on a failed native run. Never replay a battle or payment."""
import time

from ..perception.tactical import match, template


PACKAGES = {"cn": "com.bilibili.fatego", "jp": "com.aniplex.fategrandorder"}


def recover(context, config):
    import cv2
    controller = context.tasker.controller
    layer = config["layer"]
    package = PACKAGES[layer]

    def shot():
        if not context.tasker.stopping:
            frame = controller.post_screencap().wait().get()
            if frame is not None and frame.shape[:2] == (720, 1280):
                return frame

    def matches(frame, name):
        return frame is not None and match(frame, (0, 0, 1280, 720),
                                           template("recovery", layer+"-"+name), .96) is True

    first = shot()
    if config.get("launcher") and matches(first, "launcher"):
        time.sleep(1)
        if not matches(shot(), "launcher"):
            return False
    elif config.get("frozenSeconds") and matches(first, "frozen"):
        # Only an explicitly configured stuck loading scene can authorize a forced stop.
        for _ in range(config["frozenSeconds"]):
            time.sleep(1)
            image = shot()
            if not matches(image, "frozen") or cv2.absdiff(first, image).mean() > .05:
                return False
        if context.tasker.stopping or not controller.post_stop_app(package).wait().succeeded:
            return False
        time.sleep(1)
    else:
        return False
    return not context.tasker.stopping and controller.post_start_app(package).wait().succeeded
