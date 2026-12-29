# Android client — early functional foundation

Target: Kotlin, Android 11+ (minSdk 30), compile SDK 35.

## Implemented in this source milestone
- Native Android application entry point and Gradle project.
- One-time device enrollment with HTTPS-only API client and bearer credential encrypted in Android Keystore (AES-GCM).
- Device heartbeat, opt-in upload of Deep Scan hashes/summaries (off by default), and a self-revoke action that clears the Android Keystore credential and revokes server sessions/consents.
- Local installed-package inventory and user-selected APK scan: SHA-256 of readable APKs, signing-certificate digest where available, requested-permission heuristics, bounded static string indicators from up to four DEX files (16 MiB total), and partial/unreadable status. A selected APK is copied to temporary cache and deleted after scanning; the server receives hashes/metadata only.
- User-started MediaProjection permission flow with persistent foreground notification; after OS approval, an enrolled device registers a 10-minute server consent. The user can inspect pending admin requests and explicitly accept or reject each one. Stop/OS revocation removes the server consent.
- The MediaProjection test service discards frames locally. **It does not send or save screen images and is not yet a remote live-view feature.** The server-side session can become active after device approval, but there is no WebRTC media transport or dashboard video viewer.

## Not yet implemented
- Full-device packet firewall/forwarding. A limited DNS-only VPN filter is implemented: the user supplies domains to block; only DNS requests to the synthetic resolver enter the TUN interface, and other IP traffic is not routed through HRB.
- Signed malware definition updates, cloud reputation, behavioral monitoring, quarantine, or a claim of complete malware detection. DEX API indicators are heuristic references only and can produce false positives; they are not proof of malicious behavior.
- Remote screen/WebRTC streaming and VPNService packet processing/forwarding.
- App signing, release APK, and physical-device QA.

## DNS filter limits
- Local DNS rules are entered on the device; server rules are managed in the dashboard and fetched on VPN start. No signed threat-intelligence feed or live push is connected yet.
- DNS-over-HTTPS, DNS-over-TLS, hard-coded resolver apps, and some IPv6 DNS paths may bypass this limited filter.
- It does not decrypt HTTPS, inspect packet payloads, or claim to filter all network traffic.
- Upstream DNS is sent to 1.1.1.1 over UDP; do not treat this as a privacy-preserving encrypted DNS tunnel.

## Important Android limits
- QUERY_ALL_PACKAGES is restricted by Google Play policy and must be justified for distribution.
- Android may deny access to some installed APK paths; those appear as partial results.
- MediaProjection requires a fresh OS consent and a visible foreground notification. Stopping/revoking the session ends capture; it is not silently restarted.

Build in Android Studio with JDK 17 and Android SDK Platform 35. GitHub Actions uploads an unsigned debug APK as the `hrb-firewall-android-debug` artifact after tests pass; it is for development only, not a signed release.
