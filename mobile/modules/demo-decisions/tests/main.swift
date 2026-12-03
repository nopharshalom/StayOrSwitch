import Foundation

let sample = """
{"id":"trip-1","origin":"Astoria Blvd","destination":"Times Square–42 St","recommendation":{"headline":"Switch to the 7","alert":"Save 11 minutes","reason":"Demo delay","transferOrigin":"Queensboro Plaza","instructions":"Take the Manhattan-bound 7","stayMinutes":27,"switchMinutes":16},"readyAt":30,"expiresAt":150,"scheduled":true}
"""

let legacy = try JSONDecoder().decode(DemoTrip.self, from: Data(sample.utf8))
precondition(legacy.destination == "Times Square–42 St")
precondition(!legacy.matches(requestId: legacy.id, tripId: legacy.id, recommendationId: nil, revision: nil))

let versioned = sample.replacingOccurrences(of: "\"scheduled\":true", with: "\"scheduled\":true,\"recommendationId\":\"rec-1\",\"revision\":1")
var trip = try JSONDecoder().decode(DemoTrip.self, from: Data(versioned.utf8))
precondition(trip.matches(requestId: trip.id, tripId: trip.id, recommendationId: "rec-1", revision: 1))
precondition(!trip.matches(requestId: trip.id, tripId: trip.id, recommendationId: "rec-1", revision: 2))
precondition(!trip.matches(requestId: "old-trip", tripId: trip.id, recommendationId: "rec-1", revision: 1))
precondition(!trip.accepts(id: trip.id, at: 29))
precondition(trip.accepts(id: trip.id, at: 30))
precondition(trip.accepts(id: trip.id, at: 149))
precondition(!trip.accepts(id: trip.id, at: 150))

let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
defer { try? FileManager.default.removeItem(at: folder) }
let store = DemoTripStore(file: folder.appendingPathComponent("demo-trip.json"))
let missing = try store.read()
precondition(missing == nil)
trip.action = .stay
try store.write(trip)
let saved = try store.read()!
precondition(saved.action == .stay)
precondition(!saved.accepts(id: trip.id, at: 31))
precondition(saved.destination == legacy.destination)

for browser in [false, true] {
  let url = trip.switchDirections(browser: browser)!
  let query = URLComponents(url: url, resolvingAgainstBaseURL: false)!.queryItems!
  func value(_ name: String) -> String? { query.first { $0.name == name }?.value }
  precondition(url.scheme == (browser ? "https" : "comgooglemaps"))
  precondition(value(browser ? "origin" : "saddr") == "Queensboro Plaza")
  precondition(value(browser ? "destination" : "daddr") == "Times Square–42 St")
  precondition(value(browser ? "travelmode" : "directionsmode") == "transit")
}

print("Native demo tests passed")
