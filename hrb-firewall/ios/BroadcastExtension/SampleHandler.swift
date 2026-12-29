import ReplayKit

/// ReplayKit receives samples only after the user starts a broadcast from the iOS UI.
/// This milestone intentionally discards frames; it does not transmit or persist media.
final class SampleHandler: RPBroadcastSampleHandler {
    override func broadcastStarted(withSetupInfo setupInfo: [String : NSObject]?) {
        // Future milestone: establish an authenticated, end-to-end encrypted session.
    }

    override func broadcastPaused() {
        // Pause any future transport here.
    }

    override func broadcastResumed() {
        // Resume only while the OS broadcast remains active.
    }

    override func broadcastFinished() {
        // Tear down future transport and discard transient state.
    }

    override func processSampleBuffer(_ sampleBuffer: CMSampleBuffer, with sampleBufferType: RPSampleBufferType) {
        guard sampleBufferType == .video else { return }
        // No screenshot/video persistence or network transmission in this build.
    }
}
