import CryptoKit
import Foundation

@main
enum ReleaseSignatureTests {
    static func mustReject(_ test: () throws -> Void) {
        do { try test(); preconditionFailure("Expected rejection") } catch {}
    }

    static func main() throws {
        let fm = FileManager.default
        let folder = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try fm.createDirectory(at: folder, withIntermediateDirectories: false)
        defer { try? fm.removeItem(at: folder) }
        let file = folder.appendingPathComponent("release.vsb")
        let sidecar = ReleaseSignature.file(for: file)
        let key = Curve25519.Signing.PrivateKey() // Ephemeral; incapable of signing for the shipped updater.
        func read() throws -> Firmware {
            try Firmware(contentsOf: file, releaseKey: key.publicKey.rawRepresentation)
        }
        func writeSignature(_ signedKind: ReleaseKind, as declaredKind: ReleaseKind? = nil) throws {
            let digest = try Firmware(Data(contentsOf: file)).sha256
            let signature = try key.signature(for: ReleaseSignature.message(for: signedKind, sha256: digest))
            let ticket = ReleaseSignature(kind: declaredKind ?? signedKind, signature: signature)
            try JSONEncoder().encode(ticket).write(to: sidecar)
        }

        let stock = try Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))
        let spi = try Data(contentsOf: URL(fileURLWithPath: CommandLine.arguments[2]))
        var fixture = spi
        fixture[0xe0] ^= 1 // A previously unknown container digest. Actual application bytes stay identical.
        try fixture.write(to: file)
        let unsigned = try read()
        precondition(!unsigned.isSameVersionTrial)
        mustReject { _ = try FlashPlan(file: file) }
        try writeSignature(.recording)
        let signed = try read()
        precondition(signed.isRecordingTrial && !signed.isSPIDiagnostic)
        try validateTransferImage(signed, recordingTrial: true)
        mustReject { try validateTransferImage(signed, recordingTrial: false) }
        let profile = Capabilities(protocolVersion: 1, packetSize: 256, supportsFill: true)
        let target = DeviceStatus(capabilities: profile, version: signed.version)
        try validateTransferVersion(signed, device: target, recordingTrial: true)
        mustReject { try validateTransferVersion(signed, device: target, recordingTrial: true, stockRestore: true) }
        let earlier = DeviceStatus(capabilities: profile, version: FirmwareVersion(major: 1, minor: 5))
        mustReject { try validateTransferVersion(signed, device: earlier, recordingTrial: true) }
        mustReject { _ = try FlashPlan(file: file) } // Signature made with an untrusted key.
        try writeSignature(.recording, as: .standaloneSPI)
        mustReject { _ = try read() }
        try writeSignature(.standaloneSPI)
        let diagnostic = try read()
        precondition(diagnostic.isStandaloneSPIDiagnostic && !diagnostic.isRecordingTrial)
        fixture[0xe1] ^= 1
        try fixture.write(to: file)
        mustReject { _ = try read() }
        try Data(repeating: 0, count: 2049).write(to: sidecar)
        mustReject { _ = try read() }

        var otherVersion = spi
        otherVersion[0x2b] = 7
        otherVersion[0x10d] = 7
        otherVersion[0x10f] &-= 1 // Balance the corresponding version word in the payload checksum.
        try otherVersion.write(to: file)
        try writeSignature(.standaloneSPI)
        mustReject { _ = try read() }
        try stock.write(to: file)
        try writeSignature(.recording)
        mustReject { _ = try read() }
        try spi.write(to: file)
        try writeSignature(.recording)
        mustReject { _ = try read() }
        try fm.removeItem(at: sidecar)
        let historical = try FlashPlan(file: file)
        precondition(historical.image.isStandaloneSPIDiagnostic)
        try stock.write(to: file)
        let restore = try FlashPlan(file: file, stockRestore: true)
        precondition(restore.image.sha256 == Firmware.stock106SHA && !restore.recordingTrial)
        print("Passed signed recording/SPI, unsigned and tampered files, role/key substitution, version and stock-restore gates.")
    }
}
