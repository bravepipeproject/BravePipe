/*
 * SPDX-FileCopyrightText: 2026 BravePipe contributors
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

package org.schabi.newpipe

import android.app.Activity
import android.content.Context
import android.content.Intent
import net.newpipe.app.model.Developer
import net.newpipe.app.model.Library
import net.newpipe.app.platform.BraveAboutActions
import net.newpipe.app.platform.BraveAboutContent
import org.schabi.newpipe.brave.tip.BraveTipActivity

/**
 * Host implementation of the shared Compose About screen actions for BravePipe.
 */
class BraveAboutHost(private val braveContext: Context) : BraveAboutActions {

    override val braveAppName: String
        get() = braveContext.getString(R.string.app_name)

    override val braveVersionName: String
        get() = BuildConfig.VERSION_NAME

    override val braveApplicationId: String
        get() = BuildConfig.APPLICATION_ID

    override val braveFlavor: String
        get() = BuildConfig.FLAVOR

    override val braveAboutContent: BraveAboutContent = BraveAboutContent(
        braveTitle = braveContext.getString(R.string.brave_about_title),
        braveDescription = braveContext.getText(R.string.brave_about_fork).toString(),
        braveHighlights = braveContext.getString(R.string.brave_supported_platforms),
        braveLinkLabel = braveContext.getString(R.string.view_on_github),
        braveLinkUrl = braveContext.getString(R.string.brave_github_url),
        braveSupportText = braveContext.getString(R.string.brave_tip_support),
        braveActionLabel = braveContext.getString(R.string.brave_tip_options)
    )

    override val braveExtraLibraries: List<Library> = listOf(
        Library(
            id = "org.greenrobot:eventbus",
            name = "EventBus",
            developers = listOf(Developer(name = "Markus Junginger")),
            licenses = listOf("Apache-2.0"),
            website = "https://greenrobot.org/eventbus"
        ),
        Library(
            id = "com.github.evermind-zz.OsExt:osext-stat",
            name = "OsExt",
            developers = listOf(Developer(name = "evermind-zz")),
            licenses = listOf("GPL-3.0-or-later"),
            website = "https://github.com/evermind-zz/OsExt"
        ),
        Library(
            id = "com.github.evermind-zz:hlsdownloader",
            name = "HlsDownloader",
            developers = listOf(Developer(name = "evermind-zz")),
            licenses = listOf("GPL-3.0-or-later"),
            website = "https://github.com/evermind-zz/HlsDownloader"
        ),
        Library(
            id = "com.github.evermind-zz:slimhls-converter",
            name = "slimhls-converter",
            developers = listOf(Developer(name = "evermind-zz")),
            licenses = listOf("GPL-3.0-or-later"),
            website = "https://github.com/evermind-zz/slimhls-converter"
        ),
        Library(
            id = "com.github.evermind-zz:logcat-toolkit",
            name = "LogcatToolkit",
            developers = listOf(
                Developer(name = "evermind-zz: LogcatToolkit, kyze8439690: logcatviewer")
            ),
            licenses = listOf("Apache-2.0"),
            website = "https://github.com/evermind-zz/logcat-toolkit"
        ),
        Library(
            id = "com.github.evermind-zz:challengeFloatsAway",
            name = "challengeFloatsAway",
            developers = listOf(Developer(name = "evermind-zz")),
            licenses = listOf("GPL-3.0-or-later"),
            website = "https://github.com/evermind-zz/challengeFloatsAway"
        )
    )

    override fun braveOpenAboutAction() {
        val braveIntent = Intent(braveContext, BraveTipActivity::class.java)
        if (braveContext !is Activity) {
            braveIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        braveContext.startActivity(braveIntent)
    }
}
