// Optional macOS authoring worker. One independent Vision pass on the
// supplied image bytes. It has no filesystem, network or publishing API.
import Foundation
import Vision

struct Input: Decodable {
    let id: String
    let image: Data
    let languages: [String]
    let correction: Bool
}

struct Line: Encodable {
    let text: String
    let box: [Int]
    let confidence: Int
}

struct Output: Encodable {
    let id: String?
    let lines: [Line]
    let error: String?
}

func scan(_ raw: String) -> Output {
    guard raw.utf8.count <= 32 * 1024 * 1024,
          let job = try? JSONDecoder().decode(Input.self, from: Data(raw.utf8)),
          !job.id.isEmpty, !job.languages.isEmpty else {
        return Output(id: nil, lines: [], error: "input")
    }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = job.correction
    request.minimumTextHeight = 0.005
    do {
        let supported = try request.supportedRecognitionLanguages()
        guard job.languages.allSatisfy(supported.contains) else {
            return Output(id: job.id, lines: [], error: "language")
        }
        request.recognitionLanguages = job.languages
        try VNImageRequestHandler(data: job.image, options: [:]).perform([request])
        let lines: [Line] = (request.results ?? []).compactMap { observation in
            guard let best = observation.topCandidates(1).first else { return nil }
            let r = observation.boundingBox
            let left = max(0, Int(floor(r.minX * 10000)))
            let top = max(0, Int(floor((1 - r.maxY) * 10000)))
            let right = min(10000, Int(ceil(r.maxX * 10000)))
            let bottom = min(10000, Int(ceil((1 - r.minY) * 10000)))
            guard left < right && top < bottom else { return nil }
            return Line(text: best.string, box: [left, top, right - left, bottom - top],
                        confidence: Int((best.confidence * 100).rounded()))
        }
        return Output(id: job.id, lines: lines, error: nil)
    } catch {
        return Output(id: job.id, lines: [], error: "scan")
    }
}

let encoder = JSONEncoder()
encoder.outputFormatting = [.sortedKeys]
while let raw = readLine() {
    autoreleasepool {
        guard let data = try? encoder.encode(scan(raw)) else { exit(1) }
        FileHandle.standardOutput.write(data + Data([10]))
    }
}
