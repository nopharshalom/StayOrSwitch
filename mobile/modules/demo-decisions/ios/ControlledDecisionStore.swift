import Foundation

struct ControlledSession: Codable {
  static let fixtureID = "times-square-v1"
  static let destination = "Times Square–42 St, Manhattan, NY"
  static let transfer = "Queensboro Plaza subway station, Queens, NY"

  let id: String
  let fixture: String
  let version: Int
  let expires: Double
  var stopped: Bool?
  var stopSynced: Bool?
  var revokeRegistration: Bool?
  var notification: ControlledNotice?
  var action: String?
  var actionKey: String?
  var status: String?

  func accepts(_ notice: ControlledNotice, now: Double) -> Bool {
    stopped != true && id == notice.sessionId && version == notice.version &&
      fixture == Self.fixtureID && fixture == notice.destinationRef &&
      now < notice.deadline && now < expires && notice.deadline <= expires
  }

  func permitsHandoff(_ grant: ControlledGrant, notice: ControlledNotice, now: Double) -> Bool {
    accepts(notice, now: now) && grant.action == "SWITCH" && grant.sessionId == id &&
      grant.recommendationId == notice.recommendationId && grant.version == version &&
      grant.destinationRef == fixture && grant.destination == Self.destination &&
      grant.origin == Self.transfer && grant.mode == "transit" && now < grant.launchUntil
  }
}

struct ControlledGrant: Decodable {
  let action: String
  let sessionId: String
  let recommendationId: String
  let version: Int
  let destinationRef: String
  let destination: String
  let origin: String
  let mode: String
  let launchUntil: Double
}

struct ControlledNotice: Codable {
  let schema: Int
  let kind: String
  let sessionId: String
  let recommendationId: String
  let version: Int
  let destinationRef: String
  let deadline: Double
  let destination: String
  let currentLine: String
  let alternativeLine: String
  let station: String
  let direction: String
  let reason: String
  let stayMinutes: Int
  let switchMinutes: Int

  static func decode(_ info: [AnyHashable: Any]) -> Self? {
    guard JSONSerialization.isValidJSONObject(info),
          let data = try? JSONSerialization.data(withJSONObject: info),
          let notice = try? JSONDecoder().decode(Self.self, from: data),
          notice.schema == 1, notice.kind == "controlled_test", notice.version == 1,
          notice.sessionId.range(of: "^[a-f0-9]{32}$", options: .regularExpression) != nil,
          UUID(uuidString: notice.recommendationId) != nil,
          notice.destinationRef == ControlledSession.fixtureID,
          notice.destination == ControlledSession.destination,
          (1...180).contains(notice.stayMinutes), (1...180).contains(notice.switchMinutes),
          [notice.currentLine, notice.alternativeLine].allSatisfy({
            $0.range(of: "^[A-Z0-9]{1,3}$", options: .regularExpression) != nil
          }), [notice.station, notice.direction, notice.reason].allSatisfy({
            !$0.isEmpty && $0.count <= 200
          }) else { return nil }
    return notice
  }
}

struct ControlledDecisionStore {
  let file: URL

  func read() throws -> ControlledSession? {
    do {
      return try JSONDecoder().decode(ControlledSession.self, from: Data(contentsOf: file))
    } catch let error as CocoaError where error.code == .fileReadNoSuchFile {
      return nil
    }
  }

  func write(_ session: ControlledSession) throws {
    try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
    try JSONEncoder().encode(session).write(to: file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
  }
}
