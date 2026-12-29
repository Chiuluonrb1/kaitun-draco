# Android client — planned implementation

Target: Kotlin, Android 11+ initially.

Planned modules:
- Foreground VPNService for network filtering, with explicit Android VPN consent.
- Deep Scan for user-accessible files and APKs: hash/signature checks, static heuristics, and clearly explained limits.
- MediaProjection screen broadcast, started only by the device user via the Android system prompt; persistent foreground notification; immediate stop/revoke handling.
- Device enrollment using short-lived one-time tokens; credentials stored with Android Keystore.
- No hidden capture, no background screen recording, and no automatic restart after consent is revoked.

This directory is a platform specification, not a built APK. Android SDK/Gradle build and device testing are still required.
