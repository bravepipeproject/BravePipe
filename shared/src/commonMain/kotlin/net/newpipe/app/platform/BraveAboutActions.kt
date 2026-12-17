/*
 * SPDX-FileCopyrightText: 2026 BravePipe contributors
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

package net.newpipe.app.platform

import co.touchlab.kermit.Logger
import net.newpipe.app.BuildConfig
import net.newpipe.app.model.Library

/**
 * Optional fork-specific content for the About page, provided by the platform host.
 */
data class BraveAboutContent(
    val braveTitle: String,
    val braveDescription: String,
    val braveHighlights: String? = null,
    val braveLinkLabel: String? = null,
    val braveLinkUrl: String? = null,
    val braveSupportText: String? = null,
    val braveActionLabel: String? = null
)

/**
 * Platform-specific actions and build information used by the About screen
 */
interface BraveAboutActions {
    val braveAppName: String
    val braveVersionName: String
    val braveApplicationId: String
    val braveFlavor: String
    val braveAboutContent: BraveAboutContent?
    val braveExtraLibraries: List<Library>

    fun braveOpenAboutAction()
}

internal object BraveNoOpAboutActions : BraveAboutActions {
    override val braveAppName: String = BuildConfig.APP_NAME
    override val braveVersionName: String = BuildConfig.VERSION_NAME
    override val braveApplicationId: String = ""
    override val braveFlavor: String = ""
    override val braveAboutContent: BraveAboutContent? = null
    override val braveExtraLibraries: List<Library> = emptyList()

    override fun braveOpenAboutAction() {
        Logger.w(messageString = "About action is unsupported on this platform")
    }
}
