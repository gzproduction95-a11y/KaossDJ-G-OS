import CryptoKit
import Foundation

// Development-side utility. It is not linked into the updater.
@main
enum SignRelease {
    static func main() {
        do { try sign() }
        catch {
            FileHandle.standardError.write(Data("未签发：\(error)\n".utf8))
            exit(1)
        }
    }

    static func sign() throws {
        let args = CommandLine.arguments
        guard args.count == 5, let kind = ReleaseKind(rawValue: args[2]) else {
            throw UpdateError("需要指定密钥、固件用途、已验证的 SHA-256 和交付目录中的 VSB")
        }
        let keyFile = URL(fileURLWithPath: args[1])
        let file = URL(fileURLWithPath: args[4])
        let image = try Firmware(Data(contentsOf: file))
        guard image.sha256 == args[3].lowercased() else { throw UpdateError("固件与已验证的 SHA-256 不符") }
        try image.validateReleaseKind(kind)
        let fm = FileManager.default
        let attrs = try fm.attributesOfItem(atPath: keyFile.path)
        guard attrs[.type] as? FileAttributeType == .typeRegular,
              let mode = attrs[.posixPermissions] as? NSNumber,
              mode.intValue & 0o077 == 0 else { throw UpdateError("发布密钥需要由本用户独占读取") }
        let key = try Curve25519.Signing.PrivateKey(rawRepresentation: Data(contentsOf: keyFile))
        guard key.publicKey.rawRepresentation == ReleaseSignature.publicKey else {
            throw UpdateError("发布密钥与刷机工具内的公钥不匹配")
        }
        let message = ReleaseSignature.message(for: kind, sha256: image.sha256)
        let signature = try key.signature(for: message)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        let data = try encoder.encode(ReleaseSignature(kind: kind, signature: signature))
        let output = ReleaseSignature.file(for: file)
        let stage = output.deletingLastPathComponent().appendingPathComponent(".release-" + UUID().uuidString)
        try data.write(to: stage, options: .withoutOverwriting)
        defer { try? fm.removeItem(at: stage) }
        do {
            try fm.linkItem(at: stage, to: output)
        } catch let error as CocoaError where error.code == .fileWriteFileExists {
            let existing = try JSONDecoder().decode(ReleaseSignature.self, from: Data(contentsOf: output))
            guard existing.kind == kind, key.publicKey.isValidSignature(existing.signature, for: message) else {
                throw UpdateError("交付目录已有不同的签名，请检查固件与目录")
            }
        }
        print("\(kind.rawValue)  \(image.sha256)  \(output.lastPathComponent)")
    }
}
