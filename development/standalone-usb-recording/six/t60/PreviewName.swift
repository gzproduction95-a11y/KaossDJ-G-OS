import AppKit
extension UpdaterGUI {
    func runPreview(_ view:NSView) {
        let appName = "kaossdj-kantrol"
        let out = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory:true)
        precondition(Bundle.main.bundleIdentifier == "local.kaossdj.preview203")
        precondition(Bundle.main.object(forInfoDictionaryKey: "CFBundleDisplayName") as? String == appName)
        precondition(selectedVSB?.lastPathComponent == "KaossDJ-G_OS203.vsb")
        precondition(selectedBIN?.lastPathComponent == "KaossDJ-G_DS203.bin")
        precondition(needsDSP && selection != nil && Catalog.names.count == 120 && !live.active)
        let vsb = selectedVSB!, bin = selectedBIN!
        selectFirmware(nil)
        chooseFiles([bin,vsb])
        precondition(selectedVSB == vsb && selectedBIN == bin && needsDSP)
        let w = view.window!
        w.setContentSize(NSSize(width:940,height:630))
        for en in [false,true] {
            setLanguage(en)
            precondition(w.title == appName)
            let items=NSApp.mainMenu!.items[0].submenu!.items
            precondition(items.contains{$0.title == (en ? "Quit " : "退出 ") + appName})
            w.layoutIfNeeded()
            RunLoop.current.run(until:Date(timeIntervalSinceNow:0.25))
            view.layoutSubtreeIfNeeded()
            view.displayIfNeeded()
            let bitmap=view.bitmapImageRepForCachingDisplay(in:view.bounds)!
            view.cacheDisplay(in:view.bounds,to:bitmap)
            let bytes=bitmap.representation(using:.png,properties:[:])!
            try! bytes.write(to:out.appendingPathComponent(en ? "en.png" : "zh.png"))
            print("PASS", en ? "EN":"ZH", w.title, "window and menu", bitmap.pixelsWide, bitmap.pixelsHigh)
        }
        UserDefaults.standard.removePersistentDomain(forName:"local.kaossdj.preview203")
        print("PASS kaossdj-kantrol automatic selection, reversed drop and bilingual UI. No USB.")
        exit(0)
    }
}
