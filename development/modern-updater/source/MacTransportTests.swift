import Foundation
import CoreMIDI

@main
enum MacTransportTests {
    static func main() throws {
        var client: MIDIClientRef = 0
        try check(MIDIClientCreate("KAOSS DJ transport test" as CFString, nil, nil, &client))
        defer { MIDIClientDispose(client) }
        var source: MIDIEndpointRef = 0
        try check(MIDISourceCreate(client, "Virtual test reply" as CFString, &source))
        defer { MIDIEndpointDispose(source) }
        var dest: MIDIEndpointRef = 0
        let echoSource = source
        try check(MIDIDestinationCreateWithBlock(client, "Virtual test request" as CFString, &dest) { list, _ in
            MIDIReceived(echoSource, list)
        })
        defer { MIDIEndpointDispose(dest) }

        let transport = try MacMIDI(pair: MIDIPair(device: 0, source: source, destination: dest))
        try transport.send(ProtocolFrame.capabilities)
        let shortPacket = try transport.receive(seconds: 4)
        precondition(shortPacket == ProtocolFrame.capabilities)
        let payload = (0..<1024).map { UInt8(truncatingIfNeeded: $0 * 17) }
        let profile = Capabilities(protocolVersion: 1, packetSize: 1024, supportsFill: false)
        let packet = ProtocolFrame.packet(payload[...], index: 10, using: profile)
        try transport.send(packet)
        let longPacket = try transport.receive(seconds: 4)
        precondition(longPacket == packet)
        print("CoreMIDI virtual loopback: \(shortPacket.count) B and \(longPacket.count) B byte-identical.")
    }

    private static func check(_ code: OSStatus) throws {
        if code != noErr { throw UpdateError("Virtual CoreMIDI fixture: \(code)") }
    }
}
