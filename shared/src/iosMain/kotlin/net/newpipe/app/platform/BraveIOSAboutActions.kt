/*
 * SPDX-FileCopyrightText: 2026 BravePipe contributors
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

package net.newpipe.app.platform

import org.koin.core.annotation.Singleton

@Singleton(binds = [BraveAboutActions::class])
class BraveIOSAboutActions : BraveAboutActions by BraveNoOpAboutActions
