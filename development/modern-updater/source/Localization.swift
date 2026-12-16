import Foundation

enum Language {
    static let preference="KAOSS.DisplayLanguage"
    static var english:Bool {
        if let choice=UserDefaults.standard.string(forKey:preference){return choice=="en"}
        return !(Locale.preferredLanguages.first ?? "zh").hasPrefix("zh")
    }
    static let labels:[String:String] = {
        guard let url=Bundle.main.url(forResource:"English",withExtension:"json"),
              let data=try? Data(contentsOf:url),
              let labels=try? JSONDecoder().decode([String:String].self,from:data) else{return [:]}
        return labels
    }()
    // Fixed translations plus parameterized messages from the signed, unmodified installer.
    static let patterns:[(NSRegularExpression,String)]=[
        ("^需要恰好一台 KAOSS DJ（0944:0301），当前找到 (.+) 台$","Connect one KAOSS DJ (0944:0301). Found $1."),
        ("^未找到唯一配对的 KAOSS DJ.*$","No unique KAOSS DJ MIDI pair. Hold A + B and Touch Pad Mode while connecting USB, then check again."),
        ("^VSB 无效：(.*)$","Invalid VSB · $1"),
        ("^设备分包大小与此 VSB 不兼容：(.+)$","Unsupported packet size · $1"),
        ("^收到非预期的写入应答：(.+)$","Unexpected write reply · $1"),
        ("^设备拒绝更新，状态 (.+)$","Device rejected update · $1"),
        ("^设备已经是 (.+)；.*$","Device is already on $1. Stock updates skip this version and older versions."),
        ("^等待第 (.+) 包最终应答超时$","Timed out waiting for packet $1"),
        ("^第 (.+) 包：(.+)$","Packet $1 · $2"),
        ("^缺少文件 (.+)。$","Missing file · $1"),
        ("^文件长度异常 (.+)。$","Invalid file length · $1"),
        ("^设备已确认 (.+) 包 · 请保持 USB 连接$","Acknowledged $1 packets · Keep USB connected"),
        ("^检查通过 · (.+)$","Verified · $1"),
        ("^DSP 快照 #(.+)  ·  (.+) 周期  ·  已加载 (.+) 次$","DSP snapshot #$1  ·  $2 cycles  ·  $3 loads"),
        ("^已回读确认   (.+)  ·  (.+)，可以松开 Shift。$","Verified   $1  ·  $2. Release Shift."),
        ("^已保存  (.+)$","Saved  $1"),
        ("^设备已确认全部数据包。$","All packets acknowledged."),
        ("^扇区 (.+) 的读回不一致。$","Readback mismatch in sector $1."),
        ("^DSP 安装完成，读回验证一致。更新 (.+) 个扇区，拔线后直接插回。$","DSP installed and verified. $1 sectors updated. Reconnect USB normally."),
        ("^外部闪存恢复原厂并通过完整读回。更新 (.+) 个扇区。下一步进入 IPL 恢复原厂 VSB。$","Stock DSP restored and verified. $1 sectors updated. Enter IPL to restore the stock VSB."),
        ("^地址 (.+) 读取失败，.*$","Read failed at $1. Check the address and read protection."),
        ("^(.+)失败（(.+)）$","$1 failed ($2)"),
        ("^(.+) 与签名发布不符。$","$1 does not match the signed release."),
        ("^进度 (.+)% · ","Progress $1% · "),
        ("已 (.+) 秒无新进度，正在等待设备","Waiting for device · no update for $1 s"),
        ("([0-9]+) 秒前更新","Updated $1 s ago"),
        ("第 ([0-9]+)/2 遍","Pass $1/2"),
        ("已发送 (.+) 字节","Sent $1 bytes")
    ].map{(try! NSRegularExpression(pattern:$0.0),$0.1)}
    static let fragments:[(String,String)]=[
        ("DSP 安装 · 正在核对主控固件","Checking MCU firmware"),
        ("DSP 安装 · 正在检查 USB 维护模式","Checking USB service mode"),
        ("读取外部闪存","Reading external flash"),("回读校验扇区","Verifying sector"),
        ("等待设备确认写入","Waiting for write confirmation"),("恢复原厂数据","Restoring factory data"),
        ("写入新数据","Writing data"),("最终校验","Final verification"),("扇区","Sector"),
        ("请保持 USB 连接","Keep USB connected"),(" 字节"," bytes"),("错误码","Error code"),
        ("受读取保护限制","subject to read protection"),("，外部闪存",", external flash"),("，诊断态",", service mode"),
        ("打开 KAOSS DJ","Open KAOSS DJ"),("枚举 USB","Enumerate USB"),("初始化 USB","Initialize USB"),
        ("读取 KDJ6","Read KDJ6"),("T5.4 USB超时","T5.4 USB timeout"),("恢复原厂 · ","Restore stock · ")
    ]
    static let phrases=labels.keys.filter{$0.count>2}.sorted{$0.count>$1.count}
    static func output(_ s:String)->String {
        guard english else {return s}
        if let exact=labels[s] {return exact}
        return s.components(separatedBy:"\n").map{ line in
            if let exact=labels[line] {return exact}
            if !line.unicodeScalars.contains(where: { (0x4e00...0x9fff).contains($0.value) }) {return line}
            var t=line
            for (re,fmt) in patterns {
                t=re.stringByReplacingMatches(in:t,range:NSRange(t.startIndex...,in:t),withTemplate:fmt)
            }
            for (src,dst) in fragments {t=t.replacingOccurrences(of:src,with:dst)}
            for key in phrases where t.contains(key) { t=t.replacingOccurrences(of:key,with:labels[key]!) }
            return t
        }.joined(separator:"\n")
    }
}
func L(_ key:String)->String { Language.english ? Language.labels[key] ?? key : key }
