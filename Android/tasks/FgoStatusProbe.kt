package com.aliothmoon.maafw.remote.internal

import android.content.pm.PackageManager
import com.aliothmoon.maafw.domain.FgoStatus
import com.aliothmoon.maafw.domain.fgoPackages
import com.aliothmoon.maafw.third.FakeContext

/** Read only. Do not start a service, change display focus or arm the watchdog. */
internal fun probeFgoStatus(packageName: String, virtualDisplay: Int?): FgoStatus {
    if (packageName !in fgoPackages) return FgoStatus.Unknown
    try {
        @Suppress("DEPRECATION")
        FakeContext.get().packageManager.getApplicationInfo(packageName, 0)
    } catch (_: PackageManager.NameNotFoundException) {
        return FgoStatus.Missing
    } catch (_: Exception) {
        return FgoStatus.Unknown
    }
    val alive = when (ProcessLiveness.probe(packageName)) {
        ProcessLiveness.ALIVE -> true
        ProcessLiveness.DEAD -> false
        ProcessLiveness.UNKNOWN -> return FgoStatus.Unknown
    }
    val display = ActivityUtils.getAppDisplayId(packageName)
    val visible = when (display) {
        null -> null
        ActivityUtils.DISPLAY_NO_TASK -> false
        else -> ActivityUtils.visiblePackages(display)?.contains(packageName)
    }
    return FgoStatus.resolve(alive, display, visible, virtualDisplay)
}
