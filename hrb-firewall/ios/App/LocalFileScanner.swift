import CryptoKit
import Foundation

struct FileScanResult: Identifiable {
    let id = UUID()
    let fileName: String
    let sha256: String
    let byteCount: Int64
    let status: String
}

enum LocalFileScanner {
    static func scan(_ url: URL) throws -> FileScanResult {
        let granted = url.startAccessingSecurityScopedResource()
        defer {
            if granted { url.stopAccessingSecurityScopedResource() }
        }

        let values = try url.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey])
        guard values.isRegularFile == true else {
            throw ScanError.notRegularFile
        }

        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        var hasher = SHA256()
        var count: Int64 = 0
        while let chunk = try handle.read(upToCount: 1024 * 1024), !chunk.isEmpty {
            hasher.update(data: chunk)
            count += Int64(chunk.count)
        }
        let digest = hasher.finalize().map { String(format: "%02x", $0) }.joined()
        return FileScanResult(
            fileName: url.lastPathComponent,
            sha256: digest,
            byteCount: count,
            status: "Đã băm file; chưa đối chiếu cơ sở dữ liệu mã độc"
        )
    }

    enum ScanError: Error {
        case notRegularFile
    }
}
