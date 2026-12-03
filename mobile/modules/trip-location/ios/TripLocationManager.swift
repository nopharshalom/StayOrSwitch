import CoreLocation
import ExpoModulesCore
import Foundation
import Network
import UIKit

public final class TripLocationAppDelegateSubscriber: ExpoAppDelegateSubscriber {
  public func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil
  ) -> Bool {
    Task { @MainActor in
      TripLocationManager.shared.restoreOnLaunch()
    }
    return true
  }

  public func application(
    _ application: UIApplication,
    handleEventsForBackgroundURLSession identifier: String,
    completionHandler: @escaping () -> Void
  ) {
    guard identifier == TripLocationManager.backgroundSessionIdentifier else {
      completionHandler()
      return
    }
    Task { @MainActor in
      TripLocationManager.shared.handleBackgroundURLSession(identifier: identifier, completionHandler: completionHandler)
    }
  }
}

@MainActor
public final class TripLocationManager: NSObject, CLLocationManagerDelegate, URLSessionDataDelegate {
  public static let shared = TripLocationManager()
  public static let backgroundSessionIdentifier = "com.stayorswitch.app.observations"
  nonisolated static let statusChanged = Notification.Name("StayOrSwitchTripLocationStatusChanged")

  private let store = TripLocationStore(
    directory: URL.applicationSupportDirectory.appendingPathComponent("StayOrSwitch")
  )
  private var locationManager: CLLocationManager?
  private func makeLocationManager() -> CLLocationManager {
    let manager = CLLocationManager()
    manager.delegate = self
    manager.desiredAccuracy = kCLLocationAccuracyNearestTenMeters
    manager.distanceFilter = 50.0
    manager.activityType = .otherNavigation
    manager.pausesLocationUpdatesAutomatically = false
    if let modes = Bundle.main.object(forInfoDictionaryKey: "UIBackgroundModes") as? [String],
       modes.contains("location") {
      manager.allowsBackgroundLocationUpdates = true
    }
    manager.showsBackgroundLocationIndicator = true
    return manager
  }

  private lazy var uploadSession: URLSession = {
    let config = URLSessionConfiguration.background(withIdentifier: Self.backgroundSessionIdentifier)
    config.isDiscretionary = false
    config.sessionSendsLaunchEvents = true
    config.waitsForConnectivity = true
    return URLSession(configuration: config, delegate: self, delegateQueue: .main)
  }()

  private var backgroundActivity: AnyObject?
  private var pathMonitor: NWPathMonitor?
  private var activeUpload: UUID?
  private var restoringUploads = true
  private var expiryWorkItem: DispatchWorkItem?
  private var stopsInFlight: Set<String> = []
  private var responseData: [Int: Data] = [:]
  private var lastUploadAt: Double = 0
  private var lastRecordedLocation: CLLocation?
  private var retryDelay: Double = 15.0
  private var retryWorkItem: DispatchWorkItem?
  private var backgroundCompletionHandlers: [() -> Void] = []
  private var lastError: String?
  private var pendingAuthCompletion: ((Bool) -> Void)?
  private var collecting = false

  private override init() {
    super.init()
    startNetworkMonitor()
  }

  func restoreOnLaunch() {
    _ = uploadSession
    let current = verifiedSession()
    if current?.active == true {
      let manager = makeLocationManager()
      locationManager = manager
      if [.denied, .restricted].contains(manager.authorizationStatus) {
        revokePermission()
      }
    }
    for stop in (try? store.readPendingStops()) ?? [] {
      // Recover pending stops from versions with a single Keychain item.
      let credential = TripCredentialKeychain(tripId: stop.tripId)
      if credential.read() == nil, let old = legacyCredential.read() {
        try? credential.save(token: old)
      }
    }
    if let current, credential(for: current.tripId).read() == nil, let old = legacyCredential.read() {
      try? credential(for: current.tripId).save(token: old)
    }
    legacyCredential.clear()
    uploadSession.getAllTasks { tasks in
      Task { @MainActor in
        let current = self.verifiedSession()
        let keep = tasks.compactMap { task -> UUID? in
          guard let (tripId, uploadId) = self.uploadIdentity(task.taskDescription),
                current?.tripId == tripId,
                current?.permissionRevoked == false || current?.observations.isEmpty == true else {
            task.cancel()
            return nil
          }
          return uploadId
        }
        self.activeUpload = keep.first
        self.store.removeOrphanUploads(keeping: Set(keep))
        self.restoringUploads = false
        self.reconcilePendingStops()
        self.flushPending(force: true)
      }
    }
  }

  private var legacyCredential: TripCredentialKeychain {
    TripCredentialKeychain(tripId: "active-pilot-upload-credential")
  }

  private func credential(for tripId: String) -> TripCredentialKeychain {
    TripCredentialKeychain(tripId: tripId)
  }

  private func verifiedSession() -> TripObservationSession? {
    guard let current = try? store.readSession() else { return nil }
    if Date().timeIntervalSince1970 >= current.expiresAt {
      _ = stopSession(tripId: current.tripId, serverConfirmed: true)
      return nil
    }
    return current
  }

  private func uploadIdentity(_ description: String?) -> (String, UUID)? {
    let parts = description?.split(separator: "|") ?? []
    guard parts.count == 2, let id = UUID(uuidString: String(parts[1])) else { return nil }
    return (String(parts[0]), id)
  }

  func requestWhenInUseIfNeeded(completion: @escaping (Bool) -> Void) {
    let manager = locationManager ?? makeLocationManager()
    locationManager = manager
    let status = manager.authorizationStatus
    switch status {
    case .authorizedWhenInUse, .authorizedAlways:
      completion(true)
    case .notDetermined:
      pendingAuthCompletion = completion
      manager.requestWhenInUseAuthorization()
    default:
      completion(false)
    }
  }

  func startSession(
    tripId: String,
    routeVersion: Int,
    apiBaseUrl: String,
    token: String,
    expiresAt: Double
  ) throws -> TripLocationSnapshot {
    let now = Date().timeIntervalSince1970
    guard now < expiresAt else {
      throw NSError(domain: "TripLocation", code: 410, userInfo: [NSLocalizedDescriptionKey: "Trip already expired"])
    }
    let status = (locationManager ?? makeLocationManager()).authorizationStatus
    guard status == .authorizedWhenInUse || status == .authorizedAlways else {
      throw NSError(domain: "TripLocation", code: 403, userInfo: [NSLocalizedDescriptionKey: "Location permission not granted"])
    }
    let appState = UIApplication.shared.applicationState
    guard appState == .active || UIApplication.shared.connectedScenes.contains(where: { $0.activationState == .foregroundActive }) else {
      throw NSError(domain: "TripLocation", code: 409, userInfo: [NSLocalizedDescriptionKey: "Session must start while foregrounded"])
    }

    guard let endpoint = URLComponents(string: apiBaseUrl), endpoint.scheme == "https",
          endpoint.host != nil, endpoint.user == nil, endpoint.password == nil,
          endpoint.query == nil, endpoint.fragment == nil else {
      throw URLError(.badURL)
    }
    if let previous = try store.readSession() {
      if previous.tripId == tripId && previous.routeVersion == routeVersion {
        try credential(for: tripId).save(token: token)
        return reconcileTripState(tripId: tripId, lifecycle: "ACTIVE", routeVersion: routeVersion,
                                  expiresAt: expiresAt)
      }
      _ = stopSession(tripId: previous.tripId, serverConfirmed: true)
    }
    try credential(for: tripId).save(token: token)
    do {
      _ = try store.startSession(tripId: tripId, routeVersion: routeVersion, apiBaseUrl: apiBaseUrl,
                                 expiresAt: expiresAt, startedAt: now)
    } catch {
      credential(for: tripId).clear()
      throw error
    }
    locationManager = makeLocationManager()
    expiryWorkItem?.cancel()
    let expiration = DispatchWorkItem { [weak self] in
      guard let self, (try? self.store.readSession()?.tripId) == tripId else { return }
      _ = self.verifiedSession()
    }
    expiryWorkItem = expiration
    DispatchQueue.main.asyncAfter(deadline: .now() + expiresAt - now, execute: expiration)
    lastError = nil
    retryDelay = 15.0
    lastRecordedLocation = nil
    beginCollection()
    emitStatus()
    return currentSnapshot()
  }

  func stopSession(tripId: String, serverConfirmed: Bool) -> TripLocationSnapshot {
    let isCurrent = (try? store.readSession()?.tripId) == tripId
    let cancelled = isCurrent ? activeUpload : nil
    if isCurrent {
      stopCollection()
      activeUpload = nil
      expiryWorkItem?.cancel()
      expiryWorkItem = nil
      lastUploadAt = 0
    }
    let now = Date().timeIntervalSince1970
    try? store.markLocalStopped(tripId: tripId, at: now, queueServerStop: !serverConfirmed)
    if let cancelled {
      store.deleteUploadTempFile(cancelled)
    }
    if serverConfirmed {
      try? store.markServerStopConfirmed(tripId: tripId)
      credential(for: tripId).clear()
    }
    uploadSession.getAllTasks { tasks in
      for task in tasks where (task.taskDescription?.hasPrefix(tripId + "|") ?? false) {
        task.cancel()
      }
    }
    if !serverConfirmed {
      reconcilePendingStops()
    }
    emitStatus()
    return currentSnapshot()
  }

  func markServerStopConfirmed(tripId: String) {
    try? store.markServerStopConfirmed(tripId: tripId)
    if (try? store.readSession()?.tripId) != tripId { credential(for: tripId).clear() }
    emitStatus()
  }

  func reconcileTripState(tripId: String, lifecycle: String, routeVersion: Int, expiresAt: Double) -> TripLocationSnapshot {
    let now = Date().timeIntervalSince1970
    if now >= expiresAt || lifecycle != "ACTIVE" {
      return stopSession(tripId: tripId, serverConfirmed: true)
    }
    if let session = verifiedSession(), session.tripId == tripId {
      if session.routeVersion != routeVersion {
        return stopSession(tripId: tripId, serverConfirmed: true)
      }
      if session.active && !collecting && UIApplication.shared.applicationState == .active {
        let manager = makeLocationManager()
        locationManager = manager
        if [.authorizedAlways, .authorizedWhenInUse].contains(manager.authorizationStatus) {
          beginCollection()
        } else {
          revokePermission()
        }
      }
    }
    reconcilePendingStops()
    return currentSnapshot()
  }

  func flushPending(force: Bool = false) {
    let now = Date().timeIntervalSince1970
    guard let session = verifiedSession(), !restoringUploads, activeUpload == nil,
          !session.observations.isEmpty, let token = credential(for: session.tripId).read() else { return }
    if !force && now - lastUploadAt < 20.0 { return }
    guard let url = URL(string: "\(session.apiBaseUrl)/v2/trips/\(session.tripId)/observations") else { return }

    let batch = Array(session.observations.prefix(50))
    let uploadId = UUID()
    guard let tempFile = try? store.writeUploadTempBatch(batch, uploadId: uploadId) else { return }
    var request = URLRequest(url: url)
    request.httpMethod = "POST"
    request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
    request.setValue("application/json", forHTTPHeaderField: "Content-Type")
    let task = uploadSession.uploadTask(with: request, fromFile: tempFile)
    task.taskDescription = "\(session.tripId)|\(uploadId.uuidString)"
    activeUpload = uploadId
    lastUploadAt = now
    task.resume()
  }

  func currentSnapshot() -> TripLocationSnapshot {
    let session = verifiedSession()
    let stops = (try? store.readPendingStops()) ?? []
    return TripLocationSnapshot(
      activeTripId: session?.tripId,
      collecting: collecting,
      bufferedCount: session?.observations.count ?? 0,
      permissionRevoked: session?.permissionRevoked ?? false,
      coverageGapPending: session?.coverageGapPending ?? false,
      pendingStopTripIds: stops.map(\.tripId),
      lastError: lastError
    )
  }

  func handleBackgroundURLSession(identifier: String, completionHandler: @escaping () -> Void) {
    _ = uploadSession
    backgroundCompletionHandlers.append(completionHandler)
  }

  private func beginCollection() {
    applyAdaptiveAccuracy()
    if #available(iOS 17.0, *) {
      backgroundActivity = CLBackgroundActivitySession()
    } else {
      lastError = "BACKGROUND_SESSION_LIMITED_PRE_IOS17"
    }
    locationManager?.startUpdatingLocation()
    collecting = true
  }

  private func stopCollection() {
    retryWorkItem?.cancel()
    retryWorkItem = nil
    locationManager?.stopUpdatingLocation()
    locationManager?.delegate = nil
    locationManager = nil
    if #available(iOS 17.0, *), let activity = backgroundActivity as? CLBackgroundActivitySession {
      activity.invalidate()
    }
    backgroundActivity = nil
    collecting = false
  }

  private func applyAdaptiveAccuracy() {
    guard let locationManager else { return }
    if ProcessInfo.processInfo.isLowPowerModeEnabled {
      locationManager.desiredAccuracy = kCLLocationAccuracyHundredMeters
      locationManager.distanceFilter = 75.0
    } else {
      locationManager.desiredAccuracy = kCLLocationAccuracyNearestTenMeters
      locationManager.distanceFilter = 50.0
    }
  }

  private func startNetworkMonitor() {
    let monitor = NWPathMonitor()
    monitor.pathUpdateHandler = { [weak self] path in
      guard path.status == .satisfied else { return }
      Task { @MainActor [weak self] in
        self?.reconcilePendingStops()
        self?.flushPending(force: true)
      }
    }
    monitor.start(queue: DispatchQueue(label: "com.stayorswitch.app.network"))
    pathMonitor = monitor
  }

  private func reconcilePendingStops() {
    guard let stops = try? store.readPendingStops() else { return }
    for pending in stops {
      guard !stopsInFlight.contains(pending.tripId),
            let token = credential(for: pending.tripId).read(), let url = URL(string: "\(pending.apiBaseUrl)/v2/trips/\(pending.tripId)") else { continue }
      var request = URLRequest(url: url)
      request.httpMethod = "DELETE"
      request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
      stopsInFlight.insert(pending.tripId)
      URLSession.shared.dataTask(with: request) { [weak self] _, response, _ in
        let code = (response as? HTTPURLResponse)?.statusCode
        Task { @MainActor [weak self] in
          guard let self else { return }
          self.stopsInFlight.remove(pending.tripId)
          if let code, (200...299).contains(code) || [401, 404, 410].contains(code) {
            self.markServerStopConfirmed(tripId: pending.tripId)
          } else {
            self.scheduleRetry()
          }
        }
      }.resume()
    }
  }

  private func emitStatus() {
    NotificationCenter.default.post(name: Self.statusChanged, object: nil)
  }

  // MARK: - CLLocationManagerDelegate

  public nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
    let status = manager.authorizationStatus
    let reduced = manager.accuracyAuthorization == .reducedAccuracy
    let managerId = ObjectIdentifier(manager)
    Task { @MainActor in
      guard let locationManager, ObjectIdentifier(locationManager) == managerId else { return }
      if let authCb = pendingAuthCompletion, status != .notDetermined {
        pendingAuthCompletion = nil
        authCb(status == .authorizedWhenInUse || status == .authorizedAlways)
      }
      if status == .denied || status == .restricted {
        revokePermission(reduced: reduced)
      }
    }
  }

  private func revokePermission(reduced: Bool = false) {
    guard let session = verifiedSession(), session.active else { return }
    stopCollection()
    let cancelled = activeUpload
    activeUpload = nil
    if let cancelled {
      store.deleteUploadTempFile(cancelled)
      uploadSession.getAllTasks { tasks in
        for task in tasks where task.taskDescription?.hasSuffix(cancelled.uuidString) == true {
          task.cancel()
        }
      }
    }
    let now = Date().timeIntervalSince1970
    let event = PendingObservation(
      eventId: UUID().uuidString, routeVersion: session.routeVersion, observedAt: now,
      recordedAt: now, source: "PERMISSION_STATUS", latitude: nil, longitude: nil,
      horizontalAccuracyMeters: nil, speedMetersPerSecond: nil, courseDegrees: nil,
      reducedAccuracy: reduced, permissionRevoked: true, bufferOverflow: false
    )
    do {
      _ = try store.enqueue(event, for: session.tripId, now: now)
    } catch {
      _ = stopSession(tripId: session.tripId, serverConfirmed: false)
    }
    lastError = "PERMISSION_REVOKED"
    flushPending(force: true)
    emitStatus()
  }

  public nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
    let reduced = manager.accuracyAuthorization == .reducedAccuracy
    let managerId = ObjectIdentifier(manager)
    Task { @MainActor in
      guard let locationManager, ObjectIdentifier(locationManager) == managerId else { return }
      let now = Date().timeIntervalSince1970
      guard let session = verifiedSession(), session.active, collecting else { return }
      applyAdaptiveAccuracy()
      for location in locations where location.horizontalAccuracy >= 0 && location.horizontalAccuracy <= 50_000
          && CLLocationCoordinate2DIsValid(location.coordinate)
          && location.timestamp.timeIntervalSince1970 >= (session.startedAt ?? now)
          && location.timestamp.timeIntervalSince1970 <= now + 5 {
        if let prev = lastRecordedLocation {
          let moved = location.distance(from: prev)
          let dt = location.timestamp.timeIntervalSince(prev.timestamp)
          if moved < 25.0 && dt < 45.0 && location.speed >= 0 && location.speed < 0.7 {
            continue
          }
        }
        lastRecordedLocation = location
        let obs = PendingObservation(
          eventId: UUID().uuidString,
          routeVersion: session.routeVersion,
          observedAt: location.timestamp.timeIntervalSince1970,
          recordedAt: now,
          source: "IOS_BACKGROUND_LOCATION",
          latitude: location.coordinate.latitude,
          longitude: location.coordinate.longitude,
          horizontalAccuracyMeters: location.horizontalAccuracy,
          speedMetersPerSecond: (0...150).contains(location.speed) ? location.speed : nil,
          courseDegrees: location.course >= 0 ? location.course : nil,
          reducedAccuracy: reduced,
          permissionRevoked: false,
          bufferOverflow: false
        )
        _ = try? store.enqueue(obs, for: session.tripId, now: now)
      }
      flushPending()
      emitStatus()
    }
  }

  public nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
    Task { @MainActor in
      lastError = "LOCATION_UNAVAILABLE"
      emitStatus()
    }
  }

  // MARK: - URLSessionDataDelegate

  public nonisolated func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
    let taskId = dataTask.taskIdentifier
    Task { @MainActor in
      responseData[taskId, default: Data()].append(data)
    }
  }

  public nonisolated func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
    let taskId = task.taskIdentifier
    let desc = task.taskDescription ?? ""
    let statusCode = (task.response as? HTTPURLResponse)?.statusCode
    Task { @MainActor in
      let body = responseData.removeValue(forKey: taskId) ?? Data()
      guard let (taskTripId, uploadId) = uploadIdentity(desc) else { return }
      store.deleteUploadTempFile(uploadId)
      guard activeUpload == uploadId || restoringUploads else { return }
      if activeUpload == uploadId { activeUpload = nil }
      guard let current = verifiedSession(), current.tripId == taskTripId else {
        // Ignore stale upload callbacks belonging to stopped/superseded trips.
        return
      }

      if error == nil, let code = statusCode, (200...299).contains(code),
         let ack = try? JSONDecoder().decode(AckPayload.self, from: body) {
        retryDelay = 15.0
        do {
          let perm = ack.rejected.filter { $0.permanent }.map(\.eventId)
          _ = try store.applyAck(tripId: taskTripId, accepted: ack.accepted, duplicates: ack.duplicates, permanentlyRejected: perm)
          if ack.lifecycle != "ACTIVE" {
            _ = stopSession(tripId: taskTripId, serverConfirmed: true)
            return
          }
        } catch {
          lastError = "UPLOAD_PENDING_RETRY"
          scheduleRetry()
          emitStatus()
          return
        }
        if let refreshed = try? store.readSession(), !refreshed.observations.isEmpty {
          flushPending(force: true)
        }
        emitStatus()
        return
      }

      if statusCode == 401 {
        lastError = "AUTH_REVOKED"
        _ = stopSession(tripId: taskTripId, serverConfirmed: true)
        return
      }
      if let statusCode, [400, 403, 404, 409, 410, 413, 422].contains(statusCode) {
        lastError = "UPLOAD_REJECTED"
        _ = stopSession(tripId: taskTripId, serverConfirmed: true)
        return
      }

      lastError = "UPLOAD_PENDING_RETRY"
      scheduleRetry()
      emitStatus()
    }
  }

  public nonisolated func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {
    Task { @MainActor in
      let handlers = backgroundCompletionHandlers
      backgroundCompletionHandlers.removeAll()
      handlers.forEach { $0() }
    }
  }

  private func scheduleRetry() {
    retryWorkItem?.cancel()
    let delay = retryDelay
    retryDelay = min(120.0, retryDelay * 2.0)
    let work = DispatchWorkItem { [weak self] in
      self?.reconcilePendingStops()
      self?.flushPending(force: true)
    }
    retryWorkItem = work
    DispatchQueue.main.asyncAfter(deadline: .now() + delay, execute: work)
  }
}

private struct AckRejected: Decodable {
  let eventId: String
  let permanent: Bool

  enum CodingKeys: String, CodingKey {
    case eventId = "event_id"
    case permanent
  }
}

private struct AckPayload: Decodable {
  let accepted: [String]
  let duplicates: [String]
  let rejected: [AckRejected]
  let lifecycle: String
}
