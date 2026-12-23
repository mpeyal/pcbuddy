import CoreGraphics
import Foundation
@testable import FreefallClient
import FreefallCore
import Testing

/// Long texts typed in Word: where the pages are, and what a session offers.
/// (Word itself is tried with `freefall-client slides-live --word`.)
@MainActor struct LivePagesTests {
    private let view = CGRect(x: 0, y: 182, width: 1440, height: 615)

    /// Measured in Word 16.78 at 62%: two pages of 380 points, 10 between them, in the middle.
    @Test func pagesThatFitAreInTheMiddle() throws {
        let grid = PageGrid(columns: 3, percent: 62, pages: 2, view: view, content: view)
        let first = try #require(grid.point(page: 1, x: 0, y: 0)), second = try #require(grid.point(page: 2, x: 0, y: 0))
        #expect(abs(first.x - 335) < 3 && abs(first.y - 243) < 3)
        #expect(abs(second.x - 725) < 3 && second.y == first.y)
        #expect(grid.point(page: 0, x: 0, y: 0) == nil)
    }

    /// At 55% with four columns three rows are higher than the window, so Word scrolls.
    @Test func pagesThatScrollStartAtTheTop() throws {
        let content = CGRect(x: 0, y: 182, width: 1440, height: 1346)
        let grid = PageGrid(columns: 4, percent: 55, pages: 10, view: view, content: content)
        let first = try #require(grid.point(page: 1, x: 0, y: 0)), sixth = try #require(grid.point(page: 6, x: 0, y: 0))
        #expect(abs(first.x - 31) < 4 && abs(first.y - 190) < 3)
        #expect(abs(sixth.x - 378) < 4 && abs(sixth.y - 636) < 5)
        #expect(grid.point(page: 9, x: 0, y: 0) == nil)  // below the window
        var scrolled = grid
        scrolled.content.origin.y -= 600
        #expect(scrolled.point(page: 9, x: 0, y: 0) != nil && scrolled.point(page: 1, x: 0, y: 0) == nil)
    }

    @Test(arguments: 1...24) func allPagesFit(_ pages: Int) throws {
        let how = PageGrid.fitting(pages, in: view.size)
        let grid = PageGrid(columns: how.columns, percent: how.percent, pages: pages, view: view, content: view)
        for n in 1...pages {
            #expect(grid.point(page: n, x: 0, y: 0) != nil && grid.point(page: n, x: 612, y: 792) != nil, "page \(n) of \(pages) at \(how)")
        }
        #expect(how.percent >= 20 && how.percent <= 100)
    }

    @Test func theAppOffersPagesOnlyWithItsOverlay() {
        var cfg = SessionConfig()
        cfg.mode = .dryRun
        cfg.inputTap = false
        cfg.captureEnabled = false
        #expect(ClientSession(config: cfg, overlay: OverlayController()).capabilities.contains("pages"))
        #expect(!ClientSession(config: cfg).capabilities.contains("pages"))
    }

    @Test func aStepWithoutAPageIsRefused() async throws {
        let pages = LivePages()
        for op in ["write", "equation", "rest", "swap", "dance"] {
            let json = #"{"query_id": "q", "op": "\#(op)", "path": "/tmp/x.docx", "name": "x.docx", "spot": 1, "helper": 0, "text": "a"}"#
            let m = try JSONDecoder().decode(PagesLive.self, from: Data(json.utf8))
            let r = await withCheckedContinuation { c in pages.run(m) { c.resume(returning: $0) } }
            #expect(!r.ok && r.error == (op == "dance" ? "unknown" : "no_page"))
        }
        pages.stop()
    }
}
