// Build alongside Conduit's real GPT-Live coordinator and wire encoder.
// JSON lines travel over the test process's pipes, never a live connection.
import Foundation

@main @MainActor
struct VoiceReplay {
    static func send(_ body: [String: Any]) throws {
        var line = try JSONSerialization.data(withJSONObject: body)
        line.append(10)
        FileHandle.standardOutput.write(line)
    }

    static func main() async throws {
        let replay = Replay()
        let coordinator = replay.coordinator
        coordinator.begin()
        try await replay.turn("我对花生过敏吗？", expect: .queued)
        try await replay.turn("What was that again?", expect: .queued)
        replay.interruption = .reconnect
        try await replay.turn("Am I allergic to peanuts?", expect: nil)
        try await replay.turn("What was that again?", expect: .empty)
        replay.interruption = .timeout
        try await replay.turn("Am I allergic to peanuts?", expect: .timedOut)
        try await replay.turn("What was that again?", expect: .empty)
        try await replay.turn("Am I allergic to peanuts?", expect: .queued)
        coordinator.end()
        precondition(replay.deliveries == 3)
        try send(["done": true])
    }
}

@MainActor
private final class Replay {
    enum Interruption { case reconnect, timeout }
    var interruption: Interruption?
    var time: TimeInterval = 0
    var started = 0
    var deliveries = 0

    lazy var coordinator: GPTLiveMemoryCoordinator = GPTLiveMemoryCoordinator(
        lookup: { [unowned self] query, limit, turn, maySend in
            precondition(maySend())
            started += 1
            try VoiceReplay.send(["query": query, "voice_turn": turn.requestBody,
                                  "max_utf8_bytes": limit, "timeout_ms": 750])
            let line = readLine()!
            let reply = try JSONSerialization.jsonObject(with: Data(line.utf8)) as! [String: Any]
            let text = reply["results"] as! String
            if let interruption {
                precondition(!text.isEmpty)
                self.interruption = nil
                switch interruption {
                case .reconnect:
                    coordinator.end()
                    coordinator.begin()
                case .timeout:
                    time += 2
                }
            }
            return text
        },
        canUseMemory: { true },
        deliver: { [unowned self] text in
            precondition(text.contains("我对花生过敏，\n但是花生油还没有确认。"))
            precondition(text.utf8.count <= 500)
            for dialect in [GPTLiveProtocol.Dialect.ga, .frameless] {
                let wire = GPTLiveProtocol.contextAppendMessages(text, channel: .commentary, dialect: dialect)
                precondition(wire.count == 1)
                let expected = dialect == .ga ? "session.thinking.append" : "session.context.append"
                precondition(wire[0]["type"] as? String == expected)
            }
            deliveries += 1
            return true
        },
        now: { [unowned self] in time },
        debounceSeconds: 0
    )

    func turn(_ query: String, expect: GPTLiveMemoryCoordinator.Outcome?) async throws {
        time += 12 // simulated clock clears per-request throttling and timeout cooldown
        let count = started
        coordinator.updateTranscript(query, utteranceID: UUID())
        let deadline = ProcessInfo.processInfo.systemUptime + 5
        while started == count || coordinator.lookupInProgress {
            precondition(ProcessInfo.processInfo.systemUptime < deadline)
            await Task.yield()
        }
        precondition(coordinator.lastOutcome == expect)
    }
}
