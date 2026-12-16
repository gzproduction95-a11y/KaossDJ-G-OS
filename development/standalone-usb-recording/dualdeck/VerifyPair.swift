import Foundation
@main enum PairCheck {
    static func main() throws {
        let dirs=CommandLine.arguments.dropFirst().map { URL(fileURLWithPath:$0) }
        for dir in dirs {
            let files=FirmwareFiles(in:dir)
            precondition(files.vsb.count==1 && files.bin.count==1)
            let file=files.vsb[0], bin=files.bin[0]
            let plan=try FlashPlan(file:file)
            precondition(plan.recordingTrial && plan.image.isPairedRecording)
            try validateTransferImage(plan.image,recordingTrial:true)
            precondition(FirmwareFiles.matchingDSP(for:file,candidates:files.bin)==bin)
            precondition(FirmwareFiles.acceptsDrop([file,bin]))
            let dsp=try DSPInstall(image:plan.image,file:file,bin:bin)
            precondition(dsp != nil)
            for other in dirs where other != dir {
                let wrong=FirmwareFiles(in:other).bin[0]
                do {
                    _ = try DSPInstall(image:plan.image,file:file,bin:wrong)
                    preconditionFailure("wrong BIN accepted")
                } catch { }
            }
            print("PASS GUI pair, digest, installer signature, discovery, wrong BIN rejection", file.lastPathComponent)
        }
    }
}
