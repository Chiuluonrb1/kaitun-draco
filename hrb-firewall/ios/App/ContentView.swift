import SwiftUI
import UniformTypeIdentifiers

struct ContentView: View {
    @State private var showingImporter = false
    @State private var scanResults: [FileScanResult] = []
    @State private var status = "Chọn file để kiểm tra SHA-256, hoặc tự khởi chạy chia sẻ màn hình."

    var body: some View {
        NavigationView {
            VStack(spacing: 18) {
                Text("HRB FIREWALL").font(.largeTitle.bold())
                Text(status).font(.footnote).multilineTextAlignment(.center)
                Button("Quét file do người dùng chọn") {
                    showingImporter = true
                }
                .buttonStyle(.borderedProminent)

                ScreenBroadcastPicker()
                    .frame(height: 52)
                Text("Chia sẻ màn hình chỉ bắt đầu khi người dùng chọn Broadcast trong giao diện hệ thống iOS.")
                    .font(.caption)
                    .multilineTextAlignment(.center)

                List(scanResults) { result in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(result.fileName).font(.headline)
                        Text("SHA-256: \(result.sha256)").font(.caption2).textSelection(.enabled)
                        Text("Trạng thái: \(result.status)").font(.caption)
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

    private func handleImport(_ result: Result<[URL], Error>) {
        switch result {
        case .success(let urls):
            do {
                scanResults = try urls.map { try LocalFileScanner.scan($0) }
                status = "Đã kiểm tra \(scanResults.count) file người dùng chọn. Đây chưa phải kết luận phát hiện virus."
            } catch {
                status = "Không thể kiểm tra file: \(error.localizedDescription)"
            }
        case .failure(let error):
            status = "Không mở được file: \(error.localizedDescription)"
        }
    }
}
