# iOS client — planned implementation

Target: Swift / SwiftUI.

Planned modules:
- ReplayKit Broadcast Upload Extension for user-started screen sharing with visible system UI.
- Network Extension only where Apple's required entitlement is granted.
- Scan user-selected files and app-provided data only; iOS sandbox prevents general scanning of other apps' private storage.
- Keychain-backed device credentials and explicit enrollment/revocation.

This directory is a platform specification, not a signed iOS app. Building requires macOS, Xcode, Apple signing, physical-device testing, and any applicable Apple entitlement approvals.
