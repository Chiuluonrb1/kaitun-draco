import SwiftUI
import UniformTypeIdentifiers
import UIKit

struct ContentView: View {
    @State private var showingImporter = false
    @State private var scanResults: [FileScanResult] = []
    @State private var serverURL = "https://"
    @State private var inviteToken = ""
    @State private var deviceName = UIDevice.current.model
    @State private var deviceCredential = KeychainTokenStore.read()
    @State private var uploadResults = false
    @State private var status = "Chọn file để kiểm tra hash hoặc đăng ký thiết bị với HRB Server."

    var body: some View {
        NavigationView {
            VStack(spacing: 16) {
                Text("HRB FIREWALL").font(.largeTitle.bold())
                Text(status).font(.footnote).multilineTextAlignment(.center)

                Group {
                    TextField("HRB Server URL (HTTPS)", text: $serverURL)
                        .textInputAutocapitalization(.never)
                        .keyboardType(.URL)
                        .autocorrectionDisabled()
                    TextField("Tên thiết bị", text: $deviceName)
                    SecureField("Mã đăng ký một lần", text: $inviteToken)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    Button("Đăng ký thiết bị") { registerDevice() }
                        .buttonStyle(.borderedProminent)
                    if deviceCredential != nil {
                        Label("Thiết bị đã có khóa trong Keychain", systemImage: "lock.fill")
                            .font(.caption)
                        Button("Kiểm tra kết nối máy chủ") { checkHeartbeat() }
                        Button("Ngắt liên kết và thu hồi thiết bị", role: .destructive) { revokeDevice() }
                    }
                }

                Divider()
                Button("Chọn file để Deep Scan") { showingImporter = true }
                    .buttonStyle(.borderedProminent)
                Toggle("Cho phép gửi hash file đã chọn về HRB Server", isOn: $uploadResults)
                ScreenBroadcastPicker().frame(height: 52)
                Text("Chia sẻ màn hình chỉ bắt đầu khi người dùng xác nhận trong giao diện hệ thống iOS. Bản này chưa truyền video.")
                    .font(.caption)
                    .multilineTextAlignment(.center)

                List(scanResults) { result in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(result.fileName).font(.headline)
                        Text("SHA-256: \(result.sha256)").font(.caption2).textSelection(.enabled)
                        Text(result.status).font(.caption)
                    }
                }
            }
            .padding()
            .navigationTitle("Bảo vệ thiết bị")
            .fileImporter(
                isPresented: $showingImporter,
                allowedContentTypes: [.item],
                allowsMultipleSelection: true,
                onCompletion: handleImport
            )
        }
    }

    private func registerDevice() {
        let server = serverURL
        let invite = inviteToken.trimmingCharacters(in: .whitespacesAndNewlines)
        let name = deviceName.trimmingCharacters(in: .whitespacesAndNewlines)
        Task {
            do {
                let api = try HRBAPIClient(serverURL: server)
                let credential = try await api.enroll(invite: invite, deviceName: name)
                try KeychainTokenStore.save(credential)
                deviceCredential = credential
                inviteToken = ""
                try await api.heartbeat(credential: credential)
                status = "Đăng ký thành công. Khóa thiết bị đã lưu trong iOS Keychain."
            } catch {
                status = "Đăng ký thất bại: \(error.localizedDescription)"
            }
        }
    }


    private func revokeDevice() {
        guard let credential = deviceCredential else { return }
        Task {
            do {
                let api = try HRBAPIClient(serverURL: serverURL)
                try await api.revokeDevice(credential: credential)
                KeychainTokenStore.clear()
                deviceCredential = nil
                status = "Đã thu hồi thiết bị trên HRB Server và xóa khóa khỏi Keychain."
            } catch {
                status = "Không thể thu hồi thiết bị: \(error.localizedDescription)"
            }
        }
    }

    private func checkHeartbeat() {
        guard let credential = deviceCredential else { return }
        Task {
            do {
                let api = try HRBAPIClient(serverURL: serverURL)
                try await api.heartbeat(credential: credential)
                status = "Thiết bị đang kết nối HRB Server."
            } catch {
                status = "Không kết nối được: \(error.localizedDescription)"
            }
        }
    }

    private func handleImport(_ result: Result<[URL], Error>) {
        switch result {
        case .success(let urls):
            Task {
                do {
                    let scanned = try await Task.detached {
                        try urls.map { try LocalFileScanner.scan($0) }
                    }.value
                    scanResults = scanned
                    status = "Đã hash \(scanned.count) file do người dùng chọn. Chưa đối chiếu dữ liệu mã độc."
                    if uploadResults, let credential = deviceCredential {
                        let api = try HRBAPIClient(serverURL: serverURL)
                        try await api.uploadSelectedFiles(scanned, credential: credential)
                        status = "Đã hash \(scanned.count) file và gửi hash về HRB Server."
                    }
                } catch {
                    status = "Không thể quét/gửi file: \(error.localizedDescription)"
                }
            }
        case .failure(let error):
            status = "Không mở được file: \(error.localizedDescription)"
        }
    }
}
