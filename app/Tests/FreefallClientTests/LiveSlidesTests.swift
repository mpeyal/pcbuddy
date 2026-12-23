import CoreServices
import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

/// The parts of the live page that need no PowerPoint. Nothing is sent and no window is shown.
@Suite struct LiveSlidesTests {
    @Test func theSlideIsFoundFromItsDesign() throws {
        let m = try #require(SlideMap(design: CGRect(x: 337, y: 174, width: 1008, height: 567)))
        #expect(abs(m.scale - 1.05) < 0.001 && m.point(0, 0) == CGPoint(x: 337, y: 174))
        let end = m.point(960, 540)
        #expect(abs(end.x - 1345) < 0.01 && abs(end.y - 741) < 0.01)
    }

    @Test func aSlideOutOfSightIsNotFound() {
        // PowerPoint gives these for shapes it does not draw, and part of the slide at the window's edge.
        let far = CGFloat(Float.greatestFiniteMagnitude)
        #expect(SlideMap(design: CGRect(x: far, y: .infinity, width: far, height: far)) == nil)
        #expect(SlideMap(design: .zero) == nil)
        #expect(SlideMap(design: CGRect(x: 337, y: 174, width: 1008, height: 300)) == nil)
    }

    @Test func aTextGrowsToExactlyItself() {
        for text in ["Tip", "Heat the water", "Boil 250 ml, then let it rest for 30 seconds", "Café ☕️👩‍🍳 with a friend, every single morning"] {
            let steps = LiveSlides.typing(text)
            #expect(steps.last == text && (1...4).contains(steps.count) && steps.allSatisfy { text.hasPrefix($0) && !$0.isEmpty })
        }
    }

    @Test func theUsersOwnChangeIsNoticed() {
        #expect(LiveSlides.same("Two\rlines", "Two\nlines") && LiveSlides.same("One", "One"))
        #expect(!LiveSlides.same("One more", "One") && !LiveSlides.same(nil, "One"))
    }

    @Test func eventsNameThePresentation() throws {
        let e = PowerPoint.property("pTdT", of: PowerPoint.words("Buddy is drawing.pptx", 3, "Buddy 7"))
        #expect(e.descriptorType == PowerPoint.code("obj "))
        var at = e, seen: [String] = []
        for _ in 0..<6 {
            let r = try #require(at.coerce(toDescriptorType: typeAERecord))
            let which = try #require(r.forKeyword(PowerPoint.code("seld")))
            seen.append(which.descriptorType == typeUnicodeText ? which.stringValue ?? "" : which.descriptorType == typeSInt32 ? String(which.int32Value) : NSFileTypeForHFSTypeCode(which.typeCodeValue))
            at = try #require(r.forKeyword(PowerPoint.code("from")))
        }
        #expect(seen == ["'pTdT'", "'TObj'", "'TxTF'", "Buddy 7", "3", "Buddy is drawing.pptx"])
        #expect(at.descriptorType == typeNull)
    }

    @Test func cursorsStayOverTheirPicture() {
        var hand = SlideCursors.Hand()
        #expect(SlideCursors.target(hand, 0, 1) == nil)
        hand.place = SlidesPlace(x: 100, y: 200, w: 80, h: 60)
        hand.sketching = true
        for k in 0..<200 {
            let p = SlideCursors.target(hand, k % 4, Double(k) / 10)!
            #expect(p.x >= 100 && p.x <= 180 && p.y >= 200 && p.y <= 260)
        }
    }

    @Test func aStoppedPageAnswersNothingMore() async {
        await MainActor.run {
            let slides = LiveSlides()
            slides.run(SlidesLive(query_id: "q", op: "stop")) { _ in Issue.record("stop has no answer") }
        }
        let answer: SlidesResult = await withCheckedContinuation { done in
            DispatchQueue.main.async { LiveSlides().run(SlidesLive(query_id: "q2", op: "slide", items: [])) { done.resume(returning: $0) } }
        }
        #expect(answer == SlidesResult(query_id: "q2", ok: false, error: "no_page"))
    }

    /// Only an app that can show the cursors is asked for a live page.
    @Test @MainActor func theAppOffersItWithItsOverlay() {
        var cfg = SessionConfig()
        cfg.mode = .dryRun
        cfg.inputTap = false
        cfg.captureEnabled = false
        #expect(ClientSession(config: cfg, overlay: OverlayController()).capabilities.contains("slides"))
        #expect(!ClientSession(config: cfg).capabilities.contains("slides"))
    }
}
