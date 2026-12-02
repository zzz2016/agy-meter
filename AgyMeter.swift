import Cocoa
import Foundation

// MARK: - Data Models

struct LiveTurn: Codable {
    let step_index: Int
    let time_hm: String
    let timestamp: Double
    let tps: Double
    let output_tokens: Int
    let duration_s: Double
    let cache_pct: Int
    let precision: String
}

struct LiveSession: Codable {
    let id: String
    let surface: String
    let title: String
    let model: String
    let model_short: String
    let is_running: Bool
    let idle_s: Double
    let turn_count: Int
    let latest_tps: Double?
    let session_p50_tps: Double?
    let latest_out_tokens: Int
    let latest_duration_s: Double
    let latest_cache_pct: Int
    let recent_turns: [LiveTurn]
}

struct QuotaBucket: Codable {
    let id: String
    let label: String
    let remaining_pct: Double
    let reset_str: String
    let reset_local_str: String?
}

struct AgyOfficialQuota: Codable {
    let synced: Bool
    let plan_tier: String?
    let age_s: Double?
    let buckets: [QuotaBucket]
}

struct DailyTokenRow: Codable {
    let date: String
    let label: String
    let uncached_in: Int
    let cache_read: Int
    let output: Int
    let total: Int
    let turns: Int
}

struct AgyLocalBurn: Codable {
    let out_5h: Int
    let turns_5h: Int
    let out_7d: Int
    let total_7d: Int?
    let turns_7d: Int
    let today: DailyTokenRow?
    let days: [DailyTokenRow]?
}

struct CodexRateLimits: Codable {
    let available: Bool
    let buckets: [QuotaBucket]
    let credits_balance: Double?
    let observed_age_str: String?
}

struct QuotaFitSummary: Codable {
    let g7_cur_usd: Double?
    let g7_base_usd: Double?
    let g7_cur_out: Int?
    let g7_cur_total: Int?
    let g7_rem_out: Int?
    let g7_windows: Int
    let g5_base_usd: Double?
    let g5_cur_out: Int?
    let p7_base_usd: Double?
    let ratio_7d_to_5h: Double?
    let drift_pct: Double?
    let nerf_alert: Bool
}

struct QuotaSection: Codable {
    let agy_official: AgyOfficialQuota
    let agy_burn: AgyLocalBurn
    let codex_limits: CodexRateLimits
    let fit: QuotaFitSummary?
}

struct AggregateThroughput: Codable {
    let concurrent_tps: Double?
    let concurrent_count: Int
    let wall_60s_tps: Double
    let out_60s: Int
    let mode: String
}

struct TimelinePoint: Codable {
    let label: String
    let tps: Double
    let tokens: Int
}

struct TimelineSeries: Codable {
    let step_seconds: Int
    let peak_tps: Double
    let avg_tps: Double
    let active_avg_tps: Double
    let total_output_tokens: Int
    let points: [TimelinePoint]
}

struct TimelineSection: Codable {
    let m30: TimelineSeries
    let h6: TimelineSeries
}

struct LiveReport: Codable {
    let updated_hm: String
    let window_min: Int
    let running_count: Int
    let active_count: Int
    let menubar_tps: Int?
    let aggregate: AggregateThroughput?
    let timeline: TimelineSection?
    let quota: QuotaSection?
    let sessions: [LiveSession]
}

// MARK: - Helpers

// MARK: - Dynamic Appearance-Safe Colors (Crisp in Both Dark & Light Mode)

let kCardFillColor = NSColor(name: nil) { app in
    app.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        ? NSColor(calibratedWhite: 0.19, alpha: 0.92)
        : NSColor(calibratedWhite: 1.0, alpha: 0.94)
}

let kCardBorderColor = NSColor(name: nil) { app in
    app.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        ? NSColor(calibratedWhite: 1.0, alpha: 0.14)
        : NSColor(calibratedWhite: 0.0, alpha: 0.12)
}

let kMetaTextColor = NSColor(name: nil) { app in
    app.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        ? NSColor(calibratedWhite: 0.84, alpha: 1.0)
        : NSColor(calibratedWhite: 0.24, alpha: 1.0)
}

let kMutedTextColor = NSColor(name: nil) { app in
    app.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        ? NSColor(calibratedWhite: 0.64, alpha: 1.0)
        : NSColor(calibratedWhite: 0.42, alpha: 1.0)
}

func speedAccentColor(_ tps: Double) -> NSColor {
    return NSColor(name: nil) { app in
        let dark = app.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        if tps >= 100.0 {
            return dark
                ? NSColor(calibratedRed: 0.25, green: 0.86, blue: 0.45, alpha: 1.0)
                : NSColor(calibratedRed: 0.08, green: 0.56, blue: 0.24, alpha: 1.0)
        }
        if tps >= 50.0 {
            return dark
                ? NSColor(calibratedRed: 0.30, green: 0.78, blue: 0.98, alpha: 1.0)
                : NSColor(calibratedRed: 0.04, green: 0.44, blue: 0.76, alpha: 1.0)
        }
        return dark
            ? NSColor(calibratedRed: 1.0, green: 0.65, blue: 0.22, alpha: 1.0)
            : NSColor(calibratedRed: 0.78, green: 0.38, blue: 0.02, alpha: 1.0)
    }
}

let kBarTrackColor = NSColor(name: nil) { app in
    app.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        ? NSColor(calibratedWhite: 1.0, alpha: 0.14)
        : NSColor(calibratedWhite: 0.0, alpha: 0.10)
}

func quotaBarFillColor(_ remainingPct: Double) -> NSColor {
    return NSColor(name: nil) { app in
        let dark = app.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        if remainingPct >= 35.0 {
            return dark
                ? NSColor(calibratedRed: 0.25, green: 0.84, blue: 0.46, alpha: 1.0)
                : NSColor(calibratedRed: 0.10, green: 0.58, blue: 0.26, alpha: 1.0)
        }
        if remainingPct >= 15.0 {
            return dark
                ? NSColor(calibratedRed: 1.0, green: 0.68, blue: 0.20, alpha: 1.0)
                : NSColor(calibratedRed: 0.82, green: 0.44, blue: 0.02, alpha: 1.0)
        }
        return dark
            ? NSColor(calibratedRed: 1.0, green: 0.36, blue: 0.34, alpha: 1.0)
            : NSColor(calibratedRed: 0.80, green: 0.14, blue: 0.14, alpha: 1.0)
    }
}

class QuotaBarView: NSView {
    private let fraction: CGFloat
    private let fillColor: NSColor

    init(remainingPct: Double) {
        self.fraction = CGFloat(max(0.0, min(1.0, remainingPct / 100.0)))
        self.fillColor = quotaBarFillColor(remainingPct)
        super.init(frame: NSRect(x: 0, y: 0, width: 120, height: 6))
        translatesAutoresizingMaskIntoConstraints = false
        heightAnchor.constraint(equalToConstant: 6).isActive = true
    }

    required init?(coder: NSCoder) { fatalError() }

    override func draw(_ dirtyRect: NSRect) {
        let radius = bounds.height / 2.0
        kBarTrackColor.setFill()
        NSBezierPath(roundedRect: bounds, xRadius: radius, yRadius: radius).fill()
        let fillW = max(bounds.height, bounds.width * fraction)
        if fraction > 0.001 {
            fillColor.setFill()
            let rect = NSRect(x: 0, y: 0, width: min(bounds.width, fillW), height: bounds.height)
            NSBezierPath(roundedRect: rect, xRadius: radius, yRadius: radius).fill()
        }
    }
}

let kDailyBarPastColor = NSColor(name: nil) { app in
    app.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        ? NSColor(calibratedRed: 0.45, green: 0.56, blue: 0.72, alpha: 0.78)
        : NSColor(calibratedRed: 0.36, green: 0.50, blue: 0.70, alpha: 0.70)
}

let kDailyBarTodayColor = NSColor(name: nil) { app in
    app.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        ? NSColor(calibratedRed: 0.28, green: 0.78, blue: 0.98, alpha: 1.0)
        : NSColor(calibratedRed: 0.04, green: 0.46, blue: 0.82, alpha: 1.0)
}

func formatCompactBarValue(_ n: Int) -> String {
    if n <= 0 { return "0" }
    if n >= 1_000_000_000 { return String(format: "%.1fB", Double(n) / 1_000_000_000.0) }
    if n >= 100_000_000 { return String(format: "%.0fM", Double(n) / 1_000_000.0) }
    if n >= 10_000_000 { return String(format: "%.0fM", Double(n) / 1_000_000.0) }
    if n >= 1_000_000 { return String(format: "%.1fM", Double(n) / 1_000_000.0) }
    if n >= 1_000 { return String(format: "%.0fk", Double(n) / 1_000.0) }
    return "\(n)"
}

let kTimelineGridColor = NSColor(name: nil) { app in
    app.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        ? NSColor(calibratedWhite: 1.0, alpha: 0.10)
        : NSColor(calibratedWhite: 0.0, alpha: 0.09)
}

let kTimelineBarColor = NSColor(name: nil) { app in
    app.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        ? NSColor(calibratedRed: 0.25, green: 0.78, blue: 0.96, alpha: 0.85)
        : NSColor(calibratedRed: 0.05, green: 0.48, blue: 0.84, alpha: 0.82)
}

let kTimelineBarPeakColor = NSColor(name: nil) { app in
    app.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        ? NSColor(calibratedRed: 0.26, green: 0.88, blue: 0.48, alpha: 0.96)
        : NSColor(calibratedRed: 0.08, green: 0.58, blue: 0.26, alpha: 0.94)
}

class TimelineSeriesChartView: NSView {
    private let series: TimelineSeries

    init(series: TimelineSeries) {
        self.series = series
        super.init(frame: NSRect(x: 0, y: 0, width: 340, height: 82))
        translatesAutoresizingMaskIntoConstraints = false
        heightAnchor.constraint(equalToConstant: 82).isActive = true
    }

    required init?(coder: NSCoder) { fatalError() }

    override func draw(_ dirtyRect: NSRect) {
        let pts = series.points
        guard !pts.isEmpty else { return }

        let yAxisW: CGFloat = 38
        let botLabelH: CGFloat = 13
        let topPad: CGFloat = 5
        let plotX: CGFloat = 0
        let plotW: CGFloat = max(40, bounds.width - yAxisW - 4)
        let plotY: CGFloat = botLabelH + 4
        let plotH: CGFloat = max(20, bounds.height - plotY - topPad)

        let rawMax = max(10.0, series.peak_tps)
        // Nice rounded ceiling for clean Y-axis ticks
        let yMax: Double
        if rawMax <= 50 { yMax = ceil(rawMax / 10.0) * 10.0 }
        else if rawMax <= 200 { yMax = ceil(rawMax / 50.0) * 50.0 }
        else { yMax = ceil(rawMax / 100.0) * 100.0 }

        // 1. Horizontal reference gridlines (0, 50%, 100%) + Y-axis labels
        let axisFont = NSFont.monospacedDigitSystemFont(ofSize: 8.5, weight: .regular)
        let rightPara = NSMutableParagraphStyle()
        rightPara.alignment = .right
        let yAttrs: [NSAttributedString.Key: Any] = [
            .font: axisFont,
            .foregroundColor: kMutedTextColor,
            .paragraphStyle: rightPara,
        ]

        for (frac, val) in [(0.0, 0.0), (0.5, yMax * 0.5), (1.0, yMax)] {
            let y = plotY + plotH * CGFloat(frac)
            let line = NSBezierPath()
            line.move(to: NSPoint(x: plotX, y: y))
            line.line(to: NSPoint(x: plotX + plotW, y: y))
            line.lineWidth = 0.75
            if frac > 0 {
                line.setLineDash([2.5, 2.5], count: 2, phase: 0)
            }
            kTimelineGridColor.setStroke()
            line.stroke()

            let lbl = (frac == 1.0 ? "\(Int(val)) t/s" : "\(Int(val))") as NSString
            lbl.draw(in: NSRect(x: plotX + plotW + 3, y: y - 5.5, width: yAxisW, height: 11), withAttributes: yAttrs)
        }

        // 2. Crisp rounded bars for each time bucket
        let n = CGFloat(pts.count)
        let slotW = plotW / n
        let gap: CGFloat = slotW >= 8 ? 2.0 : 1.2
        let barW = max(2.0, slotW - gap)
        let peakThreshold = series.peak_tps * 0.85

        for (i, p) in pts.enumerated() {
            let x = plotX + CGFloat(i) * slotW + gap * 0.5
            let frac = CGFloat(min(1.0, p.tps / yMax))
            if p.tps > 0.1 {
                let h = max(3.0, plotH * frac)
                let rect = NSRect(x: x, y: plotY, width: barW, height: h)
                let color = (p.tps >= peakThreshold && series.peak_tps >= 80) ? kTimelineBarPeakColor : kTimelineBarColor
                color.setFill()
                NSBezierPath(roundedRect: rect, xRadius: min(2.0, barW / 2.0), yRadius: min(2.0, barW / 2.0)).fill()
            } else {
                let rect = NSRect(x: x, y: plotY, width: barW, height: 1.5)
                kBarTrackColor.setFill()
                NSBezierPath(rect: rect).fill()
            }
        }

        // 3. X-axis time ticks (4 evenly spaced labels: start, 1/3, 2/3, Now)
        let tickIndices = [0, pts.count / 3, (pts.count * 2) / 3, pts.count - 1]
        for (ti, idx) in tickIndices.enumerated() {
            let text = (ti == tickIndices.count - 1) ? "Now" : pts[idx].label
            let para = NSMutableParagraphStyle()
            para.alignment = (ti == 0) ? .left : (ti == tickIndices.count - 1 ? .right : .center)
            let attrs: [NSAttributedString.Key: Any] = [
                .font: axisFont,
                .foregroundColor: (ti == tickIndices.count - 1) ? kMetaTextColor : kMutedTextColor,
                .paragraphStyle: para,
            ]
            let cx = plotX + (CGFloat(idx) + 0.5) * slotW
            let boxW: CGFloat = 42
            let drawX: CGFloat
            if ti == 0 { drawX = plotX }
            else if ti == tickIndices.count - 1 { drawX = plotX + plotW - boxW }
            else { drawX = max(plotX, min(plotX + plotW - boxW, cx - boxW / 2.0)) }
            (text as NSString).draw(in: NSRect(x: drawX, y: 0, width: boxW, height: botLabelH), withAttributes: attrs)
        }
    }
}

class DailyBarChartView: NSView {
    private let days: [DailyTokenRow]

    init(days: [DailyTokenRow]) {
        self.days = days
        super.init(frame: NSRect(x: 0, y: 0, width: 340, height: 54))
        translatesAutoresizingMaskIntoConstraints = false
        heightAnchor.constraint(equalToConstant: 54).isActive = true
    }

    required init?(coder: NSCoder) { fatalError() }

    override func draw(_ dirtyRect: NSRect) {
        guard !days.isEmpty else { return }
        let count = CGFloat(days.count)
        let colW = bounds.width / count
        let maxVal = max(1, days.map(\.total).max() ?? 1)

        let topLabelH: CGFloat = 12
        let botLabelH: CGFloat = 12
        let barAreaY: CGFloat = botLabelH + 3
        let barMaxH: CGFloat = max(8, bounds.height - topLabelH - botLabelH - 6)
        let barW: CGFloat = min(22, max(12, colW * 0.48))

        let para = NSMutableParagraphStyle()
        para.alignment = .center
        let valFont = NSFont.monospacedDigitSystemFont(ofSize: 8.5, weight: .medium)
        let dayFont = NSFont.monospacedDigitSystemFont(ofSize: 8.5, weight: .regular)
        let todayFont = NSFont.monospacedDigitSystemFont(ofSize: 8.5, weight: .semibold)

        for (idx, d) in days.enumerated() {
            let isToday = (idx == days.count - 1)
            let colX = CGFloat(idx) * colW
            let frac = CGFloat(d.total) / CGFloat(maxVal)
            let h = d.total > 0 ? max(3.5, barMaxH * frac) : 2.0
            let barX = colX + (colW - barW) / 2.0
            let barRect = NSRect(x: barX, y: barAreaY, width: barW, height: h)

            (isToday ? kDailyBarTodayColor : (d.total > 0 ? kDailyBarPastColor : kBarTrackColor)).setFill()
            NSBezierPath(roundedRect: barRect, xRadius: 3, yRadius: 3).fill()

            let valStr = formatCompactBarValue(d.total) as NSString
            let valAttrs: [NSAttributedString.Key: Any] = [
                .font: valFont,
                .foregroundColor: isToday ? NSColor.labelColor : kMetaTextColor,
                .paragraphStyle: para,
            ]
            valStr.draw(in: NSRect(x: colX, y: barAreaY + h + 1.5, width: colW, height: topLabelH), withAttributes: valAttrs)

            let dayStr = d.label as NSString
            let dayAttrs: [NSAttributedString.Key: Any] = [
                .font: isToday ? todayFont : dayFont,
                .foregroundColor: isToday ? kDailyBarTodayColor : kMutedTextColor,
                .paragraphStyle: para,
            ]
            dayStr.draw(in: NSRect(x: colX, y: 0, width: colW, height: botLabelH), withAttributes: dayAttrs)
        }
    }
}

class StatusDotView: NSView {
    private let dotColor: NSColor
    init(color: NSColor) {
        self.dotColor = color
        super.init(frame: NSRect(x: 0, y: 0, width: 8, height: 8))
        translatesAutoresizingMaskIntoConstraints = false
        NSLayoutConstraint.activate([
            widthAnchor.constraint(equalToConstant: 8),
            heightAnchor.constraint(equalToConstant: 8),
        ])
    }
    required init?(coder: NSCoder) { fatalError() }
    override func draw(_ dirtyRect: NSRect) {
        dotColor.setFill()
        NSBezierPath(ovalIn: bounds).fill()
    }
}

func makeLabel(
    _ text: String,
    font: NSFont,
    color: NSColor = .labelColor,
    align: NSTextAlignment = .left,
    lineBreak: NSLineBreakMode = .byTruncatingTail
) -> NSTextField {
    let lbl = NSTextField(labelWithString: text)
    lbl.font = font
    lbl.textColor = color
    lbl.alignment = align
    lbl.lineBreakMode = lineBreak
    lbl.maximumNumberOfLines = 1
    lbl.translatesAutoresizingMaskIntoConstraints = false
    lbl.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
    return lbl
}

func formatCompactTokens(_ n: Int) -> String {
    if n >= 1_000_000 { return String(format: "%.2fM", Double(n) / 1_000_000.0) }
    if n >= 10000 { return String(format: "%.1fk", Double(n) / 1000.0) }
    if n >= 1000 { return String(format: "%.2fk", Double(n) / 1000.0) }
    return "\(n)"
}

// MARK: - Calm Fixed-Width Menu Bar Template Image (ZERO Subviews -> ZERO AppKit Replicant CPU Loop!)

func renderMenuBarImage(tps: Int?, hasActive: Bool) -> NSImage {
    let size = NSSize(width: 46, height: 22)
    let img = NSImage(size: size, flipped: false) { rect in
        let para = NSMutableParagraphStyle()
        para.alignment = .center

        let valText = (tps.map { "\($0)" } ?? "--") as NSString
        let valAlpha: CGFloat = (tps != nil || hasActive) ? 1.0 : 0.55
        let valAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.monospacedDigitSystemFont(ofSize: 10.5, weight: .semibold),
            .foregroundColor: NSColor.black.withAlphaComponent(valAlpha),
            .paragraphStyle: para,
        ]
        valText.draw(in: NSRect(x: 0, y: 9.0, width: rect.width, height: 12.5), withAttributes: valAttrs)

        let unitText = "tok/s" as NSString
        let unitAlpha: CGFloat = (tps != nil) ? 0.72 : 0.45
        let unitAttrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 7.5, weight: .medium),
            .foregroundColor: NSColor.black.withAlphaComponent(unitAlpha),
            .paragraphStyle: para,
        ]
        unitText.draw(in: NSRect(x: 0, y: 1.0, width: rect.width, height: 9.5), withAttributes: unitAttrs)
        return true
    }
    img.isTemplate = true
    return img
}

// MARK: - High-Contrast Popover View Controller (Active Sessions Only)

class PopoverViewController: NSViewController {
    private let rootStack = NSStackView()
    private let headerTitle = makeLabel("Active Throughput", font: .systemFont(ofSize: 13, weight: .semibold), color: .labelColor)
    private let headerMeta = makeLabel("", font: .monospacedDigitSystemFont(ofSize: 11, weight: .regular), color: .secondaryLabelColor, align: .right)
    private let cardsStack = NSStackView()
    private let footerMeta = makeLabel("Live window: 10m · Settled E2E", font: .systemFont(ofSize: 10.5, weight: .regular), color: .secondaryLabelColor)
    private var refreshBtn: NSButton!
    private var lastRenderedReport: LiveReport?
    var selectedRangeIndex: Int = 0  // 0 = 30m, 1 = 6h, 2 = 7d

    var onRefresh: (() -> Void)?
    var onQuit: (() -> Void)?
    var onSizeChange: ((NSSize) -> Void)?

    func setSyncing(_ syncing: Bool) {
        refreshBtn?.title = syncing ? "Syncing…" : "Refresh"
        refreshBtn?.isEnabled = !syncing
    }

    private let panelWidth: CGFloat = 392

    override func loadView() {
        let container = NSVisualEffectView(frame: NSRect(x: 0, y: 0, width: panelWidth, height: 220))
        container.material = .popover
        container.blendingMode = .behindWindow
        container.state = .active

        rootStack.orientation = .vertical
        rootStack.alignment = .leading
        rootStack.spacing = 10
        rootStack.edgeInsets = NSEdgeInsets(top: 14, left: 14, bottom: 12, right: 14)
        rootStack.translatesAutoresizingMaskIntoConstraints = false
        rootStack.setHuggingPriority(.required, for: .vertical)
        container.addSubview(rootStack)

        // Header row
        let headerRow = NSStackView(views: [headerTitle, NSView(), headerMeta])
        headerRow.orientation = .horizontal
        headerRow.alignment = .centerY
        headerRow.translatesAutoresizingMaskIntoConstraints = false
        headerRow.setHuggingPriority(.required, for: .vertical)

        // Cards stack
        cardsStack.orientation = .vertical
        cardsStack.alignment = .leading
        cardsStack.spacing = 8
        cardsStack.translatesAutoresizingMaskIntoConstraints = false
        cardsStack.setHuggingPriority(.required, for: .vertical)

        // Divider
        let divider = NSBox()
        divider.boxType = .separator
        divider.translatesAutoresizingMaskIntoConstraints = false

        // Footer row
        refreshBtn = NSButton(title: "Refresh", target: self, action: #selector(handleRefresh))
        refreshBtn.bezelStyle = .rounded
        refreshBtn.controlSize = .small
        refreshBtn.font = .systemFont(ofSize: 11, weight: .medium)

        let quitBtn = NSButton(title: "Quit", target: self, action: #selector(handleQuit))
        quitBtn.bezelStyle = .rounded
        quitBtn.controlSize = .small
        quitBtn.font = .systemFont(ofSize: 11, weight: .medium)

        let footerRow = NSStackView(views: [footerMeta, NSView(), refreshBtn, quitBtn])
        footerRow.orientation = .horizontal
        footerRow.alignment = .centerY
        footerRow.spacing = 6
        footerRow.translatesAutoresizingMaskIntoConstraints = false
        footerRow.setHuggingPriority(.required, for: .vertical)

        rootStack.addArrangedSubview(headerRow)
        rootStack.addArrangedSubview(cardsStack)
        rootStack.addArrangedSubview(divider)
        rootStack.addArrangedSubview(footerRow)

        // Pin rootStack to top/leading/trailing ONLY (never bottom!) so NSPopover height changes
        // can NEVER stretch individual cards vertically.
        NSLayoutConstraint.activate([
            rootStack.topAnchor.constraint(equalTo: container.topAnchor),
            rootStack.leadingAnchor.constraint(equalTo: container.leadingAnchor),
            rootStack.trailingAnchor.constraint(equalTo: container.trailingAnchor),
            rootStack.widthAnchor.constraint(equalToConstant: panelWidth),

            headerRow.widthAnchor.constraint(equalTo: rootStack.widthAnchor, constant: -28),
            cardsStack.widthAnchor.constraint(equalTo: rootStack.widthAnchor, constant: -28),
            divider.widthAnchor.constraint(equalTo: rootStack.widthAnchor, constant: -28),
            footerRow.widthAnchor.constraint(equalTo: rootStack.widthAnchor, constant: -28),
        ])

        self.view = container
    }

    @objc private func handleRefresh() { onRefresh?() }
    @objc private func handleQuit() { onQuit?() }
    @objc private func handleRangeChanged(_ sender: NSSegmentedControl) {
        selectedRangeIndex = sender.selectedSegment
        if let rep = lastRenderedReport {
            render(rep)
        }
    }

    func render(_ report: LiveReport) {
        lastRenderedReport = report
        if let agg = report.aggregate, let total = agg.concurrent_tps {
            headerTitle.stringValue = String(format: "Total %.0f tok/s", total)
            let w60 = agg.wall_60s_tps > 0 ? String(format: "60s %.0f · ", agg.wall_60s_tps) : ""
            headerMeta.stringValue = "\(agg.concurrent_count) active · \(w60)\(report.updated_hm)"
        } else {
            headerTitle.stringValue = "Total -- tok/s"
            let w60 = (report.aggregate?.wall_60s_tps ?? 0) > 0 ? String(format: "60s %.0f · ", report.aggregate!.wall_60s_tps) : ""
            headerMeta.stringValue = "idle · \(w60)\(report.updated_hm)"
        }
        footerMeta.stringValue = "Window: \(report.window_min)m · Total Concurrent E2E"

        for sub in cardsStack.arrangedSubviews {
            cardsStack.removeArrangedSubview(sub)
            sub.removeFromSuperview()
        }

        // 1. Token Timeline Card (30m | 6h | 7d interactive switcher)
        if report.timeline != nil || report.quota?.agy_burn.days != nil {
            let tCard = buildTimelineCard(report)
            cardsStack.addArrangedSubview(tCard)
            tCard.widthAnchor.constraint(equalTo: cardsStack.widthAnchor).isActive = true
        }

        // 2. Compact 5h / Weekly Quota Card
        if let q = report.quota {
            let qCard = buildQuotaCard(q)
            cardsStack.addArrangedSubview(qCard)
            qCard.widthAnchor.constraint(equalTo: cardsStack.widthAnchor).isActive = true
        }

        if report.sessions.isEmpty {
            let emptyCard = makeCardBox()
            let emptyStack = NSStackView()
            emptyStack.orientation = .vertical
            emptyStack.alignment = .centerX
            emptyStack.spacing = 4
            emptyStack.edgeInsets = NSEdgeInsets(top: 18, left: 12, bottom: 18, right: 12)
            emptyStack.translatesAutoresizingMaskIntoConstraints = false

            let t1 = makeLabel("No Active Conversations", font: .systemFont(ofSize: 12.5, weight: .semibold), color: .labelColor, align: .center)
            let t2 = makeLabel("Sessions active in the last \(report.window_min) minutes will appear here.", font: .systemFont(ofSize: 11), color: .secondaryLabelColor, align: .center)
            emptyStack.addArrangedSubview(t1)
            emptyStack.addArrangedSubview(t2)
            emptyCard.contentView?.addSubview(emptyStack)
            NSLayoutConstraint.activate([
                emptyStack.topAnchor.constraint(equalTo: emptyCard.contentView!.topAnchor),
                emptyStack.bottomAnchor.constraint(equalTo: emptyCard.contentView!.bottomAnchor),
                emptyStack.leadingAnchor.constraint(equalTo: emptyCard.contentView!.leadingAnchor),
                emptyStack.trailingAnchor.constraint(equalTo: emptyCard.contentView!.trailingAnchor),
            ])
            cardsStack.addArrangedSubview(emptyCard)
            emptyCard.widthAnchor.constraint(equalTo: cardsStack.widthAnchor).isActive = true
        } else {
            for session in report.sessions {
                let card = buildSessionCard(session)
                cardsStack.addArrangedSubview(card)
                card.widthAnchor.constraint(equalTo: cardsStack.widthAnchor).isActive = true
            }
        }

        rootStack.layoutSubtreeIfNeeded()
        let exactHeight = ceil(max(136, rootStack.fittingSize.height))
        let newSize = NSSize(width: panelWidth, height: exactHeight)
        preferredContentSize = newSize
        view.setFrameSize(newSize)
        onSizeChange?(newSize)
    }

    private func makeCardBox() -> NSBox {
        let box = NSBox()
        box.boxType = .custom
        box.cornerRadius = 8
        box.borderWidth = 1
        box.borderColor = kCardBorderColor
        box.fillColor = kCardFillColor
        box.contentViewMargins = NSSize(width: 0, height: 0)
        box.translatesAutoresizingMaskIntoConstraints = false
        box.setContentHuggingPriority(.required, for: .vertical)
        box.setContentCompressionResistancePriority(.required, for: .vertical)
        return box
    }

    private func buildQuotaRow(_ b: QuotaBucket, tag: String? = nil) -> NSView {
        let nameLbl = makeLabel(
            b.label,
            font: .monospacedSystemFont(ofSize: 10.5, weight: .semibold),
            color: .labelColor
        )
        nameLbl.setContentHuggingPriority(.required, for: .horizontal)
        nameLbl.setContentCompressionResistancePriority(.required, for: .horizontal)
        nameLbl.widthAnchor.constraint(greaterThanOrEqualToConstant: 72).isActive = true

        let bar = QuotaBarView(remainingPct: b.remaining_pct)

        var rightParts = [String(format: "%.0f%%", b.remaining_pct)]
        if let localStr = b.reset_local_str, !localStr.isEmpty {
            if !b.reset_str.isEmpty {
                rightParts.append("· \(localStr) (\(b.reset_str))")
            } else {
                rightParts.append("· \(localStr)")
            }
        } else if !b.reset_str.isEmpty {
            rightParts.append("in \(b.reset_str)")
        }
        if let t = tag, !t.isEmpty {
            rightParts.append(t)
        }
        let valLbl = makeLabel(
            rightParts.joined(separator: " "),
            font: .monospacedDigitSystemFont(ofSize: 10.5, weight: .medium),
            color: kMetaTextColor,
            align: .right
        )
        valLbl.setContentHuggingPriority(.required, for: .horizontal)
        valLbl.setContentCompressionResistancePriority(.required, for: .horizontal)

        let row = NSStackView(views: [nameLbl, bar, valLbl])
        row.orientation = .horizontal
        row.alignment = .centerY
        row.spacing = 8
        row.translatesAutoresizingMaskIntoConstraints = false
        return row
    }

    private func buildTimelineCard(_ report: LiveReport) -> NSView {
        let box = makeCardBox()
        let inner = NSStackView()
        inner.orientation = .vertical
        inner.alignment = .leading
        inner.spacing = 6
        inner.edgeInsets = NSEdgeInsets(top: 9, left: 11, bottom: 9, right: 11)
        inner.translatesAutoresizingMaskIntoConstraints = false
        inner.setHuggingPriority(.required, for: .vertical)

        let titleLbl = makeLabel(
            "Token Timeline",
            font: .systemFont(ofSize: 11.5, weight: .semibold),
            color: .labelColor
        )
        let seg = NSSegmentedControl(labels: ["30m", "6h", "7d"], trackingMode: .selectOne, target: self, action: #selector(handleRangeChanged(_:)))
        seg.controlSize = .mini
        seg.segmentStyle = .rounded
        seg.selectedSegment = max(0, min(2, selectedRangeIndex))
        seg.translatesAutoresizingMaskIntoConstraints = false

        let topRow = NSStackView(views: [titleLbl, NSView(), seg])
        topRow.orientation = .horizontal
        topRow.alignment = .centerY
        topRow.translatesAutoresizingMaskIntoConstraints = false
        inner.addArrangedSubview(topRow)
        topRow.widthAnchor.constraint(equalTo: inner.widthAnchor, constant: -22).isActive = true

        if selectedRangeIndex == 2, let burn = report.quota?.agy_burn, let days = burn.days, !days.isEmpty {
            let tot7d = burn.total_7d ?? burn.out_7d
            let summary: String
            if let td = burn.today {
                summary = "Today \(formatCompactBarValue(td.total)) (out \(formatCompactBarValue(td.output)))  ·  7d \(formatCompactBarValue(tot7d))"
            } else {
                summary = "7d Gemini total \(formatCompactBarValue(tot7d))"
            }
            let subLbl = makeLabel(summary, font: .monospacedDigitSystemFont(ofSize: 10.0, weight: .medium), color: kMetaTextColor)
            inner.addArrangedSubview(subLbl)
            subLbl.widthAnchor.constraint(equalTo: inner.widthAnchor, constant: -22).isActive = true

            let chart = DailyBarChartView(days: days)
            inner.addArrangedSubview(chart)
            chart.widthAnchor.constraint(equalTo: inner.widthAnchor, constant: -22).isActive = true
        } else if let tl = report.timeline {
            let series = (selectedRangeIndex == 1) ? tl.h6 : tl.m30
            let stepStr = (selectedRangeIndex == 1) ? "15m/bar" : "1m/bar"
            let summary = String(
                format: "Peak %.0f t/s · Active avg %.0f t/s · %@ out (%@)",
                series.peak_tps,
                series.active_avg_tps,
                formatCompactBarValue(series.total_output_tokens),
                stepStr
            )
            let subLbl = makeLabel(summary, font: .monospacedDigitSystemFont(ofSize: 10.0, weight: .medium), color: kMetaTextColor)
            inner.addArrangedSubview(subLbl)
            subLbl.widthAnchor.constraint(equalTo: inner.widthAnchor, constant: -22).isActive = true

            let chart = TimelineSeriesChartView(series: series)
            inner.addArrangedSubview(chart)
            chart.widthAnchor.constraint(equalTo: inner.widthAnchor, constant: -22).isActive = true
        }

        box.contentView?.addSubview(inner)
        NSLayoutConstraint.activate([
            inner.topAnchor.constraint(equalTo: box.contentView!.topAnchor),
            inner.bottomAnchor.constraint(equalTo: box.contentView!.bottomAnchor),
            inner.leadingAnchor.constraint(equalTo: box.contentView!.leadingAnchor),
            inner.trailingAnchor.constraint(equalTo: box.contentView!.trailingAnchor),
        ])
        return box
    }

    private func formatSyncAge(_ ageSeconds: Double?) -> String {
        guard let s = ageSeconds else { return "" }
        if s < 60 { return "synced just now" }
        if s < 3600 { return "synced \(Int(s / 60))m ago" }
        return "synced \(Int(s / 3600))h ago"
    }

    private func buildQuotaCard(_ q: QuotaSection) -> NSView {
        let box = makeCardBox()
        let inner = NSStackView()
        inner.orientation = .vertical
        inner.alignment = .leading
        inner.spacing = 6
        inner.edgeInsets = NSEdgeInsets(top: 9, left: 11, bottom: 9, right: 11)
        inner.translatesAutoresizingMaskIntoConstraints = false
        inner.setHuggingPriority(.required, for: .vertical)

        // 1. Official AGY 5h / Weekly Quota (when synced via agy CLI statusLine)
        if q.agy_official.synced && !q.agy_official.buckets.isEmpty {
            let syncAgeText = formatSyncAge(q.agy_official.age_s)
            let qHdrLeft = makeLabel("Quota (remaining · reset)", font: .systemFont(ofSize: 10, weight: .medium), color: kMutedTextColor)
            let qHdrRight = makeLabel(syncAgeText, font: .monospacedDigitSystemFont(ofSize: 10, weight: .regular), color: kMutedTextColor, align: .right)
            let qHdr = NSStackView(views: [qHdrLeft, NSView(), qHdrRight])
            qHdr.orientation = .horizontal
            qHdr.alignment = .centerY
            qHdr.translatesAutoresizingMaskIntoConstraints = false
            inner.addArrangedSubview(qHdr)
            qHdr.widthAnchor.constraint(equalTo: inner.widthAnchor, constant: -22).isActive = true

            for b in q.agy_official.buckets.prefix(4) {
                let row = buildQuotaRow(b)
                inner.addArrangedSubview(row)
                row.widthAnchor.constraint(equalTo: inner.widthAnchor, constant: -22).isActive = true
            }

            // Anti-nerf inferred 100% capacity & drift line
            if let fit = q.fit, let eq7 = fit.g7_cur_usd {
                var bits: [String] = []
                if eq7 >= 1000.0 {
                    bits.append(String(format: "7d ~$%.2fk", eq7 / 1000.0))
                } else {
                    bits.append(String(format: "7d ~$%.0f", eq7))
                }
                if let out7 = fit.g7_cur_out {
                    bits.append("(\(formatCompactBarValue(out7)) out)")
                }
                if let r = fit.ratio_7d_to_5h {
                    bits.append(String(format: "· %.1f×", r))
                }
                if let dp = fit.drift_pct {
                    let sign = dp >= 0 ? "+" : ""
                    bits.append(String(format: "· %@%.1f%%", sign, dp))
                }
                let capLeft = makeLabel(
                    fit.nerf_alert ? "⚠ Nerf?" : "Est 100%",
                    font: .monospacedSystemFont(ofSize: 10.0, weight: .semibold),
                    color: fit.nerf_alert ? .systemRed : kMutedTextColor
                )
                capLeft.setContentHuggingPriority(.required, for: .horizontal)
                let capRight = makeLabel(
                    bits.joined(separator: " "),
                    font: .monospacedDigitSystemFont(ofSize: 10.0, weight: fit.nerf_alert ? .semibold : .medium),
                    color: fit.nerf_alert ? .systemRed : kMetaTextColor,
                    align: .right
                )
                let capRow = NSStackView(views: [capLeft, NSView(), capRight])
                capRow.orientation = .horizontal
                capRow.alignment = .centerY
                capRow.spacing = 6
                capRow.translatesAutoresizingMaskIntoConstraints = false
                inner.addArrangedSubview(capRow)
                capRow.widthAnchor.constraint(equalTo: inner.widthAnchor, constant: -22).isActive = true
            }
        } else {
            let hint = makeLabel(
                "AGY 5h/7d %: 仅 CLI statusLine 官方推送（安装后自动同步）",
                font: .systemFont(ofSize: 10, weight: .regular),
                color: kMutedTextColor
            )
            inner.addArrangedSubview(hint)
            hint.widthAnchor.constraint(equalTo: inner.widthAnchor, constant: -22).isActive = true
        }

        // 2. Codex Real Server Quota (5h / 7d from rollout rate_limits)
        if q.codex_limits.available && !q.codex_limits.buckets.isEmpty {
            let sep = NSBox()
            sep.boxType = .separator
            sep.translatesAutoresizingMaskIntoConstraints = false
            inner.addArrangedSubview(sep)
            sep.widthAnchor.constraint(equalTo: inner.widthAnchor, constant: -22).isActive = true

            for b in q.codex_limits.buckets.prefix(2) {
                let row = buildQuotaRow(b)
                inner.addArrangedSubview(row)
                row.widthAnchor.constraint(equalTo: inner.widthAnchor, constant: -22).isActive = true
            }
        }

        box.contentView?.addSubview(inner)
        NSLayoutConstraint.activate([
            inner.topAnchor.constraint(equalTo: box.contentView!.topAnchor),
            inner.bottomAnchor.constraint(equalTo: box.contentView!.bottomAnchor),
            inner.leadingAnchor.constraint(equalTo: box.contentView!.leadingAnchor),
            inner.trailingAnchor.constraint(equalTo: box.contentView!.trailingAnchor),
        ])
        return box
    }

    private func buildSessionCard(_ s: LiveSession) -> NSView {
        let box = makeCardBox()
        let inner = NSStackView()
        inner.orientation = .vertical
        inner.alignment = .leading
        inner.spacing = 6
        inner.edgeInsets = NSEdgeInsets(top: 10, left: 11, bottom: 10, right: 11)
        inner.translatesAutoresizingMaskIntoConstraints = false

        // Row 1: Fixed 8x8 vector status dot + Title + Model/Surface tag
        let dot = StatusDotView(color: s.is_running ? NSColor.systemGreen : kMutedTextColor)

        let titleLbl = makeLabel(
            s.title,
            font: .systemFont(ofSize: 12, weight: .semibold),
            color: .labelColor
        )

        let tagText = "\(s.surface == "AGY App" ? "App" : s.surface) · \(s.model_short)"
        let tagLbl = makeLabel(
            tagText,
            font: .monospacedSystemFont(ofSize: 10.5, weight: .medium),
            color: kMutedTextColor,
            align: .right
        )
        tagLbl.setContentHuggingPriority(.required, for: .horizontal)
        tagLbl.setContentCompressionResistancePriority(.required, for: .horizontal)

        let row1 = NSStackView(views: [dot, titleLbl, NSView(), tagLbl])
        row1.orientation = .horizontal
        row1.alignment = .centerY
        row1.spacing = 6
        row1.translatesAutoresizingMaskIntoConstraints = false

        // Row 2: Hero TPS + Session Median + Last Turn Metadata
        let heroStr: String
        let heroColor: NSColor
        if let tps = s.latest_tps {
            heroStr = String(format: "%.1f tok/s", tps)
            heroColor = speedAccentColor(tps)
        } else {
            heroStr = "Waiting…"
            heroColor = kMutedTextColor
        }
        let heroLbl = makeLabel(
            heroStr,
            font: .monospacedDigitSystemFont(ofSize: 17, weight: .bold),
            color: heroColor
        )
        heroLbl.setContentHuggingPriority(.required, for: .horizontal)

        var metaParts: [String] = []
        if let med = s.session_p50_tps {
            metaParts.append(String(format: "Med %.0f", med))
        }
        if s.latest_out_tokens > 0 {
            metaParts.append("\(formatCompactTokens(s.latest_out_tokens)) / \(String(format: "%.0fs", s.latest_duration_s))")
            metaParts.append("C \(s.latest_cache_pct)%")
        }
        let metaLbl = makeLabel(
            metaParts.joined(separator: "  ·  "),
            font: .monospacedDigitSystemFont(ofSize: 11, weight: .medium),
            color: kMetaTextColor,
            align: .right
        )
        metaLbl.setContentCompressionResistancePriority(.required, for: .horizontal)

        let row2 = NSStackView(views: [heroLbl, NSView(), metaLbl])
        row2.orientation = .horizontal
        row2.alignment = .firstBaseline
        row2.spacing = 8
        row2.translatesAutoresizingMaskIntoConstraints = false

        inner.addArrangedSubview(row1)
        inner.addArrangedSubview(row2)

        // Row 3: Last turns of THIS conversation (3 for running, 2 for idle)
        if !s.recent_turns.isEmpty {
            let sep = NSBox()
            sep.boxType = .separator
            sep.translatesAutoresizingMaskIntoConstraints = false
            inner.addArrangedSubview(sep)
            sep.widthAnchor.constraint(equalTo: inner.widthAnchor, constant: -22).isActive = true

            let maxRows = s.is_running ? 3 : 2
            for t in s.recent_turns.prefix(maxRows) {
                let leftTxt = "\(t.time_hm)"
                let speedTxt = String(format: "%6.1f t/s", t.tps)
                let detailTxt = String(
                    format: "%5s tok  %4.1fs  C:%2d%%",
                    (formatCompactTokens(t.output_tokens) as NSString).utf8String!,
                    t.duration_s,
                    t.cache_pct
                )
                let l1 = makeLabel(leftTxt, font: .monospacedDigitSystemFont(ofSize: 10.5, weight: .regular), color: kMutedTextColor)
                let l2 = makeLabel(speedTxt, font: .monospacedDigitSystemFont(ofSize: 10.5, weight: .semibold), color: .labelColor)
                let l3 = makeLabel(detailTxt, font: .monospacedDigitSystemFont(ofSize: 10.5, weight: .regular), color: kMetaTextColor, align: .right)
                l1.setContentHuggingPriority(.required, for: .horizontal)
                l2.setContentHuggingPriority(.required, for: .horizontal)

                let tRow = NSStackView(views: [l1, l2, NSView(), l3])
                tRow.orientation = .horizontal
                tRow.alignment = .centerY
                tRow.spacing = 8
                tRow.translatesAutoresizingMaskIntoConstraints = false
                inner.addArrangedSubview(tRow)
                tRow.widthAnchor.constraint(equalTo: inner.widthAnchor, constant: -22).isActive = true
            }
        }

        box.contentView?.addSubview(inner)
        NSLayoutConstraint.activate([
            inner.topAnchor.constraint(equalTo: box.contentView!.topAnchor),
            inner.bottomAnchor.constraint(equalTo: box.contentView!.bottomAnchor),
            inner.leadingAnchor.constraint(equalTo: box.contentView!.leadingAnchor),
            inner.trailingAnchor.constraint(equalTo: box.contentView!.trailingAnchor),
            row1.widthAnchor.constraint(equalTo: inner.widthAnchor, constant: -22),
            row2.widthAnchor.constraint(equalTo: inner.widthAnchor, constant: -22),
        ])
        return box
    }
}

// MARK: - App Delegate

class AppDelegate: NSObject, NSApplicationDelegate, NSPopoverDelegate {
    private var statusItem: NSStatusItem!
    private var popover: NSPopover!
    private var popoverVC: PopoverViewController!
    private var timer: Timer?
    private let monitorScriptPath: String
    private let syncScriptPath: String?
    private var lastFullReport: LiveReport?
    private var lastBarKey: String = ""
    private var isRefreshing = false
    private var isSyncingQuota = false

    init(monitorScriptPath: String, syncScriptPath: String?) {
        self.monitorScriptPath = monitorScriptPath
        self.syncScriptPath = syncScriptPath
        super.init()
    }

    private func updateMenuBar(tps: Int?, hasActive: Bool) {
        let key = "\(tps.map(String.init) ?? "-"):\(hasActive ? 1 : 0)"
        guard key != lastBarKey else { return }
        lastBarKey = key
        statusItem.button?.image = renderMenuBarImage(tps: tps, hasActive: hasActive)
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        // Fixed 46pt width with pure template NSImage: ZERO subviews, ZERO replicant redraw CPU!
        statusItem = NSStatusBar.system.statusItem(withLength: 46)
        if let button = statusItem.button {
            button.title = ""
            button.imagePosition = .imageOnly
            button.image = renderMenuBarImage(tps: nil, hasActive: false)
            button.target = self
            button.action = #selector(togglePopover(_:))
        }

        popoverVC = PopoverViewController()
        popoverVC.onRefresh = { [weak self] in self?.manualRefreshWithQuotaSync() }
        popoverVC.onQuit = { NSApplication.shared.terminate(nil) }
        popoverVC.onSizeChange = { [weak self] newSize in
            guard let self = self else { return }
            if abs(self.popover.contentSize.height - newSize.height) > 0.5 ||
               abs(self.popover.contentSize.width - newSize.width) > 0.5 {
                self.popover.contentSize = newSize
            }
        }

        popover = NSPopover()
        popover.contentViewController = popoverVC
        popover.behavior = .transient
        popover.animates = true
        popover.delegate = self

        refreshNow(full: false)
        scheduleTimer(interval: 8.0)
    }

    private func scheduleTimer(interval: TimeInterval) {
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: interval, repeats: true) { [weak self] _ in
            guard let self = self else { return }
            self.refreshNow(full: self.popover.isShown)
        }
        timer?.tolerance = min(1.5, interval * 0.25)
    }

    func popoverDidShow(_ notification: Notification) {
        refreshNow(full: true)
        scheduleTimer(interval: 3.0)
    }

    func popoverDidClose(_ notification: Notification) {
        scheduleTimer(interval: 8.0)
    }

    @objc private func togglePopover(_ sender: Any?) {
        guard let button = statusItem.button else { return }
        if popover.isShown {
            popover.performClose(sender)
        } else {
            if let rep = lastFullReport {
                popoverVC.render(rep)
                popover.contentSize = popoverVC.preferredContentSize
            }
            popover.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
            NSApp.activate(ignoringOtherApps: true)
        }
    }

    func manualRefreshWithQuotaSync() {
        // 1. Instant full refresh (bypassing burn/quota caches)
        refreshNow(full: true, noCache: true, force: true)
        // 2. Background active AGY server quota sync via official CLI statusLine
        guard !isSyncingQuota, let syncPath = syncScriptPath else { return }
        isSyncingQuota = true
        popoverVC.setSyncing(true)
        DispatchQueue.global(qos: .userInitiated).async {
            let proc = Process()
            proc.executableURL = URL(fileURLWithPath: resolvePythonExecutable())
            proc.arguments = [syncPath]
            proc.standardOutput = Pipe()
            proc.standardError = Pipe()
            do {
                try proc.run()
                proc.waitUntilExit()
            } catch {}
            DispatchQueue.main.async {
                self.isSyncingQuota = false
                self.popoverVC.setSyncing(false)
                self.refreshNow(full: true, noCache: true, force: true)
            }
        }
    }

    func refreshNow(full: Bool, noCache: Bool = false, force: Bool = false) {
        if isRefreshing && !force { return }
        isRefreshing = true
        DispatchQueue.global(qos: .utility).async {
            defer {
                DispatchQueue.main.async { self.isRefreshing = false }
            }
            let proc = Process()
            proc.executableURL = URL(fileURLWithPath: resolvePythonExecutable())
            var args = [self.monitorScriptPath, "--json", "--window-min", "10"]
            if !full {
                args.append("--menubar-only")
            } else if noCache {
                args.append("--no-cache")
            }
            proc.arguments = args
            let pipe = Pipe()
            proc.standardOutput = pipe
            proc.standardError = Pipe()
            do {
                try proc.run()
                let data = pipe.fileHandleForReading.readDataToEndOfFile()
                proc.waitUntilExit()
                guard proc.terminationStatus == 0,
                      let report = try? JSONDecoder().decode(LiveReport.self, from: data) else { return }
                DispatchQueue.main.async {
                    self.updateMenuBar(tps: report.menubar_tps, hasActive: report.active_count > 0)
                    if full {
                        self.lastFullReport = report
                        if self.popover.isShown {
                            self.popoverVC.render(report)
                        }
                    }
                }
            } catch {}
        }
    }
}

// MARK: - Offscreen Visual Verification Mode (--snapshot / --snapshot-json)

func resolvePythonExecutable() -> String {
    let candidates = [
        "/opt/homebrew/bin/python3",
        "/usr/local/bin/python3",
        "/usr/bin/python3",
    ]
    for path in candidates where FileManager.default.isExecutableFile(atPath: path) {
        return path
    }
    return "/usr/bin/python3"
}

func resolveMonitorScript(args: [String]) -> String {
    if let idx = args.firstIndex(of: "--script"), idx + 1 < args.count {
        return args[idx + 1]
    }
    if let bundled = Bundle.main.path(forResource: "active_monitor", ofType: "py") {
        return bundled
    }
    let exeDir = URL(fileURLWithPath: args[0]).deletingLastPathComponent().path
    return "\(exeDir)/active_monitor.py"
}

func renderReportSnapshots(report: LiveReport, outDir: String, darkName: String, lightName: String, truncateSessions: Bool) {
    let fm = FileManager.default
    try? fm.createDirectory(atPath: outDir, withIntermediateDirectories: true)

    let targetReport: LiveReport
    if truncateSessions {
        targetReport = LiveReport(
            updated_hm: report.updated_hm,
            window_min: report.window_min,
            running_count: min(report.running_count, 2),
            active_count: min(report.active_count, 2),
            menubar_tps: report.menubar_tps,
            aggregate: report.aggregate,
            timeline: report.timeline,
            quota: report.quota,
            sessions: Array(report.sessions.prefix(2))
        )
    } else {
        targetReport = report
    }

    for (name, appName, bg) in [
        (darkName, NSAppearance.Name.darkAqua, NSColor(calibratedWhite: 0.14, alpha: 1.0)),
        (lightName, NSAppearance.Name.aqua, NSColor(calibratedWhite: 0.95, alpha: 1.0)),
    ] {
        let vc = PopoverViewController()
        let _ = vc.view
        let app = NSAppearance(named: appName)!
        vc.view.appearance = app
        vc.view.setFrameSize(NSSize(width: 392, height: 720))
        vc.render(targetReport)
        let size = vc.preferredContentSize
        print("Snapshot \(name): sessions=\(targetReport.sessions.count) -> height=\(Int(size.height))pt")
        let host = NSView(frame: NSRect(origin: .zero, size: size))
        host.appearance = app
        host.wantsLayer = true
        host.layer?.backgroundColor = bg.cgColor
        vc.view.frame = host.bounds
        host.addSubview(vc.view)
        host.layoutSubtreeIfNeeded()

        guard let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { continue }
        host.cacheDisplay(in: host.bounds, to: rep)
        if let png = rep.representation(using: .png, properties: [:]) {
            try? png.write(to: URL(fileURLWithPath: "\(outDir)/\(name)"))
        }
    }
    print("Snapshots written to \(outDir)")
}

func renderSnapshot(monitorScriptPath: String, outDir: String) {
    let proc = Process()
    proc.executableURL = URL(fileURLWithPath: resolvePythonExecutable())
    proc.arguments = [monitorScriptPath, "--json", "--window-min", "30"]
    let pipe = Pipe()
    proc.standardOutput = pipe
    try! proc.run()
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    proc.waitUntilExit()
    let report = try! JSONDecoder().decode(LiveReport.self, from: data)
    renderReportSnapshots(
        report: report,
        outDir: outDir,
        darkName: "popover_dark.png",
        lightName: "popover_light.png",
        truncateSessions: true
    )
}

func renderSnapshotFromJson(jsonPath: String, outDir: String) {
    let data = try! Data(contentsOf: URL(fileURLWithPath: jsonPath))
    let report = try! JSONDecoder().decode(LiveReport.self, from: data)
    renderReportSnapshots(
        report: report,
        outDir: outDir,
        darkName: "preview-dark.png",
        lightName: "preview-light.png",
        truncateSessions: false
    )
}

// MARK: - Entry Point

func resolveSyncScript(args: [String]) -> String? {
    if let bundled = Bundle.main.path(forResource: "sync_quota", ofType: "py") {
        return bundled
    }
    let exeDir = URL(fileURLWithPath: args[0]).deletingLastPathComponent().path
    let beside = "\(exeDir)/sync_quota.py"
    return FileManager.default.fileExists(atPath: beside) ? beside : nil
}

let args = CommandLine.arguments
let monitorScriptPath = resolveMonitorScript(args: args)
let syncScriptPath = resolveSyncScript(args: args)

if let idx = args.firstIndex(of: "--snapshot-json"), idx + 2 < args.count {
    let app = NSApplication.shared
    app.setActivationPolicy(.prohibited)
    renderSnapshotFromJson(jsonPath: args[idx + 1], outDir: args[idx + 2])
    exit(0)
}

if let idx = args.firstIndex(of: "--snapshot"), idx + 1 < args.count {
    let app = NSApplication.shared
    app.setActivationPolicy(.prohibited)
    renderSnapshot(monitorScriptPath: monitorScriptPath, outDir: args[idx + 1])
    exit(0)
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let delegate = AppDelegate(monitorScriptPath: monitorScriptPath, syncScriptPath: syncScriptPath)
app.delegate = delegate
app.run()
