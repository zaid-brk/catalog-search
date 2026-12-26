// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "CatalogSearch",
    platforms: [.macOS(.v14)],
    targets: [
        .executableTarget(name: "CatalogSearch"),
        .testTarget(name: "CatalogSearchTests", dependencies: ["CatalogSearch"])
    ]
)
