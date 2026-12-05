import SwiftUI

/// Matches the 8 Q-cute forms of the macOS Notch Pet (`desktop/electron/notch.html`).
enum VeecoMascotForm: String, Codable, Hashable, CaseIterable, Sendable {
    case mochi
    case cat
    case ghost
    case bot
    case bunny
    case octo
    case star
    case sprout

    static let runningSequence: [VeecoMascotForm] = [
        .mochi, .cat, .ghost, .bot, .bunny, .octo, .star, .sprout
    ]

    static func defaultForm(for phase: VeecoLiveActivityPhase) -> VeecoMascotForm {
        switch phase {
        case .running: return .mochi
        case .attention: return .cat
        case .done: return .star
        }
    }

    var displayName: String {
        switch self {
        case .mochi: return "糯米团子"
        case .cat: return "小猫"
        case .ghost: return "小幽灵"
        case .bot: return "小机器人"
        case .bunny: return "小兔"
        case .octo: return "小章鱼"
        case .star: return "小星星"
        case .sprout: return "小芽"
        }
    }
}

/// 1:1 SwiftUI vector port of the macOS Notch Pet ("Porcelain Buddy")
/// using the exact 24-vertex Catmull-Rom closed cubic Bezier topology,
/// porcelain radial shading, accessories, and state-driven expressions.
struct VeecoPorcelainMascotView: View {
    let form: VeecoMascotForm
    let phase: VeecoLiveActivityPhase
    var size: CGFloat = 21

    var body: some View {
        Canvas { rawContext, canvasSize in
            let side = min(canvasSize.width, canvasSize.height)
            let scale = side / 24.0
            let offsetX = (canvasSize.width - side) * 0.5
            let offsetY = (canvasSize.height - side) * 0.5

            var context = rawContext
            context.translateBy(x: offsetX, y: offsetY)
            context.scaleBy(x: scale, y: scale)

            let spec = MascotGeometry.spec(for: form)
            let emerald = Color(red: 52.0 / 255.0, green: 211.0 / 255.0, blue: 153.0 / 255.0)
            let stemSilver = Color(red: 203.0 / 255.0, green: 213.0 / 255.0, blue: 225.0 / 255.0)

            // 1. Accessories drawn behind body (exact match with notch.html)
            switch spec.accessory {
            case .none:
                break
            case .bot:
                var antenna = Path()
                antenna.move(to: CGPoint(x: 12.0, y: 7.4))
                antenna.addLine(to: CGPoint(x: 12.0, y: 4.4))
                context.stroke(
                    antenna,
                    with: .color(stemSilver),
                    style: StrokeStyle(lineWidth: 1.65, lineCap: .round)
                )
                let tipRect = CGRect(x: 12.0 - 1.95, y: 3.4 - 1.95, width: 3.9, height: 3.9)
                context.fill(Path(ellipseIn: tipRect), with: .color(emerald))
            case .sprout:
                var stem = Path()
                stem.move(to: CGPoint(x: 12.0, y: 6.8))
                stem.addCurve(
                    to: CGPoint(x: 14.8, y: 3.0),
                    control1: CGPoint(x: 12.0, y: 4.9),
                    control2: CGPoint(x: 13.0, y: 3.5)
                )
                context.stroke(
                    stem,
                    with: .color(emerald),
                    style: StrokeStyle(lineWidth: 1.5, lineCap: .round)
                )
                var leafCtx = context
                leafCtx.translateBy(x: 15.8, y: 3.1)
                leafCtx.rotate(by: .degrees(-18.0))
                let leafRect = CGRect(x: -2.35, y: -1.38, width: 4.7, height: 2.76)
                leafCtx.fill(Path(ellipseIn: leafRect), with: .color(emerald))
            }

            // 2. Smooth 24-vertex Catmull-Rom closed porcelain body
            let bodyPath = MascotGeometry.catmullRomClosedPath(spec.points)
            let bbox = bodyPath.boundingRect
            let gradCenter = CGPoint(
                x: bbox.minX + bbox.width * 0.38,
                y: bbox.minY + bbox.height * 0.28
            )
            let gradRadius = max(bbox.width, bbox.height) * 0.74
            let porcelainGradient = Gradient(stops: [
                .init(color: .white, location: 0.0),
                .init(color: Color(red: 241.0 / 255.0, green: 245.0 / 255.0, blue: 249.0 / 255.0), location: 0.80),
                .init(color: Color(red: 212.0 / 255.0, green: 220.0 / 255.0, blue: 232.0 / 255.0), location: 1.0),
            ])
            context.fill(
                bodyPath,
                with: .radialGradient(
                    porcelainGradient,
                    center: gradCenter,
                    startRadius: 0,
                    endRadius: max(1.0, gradRadius)
                )
            )

            // 3. Negative-space eyes (normal / wide+glinting for attention / happy arcs for done)
            let eyes = spec.eyes
            let eyeMidX = (eyes.x1 + eyes.x2) * 0.5
            let eyeMidY = eyes.y
            var eyeCtx = context
            eyeCtx.translateBy(x: eyeMidX, y: eyeMidY)
            eyeCtx.rotate(by: .degrees(eyes.tilt))
            eyeCtx.translateBy(x: -eyeMidX, y: -eyeMidY)

            if phase == .done {
                var happyL = Path()
                let lx0 = eyes.x1 - 1.7
                let ly0 = eyes.y + 0.65
                happyL.move(to: CGPoint(x: lx0, y: ly0))
                happyL.addCurve(
                    to: CGPoint(x: lx0 + 3.4, y: ly0),
                    control1: CGPoint(x: lx0 + 0.56, y: ly0 - 1.42),
                    control2: CGPoint(x: lx0 + 2.84, y: ly0 - 1.42)
                )

                var happyR = Path()
                let rx0 = eyes.x2 - 1.7
                let ry0 = eyes.y + 0.65
                happyR.move(to: CGPoint(x: rx0, y: ry0))
                happyR.addCurve(
                    to: CGPoint(x: rx0 + 3.4, y: ry0),
                    control1: CGPoint(x: rx0 + 0.56, y: ry0 - 1.42),
                    control2: CGPoint(x: rx0 + 2.84, y: ry0 - 1.42)
                )

                let happyStyle = StrokeStyle(lineWidth: 1.95, lineCap: .round, lineJoin: .round)
                eyeCtx.stroke(happyL, with: .color(.black), style: happyStyle)
                eyeCtx.stroke(happyR, with: .color(.black), style: happyStyle)
            } else {
                let eyeW = phase == .attention ? (eyes.w + 0.25) : eyes.w
                let eyeH = phase == .attention ? (eyes.h + 0.55) : eyes.h
                let cornerR = eyeW * 0.5

                let leftRect = CGRect(
                    x: eyes.x1 - eyeW * 0.5,
                    y: eyes.y - eyeH * 0.5,
                    width: eyeW,
                    height: eyeH
                )
                let rightRect = CGRect(
                    x: eyes.x2 - eyeW * 0.5,
                    y: eyes.y - eyeH * 0.5,
                    width: eyeW,
                    height: eyeH
                )

                eyeCtx.fill(
                    Path(roundedRect: leftRect, cornerRadius: cornerR),
                    with: .color(.black)
                )
                eyeCtx.fill(
                    Path(roundedRect: rightRect, cornerRadius: cornerR),
                    with: .color(.black)
                )

                if phase == .attention {
                    let glintR: CGFloat = 0.58
                    let glintL = CGRect(
                        x: (eyes.x1 + 0.45) - glintR,
                        y: (eyes.y - 0.95) - glintR,
                        width: glintR * 2,
                        height: glintR * 2
                    )
                    let glintRRect = CGRect(
                        x: (eyes.x2 + 0.42) - glintR,
                        y: (eyes.y - 1.0) - glintR,
                        width: glintR * 2,
                        height: glintR * 2
                    )
                    eyeCtx.fill(Path(ellipseIn: glintL), with: .color(.white))
                    eyeCtx.fill(Path(ellipseIn: glintRRect), with: .color(.white))
                }
            }
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

/// Renders the Porcelain Buddy inside a dark notch medallion so it stays crisp
/// on both light and dark backgrounds (Lock Screen banner & Settings rows).
struct VeecoPorcelainMascotBadge: View {
    let form: VeecoMascotForm
    let phase: VeecoLiveActivityPhase
    var size: CGFloat = 24

    var body: some View {
        ZStack {
            Circle()
                .fill(Color(red: 12.0 / 255.0, green: 13.0 / 255.0, blue: 16.0 / 255.0))
            Circle()
                .strokeBorder(Color.white.opacity(0.14), lineWidth: 0.75)
            VeecoPorcelainMascotView(
                form: form,
                phase: phase,
                size: size * 0.76
            )
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

// MARK: - Exact 24-Vertex Geometry Specs (Mirrored from desktop/electron/notch.html)

private enum MascotGeometry {
    enum Accessory: Sendable {
        case none
        case bot
        case sprout
    }

    struct EyesSpec: Sendable {
        let x1: CGFloat
        let x2: CGFloat
        let y: CGFloat
        let w: CGFloat
        let h: CGFloat
        let tilt: Double
    }

    struct ShapeSpec: Sendable {
        let points: [CGPoint]
        let eyes: EyesSpec
        let accessory: Accessory
    }

    static func spec(for form: VeecoMascotForm) -> ShapeSpec {
        switch form {
        case .mochi:
            return ShapeSpec(
                points: sampleCircle(cx: 12.0, cy: 13.0, rx: 9.2, ry: 8.2, rotDeg: -10.0, squishBottom: 0.14),
                eyes: EyesSpec(x1: 10.1, x2: 15.9, y: 12.2, w: 2.9, h: 4.5, tilt: -17.0),
                accessory: .none
            )
        case .cat:
            return ShapeSpec(
                points: [
                    CGPoint(x: 12.0, y: 6.7), CGPoint(x: 14.2, y: 6.9), CGPoint(x: 16.5, y: 4.3), CGPoint(x: 18.7, y: 5.1),
                    CGPoint(x: 19.4, y: 8.2), CGPoint(x: 19.8, y: 11.2), CGPoint(x: 19.7, y: 14.3), CGPoint(x: 18.8, y: 17.2),
                    CGPoint(x: 17.0, y: 19.3), CGPoint(x: 14.6, y: 20.4), CGPoint(x: 13.2, y: 20.6), CGPoint(x: 12.0, y: 20.7),
                    CGPoint(x: 10.8, y: 20.6), CGPoint(x: 9.4, y: 20.4), CGPoint(x: 7.0, y: 19.3), CGPoint(x: 5.2, y: 17.2),
                    CGPoint(x: 4.3, y: 14.3), CGPoint(x: 4.2, y: 11.2), CGPoint(x: 4.6, y: 8.2), CGPoint(x: 5.3, y: 5.1),
                    CGPoint(x: 7.5, y: 4.3), CGPoint(x: 9.8, y: 6.9), CGPoint(x: 10.9, y: 6.75), CGPoint(x: 11.5, y: 6.7),
                ],
                eyes: EyesSpec(x1: 9.2, x2: 14.8, y: 13.3, w: 2.9, h: 4.4, tilt: -5.0),
                accessory: .none
            )
        case .ghost:
            return ShapeSpec(
                points: [
                    CGPoint(x: 12.0, y: 3.6), CGPoint(x: 14.8, y: 4.0), CGPoint(x: 17.3, y: 5.6), CGPoint(x: 18.9, y: 8.1),
                    CGPoint(x: 19.5, y: 11.0), CGPoint(x: 19.5, y: 14.0), CGPoint(x: 19.5, y: 17.2), CGPoint(x: 18.9, y: 19.8),
                    CGPoint(x: 16.8, y: 19.5), CGPoint(x: 15.0, y: 18.0), CGPoint(x: 13.5, y: 19.8), CGPoint(x: 12.0, y: 20.1),
                    CGPoint(x: 10.5, y: 19.8), CGPoint(x: 9.0, y: 18.0), CGPoint(x: 7.2, y: 19.5), CGPoint(x: 5.1, y: 19.8),
                    CGPoint(x: 4.5, y: 17.2), CGPoint(x: 4.5, y: 14.0), CGPoint(x: 4.5, y: 11.0), CGPoint(x: 5.1, y: 8.1),
                    CGPoint(x: 6.7, y: 5.6), CGPoint(x: 9.2, y: 4.0), CGPoint(x: 10.6, y: 3.7), CGPoint(x: 11.3, y: 3.62),
                ],
                eyes: EyesSpec(x1: 9.4, x2: 14.8, y: 11.4, w: 2.85, h: 4.4, tilt: -4.0),
                accessory: .none
            )
        case .bot:
            return ShapeSpec(
                points: sampleCapsule(cx: 12.0, cy: 13.8, w: 17.6, h: 13.2, r: 6.0),
                eyes: EyesSpec(x1: 9.1, x2: 14.9, y: 13.8, w: 2.9, h: 4.2, tilt: 0.0),
                accessory: .bot
            )
        case .bunny:
            return ShapeSpec(
                points: [
                    CGPoint(x: 12.0, y: 8.2), CGPoint(x: 13.5, y: 7.6), CGPoint(x: 15.4, y: 2.5), CGPoint(x: 17.9, y: 3.2),
                    CGPoint(x: 16.8, y: 8.4), CGPoint(x: 18.9, y: 10.6), CGPoint(x: 20.0, y: 13.5), CGPoint(x: 19.6, y: 16.5),
                    CGPoint(x: 18.0, y: 18.9), CGPoint(x: 15.5, y: 20.3), CGPoint(x: 13.7, y: 20.7), CGPoint(x: 12.0, y: 20.8),
                    CGPoint(x: 10.3, y: 20.7), CGPoint(x: 8.5, y: 20.3), CGPoint(x: 6.0, y: 18.9), CGPoint(x: 4.4, y: 16.5),
                    CGPoint(x: 4.0, y: 13.5), CGPoint(x: 5.1, y: 10.6), CGPoint(x: 7.2, y: 8.4), CGPoint(x: 6.1, y: 3.2),
                    CGPoint(x: 8.6, y: 2.5), CGPoint(x: 10.5, y: 7.6), CGPoint(x: 11.2, y: 8.0), CGPoint(x: 11.6, y: 8.15),
                ],
                eyes: EyesSpec(x1: 9.3, x2: 14.7, y: 14.6, w: 2.85, h: 4.2, tilt: -3.0),
                accessory: .none
            )
        case .octo:
            return ShapeSpec(
                points: [
                    CGPoint(x: 12.0, y: 4.0), CGPoint(x: 14.9, y: 4.5), CGPoint(x: 17.4, y: 6.2), CGPoint(x: 19.0, y: 8.6),
                    CGPoint(x: 19.6, y: 11.5), CGPoint(x: 19.1, y: 14.4), CGPoint(x: 19.4, y: 17.8), CGPoint(x: 17.9, y: 19.9),
                    CGPoint(x: 16.3, y: 18.0), CGPoint(x: 15.2, y: 16.7), CGPoint(x: 14.7, y: 19.9), CGPoint(x: 12.8, y: 19.9),
                    CGPoint(x: 12.0, y: 17.2), CGPoint(x: 11.2, y: 19.9), CGPoint(x: 9.3, y: 19.9), CGPoint(x: 8.8, y: 16.7),
                    CGPoint(x: 7.7, y: 18.0), CGPoint(x: 6.1, y: 19.9), CGPoint(x: 4.6, y: 17.8), CGPoint(x: 4.9, y: 14.4),
                    CGPoint(x: 4.4, y: 11.5), CGPoint(x: 5.0, y: 8.6), CGPoint(x: 6.6, y: 6.2), CGPoint(x: 9.1, y: 4.5),
                ],
                eyes: EyesSpec(x1: 9.3, x2: 14.7, y: 11.3, w: 2.85, h: 4.2, tilt: -3.0),
                accessory: .none
            )
        case .star:
            return ShapeSpec(
                points: sampleStar(cx: 12.0, cy: 12.3),
                eyes: EyesSpec(x1: 9.4, x2: 14.6, y: 12.1, w: 2.8, h: 4.1, tilt: 0.0),
                accessory: .none
            )
        case .sprout:
            return ShapeSpec(
                points: sampleCircle(cx: 12.0, cy: 13.3, rx: 7.9, ry: 7.8, rotDeg: 0.0, squishBottom: 0.04),
                eyes: EyesSpec(x1: 10.6, x2: 15.6, y: 12.5, w: 2.85, h: 4.3, tilt: -12.0),
                accessory: .sprout
            )
        }
    }

    static func catmullRomClosedPath(_ pts: [CGPoint]) -> Path {
        var path = Path()
        let n = pts.count
        guard n >= 3 else { return path }
        path.move(to: pts[0])
        for i in 0..<n {
            let p0 = pts[(i - 1 + n) % n]
            let p1 = pts[i]
            let p2 = pts[(i + 1) % n]
            let p3 = pts[(i + 2) % n]
            let c1 = CGPoint(
                x: p1.x + (p2.x - p0.x) / 6.0,
                y: p1.y + (p2.y - p0.y) / 6.0
            )
            let c2 = CGPoint(
                x: p2.x - (p3.x - p1.x) / 6.0,
                y: p2.y - (p3.y - p1.y) / 6.0
            )
            path.addCurve(to: p2, control1: c1, control2: c2)
        }
        path.closeSubpath()
        return path
    }

    private static func sampleCircle(
        cx: Double,
        cy: Double,
        rx: Double,
        ry: Double,
        rotDeg: Double,
        squishBottom: Double
    ) -> [CGPoint] {
        let rad = rotDeg * Double.pi / 180.0
        let cosR = cos(rad)
        let sinR = sin(rad)
        var pts: [CGPoint] = []
        pts.reserveCapacity(24)
        for i in 0..<24 {
            let a = -Double.pi / 2.0 + (Double(i) * 2.0 * Double.pi) / 24.0
            let lx = cos(a) * rx
            var ly = sin(a) * ry
            if ly > 0 && squishBottom != 0 {
                ly *= (1.0 - squishBottom * (ly / ry))
            }
            let x = cx + lx * cosR - ly * sinR
            let y = cy + lx * sinR + ly * cosR
            pts.append(CGPoint(x: x, y: y))
        }
        return pts
    }

    private static func sampleCapsule(
        cx: Double,
        cy: Double,
        w: Double,
        h: Double,
        r: Double
    ) -> [CGPoint] {
        let rx = w / 2.0
        let ry = h / 2.0
        let p = r > 0 ? max(2.2, min(4.2, (rx / r) * 2.1)) : 3.2
        var pts: [CGPoint] = []
        pts.reserveCapacity(24)
        for i in 0..<24 {
            let a = -Double.pi / 2.0 + (Double(i) * 2.0 * Double.pi) / 24.0
            let ca = cos(a)
            let sa = sin(a)
            let sx = ca < 0 ? -1.0 : (ca > 0 ? 1.0 : 0.0)
            let sy = sa < 0 ? -1.0 : (sa > 0 ? 1.0 : 0.0)
            let x = cx + sx * rx * pow(abs(ca), 2.0 / p)
            let y = cy + sy * ry * pow(abs(sa), 2.0 / p)
            pts.append(CGPoint(x: x, y: y))
        }
        return pts
    }

    private static func sampleStar(cx: Double, cy: Double) -> [CGPoint] {
        var pts: [CGPoint] = []
        pts.reserveCapacity(24)
        for i in 0..<24 {
            let a = -Double.pi / 2.0 + (Double(i) * 2.0 * Double.pi) / 24.0
            let lobe = cos(5.0 * (a + Double.pi / 2.0))
            let r = 7.75 + 2.35 * lobe
            let x = cx + cos(a) * r
            let y = cy + sin(a) * r
            pts.append(CGPoint(x: x, y: y))
        }
        return pts
    }
}
