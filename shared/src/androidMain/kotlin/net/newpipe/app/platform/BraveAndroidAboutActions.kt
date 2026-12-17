/*
 * SPDX-FileCopyrightText: 2026 BravePipe contributors
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

package net.newpipe.app.platform

import android.content.Context
import net.newpipe.app.model.Library
import org.koin.core.annotation.Singleton

/**
 * Android implementation of [BraveAboutActions].
 *
 * Fork-specific content and actions live in the app module, so they are loaded through
 * [loadHost] and fall back to the Android package information when missing.
 */
@Singleton(binds = [BraveAboutActions::class])
class BraveAndroidAboutActions(private val braveContext: Context) : BraveAboutActions {

    private val braveHost: BraveAboutActions? = loadHost(braveContext, BRAVE_HOST_CLASS)

    override val braveAppName: String
        get() = braveHost?.braveAppName
            ?: braveContext.applicationInfo.loadLabel(braveContext.packageManager).toString()

    override val braveVersionName: String
        get() = braveHost?.braveVersionName.orEmpty()

    override val braveApplicationId: String
        get() = braveHost?.braveApplicationId ?: braveContext.packageName

    override val braveFlavor: String
        get() = braveHost?.braveFlavor.orEmpty()

    override val braveAboutContent: BraveAboutContent?
        get() = braveHost?.braveAboutContent

    override val braveExtraLibraries: List<Library>
        get() = braveHost?.braveExtraLibraries.orEmpty()

    override fun braveOpenAboutAction() {
        braveHost?.braveOpenAboutAction()
    }

    private companion object {
        const val BRAVE_HOST_CLASS = "org.schabi.newpipe.BraveAboutHost"
    }
}
