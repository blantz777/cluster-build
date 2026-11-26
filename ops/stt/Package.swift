// swift-tools-version:6.0
// stt-serve: Apple's on-device speech to text over a WebSocket, for Spock's dictation (spock#13).
import PackageDescription

let package = Package(
  name: "stt-serve",
  platforms: [.macOS("26.0")],
  targets: [
    .executableTarget(name: "stt-serve", path: "Sources/stt-serve", swiftSettings: [.swiftLanguageMode(.v5)])
  ]
)
