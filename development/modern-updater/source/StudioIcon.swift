import CoreGraphics
import ImageIO
import Foundation

let dir=URL(fileURLWithPath:CommandLine.arguments[1])
for base in [16,32,128,256,512] {
    for mult in [1,2] {
        let n=base*mult
        let space=CGColorSpace(name:CGColorSpace.sRGB)!
        let ctx=CGContext(data:nil,width:n,height:n,bitsPerComponent:8,bytesPerRow:n*4,space:space,bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue)!
        let rect=CGRect(x:98,y:98,width:828,height:828)
        let body=CGPath(roundedRect:rect,cornerWidth:186,cornerHeight:186,transform:nil)
        ctx.scaleBy(x:CGFloat(n)/1024,y:CGFloat(n)/1024)
        ctx.setFillColor(CGColor(gray:0.055,alpha:1))
        ctx.addPath(body)
        ctx.fillPath()
        ctx.setStrokeColor(CGColor(gray:0.25,alpha:1))
        ctx.setLineWidth(5);ctx.addPath(body);ctx.strokePath()
        ctx.translateBy(x:512,y:512)
        ctx.setLineCap(.round)
        let blue=CGColor(srgbRed:0.16,green:0.47,blue:1,alpha:1)
        let red=CGColor(srgbRed:1,green:0.24,blue:0.30,alpha:1)
        ctx.setLineWidth(n<=32 ? 60:43)
        func arc(_ from:CGFloat,_ to:CGFloat,_ color:CGColor) {
            ctx.setStrokeColor(color)
            ctx.addArc(center:.zero,radius:285,startAngle:from * .pi/180,endAngle:to * .pi/180,clockwise:false)
            ctx.strokePath()
        }
        arc(64,345,blue)
        arc(3,45,red)
        if n>64 {
            for i in 0..<60 {
                ctx.rotate(by:.pi/30)
                ctx.setLineWidth(6)
                ctx.setStrokeColor(CGColor(gray:i%5==0 ? 0.84:0.35,alpha:1))
                ctx.move(to:.init(x:0,y:324));ctx.addLine(to:.init(x:0,y:i%5==0 ? 346:334));ctx.strokePath()
            }
        }
        ctx.setLineWidth(41)
        for (i,h) in [40,90,155,56,116,77,28].enumerated(){
            ctx.setStrokeColor(CGColor(gray:1,alpha:1))
            ctx.move(to:.init(x:(i-3)*58,y:-h))
            ctx.addLine(to:.init(x:(i-3)*58,y:h))
            ctx.strokePath()
        }
        let path=dir.appendingPathComponent("icon_\(base)x\(base)"+(mult==2 ? "@2x" : "")+".png")
        let dst=CGImageDestinationCreateWithURL(path as CFURL,"public.png" as CFString,1,nil)!
        CGImageDestinationAddImage(dst,ctx.makeImage()!,nil)
        precondition(CGImageDestinationFinalize(dst))
    }
}
