# iOS client — SwiftUI / ReplayKit foundation

An XcodeGen project specification is provided in `project.yml`. Generate an Xcode project on macOS with Xcode and XcodeGen.

## Implemented source
- SwiftUI app shell.
- HTTPS-only device enrollment, heartbeat, and self-revoke API client.
- Device bearer credential stored in iOS Keychain; self-revoke clears the credential and ends server-side device sessions/consents.
- Optional upload of hashes for user-selected files to the private server; upload is disabled unless the user turns it on.
- User-selected file hashing with CryptoKit SHA-256 using security-scoped file access.
- ReplayKit system broadcast picker and Broadcast Upload Extension entry point.
- Broadcast extension receives video sample callbacks only after the user explicitly starts a broadcast through iOS; this milestone discards frames and does not upload or persist them.

## Not implemented
- Remote live view/WebRTC transport or firewall filtering.
- General scan of other apps' private files. iOS sandbox does not permit that.
- Network Extension. This requires the relevant Apple entitlement and user authorization.
- App signing, TestFlight distribution, and physical-device QA.

## Build
```sh
brew install xcodegen
cd hrb-firewall/ios
xcodegen generate
xcodebuild -project HRBFirewall.xcodeproj -scheme HRBFirewall -sdk iphonesimulator -configuration Debug CODE_SIGNING_ALLOWED=NO build
```
A real release requires macOS/Xcode, Apple signing, physical-device tests, and any required Apple entitlements.


## Current build boundary

The Xcode project and ReplayKit broadcast extension are build scaffolding. ReplayKit requires explicit user initiation and this revision intentionally discards captured video frames; no live stream reaches an administrator yet. The iOS file scanner hashes only files selected through the system document picker and does not inspect other apps or provide a malware verdict. A production Network Extension firewall still depends on Apple's entitlement and provisioning approval.
