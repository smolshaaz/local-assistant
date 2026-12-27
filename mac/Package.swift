// swift-tools-version: 5.10
import PackageDescription
import Foundation

let whisper = ProcessInfo.processInfo.environment["LA_WHISPER"] == "1"
let package = Package(
    name: "LocalAssistant",
    platforms: [.macOS(.v14)],
    products: [.executable(name: "LocalAssistant", targets: ["LocalAssistant"])],
    dependencies: whisper ? [
        .package(url: "https://github.com/argmaxinc/argmax-oss-swift.git", exact: "1.1.0")
    ] : [],
    targets: [
        .target(name: "AssistantCore", dependencies: whisper ? [
            .product(name: "WhisperKit", package: "argmax-oss-swift")
        ] : []),
        .executableTarget(name: "LocalAssistant", dependencies: ["AssistantCore"],
            swiftSettings: whisper ? [.define("LOCAL_WHISPER")] : [])
    ]
)
