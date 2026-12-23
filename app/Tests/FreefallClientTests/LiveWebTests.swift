import CoreGraphics
import Foundation
@testable import FreefallClient
import FreefallCore
import Testing

/// Typing in Google Docs and Google Slides: finding the coloured blocks, and staying in Buddy's own file.
/// (Firefox itself is tried with `freefall-client slides-live --google`.)
@MainActor struct LiveWebTests {
    /// A picture to look at.
    private final class Canvas {
        let width = 400, height = 300
        var bytes: [UInt8]
        init() { bytes = [UInt8](repeating: 255, count: 400 * 300 * 4) }
        func fill(_ color: Int, _ x: Int, _ y: Int, _ w: Int, _ h: Int) {
            for r in y..<y + h { for c in x..<x + w {
                let i = (r * width + c) * 4
                (bytes[i], bytes[i + 1], bytes[i + 2]) = (UInt8(color & 255), UInt8(color >> 8 & 255), UInt8(color >> 16 & 255))
            } }
        }
        func look<T>(_ body: (Pixels) -> T) -> T {
            bytes.withUnsafeBufferPointer { body(Pixels(base: $0.baseAddress!, width: width, height: height, row: width * 4)) }
        }
        func find(_ colors: Int...) -> [ColorBlock?] { look { ColorBlock.find($0, colors) } }
    }
    private let pink = 0xFF2D9B, next = 0xFF329B, blue = 0x0A84FF

    @Test func everyColourHasItsBlock() throws {
        let c = Canvas()
        c.fill(0xAC4C31, 0, 0, 400, 60)  // a part of the design
        c.fill(pink, 100, 100, 20, 40)
        c.fill(next, 200, 100, 20, 40)  // a neighbour's, one step away
        c.fill(pink, 10, 200, 5, 9)  // the same slide, small, at the side
        let found = c.find(pink, next, blue)
        #expect(found[0] == ColorBlock(x0: 100, y0: 100, x1: 119, y1: 138))
        #expect(found[1]?.x0 == 200 && found[2] == nil)
        #expect(c.find().isEmpty)
    }

    /// Google draws a frame with handles around the box, over the block.
    @Test func aBlockUnderAFrameIsStillOneBlock() throws {
        let c = Canvas()
        c.fill(pink, 100, 100, 20, 40)
        let before = try #require(c.find(pink)[0])
        c.fill(0x3873E0, 60, 118, 200, 4)
        c.fill(0xFFFFFF, 112, 100, 60, 6)
        c.fill(0x000000, 100, 106, 3, 34)
        let now = try #require(c.find(pink)[0])
        #expect(now.isAt(before) && now.x1 == before.x1)
        #expect(!ColorBlock(x0: 140, y0: 100, x1: 159, y1: 138).isAt(before))  // some words further
        #expect(!ColorBlock(x0: 100, y0: 150, x1: 119, y1: 188).isAt(before))  // on the next line
    }

    @Test func theTextCursorIsSeenWhateverItsColour() throws {
        for (ground, line) in [(0xFFFFFF, 0x000000), (0x401B12, 0xFFFFFF)] {
            let c = Canvas()
            c.fill(ground, 0, 0, 400, 300)
            c.fill(pink, 100, 100, 20, 40)
            let block = try #require(c.find(pink)[0]), before = c.bytes
            let see = { () -> (Bool, Bool) in
                before.withUnsafeBufferPointer { old in
                    c.look { (block.hasCaret($0, before: Pixels(base: old.baseAddress!, width: 400, height: 300, row: 1600)), block.hasLine($0)) }
                }
            }
            #expect(see() == (false, false))
            c.fill(line, 90, 112, 4, 20)  // a letter is not so high
            #expect(see().1 == false)
            c.fill(line, 98, 99, 3, 41)
            #expect(see() == (true, true))
        }
    }

    /// Typing would replace the word.
    @Test func aChosenWordIsNoTextCursor() throws {
        let c = Canvas()
        c.fill(pink, 100, 100, 20, 40)
        let block = try #require(c.find(pink)[0]), before = c.bytes
        c.fill(0xA0C3FF, 50, 98, 50, 44)
        before.withUnsafeBufferPointer { old in
            c.look { #expect(!block.hasCaret($0, before: Pixels(base: old.baseAddress!, width: 400, height: 300, row: 1600)) && !block.hasLine($0)) }
        }
    }

    /// "you" and "like" are equally wide: in a centred line the block does not move.
    @Test func newLettersAreSeenWhenTheBlockStays() throws {
        let c = Canvas()
        c.fill(pink, 100, 100, 20, 40)
        c.fill(0x000000, 40, 110, 10, 20)
        let block = try #require(c.find(pink)[0]), before = c.bytes
        let typed = { before.withUnsafeBufferPointer { old in
            c.look { block.hasNewText($0, before: Pixels(base: old.baseAddress!, width: 400, height: 300, row: 1600)) }
        } }
        #expect(!typed())
        c.fill(0x000000, 97, 99, 3, 41)  // the text cursor
        c.fill(0xFF0000, 30, 134, 60, 4)  // the line under a wrong word
        #expect(!typed())
        c.fill(0x000000, 60, 110, 10, 20)
        #expect(typed())
    }

    @Test func wordsAreNeverCut() {
        var t = TypedText(" carry fresh  water, food")
        #expect(t.take(2) == " carry fresh" && !t.isEmpty)
        #expect(t.take(1) == "  water,")
        #expect(t.take(5) == " food" && t.isEmpty && t.take(3) == "")
    }

    /// Nothing is typed into another file, or on another slide.
    @Test func onlyBuddysOwnFile() throws {
        let url = "https://docs.google.com/presentation/d/1Suaa2_c-X/edit?slide=id.p4#slide=id.p4"
        let own = try #require(LiveWeb.file(url, "presentation"))
        #expect(own == "https://docs.google.com/presentation/d/1Suaa2_c-X/")
        #expect(LiveWeb.isOwn(url, own, slide: 0) && LiveWeb.isOwn(url, own, slide: 4))
        #expect(!LiveWeb.isOwn(url, own, slide: 1) && !LiveWeb.isOwn(url, own, slide: 14))
        #expect(!LiveWeb.isOwn("https://docs.google.com/presentation/d/1Suaa2_c-XY/edit#slide=id.p4", own, slide: 4))
        #expect(!LiveWeb.isOwn("", own, slide: 0))
        for other in ["https://docs.google.com/presentation/u/0/", "https://docs.google.com/document/d/1Suaa2/edit", "https://docs.google.com/presentation/d//", "https://example.com/presentation/d/1/edit"] {
            #expect(LiveWeb.file(other, "presentation") == nil)
        }
    }

    @Test func theAppOffersGoogleOnlyWithItsOverlay() {
        var cfg = SessionConfig()
        cfg.mode = .dryRun
        cfg.inputTap = false
        cfg.captureEnabled = false
        #expect(ClientSession(config: cfg, overlay: OverlayController()).capabilities.contains("web"))
        #expect(!ClientSession(config: cfg).capabilities.contains("web"))
    }

    @Test func aStepWithoutAFileIsRefused() async throws {
        let web = LiveWeb()
        for (json, error) in [(#"{"query_id": "q", "op": "type", "page": 1, "spots": [{"writer": 0, "color": "ff2d9b", "text": " a"}]}"#, "not_open"),
                              (#"{"query_id": "q", "op": "open", "app": "slides", "path": "/tmp/no such file.pptx", "name": "x.pptx"}"#, "invalid"),
                              (#"{"query_id": "q", "op": "dance"}"#, "unknown")] {
            let m = try JSONDecoder().decode(WebLive.self, from: Data(json.utf8))
            let r = await withCheckedContinuation { c in web.run(m) { c.resume(returning: $0) } }
            #expect(!r.ok && r.error == error)
        }
        web.stop()
    }
}
