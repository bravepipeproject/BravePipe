/*
 * SPDX-FileCopyrightText: 2026 BravePipe contributors
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

package net.newpipe.app.screen.about

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.foundation.layout.wrapContentWidth
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.style.TextAlign
import net.newpipe.app.BuildConfig
import net.newpipe.app.platform.BraveAboutActions
import net.newpipe.app.platform.BraveAboutContent
import net.newpipe.app.platform.ShareHandler
import net.newpipe.app.theme.iconTVDPI
import net.newpipe.app.theme.logoBackground
import net.newpipe.app.theme.spaceLarge
import net.newpipe.app.theme.spaceMedium
import net.newpipe.app.theme.spaceXSmall
import net.newpipe.app.theme.spaceXXSmall
import newpipe.shared.generated.resources.Res
import newpipe.shared.generated.resources.app_description
import newpipe.shared.generated.resources.ic_foreground
import org.jetbrains.compose.resources.painterResource
import org.jetbrains.compose.resources.stringResource
import org.koin.compose.koinInject

@Composable
fun BraveAboutPage(
    braveShareHandler: ShareHandler = koinInject(),
    braveAboutActions: BraveAboutActions = koinInject()
) {
    val braveAboutContent = braveAboutActions.braveAboutContent
    if (braveAboutContent == null) {
        AboutPageContent(
            onOpenUrl = { braveUrl -> braveShareHandler.openUrlInBrowser(braveUrl) }
        )
        return
    }

    BraveAboutPageContent(
        braveAppName = braveAboutActions.braveAppName.ifBlank { BuildConfig.APP_NAME },
        braveVersionName = braveAboutActions.braveVersionName.ifBlank { BuildConfig.VERSION_NAME },
        braveApplicationId = braveAboutActions.braveApplicationId,
        braveFlavor = braveAboutActions.braveFlavor,
        braveAboutContent = braveAboutContent,
        braveOnOpenUrl = { braveUrl -> braveShareHandler.openUrlInBrowser(braveUrl) },
        braveOnAboutAction = braveAboutActions::braveOpenAboutAction
    )
}

@Composable
private fun BraveAboutPageContent(
    braveAppName: String,
    braveVersionName: String,
    braveApplicationId: String,
    braveFlavor: String,
    braveAboutContent: BraveAboutContent,
    braveOnOpenUrl: (String) -> Unit,
    braveOnAboutAction: () -> Unit
) {
    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = WindowInsets.navigationBars.asPaddingValues(),
        verticalArrangement = Arrangement.spacedBy(spaceXXSmall)
    ) {
        item {
            BraveAboutHeader(
                braveAppName = braveAppName,
                braveVersionName = braveVersionName,
                braveApplicationId = braveApplicationId,
                braveFlavor = braveFlavor
            )
        }
        item {
            BraveAboutForkSection(
                braveAboutContent = braveAboutContent,
                braveOnOpenUrl = braveOnOpenUrl,
                braveOnAboutAction = braveOnAboutAction
            )
        }
        item {
            Spacer(modifier = Modifier.height(spaceMedium))
        }
    }
}

@Composable
private fun BraveAboutHeader(
    braveAppName: String,
    braveVersionName: String,
    braveApplicationId: String,
    braveFlavor: String
) {
    Column(
        modifier = Modifier
            .padding(spaceLarge)
            .fillMaxWidth(),
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        Image(
            modifier = Modifier
                .requiredSize(iconTVDPI)
                .clip(CircleShape)
                .background(color = logoBackground),
            painter = painterResource(Res.drawable.ic_foreground),
            contentDescription = braveAppName
        )
        Spacer(modifier = Modifier.height(spaceXSmall))
        Text(
            text = braveAppName,
            style = MaterialTheme.typography.titleLarge,
            textAlign = TextAlign.Center
        )
        if (braveApplicationId.isNotBlank()) {
            Text(
                text = braveApplicationId,
                style = MaterialTheme.typography.bodySmall,
                textAlign = TextAlign.Center
            )
        }
        if (braveFlavor.isNotBlank()) {
            Text(
                text = braveFlavor,
                style = MaterialTheme.typography.bodySmall,
                textAlign = TextAlign.Center
            )
        }
        Text(
            text = braveVersionName,
            style = MaterialTheme.typography.titleMedium,
            textAlign = TextAlign.Center
        )
        Text(
            modifier = Modifier.fillMaxWidth(),
            text = stringResource(Res.string.app_description),
            textAlign = TextAlign.Center
        )
    }
}

@Composable
private fun BraveAboutForkSection(
    braveAboutContent: BraveAboutContent,
    braveOnOpenUrl: (String) -> Unit,
    braveOnAboutAction: () -> Unit
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = spaceLarge),
        verticalArrangement = Arrangement.spacedBy(spaceXSmall)
    ) {
        Text(
            text = braveAboutContent.braveTitle,
            style = MaterialTheme.typography.titleMedium
        )
        Text(
            text = braveAboutContent.braveDescription,
            style = MaterialTheme.typography.bodyMedium
        )
        braveAboutContent.braveHighlights
            ?.takeIf { braveText -> braveText.isNotBlank() }
            ?.let { braveHighlights ->
                Text(
                    text = braveHighlights,
                    style = MaterialTheme.typography.bodyMedium
                )
            }
        val braveLinkLabel = braveAboutContent.braveLinkLabel
        val braveLinkUrl = braveAboutContent.braveLinkUrl
        if (!braveLinkLabel.isNullOrBlank() && !braveLinkUrl.isNullOrBlank()) {
            TextButton(
                modifier = Modifier
                    .fillMaxWidth()
                    .wrapContentWidth(Alignment.End),
                onClick = { braveOnOpenUrl(braveLinkUrl) }
            ) {
                Text(text = braveLinkLabel)
            }
        }
        braveAboutContent.braveSupportText
            ?.takeIf { braveText -> braveText.isNotBlank() }
            ?.let { braveSupportText ->
                Text(
                    text = braveSupportText,
                    style = MaterialTheme.typography.bodyMedium
                )
            }
        val braveActionLabel = braveAboutContent.braveActionLabel
        if (!braveActionLabel.isNullOrBlank()) {
            TextButton(
                modifier = Modifier
                    .fillMaxWidth()
                    .wrapContentWidth(Alignment.End),
                onClick = braveOnAboutAction
            ) {
                Text(text = braveActionLabel)
            }
        }
    }
}
