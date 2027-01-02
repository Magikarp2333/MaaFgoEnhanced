"""Return to the CN terminal after a confirmed missing-support error.

The caller owns the error, account and resource checks. Never run the general
login or home pipelines here: both have unconditional input fallbacks.
"""
import re
import time

from battle.runtime.progress import wait_if_paused


_BATTLE = ("战斗_主界面", "战斗_选卡场景", "战斗_战后RESULT", "战斗_失败", "连续出击_继续")
_STOP = re.compile(
    r"续关|撤退|继续战斗|恢复战斗|战斗(?:已?中断|恢复|继续)|中断的战斗|是否继续|任务完成|获得报酬|"
    r"验证码|密码|扫码|[账帐][户号]|实名|手机登录|切换用户|兑换|交换|购买|消耗|开始任务|任务开始"
)


def _button(scanner, image, node, roi):
    result = scanner.context.run_recognition(node, image)
    if not result or not result.hit or result.box is None:
        return None
    x, y, w, h = result.box
    left, top, width, height = roi
    if not (left <= x < x+w <= left+width and top <= y < y+h <= top+height):
        raise RuntimeError("重登按钮位置异常，保留现场")
    return x + w//2, y + h//2


def _screen(tour, image, sent):
    scanner = tour.s
    if any(scanner._marker(node, image) for node in _BATTLE):
        raise RuntimeError("发现战斗或结算画面，停止重登并保留现场")
    # The original node has already clicked Exit. Never tap its fading image.
    if scanner._marker("全局-支援不存在", image):
        if sent:
            raise RuntimeError("重登时再次出现支援错误，保留现场")
        return None

    # A prompt may be visible behind an account, resume or purchase dialog.
    body = "".join("".join(scanner._text(image, (245, 105, 790, 430))).split())
    if _STOP.search(body):
        raise RuntimeError("疑似账号、战斗或消耗提示，停止重登并保留现场")
    if re.search("正在连接|连接中|connecting", body, re.I):
        return None
    if scanner._marker("进本-断网重连按钮模板", image):
        # Only retry the title connection, never the original quest request.
        if "标题" not in sent or sent & {"友情点数", "公告"}:
            raise RuntimeError("未确认是标题登录请求，禁止重试连接")
        point = _button(scanner, image, "进本-断网重连", (690, 495, 340, 140))
        return ("重连", point) if point else None

    if scanner._marker("关闭公告", image) and tour.words(image, (462, 0, 356, 77), "游戏公告"):
        # 关闭公告 matches the whole banner. Its own action targets the X.
        return "公告", (1245, 37)
    if tour.words(image, (490, 0, 300, 78), "友情点数"):
        # The other buttons on this sheet open support settings and summons.
        if tour.words(image, (350, 510, 580, 81), r"持有友情点数:.*"):
            point = tour.words(image, (160, 566, 224, 112), "关闭")
            if point:
                return "友情点数", point
        return None
    if tour.at_home(image):
        return "终端", None
    if sent & {"友情点数", "公告"}:
        return None

    # The reward screen also says 请点击游戏界面. Require a loading tip.
    if scanner._marker("开始游戏", image) and tour.words(
            image, (490, 0, 300, 78), r"从者|概念礼装|游戏提示|小贴士|TIPS"):
        point = tour.words(image, (475, 640, 340, 76), "请点击游戏界面")
        if point:
            return "加载", point
    # CN places 点击屏幕 above the legacy login3.png search area. The cache
    # label is a read-only anchor and never a tap target.
    if tour.words(image, (0, 510, 266, 128), "清除缓存"):
        point = tour.words(image, (424, 467, 465, 181), "点击屏幕")
        if point:
            return "标题", point
    return None


def recover_terminal(tour, *, timeout=120):
    """Tap only stable, positively identified targets once and stop at home."""
    deadline = time.monotonic() + timeout
    sent = set()
    previous = None
    while time.monotonic() < deadline:
        if wait_if_paused(tour.s.context.tasker):
            previous = None
            continue
        current = _screen(tour, tour.s._frame(), sent)
        tour.s._check()
        if time.monotonic() >= deadline:
            break
        if current and previous and current[0] == previous[0]:
            label, point = current
            if label == "终端":
                return
            if label not in sent and max(abs(a-b) for a, b in zip(point, previous[1])) <= 8:
                tour.tap(*point)
                sent.add(label)
                previous = None
                continue
        previous = current
        time.sleep(.28)
    raise RuntimeError("助战失效后重登超时，未确认国服终端，保留现场")
