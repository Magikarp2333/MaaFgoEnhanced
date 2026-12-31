package com.aliothmoon.maafw.domain

import com.aliothmoon.maafw.config.ConfigurationResolver
import com.aliothmoon.maafw.privileged.FakePrivilegedService
import com.aliothmoon.maafw.privileged.FakePrivilegedServicePort
import com.aliothmoon.maafw.project.DirectoryProjectSource
import com.aliothmoon.maafw.project.ProjectLoadResult
import com.aliothmoon.maafw.project.ProjectLoader
import com.aliothmoon.maafw.project.ProjectState
import com.aliothmoon.maafw.session.SessionUiState
import com.aliothmoon.maafw.ui.tasks.readFgoStatus
import java.io.File
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Test

class MaaFgoStatusTest {
    @Test fun checksExactlyTheSelectedLoginChannelAcrossRegions() {
        val root = File(requireNotNull(System.getenv("MAAFGO_COMPAT_ASSETS")))
        val project = (ProjectLoader(DirectoryProjectSource(root)).load() as ProjectLoadResult.Ready).definition
        val games = project.resources.flatMap { project.backgroundGames(it.name) }
        assertEquals(fgoPackages, games.map { requireNotNull(it.fgoPackage) }.toSet())
        fun selected(region: String, channel: String): String? {
            val id = RunConfigurationId("probe")
            val login = ConfiguredTask("登录", enabled = true, optionValues = mapOf("包名" to OptionValue.SingleCase(channel)))
            val config = UserConfiguration(
                initialized = true, activeResourceName = region, activeConfigurationId = id,
                configurations = listOf(RunConfiguration(id, "检查", listOf(login))),
            )
            val resolved = ConfigurationResolver.resolve(project, config)
            val state = SessionUiState(
                projectState = ProjectState.Ready(project, emptyList()), environment = resolved.environment,
                activeConfiguration = resolved.activeConfiguration,
            )
            return state.preferredBackgroundGame(state.backgroundGames)?.fgoPackage
        }
        assertEquals("com.bilibili.fatego", selected("B服(小米/应用宝服)", "B服"))
        assertEquals("com.bilibili.fgo.mi", selected("B服(小米/应用宝服)", "小米服"))
        assertEquals("com.tencent.tmgp.fgo", selected("B服(小米/应用宝服)", "应用宝服"))
        assertEquals("com.aniplex.fategrandorder", selected("日服", "小米服"))
    }

    @Test fun processAndDisplayEvidenceAreIndependent() {
        assertEquals(FgoStatus.MainScreen, FgoStatus.resolve(true, 0, true, 7))
        assertEquals(FgoStatus.VirtualScreen, FgoStatus.resolve(true, 7, true, 7))
        assertEquals(FgoStatus.OtherScreen, FgoStatus.resolve(true, 8, true, 7))
        assertEquals(FgoStatus.Background, FgoStatus.resolve(true, 0, false, 7))
        assertEquals(FgoStatus.Running, FgoStatus.resolve(true, null, null, null))
        assertEquals(FgoStatus.Stopped, FgoStatus.resolve(false, 0, false, 7))
        assertEquals(FgoStatus.Unknown, FgoStatus.resolve(false, 0, true, 7))
        assertEquals(FgoStatus.Unknown, FgoStatus.resolve(null, 7, true, 7))
        assertEquals(FgoStatus.Unknown, FgoStatus.decode(923))
    }

    @Test fun statusQueriesDoNotStartGamesOrRequireReconnecting() = runBlocking {
        val calls = mutableListOf<String>()
        val service = object : FakePrivilegedService() {
            override fun probeFgoStatus(packageName: String): Int {
                calls += packageName
                return FgoStatus.VirtualScreen.code
            }
            override fun openBackgroundGame(component: String, width: Int, height: Int, dpi: Int): Int =
                error("A status check must never open the game")
        }
        val port = FakePrivilegedServicePort(service)
        val game = BackgroundGame("B服", "B服", "com.bilibili.fatego/.UnityPlayerNativeActivity")
        assertEquals(FgoStatus.Unknown, port.readFgoStatus(game.copy(component = "org.example.other")))
        assertEquals(FgoStatus.Unknown, port.readFgoStatus(game.copy(component = "com.bilibili.fatego/invalid;")))
        assertEquals(FgoStatus.VirtualScreen, port.readFgoStatus(game))
        port.service = null
        assertEquals(FgoStatus.Unknown, port.readFgoStatus(game))
        assertEquals(listOf("com.bilibili.fatego"), calls)
        assertEquals(0, port.unbindCount)
    }
}
