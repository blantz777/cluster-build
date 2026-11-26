// stt-serve: Apple's on-device speech recognition (SpeechAnalyzer / SpeechTranscriber, macOS 26+)
// over a WebSocket on loopback, for Spock's dictation (spock#13). One connection is one dictation:
//
//   client → binary messages: 16 kHz mono 16-bit little-endian PCM, any length
//   client → text "end": no more audio; the last words are sent, then {"type":"done"} and close
//   server → {"type":"ready"} once the recognizer runs, then {"type":"partial","text"} (the words
//            of the current phrase so far, replaced by the next partial) and {"type":"final","text"}
//            (a finished phrase), and {"type":"error","message"} before closing on a failure
//
// Usage: stt-serve [port]   (default 1977; STT_LOCALE, default en-US). Loopback only: Spock's
// server relays the browser's socket (cluster-build/ops/stt/README.md).
import AVFoundation
import Foundation
import Network
import Speech

let maxSeconds = 600.0

func log(_ message: String) {
  FileHandle.standardError.write("\(ISO8601DateFormatter().string(from: Date())) \(message)\n".data(using: .utf8)!)
}

@main
struct STTServe {
  static func main() async throws {
    let port = UInt16(CommandLine.arguments.dropFirst().first ?? "") ?? 1977
    let wanted = Locale(identifier: ProcessInfo.processInfo.environment["STT_LOCALE"] ?? "en-US")
    guard let locale = await SpeechTranscriber.supportedLocale(equivalentTo: wanted) else {
      log("no on-device recognizer for \(wanted.identifier)")
      exit(1)
    }
    // The language model, once: downloaded by the system if it isn't there yet.
    let probe = Session.transcriber(locale)
    if let request = try await AssetInventory.assetInstallationRequest(supporting: [probe]) {
      log("installing the \(locale.identifier) speech model")
      try await request.downloadAndInstall()
    }

    let ws = NWProtocolWebSocket.Options()
    ws.autoReplyPing = true
    ws.maximumMessageSize = 1 << 20
    let params = NWParameters.tcp
    params.defaultProtocolStack.applicationProtocols.insert(ws, at: 0)
    params.requiredInterfaceType = .loopback
    params.allowLocalEndpointReuse = true
    let listener = try NWListener(using: params, on: NWEndpoint.Port(rawValue: port)!)
    listener.newConnectionHandler = { connection in Session(connection, locale).start() }
    listener.stateUpdateHandler = { state in
      switch state {
      case .ready: log("listening on 127.0.0.1:\(port), \(locale.identifier)")
      case .failed(let error):
        log("listener failed: \(error)")
        exit(1)
      default: break
      }
    }
    listener.start(queue: .main)
    while true { try await Task.sleep(for: .seconds(3600)) }
  }
}

/** One dictation: audio in, words out. */
final class Session: @unchecked Sendable {
  static func transcriber(_ locale: Locale) -> SpeechTranscriber {
    SpeechTranscriber(
      locale: locale, transcriptionOptions: [], reportingOptions: [.volatileResults, .fastResults], attributeOptions: [])
  }

  private let connection: NWConnection
  private let locale: Locale
  private let queue = DispatchQueue(label: "stt.session")
  private let input = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: true)!
  private var feed: AsyncStream<AnalyzerInput>.Continuation?
  private var converter: AVAudioConverter?
  private var format: AVAudioFormat?
  private var ended = false
  private var seconds = 0.0

  init(_ connection: NWConnection, _ locale: Locale) {
    self.connection = connection
    self.locale = locale
  }

  func start() {
    connection.stateUpdateHandler = { [self] state in
      if case .failed = state { endInput() }
      if case .cancelled = state { endInput() }
    }
    connection.start(queue: queue)
    Task { await run() }
  }

  private func run() async {
    let started = Date()
    do {
      let transcriber = Session.transcriber(locale)
      let analyzer = SpeechAnalyzer(modules: [transcriber])
      guard let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [transcriber]) else {
        throw Failure("no audio format for the recognizer")
      }
      let (stream, feed) = AsyncStream<AnalyzerInput>.makeStream()
      queue.sync {
        self.format = format
        log("recognizer format: \(format)")
        self.converter = format == input ? nil : AVAudioConverter(from: input, to: format)
        self.feed = feed
      }
      let results = Task {
        for try await result in transcriber.results {
          send(["type": result.isFinal ? "final" : "partial", "text": String(result.text.characters)])
        }
      }
      // Loads the model now: without it the first audio waits ~4 s for it.
      try await analyzer.prepareToAnalyze(in: format)
      try await analyzer.start(inputSequence: stream)
      send(["type": "ready"])
      queue.async { self.receive() }
      try await analyzer.finalizeAndFinishThroughEndOfInput()
      try await results.value
      send(["type": "done"])
      log(String(format: "dictation: %.1f s of audio in %.1f s", queue.sync { seconds }, Date().timeIntervalSince(started)))
    } catch {
      log("dictation failed: \(error)")
      send(["type": "error", "message": "\(error)"])
    }
    close()
  }

  private func receive() {
    connection.receiveMessage { [self] data, context, _, error in
      if error != nil { return endInput() }
      let metadata = context?.protocolMetadata(definition: NWProtocolWebSocket.definition) as? NWProtocolWebSocket.Metadata
      switch metadata?.opcode {
      case .binary: if let data { audio(data) }
      case .text: if let data, String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespaces) == "end" { return endInput() }
      case .close: return endInput()
      default: break
      }
      if !ended { receive() }
    }
  }

  /** On the session's queue: one piece of PCM, converted to the recognizer's format. */
  private func audio(_ data: Data) {
    guard !ended, let feed, let format else { return }
    let frames = AVAudioFrameCount(data.count / 2)
    guard frames > 0, let buffer = AVAudioPCMBuffer(pcmFormat: input, frameCapacity: frames) else { return }
    buffer.frameLength = frames
    data.withUnsafeBytes { raw in
      buffer.int16ChannelData![0].update(from: raw.bindMemory(to: Int16.self).baseAddress!, count: Int(frames))
    }
    seconds += Double(frames) / input.sampleRate
    if seconds > maxSeconds { return endInput() }
    guard let converter else {
      feed.yield(AnalyzerInput(buffer: buffer))
      return
    }
    let capacity = AVAudioFrameCount(Double(frames) * format.sampleRate / input.sampleRate) + 16
    guard let out = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: capacity) else { return }
    var given = false
    var failure: NSError?
    converter.convert(to: out, error: &failure) { _, status in
      if given {
        status.pointee = .noDataNow
        return nil
      }
      given = true
      status.pointee = .haveData
      return buffer
    }
    if failure == nil, out.frameLength > 0 { feed.yield(AnalyzerInput(buffer: out)) }
  }

  private func endInput() {
    queue.async { [self] in
      guard !ended else { return }
      ended = true
      feed?.finish()
    }
  }

  private func send(_ message: [String: String]) {
    guard let data = try? JSONSerialization.data(withJSONObject: message) else { return }
    let meta = NWProtocolWebSocket.Metadata(opcode: .text)
    let context = NWConnection.ContentContext(identifier: "message", metadata: [meta])
    connection.send(content: data, contentContext: context, isComplete: true, completion: .idempotent)
  }

  private func close() {
    let meta = NWProtocolWebSocket.Metadata(opcode: .close)
    let context = NWConnection.ContentContext(identifier: "close", metadata: [meta])
    connection.send(content: nil, contentContext: context, isComplete: true, completion: .contentProcessed { [self] _ in
      connection.cancel()
    })
  }
}

struct Failure: Error, CustomStringConvertible {
  let description: String
  init(_ description: String) { self.description = description }
}
