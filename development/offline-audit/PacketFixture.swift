import Foundation

@main
enum PacketFixture {
    static func main() throws {
        let arguments = CommandLine.arguments
        let image = try Firmware(Data(contentsOf: URL(fileURLWithPath: arguments[1])))
        if arguments.count == 6 {
            let profile = Int(arguments[2])!
            let size = Int(arguments[3])!
            let fill = arguments[4] == "1"
            let minor = UInt8(arguments[5])!
            try emitTransfer(image, profile: profile, size: size, fill: fill, minor: minor)
            return
        }
        for size in [64, 128, 256, 512, 1024] {
            let profile = Capabilities(protocolVersion: 1, packetSize: size, supportsFill: false)
            let count = try image.packetCount(for: profile)
            for index in 0..<count {
                let offset = index * size
                let frame = ProtocolFrame.packet(image.payload[offset..<(offset + size)], index: index, using: profile)
                emit(frame)
            }
        }
    }

    private static func emitTransfer(_ image: Firmware, profile: Int, size: Int,
                                     fill: Bool, minor: UInt8) throws {
        let capabilities = Capabilities(protocolVersion: profile, packetSize: size, supportsFill: fill)
        let length = (0..<capabilities.indexWidth).reversed().map { UInt8((size >> (7 * $0)) & 127) }
        let header: [UInt8] = [UInt8(profile)] + length + [fill ? 2 : 0]
        let ack = ProtocolFrame.frame(5, [0])
        let progress = ProtocolFrame.frame(0x13, [0, 1, 0, 2])
        let count = try image.packetCount(for: capabilities)
        var transport = FixtureTransport(replies: [
            ProtocolFrame.frame(1, header), ProtocolFrame.frame(3, [1, minor]),
        ])
        if minor < image.version.minor {
            transport.replies += [ack, progress] + Array(repeating: ack, count: count)
        }
        let device = try inspect(&transport, image: image)
        if device.version < image.version {
            try transfer(&transport, image: image, device: device, progress: { _, _ in })
        } else {
            do {
                try transfer(&transport, image: image, device: device, progress: { _, _ in })
                preconditionFailure("Same-version writing was unexpectedly allowed")
            } catch let error as UpdateError {
                precondition(error.description.contains("跳过同版和降级"))
            }
        }
        precondition(transport.replies.isEmpty)
        transport.sent.forEach(emit)
    }

    private static func emit(_ frame: [UInt8]) {
        let size = UInt16(frame.count)
        FileHandle.standardOutput.write(Data([UInt8(size & 255), UInt8(size >> 8)] + frame))
    }
}

private struct FixtureTransport: UpdateTransport {
    var replies: [[UInt8]]
    var sent: [[UInt8]] = []

    mutating func send(_ message: [UInt8]) throws { sent.append(message) }

    mutating func receive(seconds: Double) throws -> [UInt8] {
        guard !replies.isEmpty else { throw UpdateError("fixture exhausted") }
        return replies.removeFirst()
    }
}
