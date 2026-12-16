import SwiftUI
import AppKit

extension Color {
    static let bg=Color(white:0.037)
    static let panel=Color(red:0.085,green:0.09,blue:0.106)
    static let field=Color(white:0.055)
    static let edge=Color.white.opacity(0.088)
    static let faint=Color(red:0.62,green:0.65,blue:0.70)
    static let electric=Color(red:0.21,green:0.49,blue:1)
    static let sky=Color(red:0.43,green:0.67,blue:1)
    static let hot=Color(red:1,green:0.30,blue:0.34)
}
extension View {
    func card(_ pad:CGFloat=20) -> some View {
        padding(pad).background(RoundedRectangle(cornerRadius:15).fill(Color.panel))
            .overlay(RoundedRectangle(cornerRadius:15).stroke(Color.edge))
    }
    func digits(_ size:CGFloat=13,_ weight:Font.Weight = .medium) -> some View {
        font(.system(size:size,weight:weight,design:.monospaced))
    }
    func weakText(_ size:CGFloat=12) -> some View {font(.system(size:size)).foregroundColor(.faint)}
}
struct KeyStyle: ButtonStyle {
    var primary=false
    var danger=false
    @Environment(\.isEnabled) var enabled
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.font(.system(size:13,weight:.semibold)).lineLimit(1)
            .foregroundColor(danger ? .hot : .white)
            .padding(.horizontal,15).frame(height:36)
            .background(RoundedRectangle(cornerRadius:9).fill(primary ? Color.electric : Color.white.opacity(0.075)))
            .opacity(enabled ? (configuration.isPressed ? 0.62 : 1) : 0.38)
            .contentShape(Rectangle())
    }
}
struct SmallTitle:View {
    let value:String
    init(_ value:String) { self.value=value }
    var body: some View { Text(value).tracking(1.2).digits(11,.semibold).foregroundColor(.faint) }
}
struct Console: View {
    @ObservedObject var app:UpdaterGUI
    @ObservedObject var live:MonitorModel
    @State var index=0
    @State var fx=1
    @State var region="mcu-flash"
    @State var offset="0x5000"
    @State var length="256"
    @State var ask=false
    @State var catalogOpen=false
    var canApply:Bool { canUse && live.panel?.canApply(index,fx) == true }
    var assignmentHint:String {
        if let p=live.panel {
            if !p.direct {return L("旧版固件仍需双 Shift。安装 T5.5 后可直接应用。")}
            if p.storage == "saving" {return L("正在自动保存。请等到显示已保存再断电。")}
            if !p.assign_idle {return L("效果正在使用，请松手后再点应用。")}
            if p.slots.count == 16 {return L("点应用即可分配。机身分配时按住任一侧 LOOP/HOT CUE，再长按目标。按键选 00 可清空。")}
        }
        return L("选择盘区或按键，搜索效果后点应用。按键选 00 可清空。")
    }
    var canUse:Bool {live.panel != nil && !live.stopping && !live.stale && !live.changing}
    var body: some View {
        HStack(spacing:0) {
            sidebar.frame(width:188)
            Rectangle().fill(Color.edge).frame(width:1)
            VStack(alignment:.leading,spacing:20) {
                header
                switch app.section {
                case .update: upgrade
                case .monitor: monitor
                case .slots: assignments
                case .service: maintenance
                }
                Spacer(minLength:0)
                if app.section != .update { footer }
            }
            .frame(maxWidth:1000).padding(.horizontal,31).padding(.top,44).padding(.bottom,24)
            .frame(maxWidth:.infinity,maxHeight:.infinity)
        }
        .frame(minWidth:940,minHeight:630)
        .foregroundColor(.white).accentColor(.electric)
        .background(Color.bg).ignoresSafeArea()
        .overlay(Group {
            if app.hovering {
                ZStack {
                    RoundedRectangle(cornerRadius:15).fill(Color.bg.opacity(0.96))
                    RoundedRectangle(cornerRadius:15).stroke(Color.electric,style:StrokeStyle(lineWidth:2,dash:[8]))
                    Label(L("松开以选择固件"),systemImage:"arrow.down.doc").font(.title2)
                }.padding(15).allowsHitTesting(false)
            }
        })
        .onChange(of:live.panel?.slots.count) { _ in loadSelection();catalogOpen=false;ask=false }
        .alert(L("分配到")+L(Catalog.slots[index])+(app.english ? "?" : "？"),isPresented:$ask) {
            Button(L("取消"),role:.cancel){}
            Button(L("确认分配")){
                if canApply && live.panel?.direct == false {
                    live.changing=true
                    live.send("set",["slot":index,"fx":fx])
                }
            }
        } message:{
            Text(L("目标效果  ")+Catalog.name(fx)+L("\n松开转盘和快捷键，按住左右两颗 Shift，再点确认。读回成功后松手。重启会恢复默认分配。"))
        }
    }
    func loadSelection() {
        if let panel=live.panel, !panel.slots.indices.contains(index) { index=0 }
        fx=live.panel?.slots[index] ?? (index<8 ? 1:0)
    }
    var sidebar: some View {
        VStack(alignment:.leading,spacing:0) {
            HStack(spacing:4) {
                Text("KAOSS").foregroundColor(.white)
                Text("DJ").foregroundColor(.hot)
            }.font(.system(size:23,weight:.black).italic()).padding(.leading,10).padding(.top,54)
            Text("kaossdj-kantrol / 2.4").tracking(0.3).digits(10,.medium).lineLimit(1).minimumScaleFactor(0.85).foregroundColor(.faint).padding(.leading,12).padding(.top,5)
            ForEach(SectionID.allCases,id:\.self) { id in
                if id == .monitor || id == .update {
                    Text(id == .monitor ? L("演奏") : L("设备")).weakText().padding(.top,35).padding(.bottom,10).padding(.leading,12)
                }
                Button {app.navigate(id)} label:{
                    HStack(spacing:12) {
                        Image(systemName:id.glyph).font(.system(size:16,weight:.medium)).frame(width:20)
                        Text(L(id.rawValue)).font(.system(size:14,weight:.medium))
                        Spacer()
                        if id == .monitor && live.recording {Circle().fill(Color.hot).frame(width:6,height:6)}
                    }
                    .foregroundColor(id==app.section ? .sky : .white.opacity(0.8))
                    .padding(.horizontal,12).frame(height:43)
                    .background(RoundedRectangle(cornerRadius:9).fill(id==app.section ? Color.electric.opacity(0.16):.clear))
                    .contentShape(Rectangle())
                }.buttonStyle(.plain).padding(.bottom,3)
                .disabled(app.busy || live.changing || live.service)
            }
            Spacer()
            HStack(spacing:3) {
                ForEach([false,true],id:\.self){en in
                    Button {app.setLanguage(en)} label:{
                        Text(en ? "English":"中文").font(.system(size:12,weight:.semibold))
                            .frame(maxWidth:.infinity).frame(height:28)
                            .foregroundColor(app.english==en ? .white:.faint)
                            .background(RoundedRectangle(cornerRadius:6).fill(app.english==en ? Color.white.opacity(0.13):.clear))
                            .contentShape(Rectangle())
                    }.buttonStyle(.plain)
                }
            }.padding(3).background(Color.field).cornerRadius(9).padding(.horizontal,6).padding(.bottom,20)
            .disabled(app.busy)
            Button(action:live.reveal) {
                Label(L("诊断报告"),systemImage:"folder").font(.system(size:13)).foregroundColor(.faint)
            }.buttonStyle(.plain).padding(.horizontal,12).padding(.bottom,20)
            Divider().padding(.bottom,17)
            HStack(spacing:9) {
                Circle().fill(app.busy || live.service ? Color.hot : canUse ? .sky : Color(white:0.38)).frame(width:7,height:7)
                Text(app.busy ? L("升级流程中") : live.service ? L("读取中") : live.stopping ? L("正在断开") : live.stale ? L("等待数据") : live.panel != nil ? L("面板在线") : live.active ? L("正在连接") : L("监视未连接")).weakText(12)
            }.padding(.leading,12).padding(.bottom,25)
        }.padding(.horizontal,14).frame(maxHeight:.infinity).background(Color(white:0.065))
    }
    var header: some View {
        HStack(spacing:10) {
            Text(L(app.section.rawValue)).font(.system(size:26,weight:.bold))
            Spacer()
            if app.section.live {
                if app.section == .slots,let panel=live.panel,!live.stopping,!live.stale {
                    let ok = panel.storage=="saved" || panel.storage=="ready"
                    let pending = panel.storage=="saving"
                    let failed = panel.storage=="error"
                    Label(panel.saveLabel,systemImage:ok ? "checkmark.circle" : pending ? "clock" : failed ? "exclamationmark.circle" : "info.circle")
                        .font(.system(size:13,weight:.medium))
                        .foregroundColor(ok ? .sky : failed ? .hot : .faint)
                        .help(panel.saveHelp)
                }
                if app.section == .monitor {
                    Button {live.send("log",["on":!live.recording])} label:{
                        HStack(spacing:7) {
                            Circle().fill(Color.hot).frame(width:7,height:7)
                            Text(live.recording ? L("停止记录"):L("记录日志"))
                        }
                    }.buttonStyle(KeyStyle()).disabled(!canUse)
                }
                Button {if live.active {live.stop()} else {live.start()}} label:{
                    Label(live.active ? L("断开监视"):L("连接设备"),systemImage:live.active ? "stop.fill":"bolt.fill")
                }.buttonStyle(KeyStyle(primary:!live.active)).disabled(live.stopping || live.changing || live.service)
            } else if app.section == .update {
                Button(action:app.rescan){Label(L("重新扫描"),systemImage:"arrow.clockwise")}.buttonStyle(KeyStyle()).disabled(app.busy)
            } else {
                Button {if live.service {live.stop()} else {live.start(["info"])}} label:{
                    Text(live.service ? L("停止读取"):L("读取设备信息"))
                }.buttonStyle(KeyStyle(primary:!live.active)).disabled(live.stopping || (live.active && !live.service))
            }
        }.frame(height:37)
    }
    var footer: some View {
        HStack(spacing:9){
            Image(systemName:live.problem ? "exclamationmark.circle":"info.circle").foregroundColor(live.problem ? .hot:.sky)
            Text(live.message.isEmpty ? (app.section.live ? (live.panel == nil ? L("Standalone 正常开机后连接设备，无需按 A+B。") : L("面板已连接。开启 DSP 监视可查看音频快照。")):L("只读取设备数据，结果保存在 Mac。")) : Language.output(live.message))
                .font(.system(size:12)).foregroundColor(live.problem ? .hot:.faint).lineLimit(2).textSelection(.enabled)
            Spacer(minLength:0)
            if live.saved != nil { Button(L("查看文件"),action:live.reveal).buttonStyle(.plain).foregroundColor(.sky) }
        }.frame(height:31)
    }

    func fileRow(_ vsb:Bool) -> some View {
        let url = vsb ? app.selectedVSB:app.selectedBIN
        let tag = vsb ? "VSB":"BIN"
        return HStack(spacing:14) {
            Text(tag).digits(13,.bold).foregroundColor(vsb ? .sky : .hot).frame(width:49,height:46)
                .background((vsb ? Color.sky:Color.hot).opacity(0.1)).cornerRadius(9)
            VStack(alignment:.leading,spacing:4){
                Text(vsb ? L("主控固件"):L("DSP 镜像")).weakText()
                Menu {
                    if vsb {
                        Button(L("取消选择")){app.selectFirmware(nil)}
                        ForEach(app.vsbChoices.indices,id:\.self) { n in
                            Button(Language.output(app.vsbChoices[n].title)){app.selectFirmware(app.vsbChoices[n])}
                        }
                    } else {
                        Button(L("取消选择")){app.selectDSP(nil)}
                        ForEach(app.binChoices,id:\.self) { f in Button(f.lastPathComponent){app.selectDSP(f)} }
                    }
                } label:{
                    HStack {
                        Text(vsb && app.stockRestore ? L("恢复原厂 · ")+(url?.lastPathComponent ?? "") : (url?.lastPathComponent ?? L("请选择 ")+tag+L(" 文件")))
                            .digits(14,.medium).lineLimit(1).truncationMode(.middle)
                        Spacer()
                        Image(systemName:"chevron.down").font(.caption).foregroundColor(.faint)
                    }.contentShape(Rectangle())
                }.menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize(horizontal:false,vertical:true)
                .help(url?.path ?? tag)
            }
            Button(L("浏览…")){app.browseFile(tag.lowercased())}.buttonStyle(KeyStyle())
        }
    }
    var upgrade: some View {
        VStack(alignment:.leading,spacing:18){
            VStack(spacing:17){
                fileRow(true)
                Divider()
                fileRow(false)
                HStack(spacing:8){
                    Image(systemName:"arrow.down.doc")
                    Text(L("自动查找同目录文件，也可把 VSB 和 BIN 拖入窗口。"))
                    Spacer()
                }.weakText(12)
            }.card()
            VStack(alignment:.leading,spacing:14){
                HStack {
                    step(1,L("主控 · IPL"),!app.secondStep)
                    Rectangle().fill(Color.edge).frame(height:1)
                    step(2,"DSP · USb",app.secondStep)
                }
                Text(app.busy ? L("只在工具明确提示下一步时拔插 USB。写入和校验期间请保持供电。") : app.secondStep && app.progress == 1 ? L("已完成读回校验。请按下方提示操作。") : app.secondStep ? L("安装 DSP 时，按住 A + B 插入 USB，显示 USb 后松手。") : L("拨到 Standalone，按住 A + B 和 Touch Pad Mode 插入 USB，显示 IPL 后松手。")).weakText(13)
                if app.indeterminate {
                    ProgressView().progressViewStyle(.linear)
                } else {
                    GeometryReader { size in
                        Capsule().fill(Color.white.opacity(0.12)).overlay(
                            Capsule().fill(Color.electric).frame(width:size.size.width * min(max(app.progress,0),1)),
                            alignment:.leading)
                    }.frame(height:6).accessibilityValue(Text("\(Int(app.progress * 100))%"))
                }
                ScrollView {
                    Text(Language.output(app.status)).font(.system(size:13,weight:.medium)).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
                }.frame(height:54)
            }.card()
            HStack(spacing:12) {
                Button(L("恢复原厂 DSP…"),action:app.checkDSPRecovery).buttonStyle(.plain).foregroundColor(.hot)
                    .disabled(app.selectedVSB==nil || app.selectedBIN==nil || app.stockRestore)
                Spacer()
                if app.needsDSP {
                    Button(L("继续 DSP 安装…"),action:app.checkDSPOnly).buttonStyle(KeyStyle())
                        .disabled(app.selectedVSB==nil || app.selectedBIN==nil)
                }
                Button(app.needsDSP ? L("安装主控和 DSP…") : L("检查设备…"),action:app.checkAndFlash)
                    .buttonStyle(KeyStyle(primary:true)).disabled(app.selectedVSB==nil || (app.needsDSP && app.selectedBIN==nil))
            }
        }.disabled(app.busy || live.active)
    }
    func step(_ n:Int,_ title:String,_ active:Bool)->some View {
        HStack(spacing:9){
            Text("\(n)").digits(12,.bold).frame(width:23,height:23).background(Circle().fill(active ? Color.electric : Color.white.opacity(0.09)))
            Text(title).font(.system(size:14,weight:.semibold))
        }.foregroundColor(active ? .white:.faint).fixedSize()
    }
    func deck(_ side:Int) -> some View {
        let p=live.panel
        let wheel=side==0 ? p?.left:p?.right
        let active=(wheel?[3] ?? 0) != 0
        let turn=Double(wheel?[0] ?? 0)/255 - (side==0 ? 93.0:102.0)/255
        return VStack(spacing:9) {
            HStack {
                Text(side==0 ? "DECK A":"DECK B").digits(12,.bold)
                Spacer()
                Text(p?.input(side) ?? "—").digits(12).foregroundColor(.sky)
            }
            ZStack {
                Circle().fill(Color.field)
                ForEach(0..<60,id:\.self){i in
                    Capsule().fill(i%5==0 ? Color.faint : Color.white.opacity(0.21))
                        .frame(width:i%5==0 ? 2:1,height:i%5==0 ? 8:4)
                        .offset(y:-54).rotationEffect(.degrees(Double(i)*6))
                }
                Circle().stroke(Color.edge,lineWidth:1).padding(19)
                Circle().stroke(Color.edge,lineWidth:1).padding(23)
                Circle().trim(from:0,to:CGFloat(wheel?[1] ?? 0)/254)
                    .stroke(active ? Color.hot:Color.electric,style:StrokeStyle(lineWidth:3,lineCap:.round))
                    .padding(19).rotationEffect(.degrees(-90))
                if active {
                    Circle().fill(Color.hot).frame(width:7,height:7).offset(y:-54).rotationEffect(.degrees(turn*360))
                }
                VStack(spacing:0){
                    Text(wheel.map {String($0[2])} ?? "—").digits(24,.medium)
                    Text("PITCH").digits(9).foregroundColor(.faint)
                }
            }.frame(width:128,height:128)
        }.frame(width:151)
    }
    func stat(_ title:String,_ value:String)->some View {
        VStack(alignment:.leading,spacing:5) {
            SmallTitle(title)
            Text(value).digits(15,.semibold).lineLimit(1).minimumScaleFactor(0.75)
        }.frame(maxWidth:.infinity,alignment:.leading)
    }
    func meter(_ name:String,_ key:String)->some View {
        let db:Double?=live.snap?.levels[key] ?? nil
        let value=max(0,min(1,((db ?? -60)+60)/60))
        return HStack(spacing:8) {
            Text(name).font(.system(size:12)).frame(width:78,alignment:.leading)
            GeometryReader { g in
                Canvas { ctx,_ in
                    for i in 0..<32 {
                        let step=g.size.width/32
                        let rect=CGRect(x:CGFloat(i)*step,y:0,width:max(1,step-1.8),height:10)
                        let color:Color=Double(i)/32 < value ? (i>=29 ? .hot:.electric): .white.opacity(0.105)
                        ctx.fill(Path(roundedRect:rect,cornerRadius:1),with:.color(color))
                    }
                }
            }.frame(height:10)
            Text(db.map {String(format:"%.1f",$0)} ?? (live.snap==nil ? "—":"−∞")).digits(11).foregroundColor(.faint).frame(width:40,alignment:.trailing)
        }
    }
    var monitor:some View {
        let p=live.panel
        return VStack(spacing:17){
            VStack(spacing:17) {
                HStack {
                    deck(0)
                    Spacer()
                    VStack(spacing:4){
                        Text(p?.displayOwner ?? L("未连接")).font(.system(size:12,weight:.semibold)).foregroundColor(.sky)
                        Text(p.map{ String(format:"%02d",$0.program) } ?? "––")
                            .digits(62,.bold).foregroundColor(.white)
                        Text(p.map{Catalog.name($0.program)} ?? L("等待面板数据")).font(.system(size:15,weight:.semibold))
                            .lineLimit(1).minimumScaleFactor(0.7)
                        Text(L("中央  ")+(p.map{String(format:"%02d",$0.central)} ?? "—")).weakText()
                    }.frame(maxWidth:240)
                    Spacer()
                    deck(1)
                }.padding(.horizontal,8)
                Divider()
                HStack(spacing:16) {
                    stat("BPM",p.map{String(format:"%.1f",$0.bpm)} ?? "—")
                    stat("XY",p.map{"\($0.xy[0]) / \($0.xy[1])"} ?? "—")
                    stat(L("时钟"),p.map{["AUTO","IN","OUT","OFF"][$0.clock]} ?? "—")
                    stat("MIDI",p.map{$0.midi ? "RUN":"STOP"} ?? "—")
                        .help(L("外部 MIDI 播放状态。RUN 表示开始或继续，STOP 表示停止或时钟中断。此项不显示音频信号或同步精度。"))
                    stat(L("队列 · 帧"),p.map{String($0.queue)} ?? "—")
                }
            }.card()
            VStack(spacing:15) {
                HStack{
                    Text(L("音频快照")).font(.system(size:15,weight:.semibold))
                    Text("dBFS").digits(11).foregroundColor(.faint)
                    if let s=live.snap {Text(String(s.stamp.dropFirst(11).prefix(8))).digits(11).foregroundColor(.faint)}
                    Spacer()
                    if let n=live.capture {Text("\(n) / 89").digits(12).foregroundColor(.sky)}
                    Button(live.following ? L("停止监视 DSP"):L("监视 DSP")){live.send("follow",["on":!live.following])}
                        .buttonStyle(KeyStyle(primary:live.following)).disabled(!canUse)
                    Button {live.send("snap")} label:{Label(L("保存快照"),systemImage:"camera")}
                        .buttonStyle(KeyStyle()).disabled(!canUse || (live.capture != nil && !live.following))
                }
                HStack(spacing:30) {
                    VStack(spacing:11){meter("Deck A","Deck_A");meter("Deck B","Deck_B");meter(L("耳机"),"headphones")}
                    VStack(spacing:11){meter(L("Master 前"),"Master_pre");meter(L("Master 后"),"Master_post");meter(L("USB 回录"),"to_MCU")}
                }
                Text(live.snap.map{ $0.same ? L("本次采样中，Master 前与回录数据一致。") : L("本次采样中，Master 前与回录数据有差异。")} ?? L("Live 选中设备作为输入后可抓取 DSP 片段。电平为快照峰值。"))
                    .weakText().frame(maxWidth:.infinity,alignment:.leading)
            }.card()
        }
    }
    var assignments:some View {
        VStack(spacing:17) {
            HStack(spacing:16){
                slotDeck(0)
                slotDeck(1)
            }
            VStack(alignment:.leading,spacing:14) {
                HStack(spacing:15){
                    Text(L(Catalog.slots[index])).font(.system(size:15,weight:.semibold)).frame(width:110,alignment:.leading)
                    Button {catalogOpen=true} label:{
                        HStack {
                            Text(String(format:"%02d   ",fx)+Catalog.name(fx)).font(.system(size:14,weight:.medium)).lineLimit(1)
                            Spacer()
                            Image(systemName:"magnifyingglass").font(.system(size:13)).foregroundColor(.sky)
                        }.padding(.horizontal,12).frame(height:36).background(Color.field).cornerRadius(8)
                    }.buttonStyle(.plain).disabled(!canUse)
                    .popover(isPresented:$catalogOpen,arrowEdge:.top) {
                        ProgramList(chosen:$fx,open:$catalogOpen,allowClear:index>=8)
                    }
                    Button(live.changing ? L("应用中…") : live.panel?.direct == false ? L("分配效果…") : L("应用")){
                        guard canApply else {return}
                        if live.panel?.direct == true {
                            live.changing=true
                            live.send("set",["slot":index,"fx":fx])
                        } else {ask=true}
                    }.buttonStyle(KeyStyle(primary:true)).disabled(!canApply)
                }
                Text(assignmentHint).weakText(12)
            }.card()
        }
    }
    func slotButton(_ i:Int,_ name:String,_ wide:Bool=false)->some View {
        let selected=index==i
        let n=live.panel.flatMap { $0.slots.indices.contains(i) ? $0.slots[i] : nil }
        return Button {index=i;loadSelection()} label:{
            VStack(spacing:3){
                Text(name).font(.system(size:10,weight:.medium)).foregroundColor(selected ? .sky:.faint)
                Text(n.map{$0==0 ? L("空") : String(format:"%02d",$0)} ?? "—").digits(16,.bold)
            }
            .frame(width:wide ? (live.panel?.slots.count == 14 ? 75:62):61,height:48)
            .background(RoundedRectangle(cornerRadius:9).fill(selected ? Color.electric.opacity(0.22):Color(white:0.125)))
            .overlay(RoundedRectangle(cornerRadius:9).stroke(selected ? Color.electric:Color.edge))
        }.buttonStyle(.plain).disabled(live.changing)
            .help(L(Catalog.slots[i])+"  "+(n.map{Catalog.name($0)} ?? L("等待连接")))
    }
    func slotDeck(_ i:Int)->some View {
        VStack(spacing:12){
            HStack{
                Text(i==0 ? "DECK A":"DECK B").digits(13,.bold)
                Spacer()
                Text(i==0 ? L("左盘"):L("右盘")).weakText()
            }
            ZStack {
                Circle().stroke(Color.white.opacity(0.1),lineWidth:1).frame(width:167,height:167)
                Circle().stroke(Color.white.opacity(0.13),style:StrokeStyle(lineWidth:6,dash:[1.5,5])).frame(width:131,height:131)
                Text(i==0 ? "A":"B").digits(29,.bold).foregroundColor(Color.white.opacity(0.45))
                slotButton(i*4,L("上")).offset(y:-77)
                slotButton(i*4+1,L("右")).offset(x:88)
                slotButton(i*4+2,L("下")).offset(y:77)
                slotButton(i*4+3,L("左")).offset(x:-88)
            }.frame(width:260,height:205)
            HStack(spacing:10) {
                if live.panel?.slots.count != 14 { slotButton(14+i,"SHIFT",true) }
                slotButton(8+3*i,"PLAY",true)
                slotButton(9+3*i,"SYNC",true)
                slotButton(10+3*i,"CUE",true)
            }
        }.frame(maxWidth:.infinity).card(17)
    }
    var maintenance:some View {
        VStack(alignment:.leading,spacing:18) {
            VStack(alignment:.leading,spacing:10) {
                Label(L("仅在需要读取存储或寄存器时进入 USb 模式"),systemImage:"lock").font(.system(size:15,weight:.semibold))
                Text(L("退出把KaossDJ作为audio interface的软件。保持 Standalone，按住 A+B 插入 USB。读取结束后正常拔插。")).weakText(13)
            }.frame(maxWidth:.infinity,alignment:.leading).card()
            VStack(alignment:.leading,spacing:12) {
                HStack(spacing:15){
                    VStack(alignment:.leading) {
                        SmallTitle(L("读取区域"))
                        Picker("",selection:$region){
                            Text(L("主控闪存")).tag("mcu-flash")
                            Text(L("维护态内存")).tag("mcu-sram")
                            Text(L("SPI 闪存")).tag("spi")
                        }.labelsHidden().frame(width:142)
                            .onChange(of:region){v in offset=v=="mcu-sram" ? "0x20000000" : v=="spi" ? "0" : "0x5000"}
                    }
                    VStack(alignment:.leading){
                        SmallTitle(L("起始地址"))
                        TextField("0x5000",text:$offset).digits()
                    }
                    VStack(alignment:.leading){
                        SmallTitle(L("字节数"))
                        TextField("256",text:$length).digits()
                    }
                    Button(L("读取并保存")){live.start([region,offset,length])}.buttonStyle(KeyStyle())
                }.disabled(live.active)
                ProgressView(value:live.fraction)
                ScrollView([.horizontal,.vertical]) {
                    Text(live.info.isEmpty ? L("等待读取") : Language.output(live.info)).digits(12).textSelection(.enabled).foregroundColor(.faint)
                }.frame(maxWidth:.infinity,minHeight:150,maxHeight:220,alignment:.topLeading)
                    .padding(12).background(Color.field).cornerRadius(9)
            }.card()
        }
    }
}
struct ProgramList: View {
    @Binding var chosen:Int
    @Binding var open:Bool
    let allowClear:Bool
    @State private var filter=""
    @FocusState private var editing:Bool
    @State private var hover:Int?
    var results:[Int] {
        let term=filter.trimmingCharacters(in:.whitespacesAndNewlines)
        return ((allowClear ? 0:1)...86).filter{ n in
            term.isEmpty || Int(term)==n || String(format:"%02d",n).hasPrefix(term) || Catalog.name(n).localizedCaseInsensitiveContains(term)
        }
    }
    func pick(_ n:Int) {chosen=n;open=false}
    var body:some View {
        VStack(spacing:11){
            HStack {
                Image(systemName:"magnifyingglass").foregroundColor(.sky)
                TextField(L("搜索效果名称或编号"),text:$filter)
                    .textFieldStyle(.plain).focused($editing)
                    .onSubmit {if let i=Int(filter),results.contains(i){pick(i)} else if let i=results.first {pick(i)}}
            }.padding(10).background(Color.field).cornerRadius(8)
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(spacing:2) {
                        if results.isEmpty { Text(L("没有匹配的效果")).weakText(13).padding() }
                        ForEach(results,id:\.self) { n in
                            Button {pick(n)} label:{
                                HStack(spacing:13) {
                                    Text(String(format:"%02d",n)).digits(12,.semibold).foregroundColor(.sky)
                                    Text(Catalog.name(n)).font(.system(size:13)).lineLimit(1)
                                    Spacer()
                                    if n==chosen {Image(systemName:"checkmark").foregroundColor(.sky)}
                                }
                                .padding(.horizontal,11).frame(height:30)
                                .background(n==chosen ? Color.electric.opacity(0.21):hover==n ? Color.white.opacity(0.09):.clear)
                                .cornerRadius(7).contentShape(Rectangle())
                            }.buttonStyle(.plain).id(n).onHover { over in hover=over ? n:nil }
                        }
                    }
                }.onAppear {editing=true;proxy.scrollTo(chosen,anchor:.center)}
                .onChange(of:filter) { _ in if let first=results.first{proxy.scrollTo(first,anchor:.top)} }
            }
        }.padding(13).frame(width:332,height:342).background(Color.panel)
    }
}
