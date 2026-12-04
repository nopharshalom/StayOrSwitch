import Security
import UIKit
import UserNotifications

@MainActor
final class ControlledDecisions {
  static let shared = ControlledDecisions()
  static let category = "SOS_CONTROLLED_DECISION_V1"
  nonisolated static let problem = Notification.Name("StayOrSwitchControlledProblem")
  private var recoverInApp = false
  private let store = ControlledDecisionStore(file: URL.applicationSupportDirectory
    .appendingPathComponent("StayOrSwitch/controlled-session.json"))
  private var waitingSwitch: String?
  private var running = Set<String>()

  private struct Credential: Codable {
    let id: String
    let secret: String
    let base: URL
    let bearer: String
  }

  private var keychain: [String: Any] {
    [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "StayOrSwitch.Controlled",
     kSecAttrAccount as String: "installation"]
  }

  private func credential() -> Credential? {
    var query = keychain
    query[kSecReturnData as String] = true
    var value: CFTypeRef?
    guard SecItemCopyMatching(query as CFDictionary, &value) == errSecSuccess,
          let data = value as? Data else { return nil }
    return try? JSONDecoder().decode(Credential.self, from: data)
  }

  private func save(_ identity: Credential) throws {
    let values = [kSecValueData as String: try JSONEncoder().encode(identity),
                  kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly] as [String: Any]
    var status = SecItemUpdate(keychain as CFDictionary, values as CFDictionary)
    if status == errSecItemNotFound {
      status = SecItemAdd(keychain.merging(values) { _, new in new } as CFDictionary, nil)
    }
    guard status == errSecSuccess else { throw Failure.unavailable }
  }

  enum Failure: Error { case unavailable, rejected, offline }
  private var now: Double { Date().timeIntervalSince1970 }
  private func identifier() -> String { UUID().uuidString.lowercased().replacingOccurrences(of: "-", with: "") }

  private func call(_ identity: Credential, _ path: String, _ method: String, _ body: [String: Any]? = nil) async throws -> Data {
    var url = identity.base
    for component in path.split(separator: "/") { url.appendPathComponent(String(component)) }
    var request = URLRequest(url: url, timeoutInterval: 4)
    request.httpMethod = method
    request.setValue("Bearer \(identity.bearer)", forHTTPHeaderField: "Authorization")
    request.setValue(identity.secret, forHTTPHeaderField: "X-Installation-Secret")
    if let body {
      request.httpBody = try JSONSerialization.data(withJSONObject: body)
      request.setValue("application/json", forHTTPHeaderField: "Content-Type")
    }
    let config = URLSessionConfiguration.ephemeral
    config.timeoutIntervalForResource = 5
    let client = URLSession(configuration: config, delegate: NoRedirects(), delegateQueue: nil)
    defer { client.finishTasksAndInvalidate() }
    let data: Data
    let response: URLResponse
    do { (data, response) = try await client.data(for: request) }
    catch { throw Failure.offline }
    guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
      throw Failure.rejected
    }
    return data
  }

  func enroll(base: String, bearer: String, token: String?, environment: String) async throws {
    guard let url = URL(string: base), url.host != nil, url.user == nil, url.password == nil,
          url.query == nil, url.fragment == nil else { throw Failure.unavailable }
    #if targetEnvironment(simulator)
    let local = url.scheme == "http" && ["127.0.0.1", "localhost"].contains(url.host ?? "")
    #else
    let local = false
    #endif
    guard url.scheme == "https" || local else { throw Failure.unavailable }
    guard running.insert("registration").inserted else { throw Failure.unavailable }
    defer { running.remove("registration") }
    let previous = credential()
    let same = previous?.base == url && previous?.bearer == bearer
    let saved = same ? previous : nil
    let identity = Credential(id: saved?.id ?? identifier(), secret: saved?.secret ?? (identifier() + identifier()),
                              base: url, bearer: bearer)
    var registration: [String: Any] = ["installation": identity.id, "environment": environment,
                                        "topic": Bundle.main.bundleIdentifier ?? ""]
    if let token { registration["token"] = token }
    if let session = try store.read() {
      if !same, session.stopped != true { throw Failure.unavailable }
      if session.revokeRegistration == true && session.stopSynced != true { throw Failure.unavailable }
    }
    try save(identity)
    _ = try await call(identity, "v2/device/controlled", "PUT", registration)
    let data = try await call(identity, "v2/controlled-sessions", "POST",
                              ["installation": identity.id, "fixture": ControlledSession.fixtureID, "key": identifier()])
    try store.write(JSONDecoder().decode(ControlledSession.self, from: data))
  }

  func refreshRegistration(token: String, environment: String) async throws {
    guard let identity = credential(), let session = try store.read(), session.stopped != true,
          now < session.expires else { return }
    _ = try await call(identity, "v2/device/controlled", "PUT", [
      "installation": identity.id, "environment": environment, "topic": Bundle.main.bundleIdentifier ?? "", "token": token
    ])
  }

  func snapshot() throws -> String? {
    guard let session = try store.read() else { return nil }
    var data = try JSONSerialization.jsonObject(with: JSONEncoder().encode(session)) as? [String: Any] ?? [:]
    data["installation"] = credential()?.id
    return String(decoding: try JSONSerialization.data(withJSONObject: data), as: UTF8.self)
  }

  func stop(revoke: Bool = false) async throws {
    guard !running.contains("registration") else { throw Failure.unavailable }
    guard var session = try store.read() else { return }
    session.stopped = true
    if revoke {
      session.revokeRegistration = true
      session.stopSynced = false
    }
    waitingSwitch = nil
    try store.write(session)
    await reconcile()
  }

  func handle(_ response: UNNotificationResponse) -> Bool {
    let request = response.notification.request
    guard request.content.categoryIdentifier == Self.category else { return false }
    guard let notice = ControlledNotice.decode(request.content.userInfo),
          var session = try? store.read(), session.accepts(notice, now: now),
          session.notification?.recommendationId == nil ||
            session.notification?.recommendationId == notice.recommendationId else { return true }
    let action = response.actionIdentifier
    session.notification = notice
    if action == UNNotificationDefaultActionIdentifier {
      try? store.write(session)
      return false
    }
    guard action == "SOS_CONTROLLED_STAY" || action == "SOS_CONTROLLED_SWITCH" else { return true }
    do {
      if try record(action == "SOS_CONTROLLED_STAY" ? "STAY" : "SWITCH", in: session) {
        UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: [request.identifier])
      }
    } catch { /* A failed durable write cannot authorize the operation. */ }
    return true
  }

  func choose(_ action: String) throws {
    guard let session = try store.read(), action == "STAY" || action == "SWITCH" else { return }
    _ = try record(action, in: session)
  }

  private func record(_ action: String, in session: ControlledSession) throws -> Bool {
    guard session.action == nil, let notice = session.notification, session.accepts(notice, now: now) else { return false }
    var updated = session
    updated.action = action
    updated.actionKey = identifier()
    updated.status = action == "STAY" ? "local_choice" : "retry_required"
    try store.write(updated)
    if action == "STAY" {
      Task { await reconcile() }
    } else {
      waitingSwitch = session.id
      becameActive()
    }
    return true
  }

  func becameActive() {
    guard UIApplication.shared.applicationState == .active ||
              UIApplication.shared.connectedScenes.contains(where: { $0.activationState == .foregroundActive }) else { return }
    if let id = waitingSwitch {
      waitingSwitch = nil
      Task { await switchRoute(id) }
    }
    Task { await reconcile() }
  }

  func retry(browser: Bool) async {
    guard let session = try? store.read(), session.action == "SWITCH",
          session.status == "retry_required" else { return }
    await switchRoute(session.id, browser: browser)
  }

  private func submit(_ session: ControlledSession, _ notice: ControlledNotice, _ identity: Credential) async throws -> Data {
    guard let action = session.action, let key = session.actionKey else { throw Failure.unavailable }
    return try await call(identity,
      "v2/controlled-sessions/\(session.id)/recommendations/\(notice.recommendationId)/actions", "POST",
      ["version": session.version, "destination": session.fixture, "action": action, "key": key])
  }

  private func reconcile() async {
    guard let session = try? store.read(), let identity = credential(),
          running.insert(session.id).inserted else { return }
    defer { running.remove(session.id) }
    do {
      if session.stopped == true && session.stopSynced != true {
        if session.revokeRegistration == true {
          _ = try await call(identity, "v2/device/controlled/\(identity.id)", "DELETE")
        } else {
          _ = try await call(identity, "v2/controlled-sessions/\(session.id)", "DELETE")
        }
        if var current = try store.read(), current.id == session.id, current.stopped == true,
           current.revokeRegistration == session.revokeRegistration {
          current.stopSynced = true
          try store.write(current)
        }
      } else if session.action == "STAY", session.status == "local_choice", let notice = session.notification,
                session.accepts(notice, now: now) {
        _ = try await submit(session, notice, identity)
        update(session.id, status: "accepted")
      }
    } catch Failure.rejected {
      if session.action == "STAY" { update(session.id, status: "local_only") }
    } catch { /* Local choice and Stop remain durable while offline. */ }
  }

  private func switchRoute(_ id: String, browser: Bool = false) async {
    guard let session = try? store.read(), session.id == id, let notice = session.notification,
          session.accepts(notice, now: now) else { return }
    guard let identity = credential() else { reportProblem(); return }
    guard running.insert(id).inserted else { return }
    defer { running.remove(id) }
    do {
      let data = try await submit(session, notice, identity)
      let grant = try JSONDecoder().decode(ControlledGrant.self, from: data)
      guard let current = try store.read(), current.id == id, current.action == "SWITCH",
            current.status == "retry_required", current.permitsHandoff(grant, notice: notice, now: now),
            UIApplication.shared.applicationState == .active else { return }
      guard let directions = transitDirections(origin: grant.origin, destination: grant.destination, browser: browser) else {
        throw Failure.rejected
      }
      // The persisted claim precedes the irreversible URL open.
      try writeStatus(current, status: "handoff_claimed")
      UIApplication.shared.open(directions, options: [:]) { opened in
        Task { @MainActor in
          self.update(id, status: opened ? "opened" : "retry_required")
          if !opened, (try? self.store.read())?.id == id { self.reportProblem() }
        }
      }
    } catch {
      update(id, status: error as? Failure == .rejected ? "authorization_ended" : "retry_required")
      if let current = try? store.read(), current.id == id, current.stopped != true { reportProblem() }
    }
  }

  func takeProblem() -> Bool {
    defer { recoverInApp = false }
    return recoverInApp
  }

  private func reportProblem() {
    recoverInApp = true
    NotificationCenter.default.post(name: Self.problem, object: nil)
  }

  private func writeStatus(_ session: ControlledSession, status: String) throws {
    var updated = session
    updated.status = status
    try store.write(updated)
  }

  private func update(_ id: String, status: String) {
    guard let session = try? store.read(), session.id == id, session.stopped != true else { return }
    try? writeStatus(session, status: status)
  }
}

private final class NoRedirects: NSObject, URLSessionTaskDelegate {
  func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                  newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
    completionHandler(nil)
  }
}
