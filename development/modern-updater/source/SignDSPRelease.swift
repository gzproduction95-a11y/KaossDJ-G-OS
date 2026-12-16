import CryptoKit
import Foundation

@main
struct SignDSPRelease {
    static func main() throws {
        let args = CommandLine.arguments
        guard args.count == 4 else {
            throw UpdateError("用法：签名工具 私钥 VSB BIN")
        }
        let vsb = URL(fileURLWithPath: args[2])
        let bin = URL(fileURLWithPath: args[3])
        let image = try Firmware(contentsOf: vsb)
        guard image.isRecordingTrial, bin.pathExtension.lowercased() == "bin" else {
            throw UpdateError("只支持已签名的录音固件与 BIN。")
        }
        let binData = try DSPManifest.boundedRead(bin, limit: 983040)
        guard binData.count == 983040 else { throw UpdateError("DSP 镜像长度不符。") }
        let helper = try DSPManifest.boundedRead(DSPManifest.installer(for: vsb), limit: 2_000_000)
        let key = try Curve25519.Signing.PrivateKey(rawRepresentation: Data(contentsOf: URL(fileURLWithPath: args[1])))
        guard key.publicKey.rawRepresentation == ReleaseSignature.publicKey else {
            throw UpdateError("发布私钥和刷机工具中的公钥不匹配。")
        }
        let draft = DSPManifest(vsbSHA256: image.sha256, binSHA256: DSPManifest.digest(binData),
                                installerSHA256: DSPManifest.digest(helper), binName: bin.lastPathComponent,
                                signature: Data())
        let manifest = DSPManifest(vsbSHA256: draft.vsbSHA256, binSHA256: draft.binSHA256,
                                   installerSHA256: draft.installerSHA256, binName: draft.binName,
                                   signature: try key.signature(for: draft.message))
        try JSONEncoder().encode(manifest).write(to: DSPManifest.sidecar(for: vsb), options: .withoutOverwriting)
    }
}
