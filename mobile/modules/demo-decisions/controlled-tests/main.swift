import Foundation

let sessionID = String(repeating: "a", count: 32)
let recommendationID = UUID().uuidString
let payload: [String: Any] = [
  "schema": 1, "kind": "controlled_test", "sessionId": sessionID, "recommendationId": recommendationID,
  "version": 1, "destinationRef": ControlledSession.fixtureID, "deadline": 1020,
  "destination": ControlledSession.destination, "currentLine": "N", "alternativeLine": "7",
  "station": "Queensboro Plaza", "direction": "Toward Manhattan", "reason": "Synthetic",
  "stayMinutes": 27, "switchMinutes": 16,
]
let notice = ControlledNotice.decode(payload)!
var malformed = payload
malformed["destination"] = "Different station"
precondition(ControlledNotice.decode(malformed) == nil)
malformed = payload
malformed["currentLine"] = "arbitrary markup"
precondition(ControlledNotice.decode(malformed) == nil)
var session = ControlledSession(id: sessionID, fixture: ControlledSession.fixtureID, version: 1, expires: 1100)
precondition(session.accepts(notice, now: 1019))
precondition(!session.accepts(notice, now: 1020))
let grant = ControlledGrant(action: "SWITCH", sessionId: sessionID, recommendationId: recommendationID,
                            version: 1, destinationRef: ControlledSession.fixtureID,
                            destination: ControlledSession.destination, origin: ControlledSession.transfer,
                            mode: "transit", launchUntil: 1010)
precondition(session.permitsHandoff(grant, notice: notice, now: 1009))
precondition(!session.permitsHandoff(grant, notice: notice, now: 1010))
let wrong = ControlledGrant(action: "SWITCH", sessionId: sessionID, recommendationId: recommendationID,
                            version: 1, destinationRef: ControlledSession.fixtureID, destination: "different",
                            origin: ControlledSession.transfer, mode: "transit", launchUntil: 1010)
precondition(!session.permitsHandoff(wrong, notice: notice, now: 1009))
let url = transitDirections(origin: grant.origin, destination: grant.destination, browser: false)!
let parameters = URLComponents(url: url, resolvingAgainstBaseURL: false)!.queryItems!
precondition(parameters.contains(URLQueryItem(name: "daddr", value: ControlledSession.destination)))
precondition(parameters.contains(URLQueryItem(name: "directionsmode", value: "transit")))

let path = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
let store = ControlledDecisionStore(file: path.appendingPathComponent("session.json"))
session.notification = notice
session.action = "STAY"
session.actionKey = String(repeating: "b", count: 32)
session.status = "local_choice"
try store.write(session)
let reopened = try ControlledDecisionStore(file: store.file).read()!
precondition(reopened.action == "STAY" && reopened.actionKey == session.actionKey)
precondition(reopened.status == "local_choice")
session.stopped = true
try store.write(session)
let stopped = try store.read()!
precondition(!stopped.accepts(notice, now: 1000))
precondition(!stopped.permitsHandoff(grant, notice: notice, now: 1000))
try FileManager.default.removeItem(at: path)
print("Native controlled store, deadline, local Stop and destination tests passed")
