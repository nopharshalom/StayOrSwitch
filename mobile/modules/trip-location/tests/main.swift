import Foundation

let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
defer { try? FileManager.default.removeItem(at: folder) }

let store = TripLocationStore(directory: folder, maxQueuedEvents: 5)
let now = 1_795_000_000.0

// 1. Start session, enqueue observations, verify overflow marker & oldest origin preservation.
_ = try store.startSession(tripId: "trip-1", routeVersion: 1, apiBaseUrl: "https://example.ts.net", expiresAt: now + 3600)
for i in 0..<7 {
  let obs = PendingObservation(
    eventId: "ev-\(i)", routeVersion: 1, observedAt: now + Double(i * 10), recordedAt: now + Double(i * 10),
    source: "IOS_BACKGROUND_LOCATION", latitude: 40.75 + Double(i) * 0.001, longitude: -73.94,
    horizontalAccuracyMeters: 20, speedMetersPerSecond: 5, courseDegrees: 180,
    reducedAccuracy: false, permissionRevoked: false, bufferOverflow: false
  )
  _ = try store.enqueue(obs, for: "trip-1", now: now + Double(i * 10))
}
let afterOverflow = try store.readSession()!
precondition(afterOverflow.observations.count == 5)
precondition(afterOverflow.observations.first?.eventId == "ev-0")
precondition(afterOverflow.observations.last?.eventId == "ev-6")
precondition(afterOverflow.observations.last?.bufferOverflow == true)

// 2. Temp upload batch file creation & cleanup.
let tempFile = try store.writeUploadTempBatch(afterOverflow.observations)
precondition(FileManager.default.fileExists(atPath: tempFile.path))
store.deleteUploadTempFile()
precondition(!FileManager.default.fileExists(atPath: tempFile.path))

// 3. Apply ACK: accepted + duplicates + permanent rejection pruned; retryable events preserved.
let acked = try store.applyAck(
  tripId: "trip-1", accepted: ["ev-0"], duplicates: ["ev-3"], permanentlyRejected: ["ev-4"]
)!
precondition(acked.observations.map(\.eventId) == ["ev-5", "ev-6"])

// 4. Stale ACK / upload for an older trip does not modify newer trip's queue.
_ = try store.startSession(tripId: "trip-2", routeVersion: 1, apiBaseUrl: "https://example.ts.net", expiresAt: now + 3600)
_ = try store.enqueue(PendingObservation(
  eventId: "new-1", routeVersion: 1, observedAt: now + 100, recordedAt: now + 100,
  source: "IOS_BACKGROUND_LOCATION", latitude: 40.76, longitude: -73.94,
  horizontalAccuracyMeters: 15, speedMetersPerSecond: nil, courseDegrees: nil,
  reducedAccuracy: false, permissionRevoked: false, bufferOverflow: false
), for: "trip-2", now: now + 100)
let staleResult = try store.applyAck(tripId: "trip-1", accepted: ["new-1"], duplicates: [], permanentlyRejected: [])
precondition(staleResult == nil)
let currentObs = try store.readSession()!.observations.map(\.eventId)
precondition(currentObs == ["new-1"])

// 5. Offline stop deletes buffer immediately and persists pending server stop until confirmed.
try store.markLocalStopped(tripId: "trip-2", at: now + 110, queueServerStop: true)
let stoppedSession = try store.readSession()
precondition(stoppedSession == nil)
let pendingStops = try store.readPendingStops().map(\.tripId)
precondition(pendingStops == ["trip-2"])
try store.markServerStopConfirmed(tripId: "trip-2")
let remainingStops = try store.readPendingStops()
precondition(remainingStops.isEmpty)

// 6. Expiry check clears expired session immediately.
_ = try store.startSession(tripId: "trip-3", routeVersion: 1, apiBaseUrl: "https://example.ts.net", expiresAt: now + 200)
let beforeExp = try store.expireIfNeeded(now: now + 199)
precondition(beforeExp != nil)
let atExp = try store.expireIfNeeded(now: now + 200)
precondition(atExp == nil)
let postExpSession = try store.readSession()
precondition(postExpSession == nil)

print("Native trip-location tests passed")
