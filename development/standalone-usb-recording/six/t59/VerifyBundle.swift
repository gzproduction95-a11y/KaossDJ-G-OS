import Foundation

@main enum VerifyBundle {
    static func main() throws {
        let folder = URL(fileURLWithPath: CommandLine.arguments[1]).standardizedFileURL
        let oldBIN = URL(fileURLWithPath: CommandLine.arguments[2]).standardizedFileURL
        let files = FirmwareFiles(in: folder)
        precondition(files.vsb.count == 1 && files.bin.count == 1)
        let file = files.vsb[0], bin = files.bin[0]
        precondition(file.lastPathComponent == "KaossDJ-G_OS202.vsb" && bin.lastPathComponent == "KaossDJ-G_DS202.bin")
        let plan = try FlashPlan(file: file)
        precondition(plan.recordingTrial && plan.image.isPairedRecording && DSPInstall.requiresDSP(file))
        try validateTransferImage(plan.image, recordingTrial: true)
        precondition(FirmwareFiles.matchingDSP(for: file, candidates: [oldBIN, bin]) == bin)
        precondition(FirmwareFiles.acceptsDrop([file, bin]))
        let signed = try DSPInstall(image: plan.image, file: file, bin: bin)
        precondition(signed != nil)
        for wrong in [nil, oldBIN] {
            do {
                _ = try DSPInstall(image: plan.image, file: file, bin: wrong)
                preconditionFailure("unpaired 2.0.2")
            } catch {
                print("PASS rejected",wrong?.lastPathComponent ?? "missing DSP")
            }
        }
        print("PASS MCU/DSP signature, installer digest, drop, and automatic pairing", file.lastPathComponent, bin.lastPathComponent)
    }
}
