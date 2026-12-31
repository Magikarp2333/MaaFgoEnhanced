package com.aliothmoon.maafw.domain

/** The Binder entry point accepts only supported FGO packages, never an arbitrary process name. */
internal val fgoPackages = setOf(
    "com.bilibili.fatego", "com.bilibili.fgo.uc", "com.bilibili.uo.fatego",
    "com.bilibili.fgo.m4399", "com.bilibili.fgo.vivo", "com.tencent.tmgp.fgo",
    "com.bilibili.fgo.huawei", "com.bilibili.fgo.mi", "com.bilibili.fgo.nearme.gamecenter",
    "com.bilibili.fgo.qihoo", "com.aniplex.fategrandorder",
)

internal val BackgroundGame.fgoPackage: String?
    get() = component.substringBefore('/').takeIf { it in fgoPackages && BackgroundGame.valid(component) }

/** Stable wire codes. A cached TaskInfo alone is not evidence that the game process is running. */
internal enum class FgoStatus(val code: Int) {
    Unknown(0), Missing(1), Stopped(2), Running(3), MainScreen(4), VirtualScreen(5), OtherScreen(6), Background(7);

    companion object {
        fun decode(code: Int?) = entries.firstOrNull { it.code == code } ?: Unknown

        fun resolve(alive: Boolean?, display: Int?, visible: Boolean?, virtualDisplay: Int?): FgoStatus = when {
            alive == null -> Unknown
            !alive && visible == true -> Unknown
            !alive -> Stopped
            display == null || visible == null -> Running
            !visible -> Background
            display == 0 -> MainScreen
            display == virtualDisplay -> VirtualScreen
            else -> OtherScreen
        }
    }
}
