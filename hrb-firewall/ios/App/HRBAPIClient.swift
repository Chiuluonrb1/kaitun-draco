import Foundation

struct EnrollmentPayload: Encodable {
    let enrollmentToken: String
    let displayName: String
    let platform: String
    let appVersion: String
}

struct EnrollmentResponse: Decodable {
    let deviceId: String
    let deviceCredential: String
    let status: String
}

struct HeartbeatPayload: Encodable {}

struct ScanFindingUpload: Encodable {
    let packageName: String
    let appLabel: String
    let fileSha256: String?
    let apkSha256: String?
    let signerSha256: String?
    let risk: String
    let reasons: [String]
}

struct ScanSubmissionPayload: Encodable {
    let scanType: String
    let engineVersion: String
    let definitionVersion: String
    let completedAt: Date
    let findings: [ScanFindingUpload]
}

final class HRBAPIClient {
    private let baseURL: URL
    private let session: URLSession

    init(serverURL: String, session: URLSession = .shared) throws {
        guard let url = URL(string: serverURL.trimmingCharacters(in: .whitespacesAndNewlines)),
              url.scheme?.lowercased() == "https",
              url.host != nil,
              url.user == nil,
              url.password == nil,
              url.query == nil,
              url.fragment == nil else {
            throw APIError.invalidServerURL
        }
        self.baseURL = url
        self.session = session
    }

    func enroll(invite: String, deviceName: String) async throws -> String {
        let payload = EnrollmentPayload(
            enrollmentToken: invite,
            displayName: deviceName,
            platform: "ios",
            appVersion: "0.1.0"
        )
        let response: EnrollmentResponse = try await post("/v1/devices/enroll", body: payload, credential: nil)
        return response.deviceCredential
    }

    func heartbeat(credential: String) async throws {
        let _: EmptyResponse = try await post("/v1/device/heartbeat", body: HeartbeatPayload(), credential: credential)
    }

    func revokeDevice(credential: String) async throws {
        let _: EmptyResponse = try await post("/v1/device/revoke", body: HeartbeatPayload(), credential: credential)
    }

    func uploadSelectedFiles(_ results: [FileScanResult], credential: String) async throws {
        let findings = results.enumerated().map { index, result in
            ScanFindingUpload(
                packageName: "user-selected-file-\(index + 1)",
                appLabel: "User-selected file",
                fileSha256: result.sha256,
                apkSha256: nil,
                signerSha256: nil,
                risk: "unknown",
                reasons: ["User-selected file hash only; no malware reputation lookup was performed"]
            )
        }
        let payload = ScanSubmissionPayload(
            scanType: "deep",
            engineVersion: "ios-file-hash-0.1.0",
            definitionVersion: "local-hash-only",
            completedAt: Date(),
            findings: findings
        )
        let _: ScanAcceptedResponse = try await post("/v1/scans", body: payload, credential: credential)
    }

    private func post<Body: Encodable, Response: Decodable>(
        _ path: String,
        body: Body,
        credential: String?
    ) async throws -> Response {
        var components = URLComponents(url: baseURL, resolvingAgainstBaseURL: false)!
        let prefix = components.path.hasSuffix("/") ? String(components.path.dropLast()) : components.path
        components.path = prefix + "/" + path.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        guard let url = components.url else { throw APIError.invalidServerURL }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 20
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let credential {
            request.setValue("Bearer \(credential)", forHTTPHeaderField: "Authorization")
        }
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        encoder.dateEncodingStrategy = .iso8601
        request.httpBody = try encoder.encode(body)

        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw APIError.invalidResponse }
        guard (200...299).contains(http.statusCode) else {
            let detail = (try? JSONDecoder().decode(APIErrorResponse.self, from: data).detail) ?? "HTTP \(http.statusCode)"
            throw APIError.server(detail)
        }
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return try decoder.decode(Response.self, from: data)
    }
}

private struct EmptyResponse: Decodable {
    let deviceId: String?
    let status: String?
}

private struct ScanAcceptedResponse: Decodable {
    let scanId: String
    let status: String
}

private struct APIErrorResponse: Decodable {
    let detail: String
}

enum APIError: LocalizedError {
    case invalidServerURL
    case invalidResponse
    case server(String)

    var errorDescription: String? {
        switch self {
        case .invalidServerURL: return "HRB Server phải dùng URL HTTPS hợp lệ."
        case .invalidResponse: return "Phản hồi máy chủ không hợp lệ."
        case .server(let detail): return detail
        }
    }
}
