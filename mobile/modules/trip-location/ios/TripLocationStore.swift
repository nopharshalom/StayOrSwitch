import Foundation
import Security

struct PendingObservation: Codable, Equatable {
  let eventId: String
  let routeVersion: Int
  let observedAt: Double
  let recordedAt: Double
  let source: String
  let latitude: Double?
  let longitude: Double?
  let horizontalAccuracyMeters: Double?
  let speedMetersPerSecond: Double?
  let courseDegrees: Double?
  let reducedAccuracy: Bool
  let permissionRevoked: Bool
  let bufferOverflow: Bool

  enum CodingKeys: String, CodingKey {
    case eventId = "event_id"
    case routeVersion = "route_version"
    case observedAt = "observed_at"
    case recordedAt = "recorded_at"
    case source
    case latitude
    case longitude
    case horizontalAccuracyMeters = "horizontal_accuracy_meters"
    case speedMetersPerSecond = "speed_meters_per_second"
    case courseDegrees = "course_degrees"
    case reducedAccuracy = "reduced_accuracy"
    case permissionRevoked = "permission_revoked"
    case bufferOverflow = "buffer_overflow"
  }
}

struct PendingTripStop: Codable, Equatable {
  let tripId: String
  let apiBaseUrl: String
  let stoppedAt: Double
}

struct TripObservationSession: Codable, Equatable {
  let tripId: String
  let routeVersion: Int
  let apiBaseUrl: String
  let expiresAt: Double
  let startedAt: Double?
  var active: Bool
  var permissionRevoked: Bool
  var coverageGapPending: Bool
  var observations: [PendingObservation]
}

struct TripLocationSnapshot: Codable, Equatable {
  let activeTripId: String?
  let collecting: Bool
  let bufferedCount: Int
  let permissionRevoked: Bool
  let coverageGapPending: Bool
  let pendingStopTripIds: [String]
  let lastError: String?
}

final class TripCredentialKeychain {
  private let service: String
  private let account: String

  init(tripId: String, service: String = "com.stayorswitch.app.trip-location") {
    self.service = service
    self.account = tripId
  }

  func save(token: String) throws {
    let data = Data(token.utf8)
    let base: [String: Any] = [
      kSecClass as String: kSecClassGenericPassword,
      kSecAttrService as String: service,
      kSecAttrAccount as String: account
    ]
    SecItemDelete(base as CFDictionary)
    var insert = base
    insert[kSecValueData as String] = data
    insert[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
    let status = SecItemAdd(insert as CFDictionary, nil)
    guard status == errSecSuccess else {
      throw NSError(domain: NSOSStatusErrorDomain, code: Int(status))
    }
  }

  func read() -> String? {
    let query: [String: Any] = [
      kSecClass as String: kSecClassGenericPassword,
      kSecAttrService as String: service,
      kSecAttrAccount as String: account,
      kSecReturnData as String: true,
      kSecMatchLimit as String: kSecMatchLimitOne
    ]
    var item: CFTypeRef?
    let status = SecItemCopyMatching(query as CFDictionary, &item)
    guard status == errSecSuccess, let data = item as? Data else { return nil }
    return String(data: data, encoding: .utf8)
  }

  func clear() {
    let query: [String: Any] = [
      kSecClass as String: kSecClassGenericPassword,
      kSecAttrService as String: service,
      kSecAttrAccount as String: account
    ]
    SecItemDelete(query as CFDictionary)
  }
}

final class TripLocationStore {
  let directory: URL
  let maxQueuedEvents: Int
  private let sessionFile: URL
  private let stopsFile: URL

  init(directory: URL, maxQueuedEvents: Int = 400) {
    self.directory = directory
    self.maxQueuedEvents = maxQueuedEvents
    self.sessionFile = directory.appendingPathComponent("trip-observations.json")
    self.stopsFile = directory.appendingPathComponent("pending-stops.json")
  }

  func readSession() throws -> TripObservationSession? {
    try readJSON(TripObservationSession.self, from: sessionFile)
  }

  func writeSession(_ session: TripObservationSession) throws {
    try writeJSON(session, to: sessionFile)
  }

  func clearSession() {
    try? FileManager.default.removeItem(at: sessionFile)
  }

  func startSession(tripId: String, routeVersion: Int, apiBaseUrl: String, expiresAt: Double, startedAt: Double? = nil) throws -> TripObservationSession {
    let session = TripObservationSession(
      tripId: tripId,
      routeVersion: routeVersion,
      apiBaseUrl: apiBaseUrl,
      expiresAt: expiresAt,
      startedAt: startedAt,
      active: true,
      permissionRevoked: false,
      coverageGapPending: false,
      observations: []
    )
    try writeSession(session)
    return session
  }

  func enqueue(_ observation: PendingObservation, for tripId: String, now: Double) throws -> TripObservationSession? {
    guard var session = try readSession(), session.tripId == tripId, session.active, now < session.expiresAt,
          observation.routeVersion == session.routeVersion,
          observation.observedAt >= (session.startedAt ?? 0) else {
      return nil
    }
    var item = observation
    if session.coverageGapPending && !item.bufferOverflow {
      item = PendingObservation(
        eventId: item.eventId,
        routeVersion: item.routeVersion,
        observedAt: item.observedAt,
        recordedAt: item.recordedAt,
        source: item.source,
        latitude: item.latitude,
        longitude: item.longitude,
        horizontalAccuracyMeters: item.horizontalAccuracyMeters,
        speedMetersPerSecond: item.speedMetersPerSecond,
        courseDegrees: item.courseDegrees,
        reducedAccuracy: item.reducedAccuracy,
        permissionRevoked: item.permissionRevoked,
        bufferOverflow: true
      )
      session.coverageGapPending = false
    }
    session.observations.append(item)
    if session.observations.count > maxQueuedEvents {
      // Preserve earliest origin evidence and latest points; record explicit coverage gap.
      let head = session.observations.prefix(1)
      let tailCount = max(0, maxQueuedEvents - 1)
      let tail = session.observations.suffix(tailCount)
      session.observations = Array(head) + Array(tail)
      session.coverageGapPending = true
      if let last = session.observations.last {
        session.observations[session.observations.count - 1] = PendingObservation(
          eventId: last.eventId,
          routeVersion: last.routeVersion,
          observedAt: last.observedAt,
          recordedAt: last.recordedAt,
          source: last.source,
          latitude: last.latitude,
          longitude: last.longitude,
          horizontalAccuracyMeters: last.horizontalAccuracyMeters,
          speedMetersPerSecond: last.speedMetersPerSecond,
          courseDegrees: last.courseDegrees,
          reducedAccuracy: last.reducedAccuracy,
          permissionRevoked: last.permissionRevoked,
          bufferOverflow: true
        )
      }
    }
    if item.permissionRevoked {
      session.observations = [item]
      session.permissionRevoked = true
      session.active = false
    }
    try writeSession(session)
    return session
  }

  func applyAck(
    tripId: String,
    accepted: [String],
    duplicates: [String],
    permanentlyRejected: [String]
  ) throws -> TripObservationSession? {
    guard var session = try readSession(), session.tripId == tripId else {
      return nil
    }
    let removeIds = Set((accepted + duplicates + permanentlyRejected).map { $0.lowercased() })
    session.observations.removeAll { removeIds.contains($0.eventId.lowercased()) }
    try writeSession(session)
    return session
  }

  func markLocalStopped(tripId: String, at now: Double, queueServerStop: Bool) throws {
    let existing = try readSession()
    if queueServerStop, let existing, existing.tripId == tripId {
      var stops = try readPendingStops()
      if !stops.contains(where: { $0.tripId == tripId }) {
        stops.append(PendingTripStop(tripId: tripId, apiBaseUrl: existing.apiBaseUrl, stoppedAt: now))
        try writeJSON(stops, to: stopsFile)
      }
    }
    if existing?.tripId == tripId || existing == nil {
      clearSession()
    }
  }

  func markServerStopConfirmed(tripId: String) throws {
    var stops = try readPendingStops()
    stops.removeAll { $0.tripId == tripId }
    if stops.isEmpty {
      try? FileManager.default.removeItem(at: stopsFile)
    } else {
      try writeJSON(stops, to: stopsFile)
    }
  }

  func readPendingStops() throws -> [PendingTripStop] {
    try readJSON([PendingTripStop].self, from: stopsFile) ?? []
  }

  func expireIfNeeded(now: Double) throws -> TripObservationSession? {
    guard let session = try readSession() else { return nil }
    if now >= session.expiresAt {
      clearSession()
      return nil
    }
    return session
  }

  func writeUploadTempBatch(_ observations: [PendingObservation], uploadId: UUID) throws -> URL {
    let uploadTempFile = uploadFile(uploadId)
    let payload = ["observations": observations]
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    let data = try JSONEncoder().encode(payload)
    try writeProtected(data, to: uploadTempFile)
    return uploadTempFile
  }

  private func uploadFile(_ id: UUID) -> URL {
    directory.appendingPathComponent("observation-upload-\(id.uuidString).json")
  }

  func deleteUploadTempFile(_ id: UUID) {
    try? FileManager.default.removeItem(at: uploadFile(id))
  }

  func removeOrphanUploads(keeping ids: Set<UUID>) {
    let files = (try? FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil)) ?? []
    for file in files {
      let name = file.deletingPathExtension().lastPathComponent
      let prefix = "observation-upload-"
      if name.hasPrefix(prefix), let id = UUID(uuidString: String(name.dropFirst(prefix.count))), !ids.contains(id) {
        deleteUploadTempFile(id)
      }
    }
    try? FileManager.default.removeItem(at: directory.appendingPathComponent("trip-upload-batch.json"))
  }

  private func readJSON<T: Decodable>(_ type: T.Type, from url: URL) throws -> T? {
    do {
      return try JSONDecoder().decode(T.self, from: Data(contentsOf: url))
    } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
      return nil
    }
  }

  private func writeJSON<T: Encodable>(_ value: T, to url: URL) throws {
    try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    let data = try JSONEncoder().encode(value)
    try writeProtected(data, to: url)
  }

  private func writeProtected(_ data: Data, to url: URL) throws {
    try data.write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    var item = url
    var values = URLResourceValues()
    values.isExcludedFromBackup = true
    try item.setResourceValues(values)
  }
}
